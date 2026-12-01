"""Self-updater for ALAS-Lite frontend, backend adapter, and .NET WebView2 shell.

Checks GitHub Releases for the ALAS-Lite repository separately from ALAS core
(AzurLaneAutoScript), downloads ALAS-Lite-Overlay.zip, stages files, and spawns
a detached helper to replace AlasLite.exe/dist/backend/schemas cleanly on Windows.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import urllib.error
import urllib.request
import zipfile
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

DEFAULT_REPO = ""
RE_GITHUB_REPO = re.compile(
    r"^(?:https?://github\.com/)?([A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+?)(?:\.git)?/?$"
)


def normalize_repo(raw: Optional[str]) -> Optional[str]:
    if not raw:
        return None
    cleaned = raw.strip()
    if not cleaned:
        return None
    m = RE_GITHUB_REPO.match(cleaned)
    if not m:
        return None
    return m.group(1)


def parse_semver(version: str) -> Tuple[int, ...]:
    cleaned = version.strip().lstrip("vV")
    core = re.split(r"[-+]", cleaned, maxsplit=1)[0]
    parts: List[int] = []
    for seg in core.split("."):
        digits = re.match(r"^(\d+)", seg)
        parts.append(int(digits.group(1)) if digits else 0)
    while len(parts) < 3:
        parts.append(0)
    return tuple(parts)


def select_release_asset(assets: List[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    if not assets:
        return None
    by_name = {str(a.get("name", "")): a for a in assets if isinstance(a, dict)}
    for preferred in ("ALAS-Lite-Overlay.zip", "ALAS-Lite-Full.zip"):
        if preferred in by_name:
            return by_name[preferred]
    for asset in assets:
        if isinstance(asset, dict) and str(asset.get("name", "")).lower().endswith(".zip"):
            return asset
    return None


def _default_http_get(url: str, timeout: int = 15) -> bytes:
    req = urllib.request.Request(
        url,
        headers={
            "Accept": "application/vnd.github+json",
            "User-Agent": "ALAS-Lite-Updater",
        },
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read()


class FrontendUpdater:
    """Manages version metadata, GitHub Release lookup, and safe self-update staging."""

    def __init__(
        self,
        root: Path,
        http_get_fn: Optional[Callable[[str, int], bytes]] = None,
        spawn_apply_fn: Optional[Callable[[Path, Path, bool], None]] = None,
    ) -> None:
        self.root = Path(root)
        self._http_get = http_get_fn or _default_http_get
        self._spawn_apply = spawn_apply_fn or self._spawn_windows_updater
        self._config_path = self.root / "config" / "lite_updater.json"

        self.current_version = "0.1.0"
        self.repository = DEFAULT_REPO
        self.latest_version: Optional[str] = None
        self.has_update = False
        self.release_name: Optional[str] = None
        self.release_notes: str = ""
        self.release_url: Optional[str] = None
        self.published_at: Optional[str] = None
        self.asset_name: Optional[str] = None
        self.asset_url: Optional[str] = None
        self.asset_size: int = 0
        self.updating = False
        self.update_ready = False
        self.error: Optional[str] = None
        self._load_metadata()

    def _load_metadata(self) -> None:
        for meta_path in (
            self.root / "schemas" / "version.json",
            self.root / "public" / "version.json",
        ):
            if meta_path.exists():
                try:
                    info = json.loads(meta_path.read_text(encoding="utf-8"))
                    if info.get("app_version"):
                        self.current_version = str(info["app_version"]).lstrip("vV")
                    repo = normalize_repo(info.get("frontend_repository"))
                    if repo:
                        self.repository = repo
                    break
                except Exception:
                    pass

        pkg_path = self.root / "package.json"
        if pkg_path.exists():
            try:
                pkg = json.loads(pkg_path.read_text(encoding="utf-8"))
                if pkg.get("version"):
                    self.current_version = str(pkg["version"]).lstrip("vV")
                repo_field = pkg.get("repository")
                raw_repo = repo_field.get("url") if isinstance(repo_field, dict) else repo_field
                repo = normalize_repo(raw_repo)
                if repo and not self.repository:
                    self.repository = repo
            except Exception:
                pass

        if self._config_path.exists():
            try:
                saved = json.loads(self._config_path.read_text(encoding="utf-8"))
                repo = normalize_repo(saved.get("repository"))
                if repo:
                    self.repository = repo
            except Exception:
                pass

    def _save_config(self) -> None:
        self._config_path.parent.mkdir(parents=True, exist_ok=True)
        self._config_path.write_text(
            json.dumps({"repository": self.repository}, indent=2, ensure_ascii=False),
            encoding="utf-8",
        )

    def get_status(self) -> Dict[str, Any]:
        mode = "full" if (self.root / "alas.py").exists() else "standalone"
        return {
            "current_version": self.current_version,
            "mode": mode,
            "repository": self.repository,
            "latest_version": self.latest_version,
            "has_update": self.has_update,
            "release_name": self.release_name,
            "release_notes": self.release_notes,
            "release_url": self.release_url,
            "published_at": self.published_at,
            "asset_name": self.asset_name,
            "asset_url": self.asset_url,
            "asset_size": self.asset_size,
            "updating": self.updating,
            "update_ready": self.update_ready,
            "can_apply_update": bool(self.has_update and self.asset_url),
            "error": self.error,
        }

    def set_repository(self, raw_repo: str) -> Dict[str, Any]:
        repo = normalize_repo(raw_repo)
        if raw_repo.strip() and not repo:
            self.error = "仓库格式无效，请填写 GitHub 仓库（如 owner/ALAS-Lite 或完整 URL）。"
            return self.get_status()
        self.repository = repo or ""
        self.error = None
        self._save_config()
        return self.get_status()

    def check_update(self, raw_repo: Optional[str] = None) -> Dict[str, Any]:
        if raw_repo is not None:
            repo = normalize_repo(raw_repo)
            if raw_repo.strip() and not repo:
                self.error = "仓库格式无效，请填写 owner/ALAS-Lite 或完整 GitHub 仓库地址。"
                return self.get_status()
            if repo:
                self.repository = repo
                self._save_config()

        if not self.repository:
            self.error = "尚未配置 ALAS-Lite 前端仓库地址（请先填写你上传的 GitHub 仓库，例如 owner/ALAS-Lite）。"
            return self.get_status()

        self.error = None
        api_latest = f"https://api.github.com/repos/{self.repository}/releases/latest"
        try:
            payload = self._fetch_release_json(api_latest)
        except urllib.error.HTTPError as exc:
            if exc.code == 404:
                try:
                    items = self._fetch_release_json(
                        f"https://api.github.com/repos/{self.repository}/releases?per_page=1"
                    )
                    if isinstance(items, list) and items:
                        payload = items[0]
                    else:
                        self.error = f"仓库 {self.repository} 尚无 Release 发行版。"
                        self.has_update = False
                        return self.get_status()
                except Exception as inner_exc:
                    self.error = f"检查更新失败：{inner_exc}"
                    return self.get_status()
            else:
                self.error = f"GitHub API 返回 HTTP {exc.code}"
                return self.get_status()
        except Exception as exc:
            self.error = f"检查更新失败：{exc}"
            return self.get_status()

        if not isinstance(payload, dict):
            self.error = "无效的 Release 响应格式。"
            return self.get_status()

        tag = str(payload.get("tag_name") or "").strip()
        latest_ver = tag.lstrip("vV")
        asset = select_release_asset(payload.get("assets") or [])

        self.latest_version = latest_ver or None
        self.release_name = str(payload.get("name") or tag or "")
        self.release_notes = str(payload.get("body") or "")
        self.release_url = payload.get("html_url")
        self.published_at = payload.get("published_at")
        self.asset_name = str(asset.get("name")) if asset else None
        self.asset_url = asset.get("browser_download_url") if asset else None
        self.asset_size = int(asset.get("size") or 0) if asset else 0
        self.has_update = bool(
            latest_ver and parse_semver(latest_ver) > parse_semver(self.current_version)
        )
        self.update_ready = False
        return self.get_status()

    def _fetch_release_json(self, url: str) -> Any:
        raw = self._http_get(url, 10)
        return json.loads(raw.decode("utf-8"))

    def apply_update(self) -> Dict[str, Any]:
        if not self.asset_url:
            self.error = "未找到可下载的 Release 压缩包，请先检查更新。"
            return self.get_status()

        self.updating = True
        self.error = None
        stage_root = self.root / "tmp" / "lite_update"
        zip_path = stage_root / "update.zip"
        staged_dir = stage_root / "staged"

        try:
            if stage_root.exists():
                shutil.rmtree(stage_root, ignore_errors=True)
            staged_dir.mkdir(parents=True, exist_ok=True)

            data = self._http_get(self.asset_url, 120)
            zip_path.write_bytes(data)

            if not zipfile.is_zipfile(zip_path):
                raise ValueError("下载的文件不是有效的 zip 压缩包。")

            with zipfile.ZipFile(zip_path, "r") as zf:
                zf.extractall(staged_dir)

            if not (staged_dir / "dist").exists() and not (staged_dir / "backend").exists():
                raise ValueError("更新包内容不完整（缺少 dist/ 或 backend/）。")

            has_shell = (self.root / "AlasLite.exe").exists()
            self._spawn_apply(staged_dir, self.root, has_shell)
            self.update_ready = True
        except Exception as exc:
            self.error = f"应用前端更新失败：{exc}"
        finally:
            self.updating = False
        return self.get_status()

    def _spawn_windows_updater(self, staged_dir: Path, root_dir: Path, relaunch_shell: bool) -> None:
        if not sys.platform.startswith("win"):
            for item in staged_dir.rglob("*"):
                rel = item.relative_to(staged_dir)
                target = root_dir / rel
                if item.is_dir():
                    target.mkdir(parents=True, exist_ok=True)
                else:
                    target.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(item, target)
            return

        script_path = staged_dir.parent / "apply_update.ps1"
        backend_pid = os.getpid()
        exe_path = str((root_dir / "AlasLite.exe").resolve())
        staged_str = str(staged_dir.resolve())
        root_str = str(root_dir.resolve())
        relaunch_line = (
            f'Start-Process -FilePath "{exe_path}" -WorkingDirectory "{root_str}"'
            if relaunch_shell
            else ""
        )

        ps_script = f"""$ErrorActionPreference = 'SilentlyContinue'
Start-Sleep -Milliseconds 1200
Get-Process AlasLite | Where-Object {{ $_.Path -eq '{exe_path}' }} | ForEach-Object {{ taskkill /T /F /PID $_.Id | Out-Null }}
taskkill /T /F /PID {backend_pid} | Out-Null
Start-Sleep -Milliseconds 600
robocopy "{staged_str}" "{root_str}" /E /NFL /NDL /NJH /NJS /NC /NS /NP | Out-Null
Remove-Item -LiteralPath "{staged_dir.parent}" -Recurse -Force
{relaunch_line}
"""
        script_path.write_text(ps_script, encoding="utf-8")

        flags = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0) | getattr(
            subprocess, "DETACHED_PROCESS", 0
        )
        subprocess.Popen(
            ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(script_path)],
            cwd=str(root_dir),
            creationflags=flags,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
