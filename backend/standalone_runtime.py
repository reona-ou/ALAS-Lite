"""Standalone fallback runtime & zero-dependency deploy.yaml reader.

Used by backend.launch_lite when dist/ + backend/ are extracted standalone
without full AzurLaneAutoScript core modules present yet.
"""

from __future__ import annotations

import json
import re
import subprocess
import threading
import time
import urllib.request
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Dict, Iterable, List, Optional, Tuple

from rich.text import Text

RE_YAML_KV = re.compile(r"^\s*([A-Za-z0-9_]+)\s*:\s*(.*?)\s*$")


def read_deploy_settings(deploy_file: Path) -> Dict[str, Any]:
    """Parse Webui/Update settings from ALAS deploy.yaml without external deps."""
    defaults: Dict[str, Any] = {
        "WebuiHost": "127.0.0.1",
        "WebuiPort": 22267,
        "Password": None,
        "Language": "zh-CN",
        "Theme": "default",
        "WebuiSSLKey": None,
        "WebuiSSLCert": None,
        "EnableReload": False,
        "PythonExecutable": None,
        "GitExecutable": None,
        "AdbExecutable": None,
    }
    if not deploy_file.exists():
        return defaults

    for raw_line in deploy_file.read_text(encoding="utf-8", errors="ignore").splitlines():
        line = raw_line.split("#", 1)[0].rstrip()
        if not line.strip():
            continue
        m = RE_YAML_KV.match(line)
        if not m:
            continue
        key, val = m.group(1), m.group(2)
        if key not in defaults or val == "":
            continue
        if val.startswith(("'", '"')) and val.endswith(("'", '"')) and len(val) >= 2:
            val = val[1:-1]
        if val.lower() in ("null", "none", "~"):
            defaults[key] = None
        elif val.lower() == "true":
            defaults[key] = True
        elif val.lower() == "false":
            defaults[key] = False
        elif key == "WebuiPort":
            try:
                defaults[key] = int(val)
            except ValueError:
                pass
        else:
            defaults[key] = val
    return defaults


def resolve_schema_dirs(root: Path) -> Tuple[Path, Path, Path]:
    """Locate (arg_dir, i18n_dir, template_file) across ALAS, bundled schemas, or ref/."""
    candidates = [
        (
            root / "module" / "config" / "argument",
            root / "module" / "config" / "i18n",
            root / "config" / "template.json",
        ),
        (
            root / "schemas",
            root / "schemas" / "i18n",
            root / "schemas" / "template.json",
        ),
        (
            root / "ref" / "AzurLaneAutoScript" / "module" / "config" / "argument",
            root / "ref" / "AzurLaneAutoScript" / "module" / "config" / "i18n",
            root / "ref" / "AzurLaneAutoScript" / "config" / "template.json",
        ),
    ]
    for arg_dir, i18n_dir, tpl_file in candidates:
        if (arg_dir / "args.json").exists() and (arg_dir / "menu.json").exists():
            return arg_dir, i18n_dir, tpl_file
    raise FileNotFoundError(
        "Cannot locate ALAS schema files (menu.json / args.json) in module/, schemas/, or ref/."
    )


def deep_get(obj: Dict[str, Any], keys: str, default: Any = None) -> Any:
    cur: Any = obj
    for part in keys.split("."):
        if not isinstance(cur, dict) or part not in cur:
            return default
        cur = cur[part]
    return cur


def deep_set(obj: Dict[str, Any], keys: str, value: Any) -> None:
    parts = keys.split(".")
    cur: Any = obj
    for part in parts[:-1]:
        if part not in cur or not isinstance(cur[part], dict):
            cur[part] = {}
        cur = cur[part]
    cur[parts[-1]] = value


class StandaloneProcessManager:
    """Lightweight ProcessManager stand-in for standalone preview without ALAS core."""

    _instances: Dict[str, "StandaloneProcessManager"] = {}

    def __init__(self, name: str) -> None:
        self.config_name = name
        self.alive = False
        self.renderables: List[Any] = []
        self.renderables_max_length = 400
        self.renderables_reduce_length = 80
        self._stop_flag = threading.Event()
        self._thread: Optional[threading.Thread] = None

    @classmethod
    def get_manager(cls, name: str) -> "StandaloneProcessManager":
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

    def _append_log(self, level: str, msg: str) -> None:
        ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S.%f")[:-3]
        self.renderables.append(Text(f"{ts} | {level} | {msg}"))
        if len(self.renderables) >= self.renderables_max_length:
            self.renderables = self.renderables[self.renderables_reduce_length :]

    def _worker(self) -> None:
        self._append_log("INFO", f"[{self.config_name}] Standalone preview mode started")
        self._append_log("INFO", "ALAS core (alas.py) not installed yet; run Setup-ALAS-Core.bat for full emulator automation.")
        tick = 0
        while not self._stop_flag.wait(2.0):
            tick += 1
            self._append_log("INFO", f"Heartbeat #{tick}: Scheduler idle in standalone preview")

    def start(self, func: Any = None, ev: Any = None) -> None:
        if self.alive:
            return
        self.alive = True
        self._stop_flag.clear()
        self._thread = threading.Thread(target=self._worker, daemon=True)
        self._thread.start()

    def stop(self) -> None:
        if not self.alive:
            return
        self.alive = False
        self._stop_flag.set()
        if self._thread is not None:
            self._thread.join(timeout=2)
            self._thread = None
        self.renderables.append(f"[{self.config_name}] exited. Reason: Manual stop\n")


def _deep_merge_template(template: Any, incoming: Any) -> Any:
    if not isinstance(template, dict) or not isinstance(incoming, dict):
        return incoming
    merged: Dict[str, Any] = {}
    for k, tpl_val in template.items():
        if k in incoming:
            merged[k] = _deep_merge_template(tpl_val, incoming[k])
        else:
            merged[k] = json.loads(json.dumps(tpl_val))
    for k, inc_val in incoming.items():
        if k not in merged:
            merged[k] = inc_val
    return merged


class StandaloneUpdaterService:
    """Provides local version info, GitHub upstream check, and recent commits in standalone mode."""

    def __init__(self, root: Path) -> None:
        self.root = root
        self.state: Any = 0
        self.has_update = False
        self.event = None
        self.app_version = "0.1.0"
        self.branch = "master"
        self.repository = "https://github.com/LmeSzinc/AzurLaneAutoScript"
        self.local: Optional[Dict[str, str]] = None
        self.upstream: Optional[Dict[str, str]] = None
        self.history: List[Dict[str, str]] = []
        self.behind_count = 0
        self.summary = "点击“检查更新”获取上游 AzurLaneAutoScript 最新推送。"
        self.error: Optional[str] = None
        self._load_initial_version()

    def _load_initial_version(self) -> None:
        for candidate in (
            self.root / "schemas" / "version.json",
            self.root / "public" / "version.json",
        ):
            if candidate.exists():
                try:
                    info = json.loads(candidate.read_text(encoding="utf-8"))
                    self.app_version = info.get("app_version", self.app_version)
                    self.branch = info.get("branch", self.branch)
                    self.repository = info.get("repository", self.repository)
                    self.local = info.get("local")
                    self.upstream = info.get("upstream") or self.local
                    self.history = info.get("history") or ([self.local] if self.local else [])
                    if self.local:
                        self.summary = f"内置 Schema 基线：{self.local.get('sha1', '')}（{self.local.get('time', '')}）"
                    return
                except Exception:
                    pass

        ref_git = self.root / "ref" / "AzurLaneAutoScript"
        if ref_git.exists():
            try:
                out = subprocess.check_output(
                    ["git", "-C", str(ref_git), "log", "-n", "15", "--pretty=format:%h---%an---%ad---%s", "--date=iso"],
                    text=True,
                    encoding="utf-8",
                    timeout=3,
                )
                rows = []
                for line in out.splitlines():
                    parts = line.split("---", 3)
                    if len(parts) == 4:
                        rows.append(
                            {
                                "sha1": parts[0],
                                "author": parts[1],
                                "time": parts[2],
                                "message": parts[3],
                            }
                        )
                if rows:
                    self.local = rows[0]
                    self.upstream = rows[0]
                    self.history = rows
                    self.summary = f"参考仓库基线：{rows[0]['sha1']}（{rows[0]['time']}）"
            except Exception:
                pass

    def check_update(self) -> None:
        self.state = "checking"
        self.error = None
        url = f"https://api.github.com/repos/LmeSzinc/AzurLaneAutoScript/commits?sha={self.branch}&per_page=15"
        req = urllib.request.Request(
            url,
            headers={
                "Accept": "application/vnd.github.v3+json",
                "User-Agent": "ALAS-Lite-Updater",
            },
        )
        try:
            with urllib.request.urlopen(req, timeout=5) as resp:
                raw_commits = json.loads(resp.read().decode("utf-8"))
            commits: List[Dict[str, str]] = []
            for item in raw_commits:
                sha = str(item.get("sha", ""))[:7]
                commit = item.get("commit", {})
                author = commit.get("author", {})
                msg = str(commit.get("message", "")).splitlines()[0]
                commits.append(
                    {
                        "sha1": sha,
                        "author": str(author.get("name", "")),
                        "time": str(author.get("date", "")).replace("T", " ").replace("Z", " UTC"),
                        "message": msg,
                    }
                )
            if commits:
                self.history = commits
                self.upstream = commits[0]
                local_sha = (self.local or {}).get("sha1", "")
                behind = 0
                matched = False
                for c in commits:
                    if local_sha and c["sha1"].startswith(local_sha[:7]):
                        matched = True
                        break
                    behind += 1

                if not local_sha:
                    self.behind_count = 0
                    self.has_update = False
                    self.state = 0
                    self.summary = f"已获取上游最新 {len(commits)} 条推送（最新 {commits[0]['sha1']}）。"
                elif behind > 0:
                    self.behind_count = behind
                    self.has_update = True
                    self.state = 1
                    top_msgs = "；".join(c["message"] for c in commits[: min(3, behind)])
                    suffix = "" if matched else "+"
                    self.summary = f"发现上游 {behind}{suffix} 条新推送：{top_msgs}"
                else:
                    self.behind_count = 0
                    self.has_update = False
                    self.state = 0
                    self.summary = f"已是最新（{local_sha}）。"
            else:
                self.state = 0
        except Exception as exc:
            self.state = 0
            self.error = f"检查上游推送失败：{exc}"
            self.summary = "离线模式或无法连接 GitHub API，当前展示本地缓存提交记录。"

    def get_snapshot(self) -> Dict[str, Any]:
        return {
            "state": self.state,
            "has_update": self.has_update,
            "app_version": self.app_version,
            "branch": self.branch,
            "repository": self.repository,
            "local": self.local,
            "upstream": self.upstream,
            "behind_count": self.behind_count,
            "summary": self.summary,
            "history": self.history,
            "can_apply_update": False,
            "error": self.error,
        }


def create_standalone_app(
    root: Path,
    deploy_cfg: Dict[str, Any],
    dist_dir: Path,
    enable_auto_update: bool = False,
):
    from backend.api_lite import create_lite_app
    from backend.launch_lite import release_adb

    arg_dir, i18n_dir, tpl_file = resolve_schema_dirs(root)
    config_dir = root / "config"
    config_dir.mkdir(parents=True, exist_ok=True)
    alas_json = config_dir / "alas.json"
    if not alas_json.exists() and tpl_file.exists():
        alas_json.write_text(tpl_file.read_text(encoding="utf-8"), encoding="utf-8")

    NON_INSTANCE_STEMS = {"lite_updater", "shell_settings"}

    def alas_instance() -> List[str]:
        names = sorted(
            p.stem
            for p in config_dir.glob("*.json")
            if not p.stem.startswith("template") and p.stem not in NON_INSTANCE_STEMS
        )
        return names or ["alas"]

    def filepath_config(name: str, mod: str = "alas") -> str:
        if name in ("template", "template-alas"):
            return str(tpl_file)
        if mod != "alas" and not name.endswith(f".{mod}"):
            return str(config_dir / f"{name}.{mod}.json")
        return str(config_dir / f"{name}.json")

    class StandaloneConfig:
        def __init__(self, name: str, task: Any = None) -> None:
            p = Path(filepath_config(name))
            self.data = json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}
            self.pending_task: List[Any] = []
            self.waiting_task: List[Any] = []

        def get_next_task(self) -> None:
            now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            pending: List[Any] = []
            waiting: List[Any] = []
            for task_name, task_obj in self.data.items():
                if task_name == "Alas" or not isinstance(task_obj, dict):
                    continue
                sched = task_obj.get("Scheduler")
                if not isinstance(sched, dict) or not sched.get("Enable"):
                    continue
                next_run = str(sched.get("NextRun") or "2020-01-01 00:00:00")
                item = SimpleNamespace(command=task_name, next_run=next_run)
                if next_run <= now_str:
                    pending.append(item)
                else:
                    waiting.append(item)
            pending.sort(key=lambda x: x.next_run)
            waiting.sort(key=lambda x: x.next_run)
            self.pending_task = pending
            self.waiting_task = waiting

    class StandaloneUpdater:
        def config_update(self, data: Dict[str, Any]) -> Dict[str, Any]:
            if tpl_file.exists():
                tpl = json.loads(tpl_file.read_text(encoding="utf-8"))
                return _deep_merge_template(tpl, data)
            return data

        def read_file(self, name: str) -> Dict[str, Any]:
            p = Path(filepath_config(name))
            return json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}

        def write_file(self, name: str, data: Dict[str, Any], mod_name: str = "alas") -> None:
            Path(filepath_config(name, mod_name)).write_text(
                json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8"
            )

        def save_callback(self, key: str, value: Any) -> Iterable[Tuple[str, Any]]:
            if "Emotion" in key and "Value" in key:
                parts = key.split(".")
                parts[-1] = parts[-1].replace("Value", "Record")
                yield ".".join(parts), datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    state_obj = SimpleNamespace(
        deploy_config=SimpleNamespace(
            Password=deploy_cfg.get("Password"),
            Language=deploy_cfg.get("Language", "zh-CN"),
            Theme=deploy_cfg.get("Theme", "default"),
            EnableReload=deploy_cfg.get("EnableReload", False),
        ),
        electron=False,
    )
    updater_obj = StandaloneUpdaterService(root)

    return create_lite_app(
        process_manager_cls=StandaloneProcessManager,
        config_cls=StandaloneConfig,
        config_updater_cls=StandaloneUpdater,
        updater=updater_obj,
        state=state_obj,
        alas_instance_fn=alas_instance,
        alas_template_fn=lambda: ["template-alas"],
        get_config_mod_fn=lambda name: name.split(".")[-1] if "." in name else "alas",
        filepath_config_fn=filepath_config,
        filepath_args_fn=lambda name, mod="alas": str(arg_dir / f"{name}.json"),
        filepath_i18n_fn=lambda lang, mod="alas": str(i18n_dir / f"{lang}.json"),
        read_file_fn=lambda p: json.loads(Path(p).read_text(encoding="utf-8")),
        write_file_fn=lambda p, d: Path(p).write_text(
            json.dumps(d, indent=2, ensure_ascii=False), encoding="utf-8"
        ),
        deep_get_fn=deep_get,
        deep_set_fn=deep_set,
        dist_dir=dist_dir,
        enable_auto_update=enable_auto_update,
        on_shutdown_fn=lambda: release_adb(root, deploy_cfg),
    )
