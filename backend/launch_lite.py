"""Drop-in & standalone launcher for ALAS Lite WebUI.

Automatically detects whether full AzurLaneAutoScript core modules exist in
the current directory:
- If `alas.py` and `module/webui/process_manager.py` exist, attaches to real ALAS
  ProcessManager, AzurLaneConfig, ConfigUpdater, and Updater.
- Otherwise falls back to Standalone mode using bundled schemas/.
"""

from __future__ import annotations

import argparse
import asyncio
import atexit
import os
import subprocess
import sys
import threading
import time
import urllib.request
import webbrowser
from pathlib import Path
from typing import Optional

import uvicorn

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
os.chdir(ROOT)


def release_adb(root: Path = ROOT, deploy_cfg: Optional[dict] = None) -> None:
    """Stop the ADB server started by ALAS so adb.exe locks and ports are released on exit."""
    candidates = []
    if deploy_cfg and deploy_cfg.get("AdbExecutable"):
        raw = str(deploy_cfg["AdbExecutable"]).strip()
        if raw:
            p = Path(raw)
            candidates.append(p if p.is_absolute() else (root / p))

    candidates.append(
        root / "toolkit" / "Lib" / "site-packages" / "adbutils" / "binaries" / "adb.exe"
    )
    candidates.append(root / "toolkit" / "adb.exe")

    creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    seen = set()
    for candidate in candidates:
        try:
            resolved = str(candidate.resolve())
        except Exception:
            resolved = str(candidate)
        if resolved in seen or not candidate.is_file():
            continue
        seen.add(resolved)
        try:
            subprocess.run(
                [resolved, "kill-server"],
                cwd=str(root),
                timeout=2,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                creationflags=creationflags,
            )
            return
        except Exception:
            pass

    try:
        import adbutils  # type: ignore

        adbutils.adb.server_kill()
    except Exception:
        pass


def has_alas_core(root: Path = ROOT) -> bool:
    return (root / "alas.py").exists() and (root / "module" / "webui" / "process_manager.py").exists()


def _ensure_first_run_deploy(root: Path) -> None:
    cfg_dir = root / "config"
    deploy_file = cfg_dir / "deploy.yaml"
    if deploy_file.exists():
        return
    tpl_file = cfg_dir / "deploy.template.yaml"
    if tpl_file.exists():
        text = tpl_file.read_text(encoding="utf-8", errors="ignore")
        text = text.replace("WebuiHost: 0.0.0.0", "WebuiHost: 127.0.0.1")
        text = text.replace("Language: en-US", "Language: zh-CN")
        deploy_file.write_text(text, encoding="utf-8")


def build_alas_lite_app(
    dist_dir: Optional[Path] = None,
    force_standalone: bool = False,
    enable_auto_update: bool = False,
):
    from backend.standalone_runtime import create_standalone_app, read_deploy_settings

    resolved_dist = dist_dir or (ROOT / "dist")
    if not force_standalone and has_alas_core(ROOT):
        _ensure_first_run_deploy(ROOT)
    deploy_cfg = read_deploy_settings(ROOT / "config" / "deploy.yaml")

    if force_standalone or not has_alas_core(ROOT):
        return (
            create_standalone_app(
                ROOT,
                deploy_cfg,
                resolved_dist,
                enable_auto_update=enable_auto_update,
            ),
            deploy_cfg,
        )

    if sys.platform.startswith("win") and hasattr(asyncio, "WindowsProactorEventLoopPolicy"):
        asyncio.set_event_loop_policy(asyncio.WindowsProactorEventLoopPolicy())

    from deploy.atomic import atomic_failure_cleanup
    from module.config.config import AzurLaneConfig
    from module.config.config_updater import ConfigUpdater
    from module.config.deep import deep_get, deep_set
    from module.config.utils import (
        alas_instance,
        alas_template,
        filepath_args,
        filepath_config,
        filepath_i18n,
        read_file,
        write_file,
    )
    from module.submodule.utils import get_config_mod
    from module.webui.lang import reload as reload_lang
    from module.webui.process_manager import ProcessManager
    from module.webui.setting import State
    from module.webui.updater import updater

    atomic_failure_cleanup("./config")
    State.init()
    reload_lang()
    has_any_instance = any(
        not p.name.startswith("template") and p.stem not in {"lite_updater", "shell_settings"}
        for p in (ROOT / "config").glob("*.json")
    )
    if not has_any_instance and (ROOT / "config" / "template.json").exists():
        write_file(filepath_config("alas"), ConfigUpdater().config_update(read_file(filepath_config("template"))))
    if getattr(updater, "event", None) is None and getattr(State, "manager", None) is not None:
        updater.event = State.manager.Event()

    cleaned_up = False

    def _cleanup_alas() -> None:
        nonlocal cleaned_up
        if cleaned_up:
            return
        cleaned_up = True
        for pm in list(ProcessManager._processes.values()):
            try:
                pm.stop()
            except Exception:
                pass
        try:
            State.clearup()
        except Exception:
            pass
        release_adb(ROOT, deploy_cfg)

    atexit.register(_cleanup_alas)

    from backend.api_lite import create_lite_app

    app = create_lite_app(
        process_manager_cls=ProcessManager,
        config_cls=AzurLaneConfig,
        config_updater_cls=ConfigUpdater,
        updater=updater,
        state=State,
        alas_instance_fn=alas_instance,
        alas_template_fn=alas_template,
        get_config_mod_fn=get_config_mod,
        filepath_config_fn=filepath_config,
        filepath_args_fn=filepath_args,
        filepath_i18n_fn=filepath_i18n,
        read_file_fn=read_file,
        write_file_fn=write_file,
        deep_get_fn=deep_get,
        deep_set_fn=deep_set,
        dist_dir=resolved_dist,
        enable_auto_update=enable_auto_update,
        on_shutdown_fn=_cleanup_alas,
    )
    return app, deploy_cfg


def _open_browser_when_ready(url: str) -> None:
    def _wait() -> None:
        for _ in range(60):
            try:
                with urllib.request.urlopen(f"{url}/api/system", timeout=1) as resp:
                    if resp.status == 200:
                        webbrowser.open(url)
                        return
            except Exception:
                time.sleep(0.2)

    threading.Thread(target=_wait, daemon=True).start()


def main() -> None:
    parser = argparse.ArgumentParser(description="ALAS Lite WebUI Launcher")
    parser.add_argument("--host", type=str, default=None)
    parser.add_argument("-p", "--port", type=int, default=None)
    parser.add_argument("-k", "--key", type=str, default=None)
    parser.add_argument("--ssl-key", type=str, default=None)
    parser.add_argument("--ssl-cert", type=str, default=None)
    parser.add_argument("--dist", type=str, default=str(ROOT / "dist"))
    parser.add_argument("--standalone", action="store_true")
    parser.add_argument("--no-auto-update", action="store_true")
    parser.add_argument("--open-browser", action="store_true")
    parser.add_argument("--run", nargs="+", default=None)
    args, _ = parser.parse_known_args()

    auto_update_enabled = (
        not args.no_auto_update
        and os.environ.get("ALAS_DISABLE_AUTO_UPDATE") != "1"
    )
    app, deploy_cfg = build_alas_lite_app(
        dist_dir=Path(args.dist),
        force_standalone=args.standalone,
        enable_auto_update=auto_update_enabled,
    )

    host = args.host or deploy_cfg.get("WebuiHost") or "127.0.0.1"
    port = args.port or int(deploy_cfg.get("WebuiPort") or 22267)
    ssl_key = args.ssl_key or deploy_cfg.get("WebuiSSLKey")
    ssl_cert = args.ssl_cert or deploy_cfg.get("WebuiSSLCert")

    if args.open_browser:
        connect_host = "127.0.0.1" if host in ("0.0.0.0", "::") else host
        scheme = "https" if (ssl_key and ssl_cert) else "http"
        _open_browser_when_ready(f"{scheme}://{connect_host}:{port}")

    uvicorn_kwargs = {"host": host, "port": port}
    if ssl_key and ssl_cert:
        uvicorn_kwargs["ssl_keyfile"] = ssl_key
        uvicorn_kwargs["ssl_certfile"] = ssl_cert

    uvicorn.run(app, **uvicorn_kwargs)


if __name__ == "__main__":
    main()
