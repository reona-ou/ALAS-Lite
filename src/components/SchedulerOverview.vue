<script setup lang="ts">
import { onMounted, onUnmounted, ref, watch } from 'vue';
import { fetchScheduler, startInstance, stopInstance } from '../services/api';
import { useAppState } from '../composables/useAppState';
import type { SchedulerResponse } from '../types/alas';
import LogTerminal from './LogTerminal.vue';

const props = defineProps<{
  instanceName: string;
}>();

const { activeInstance, t, selectInstance, updateInstanceStateLocal, showToast } = useAppState();

const scheduler = ref<SchedulerResponse>({
  state: 2,
  running: [],
  pending: [],
  waiting: [],
});
const busy = ref(false);
let pollTimer: ReturnType<typeof setTimeout> | null = null;
let disposed = false;

async function refreshScheduler() {
  try {
    const res = await fetchScheduler(props.instanceName);
    scheduler.value = res;
    updateInstanceStateLocal(props.instanceName, res.state);
  } catch {
    // Silent poll failure
  }
}

function scheduleNextPoll() {
  if (disposed) return;
  if (pollTimer) clearTimeout(pollTimer);
  const interval = document.hidden ? 15000 : 2500;
  pollTimer = setTimeout(async () => {
    await refreshScheduler();
    scheduleNextPoll();
  }, interval);
}

function onVisibilityChange() {
  if (!document.hidden) {
    refreshScheduler();
  }
  scheduleNextPoll();
}

watch(
  () => props.instanceName,
  () => {
    refreshScheduler();
  },
  { immediate: true }
);

onMounted(() => {
  scheduleNextPoll();
  document.addEventListener('visibilitychange', onVisibilityChange);
});

onUnmounted(() => {
  disposed = true;
  if (pollTimer) clearTimeout(pollTimer);
  document.removeEventListener('visibilitychange', onVisibilityChange);
});

async function handleToggleRun() {
  const isRunning = activeInstance.value?.state === 1;
  busy.value = true;
  try {
    if (isRunning) {
      const res = await stopInstance(props.instanceName);
      updateInstanceStateLocal(props.instanceName, res.state as any);
    } else {
      const res = await startInstance(props.instanceName);
      updateInstanceStateLocal(props.instanceName, res.state as any);
    }
    await refreshScheduler();
  } catch (err: any) {
    showToast(err?.message || '操作失败', 'error');
  } finally {
    busy.value = false;
  }
}
</script>

<template>
  <div class="flex flex-col gap-4">
    <div class="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-(--border-subtle) bg-(--surface-panel) px-4 py-3 shadow-xs">
      <div class="flex items-center gap-3">
        <h1 class="text-lg font-semibold text-(--text-primary)">
          {{ instanceName }} · {{ t('Gui.MenuAlas.Overview', '总览') }}
        </h1>
        <span
          class="inline-flex items-center gap-1.5 rounded-full px-2.5 py-0.5 text-xs font-medium"
          :class="{
            'bg-emerald-500/15 text-emerald-600 dark:text-emerald-300': activeInstance?.state === 1,
            'bg-slate-500/15 text-(--text-secondary)': !activeInstance || activeInstance.state === 2,
            'bg-amber-500/15 text-amber-600 dark:text-amber-300': activeInstance?.state === 3,
            'bg-sky-500/15 text-sky-600 dark:text-sky-300': activeInstance?.state === 4,
          }"
        >
          <span
            class="size-1.5 rounded-full"
            :class="activeInstance?.state === 1 ? 'bg-emerald-500 animate-pulse' : 'bg-current'"
            aria-hidden="true"
          />
          {{
            activeInstance?.state === 1
              ? t('Gui.Status.Running', '运行中')
              : activeInstance?.state === 3
                ? t('Gui.Status.Warning', '发生错误')
                : activeInstance?.state === 4
                  ? t('Gui.Status.Updating', '等待更新')
                  : t('Gui.Status.Inactive', '闲置')
          }}
        </span>
      </div>

      <div class="flex items-center gap-2">
        <button
          type="button"
          :disabled="busy"
          class="rounded-lg px-4 py-2 text-xs font-semibold text-white shadow-xs transition cursor-pointer disabled:opacity-50"
          :class="
            activeInstance?.state === 1
              ? 'bg-rose-600 hover:bg-rose-500'
              : 'bg-emerald-600 hover:bg-emerald-500'
          "
          @click="handleToggleRun"
        >
          {{
            activeInstance?.state === 1
              ? t('Gui.Button.Stop', '停止')
              : t('Gui.Button.Start', '启动')
          }}
        </button>
      </div>
    </div>

    <div class="grid grid-cols-1 gap-3 lg:grid-cols-3">
      <!-- Running -->
      <section class="layout-region rounded-xl border border-(--border-subtle) bg-(--surface-panel) p-3.5 shadow-xs">
        <header class="flex items-center justify-between border-b border-(--border-subtle) pb-2 mb-2">
          <h2 class="text-xs font-semibold uppercase tracking-wide text-emerald-600 dark:text-emerald-400">
            {{ t('Gui.Overview.Running', '运行中') }}
          </h2>
          <span class="font-mono text-xs text-(--text-muted)">{{ scheduler.running.length }}</span>
        </header>
        <p v-if="scheduler.running.length === 0" class="text-xs text-(--text-muted) py-3 text-center">
          {{ t('Gui.Overview.NoTask', '无任务') }}
        </p>
        <ul v-else class="flex flex-col gap-2 m-0 p-0 list-none">
          <li
            v-for="item in scheduler.running"
            :key="item.command"
            class="flex items-center justify-between gap-2 rounded-lg bg-emerald-500/10 px-3 py-2 text-xs"
          >
            <div class="min-w-0">
              <div class="font-medium text-(--text-primary) truncate">
                {{ t(`Task.${item.command}.name`, item.command) }}
              </div>
              <div class="font-mono text-[11px] text-(--text-secondary)">{{ item.next_run }}</div>
            </div>
            <button
              type="button"
              class="shrink-0 rounded border border-(--border-strong) bg-(--surface-panel) px-2 py-1 text-[11px] text-(--text-primary) hover:bg-(--surface-elevated) cursor-pointer"
              @click="selectInstance(instanceName, 'task', item.command)"
            >
              {{ t('Gui.Button.Setting', '设置') }}
            </button>
          </li>
        </ul>
      </section>

      <!-- Pending -->
      <section class="layout-region rounded-xl border border-(--border-subtle) bg-(--surface-panel) p-3.5 shadow-xs">
        <header class="flex items-center justify-between border-b border-(--border-subtle) pb-2 mb-2">
          <h2 class="text-xs font-semibold uppercase tracking-wide text-sky-600 dark:text-sky-400">
            {{ t('Gui.Overview.Pending', '队列中') }}
          </h2>
          <span class="font-mono text-xs text-(--text-muted)">{{ scheduler.pending.length }}</span>
        </header>
        <p v-if="scheduler.pending.length === 0" class="text-xs text-(--text-muted) py-3 text-center">
          {{ t('Gui.Overview.NoTask', '无任务') }}
        </p>
        <ul v-else class="flex flex-col gap-1.5 max-h-[190px] overflow-y-auto m-0 p-0 list-none">
          <li
            v-for="item in scheduler.pending"
            :key="item.command"
            class="flex items-center justify-between gap-2 rounded-lg bg-(--surface-elevated) px-3 py-1.5 text-xs"
          >
            <div class="min-w-0">
              <div class="font-medium text-(--text-primary) truncate">
                {{ t(`Task.${item.command}.name`, item.command) }}
              </div>
              <div class="font-mono text-[11px] text-(--text-secondary)">{{ item.next_run }}</div>
            </div>
            <button
              type="button"
              class="shrink-0 rounded border border-(--border-strong) bg-(--surface-panel) px-2 py-1 text-[11px] text-(--text-primary) hover:bg-(--surface-elevated) cursor-pointer"
              @click="selectInstance(instanceName, 'task', item.command)"
            >
              {{ t('Gui.Button.Setting', '设置') }}
            </button>
          </li>
        </ul>
      </section>

      <!-- Waiting -->
      <section class="layout-region rounded-xl border border-(--border-subtle) bg-(--surface-panel) p-3.5 shadow-xs">
        <header class="flex items-center justify-between border-b border-(--border-subtle) pb-2 mb-2">
          <h2 class="text-xs font-semibold uppercase tracking-wide text-(--text-secondary)">
            {{ t('Gui.Overview.Waiting', '等待中') }}
          </h2>
          <span class="font-mono text-xs text-(--text-muted)">{{ scheduler.waiting.length }}</span>
        </header>
        <p v-if="scheduler.waiting.length === 0" class="text-xs text-(--text-muted) py-3 text-center">
          {{ t('Gui.Overview.NoTask', '无任务') }}
        </p>
        <ul v-else class="flex flex-col gap-1.5 max-h-[190px] overflow-y-auto m-0 p-0 list-none">
          <li
            v-for="item in scheduler.waiting"
            :key="item.command"
            class="flex items-center justify-between gap-2 rounded-lg bg-(--surface-elevated) px-3 py-1.5 text-xs"
          >
            <div class="min-w-0">
              <div class="font-medium text-(--text-primary) truncate">
                {{ t(`Task.${item.command}.name`, item.command) }}
              </div>
              <div class="font-mono text-[11px] text-(--text-secondary)">{{ item.next_run }}</div>
            </div>
            <button
              type="button"
              class="shrink-0 rounded border border-(--border-strong) bg-(--surface-panel) px-2 py-1 text-[11px] text-(--text-primary) hover:bg-(--surface-elevated) cursor-pointer"
              @click="selectInstance(instanceName, 'task', item.command)"
            >
              {{ t('Gui.Button.Setting', '设置') }}
            </button>
          </li>
        </ul>
      </section>
    </div>

    <LogTerminal :instance-name="instanceName" compact />
  </div>
</template>
