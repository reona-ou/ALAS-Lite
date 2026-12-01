"""ALAS LogHub: Ring-buffer log collector & 50ms micro-batch WebSocket broadcaster.

Non-invasively consumes ProcessManager.renderables and state without altering
ALAS core ProcessManager or logger behavior.
"""

from __future__ import annotations

import asyncio
import html
import io
import re
from collections import deque
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Callable, Dict, List, Optional, Set, Tuple

from rich.console import Console

# Match standard ALAS logger prefix: "2026-12-01 19:50:00.123 | INFO | message"
_LOG_LINE_RE = re.compile(
    r"^(\d{4}-\d{2}-\d{2}\s+\d{2}:\d{2}:\d{2}(?:\.\d+)?)\s*\|\s*(INFO|WARNING|WARN|ERROR|CRITICAL|DEBUG)\s*\|\s*(.*)$"
)
_SENTINEL_RE = re.compile(r"^\[([^\]]+)\]\s+exited\.\s+Reason:\s+(.+)$")


def _render_to_text(renderable: Any) -> str:
    """Convert a rich ConsoleRenderable or plain string into plain text."""
    if isinstance(renderable, str):
        return renderable.rstrip("\r\n")
    buf = io.StringIO()
    console = Console(file=buf, width=240, no_color=True, highlight=False, markup=False)
    console.print(renderable, end="")
    return buf.getvalue().rstrip("\r\n")


def parse_log_entry(seq: int, renderable: Any) -> Dict[str, Any]:
    """Normalize a renderable into structured [seq, ts, level, msg] dict."""
    text = _render_to_text(renderable)
    lines = text.splitlines() or [text]
    first = lines[0]

    m = _LOG_LINE_RE.match(first)
    if m:
        ts, level, msg = m.group(1), m.group(2), m.group(3)
        if level == "WARN":
            level = "WARNING"
        if len(lines) > 1:
            msg = "\n".join([msg, *lines[1:]])
        return {"id": seq, "ts": ts, "level": level, "msg": msg}

    sm = _SENTINEL_RE.match(first)
    now_ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S.%f")[:-3]
    if sm:
        reason = sm.group(2).strip()
        level = "WARNING" if reason not in ("Manual stop", "Finish", "Update") else "INFO"
        return {"id": seq, "ts": now_ts, "level": level, "msg": text, "sentinel": reason}

    upper = text.upper()
    if "CRITICAL" in upper or "TRACEBACK" in upper:
        level = "CRITICAL"
    elif "ERROR" in upper:
        level = "ERROR"
    elif "WARNING" in upper or "WARN" in upper:
        level = "WARNING"
    else:
        level = "INFO"

    return {"id": seq, "ts": now_ts, "level": level, "msg": text}


@dataclass
class _InstanceStream:
    name: str
    ring: deque = field(default_factory=lambda: deque(maxlen=1000))
    pending_batch: List[Dict[str, Any]] = field(default_factory=list)
    last_idx: int = 0
    last_state: int = -1
    next_seq: int = 1
    subscribers: Dict[int, Any] = field(default_factory=dict)


class LogHub:
    """Polls ProcessManager renderables, keeps a 1000-line ring buffer, and
    broadcasts batched JSON frames every 50ms to subscribed WebSocket clients.
    """

    def __init__(
        self,
        get_manager: Callable[[str], Any],
        batch_interval: float = 0.05,
        ring_maxlen: int = 1000,
    ) -> None:
        self._get_manager = get_manager
        self._batch_interval = batch_interval
        self._ring_maxlen = ring_maxlen
        self._streams: Dict[str, _InstanceStream] = {}
        self._task: Optional[asyncio.Task[None]] = None
        self._running = False

    def get_stream(self, name: str) -> _InstanceStream:
        if name not in self._streams:
            self._streams[name] = _InstanceStream(
                name=name,
                ring=deque(maxlen=self._ring_maxlen),
            )
        return self._streams[name]

    def get_snapshot(self, name: str, limit: int = 1000) -> Tuple[int, List[Dict[str, Any]]]:
        """Return (state, recent_logs) for initial WebSocket handshake."""
        pm = self._get_manager(name)
        stream = self.get_stream(name)
        self._sync_manager(stream, pm)
        items = list(stream.ring)
        if limit > 0 and len(items) > limit:
            items = items[-limit:]
        state_val = pm.state
        stream.last_state = state_val
        return state_val, items

    def subscribe(self, name: str, ws: Any) -> _InstanceStream:
        stream = self.get_stream(name)
        stream.subscribers[id(ws)] = ws
        return stream

    def unsubscribe(self, name: str, ws: Any) -> None:
        stream = self._streams.get(name)
        if stream:
            stream.subscribers.pop(id(ws), None)

    def clear(self, name: str) -> None:
        pm = self._get_manager(name)
        stream = self.get_stream(name)
        pm.renderables.clear()
        stream.ring.clear()
        stream.pending_batch.clear()
        stream.last_idx = 0

    def start(self) -> None:
        if self._running:
            return
        self._running = True
        self._task = asyncio.create_task(self._broadcast_loop())

    async def stop(self) -> None:
        self._running = False
        if self._task is not None:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
            self._task = None

    def _sync_manager(self, stream: _InstanceStream, pm: Any) -> None:
        renderables = pm.renderables
        total = len(renderables)
        max_len = getattr(pm, "renderables_max_length", 400)
        reduce_len = getattr(pm, "renderables_reduce_length", 80)

        # Mirror ProcessManager truncation offset rule from module/webui/widgets.py
        if total < stream.last_idx:
            stream.last_idx = max(0, stream.last_idx - reduce_len)
            if stream.last_idx > total:
                stream.last_idx = 0

        if total > stream.last_idx:
            new_items = renderables[stream.last_idx : total]
            stream.last_idx = total
            if total >= max_len:
                # Next poll may observe a trim of reduce_len
                pass
            for item in new_items:
                entry = parse_log_entry(stream.next_seq, item)
                stream.next_seq += 1
                stream.ring.append(entry)
                stream.pending_batch.append(entry)

    async def _broadcast_loop(self) -> None:
        while self._running:
            await asyncio.sleep(self._batch_interval)
            for name, stream in list(self._streams.items()):
                if not stream.subscribers:
                    continue
                pm = self._get_manager(name)
                self._sync_manager(stream, pm)

                state = pm.state
                state_changed = state != stream.last_state
                stream.last_state = state

                if not stream.pending_batch and not state_changed:
                    continue

                payload: Dict[str, Any] = {"type": "frame"}
                if stream.pending_batch:
                    payload["logs"] = stream.pending_batch
                    stream.pending_batch = []
                if state_changed:
                    payload["state"] = state

                dead: List[int] = []
                for ws_id, ws in list(stream.subscribers.items()):
                    try:
                        await ws.send_json(payload)
                    except Exception:
                        dead.append(ws_id)
                for ws_id in dead:
                    stream.subscribers.pop(ws_id, None)


def escape_plain_log(text: str) -> str:
    return html.escape(text, quote=False)
