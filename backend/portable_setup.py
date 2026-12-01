"""Zero-dependency portable environment checker & ALAS core bootstrapper.

Mirrors deploy/installer.py and deploy/patch.py from AzurLaneAutoScript:
- Rejects running directly inside a Windows ZIP preview temp folder.
- Checks/installs minimal runtime packages (starlette, uvicorn, rich, websockets).
- Optionally fetches AzurLaneAutoScript core files into the portable directory
  without overwriting backend/, dist/, schemas/, or AlasLite.bat.
"""

from __future__ import annotations

import argparse
import importlib.util
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import List

ROOT = Path(__file__).resolve().parent.parent
ALAS_REPO = "https://github.com/LmeSzinc/AzurLaneAutoScript.git"
REQUIRED_MODULES = {
    "starlette": "starlette>=0.14.2",
    "uvicorn": "uvicorn[standard]>=0.17.6",
    "rich": "rich>=11.2.0",
    "websockets": "websockets>=10.0",
}


def check_running_directory(root: Path = ROOT) -> None:
    """Reject execution inside archive preview temp folders (e.g. WinRAR/7z/Explorer)."""
    resolved = str(root.resolve()).lower()
    temp_dir = str(Path(tempfile.gettempdir()).resolve()).lower()
    if resolved.startswith(temp_dir) and ("temp" in resolved or "rar$" in resolved or "7z" in resolved):
        raise RuntimeError(
            f"Do not run directly inside an archive preview temp directory ({root}). "
            "Please extract the archive to a normal folder first."
        )


def ensure_deploy_yaml(root: Path = ROOT) -> Path:
    cfg_dir = root / "config"
    cfg_dir.mkdir(parents=True, exist_ok=True)
    deploy_file = cfg_dir / "deploy.yaml"
    if not deploy_file.exists():
        deploy_file.write_text(
            "# ALAS Lite Portable Deploy Config\n"
            "Deploy:\n"
            "  Webui:\n"
            "    WebuiHost: 127.0.0.1\n"
            "    WebuiPort: 22267\n"
            "    Language: zh-CN\n"
            "    Theme: default\n"
            "    Password: null\n",
            encoding="utf-8",
        )
    return deploy_file


def find_missing_modules() -> List[str]:
    missing: List[str] = []
    for mod, pkg in REQUIRED_MODULES.items():
        if importlib.util.find_spec(mod) is None:
            missing.append(pkg)
    return missing


def install_missing_deps(missing: List[str]) -> None:
    if not missing:
        return
    print(f"[ALAS-Lite] Installing missing Python packages: {', '.join(missing)}")
    subprocess.check_call([sys.executable, "-m", "pip", "install", *missing])


def sync_alas_core(root: Path = ROOT, repo_url: str = ALAS_REPO) -> None:
    if (root / "alas.py").exists() and (root / "module" / "webui" / "process_manager.py").exists():
        print("[ALAS-Lite] ALAS core already present.")
        return

    git_exe = shutil.which("git")
    if not git_exe:
        raise RuntimeError("Git executable not found in PATH or toolkit/Git.")

    print(f"[ALAS-Lite] Fetching AzurLaneAutoScript core from {repo_url} ...")
    with tempfile.TemporaryDirectory() as tmp:
        tmp_repo = Path(tmp) / "alas_core"
        subprocess.check_call([git_exe, "clone", "--depth", "1", repo_url, str(tmp_repo)])
        for item in tmp_repo.iterdir():
            if item.name in (".git", "backend", "dist", "schemas"):
                continue
            dest = root / item.name
            if item.is_dir():
                if not dest.exists():
                    shutil.copytree(item, dest)
                else:
                    for sub in item.rglob("*"):
                        rel = sub.relative_to(item)
                        target = dest / rel
                        if sub.is_dir():
                            target.mkdir(parents=True, exist_ok=True)
                        elif not target.exists():
                            target.parent.mkdir(parents=True, exist_ok=True)
                            shutil.copy2(sub, target)
            elif not dest.exists():
                shutil.copy2(item, dest)

    req_file = root / "requirements.txt"
    if req_file.exists():
        print("[ALAS-Lite] Installing ALAS core requirements (requirements.txt)...")
        subprocess.check_call([sys.executable, "-m", "pip", "install", "-r", str(req_file)])


def main() -> int:
    parser = argparse.ArgumentParser(description="ALAS Lite Portable Setup")
    parser.add_argument("--check-only", action="store_true")
    parser.add_argument("--install-deps", action="store_true")
    parser.add_argument("--sync-alas-core", action="store_true")
    parser.add_argument("--repo", type=str, default=ALAS_REPO)
    args = parser.parse_args()

    try:
        check_running_directory(ROOT)
    except RuntimeError as exc:
        print(f"[ERROR] {exc}", file=sys.stderr)
        return 2

    ensure_deploy_yaml(ROOT)
    missing = find_missing_modules()

    if args.check_only:
        if missing:
            print(f"[ALAS-Lite] Missing packages: {', '.join(missing)}", file=sys.stderr)
            return 3
        return 0

    if args.install_deps and missing:
        install_missing_deps(missing)

    if args.sync_alas_core:
        sync_alas_core(ROOT, repo_url=args.repo)

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
