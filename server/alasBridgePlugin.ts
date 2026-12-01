import crypto from 'node:crypto';
import fs from 'node:fs';
import type { IncomingMessage, ServerResponse } from 'node:http';
import path from 'node:path';
import type { Plugin, ViteDevServer, PreviewServer } from 'vite';
import { WebSocketServer, type WebSocket } from 'ws';

export interface LogEntry {
  id: number;
  ts: string;
  level: 'INFO' | 'WARNING' | 'ERROR' | 'CRITICAL';
  msg: string;
}

interface InstanceRuntime {
  name: string;
  mod: string;
  state: 1 | 2 | 3 | 4; // 1=running, 2=inactive, 3=warning, 4=updating
  ring: LogEntry[];
  pendingBatch: LogEntry[];
  nextSeq: number;
  timer: ReturnType<typeof setInterval> | null;
  subscribers: Set<WebSocket>;
}

const INVALID_CHARS = /[.\\/:*?"<>|]/;
const RE_DATETIME = /^\d{4}-\d{2}-\d{2}\s\d{2}:\d{2}:\d{2}$/;
const RING_MAX = 1000;
const BATCH_MS = 50;

function formatTimestamp(date = new Date()): string {
  const pad = (n: number, len = 2) => String(n).padStart(len, '0');
  return (
    `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())} ` +
    `${pad(date.getHours())}:${pad(date.getMinutes())}:${pad(date.getSeconds())}.${pad(date.getMilliseconds(), 3)}`
  );
}

function formatDateTime(date = new Date()): string {
  return formatTimestamp(date).slice(0, 19);
}

function deepGet(obj: Record<string, any>, dottedKey: string, fallback: any = undefined): any {
  const parts = dottedKey.split('.');
  let cur: any = obj;
  for (const part of parts) {
    if (cur == null || typeof cur !== 'object' || !(part in cur)) {
      return fallback;
    }
    cur = cur[part];
  }
  return cur;
}

function deepSet(obj: Record<string, any>, dottedKey: string, value: any): void {
  const parts = dottedKey.split('.');
  let cur: any = obj;
  for (let i = 0; i < parts.length - 1; i++) {
    const part = parts[i];
    if (cur[part] == null || typeof cur[part] !== 'object') {
      cur[part] = {};
    }
    cur = cur[part];
  }
  cur[parts[parts.length - 1]] = value;
}

function readJsonBody(req: IncomingMessage): Promise<any> {
  return new Promise((resolve, reject) => {
    const chunks: Buffer[] = [];
    req.on('data', (chunk) => chunks.push(chunk));
    req.on('end', () => {
      const raw = Buffer.concat(chunks).toString('utf8');
      if (!raw) return resolve({});
      try {
        resolve(JSON.parse(raw));
      } catch (err) {
        reject(err);
      }
    });
    req.on('error', reject);
  });
}

function sendJson(res: ServerResponse, status: number, data: unknown, headers: Record<string, string> = {}): void {
  const body = JSON.stringify(data);
  res.writeHead(status, {
    'Content-Type': 'application/json; charset=utf-8',
    'Cache-Control': 'no-cache',
    ...headers,
  });
  res.end(body);
}

export function validateInstanceName(name: string, existing: string[]): string | null {
  if (!name || !name.trim()) return 'InvalidChar';
  if (INVALID_CHARS.test(name)) return 'InvalidChar';
  if (name.toLowerCase().startsWith('template')) return 'InvalidPrefixTemplate';
  if (existing.includes(name)) return 'FileExist';
  return null;
}

function createBridgeContext(rootDir: string) {
  const refRoot = path.resolve(rootDir, 'ref/AzurLaneAutoScript');
  const argDir = path.join(refRoot, 'module/config/argument');
  const i18nDir = path.join(refRoot, 'module/config/i18n');
  const templatePath = path.join(refRoot, 'config/template.json');
  const instancesDir = path.resolve(rootDir, 'tmp/instances');
  fs.mkdirSync(instancesDir, { recursive: true });

  const loadJson = (filePath: string): any => JSON.parse(fs.readFileSync(filePath, 'utf8'));

  const menuData = fs.existsSync(path.join(argDir, 'menu.json'))
    ? loadJson(path.join(argDir, 'menu.json'))
    : {};
  const argsData = fs.existsSync(path.join(argDir, 'args.json'))
    ? loadJson(path.join(argDir, 'args.json'))
    : {};
  const templateData = fs.existsSync(templatePath) ? loadJson(templatePath) : {};

  // Seed default 'alas' instance if none exist
  const existingFiles = fs.readdirSync(instancesDir).filter((f) => f.endsWith('.json'));
  if (existingFiles.length === 0 && Object.keys(templateData).length > 0) {
    fs.writeFileSync(path.join(instancesDir, 'alas.json'), JSON.stringify(templateData, null, 2), 'utf8');
  }

  const schemaCache = new Map<string, { etag: string; payload: Buffer }>();
  const runtimes = new Map<string, InstanceRuntime>();
  let updaterState: string | number = 0;

  const listInstanceNames = (): string[] =>
    fs
      .readdirSync(instancesDir)
      .filter((f) => f.endsWith('.json') && !f.startsWith('template'))
      .map((f) => f.replace(/\.json$/, ''))
      .sort();

  const getMod = (name: string): string => {
    const parts = name.split('.');
    return parts.length > 1 ? parts[parts.length - 1] : 'alas';
  };

  const getRuntime = (name: string): InstanceRuntime => {
    let rt = runtimes.get(name);
    if (!rt) {
      rt = {
        name,
        mod: getMod(name),
        state: 2,
        ring: [],
        pendingBatch: [],
        nextSeq: 1,
        timer: null,
        subscribers: new Set(),
      };
      runtimes.set(name, rt);
    }
    return rt;
  };

  const pushLog = (rt: InstanceRuntime, level: LogEntry['level'], msg: string): void => {
    const entry: LogEntry = {
      id: rt.nextSeq++,
      ts: formatTimestamp(),
      level,
      msg,
    };
    rt.ring.push(entry);
    if (rt.ring.length > RING_MAX) {
      rt.ring.splice(0, rt.ring.length - RING_MAX);
    }
    rt.pendingBatch.push(entry);
  };

  const sampleMessages: Array<{ level: LogEntry['level']; msg: string }> = [
    { level: 'INFO', msg: '<<< SCREENSHOT >>> method=nemu_ipc cost=14.2ms' },
    { level: 'INFO', msg: 'Click ( 918,  532) @ BATTLE_PREPARE' },
    { level: 'INFO', msg: 'OCR [Oil]: 12840 / 25000 (92ms)' },
    { level: 'INFO', msg: 'Fleet 1 emotion: 148, Fleet 2 emotion: 136' },
    { level: 'WARNING', msg: 'Stage clear check delayed, retrying template match (0.81 < 0.85)' },
    { level: 'INFO', msg: 'Commission [Oil Extraction] completed, collecting rewards' },
    { level: 'ERROR', msg: 'ADB connection hiccup detected, attempting fast reconnect...' },
    { level: 'INFO', msg: 'Scheduler next task check: Research -> 2026-12-01 20:15:00' },
  ];

  const startInstance = (name: string): InstanceRuntime => {
    const rt = getRuntime(name);
    if (rt.state === 1) return rt;
    rt.state = 1;
    pushLog(rt, 'INFO', `[${name}] Process started (mod=${rt.mod})`);
    pushLog(rt, 'INFO', 'Loading AzurLaneConfig & OCR engine...');
    let tick = 0;
    rt.timer = setInterval(() => {
      const sample = sampleMessages[tick % sampleMessages.length];
      tick++;
      pushLog(rt, sample.level, sample.msg);
    }, 650);
    return rt;
  };

  const stopInstance = (name: string, reason = 'Manual stop'): InstanceRuntime => {
    const rt = getRuntime(name);
    if (rt.timer) {
      clearInterval(rt.timer);
      rt.timer = null;
    }
    rt.state = reason === 'Update' ? 4 : 2;
    pushLog(rt, 'INFO', `[${name}] exited. Reason: ${reason}`);
    return rt;
  };

  // 50ms micro-batch broadcaster
  const flushTimer = setInterval(() => {
    for (const rt of runtimes.values()) {
      if (rt.subscribers.size === 0 || rt.pendingBatch.length === 0) continue;
      const payload = JSON.stringify({
        type: 'frame',
        state: rt.state,
        logs: rt.pendingBatch.splice(0),
      });
      for (const ws of rt.subscribers) {
        if (ws.readyState === 1) {
          ws.send(payload);
        }
      }
    }
  }, BATCH_MS);

  const getSchemaPayload = (lang: string, mod: string) => {
    const safeLang = ['zh-CN', 'en-US', 'ja-JP', 'zh-TW'].includes(lang) ? lang : 'zh-CN';
    const key = `${mod}:${safeLang}`;
    let cached = schemaCache.get(key);
    if (!cached) {
      const i18nFile = path.join(i18nDir, `${safeLang}.json`);
      const i18nData = fs.existsSync(i18nFile) ? loadJson(i18nFile) : {};
      const payload = Buffer.from(
        JSON.stringify({
          lang: safeLang,
          mod,
          menu: menuData,
          args: argsData,
          i18n: i18nData,
        }),
        'utf8'
      );
      const etag = `"${crypto.createHash('sha256').update(payload).digest('hex').slice(0, 16)}"`;
      cached = { etag, payload };
      schemaCache.set(key, cached);
    }
    return cached;
  };

  const readInstanceConfig = (name: string): Record<string, any> | null => {
    const file = path.join(instancesDir, `${name}.json`);
    if (!fs.existsSync(file)) return null;
    return loadJson(file);
  };

  const writeInstanceConfig = (name: string, data: Record<string, any>): void => {
    const file = path.join(instancesDir, `${name}.json`);
    fs.writeFileSync(file, JSON.stringify(data, null, 2), 'utf8');
  };

  const parseValue = (raw: any, valuetype?: string): any => {
    if (raw === '' || raw === null || raw === undefined) return null;
    if (valuetype === 'bool') {
      if (Array.isArray(raw)) return raw.length > 0;
      if (typeof raw === 'string') return ['true', '1', 'yes', 'on'].includes(raw.toLowerCase());
      return Boolean(raw);
    }
    if (valuetype === 'int') {
      const n = Number(raw);
      if (!Number.isInteger(n)) throw new Error('Expected integer');
      return n;
    }
    if (valuetype === 'float') {
      const n = Number(raw);
      if (!Number.isFinite(n)) throw new Error('Expected number');
      return n;
    }
    if (valuetype === 'str') return String(raw);
    return raw;
  };

  const getScheduler = (name: string) => {
    const rt = getRuntime(name);
    const data = readInstanceConfig(name) ?? {};
    const nowStr = formatDateTime();
    const pending: Array<{ command: string; next_run: string }> = [];
    const waiting: Array<{ command: string; next_run: string }> = [];

    for (const [taskName, taskObj] of Object.entries<any>(data)) {
      if (taskName === 'Alas' || !taskObj?.Scheduler) continue;
      const enabled = Boolean(taskObj.Scheduler.Enable);
      if (!enabled) continue;
      const nextRun = String(taskObj.Scheduler.NextRun || '2020-01-01 00:00:00');
      const item = { command: taskName, next_run: nextRun };
      if (nextRun <= nowStr) {
        pending.push(item);
      } else {
        waiting.push(item);
      }
    }

    pending.sort((a, b) => a.next_run.localeCompare(b.next_run));
    waiting.sort((a, b) => a.next_run.localeCompare(b.next_run));

    const running = rt.state === 1 && pending.length > 0 ? [pending[0]] : [];
    const pendingRest = rt.state === 1 && pending.length > 0 ? pending.slice(1) : pending;
    return { state: rt.state, running, pending: pendingRest, waiting };
  };

  const handleHttp = async (req: IncomingMessage, res: ServerResponse, next: () => void) => {
    const rawUrl = req.url || '/';
    if (!rawUrl.startsWith('/api/')) return next();

    const url = new URL(rawUrl, 'http://localhost');
    const pathname = url.pathname;
    const method = (req.method || 'GET').toUpperCase();

    try {
      if (method === 'GET' && pathname === '/api/system') {
        return sendJson(res, 200, {
          auth_required: false,
          language: 'zh-CN',
          theme: 'default',
          enable_reload: false,
          electron: false,
          mode: 'node-bridge',
        });
      }

      if (method === 'POST' && pathname === '/api/auth/verify') {
        return sendJson(res, 200, { ok: true });
      }

      if (method === 'GET' && pathname === '/api/meta/schema') {
        const lang = url.searchParams.get('lang') || 'zh-CN';
        const mod = url.searchParams.get('mod') || 'alas';
        const { etag, payload } = getSchemaPayload(lang, mod);
        if (req.headers['if-none-match'] === etag) {
          res.writeHead(304, { ETag: etag, 'Cache-Control': 'public, max-age=60' });
          res.end();
          return;
        }
        res.writeHead(200, {
          'Content-Type': 'application/json; charset=utf-8',
          ETag: etag,
          'Cache-Control': 'public, max-age=60',
        });
        res.end(payload);
        return;
      }

      if (method === 'GET' && pathname === '/api/instances') {
        const names = listInstanceNames();
        return sendJson(res, 200, {
          instances: names.map((name) => {
            const rt = getRuntime(name);
            return { name, mod: rt.mod, state: rt.state };
          }),
          templates: ['template-alas'],
        });
      }

      if (method === 'POST' && pathname === '/api/instances') {
        const body = await readJsonBody(req);
        const name = String(body.name || '').trim();
        const copyFrom = String(body.copy_from || 'template-alas');
        const errCode = validateInstanceName(name, listInstanceNames());
        if (errCode) return sendJson(res, 400, { error: errCode });

        const sourceData =
          copyFrom === 'template-alas'
            ? templateData
            : readInstanceConfig(copyFrom) ?? templateData;
        writeInstanceConfig(name, sourceData);
        const rt = getRuntime(name);
        return sendJson(res, 201, { name, mod: rt.mod, state: rt.state });
      }

      if (method === 'POST' && pathname === '/api/instances/import') {
        const body = await readJsonBody(req);
        let rawName = String(body.name || '').trim();
        if (rawName.toLowerCase().endsWith('.json')) rawName = rawName.slice(0, -5);
        let modName = String(body.mod || '').trim();
        let configName = rawName;
        if (!modName && rawName.includes('.')) {
          const idx = rawName.lastIndexOf('.');
          configName = rawName.slice(0, idx);
          modName = rawName.slice(idx + 1);
        } else {
          modName = modName || 'alas';
        }
        const errCode = validateInstanceName(configName, []);
        if (errCode) return sendJson(res, 400, { error: errCode });
        if (!body.data || typeof body.data !== 'object') {
          return sendJson(res, 400, { error: 'InvalidJSON' });
        }
        const mergeTpl = (tpl: any, inc: any): any => {
          if (!tpl || typeof tpl !== 'object' || !inc || typeof inc !== 'object') return inc;
          const out: Record<string, any> = {};
          for (const [k, v] of Object.entries(tpl)) {
            out[k] = k in inc ? mergeTpl(v, inc[k]) : structuredClone(v);
          }
          for (const [k, v] of Object.entries(inc)) {
            if (!(k in out)) out[k] = v;
          }
          return out;
        };
        const merged = mergeTpl(templateData, body.data);
        const fullKey = modName === 'alas' ? configName : `${configName}.${modName}`;
        writeInstanceConfig(fullKey, merged);
        const rt = getRuntime(fullKey);
        return sendJson(res, 200, {
          name: fullKey,
          mod: modName,
          state: rt.state,
          task_count: Object.keys(merged).length,
        });
      }

      const instMatch = pathname.match(/^\/api\/instances\/([^/]+)(?:\/(.*))?$/);
      if (instMatch) {
        const name = decodeURIComponent(instMatch[1]);
        const sub = instMatch[2] || '';

        if (method === 'DELETE' && !sub) {
          stopInstance(name);
          const file = path.join(instancesDir, `${name}.json`);
          if (fs.existsSync(file)) fs.unlinkSync(file);
          runtimes.delete(name);
          return sendJson(res, 200, { ok: true });
        }

        if (method === 'POST' && sub === 'start') {
          const rt = startInstance(name);
          return sendJson(res, 200, { name, state: rt.state });
        }

        if (method === 'POST' && sub === 'stop') {
          const rt = stopInstance(name);
          return sendJson(res, 200, { name, state: rt.state });
        }

        if (method === 'GET' && sub === 'export') {
          const data = readInstanceConfig(name);
          if (!data) return sendJson(res, 404, { detail: 'Not found' });
          res.writeHead(200, {
            'Content-Type': 'application/json; charset=utf-8',
            'Content-Disposition': `attachment; filename="${name}.json"`,
          });
          res.end(JSON.stringify(data, null, 2));
          return;
        }

        if (method === 'GET' && sub === 'config') {
          const data = readInstanceConfig(name);
          if (!data) return sendJson(res, 404, { detail: 'Not found' });
          return sendJson(res, 200, { name, data });
        }

        if (method === 'PATCH' && sub === 'config') {
          const data = readInstanceConfig(name);
          if (!data) return sendJson(res, 404, { detail: 'Not found' });
          const body = await readJsonBody(req);
          const patches: Record<string, any> = body.patches || {};
          const updated: Record<string, any> = {};
          const invalid: Record<string, string> = {};
          const nowMs = Date.now();

          for (const [dottedKey, rawVal] of Object.entries(patches)) {
            const meta = deepGet(argsData, dottedKey, {});
            if (!meta || typeof meta !== 'object') continue;
            let parsed: any;
            try {
              parsed = parseValue(rawVal, meta.valuetype);
            } catch (e: any) {
              invalid[dottedKey] = e?.message || 'Invalid value';
              continue;
            }
            if (parsed === null) parsed = meta.value;

            if (dottedKey.endsWith('un') && typeof parsed === 'string' && RE_DATETIME.test(parsed)) {
              const dt = new Date(parsed.replace(' ', 'T'));
              if (nowMs - dt.getTime() > 31 * 86400 * 1000) {
                parsed = '';
              }
            }

            if (meta.validate === 'datetime' && parsed !== '') {
              if (typeof parsed !== 'string' || !RE_DATETIME.test(parsed)) {
                invalid[dottedKey] = 'Expected YYYY-MM-DD HH:MM:SS';
                continue;
              }
            } else if (typeof meta.validate === 'string' && meta.validate) {
              const re = new RegExp(`^(?:${meta.validate})$`);
              if (!re.test(String(parsed))) {
                invalid[dottedKey] = `Mismatch /${meta.validate}/`;
                continue;
              }
            }

            deepSet(data, dottedKey, parsed);
            updated[dottedKey] = parsed;

            // Mirror ConfigUpdater.save_callback: Emotion.*.Value -> *Record timestamp
            if (dottedKey.includes('Emotion') && dottedKey.includes('Value')) {
              const parts = dottedKey.split('.');
              parts[parts.length - 1] = parts[parts.length - 1].replace('Value', 'Record');
              const recordKey = parts.join('.');
              const ts = formatDateTime();
              deepSet(data, recordKey, ts);
              updated[recordKey] = ts;
            }
          }

          if (Object.keys(updated).length > 0) {
            writeInstanceConfig(name, data);
          }
          return sendJson(res, 200, { updated, invalid });
        }

        if (method === 'GET' && sub === 'scheduler') {
          return sendJson(res, 200, getScheduler(name));
        }

        if (method === 'GET' && sub === 'logs/download') {
          const rt = getRuntime(name);
          const content = rt.ring.map((item) => `${item.ts} | ${item.level} | ${item.msg}`).join('\n');
          res.writeHead(200, {
            'Content-Type': 'text/plain; charset=utf-8',
            'Content-Disposition': `attachment; filename="${name}_log.txt"`,
          });
          res.end(content);
          return;
        }

        if (method === 'POST' && sub === 'logs/clear') {
          const rt = getRuntime(name);
          rt.ring = [];
          rt.pendingBatch = [];
          return sendJson(res, 200, { ok: true });
        }

        if (method === 'POST' && sub === 'logs/burst') {
          const body = await readJsonBody(req);
          const count = Math.min(Math.max(Number(body.count) || 2000, 1), 20000);
          const rt = getRuntime(name);
          for (let i = 0; i < count; i++) {
            const sample = sampleMessages[i % sampleMessages.length];
            pushLog(rt, sample.level, `[Burst #${i + 1}] ${sample.msg}`);
          }
          return sendJson(res, 200, { pushed: count });
        }
      }

      if (method === 'GET' && pathname === '/api/updater') {
        return sendJson(res, 200, {
          state: updaterState,
          has_update: updaterState === 1,
          app_version: '0.1.0',
          branch: 'master',
          repository: 'https://github.com/LmeSzinc/AzurLaneAutoScript',
          local: null,
          upstream: null,
          behind_count: 0,
          summary: 'Vite 本地桥接模式（打包版支持在线拉取 GitHub 最近推送）。',
          history: [],
          can_apply_update: false,
          error: null,
        });
      }

      if (method === 'POST' && pathname === '/api/updater/check') {
        updaterState = 0;
        return sendJson(res, 200, {
          state: 0,
          has_update: false,
          app_version: '0.1.0',
          branch: 'master',
          repository: 'https://github.com/LmeSzinc/AzurLaneAutoScript',
          local: null,
          upstream: null,
          behind_count: 0,
          summary: 'Vite 本地桥接模式（打包版支持在线拉取 GitHub 最近推送）。',
          history: [],
          can_apply_update: false,
          error: null,
        });
      }

      if (method === 'POST' && pathname === '/api/updater/cancel') {
        updaterState = 'cancel';
        return sendJson(res, 200, { state: updaterState });
      }

      return sendJson(res, 404, { detail: 'API route not found' });
    } catch (err: any) {
      return sendJson(res, 500, { detail: err?.message || 'Internal error' });
    }
  };

  const attachWebSocket = (httpServer: any) => {
    if (!httpServer) return;
    const wss = new WebSocketServer({ noServer: true });
    httpServer.on('upgrade', (req: IncomingMessage, socket: any, head: Buffer) => {
      const reqUrl = req.url || '';
      const match = reqUrl.match(/^\/ws\/instances\/([^/?]+)/);
      if (!match) return;
      const name = decodeURIComponent(match[1]);
      wss.handleUpgrade(req, socket, head, (ws) => {
        const rt = getRuntime(name);
        rt.subscribers.add(ws);
        ws.send(
          JSON.stringify({
            type: 'snapshot',
            state: rt.state,
            logs: rt.ring,
          })
        );
        ws.on('message', (raw) => {
          if (raw.toString() === 'ping') {
            ws.send('pong');
          }
        });
        ws.on('close', () => {
          rt.subscribers.delete(ws);
        });
      });
    });
    httpServer.on('close', () => {
      clearInterval(flushTimer);
      for (const rt of runtimes.values()) {
        if (rt.timer) clearInterval(rt.timer);
      }
      wss.close();
    });
  };

  return { handleHttp, attachWebSocket };
}

export function alasBridgePlugin(): Plugin {
  let rootDir = process.cwd();
  return {
    name: 'alas-bridge-plugin',
    configResolved(config) {
      rootDir = config.root;
    },
    configureServer(server: ViteDevServer) {
      const ctx = createBridgeContext(rootDir);
      server.middlewares.use(ctx.handleHttp);
      ctx.attachWebSocket(server.httpServer);
    },
    configurePreviewServer(server: PreviewServer) {
      const ctx = createBridgeContext(rootDir);
      server.middlewares.use(ctx.handleHttp);
      ctx.attachWebSocket(server.httpServer);
    },
  };
}
