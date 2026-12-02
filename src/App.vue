<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref } from 'vue';
import { fetchAutoUpdateStatus, verifyPassword } from './services/api';
import { useAppState } from './composables/useAppState';
import { useTheme } from './composables/useTheme';
import { getWebViewBridge, hasDesktopBridge, postDesktopCommand } from './utils/desktopBridge';
import HomeAndDevelopView from './components/HomeAndDevelopView.vue';
import InstanceManageView from './components/InstanceManageView.vue';
import LogTerminal from './components/LogTerminal.vue';
import SchedulerOverview from './components/SchedulerOverview.vue';
import SchemaTaskForm from './components/SchemaTaskForm.vue';

const {
  state,
  schema,
  activeInstanceName,
  t,
  bootstrapApp,
  refreshInstances,
  selectInstance,
  setLanguage,
  showToast,
} = useAppState();
const { toggleQuick } = useTheme();

const passwordInput = ref('');
const authError = ref('');
const hasTrayBridge = hasDesktopBridge();
let autoUpdatePollTimer: ReturnType<typeof setTimeout> | null = null;
let lastCoreNotified = false;
let lastFeNotified = false;

function minimizeToTray() {
  postDesktopCommand('minimize-to-tray');
}

function handleHostMessage(ev: { data?: any }) {
  const data = ev?.data;
  if (data && data.type === 'focus-instance' && typeof data.name === 'string') {
    void selectInstance(data.name, 'overview');
  }
}

async function pollStartupAutoUpdate(attempts = 0) {
  if (!state.authenticated || attempts > 35) return;
  try {
    const status = await fetchAutoUpdateStatus();
    if (status.core_status === 'updated' && !lastCoreNotified) {
      lastCoreNotified = true;
      showToast(status.core_message || 'ALAS 本体已自动更新至最新版本', 'success');
      void refreshInstances();
    }
    if (status.frontend_status === 'update_ready' && !lastFeNotified) {
      lastFeNotified = true;
      showToast(status.frontend_message || 'ALAS Lite 更新已就绪，正在自动重启...', 'success');
      postDesktopCommand('prepare-for-update');
      return;
    }
    if (status.running) {
      autoUpdatePollTimer = setTimeout(() => {
        void pollStartupAutoUpdate(attempts + 1);
      }, 2000);
    }
  } catch {
    // Silent check failure
  }
}

onMounted(async () => {
  await bootstrapApp();
  void pollStartupAutoUpdate(0);
  getWebViewBridge()?.addEventListener?.('message', handleHostMessage);
});

onUnmounted(() => {
  if (autoUpdatePollTimer) {
    clearTimeout(autoUpdatePollTimer);
    autoUpdatePollTimer = null;
  }
  getWebViewBridge()?.removeEventListener?.('message', handleHostMessage);
});

const menuGroups = computed(() => {
  const menu = schema.value?.menu;
  if (!menu) return [];
  return Object.entries(menu).map(([groupKey, group]) => ({
    groupKey,
    title: t(`Menu.${groupKey}.name`, groupKey),
    page: group.page,
    tasks: group.tasks || [],
  }));
});

const activeTaskIsTool = computed(() => {
  if (state.activeSurface.kind !== 'instance' || state.activeSurface.page !== 'task') {
    return false;
  }
  const taskName = state.activeSurface.task;
  return menuGroups.value.some((g) => g.page === 'tool' && g.tasks.includes(taskName || ''));
});

function switchMobileTab(tab: 'overview' | 'logs' | 'config') {
  state.mobileTab = tab;
  const inst = activeInstanceName.value || state.instances[0]?.name;
  if (!inst) return;
  if (tab === 'overview') {
    selectInstance(inst, 'overview');
  } else if (tab === 'logs') {
    selectInstance(inst, 'logs');
  } else {
    const firstTask = menuGroups.value[0]?.tasks[0] || 'Alas';
    const currentTask =
      state.activeSurface.kind === 'instance' && state.activeSurface.task
        ? state.activeSurface.task
        : firstTask;
    selectInstance(inst, 'task', currentTask);
  }
}

async function submitAuth() {
  authError.value = '';
  const ok = await verifyPassword(passwordInput.value);
  if (ok) {
    passwordInput.value = '';
    await bootstrapApp();
    void pollStartupAutoUpdate(0);
  } else {
    authError.value = '密码错误';
  }
}

function stateDotClass(code: number): string {
  if (code === 1) return 'bg-emerald-500';
  if (code === 3) return 'bg-amber-500';
  if (code === 4) return 'bg-sky-500';
  return 'bg-slate-400';
}
</script>

<template>
  <div class="h-dvh overflow-hidden flex flex-col bg-(--surface-canvas) text-(--text-primary)">
    <!-- Top Header -->
    <header class="shrink-0 z-30 flex items-center justify-between gap-3 border-b border-(--border-subtle) bg-(--surface-panel) px-3 sm:px-4 h-13">
      <div class="flex items-center gap-2.5 min-w-0">
        <button
          type="button"
          class="lg:hidden rounded-lg border border-(--border-strong) px-2.5 py-1.5 text-xs font-medium cursor-pointer"
          :aria-expanded="state.sidebarOpen"
          aria-label="切换导航菜单"
          @click="state.sidebarOpen = !state.sidebarOpen"
        >
          ☰
        </button>

        <span class="font-semibold text-sm truncate">ALAS Lite</span>
        <span
          v-if="activeInstanceName"
          class="hidden sm:inline-flex items-center gap-1.5 rounded-md bg-(--surface-elevated) px-2 py-0.5 text-xs font-mono text-(--text-secondary)"
        >
          {{ activeInstanceName }}
        </span>
      </div>

      <div class="flex items-center gap-2">
        <select
          aria-label="语言"
          :value="state.lang"
          class="field-control px-2 py-1 text-xs"
          @change="(e) => setLanguage((e.target as HTMLSelectElement).value)"
        >
          <option value="zh-CN">简中</option>
          <option value="zh-TW">繁中</option>
          <option value="en-US">EN</option>
          <option value="ja-JP">日本語</option>
        </select>

        <button
          v-if="hasTrayBridge"
          type="button"
          class="rounded-lg border border-(--border-strong) bg-(--surface-elevated) px-2.5 py-1 text-xs cursor-pointer"
          title="缩到右下角托盘后台运行"
          @click="minimizeToTray"
        >
          缩到右下角
        </button>

        <button
          type="button"
          class="rounded-lg border border-(--border-strong) bg-(--surface-elevated) px-2.5 py-1 text-xs cursor-pointer"
          title="切换浅色/深色主题"
          @click="toggleQuick"
        >
          ◐
        </button>
      </div>
    </header>

    <!-- Main Body: Independent Scroll Panes -->
    <div class="flex flex-1 min-h-0 overflow-hidden relative">
      <!-- Backdrop for mobile drawer -->
      <div
        v-if="state.sidebarOpen"
        class="fixed inset-0 z-20 bg-black/40 lg:hidden"
        @click="state.sidebarOpen = false"
      />

      <!-- Navigation Rail + Task Menu -->
      <aside
        class="fixed inset-y-13 left-0 z-20 flex h-[calc(100dvh-3.25rem)] lg:h-full w-72 shrink-0 border-r border-(--border-subtle) bg-(--surface-panel) overflow-hidden transition-transform duration-150 lg:static lg:translate-x-0"
        :class="state.sidebarOpen ? 'translate-x-0' : '-translate-x-full'"
      >
        <!-- Far-left Instance Switcher (Independent Scroll) -->
        <div class="flex w-20 shrink-0 h-full min-h-0 flex-col items-center gap-2 border-r border-(--border-subtle) bg-(--surface-elevated) py-3 px-1.5 overflow-y-auto overscroll-contain">
          <button
            type="button"
            class="w-full rounded-lg px-1.5 py-2 text-[11px] font-medium text-center cursor-pointer transition"
            :class="
              state.activeSurface.kind === 'home'
                ? 'bg-(--accent-primary) text-(--accent-contrast)'
                : 'text-(--text-secondary) hover:bg-(--surface-panel)'
            "
            @click="state.activeSurface = { kind: 'home' }; state.sidebarOpen = false"
          >
            {{ t('Gui.Aside.Home', '主页') }}
          </button>

          <button
            type="button"
            class="w-full rounded-lg px-1.5 py-2 text-[11px] font-medium text-center cursor-pointer transition"
            :class="
              state.activeSurface.kind === 'updater'
                ? 'bg-(--accent-primary) text-(--accent-contrast)'
                : 'text-(--text-secondary) hover:bg-(--surface-panel)'
            "
            @click="state.activeSurface = { kind: 'updater' }; state.sidebarOpen = false"
          >
            {{ t('Gui.MenuDevelop.Update', '更新') }}
          </button>

          <div class="my-1 h-px w-10 bg-(--border-strong)" />

          <button
            v-for="inst in state.instances"
            :key="inst.name"
            type="button"
            class="relative w-full rounded-lg px-1.5 py-2 text-[11px] font-medium truncate text-center cursor-pointer transition border"
            :class="
              activeInstanceName === inst.name
                ? 'border-(--accent-primary) bg-(--surface-panel) text-(--text-primary) font-semibold shadow-xs'
                : 'border-transparent text-(--text-secondary) hover:bg-(--surface-panel)'
            "
            :title="inst.name"
            @click="selectInstance(inst.name, 'overview')"
          >
            <span
              class="inline-block size-1.5 rounded-full mr-1 align-middle"
              :class="stateDotClass(inst.state)"
              aria-hidden="true"
            />
            <span>{{ inst.name }}</span>
          </button>

          <button
            type="button"
            class="mt-auto w-full rounded-lg border border-dashed border-(--border-strong) px-1.5 py-2 text-[11px] font-medium text-(--text-secondary) hover:bg-(--surface-panel) cursor-pointer"
            @click="state.activeSurface = { kind: 'manage' }; state.sidebarOpen = false"
          >
            + {{ t('Gui.Aside.AddAlas', '管理') }}
          </button>
        </div>

        <!-- Task Menu (Independent Scroll) -->
        <nav aria-label="任务菜单" class="flex-1 h-full min-h-0 overflow-y-auto overscroll-contain p-2.5 space-y-1.5">
          <template v-if="activeInstanceName">
            <button
              type="button"
              class="w-full text-left rounded-lg px-3 py-2 text-xs font-medium cursor-pointer transition"
              :class="
                state.activeSurface.kind === 'instance' && state.activeSurface.page === 'overview'
                  ? 'bg-(--accent-primary) text-(--accent-contrast)'
                  : 'text-(--text-primary) hover:bg-(--surface-elevated)'
              "
              @click="selectInstance(activeInstanceName, 'overview')"
            >
              {{ t('Gui.MenuAlas.Overview', '总览') }}
            </button>

            <button
              type="button"
              class="w-full text-left rounded-lg px-3 py-2 text-xs font-medium cursor-pointer transition"
              :class="
                state.activeSurface.kind === 'instance' && state.activeSurface.page === 'logs'
                  ? 'bg-(--accent-primary) text-(--accent-contrast)'
                  : 'text-(--text-primary) hover:bg-(--surface-elevated)'
              "
              @click="selectInstance(activeInstanceName, 'logs')"
            >
              {{ t('Gui.MenuAlas.Log', '运行日志') }}
            </button>

            <div class="my-1.5 h-px bg-(--border-subtle)" />

            <details
              v-for="(group, idx) in menuGroups"
              :key="group.groupKey"
              :open="idx === 0 || (state.activeSurface.kind === 'instance' && group.tasks.includes(state.activeSurface.task || ''))"
              class="rounded-lg"
            >
              <summary class="cursor-pointer select-none rounded-lg px-2.5 py-1.5 text-xs font-semibold text-(--text-secondary) hover:bg-(--surface-elevated)">
                {{ group.title }}
              </summary>
              <ul class="mt-1 space-y-0.5 pl-2 m-0 list-none">
                <li v-for="taskKey in group.tasks" :key="taskKey">
                  <button
                    type="button"
                    class="w-full text-left rounded-md px-2.5 py-1.5 text-xs cursor-pointer transition truncate"
                    :class="
                      state.activeSurface.kind === 'instance' &&
                      state.activeSurface.page === 'task' &&
                      state.activeSurface.task === taskKey
                        ? 'bg-(--accent-primary)/15 text-(--accent-primary) font-semibold'
                        : 'text-(--text-primary) hover:bg-(--surface-elevated)'
                    "
                    @click="selectInstance(activeInstanceName, 'task', taskKey)"
                  >
                    {{ t(`Task.${taskKey}.name`, taskKey) }}
                  </button>
                </li>
              </ul>
            </details>
          </template>

          <div v-else class="p-3 text-xs text-(--text-muted)">
            请选择左侧实例以查看任务配置。
          </div>
        </nav>
      </aside>

      <!-- Workspace Content (Independent Scroll) -->
      <main class="flex-1 min-w-0 min-h-0 p-3 sm:p-5 pb-20 lg:pb-6 overflow-y-auto overscroll-contain">
        <div class="mx-auto max-w-5xl">
          <HomeAndDevelopView v-if="state.activeSurface.kind === 'home'" mode="home" />
          <HomeAndDevelopView v-else-if="state.activeSurface.kind === 'updater'" mode="updater" />
          <InstanceManageView v-else-if="state.activeSurface.kind === 'manage'" />
          <template v-else-if="state.activeSurface.kind === 'instance'">
            <SchedulerOverview
              v-if="state.activeSurface.page === 'overview'"
              :instance-name="state.activeSurface.name"
            />
            <LogTerminal
              v-else-if="state.activeSurface.page === 'logs'"
              :instance-name="state.activeSurface.name"
            />
            <SchemaTaskForm
              v-else-if="state.activeSurface.page === 'task' && state.activeSurface.task"
              :instance-name="state.activeSurface.name"
              :task="state.activeSurface.task"
              :is-tool-page="activeTaskIsTool"
            />
          </template>
        </div>
      </main>
    </div>

    <!-- Mobile PWA Bottom Tab Bar -->
    <nav
      aria-label="移动端快捷导航"
      class="fixed bottom-0 inset-x-0 z-20 flex lg:hidden border-t border-(--border-subtle) bg-(--surface-panel)"
    >
      <button
        type="button"
        class="flex-1 py-3 text-xs font-medium cursor-pointer min-h-[48px]"
        :class="
          state.activeSurface.kind === 'instance' && state.activeSurface.page === 'overview'
            ? 'text-(--accent-primary) font-semibold'
            : 'text-(--text-secondary)'
        "
        @click="switchMobileTab('overview')"
      >
        {{ t('Gui.MenuAlas.Overview', '总览') }}
      </button>
      <button
        type="button"
        class="flex-1 py-3 text-xs font-medium cursor-pointer min-h-[48px]"
        :class="
          state.activeSurface.kind === 'instance' && state.activeSurface.page === 'logs'
            ? 'text-(--accent-primary) font-semibold'
            : 'text-(--text-secondary)'
        "
        @click="switchMobileTab('logs')"
      >
        {{ t('Gui.MenuAlas.Log', '日志') }}
      </button>
      <button
        type="button"
        class="flex-1 py-3 text-xs font-medium cursor-pointer min-h-[48px]"
        :class="
          state.activeSurface.kind === 'instance' && state.activeSurface.page === 'task'
            ? 'text-(--accent-primary) font-semibold'
            : 'text-(--text-secondary)'
        "
        @click="switchMobileTab('config')"
      >
        {{ t('Gui.Button.Setting', '配置') }}
      </button>
    </nav>

    <!-- Auth Overlay -->
    <div
      v-if="state.authRequired && !state.authenticated"
      class="fixed inset-0 z-50 flex items-center justify-center bg-black/60 backdrop-blur-xs p-4"
    >
      <form
        class="w-full max-w-sm rounded-xl border border-(--border-strong) bg-(--surface-panel) p-5 shadow-xl space-y-3"
        @submit.prevent="submitAuth"
      >
        <h1 class="text-base font-semibold">ALAS WebUI 验证</h1>
        <div>
          <label for="alas-auth-password" class="block text-xs text-(--text-secondary) mb-1">
            {{ t('Gui.Text.EnterPassword', '输入密码') }}
          </label>
          <input
            id="alas-auth-password"
            v-model="passwordInput"
            type="password"
            autocomplete="current-password"
            required
            class="field-control w-full px-3 py-2 text-sm"
          />
        </div>
        <p v-if="authError" class="text-xs text-(--status-error)">{{ authError }}</p>
        <button
          type="submit"
          class="w-full rounded-lg bg-(--accent-primary) py-2 text-sm font-semibold text-(--accent-contrast) cursor-pointer"
        >
          解锁进入
        </button>
      </form>
    </div>

    <!-- Live Toast -->
    <div
      v-if="state.toast"
      role="status"
      aria-live="polite"
      class="fixed bottom-16 lg:bottom-5 right-4 z-40 rounded-lg border px-3.5 py-2 text-xs font-medium shadow-lg"
      :class="{
        'border-emerald-500/40 bg-emerald-600 text-white': state.toast.tone === 'success',
        'border-rose-500/40 bg-rose-600 text-white': state.toast.tone === 'error',
        'border-(--border-strong) bg-(--surface-panel) text-(--text-primary)': state.toast.tone === 'info',
      }"
    >
      {{ state.toast.text }}
    </div>
  </div>
</template>
