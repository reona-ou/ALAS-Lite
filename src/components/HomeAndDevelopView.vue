<script setup lang="ts">
import { onMounted, onUnmounted, ref, watch } from 'vue';
import {
  applyFrontendUpdate,
  checkFrontendUpdate,
  fetchAutoUpdateStatus,
  fetchFrontendUpdaterStatus,
  fetchUpdaterStatus,
  saveFrontendUpdaterConfig,
  saveFrontendUpdaterRepo,
  triggerUpdaterAction,
} from '../services/api';
import { useAppState } from '../composables/useAppState';
import { useTheme, type ColorSchemePreference } from '../composables/useTheme';
import { postDesktopCommand } from '../utils/desktopBridge';
import type { AutoUpdateStatus, FrontendUpdaterStatus, UpdaterStatus } from '../types/alas';

const props = defineProps<{
  mode: 'home' | 'updater';
}>();

const { state, showToast, t, setLanguage } = useAppState();
const { scheme, setScheme } = useTheme();

const updaterInfo = ref<UpdaterStatus>({
  state: 0,
  has_update: false,
  app_version: '0.1.0',
  branch: 'master',
  history: [],
});
const loadingUpdater = ref(false);

const feUpdater = ref<FrontendUpdaterStatus>({
  current_version: '0.1.0',
  mode: 'full',
  repository: '',
  auto_update: true,
  has_update: false,
});
const autoUpdateInfo = ref<AutoUpdateStatus | null>(null);
const feRepoInput = ref('');
const loadingFeCheck = ref(false);
const applyingFeUpdate = ref(false);
const restartStalled = ref(false);
let restartStallTimer: ReturnType<typeof setTimeout> | null = null;

async function refreshUpdater() {
  try {
    const [core, fe, autoSt] = await Promise.all([
      fetchUpdaterStatus(),
      fetchFrontendUpdaterStatus(),
      fetchAutoUpdateStatus(),
    ]);
    updaterInfo.value = core;
    feUpdater.value = fe;
    feRepoInput.value = fe.repository || '';
    autoUpdateInfo.value = autoSt;
  } catch {
    // Ignore
  }
}

function coreStateLabel(raw: number | string): string {
  if (raw === 0) return t('Gui.Update.UpToDate', '已是最新版本');
  if (raw === 1) return t('Gui.Update.HaveUpdate', '有新版本可用');
  if (raw === 'checking') return '检查更新中...';
  if (raw === 'start' || raw === 'wait' || raw === 'run update') return '正在更新...';
  if (raw === 'finish' || raw === 'reload') return '更新完成';
  if (raw === 'failed') return '更新失败';
  return String(raw);
}

async function toggleAutoUpdate(ev: Event) {
  const checked = (ev.target as HTMLInputElement).checked;
  try {
    const res = await saveFrontendUpdaterConfig({ auto_update: checked });
    feUpdater.value = res;
    showToast(checked ? '已开启启动时自动更新' : '已关闭启动时自动更新', 'success');
  } catch (err: any) {
    showToast(err?.message || '保存自动更新设置失败', 'error');
  }
}

async function runUpdaterAction(action: 'check' | 'run' | 'cancel') {
  loadingUpdater.value = true;
  try {
    updaterInfo.value = await triggerUpdaterAction(action);
  } finally {
    loadingUpdater.value = false;
  }
}

async function saveFeRepo() {
  try {
    const res = await saveFrontendUpdaterRepo(feRepoInput.value);
    feUpdater.value = res;
    if (!res.error) {
      showToast('已保存前端更新仓库地址', 'success');
    }
  } catch (err: any) {
    showToast(err?.message || '保存仓库失败', 'error');
  }
}

async function checkFeUpdate() {
  loadingFeCheck.value = true;
  try {
    feUpdater.value = await checkFrontendUpdate(feRepoInput.value);
  } catch (err: any) {
    showToast(err?.message || '检查前端更新失败', 'error');
  } finally {
    loadingFeCheck.value = false;
  }
}

async function applyFeUpdate() {
  applyingFeUpdate.value = true;
  restartStalled.value = false;
  if (restartStallTimer) {
    clearTimeout(restartStallTimer);
    restartStallTimer = null;
  }
  try {
    const res = await applyFrontendUpdate();
    feUpdater.value = res;
    if (res.update_ready) {
      showToast('前端更新包已就绪，正在自动替换文件并重启...', 'success');
      postDesktopCommand('prepare-for-update');
      restartStallTimer = setTimeout(() => {
        restartStalled.value = true;
      }, 12000);
    } else if (res.error) {
      showToast(res.error, 'error');
    }
  } catch (err: any) {
    showToast(err?.message || '应用前端更新失败', 'error');
  } finally {
    applyingFeUpdate.value = false;
  }
}

onMounted(() => {
  if (props.mode === 'updater') refreshUpdater();
});

onUnmounted(() => {
  if (restartStallTimer) {
    clearTimeout(restartStallTimer);
    restartStallTimer = null;
  }
});

watch(
  () => props.mode,
  (m) => {
    if (m === 'updater') refreshUpdater();
  }
);

const languages = [
  { code: 'zh-CN', label: '简体中文' },
  { code: 'zh-TW', label: '繁體中文' },
  { code: 'en-US', label: 'English' },
  { code: 'ja-JP', label: '日本語' },
];

const schemeOptions: Array<{ value: ColorSchemePreference; label: string }> = [
  { value: 'light dark', label: '跟随系统' },
  { value: 'light', label: '浅色' },
  { value: 'dark', label: '深色' },
];
</script>

<template>
  <div v-if="mode === 'home'" class="flex flex-col gap-4">
    <h1 class="text-lg font-semibold text-(--text-primary)">
      {{ t('Gui.Aside.Home', '主页') }}
    </h1>

    <section class="rounded-xl border border-(--border-subtle) bg-(--surface-panel) p-4 shadow-xs">
      <h2 class="text-sm font-semibold text-(--text-primary) mb-3">界面设置</h2>
      <div class="grid grid-cols-1 gap-4 sm:grid-cols-2">
        <div>
          <label for="lang-select" class="block text-xs font-medium text-(--text-secondary) mb-1.5">
            界面语言 (Language)
          </label>
          <select
            id="lang-select"
            :value="state.lang"
            class="field-control w-full px-3 py-2 text-sm"
            @change="(e) => setLanguage((e.target as HTMLSelectElement).value)"
          >
            <option v-for="l in languages" :key="l.code" :value="l.code">{{ l.label }}</option>
          </select>
        </div>

        <fieldset class="border-0 p-0 m-0">
          <legend class="block text-xs font-medium text-(--text-secondary) mb-1.5">
            外观主题 (Color Scheme)
          </legend>
          <div class="flex flex-wrap gap-2">
            <label
              v-for="opt in schemeOptions"
              :key="opt.value"
              class="inline-flex items-center gap-1.5 rounded-lg border px-3 py-1.5 text-xs cursor-pointer"
              :class="
                scheme === opt.value
                  ? 'border-(--accent-primary) bg-(--accent-primary)/15 font-semibold text-(--text-primary)'
                  : 'border-(--border-strong) text-(--text-secondary)'
              "
            >
              <input
                type="radio"
                name="color-scheme"
                :value="opt.value"
                :checked="scheme === opt.value"
                class="visually-hidden"
                @change="setScheme(opt.value)"
              />
              <span>{{ opt.label }}</span>
            </label>
          </div>
        </fieldset>
      </div>
    </section>

    <section class="rounded-xl border border-(--border-subtle) bg-(--surface-panel) p-4 shadow-xs text-xs text-(--text-secondary) space-y-2">
      <h2 class="text-sm font-semibold text-(--text-primary)">ALAS Lite 轻量化架构特性</h2>
      <ul class="list-disc pl-5 space-y-1">
        <li>虚拟滚动日志终端：支持 5,000~20,000 行日志 60 FPS 无感滚动，DOM 恒定维持 ~30~50 行。</li>
        <li>rAF 帧节流 + 环形缓冲区：WebSocket 50ms 微批推送与 <code>shallowRef</code> 单次视图刷入，彻底消除长时挂机内存膨胀。</li>
        <li>Schema 驱动表单：直接解析 ALAS <code>menu.json</code>、<code>args.json</code> 与多语言 <code>i18n</code>，300ms 防抖局部 <code>PATCH</code> 保存。</li>
      </ul>
    </section>
  </div>

  <div v-else class="flex flex-col gap-4">
    <h1 class="text-lg font-semibold text-(--text-primary)">
      {{ t('Gui.MenuDevelop.Update', '更新器') }}
    </h1>

    <!-- ALAS-Lite Frontend & Desktop Shell Self-Updater -->
    <section class="rounded-xl border border-(--border-subtle) bg-(--surface-panel) p-4 shadow-xs flex flex-col gap-3">
      <div class="flex flex-wrap items-center justify-between gap-2">
        <div class="flex flex-wrap items-center gap-2">
          <h2 class="text-sm font-semibold text-(--text-primary) m-0">ALAS Lite 前端与桌面壳更新</h2>
          <span class="rounded-md bg-(--accent-primary)/15 px-2.5 py-0.5 font-mono text-xs font-semibold text-(--accent-primary)">
            v{{ feUpdater.current_version || '0.1.0' }}
          </span>
          <span class="rounded-md bg-(--surface-elevated) px-2 py-0.5 text-xs text-(--text-secondary)">
            {{ feUpdater.mode === 'full' ? '完整环境' : '独立预览' }}
          </span>
        </div>

        <span
          class="rounded-full px-2.5 py-0.5 text-xs font-medium"
          :class="
            feUpdater.update_ready
              ? 'bg-emerald-500/15 text-emerald-600 dark:text-emerald-300'
              : feUpdater.has_update
                ? 'bg-amber-500/15 text-amber-600 dark:text-amber-300'
                : 'bg-(--surface-elevated) text-(--text-secondary)'
          "
        >
          {{
            feUpdater.update_ready
              ? '更新就绪，正在重启...'
              : feUpdater.has_update && feUpdater.latest_version
                ? `发现新版本 v${feUpdater.latest_version}`
                : feUpdater.latest_version
                  ? `已是最新 (v${feUpdater.latest_version})`
                  : '未检查'
          }}
        </span>
      </div>

      <div class="flex flex-wrap items-center gap-2">
        <label for="fe-repo-input" class="text-xs font-medium text-(--text-secondary) shrink-0">
          GitHub 仓库：
        </label>
        <input
          id="fe-repo-input"
          v-model="feRepoInput"
          type="text"
          placeholder="例如 owner/ALAS-Lite 或 https://github.com/owner/ALAS-Lite"
          class="field-control flex-1 min-w-52 px-2.5 py-1.5 text-xs font-mono"
        />
        <button
          type="button"
          class="rounded-lg border border-(--border-strong) px-3 py-1.5 text-xs font-medium hover:bg-(--surface-elevated) cursor-pointer"
          @click="saveFeRepo"
        >
          保存地址
        </button>
        <button
          type="button"
          :disabled="loadingFeCheck || applyingFeUpdate"
          class="rounded-lg bg-(--accent-primary) px-3.5 py-1.5 text-xs font-semibold text-(--accent-contrast) cursor-pointer disabled:opacity-50"
          @click="checkFeUpdate"
        >
          {{ loadingFeCheck ? '检查中...' : '检查前端更新' }}
        </button>
      </div>

      <div class="flex flex-wrap items-center justify-between gap-2 text-xs text-(--text-secondary)">
        <label class="inline-flex items-center gap-2 cursor-pointer select-none">
          <input
            type="checkbox"
            class="accent-(--accent-primary) cursor-pointer"
            :checked="feUpdater.auto_update !== false"
            @change="toggleAutoUpdate"
          />
          <span>启动时自动检查并更新（ALAS 本体 + ALAS Lite）</span>
        </label>
        <span v-if="autoUpdateInfo" class="font-mono text-[11px] text-(--text-muted)">
          {{
            autoUpdateInfo.running
              ? '启动自动更新检查中...'
              : `启动检查：本体(${autoUpdateInfo.core_status}) / 本项目(${autoUpdateInfo.frontend_status})`
          }}
        </span>
      </div>

      <div
        v-if="feUpdater.latest_version || feUpdater.error || feUpdater.update_ready"
        class="rounded-lg bg-(--surface-elevated) px-3 py-2.5 text-xs flex flex-col gap-2"
      >
        <div v-if="feUpdater.latest_version" class="flex flex-wrap items-center justify-between gap-2">
          <div class="font-semibold text-(--text-primary)">
            {{ feUpdater.release_name || `v${feUpdater.latest_version}` }}
            <span v-if="feUpdater.published_at" class="ml-2 font-mono font-normal text-(--text-muted)">
              {{ feUpdater.published_at.slice(0, 10) }}
            </span>
          </div>
          <a
            v-if="feUpdater.release_url"
            :href="feUpdater.release_url"
            target="_blank"
            rel="noopener noreferrer"
            class="text-sky-600 dark:text-sky-400 hover:underline"
          >
            查看 Release 页面
          </a>
        </div>

        <pre
          v-if="feUpdater.release_notes"
          class="m-0 whitespace-pre-wrap font-sans text-xs text-(--text-secondary) max-h-36 overflow-y-auto"
        >{{ feUpdater.release_notes }}</pre>

        <div v-if="feUpdater.can_apply_update && !feUpdater.update_ready" class="flex flex-wrap items-center gap-2 pt-1">
          <button
            type="button"
            :disabled="applyingFeUpdate"
            class="rounded-lg bg-emerald-600 px-3.5 py-1.5 text-xs font-semibold text-white cursor-pointer disabled:opacity-50"
            @click="applyFeUpdate"
          >
            {{
              applyingFeUpdate
                ? '正在下载并解压更新包...'
                : `下载并热更新 (${feUpdater.asset_name || 'Overlay'}${feUpdater.asset_size ? ` · ${(feUpdater.asset_size / 1048576).toFixed(1)} MB` : ''})`
            }}
          </button>
        </div>

        <p v-if="feUpdater.update_ready" class="m-0 text-emerald-600 dark:text-emerald-300 font-medium">
          {{
            restartStalled
              ? '后台替换尚未拉起新窗口，请手动关闭并重新打开 ALAS Lite（详情见 log/lite_updater_apply.log）。'
              : '更新包已就绪，正在后台替换文件并重启 ALAS Lite，请稍候...'
          }}
        </p>
        <p v-if="feUpdater.error" class="m-0 text-amber-600 dark:text-amber-300">
          {{ feUpdater.error }}
        </p>
      </div>
    </section>

    <!-- ALAS Core Version & Update Summary -->
    <section class="rounded-xl border border-(--border-subtle) bg-(--surface-panel) p-4 shadow-xs flex flex-col gap-3">
      <div class="flex flex-wrap items-center justify-between gap-2">
        <div class="flex flex-wrap items-center gap-2">
          <h2 class="text-sm font-semibold text-(--text-primary) m-0">ALAS 本体更新（核心脚本）</h2>
          <span class="rounded-md bg-(--surface-elevated) px-2 py-0.5 font-mono text-xs text-(--text-secondary)">
            {{ updaterInfo.branch || 'master' }}
          </span>
          <span v-if="updaterInfo.local" class="font-mono text-xs text-(--text-secondary)">
            本地基线：{{ updaterInfo.local.sha1 }}
          </span>
        </div>

        <span
          class="rounded-full px-2.5 py-0.5 text-xs font-medium"
          :class="
            updaterInfo.has_update || updaterInfo.state === 1
              ? 'bg-emerald-500/15 text-emerald-600 dark:text-emerald-300'
              : 'bg-(--surface-elevated) text-(--text-secondary)'
          "
        >
          {{ coreStateLabel(updaterInfo.state) }}
        </span>
      </div>

      <div class="rounded-lg bg-(--surface-elevated) px-3 py-2.5 text-xs text-(--text-primary)">
        <div class="font-semibold mb-1">更新概要</div>
        <p class="m-0 text-(--text-secondary) leading-relaxed">
          {{ updaterInfo.summary || '点击“检查更新”获取上游最新推送记录。' }}
        </p>
        <p v-if="updaterInfo.error" class="mt-1.5 text-amber-600 dark:text-amber-300">
          {{ updaterInfo.error }}
        </p>
      </div>

      <div class="flex flex-wrap gap-2">
        <button
          type="button"
          :disabled="loadingUpdater"
          class="rounded-lg bg-(--accent-primary) px-3.5 py-2 text-xs font-semibold text-(--accent-contrast) cursor-pointer disabled:opacity-50"
          @click="runUpdaterAction('check')"
        >
          {{ loadingUpdater ? '检查中...' : t('Gui.Button.CheckUpdate', '检查更新') }}
        </button>
        <button
          v-if="updaterInfo.can_apply_update && (updaterInfo.state === 1 || updaterInfo.has_update)"
          type="button"
          :disabled="loadingUpdater"
          class="rounded-lg bg-emerald-600 px-3.5 py-2 text-xs font-semibold text-white cursor-pointer"
          @click="runUpdaterAction('run')"
        >
          {{ t('Gui.Button.ClickToUpdate', '进行更新') }}
        </button>
        <button
          v-if="updaterInfo.state === 'wait'"
          type="button"
          class="rounded-lg border border-rose-500 px-3.5 py-2 text-xs text-rose-500 cursor-pointer"
          @click="runUpdaterAction('cancel')"
        >
          {{ t('Gui.Button.CancelUpdate', '取消更新') }}
        </button>
      </div>
    </section>

    <!-- Local vs Upstream Comparison -->
    <section
      v-if="updaterInfo.local || updaterInfo.upstream"
      class="rounded-xl border border-(--border-subtle) bg-(--surface-panel) p-4 shadow-xs overflow-x-auto"
    >
      <h2 class="text-sm font-semibold text-(--text-primary) mb-2">版本对比</h2>
      <table class="w-full text-left text-xs border-collapse">
        <thead>
          <tr class="border-b border-(--border-subtle) text-(--text-secondary)">
            <th class="py-1.5 pr-3">节点</th>
            <th class="py-1.5 pr-3">SHA1</th>
            <th class="py-1.5 pr-3">{{ t('Gui.Update.Author', '作者') }}</th>
            <th class="py-1.5 pr-3">{{ t('Gui.Update.Time', '提交时间') }}</th>
            <th class="py-1.5">{{ t('Gui.Update.Message', '提交信息') }}</th>
          </tr>
        </thead>
        <tbody>
          <tr v-if="updaterInfo.local" class="border-b border-(--border-subtle)">
            <td class="py-2 pr-3 font-medium">{{ t('Gui.Update.Local', '本地') }}</td>
            <td class="py-2 pr-3 font-mono text-sky-600 dark:text-sky-400">{{ updaterInfo.local.sha1 }}</td>
            <td class="py-2 pr-3">{{ updaterInfo.local.author }}</td>
            <td class="py-2 pr-3 font-mono text-(--text-secondary)">{{ updaterInfo.local.time }}</td>
            <td class="py-2">{{ updaterInfo.local.message }}</td>
          </tr>
          <tr v-if="updaterInfo.upstream">
            <td class="py-2 pr-3 font-medium">{{ t('Gui.Update.Upstream', '上游仓库') }}</td>
            <td class="py-2 pr-3 font-mono text-emerald-600 dark:text-emerald-400">{{ updaterInfo.upstream.sha1 }}</td>
            <td class="py-2 pr-3">{{ updaterInfo.upstream.author }}</td>
            <td class="py-2 pr-3 font-mono text-(--text-secondary)">{{ updaterInfo.upstream.time }}</td>
            <td class="py-2">{{ updaterInfo.upstream.message }}</td>
          </tr>
        </tbody>
      </table>
    </section>

    <!-- Recent Commits History -->
    <section class="rounded-xl border border-(--border-subtle) bg-(--surface-panel) p-4 shadow-xs overflow-x-auto">
      <h2 class="text-sm font-semibold text-(--text-primary) mb-2">
        {{ t('Gui.Update.DetailedHistory', '最近推送记录') }}
      </h2>
      <p v-if="!updaterInfo.history || updaterInfo.history.length === 0" class="text-xs text-(--text-muted) py-3">
        暂无推送历史，请点击“检查更新”拉取最近提交。
      </p>
      <table v-else class="w-full text-left text-xs border-collapse">
        <thead>
          <tr class="border-b border-(--border-subtle) text-(--text-secondary)">
            <th class="py-1.5 pr-3">SHA1</th>
            <th class="py-1.5 pr-3">{{ t('Gui.Update.Author', '作者') }}</th>
            <th class="py-1.5 pr-3">{{ t('Gui.Update.Time', '提交时间') }}</th>
            <th class="py-1.5">{{ t('Gui.Update.Message', '提交信息') }}</th>
          </tr>
        </thead>
        <tbody>
          <tr
            v-for="item in updaterInfo.history"
            :key="item.sha1 + item.time"
            class="border-b border-(--border-subtle) last:border-b-0"
          >
            <td class="py-2 pr-3 font-mono text-sky-600 dark:text-sky-400 whitespace-nowrap">{{ item.sha1 }}</td>
            <td class="py-2 pr-3 whitespace-nowrap">{{ item.author }}</td>
            <td class="py-2 pr-3 font-mono text-(--text-secondary) whitespace-nowrap">{{ item.time }}</td>
            <td class="py-2">{{ item.message }}</td>
          </tr>
        </tbody>
      </table>
    </section>
  </div>
</template>
