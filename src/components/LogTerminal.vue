<script setup lang="ts">
import { useVirtualizer } from '@tanstack/vue-virtual';
import { computed, nextTick, ref, watch } from 'vue';
import { burstTestLogs, clearInstanceLogs } from '../services/api';
import { useAppState } from '../composables/useAppState';
import { useLogStream } from '../composables/useLogStream';
import type { InstanceStateCode, LogEntry, LogLevel } from '../types/alas';

const props = withDefaults(
  defineProps<{
    instanceName: string;
    compact?: boolean;
  }>(),
  { compact: false }
);

const { t, state, updateInstanceStateLocal, showToast } = useAppState();

const maxLines = ref<number>(5000);
const enabledLevels = ref<Set<LogLevel>>(new Set(['INFO', 'WARNING', 'ERROR', 'CRITICAL']));
const searchQuery = ref('');
const scrollParentRef = ref<HTMLElement | null>(null);
const autoScroll = ref(true);
const unreadCount = ref(0);

const instanceRef = computed(() => props.instanceName);

const { logs, connected, clearLocal } = useLogStream({
  instanceName: instanceRef,
  maxLines,
  onStateChange: (nextState: InstanceStateCode) => {
    updateInstanceStateLocal(props.instanceName, nextState);
  },
  onBatchCommitted: (added: number) => {
    if (autoScroll.value) {
      nextTick(() => scrollToBottom());
    } else if (added > 0) {
      unreadCount.value += added;
    }
  },
});

const filteredLogs = computed<LogEntry[]>(() => {
  const levels = enabledLevels.value;
  const q = searchQuery.value.trim().toLowerCase();
  const all = logs.value;

  if (levels.size === 4 && !q) {
    return all;
  }
  return all.filter((entry) => {
    if (!levels.has(entry.level)) return false;
    if (q && !entry.msg.toLowerCase().includes(q) && !entry.ts.toLowerCase().includes(q)) {
      return false;
    }
    return true;
  });
});

const virtualizer = useVirtualizer(
  computed(() => ({
    count: filteredLogs.value.length,
    getScrollElement: () => scrollParentRef.value,
    estimateSize: () => 24,
    overscan: 14,
  }))
);

const virtualRows = computed(() => virtualizer.value.getVirtualItems());
const totalSize = computed(() => virtualizer.value.getTotalSize());

function scrollToBottom() {
  const el = scrollParentRef.value;
  if (!el) return;
  const count = filteredLogs.value.length;
  if (count > 0) {
    virtualizer.value.scrollToIndex(count - 1, { align: 'end' });
  }
  autoScroll.value = true;
  unreadCount.value = 0;
}

function onScroll() {
  const el = scrollParentRef.value;
  if (!el) return;
  const distanceToBottom = el.scrollHeight - el.scrollTop - el.clientHeight;
  if (distanceToBottom < 20) {
    autoScroll.value = true;
    unreadCount.value = 0;
  } else {
    autoScroll.value = false;
  }
}

watch(
  () => filteredLogs.value.length,
  () => {
    if (autoScroll.value) {
      nextTick(() => scrollToBottom());
    }
  }
);

function toggleLevel(level: LogLevel) {
  const next = new Set(enabledLevels.value);
  if (next.has(level)) {
    if (next.size > 1) next.delete(level);
  } else {
    next.add(level);
  }
  enabledLevels.value = next;
}

async function handleClear() {
  clearLocal();
  unreadCount.value = 0;
  await clearInstanceLogs(props.instanceName).catch(() => undefined);
}

async function handleBurstTest() {
  try {
    await burstTestLogs(props.instanceName, 5000);
    showToast('已推送 5,000 条压测日志', 'info');
  } catch (err: any) {
    showToast(err?.message || '压测失败', 'error');
  }
}

function highlightParts(text: string): Array<{ text: string; hit: boolean }> {
  const q = searchQuery.value.trim();
  if (!q) return [{ text, hit: false }];
  const lower = text.toLowerCase();
  const qLower = q.toLowerCase();
  const parts: Array<{ text: string; hit: boolean }> = [];
  let idx = 0;
  while (idx < text.length) {
    const pos = lower.indexOf(qLower, idx);
    if (pos === -1) {
      parts.push({ text: text.slice(idx), hit: false });
      break;
    }
    if (pos > idx) {
      parts.push({ text: text.slice(idx, pos), hit: false });
    }
    parts.push({ text: text.slice(pos, pos + q.length), hit: true });
    idx = pos + q.length;
  }
  return parts;
}

const levelBadgeClass: Record<LogLevel, string> = {
  INFO: 'text-sky-300',
  WARNING: 'text-amber-300',
  ERROR: 'text-rose-400 font-semibold',
  CRITICAL: 'text-red-300 bg-red-950/80 px-1 rounded font-bold',
};

const levelMsgClass: Record<LogLevel, string> = {
  INFO: 'text-slate-100',
  WARNING: 'text-amber-200',
  ERROR: 'text-rose-200',
  CRITICAL: 'text-red-200 font-semibold',
};
</script>

<template>
  <section
    aria-label="运行日志终端"
    class="flex flex-col rounded-xl border border-(--border-subtle) bg-(--surface-panel) shadow-xs overflow-hidden"
    :class="compact ? 'h-[360px]' : 'h-[calc(100dvh-7.5rem)] min-h-[380px]'"
  >
    <div class="flex flex-wrap items-center gap-2 border-b border-(--border-subtle) bg-(--surface-elevated) px-3 py-2 text-xs">
      <div class="flex items-center gap-1.5 font-medium text-(--text-primary)">
        <span
          class="inline-block size-2 rounded-full"
          :class="connected ? 'bg-emerald-500' : 'bg-amber-500'"
          aria-hidden="true"
        />
        <span>{{ t('Gui.Overview.Log', '日志') }}</span>
        <span class="rounded bg-(--surface-panel) px-1.5 py-0.5 font-mono text-[11px] text-(--text-secondary)">
          {{ filteredLogs.length }} / {{ logs.length }}
        </span>
      </div>

      <div class="flex items-center gap-1" role="group" aria-label="日志级别过滤">
        <button
          v-for="lvl in (['INFO', 'WARNING', 'ERROR', 'CRITICAL'] as LogLevel[])"
          :key="lvl"
          type="button"
          class="rounded px-2 py-1 font-mono text-[11px] transition cursor-pointer border"
          :class="
            enabledLevels.has(lvl)
              ? 'border-(--accent-primary) bg-(--accent-primary)/15 text-(--text-primary) font-semibold'
              : 'border-(--border-subtle) bg-transparent text-(--text-muted) opacity-60'
          "
          :aria-pressed="enabledLevels.has(lvl)"
          @click="toggleLevel(lvl)"
        >
          {{ lvl }}
        </button>
      </div>

      <search class="flex-1 min-w-[160px] max-w-[260px]">
        <label class="visually-hidden" :for="`log-search-${instanceName}`">搜索日志</label>
        <input
          :id="`log-search-${instanceName}`"
          v-model="searchQuery"
          type="search"
          placeholder="过滤关键字..."
          class="field-control w-full px-2.5 py-1 text-xs"
        />
      </search>

      <div class="ml-auto flex flex-wrap items-center gap-1.5">
        <label class="flex items-center gap-1 text-(--text-secondary)">
          <span>上限</span>
          <select v-model.number="maxLines" class="field-control px-1.5 py-1 text-xs">
            <option :value="1000">1,000</option>
            <option :value="5000">5,000</option>
            <option :value="10000">10,000</option>
            <option :value="20000">20,000</option>
          </select>
        </label>

        <button
          v-if="state.systemInfo?.mode === 'node-bridge'"
          type="button"
          class="rounded-md border border-(--border-strong) bg-(--surface-panel) px-2 py-1 text-xs text-(--text-primary) hover:bg-(--surface-elevated) cursor-pointer"
          title="模拟推送 5,000 条日志验证虚拟滚动性能"
          @click="handleBurstTest"
        >
          +5000 压测
        </button>

        <a
          :href="`/api/instances/${encodeURIComponent(instanceName)}/logs/download`"
          class="rounded-md border border-(--border-strong) bg-(--surface-panel) px-2 py-1 text-xs text-(--text-primary) hover:bg-(--surface-elevated) no-underline"
        >
          下载 .txt
        </a>

        <button
          type="button"
          class="rounded-md border border-(--border-strong) bg-(--surface-panel) px-2 py-1 text-xs text-(--text-primary) hover:bg-(--surface-elevated) cursor-pointer"
          @click="handleClear"
        >
          {{ t('Gui.Button.ClearLog', '清空日志') }}
        </button>
      </div>
    </div>

    <div class="relative flex-1 min-h-0 bg-(--surface-terminal)">
      <div
        ref="scrollParentRef"
        role="log"
        aria-live="off"
        tabindex="0"
        class="terminal-scroller h-full w-full font-mono text-xs leading-6 px-3 py-2"
        @scroll="onScroll"
      >
        <div
          v-if="filteredLogs.length === 0"
          class="flex h-full items-center justify-center text-slate-500 text-xs"
        >
          暂无日志输出
        </div>

        <div
          v-else
          :style="{ height: `${totalSize}px`, width: '100%', position: 'relative' }"
        >
          <div
            v-for="vRow in virtualRows"
            :key="filteredLogs[vRow.index].id"
            :data-index="vRow.index"
            :ref="(el) => el && virtualizer.measureElement(el as Element)"
            :style="{
              position: 'absolute',
              top: 0,
              left: 0,
              width: '100%',
              transform: `translateY(${vRow.start}px)`,
            }"
            class="flex items-baseline gap-2 whitespace-pre-wrap break-all py-0.5 hover:bg-white/5 px-1 rounded"
          >
            <span class="shrink-0 text-slate-500 select-none">{{ filteredLogs[vRow.index].ts }}</span>
            <span class="shrink-0 w-[68px]" :class="levelBadgeClass[filteredLogs[vRow.index].level]">
              {{ filteredLogs[vRow.index].level }}
            </span>
            <span :class="levelMsgClass[filteredLogs[vRow.index].level]">
              <template v-for="(part, idx) in highlightParts(filteredLogs[vRow.index].msg)" :key="idx">
                <mark v-if="part.hit" class="bg-amber-400 text-slate-950 rounded-xs px-0.5">{{ part.text }}</mark>
                <template v-else>{{ part.text }}</template>
              </template>
            </span>
          </div>
        </div>
      </div>

      <button
        v-if="!autoScroll"
        type="button"
        class="absolute bottom-3 right-4 z-10 flex items-center gap-1.5 rounded-full bg-sky-600 px-3.5 py-1.5 text-xs font-medium text-white shadow-lg hover:bg-sky-500 cursor-pointer"
        @click="scrollToBottom"
      >
        <span>回到底部</span>
        <span v-if="unreadCount > 0" class="rounded-full bg-white/20 px-1.5 py-0.5 font-mono text-[11px]">
          +{{ unreadCount }}
        </span>
      </button>
    </div>
  </section>
</template>
