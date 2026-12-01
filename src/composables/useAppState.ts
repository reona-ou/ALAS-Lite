import { computed, reactive, shallowRef } from 'vue';
import type {
  InstanceSummary,
  InstanceStateCode,
  SchemaBundle,
  SystemInfo,
} from '../types/alas';
import * as api from '../services/api';

export type ActiveSurface =
  | { kind: 'instance'; name: string; page: 'overview' | 'logs' | 'task'; task?: string }
  | { kind: 'home' }
  | { kind: 'manage' }
  | { kind: 'updater' };

const state = reactive({
  lang: (() => {
    try {
      return localStorage.getItem('alas-lang') || 'zh-CN';
    } catch {
      return 'zh-CN';
    }
  })(),
  instances: [] as InstanceSummary[],
  templates: ['template-alas'] as string[],
  activeSurface: { kind: 'instance', name: 'alas', page: 'overview' } as ActiveSurface,
  loadingSchema: false,
  loadingConfig: false,
  authRequired: false,
  authenticated: true,
  systemInfo: null as SystemInfo | null,
  toast: null as { id: number; text: string; tone: 'info' | 'success' | 'error' } | null,
  mobileTab: 'overview' as 'overview' | 'logs' | 'config',
  sidebarOpen: false,
});

const schemaRef = shallowRef<SchemaBundle | null>(null);
const configDataRef = shallowRef<Record<string, any>>({});

let toastCounter = 0;
let toastTimer: ReturnType<typeof setTimeout> | null = null;

export function showToast(text: string, tone: 'info' | 'success' | 'error' = 'info'): void {
  toastCounter++;
  state.toast = { id: toastCounter, text, tone };
  if (toastTimer) clearTimeout(toastTimer);
  toastTimer = setTimeout(() => {
    state.toast = null;
  }, 2600);
}

export function deepGet(obj: Record<string, any> | null | undefined, path: string, fallback: any = undefined): any {
  if (!obj) return fallback;
  const parts = path.split('.');
  let cur: any = obj;
  for (const part of parts) {
    if (cur == null || typeof cur !== 'object' || !(part in cur)) return fallback;
    cur = cur[part];
  }
  return cur;
}

export function deepCloneSet(obj: Record<string, any>, path: string, value: any): Record<string, any> {
  const parts = path.split('.');
  const root = { ...obj };
  let cur: Record<string, any> = root;
  for (let i = 0; i < parts.length - 1; i++) {
    const part = parts[i];
    cur[part] = cur[part] && typeof cur[part] === 'object' ? { ...cur[part] } : {};
    cur = cur[part];
  }
  cur[parts[parts.length - 1]] = value;
  return root;
}

export function t(key: string, fallback?: string): string {
  const i18n = schemaRef.value?.i18n;
  const val = deepGet(i18n, key);
  if (typeof val === 'string' && val.length > 0) return val;
  return fallback ?? key.split('.').pop() ?? key;
}

export async function loadSchemaFor(lang: string, mod = 'alas'): Promise<void> {
  state.loadingSchema = true;
  try {
    const bundle = await api.fetchSchema(lang, mod);
    schemaRef.value = bundle;
    document.documentElement.lang = lang;
  } finally {
    state.loadingSchema = false;
  }
}

export async function refreshInstances(): Promise<void> {
  const res = await api.fetchInstances();
  state.instances = res.instances;
  state.templates = res.templates;
  if (state.activeSurface.kind === 'instance' && res.instances.length > 0) {
    const currentName = state.activeSurface.name;
    if (!res.instances.some((i) => i.name === currentName)) {
      state.activeSurface = { kind: 'instance', name: res.instances[0].name, page: 'overview' };
    }
  }
}

export async function selectInstance(
  name: string,
  page: 'overview' | 'logs' | 'task' = 'overview',
  task?: string
): Promise<void> {
  const inst = state.instances.find((i) => i.name === name);
  const mod = inst?.mod || 'alas';
  state.activeSurface = { kind: 'instance', name, page, task };
  state.sidebarOpen = false;

  if (!schemaRef.value || schemaRef.value.mod !== mod || schemaRef.value.lang !== state.lang) {
    await loadSchemaFor(state.lang, mod);
  }
  state.loadingConfig = true;
  try {
    const res = await api.fetchInstanceConfig(name);
    configDataRef.value = res.data;
  } finally {
    state.loadingConfig = false;
  }
}

export async function reloadActiveConfig(): Promise<void> {
  if (state.activeSurface.kind !== 'instance') return;
  const res = await api.fetchInstanceConfig(state.activeSurface.name);
  configDataRef.value = res.data;
}

export function updateInstanceStateLocal(name: string, nextState: InstanceStateCode): void {
  const idx = state.instances.findIndex((i) => i.name === name);
  if (idx >= 0) {
    const copy = [...state.instances];
    copy[idx] = { ...copy[idx], state: nextState };
    state.instances = copy;
  }
}

export function applyConfigUpdatesLocal(updates: Record<string, any>): void {
  let next = configDataRef.value;
  for (const [k, v] of Object.entries(updates)) {
    next = deepCloneSet(next, k, v);
  }
  configDataRef.value = next;
}

export async function setLanguage(lang: string): Promise<void> {
  state.lang = lang;
  try {
    localStorage.setItem('alas-lang', lang);
  } catch {
    // Ignore
  }
  const mod = schemaRef.value?.mod || 'alas';
  await loadSchemaFor(lang, mod);
}

export async function bootstrapApp(): Promise<void> {
  try {
    const info = await api.fetchSystemInfo();
    state.systemInfo = info;
    state.authRequired = info.auth_required;
    if (!localStorage.getItem('alas-lang') && info.language) {
      state.lang = info.language;
    }
  } catch {
    // Continue in offline/mock fallback
  }

  try {
    await Promise.all([loadSchemaFor(state.lang, 'alas'), refreshInstances()]);
    state.authenticated = true;
    if (state.activeSurface.kind === 'instance') {
      const currentName = state.activeSurface.name;
      const target =
        state.instances.find((i) => i.name === currentName)?.name ??
        state.instances[0]?.name;
      if (target) {
        await selectInstance(target, 'overview');
      }
    }
  } catch (err: any) {
    if (err?.message === 'UNAUTHORIZED') {
      state.authenticated = false;
    } else {
      showToast(err?.message || '初始化加载失败', 'error');
    }
  }
}

export function useAppState() {
  const activeInstanceName = computed(() =>
    state.activeSurface.kind === 'instance' ? state.activeSurface.name : null
  );
  const activeInstance = computed(() =>
    state.instances.find((i) => i.name === activeInstanceName.value) || null
  );

  return {
    state,
    schema: schemaRef,
    configData: configDataRef,
    activeInstanceName,
    activeInstance,
    t,
    deepGet,
    showToast,
    setLanguage,
    refreshInstances,
    selectInstance,
    reloadActiveConfig,
    updateInstanceStateLocal,
    applyConfigUpdatesLocal,
    bootstrapApp,
  };
}
