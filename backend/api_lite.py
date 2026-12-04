"""ALAS Lite REST + WebSocket API adapter for Starlette / FastAPI.

Preserves all existing ALAS ProcessManager, AzurLaneConfig, schema (menu.json,
args.json, i18n/*.json), and Updater contracts while replacing PyWebIO RPC with
lightweight JSON REST and WebSocket streams.
"""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import inspect
import json
import os
import re
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, AsyncIterator, Dict, List, Optional, Tuple

from starlette.applications import Starlette
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import FileResponse, JSONResponse, PlainTextResponse, Response
from starlette.routing import Mount, Route, WebSocketRoute
from starlette.staticfiles import StaticFiles
from starlette.websockets import WebSocket, WebSocketDisconnect

from backend.frontend_updater import FrontendUpdater
from backend.log_hub import LogHub

# Contract constants matching module/webui/app.py & module/config/utils.py
INVALID_INSTANCE_CHARS = set('.\\/:*?"<>|')
RE_DATETIME = re.compile(r"^\d{4}-\d{2}-\d{2}\s\d{2}:\d{2}:\d{2}$")


def validate_instance_name(name: str, existing: List[str]) -> Optional[str]:
    if not name or not name.strip():
        return "InvalidChar"
    if any(ch in INVALID_INSTANCE_CHARS for ch in name):
        return "InvalidChar"
    if name.lower().startswith("template"):
        return "InvalidPrefixTemplate"
    if name in existing:
        return "FileExist"
    return None


def parse_config_value(raw: Any, valuetype: Optional[str]) -> Any:
    if raw == "" or raw is None:
        return None
    if valuetype == "bool":
        if isinstance(raw, list):
            return bool(raw)
        if isinstance(raw, str):
            return raw.lower() in ("true", "1", "yes", "on")
        return bool(raw)
    if valuetype == "int":
        return int(raw)
    if valuetype == "float":
        return float(raw)
    if valuetype == "str":
        return str(raw)
    return raw


def _json_response(data: Any, status_code: int = 200) -> Response:
    return Response(
        content=json.dumps(data, ensure_ascii=False, default=str),
        status_code=status_code,
        media_type="application/json",
    )


class LiteCacheMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next: Any) -> Response:
        response = await call_next(request)
        path = request.url.path
        if path.startswith("/assets/"):
            response.headers["Cache-Control"] = "public, max-age=31536000, immutable"
        elif not path.startswith("/api/meta/"):
            response.headers["Cache-Control"] = "no-cache"
        return response


def create_lite_app(
    *,
    process_manager_cls: Any,
    config_cls: Any,
    config_updater_cls: Any,
    updater: Any,
    state: Any,
    alas_instance_fn: Any,
    alas_template_fn: Any,
    get_config_mod_fn: Any,
    filepath_config_fn: Any,
    filepath_args_fn: Any,
    filepath_i18n_fn: Any,
    read_file_fn: Any,
    write_file_fn: Any,
    deep_get_fn: Any,
    deep_set_fn: Any,
    dist_dir: Any = "dist",
    frontend_updater: Any = None,
    enable_auto_update: bool = False,
    auto_update_delay: float = 1.5,
    on_shutdown_fn: Any = None,
) -> Starlette:
    """Create a Starlette ASGI app exposing /api/*, /ws/*, and static SPA assets."""
    hub = LogHub(get_manager=process_manager_cls.get_manager)
    fe_updater = frontend_updater or FrontendUpdater(Path(dist_dir).resolve().parent)
    schema_etag_cache: Dict[str, Tuple[str, bytes]] = {}
    auto_update_state: Dict[str, Any] = {
        "enabled": bool(enable_auto_update and fe_updater.auto_update),
        "running": bool(enable_auto_update and fe_updater.auto_update),
        "core_status": "idle",
        "core_message": "",
        "frontend_status": "idle",
        "frontend_message": "",
    }
    auto_update_task: Optional[asyncio.Task[None]] = None
    shutdown_ran = False

    def _clear_update_event() -> None:
        """Drop a stale ALAS updater event before/after spawning an instance.

        Upstream ALAS restarts the whole webui after a core update, which drops the
        event object along with `Updater.join`. ALAS Lite runs in-process
        (`State.restart_event is None`), so a finished update takes the `state="finish"`
        branch in `Updater._run_update` and leaves `updater.event` set forever. The
        event is a multiprocessing Manager Event handed to every new process as
        `AzurLaneAutoScript.stop_event`, so each later start exits within a few ms:
        `Update event detected` -> `[alas] exited. Reason: Finish`.
        """
        ev = getattr(updater, "event", None)
        if ev is None:
            return
        # Keep the event while an update really holds the instances down.
        if getattr(updater, "state", 0) in ("start", "wait", "run update"):
            return
        try:
            ev.clear()
        except Exception:
            pass

    def _run_shutdown_hook() -> None:
        nonlocal shutdown_ran
        if shutdown_ran:
            return
        shutdown_ran = True
        for name in list(alas_instance_fn()):
            try:
                pm = process_manager_cls.get_manager(name)
                if getattr(pm, "alive", False):
                    pm.stop()
            except Exception:
                pass
        if on_shutdown_fn is not None:
            try:
                on_shutdown_fn()
            except Exception:
                pass

    def _require_auth(request: Request) -> Optional[Response]:
        password = getattr(state.deploy_config, "Password", None)
        if not password:
            return None
        token = request.headers.get("X-ALAS-Token") or request.query_params.get("token")
        if token != str(password):
            return JSONResponse({"detail": "Unauthorized"}, status_code=401)
        return None

    async def api_system_info(request: Request) -> JSONResponse:
        password = getattr(state.deploy_config, "Password", None)
        return JSONResponse(
            {
                "auth_required": bool(password),
                "language": getattr(state.deploy_config, "Language", "zh-CN"),
                "theme": getattr(state.deploy_config, "Theme", "default"),
                "enable_reload": bool(getattr(state.deploy_config, "EnableReload", False)),
                "electron": bool(getattr(state, "electron", False)),
            }
        )

    async def api_auth_verify(request: Request) -> JSONResponse:
        body = await request.json()
        password = getattr(state.deploy_config, "Password", None)
        if not password or body.get("password") == str(password):
            return JSONResponse({"ok": True})
        return JSONResponse({"ok": False, "detail": "Invalid password"}, status_code=401)

    async def api_system_shutdown(request: Request) -> Response:
        err = _require_auth(request)
        if err:
            return err
        loop = asyncio.get_event_loop()
        await loop.run_in_executor(None, _run_shutdown_hook)
        return JSONResponse({"ok": True})

    async def api_list_instances(request: Request) -> Response:
        err = _require_auth(request)
        if err:
            return err
        instances = alas_instance_fn()
        templates = alas_template_fn()
        items = []
        for name in instances:
            pm = process_manager_cls.get_manager(name)
            items.append(
                {
                    "name": name,
                    "mod": get_config_mod_fn(name),
                    "state": pm.state,
                }
            )
        return JSONResponse({"instances": items, "templates": templates})

    async def api_create_instance(request: Request) -> Response:
        err = _require_auth(request)
        if err:
            return err
        body = await request.json()
        name = str(body.get("name", "")).strip()
        copy_from = str(body.get("copy_from", "template-alas"))
        existing = alas_instance_fn()
        err_code = validate_instance_name(name, existing)
        if err_code:
            return JSONResponse({"error": err_code}, status_code=400)

        copy_name = "template" if copy_from == "template-alas" else copy_from
        copy_mod = "alas" if copy_from == "template-alas" else get_config_mod_fn(copy_from)
        data = read_file_fn(filepath_config_fn(copy_name, copy_mod))
        write_file_fn(filepath_config_fn(name, copy_mod), data)
        pm = process_manager_cls.get_manager(name)
        return JSONResponse(
            {"name": name, "mod": get_config_mod_fn(name), "state": pm.state},
            status_code=201,
        )

    async def api_delete_instance(request: Request) -> Response:
        err = _require_auth(request)
        if err:
            return err
        name = request.path_params["name"]
        pm = process_manager_cls.get_manager(name)
        if pm.alive:
            loop = asyncio.get_event_loop()
            await loop.run_in_executor(None, pm.stop)
        path = Path(filepath_config_fn(name, get_config_mod_fn(name)))
        if path.exists():
            path.unlink()
        return JSONResponse({"ok": True})

    async def api_start_instance(request: Request) -> Response:
        err = _require_auth(request)
        if err:
            return err
        name = request.path_params["name"]
        pm = process_manager_cls.get_manager(name)
        if not pm.alive:
            loop = asyncio.get_event_loop()
            _clear_update_event()
            ev = getattr(updater, "event", None)
            await loop.run_in_executor(None, lambda: pm.start(None, ev=ev))
        return JSONResponse({"name": name, "state": pm.state})

    async def api_stop_instance(request: Request) -> Response:
        err = _require_auth(request)
        if err:
            return err
        name = request.path_params["name"]
        pm = process_manager_cls.get_manager(name)
        loop = asyncio.get_event_loop()
        await loop.run_in_executor(None, pm.stop)
        return JSONResponse({"name": name, "state": pm.state})

    async def api_export_instance(request: Request) -> Response:
        err = _require_auth(request)
        if err:
            return err
        name = request.path_params["name"]
        path = Path(filepath_config_fn(name))
        if not path.exists():
            return JSONResponse({"detail": "Not found"}, status_code=404)
        return FileResponse(path, filename=path.name, media_type="application/json")

    async def api_import_instance(request: Request) -> Response:
        err = _require_auth(request)
        if err:
            return err
        body = await request.json()
        raw_name = str(body.get("name", "")).strip()
        if raw_name.lower().endswith(".json"):
            raw_name = raw_name[:-5]
        mod_name = str(body.get("mod", "")).strip()
        if not mod_name and "." in raw_name:
            config_name, mod_name = raw_name.rsplit(".", 1)
        else:
            config_name = raw_name
            mod_name = mod_name or "alas"

        data = body.get("data")
        if not isinstance(data, dict):
            return JSONResponse({"error": "InvalidJSON"}, status_code=400)
        err_code = validate_instance_name(config_name, [])
        if err_code:
            return JSONResponse({"error": err_code}, status_code=400)

        cu = config_updater_cls()
        updated = cu.config_update(data)
        write_file_fn(filepath_config_fn(config_name, mod_name), updated)
        instance_key = config_name if mod_name == "alas" else f"{config_name}.{mod_name}"
        pm = process_manager_cls.get_manager(instance_key)
        return JSONResponse(
            {
                "name": instance_key,
                "mod": mod_name,
                "state": pm.state,
                "task_count": len(updated) if isinstance(updated, dict) else 0,
            }
        )

    async def api_get_schema(request: Request) -> Response:
        err = _require_auth(request)
        if err:
            return err
        lang = request.query_params.get("lang", "zh-CN")
        mod = request.query_params.get("mod", "alas")
        cache_key = f"{mod}:{lang}"

        if cache_key not in schema_etag_cache:
            menu = read_file_fn(filepath_args_fn("menu", mod))
            args = read_file_fn(filepath_args_fn("args", mod))
            i18n = read_file_fn(filepath_i18n_fn(lang, mod))
            payload = json.dumps(
                {"lang": lang, "mod": mod, "menu": menu, "args": args, "i18n": i18n},
                ensure_ascii=False,
                separators=(",", ":"),
            ).encode("utf-8")
            etag = f'"{hashlib.sha256(payload).hexdigest()[:16]}"'
            schema_etag_cache[cache_key] = (etag, payload)

        etag, payload = schema_etag_cache[cache_key]
        if request.headers.get("if-none-match") == etag:
            return Response(status_code=304, headers={"ETag": etag, "Cache-Control": "public, max-age=60"})
        return Response(
            content=payload,
            media_type="application/json",
            headers={"ETag": etag, "Cache-Control": "public, max-age=60"},
        )

    async def api_get_config(request: Request) -> Response:
        err = _require_auth(request)
        if err:
            return err
        name = request.path_params["name"]
        cfg = config_cls(name, task=None)
        return _json_response({"name": name, "data": cfg.data})

    async def api_patch_config(request: Request) -> Response:
        err = _require_auth(request)
        if err:
            return err
        name = request.path_params["name"]
        body = await request.json()
        patches: Dict[str, Any] = body.get("patches", {})
        mod = get_config_mod_fn(name)
        args_schema = read_file_fn(filepath_args_fn("args", mod))
        cu = config_updater_cls()
        data = cu.read_file(name)

        # Mirror _save_config in module/webui/app.py: clean expired *un keys > 31 days
        now = datetime.now()
        updated: Dict[str, Any] = {}
        invalid: Dict[str, str] = {}

        for dotted_key, raw_val in patches.items():
            meta = deep_get_fn(args_schema, keys=dotted_key, default={})
            if not isinstance(meta, dict):
                continue

            valuetype = meta.get("valuetype")
            default_val = meta.get("value")
            validate_rule = meta.get("validate")

            try:
                parsed = parse_config_value(raw_val, valuetype)
            except (ValueError, TypeError):
                invalid[dotted_key] = f"Invalid {valuetype or 'value'}"
                continue

            if parsed is None:
                parsed = default_val

            if dotted_key.endswith("un") and isinstance(parsed, str) and RE_DATETIME.match(parsed):
                dt = datetime.strptime(parsed, "%Y-%m-%d %H:%M:%S")
                if now - dt > timedelta(days=31):
                    parsed = ""

            if validate_rule == "datetime" and parsed != "":
                if not isinstance(parsed, str) or not RE_DATETIME.match(parsed):
                    invalid[dotted_key] = "Expected YYYY-MM-DD HH:MM:SS"
                    continue
            elif isinstance(validate_rule, str) and validate_rule:
                if not re.fullmatch(validate_rule, str(parsed)):
                    invalid[dotted_key] = f"Mismatch /{validate_rule}/"
                    continue

            deep_set_fn(data, keys=dotted_key, value=parsed)
            updated[dotted_key] = parsed

            for cb_key, cb_val in cu.save_callback(dotted_key, parsed):
                deep_set_fn(data, keys=cb_key, value=cb_val)
                updated[cb_key] = cb_val

        if updated:
            cu.write_file(name, data, mod_name=mod)

        return _json_response({"updated": updated, "invalid": invalid})

    async def api_get_scheduler(request: Request) -> Response:
        err = _require_auth(request)
        if err:
            return err
        name = request.path_params["name"]
        pm = process_manager_cls.get_manager(name)
        cfg = config_cls(name, task=None)
        result = cfg.get_next_task()
        if isinstance(result, tuple) and len(result) == 2:
            pending, waiting = result
        else:
            pending = getattr(cfg, "pending_task", [])
            waiting = getattr(cfg, "waiting_task", [])

        def _serialize(func: Any) -> Dict[str, Any]:
            return {
                "command": func.command,
                "next_run": str(func.next_run),
            }

        running = [_serialize(pending[0])] if (pm.alive and pending) else []
        pending_list = [_serialize(f) for f in (pending[1:] if (pm.alive and pending) else pending)]
        waiting_list = [_serialize(f) for f in waiting]

        return _json_response(
            {
                "state": pm.state,
                "running": running,
                "pending": pending_list,
                "waiting": waiting_list,
            }
        )

    async def api_download_logs(request: Request) -> Response:
        err = _require_auth(request)
        if err:
            return err
        name = request.path_params["name"]
        _, items = hub.get_snapshot(name, limit=0)
        lines = [f"{item['ts']} | {item['level']} | {item['msg']}" for item in items]
        return PlainTextResponse(
            "\n".join(lines),
            headers={"Content-Disposition": f'attachment; filename="{name}_log.txt"'},
        )

    async def api_clear_logs(request: Request) -> Response:
        err = _require_auth(request)
        if err:
            return err
        name = request.path_params["name"]
        hub.clear(name)
        return JSONResponse({"ok": True})

    def _format_commit(row: Any) -> Optional[Dict[str, str]]:
        if not row or not isinstance(row, (list, tuple)) or len(row) < 4 or not row[0]:
            return None
        return {
            "sha1": str(row[0]),
            "author": str(row[1] or ""),
            "time": str(row[2] or ""),
            "message": str(row[3] or ""),
        }

    def _build_updater_payload() -> Dict[str, Any]:
        if hasattr(updater, "get_snapshot"):
            return updater.get_snapshot()

        state_val = getattr(updater, "state", 0)
        has_update = bool(getattr(updater, "has_update", False)) or state_val == 1
        branch = getattr(updater, "Branch", "master")
        repo = getattr(updater, "Repository", "https://github.com/LmeSzinc/AzurLaneAutoScript")
        local_commit = None
        upstream_commit = None
        history: List[Dict[str, str]] = []
        behind_commits: List[Dict[str, str]] = []

        if hasattr(updater, "get_commit"):
            try:
                local_commit = _format_commit(updater.get_commit(short_sha1=True))
                upstream_commit = _format_commit(updater.get_commit(f"origin/{branch}", short_sha1=True))
                raw_history = updater.get_commit(f"origin/{branch}", n=15, short_sha1=True)
                if isinstance(raw_history, list):
                    history = [c for c in (_format_commit(r) for r in raw_history) if c is not None]
                raw_behind = updater.get_commit(f"HEAD..origin/{branch}", n=20, short_sha1=True)
                if isinstance(raw_behind, list):
                    behind_commits = [c for c in (_format_commit(r) for r in raw_behind) if c is not None]
            except Exception:
                pass

        behind_count = len(behind_commits)
        if behind_count > 0:
            has_update = True
            summary = f"上游有 {behind_count} 条新推送待更新：" + "；".join(
                c["message"] for c in behind_commits[:3]
            )
        elif local_commit and upstream_commit and local_commit["sha1"] != upstream_commit["sha1"]:
            summary = f"本地 {local_commit['sha1']} 与上游 {upstream_commit['sha1']} 存在差异。"
        else:
            summary = "当前已是最新提交。"

        return {
            "state": state_val,
            "has_update": has_update,
            "app_version": fe_updater.current_version,
            "branch": branch,
            "repository": repo,
            "local": local_commit,
            "upstream": upstream_commit,
            "behind_count": behind_count,
            "summary": summary,
            "history": history,
            "can_apply_update": hasattr(updater, "run_update"),
            "error": None,
        }

    async def api_updater_status(request: Request) -> Response:
        err = _require_auth(request)
        if err:
            return err
        return JSONResponse(_build_updater_payload())

    async def api_updater_action(request: Request) -> Response:
        err = _require_auth(request)
        if err:
            return err
        action = request.path_params["action"]
        loop = asyncio.get_event_loop()
        if action == "check" and hasattr(updater, "check_update"):
            await loop.run_in_executor(None, updater.check_update)
        elif action == "run" and hasattr(updater, "run_update"):
            await loop.run_in_executor(None, updater.run_update)
            _clear_update_event()
        elif action == "cancel" and hasattr(updater, "cancel"):
            await loop.run_in_executor(None, updater.cancel)
        return JSONResponse(_build_updater_payload())

    async def api_frontend_updater_status(request: Request) -> Response:
        err = _require_auth(request)
        if err:
            return err
        return JSONResponse(fe_updater.get_status())

    async def api_frontend_updater_config(request: Request) -> Response:
        err = _require_auth(request)
        if err:
            return err
        body = await request.json()
        raw_repo = str(body["repository"]) if "repository" in body else None
        auto_update = bool(body["auto_update"]) if "auto_update" in body else None
        res = fe_updater.set_config(raw_repo=raw_repo, auto_update=auto_update)
        auto_update_state["enabled"] = bool(enable_auto_update and fe_updater.auto_update)
        return JSONResponse(res)

    async def api_auto_update_status(request: Request) -> Response:
        err = _require_auth(request)
        if err:
            return err
        return JSONResponse(dict(auto_update_state))

    async def api_frontend_updater_check(request: Request) -> Response:
        err = _require_auth(request)
        if err:
            return err
        raw_repo: Optional[str] = None
        try:
            body = await request.json()
            if isinstance(body, dict) and "repository" in body:
                raw_repo = str(body.get("repository", ""))
        except Exception:
            pass
        loop = asyncio.get_event_loop()
        res = await loop.run_in_executor(None, lambda: fe_updater.check_update(raw_repo))
        return JSONResponse(res)

    async def api_frontend_updater_apply(request: Request) -> Response:
        err = _require_auth(request)
        if err:
            return err
        loop = asyncio.get_event_loop()
        res = await loop.run_in_executor(None, fe_updater.apply_update)
        return JSONResponse(res)

    async def ws_instance(websocket: WebSocket) -> None:
        password = getattr(state.deploy_config, "Password", None)
        if password and websocket.query_params.get("token") != str(password):
            await websocket.close(code=1008)
            return

        name = websocket.path_params["name"]
        await websocket.accept()
        hub.subscribe(name, websocket)
        try:
            state_val, logs = hub.get_snapshot(name, limit=1000)
            await websocket.send_json({"type": "snapshot", "state": state_val, "logs": logs})
            while True:
                # Keep socket open; allow client ping/clear messages
                msg = await websocket.receive_text()
                if msg == "ping":
                    await websocket.send_text("pong")
        except WebSocketDisconnect:
            pass
        finally:
            hub.unsubscribe(name, websocket)

    routes: List[Any] = [
        Route("/api/system", api_system_info, methods=["GET"]),
        Route("/api/system/shutdown", api_system_shutdown, methods=["POST"]),
        Route("/api/auth/verify", api_auth_verify, methods=["POST"]),
        Route("/api/instances", api_list_instances, methods=["GET"]),
        Route("/api/instances", api_create_instance, methods=["POST"]),
        Route("/api/instances/import", api_import_instance, methods=["POST"]),
        Route("/api/instances/{name}", api_delete_instance, methods=["DELETE"]),
        Route("/api/instances/{name}/start", api_start_instance, methods=["POST"]),
        Route("/api/instances/{name}/stop", api_stop_instance, methods=["POST"]),
        Route("/api/instances/{name}/export", api_export_instance, methods=["GET"]),
        Route("/api/instances/{name}/config", api_get_config, methods=["GET"]),
        Route("/api/instances/{name}/config", api_patch_config, methods=["PATCH"]),
        Route("/api/instances/{name}/scheduler", api_get_scheduler, methods=["GET"]),
        Route("/api/instances/{name}/logs/download", api_download_logs, methods=["GET"]),
        Route("/api/instances/{name}/logs/clear", api_clear_logs, methods=["POST"]),
        Route("/api/meta/schema", api_get_schema, methods=["GET"]),
        Route("/api/updater", api_updater_status, methods=["GET"]),
        Route("/api/updater/auto-status", api_auto_update_status, methods=["GET"]),
        Route("/api/updater/frontend", api_frontend_updater_status, methods=["GET"]),
        Route("/api/updater/frontend/config", api_frontend_updater_config, methods=["POST"]),
        Route("/api/updater/frontend/check", api_frontend_updater_check, methods=["POST"]),
        Route("/api/updater/frontend/apply", api_frontend_updater_apply, methods=["POST"]),
        Route("/api/updater/{action}", api_updater_action, methods=["POST"]),
        WebSocketRoute("/ws/instances/{name}", ws_instance),
    ]

    dist_path = Path(dist_dir)
    if dist_path.exists():
        assets_path = dist_path / "assets"
        if assets_path.exists():
            routes.append(Mount("/assets", app=StaticFiles(directory=str(assets_path)), name="assets"))

        dist_root = dist_path.resolve()

        async def spa_fallback(request: Request) -> Response:
            rel_path = request.path_params.get("path", "").lstrip("/")
            if rel_path:
                candidate = (dist_root / rel_path).resolve()
                if os.path.commonpath([str(candidate), str(dist_root)]) == str(dist_root) and candidate.is_file():
                    return FileResponse(candidate)
            index_file = dist_root / "index.html"
            if index_file.exists():
                return FileResponse(index_file)
            return PlainTextResponse("ALAS Lite UI build not found.", status_code=404)

        routes.append(Route("/{path:path}", spa_fallback, methods=["GET"]))

    async def _run_startup_auto_update() -> None:
        try:
            if auto_update_delay > 0:
                await asyncio.sleep(auto_update_delay)

            if not fe_updater.auto_update:
                auto_update_state["enabled"] = False
                auto_update_state["core_status"] = "skipped"
                auto_update_state["frontend_status"] = "skipped"
                return

            loop = asyncio.get_event_loop()

            # 1. Check & auto-update ALAS core
            if hasattr(updater, "check_update") and hasattr(updater, "run_update") and hasattr(updater, "update"):
                auto_update_state["core_status"] = "checking"
                try:
                    await loop.run_in_executor(None, updater.check_update)
                    if getattr(updater, "state", 0) == 1:
                        any_running = any(
                            getattr(process_manager_cls.get_manager(name), "alive", False)
                            for name in alas_instance_fn()
                        )
                        if any_running:
                            auto_update_state["core_status"] = "skipped"
                            auto_update_state["core_message"] = "已有实例运行中，跳过自动更新 ALAS 本体。"
                        else:
                            auto_update_state["core_status"] = "updating"
                            await loop.run_in_executor(None, updater.run_update)
                            st = getattr(updater, "state", 0)
                            _clear_update_event()
                            if st in ("finish", 0, "reload"):
                                schema_etag_cache.clear()
                                auto_update_state["core_status"] = "updated"
                                auto_update_state["core_message"] = "ALAS 本体已自动更新至最新版本。"
                            else:
                                auto_update_state["core_status"] = "failed"
                                auto_update_state["core_message"] = "ALAS 本体自动更新失败，请查看更新器详情。"
                    else:
                        auto_update_state["core_status"] = "up_to_date"
                except Exception as exc:
                    auto_update_state["core_status"] = "failed"
                    auto_update_state["core_message"] = f"ALAS 本体自动检查失败：{exc}"
            else:
                auto_update_state["core_status"] = "skipped"

            # 2. Check & auto-update ALAS-Lite frontend & shell
            if fe_updater.repository:
                auto_update_state["frontend_status"] = "checking"
                try:
                    await loop.run_in_executor(None, fe_updater.check_update)
                    if fe_updater.should_auto_apply():
                        target_ver = fe_updater.latest_version or ""
                        fe_updater.mark_auto_applied(target_ver)
                        auto_update_state["frontend_status"] = "updating"
                        await loop.run_in_executor(None, fe_updater.apply_update)
                        if fe_updater.update_ready:
                            auto_update_state["frontend_status"] = "update_ready"
                            auto_update_state["frontend_message"] = (
                                f"ALAS Lite v{target_ver} 已就绪，正在自动替换并重启..."
                            )
                        else:
                            auto_update_state["frontend_status"] = "failed"
                            auto_update_state["frontend_message"] = fe_updater.error or "ALAS Lite 自动更新失败。"
                    elif fe_updater.has_update:
                        auto_update_state["frontend_status"] = "skipped"
                        auto_update_state["frontend_message"] = "近期已尝试自动更新，已跳过以避免重复重启。"
                    elif fe_updater.error:
                        auto_update_state["frontend_status"] = "failed"
                        auto_update_state["frontend_message"] = str(fe_updater.error)
                    else:
                        auto_update_state["frontend_status"] = "up_to_date"
                except Exception as exc:
                    auto_update_state["frontend_status"] = "failed"
                    auto_update_state["frontend_message"] = f"ALAS Lite 自动更新失败：{exc}"
            else:
                auto_update_state["frontend_status"] = "skipped"
        except asyncio.CancelledError:
            raise
        finally:
            auto_update_state["running"] = False

    async def _on_startup() -> None:
        nonlocal auto_update_task
        hub.start()
        if enable_auto_update:
            auto_update_task = asyncio.create_task(_run_startup_auto_update())

    async def _on_shutdown() -> None:
        if auto_update_task is not None and not auto_update_task.done():
            auto_update_task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await auto_update_task
        await hub.stop()
        loop = asyncio.get_event_loop()
        await loop.run_in_executor(None, _run_shutdown_hook)

    starlette_params = inspect.signature(Starlette.__init__).parameters
    if "on_startup" in starlette_params:
        app = Starlette(routes=routes, on_startup=[_on_startup], on_shutdown=[_on_shutdown])
    else:
        @contextlib.asynccontextmanager
        async def lifespan(_app: Starlette) -> AsyncIterator[None]:
            await _on_startup()
            try:
                yield
            finally:
                await _on_shutdown()

        app = Starlette(routes=routes, lifespan=lifespan)

    app.add_middleware(LiteCacheMiddleware)
    return app
