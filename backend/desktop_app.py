"""Native standalone desktop application host for ALAS Lite (Edge WebView2).

Runs the Starlette/Uvicorn ASGI backend in-process on a background thread and
presents the UI in a native Windows desktop window via pywebview (Edge WebView2),
without opening any external web browser tab.
"""

from __future__ import annotations

import argparse
import os
import socket
import sys
import threading
import time
import urllib.request
from pathlib import Path
from typing import Optional

import uvicorn

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
os.chdir(ROOT)


def _ensure_stdio_for_pythonw() -> None:
    """pythonw.exe sets sys.stdout/stderr to None, which breaks uvicorn logging."""
    if sys.stdout is not None and sys.stderr is not None:
        return
    log_dir = ROOT / "log"
    log_dir.mkdir(parents=True, exist_ok=True)
    log_file = open(log_dir / "alas_lite_app.log", "a", encoding="utf-8", buffering=1)
    if sys.stdout is None:
        sys.stdout = log_file
    if sys.stderr is None:
        sys.stderr = log_file


def _pick_port(host: str, preferred: int) -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            s.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        try:
            s.bind((host, preferred))
            return preferred
        except OSError:
            pass
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind((host, 0))
        return int(s.getsockname()[1])


def _wait_ready(url: str, timeout_s: float = 15.0) -> bool:
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        try:
            with urllib.request.urlopen(f"{url}/api/system", timeout=1) as resp:
                if resp.status == 200:
                    return True
        except Exception:
            time.sleep(0.1)
    return False


def main() -> int:
    _ensure_stdio_for_pythonw()

    parser = argparse.ArgumentParser(description="ALAS Lite Standalone Desktop App")
    parser.add_argument("--host", type=str, default="127.0.0.1")
    parser.add_argument("-p", "--port", type=int, default=0)
    parser.add_argument("--dist", type=str, default=str(ROOT / "dist"))
    parser.add_argument("--standalone", action="store_true")
    parser.add_argument("--headless-smoke", action="store_true")
    args, _ = parser.parse_known_args()

    from backend.launch_lite import build_alas_lite_app

    app, deploy_cfg = build_alas_lite_app(
        dist_dir=Path(args.dist),
        force_standalone=args.standalone,
    )

    host = args.host or "127.0.0.1"
    preferred_port = args.port or int(deploy_cfg.get("WebuiPort") or 22267)
    port = _pick_port(host, preferred_port)
    url = f"http://{host}:{port}"

    config = uvicorn.Config(app, host=host, port=port, log_level="warning", log_config=None)
    server = uvicorn.Server(config)
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()

    if not _wait_ready(url):
        print("[ALAS-Lite] Backend failed to become ready in time.", file=sys.stderr)
        server.should_exit = True
        thread.join(timeout=3)
        return 1

    if args.headless_smoke:
        import webview  # Verify pywebview & WebView2 bindings load cleanly

        assert hasattr(webview, "create_window")
        print(f"DESKTOP_APP_SMOKE_OK url={url} webview={getattr(webview, '__version__', 'ok')}")
        server.should_exit = True
        thread.join(timeout=3)
        return 0

    try:
        import webview
    except Exception as exc:
        print(f"[ALAS-Lite] pywebview unavailable ({exc}), falling back to browser: {url}", file=sys.stderr)
        import webbrowser

        webbrowser.open(url)
        thread.join()
        return 0

    storage_dir = ROOT / "config" / "webview_cache"
    storage_dir.mkdir(parents=True, exist_ok=True)

    window = webview.create_window(
        title="ALAS Lite",
        url=url,
        width=1280,
        height=840,
        min_size=(420, 620),
        confirm_close=False,
    )

    def _on_closed() -> None:
        server.should_exit = True

    window.events.closed += _on_closed

    try:
        webview.start(
            gui="edgechromium",
            private_mode=False,
            storage_path=str(storage_dir),
        )
    finally:
        server.should_exit = True
        thread.join(timeout=3)

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
