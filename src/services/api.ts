import type {
  AutoUpdateStatus,
  FrontendUpdaterStatus,
  InstanceSummary,
  SchedulerResponse,
  SchemaBundle,
  SystemInfo,
  UpdaterStatus,
} from '../types/alas';

const TOKEN_STORAGE_KEY = 'alas-auth-token';

export function getAuthToken(): string {
  try {
    return localStorage.getItem(TOKEN_STORAGE_KEY) || '';
  } catch {
    return '';
  }
}

export function setAuthToken(token: string): void {
  try {
    if (token) localStorage.setItem(TOKEN_STORAGE_KEY, token);
    else localStorage.removeItem(TOKEN_STORAGE_KEY);
  } catch {
    // Ignore storage quota errors
  }
}

async function request<T>(url: string, init: RequestInit = {}): Promise<T> {
  const token = getAuthToken();
  const headers = new Headers(init.headers);
  if (token) headers.set('X-ALAS-Token', token);
  if (init.body && !headers.has('Content-Type')) {
    headers.set('Content-Type', 'application/json');
  }

  const res = await fetch(url, { ...init, headers });
  if (res.status === 401) {
    throw new Error('UNAUTHORIZED');
  }
  if (!res.ok) {
    const errBody = await res.json().catch(() => ({}));
    throw new Error(errBody.error || errBody.detail || `HTTP ${res.status}`);
  }
  return res.json() as Promise<T>;
}

const memorySchemaCache = new Map<string, { etag: string; bundle: SchemaBundle }>();

export async function fetchSystemInfo(): Promise<SystemInfo> {
  return request<SystemInfo>('/api/system');
}

export async function verifyPassword(password: string): Promise<boolean> {
  try {
    const res = await request<{ ok: boolean }>('/api/auth/verify', {
      method: 'POST',
      body: JSON.stringify({ password }),
    });
    if (res.ok) setAuthToken(password);
    return res.ok;
  } catch {
    return false;
  }
}

export async function fetchInstances(): Promise<{ instances: InstanceSummary[]; templates: string[] }> {
  return request('/api/instances');
}

export async function createInstance(name: string, copyFrom = 'template-alas'): Promise<InstanceSummary> {
  return request('/api/instances', {
    method: 'POST',
    body: JSON.stringify({ name, copy_from: copyFrom }),
  });
}

export async function importInstance(
  name: string,
  data: Record<string, any>,
  mod = 'alas'
): Promise<InstanceSummary & { task_count?: number }> {
  return request('/api/instances/import', {
    method: 'POST',
    body: JSON.stringify({ name, mod, data }),
  });
}

export async function deleteInstance(name: string): Promise<void> {
  await request(`/api/instances/${encodeURIComponent(name)}`, { method: 'DELETE' });
}

export async function startInstance(name: string): Promise<{ name: string; state: number }> {
  return request(`/api/instances/${encodeURIComponent(name)}/start`, { method: 'POST' });
}

export async function stopInstance(name: string): Promise<{ name: string; state: number }> {
  return request(`/api/instances/${encodeURIComponent(name)}/stop`, { method: 'POST' });
}

export async function fetchSchema(lang: string, mod = 'alas'): Promise<SchemaBundle> {
  const key = `${mod}:${lang}`;
  const cached = memorySchemaCache.get(key);
  const headers: Record<string, string> = {};
  const token = getAuthToken();
  if (token) headers['X-ALAS-Token'] = token;
  if (cached?.etag) headers['If-None-Match'] = cached.etag;

  const res = await fetch(
    `/api/meta/schema?lang=${encodeURIComponent(lang)}&mod=${encodeURIComponent(mod)}`,
    { headers }
  );
  if (res.status === 304 && cached) {
    return cached.bundle;
  }
  if (!res.ok) {
    throw new Error(`Schema load failed (${res.status})`);
  }
  const etag = res.headers.get('ETag') || '';
  const bundle = (await res.json()) as SchemaBundle;
  memorySchemaCache.set(key, { etag, bundle });
  return bundle;
}

export async function fetchInstanceConfig(name: string): Promise<{ name: string; data: Record<string, any> }> {
  return request(`/api/instances/${encodeURIComponent(name)}/config`);
}

export async function patchInstanceConfig(
  name: string,
  patches: Record<string, any>
): Promise<{ updated: Record<string, any>; invalid: Record<string, string> }> {
  return request(`/api/instances/${encodeURIComponent(name)}/config`, {
    method: 'PATCH',
    body: JSON.stringify({ patches }),
  });
}

export async function fetchScheduler(name: string): Promise<SchedulerResponse> {
  return request(`/api/instances/${encodeURIComponent(name)}/scheduler`);
}

export async function clearInstanceLogs(name: string): Promise<void> {
  await request(`/api/instances/${encodeURIComponent(name)}/logs/clear`, { method: 'POST' });
}

export async function burstTestLogs(name: string, count = 5000): Promise<{ pushed: number }> {
  return request(`/api/instances/${encodeURIComponent(name)}/logs/burst`, {
    method: 'POST',
    body: JSON.stringify({ count }),
  });
}

export async function fetchUpdaterStatus(): Promise<UpdaterStatus> {
  return request('/api/updater');
}

export async function triggerUpdaterAction(action: 'check' | 'run' | 'cancel'): Promise<UpdaterStatus> {
  return request(`/api/updater/${action}`, { method: 'POST' });
}

export async function fetchAutoUpdateStatus(): Promise<AutoUpdateStatus> {
  return request('/api/updater/auto-status');
}

export async function fetchFrontendUpdaterStatus(): Promise<FrontendUpdaterStatus> {
  return request('/api/updater/frontend');
}

export async function saveFrontendUpdaterConfig(payload: {
  repository?: string;
  auto_update?: boolean;
}): Promise<FrontendUpdaterStatus> {
  return request('/api/updater/frontend/config', {
    method: 'POST',
    body: JSON.stringify(payload),
  });
}

export async function saveFrontendUpdaterRepo(repository: string): Promise<FrontendUpdaterStatus> {
  return saveFrontendUpdaterConfig({ repository });
}

export async function checkFrontendUpdate(repository?: string): Promise<FrontendUpdaterStatus> {
  return request('/api/updater/frontend/check', {
    method: 'POST',
    body: JSON.stringify(repository !== undefined ? { repository } : {}),
  });
}

export async function applyFrontendUpdate(): Promise<FrontendUpdaterStatus> {
  return request('/api/updater/frontend/apply', {
    method: 'POST',
    body: JSON.stringify({}),
  });
}

export function buildWsUrl(name: string): string {
  const proto = window.location.protocol === 'https:' ? 'wss:' : 'ws:';
  const token = getAuthToken();
  const qs = token ? `?token=${encodeURIComponent(token)}` : '';
  return `${proto}//${window.location.host}/ws/instances/${encodeURIComponent(name)}${qs}`;
}
