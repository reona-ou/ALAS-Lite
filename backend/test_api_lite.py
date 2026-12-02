from __future__ import annotations

import io
import json
import sys
import zipfile
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Dict, List

import pytest
from rich.text import Text
from starlette.testclient import TestClient

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.api_lite import create_lite_app
from backend.frontend_updater import FrontendUpdater
from backend.log_hub import LogHub, parse_log_entry

REF_ROOT = ROOT / "ref" / "AzurLaneAutoScript"
ARG_DIR = REF_ROOT / "module" / "config" / "argument"
I18N_DIR = REF_ROOT / "module" / "config" / "i18n"
TEMPLATE_FILE = REF_ROOT / "config" / "template.json"


def _deep_get(d: Dict[str, Any], keys: str, default: Any = None) -> Any:
    cur: Any = d
    for k in keys.split("."):
        if not isinstance(cur, dict) or k not in cur:
            return default
        cur = cur[k]
    return cur


def _deep_set(d: Dict[str, Any], keys: str, value: Any) -> None:
    parts = keys.split(".")
    cur: Any = d
    for p in parts[:-1]:
        if p not in cur or not isinstance(cur[p], dict):
            cur[p] = {}
        cur = cur[p]
    cur[parts[-1]] = value


class FakeProcessManager:
    _instances: Dict[str, "FakeProcessManager"] = {}

    def __init__(self, name: str) -> None:
        self.config_name = name
        self.alive = False
        self.renderables: List[Any] = []
        self.renderables_max_length = 400
        self.renderables_reduce_length = 80

    @classmethod
    def get_manager(cls, name: str) -> "FakeProcessManager":
        if name not in cls._instances:
            cls._instances[name] = cls(name)
        return cls._instances[name]

    @property
    def state(self) -> int:
        if self.alive:
            return 1
        if not self.renderables:
            return 2
        last = str(self.renderables[-1]).strip()
        if last.endswith("Reason: Manual stop") or last.endswith("Reason: Finish"):
            return 2
        if last.endswith("Reason: Update"):
            return 4
        return 3

    def start(self, func: Any = None, ev: Any = None) -> None:
        self.alive = True
        self.renderables.append(Text("2026-12-01 20:10:00.000 | INFO | Started fake ALAS"))

    def stop(self) -> None:
        self.alive = False
        self.renderables.append(f"[{self.config_name}] exited. Reason: Manual stop\n")


def test_log_hub_parses_rich_and_handles_trimming() -> None:
    FakeProcessManager._instances.clear()
    pm = FakeProcessManager.get_manager("alas")
    hub = LogHub(get_manager=FakeProcessManager.get_manager, ring_maxlen=1000)

    # Simulate 390 renderables without sentinel (stopped abnormally -> state=3)
    for i in range(390):
        pm.renderables.append(Text(f"2026-12-01 20:00:00.000 | INFO | line {i}"))
    state1, snap1 = hub.get_snapshot("alas")
    assert state1 == 3
    assert len(snap1) == 390

    # Trim 80 and add 20 new lines
    pm.renderables = pm.renderables[80:]
    for i in range(390, 410):
        pm.renderables.append(Text(f"2026-12-01 20:00:01.000 | WARNING | line {i}"))

    _, snap2 = hub.get_snapshot("alas")
    assert len(snap2) == 410
    assert snap2[-1]["level"] == "WARNING"
    assert snap2[-1]["msg"] == "line 409"

    sentinel = parse_log_entry(999, "[alas] exited. Reason: Manual stop\n")
    assert sentinel["sentinel"] == "Manual stop"


def test_api_lite_endpoints_and_websocket(tmp_path: Path) -> None:
    FakeProcessManager._instances.clear()
    cfg_dir = tmp_path / "config"
    cfg_dir.mkdir(parents=True)
    template_data = json.loads(TEMPLATE_FILE.read_text(encoding="utf-8"))
    (cfg_dir / "alas.json").write_text(json.dumps(template_data), encoding="utf-8")

    def filepath_config(name: str, mod: str = "alas") -> str:
        if name in ("template", "template-alas"):
            return str(TEMPLATE_FILE)
        return str(cfg_dir / f"{name}.json")

    def alas_instance() -> List[str]:
        return sorted(p.stem for p in cfg_dir.glob("*.json") if not p.stem.startswith("template"))

    class FakeConfig:
        def __init__(self, name: str, task: Any = None) -> None:
            self.data = json.loads((cfg_dir / f"{name}.json").read_text(encoding="utf-8"))
            self.pending_task: List[Any] = []
            self.waiting_task: List[Any] = []

        def get_next_task(self) -> None:
            self.pending_task = [SimpleNamespace(command="Main", next_run="2020-01-01 00:00:00")]
            self.waiting_task = [SimpleNamespace(command="Commission", next_run="2099-01-01 00:00:00")]

    class FakeUpdaterImpl:
        def config_update(self, data: Dict[str, Any]) -> Dict[str, Any]:
            return data

        def read_file(self, name: str) -> Dict[str, Any]:
            return json.loads((cfg_dir / f"{name}.json").read_text(encoding="utf-8"))

        def write_file(self, name: str, data: Dict[str, Any], mod_name: str = "alas") -> None:
            (cfg_dir / f"{name}.json").write_text(json.dumps(data, indent=2), encoding="utf-8")

        def save_callback(self, key: str, value: Any):
            if "Emotion" in key and "Value" in key:
                parts = key.split(".")
                parts[-1] = parts[-1].replace("Value", "Record")
                yield ".".join(parts), "2026-12-01 20:10:00"

    state_obj = SimpleNamespace(
        deploy_config=SimpleNamespace(Password=None, Language="zh-CN", Theme="default", EnableReload=False),
        electron=False,
    )
    updater_obj = SimpleNamespace(state=0, has_update=False, event=None)

    app = create_lite_app(
        process_manager_cls=FakeProcessManager,
        config_cls=FakeConfig,
        config_updater_cls=FakeUpdaterImpl,
        updater=updater_obj,
        state=state_obj,
        alas_instance_fn=alas_instance,
        alas_template_fn=lambda: ["template-alas"],
        get_config_mod_fn=lambda name: "alas",
        filepath_config_fn=filepath_config,
        filepath_args_fn=lambda name, mod="alas": str(ARG_DIR / f"{name}.json"),
        filepath_i18n_fn=lambda lang, mod="alas": str(I18N_DIR / f"{lang}.json"),
        read_file_fn=lambda p: json.loads(Path(p).read_text(encoding="utf-8")),
        write_file_fn=lambda p, d: Path(p).write_text(json.dumps(d, indent=2), encoding="utf-8"),
        deep_get_fn=_deep_get,
        deep_set_fn=_deep_set,
        dist_dir=ROOT / "dist",
    )

    with TestClient(app) as client:
        # 1. Instances & create validation
        r_list = client.get("/api/instances")
        assert r_list.status_code == 200
        assert r_list.json()["instances"][0]["name"] == "alas"

        assert client.post("/api/instances", json={"name": "template-bad"}).status_code == 400
        assert client.post("/api/instances", json={"name": "alas-2", "copy_from": "template-alas"}).status_code == 201
        assert client.delete("/api/instances/alas-2").status_code == 200

        # 2. Schema ETag + 304
        r_schema = client.get("/api/meta/schema?lang=zh-CN&mod=alas")
        assert r_schema.status_code == 200
        etag = r_schema.headers["ETag"]
        assert client.get("/api/meta/schema?lang=zh-CN&mod=alas", headers={"If-None-Match": etag}).status_code == 304

        # 3. PATCH config + save_callback + validation
        r_patch = client.patch(
            "/api/instances/alas/config",
            json={
                "patches": {
                    "Main.Emotion.Fleet1Value": 110,
                    "Main.Scheduler.NextRun": "not-a-datetime",
                }
            },
        )
        assert r_patch.status_code == 200
        body = r_patch.json()
        assert body["updated"]["Main.Emotion.Fleet1Value"] == 110
        assert body["updated"]["Main.Emotion.Fleet1Record"] == "2026-12-01 20:10:00"
        assert "Main.Scheduler.NextRun" in body["invalid"]

        # 4. Start/stop + scheduler + WebSocket snapshot & batch frame
        with client.websocket_connect("/ws/instances/alas") as ws:
            snap = ws.receive_json()
            assert snap["type"] == "snapshot"
            assert client.post("/api/instances/alas/start").json()["state"] == 1
            frame = ws.receive_json()
            assert frame["type"] == "frame"
            assert frame["state"] == 1
            assert "Started fake ALAS" in frame["logs"][0]["msg"]

        r_sched = client.get("/api/instances/alas/scheduler")
        assert r_sched.status_code == 200
        assert r_sched.json()["running"][0]["command"] == "Main"

        assert client.post("/api/instances/alas/stop").json()["state"] == 2

        # 5. Built dist/index.html served with no-cache
        r_index = client.get("/")
        assert r_index.status_code == 200
        assert "no-cache" in r_index.headers.get("cache-control", "")

        # 6. Export, import (including mod config), logs download & clear
        r_export = client.get("/api/instances/alas/export")
        assert r_export.status_code == 200
        r_imp = client.post(
            "/api/instances/import",
            json={"name": "alas-imported", "data": r_export.json()},
        )
        assert r_imp.status_code == 200
        r_imp_mod = client.post(
            "/api/instances/import",
            json={"name": "myalas.maa.json", "data": {"Alas": {"Emulator": {"Serial": "127.0.0.1:5555"}}}},
        )
        assert r_imp_mod.status_code == 200
        assert r_imp_mod.json()["name"] == "myalas.maa"
        assert r_imp_mod.json()["mod"] == "maa"

        r_upd = client.get("/api/updater")
        assert r_upd.status_code == 200
        assert "app_version" in r_upd.json()
        assert "summary" in r_upd.json()

        assert "Started fake ALAS" in client.get("/api/instances/alas/logs/download").text
        assert client.post("/api/instances/alas/logs/clear").status_code == 200


def test_api_lite_auth_guard(tmp_path: Path) -> None:
    FakeProcessManager._instances.clear()
    cfg_dir = tmp_path / "config"
    cfg_dir.mkdir(parents=True)
    (cfg_dir / "alas.json").write_text("{}", encoding="utf-8")

    state_obj = SimpleNamespace(
        deploy_config=SimpleNamespace(Password="secret123", Language="zh-CN", Theme="default", EnableReload=False),
        electron=False,
    )
    app = create_lite_app(
        process_manager_cls=FakeProcessManager,
        config_cls=lambda n, task=None: SimpleNamespace(data={}),
        config_updater_cls=object,
        updater=SimpleNamespace(state=0, has_update=False, event=None),
        state=state_obj,
        alas_instance_fn=lambda: ["alas"],
        alas_template_fn=lambda: ["template-alas"],
        get_config_mod_fn=lambda n: "alas",
        filepath_config_fn=lambda n, m="alas": str(cfg_dir / f"{n}.json"),
        filepath_args_fn=lambda n, m="alas": str(ARG_DIR / f"{n}.json"),
        filepath_i18n_fn=lambda l, m="alas": str(I18N_DIR / f"{l}.json"),
        read_file_fn=lambda p: json.loads(Path(p).read_text(encoding="utf-8")),
        write_file_fn=lambda p, d: Path(p).write_text(json.dumps(d), encoding="utf-8"),
        deep_get_fn=_deep_get,
        deep_set_fn=_deep_set,
        dist_dir=ROOT / "dist",
    )

    with TestClient(app) as client:
        assert client.get("/api/system").json()["auth_required"] is True
        assert client.get("/api/instances").status_code == 401
        assert client.post("/api/auth/verify", json={"password": "wrong"}).status_code == 401
        assert client.post("/api/auth/verify", json={"password": "secret123"}).status_code == 200
        assert client.get("/api/instances", headers={"X-ALAS-Token": "secret123"}).status_code == 200


def test_frontend_updater_routes(tmp_path: Path) -> None:
    cfg_dir = tmp_path / "config"
    schemas_dir = tmp_path / "schemas"
    dist_dir = tmp_path / "dist"
    cfg_dir.mkdir(parents=True)
    schemas_dir.mkdir(parents=True)
    dist_dir.mkdir(parents=True)
    (cfg_dir / "alas.json").write_text("{}", encoding="utf-8")
    (schemas_dir / "version.json").write_text(json.dumps({"app_version": "0.1.0"}), encoding="utf-8")
    (dist_dir / "index.html").write_text("<html></html>", encoding="utf-8")
    (tmp_path / "alas.py").write_text("# alas core", encoding="utf-8")

    # Build synthetic Overlay zip bytes in memory
    zip_buf = io.BytesIO()
    with zipfile.ZipFile(zip_buf, "w") as zf:
        zf.writestr("dist/index.html", "<html>v0.2.0</html>")
        zf.writestr("backend/api_lite.py", "# updated")
    zip_bytes = zip_buf.getvalue()

    release_payload = {
        "tag_name": "v0.2.0",
        "name": "ALAS-Lite v0.2.0",
        "body": "Add frontend self-updater.",
        "html_url": "https://github.com/tester/ALAS-Lite/releases/tag/v0.2.0",
        "published_at": "2026-12-01T14:00:00Z",
        "assets": [
            {
                "name": "ALAS-Lite-Full.zip",
                "browser_download_url": "https://example.invalid/ALAS-Lite-Full.zip",
                "size": 500000000,
            },
            {
                "name": "ALAS-Lite-Overlay.zip",
                "browser_download_url": "https://example.invalid/ALAS-Lite-Overlay.zip",
                "size": len(zip_bytes),
            },
        ],
    }

    def fake_http_get(url: str, timeout: int = 10) -> bytes:
        if "releases/latest" in url:
            return json.dumps(release_payload).encode("utf-8")
        if url.endswith("ALAS-Lite-Overlay.zip"):
            return zip_bytes
        raise AssertionError(f"Unexpected URL: {url}")

    applied: List[tuple] = []

    def fake_spawn(staged: Path, dest: Path, relaunch: bool) -> None:
        applied.append((staged, dest, relaunch, (staged / "dist" / "index.html").read_text(encoding="utf-8")))

    fe_upd = FrontendUpdater(tmp_path, http_get_fn=fake_http_get, spawn_apply_fn=fake_spawn)
    state_obj = SimpleNamespace(
        deploy_config=SimpleNamespace(Password=None, Language="zh-CN", Theme="default", EnableReload=False),
        electron=False,
    )
    app = create_lite_app(
        process_manager_cls=FakeProcessManager,
        config_cls=lambda n, task=None: SimpleNamespace(data={}),
        config_updater_cls=object,
        updater=SimpleNamespace(state=0, has_update=False, event=None),
        state=state_obj,
        alas_instance_fn=lambda: ["alas"],
        alas_template_fn=lambda: ["template-alas"],
        get_config_mod_fn=lambda n: "alas",
        filepath_config_fn=lambda n, m="alas": str(cfg_dir / f"{n}.json"),
        filepath_args_fn=lambda n, m="alas": str(ARG_DIR / f"{n}.json"),
        filepath_i18n_fn=lambda l, m="alas": str(I18N_DIR / f"{l}.json"),
        read_file_fn=lambda p: json.loads(Path(p).read_text(encoding="utf-8")),
        write_file_fn=lambda p, d: Path(p).write_text(json.dumps(d), encoding="utf-8"),
        deep_get_fn=_deep_get,
        deep_set_fn=_deep_set,
        dist_dir=dist_dir,
        frontend_updater=fe_upd,
    )

    with TestClient(app) as client:
        assert client.get("/api/updater/frontend").json()["mode"] == "full"
        r_cfg = client.post(
            "/api/updater/frontend/config",
            json={"repository": "https://github.com/tester/ALAS-Lite.git"},
        )
        assert r_cfg.status_code == 200
        assert r_cfg.json()["repository"] == "tester/ALAS-Lite"

        r_chk = client.post("/api/updater/frontend/check", json={})
        assert r_chk.status_code == 200
        chk = r_chk.json()
        assert chk["has_update"] is True
        assert chk["latest_version"] == "0.2.0"
        assert chk["asset_name"] == "ALAS-Lite-Overlay.zip"
        assert chk["can_apply_update"] is True

        r_apply = client.post("/api/updater/frontend/apply", json={})
        assert r_apply.status_code == 200
        assert r_apply.json()["update_ready"] is True
        assert len(applied) == 1
        assert applied[0][3] == "<html>v0.2.0</html>"


def test_frontend_updater_migration_and_startup_auto_update(tmp_path: Path) -> None:
    import time

    cfg_dir = tmp_path / "config"
    schemas_dir = tmp_path / "schemas"
    dist_dir = tmp_path / "dist"
    cfg_dir.mkdir(parents=True)
    schemas_dir.mkdir(parents=True)
    dist_dir.mkdir(parents=True)
    (cfg_dir / "alas.json").write_text("{}", encoding="utf-8")
    # Simulate legacy config/lite_updater.json that previously polluted alas_instance()
    (cfg_dir / "lite_updater.json").write_text(
        json.dumps({"repository": "tester/ALAS-Lite"}), encoding="utf-8"
    )
    (schemas_dir / "version.json").write_text(json.dumps({"app_version": "0.1.0"}), encoding="utf-8")
    (dist_dir / "index.html").write_text("<html></html>", encoding="utf-8")

    zip_buf = io.BytesIO()
    with zipfile.ZipFile(zip_buf, "w") as zf:
        zf.writestr("dist/index.html", "<html>v0.2.0</html>")
        # Intentionally older app_version inside zip to test _sync_staged_version
        zf.writestr("schemas/version.json", json.dumps({"app_version": "0.1.0"}))
    zip_bytes = zip_buf.getvalue()

    release_payload = {
        "tag_name": "v0.2.0",
        "name": "ALAS-Lite v0.2.0",
        "body": "Auto update test",
        "assets": [
            {
                "name": "ALAS-Lite-Overlay.zip",
                "browser_download_url": "https://example.invalid/ALAS-Lite-Overlay.zip",
                "size": len(zip_bytes),
            }
        ],
    }

    def fake_http_get(url: str, timeout: int = 10) -> bytes:
        if "releases/latest" in url:
            return json.dumps(release_payload).encode("utf-8")
        if url.endswith("ALAS-Lite-Overlay.zip"):
            return zip_bytes
        raise AssertionError(f"Unexpected URL: {url}")

    staged_versions: List[str] = []

    def fake_spawn(staged: Path, dest: Path, relaunch: bool) -> None:
        vdata = json.loads((staged / "schemas" / "version.json").read_text(encoding="utf-8"))
        staged_versions.append(vdata["app_version"])

    fe_upd = FrontendUpdater(tmp_path, http_get_fn=fake_http_get, spawn_apply_fn=fake_spawn)
    # Legacy file must have been migrated to config/alas_lite/updater.json and removed
    assert not (cfg_dir / "lite_updater.json").exists()
    assert (cfg_dir / "alas_lite" / "updater.json").exists()
    assert fe_upd.repository == "tester/ALAS-Lite"
    assert fe_upd.auto_update is True

    class FakeCoreUpdater:
        def __init__(self) -> None:
            self.state: Any = 0
            self.has_update = False
            self.checked = False
            self.updated = False

        def check_update(self) -> None:
            self.checked = True
            self.state = 1
            self.has_update = True

        def update(self) -> bool:
            return True

        def run_update(self) -> None:
            self.updated = True
            self.state = "finish"
            self.has_update = False

    core_upd = FakeCoreUpdater()
    state_obj = SimpleNamespace(
        deploy_config=SimpleNamespace(Password=None, Language="zh-CN", Theme="default", EnableReload=False),
        electron=False,
    )
    app = create_lite_app(
        process_manager_cls=FakeProcessManager,
        config_cls=lambda n, task=None: SimpleNamespace(data={}),
        config_updater_cls=object,
        updater=core_upd,
        state=state_obj,
        alas_instance_fn=lambda: ["alas"],
        alas_template_fn=lambda: ["template-alas"],
        get_config_mod_fn=lambda n: "alas",
        filepath_config_fn=lambda n, m="alas": str(cfg_dir / f"{n}.json"),
        filepath_args_fn=lambda n, m="alas": str(ARG_DIR / f"{n}.json"),
        filepath_i18n_fn=lambda l, m="alas": str(I18N_DIR / f"{l}.json"),
        read_file_fn=lambda p: json.loads(Path(p).read_text(encoding="utf-8")),
        write_file_fn=lambda p, d: Path(p).write_text(json.dumps(d), encoding="utf-8"),
        deep_get_fn=_deep_get,
        deep_set_fn=_deep_set,
        dist_dir=dist_dir,
        frontend_updater=fe_upd,
        enable_auto_update=True,
        auto_update_delay=0.0,
    )

    with TestClient(app) as client:
        deadline = time.time() + 3.0
        auto_st = {}
        while time.time() < deadline:
            auto_st = client.get("/api/updater/auto-status").json()
            if not auto_st.get("running"):
                break
            time.sleep(0.05)

        assert core_upd.checked is True
        assert core_upd.updated is True
        assert auto_st["core_status"] == "updated"
        assert auto_st["frontend_status"] == "update_ready"
        assert staged_versions == ["0.2.0"]
        # Loop guard should prevent immediate second auto-apply for the same version
        assert fe_upd.should_auto_apply() is False

        cfg_res = client.post("/api/updater/frontend/config", json={"auto_update": False})
        assert cfg_res.status_code == 200
        assert cfg_res.json()["auto_update"] is False


def test_system_shutdown_stops_instances_and_runs_hook(tmp_path: Path) -> None:
    FakeProcessManager._instances.clear()
    cfg_dir = tmp_path / "config"
    cfg_dir.mkdir(parents=True)
    (cfg_dir / "alas.json").write_text("{}", encoding="utf-8")

    pm = FakeProcessManager.get_manager("alas")
    pm.start()
    assert pm.alive is True

    shutdown_calls: List[int] = []
    state_obj = SimpleNamespace(
        deploy_config=SimpleNamespace(Password=None, Language="zh-CN", Theme="default", EnableReload=False),
        electron=False,
    )
    app = create_lite_app(
        process_manager_cls=FakeProcessManager,
        config_cls=lambda n, task=None: SimpleNamespace(data={}),
        config_updater_cls=object,
        updater=SimpleNamespace(state=0, has_update=False, event=None),
        state=state_obj,
        alas_instance_fn=lambda: ["alas"],
        alas_template_fn=lambda: ["template-alas"],
        get_config_mod_fn=lambda n: "alas",
        filepath_config_fn=lambda n, m="alas": str(cfg_dir / f"{n}.json"),
        filepath_args_fn=lambda n, m="alas": str(ARG_DIR / f"{n}.json"),
        filepath_i18n_fn=lambda l, m="alas": str(I18N_DIR / f"{l}.json"),
        read_file_fn=lambda p: json.loads(Path(p).read_text(encoding="utf-8")),
        write_file_fn=lambda p, d: Path(p).write_text(json.dumps(d), encoding="utf-8"),
        deep_get_fn=_deep_get,
        deep_set_fn=_deep_set,
        dist_dir=ROOT / "dist",
        on_shutdown_fn=lambda: shutdown_calls.append(1),
    )

    with TestClient(app) as client:
        res = client.post("/api/system/shutdown")
        assert res.status_code == 200
        assert res.json() == {"ok": True}
        assert pm.alive is False
        assert len(shutdown_calls) == 1

    # Lifespan exit must not double-run the shutdown hook
    assert len(shutdown_calls) == 1
