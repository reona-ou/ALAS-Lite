<script setup lang="ts">
import { computed, ref } from 'vue';
import { createInstance, deleteInstance, importInstance } from '../services/api';
import { useAppState } from '../composables/useAppState';
import { validateInstanceNameClient } from '../utils/schemaHelpers';

const { state, t, refreshInstances, selectInstance, showToast } = useAppState();

const newName = ref('');
const copyFrom = ref('template-alas');
const submitting = ref(false);
const deleteTarget = ref<string | null>(null);
const deleteDialogRef = ref<HTMLDialogElement | null>(null);

// Import state
const fileInputRef = ref<HTMLInputElement | null>(null);
const dragOver = ref(false);
const importDialogRef = ref<HTMLDialogElement | null>(null);
const pasteDialogRef = ref<HTMLDialogElement | null>(null);
const pasteText = ref('');
const pasteFilename = ref('alas.json');
const importTargetName = ref('');
const importMod = ref('alas');
const importParsedData = ref<Record<string, any> | null>(null);
const importFileName = ref('');
const importing = ref(false);

const existingNames = computed(() => state.instances.map((i) => i.name));
const copyOptions = computed(() => [...state.templates, ...existingNames.value]);

const nameError = computed(() => {
  if (!newName.value) return null;
  const code = validateInstanceNameClient(newName.value.trim(), existingNames.value);
  if (!code) return null;
  if (code === 'FileExist') return t('Gui.AppManage.NameExist', '存在同名的配置文件');
  if (code === 'InvalidPrefixTemplate') {
    return t('Gui.AppManage.InvalidPrefixTemplate', '配置文件名不能以 template 开头');
  }
  return t('Gui.AppManage.InvalidChar', '名称包含非法字符 .\\/:*?"<>|');
});

const importNameError = computed(() => {
  const trimmed = importTargetName.value.trim();
  if (!trimmed) return '请输入配置名称';
  const code = validateInstanceNameClient(trimmed, []);
  if (!code) return null;
  if (code === 'InvalidPrefixTemplate') {
    return t('Gui.AppManage.InvalidPrefixTemplate', '配置文件名不能以 template 开头');
  }
  return t('Gui.AppManage.InvalidChar', '名称包含非法字符 .\\/:*?"<>|');
});

const importFinalKey = computed(() => {
  const base = importTargetName.value.trim();
  if (!base) return '';
  return importMod.value === 'alas' ? base : `${base}.${importMod.value}`;
});

const willOverwriteExisting = computed(() =>
  existingNames.value.includes(importFinalKey.value)
);

const importPreviewMeta = computed(() => {
  const data = importParsedData.value;
  if (!data) return { tasks: 0, pkg: '-', serial: '-' };
  return {
    tasks: Object.keys(data).length,
    pkg: data?.Alas?.Emulator?.PackageName ?? '-',
    serial: data?.Alas?.Emulator?.Serial ?? '-',
  };
});

async function handleCreate() {
  const trimmed = newName.value.trim();
  const code = validateInstanceNameClient(trimmed, existingNames.value);
  if (code) {
    showToast(nameError.value || '名称无效', 'error');
    return;
  }
  submitting.value = true;
  try {
    await createInstance(trimmed, copyFrom.value);
    await refreshInstances();
    newName.value = '';
    showToast(t('Gui.AppManage.NewSuccess', '添加成功'), 'success');
  } catch (err: any) {
    showToast(err?.message || '添加失败', 'error');
  } finally {
    submitting.value = false;
  }
}

function parseImportFilename(filename: string): { name: string; mod: string } {
  const stem = filename.replace(/\.json$/i, '');
  const lastDot = stem.lastIndexOf('.');
  let name = stem;
  let mod = 'alas';
  if (lastDot > 0) {
    name = stem.slice(0, lastDot);
    mod = stem.slice(lastDot + 1) || 'alas';
  }
  if (name.toLowerCase().startsWith('template')) {
    name = 'alas-imported';
  }
  return { name, mod };
}

function openParsedImportPreview(rawText: string, sourceName: string) {
  try {
    const cleaned = rawText.replace(/^\uFEFF/, '');
    const parsed = JSON.parse(cleaned);
    if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) {
      throw new Error('配置文件不是有效的 JSON 对象');
    }
    const { name, mod } = parseImportFilename(sourceName);
    importFileName.value = sourceName;
    importTargetName.value = name;
    importMod.value = mod;
    importParsedData.value = parsed;
    importDialogRef.value?.showModal();
  } catch (err: any) {
    showToast(err?.message || '解析配置文件失败', 'error');
  }
}

function triggerFilePicker() {
  const el = fileInputRef.value;
  if (!el) return;
  el.value = '';
  el.click();
}

async function handleFileSelect(e: Event) {
  const input = e.target as HTMLInputElement;
  const file = input.files?.[0];
  if (!file) return;
  const text = await file.text();
  input.value = '';
  openParsedImportPreview(text, file.name);
}

async function handleDrop(e: DragEvent) {
  dragOver.value = false;
  const file = e.dataTransfer?.files?.[0];
  if (!file) return;
  const text = await file.text();
  openParsedImportPreview(text, file.name);
}

function openPasteDialog() {
  pasteText.value = '';
  pasteFilename.value = 'alas.json';
  pasteDialogRef.value?.showModal();
}

function confirmPasteParse() {
  if (!pasteText.value.trim()) {
    showToast('请先粘贴 JSON 配置内容', 'error');
    return;
  }
  pasteDialogRef.value?.close();
  openParsedImportPreview(pasteText.value, pasteFilename.value.trim() || 'alas.json');
}

async function confirmImport() {
  if (!importParsedData.value || importNameError.value) return;
  importing.value = true;
  try {
    const res = await importInstance(
      importTargetName.value.trim(),
      importParsedData.value,
      importMod.value.trim() || 'alas'
    );
    await refreshInstances();
    importDialogRef.value?.close();
    showToast(`${t('Gui.AppManage.ImportSuccess', '导入成功')}（${res.name}）`, 'success');
    await selectInstance(res.name, 'overview');
  } catch (err: any) {
    showToast(err?.message || '导入失败', 'error');
  } finally {
    importing.value = false;
  }
}

function askDelete(name: string) {
  deleteTarget.value = name;
  deleteDialogRef.value?.showModal();
}

async function confirmDelete() {
  const target = deleteTarget.value;
  deleteDialogRef.value?.close();
  if (!target) return;
  try {
    await deleteInstance(target);
    await refreshInstances();
    showToast(`已删除 ${target}`, 'info');
  } catch (err: any) {
    showToast(err?.message || '删除失败', 'error');
  } finally {
    deleteTarget.value = null;
  }
}
</script>

<template>
  <div class="flex flex-col gap-4">
    <h1 class="text-lg font-semibold text-(--text-primary)">
      {{ t('Gui.AppManage.PageTitle', '管理配置文件') }}
    </h1>

    <section class="rounded-xl border border-(--border-subtle) bg-(--surface-panel) p-4 shadow-xs">
      <h2 class="text-sm font-semibold text-(--text-primary) mb-3">
        {{ t('Gui.AppManage.TitleNew', '添加新配置') }}
      </h2>
      <form class="grid grid-cols-1 gap-3 sm:grid-cols-3 sm:items-end" @submit.prevent="handleCreate">
        <div>
          <label for="new-instance-name" class="block text-xs font-medium text-(--text-secondary) mb-1">
            {{ t('Gui.AppManage.NewName', '新的配置文件名') }}
          </label>
          <input
            id="new-instance-name"
            v-model="newName"
            type="text"
            placeholder="例如: alas-2"
            :aria-invalid="nameError ? 'true' : 'false'"
            class="field-control w-full px-3 py-2 text-sm"
          />
        </div>

        <div>
          <label for="copy-from-select" class="block text-xs font-medium text-(--text-secondary) mb-1">
            {{ t('Gui.AppManage.CopyFrom', '从现有的配置中复制') }}
          </label>
          <select id="copy-from-select" v-model="copyFrom" class="field-control w-full px-3 py-2 text-sm">
            <option v-for="opt in copyOptions" :key="opt" :value="opt">{{ opt }}</option>
          </select>
        </div>

        <div>
          <button
            type="submit"
            :disabled="submitting || !newName.trim() || Boolean(nameError)"
            class="rounded-lg bg-(--accent-primary) px-4 py-2 text-sm font-semibold text-(--accent-contrast) disabled:opacity-50 cursor-pointer"
          >
            {{ t('Gui.AppManage.New', '添加') }}
          </button>
        </div>
      </form>
      <p v-if="nameError" class="mt-2 text-xs text-(--status-error)">{{ nameError }}</p>
    </section>

    <!-- Dedicated Import Section -->
    <section
      class="rounded-xl border-2 border-dashed p-4 transition-colors"
      :class="
        dragOver
          ? 'border-(--accent-primary) bg-(--accent-primary)/10'
          : 'border-(--border-strong) bg-(--surface-panel)'
      "
      @dragover.prevent="dragOver = true"
      @dragleave.prevent="dragOver = false"
      @drop.prevent="handleDrop"
    >
      <div class="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h2 class="text-sm font-semibold text-(--text-primary)">导入原版 ALAS 配置</h2>
          <p class="mt-1 text-xs text-(--text-secondary)">
            选择或拖拽原版 <code>config/&lt;实例名&gt;.json</code>（如 <code>alas.json</code> / <code>alas.maa.json</code>），系统会自动按模板补全缺失字段。
          </p>
        </div>

        <div class="flex flex-wrap items-center gap-2">
          <input
            ref="fileInputRef"
            type="file"
            accept=".json,application/json"
            style="display: none"
            @change="handleFileSelect"
          />
          <button
            type="button"
            class="rounded-lg bg-(--accent-primary) px-3.5 py-2 text-xs font-semibold text-(--accent-contrast) hover:opacity-95 cursor-pointer"
            @click="triggerFilePicker"
          >
            选择文件导入 (.json)
          </button>
          <button
            type="button"
            class="rounded-lg border border-(--border-strong) bg-(--surface-elevated) px-3.5 py-2 text-xs font-medium text-(--text-primary) hover:opacity-90 cursor-pointer"
            @click="openPasteDialog"
          >
            粘贴 JSON 导入
          </button>
        </div>
      </div>
    </section>

    <section class="rounded-xl border border-(--border-subtle) bg-(--surface-panel) p-4 shadow-xs overflow-x-auto">
      <table class="w-full text-left text-sm border-collapse">
        <thead>
          <tr class="border-b border-(--border-subtle) text-xs text-(--text-secondary)">
            <th class="py-2 pr-4">{{ t('Gui.AppManage.Name', '配置名称') }}</th>
            <th class="py-2 pr-4">{{ t('Gui.AppManage.Mod', '插件') }}</th>
            <th class="py-2 pr-4">状态</th>
            <th class="py-2 text-right">{{ t('Gui.AppManage.Actions', '操作') }}</th>
          </tr>
        </thead>
        <tbody>
          <tr
            v-for="inst in state.instances"
            :key="inst.name"
            class="border-b border-(--border-subtle) last:border-b-0"
          >
            <td class="py-2.5 pr-4 font-medium text-(--text-primary)">
              <button
                type="button"
                class="text-left hover:underline cursor-pointer"
                @click="selectInstance(inst.name, 'overview')"
              >
                {{ inst.name }}
              </button>
            </td>
            <td class="py-2.5 pr-4 font-mono text-xs text-(--text-secondary)">{{ inst.mod }}</td>
            <td class="py-2.5 pr-4 text-xs">
              {{ inst.state === 1 ? '运行中' : inst.state === 3 ? '警告' : inst.state === 4 ? '更新中' : '闲置' }}
            </td>
            <td class="py-2.5 text-right space-x-2">
              <a
                :href="`/api/instances/${encodeURIComponent(inst.name)}/export`"
                class="inline-block rounded border border-(--border-strong) px-2.5 py-1 text-xs text-(--text-primary) no-underline hover:bg-(--surface-elevated)"
              >
                {{ t('Gui.AppManage.Export', '导出') }}
              </a>
              <button
                type="button"
                :disabled="state.instances.length <= 1"
                class="rounded border border-rose-500/40 px-2.5 py-1 text-xs text-rose-500 hover:bg-rose-500/10 disabled:opacity-40 cursor-pointer"
                @click="askDelete(inst.name)"
              >
                {{ t('Gui.AppManage.Delete', '删除') }}
              </button>
            </td>
          </tr>
        </tbody>
      </table>
    </section>

    <!-- Paste JSON Dialog -->
    <dialog
      ref="pasteDialogRef"
      closedby="any"
      class="rounded-xl border border-(--border-strong) bg-(--surface-panel) p-5 text-(--text-primary) shadow-xl max-w-lg w-full m-auto"
    >
      <div class="flex items-center justify-between mb-3">
        <h2 class="text-base font-semibold">粘贴原版 ALAS JSON 配置</h2>
        <button
          type="button"
          class="rounded px-2 py-0.5 text-xs text-(--text-secondary) hover:bg-(--surface-elevated) cursor-pointer"
          @click="pasteDialogRef?.close()"
        >
          ✕
        </button>
      </div>
      <div class="mb-2.5">
        <label for="paste-filename" class="block text-xs text-(--text-secondary) mb-1">源文件名</label>
        <input id="paste-filename" v-model="pasteFilename" type="text" class="field-control w-full px-2.5 py-1.5 text-sm font-mono" />
      </div>
      <div class="mb-3">
        <label for="paste-json-body" class="block text-xs text-(--text-secondary) mb-1">JSON 内容</label>
        <textarea
          id="paste-json-body"
          v-model="pasteText"
          rows="7"
          placeholder="{ &quot;Alas&quot;: { ... } }"
          class="field-control w-full px-2.5 py-2 font-mono text-xs"
        />
      </div>
      <div class="flex justify-end gap-2">
        <button
          type="button"
          class="rounded-lg border border-(--border-strong) px-3 py-1.5 text-xs cursor-pointer"
          @click="pasteDialogRef?.close()"
        >
          取消
        </button>
        <button
          type="button"
          class="rounded-lg bg-(--accent-primary) px-3.5 py-1.5 text-xs font-semibold text-(--accent-contrast) cursor-pointer"
          @click="confirmPasteParse"
        >
          下一步
        </button>
      </div>
    </dialog>

    <!-- Import Preview Dialog -->
    <dialog
      ref="importDialogRef"
      closedby="any"
      class="rounded-xl border border-(--border-strong) bg-(--surface-panel) p-5 text-(--text-primary) shadow-xl max-w-md w-full m-auto"
    >
      <div class="flex items-center justify-between mb-1">
        <h2 class="text-base font-semibold">导入原版 ALAS 配置</h2>
        <button
          type="button"
          class="rounded px-2 py-0.5 text-xs text-(--text-secondary) hover:bg-(--surface-elevated) cursor-pointer"
          @click="importDialogRef?.close()"
        >
          ✕
        </button>
      </div>
      <p class="text-xs text-(--text-secondary) mb-3">
        源文件：<code class="font-mono">{{ importFileName }}</code>
      </p>

      <div class="rounded-lg bg-(--surface-elevated) px-3 py-2 text-xs space-y-1 mb-3">
        <div>检测到任务模块数：<strong class="font-mono">{{ importPreviewMeta.tasks }}</strong></div>
        <div>模拟器序列号：<code class="font-mono">{{ importPreviewMeta.serial }}</code></div>
        <div>客户端包名：<code class="font-mono">{{ importPreviewMeta.pkg }}</code></div>
      </div>

      <div class="grid grid-cols-3 gap-2 mb-3">
        <div class="col-span-2">
          <label for="import-target-name" class="block text-xs text-(--text-secondary) mb-1">
            导入为实例名称
          </label>
          <input
            id="import-target-name"
            v-model="importTargetName"
            type="text"
            class="field-control w-full px-2.5 py-1.5 text-sm"
          />
        </div>
        <div>
          <label for="import-mod" class="block text-xs text-(--text-secondary) mb-1">Mod</label>
          <input
            id="import-mod"
            v-model="importMod"
            type="text"
            class="field-control w-full px-2.5 py-1.5 text-sm font-mono"
          />
        </div>
      </div>

      <p v-if="importNameError" class="text-xs text-(--status-error) mb-2">{{ importNameError }}</p>
      <p
        v-else-if="willOverwriteExisting"
        class="rounded-md bg-amber-500/15 px-2.5 py-1.5 text-xs text-amber-600 dark:text-amber-300 mb-3"
      >
        注意：实例 <code>{{ importFinalKey }}</code> 已存在，确认后将覆盖该配置（缺失字段会自动按模板补全）。
      </p>

      <div class="flex justify-end gap-2">
        <button
          type="button"
          class="rounded-lg border border-(--border-strong) px-3 py-1.5 text-xs cursor-pointer"
          @click="importDialogRef?.close()"
        >
          取消
        </button>
        <button
          type="button"
          :disabled="importing || Boolean(importNameError)"
          class="rounded-lg bg-(--accent-primary) px-3.5 py-1.5 text-xs font-semibold text-(--accent-contrast) disabled:opacity-50 cursor-pointer"
          @click="confirmImport"
        >
          {{ importing ? '导入中...' : '确认导入' }}
        </button>
      </div>
    </dialog>

    <dialog
      ref="deleteDialogRef"
      closedby="any"
      class="rounded-xl border border-(--border-strong) bg-(--surface-panel) p-5 text-(--text-primary) shadow-xl max-w-sm w-full m-auto"
    >
      <h2 class="text-base font-semibold mb-2">确认删除实例</h2>
      <p class="text-sm text-(--text-secondary) mb-4">
        确定删除配置实例 <code class="font-mono font-semibold">{{ deleteTarget }}</code> 吗？此操作不可撤销。
      </p>
      <div class="flex justify-end gap-2">
        <button
          type="button"
          class="rounded-lg border border-(--border-strong) px-3 py-1.5 text-xs cursor-pointer"
          @click="deleteDialogRef?.close()"
        >
          取消
        </button>
        <button
          type="button"
          class="rounded-lg bg-rose-600 px-3 py-1.5 text-xs font-semibold text-white cursor-pointer"
          @click="confirmDelete"
        >
          确认删除
        </button>
      </div>
    </dialog>
  </div>
</template>
