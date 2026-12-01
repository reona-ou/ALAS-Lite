import { onUnmounted, ref, shallowRef, watch, type Ref } from 'vue';
import { buildWsUrl } from '../services/api';
import type { InstanceStateCode, LogEntry } from '../types/alas';

export interface LogStreamOptions {
  instanceName: Ref<string | null>;
  maxLines?: Ref<number>;
  onStateChange?: (state: InstanceStateCode) => void;
  onBatchCommitted?: (addedCount: number) => void;
}

export function applyRingBuffer(current: LogEntry[], incoming: LogEntry[], maxLines: number): LogEntry[] {
  if (incoming.length === 0) return current;
  const total = current.length + incoming.length;
  if (total <= maxLines) {
    return current.concat(incoming);
  }
  const drop = total - maxLines;
  if (drop >= current.length) {
    return incoming.slice(incoming.length - maxLines);
  }
  return current.slice(drop).concat(incoming);
}

export function useLogStream(options: LogStreamOptions) {
  const logs = shallowRef<LogEntry[]>([]);
  const connected = ref(false);
  const maxLines = options.maxLines ?? ref(5000);

  // Non-reactive staging queue to prevent per-frame Vue reactivity overhead
  let pendingLogs: LogEntry[] = [];
  let rafId: number | null = null;
  let fallbackTimer: ReturnType<typeof setTimeout> | null = null;
  let ws: WebSocket | null = null;
  let reconnectTimer: ReturnType<typeof setTimeout> | null = null;
  let pingTimer: ReturnType<typeof setInterval> | null = null;
  let reconnectDelay = 1000;
  let disposed = false;

  const flushPending = () => {
    rafId = null;
    if (fallbackTimer) {
      clearTimeout(fallbackTimer);
      fallbackTimer = null;
    }
    if (pendingLogs.length === 0) return;

    const batch = pendingLogs;
    pendingLogs = [];
    logs.value = applyRingBuffer(logs.value, batch, maxLines.value);
    options.onBatchCommitted?.(batch.length);
  };

  const scheduleFlush = () => {
    if (rafId !== null || fallbackTimer !== null) return;
    if (typeof requestAnimationFrame === 'function' && !document.hidden) {
      rafId = requestAnimationFrame(flushPending);
    } else {
      fallbackTimer = setTimeout(flushPending, 100);
    }
  };

  const enqueueLogs = (entries: LogEntry[], replace = false) => {
    if (replace) {
      pendingLogs = [];
      logs.value = entries.slice(-maxLines.value);
      options.onBatchCommitted?.(0);
      return;
    }
    if (entries.length === 0) return;
    for (let i = 0; i < entries.length; i++) {
      pendingLogs.push(entries[i]);
    }
    scheduleFlush();
  };

  const closeSocket = () => {
    if (reconnectTimer) {
      clearTimeout(reconnectTimer);
      reconnectTimer = null;
    }
    if (pingTimer) {
      clearInterval(pingTimer);
      pingTimer = null;
    }
    if (ws) {
      ws.onopen = null;
      ws.onmessage = null;
      ws.onclose = null;
      ws.onerror = null;
      ws.close();
      ws = null;
    }
    connected.value = false;
  };

  const connect = (name: string) => {
    closeSocket();
    if (disposed) return;

    const socket = new WebSocket(buildWsUrl(name));
    ws = socket;

    socket.onopen = () => {
      connected.value = true;
      reconnectDelay = 1000;
      pingTimer = setInterval(() => {
        if (socket.readyState === WebSocket.OPEN) {
          socket.send('ping');
        }
      }, 25000);
    };

    socket.onmessage = (ev) => {
      if (typeof ev.data !== 'string' || ev.data === 'pong') return;
      try {
        const msg = JSON.parse(ev.data);
        if (typeof msg.state === 'number') {
          options.onStateChange?.(msg.state as InstanceStateCode);
        }
        if (msg.type === 'snapshot' && Array.isArray(msg.logs)) {
          enqueueLogs(msg.logs, true);
        } else if (Array.isArray(msg.logs)) {
          enqueueLogs(msg.logs, false);
        }
      } catch {
        // Ignore malformed frame
      }
    };

    socket.onclose = () => {
      connected.value = false;
      if (pingTimer) {
        clearInterval(pingTimer);
        pingTimer = null;
      }
      if (!disposed && options.instanceName.value === name) {
        const delay = reconnectDelay;
        reconnectDelay = Math.min(reconnectDelay * 2, 8000);
        reconnectTimer = setTimeout(() => connect(name), delay);
      }
    };
  };

  const clearLocal = () => {
    pendingLogs = [];
    logs.value = [];
  };

  watch(
    maxLines,
    (limit) => {
      if (logs.value.length > limit) {
        logs.value = logs.value.slice(-limit);
      }
    }
  );

  watch(
    options.instanceName,
    (name) => {
      clearLocal();
      if (name) connect(name);
      else closeSocket();
    },
    { immediate: true }
  );

  onUnmounted(() => {
    disposed = true;
    closeSocket();
    if (rafId !== null && typeof cancelAnimationFrame === 'function') {
      cancelAnimationFrame(rafId);
    }
    if (fallbackTimer) clearTimeout(fallbackTimer);
  });

  return {
    logs,
    connected,
    clearLocal,
    enqueueLogs,
  };
}
