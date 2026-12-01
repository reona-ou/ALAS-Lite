<script setup lang="ts">
import { computed, onUnmounted, ref, watch } from 'vue';
import { patchInstanceConfig } from '../services/api';
import { useAppState } from '../composables/useAppState';
import { resolveField, toServer, type ResolvedField } from '../utils/schemaHelpers';
import LogTerminal from './LogTerminal.vue';
import SchemaField from './SchemaField.vue';

const props = defineProps<{
  instanceName: string;
  task: string;
  isToolPage?: boolean;
}>();

const { schema, configData, deepGet, t, applyConfigUpdatesLocal, showToast } = useAppState();

const pendingPatches = new Map<string, any>();
const serverErrors = ref<Record<string, string>>({});
const saving = ref(false);
let debounceTimer: ReturnType<typeof setTimeout> | null = null;

const server = computed(() =>
  toServer(deepGet(configData.value, 'Alas.Emulator.PackageName', 'auto'))
);

interface GroupSection {
  groupName: string;
  title: string;
  help: string;
  fields: ResolvedField[];
}

const sections = computed<GroupSection[]>(() => {
  const bundle = schema.value;
  if (!bundle) return [];
  const taskArgs = bundle.args?.[props.task];
  if (!taskArgs) return [];

  const result: GroupSection[] = [];
  for (const [groupName, argMap] of Object.entries(taskArgs)) {
    if (props.isToolPage && groupName === 'Storage') continue;

    const fields: ResolvedField[] = [];
    for (const [argName, argSchema] of Object.entries(argMap)) {
      const resolved = resolveField(
        props.task,
        groupName,
        argName,
        argSchema,
        bundle.i18n,
        server.value
      );
      if (resolved) fields.push(resolved);
    }
    if (fields.length === 0) continue;

    const info = bundle.i18n?.[groupName]?._info ?? {};
    result.push({
      groupName,
      title: typeof info.name === 'string' && info.name ? info.name : groupName,
      help: typeof info.help === 'string' ? info.help : '',
      fields,
    });
  }
  return result;
});

async function flushPatches() {
  debounceTimer = null;
  if (pendingPatches.size === 0) return;

  const batch: Record<string, any> = {};
  for (const [k, v] of pendingPatches.entries()) {
    batch[k] = v;
  }
  pendingPatches.clear();
  saving.value = true;
  try {
    const res = await patchInstanceConfig(props.instanceName, batch);
    if (Object.keys(res.updated).length > 0) {
      applyConfigUpdatesLocal(res.updated);
      showToast(t('Gui.Toast.ConfigSaved', '设置已保存'), 'success');
    }
    serverErrors.value = res.invalid || {};
  } catch (err: any) {
    showToast(err?.message || '保存失败', 'error');
  } finally {
    saving.value = false;
  }
}

function handleFieldUpdate(dottedKey: string, value: any) {
  // Optimistic UI update immediately
  applyConfigUpdatesLocal({ [dottedKey]: value });
  if (serverErrors.value[dottedKey]) {
    const copy = { ...serverErrors.value };
    delete copy[dottedKey];
    serverErrors.value = copy;
  }
  pendingPatches.set(dottedKey, value);
  if (debounceTimer) clearTimeout(debounceTimer);
  debounceTimer = setTimeout(flushPatches, 300);
}

watch(
  () => [props.instanceName, props.task],
  () => {
    if (pendingPatches.size > 0) {
      if (debounceTimer) clearTimeout(debounceTimer);
      flushPatches();
    }
    serverErrors.value = {};
  }
);

onUnmounted(() => {
  if (debounceTimer) {
    clearTimeout(debounceTimer);
    flushPatches();
  }
});
</script>

<template>
  <div class="flex flex-col gap-4">
    <div class="flex items-center justify-between gap-2">
      <div>
        <h1 class="text-lg font-semibold text-(--text-primary)">
          {{ t(`Task.${task}.name`, task) }}
        </h1>
        <p v-if="t(`Task.${task}.help`, '')" class="text-xs text-(--text-secondary) mt-0.5">
          {{ t(`Task.${task}.help`, '') }}
        </p>
      </div>
      <span
        v-if="saving"
        class="rounded-full bg-sky-500/15 px-2.5 py-1 text-xs font-medium text-sky-600 dark:text-sky-300"
      >
        保存中...
      </span>
    </div>

    <LogTerminal v-if="isToolPage" :instance-name="instanceName" compact />

    <div v-if="sections.length === 0" class="rounded-xl border border-(--border-subtle) bg-(--surface-panel) p-6 text-sm text-(--text-secondary)">
      该任务暂无可配置项。
    </div>

    <section
      v-for="section in sections"
      :key="section.groupName"
      class="layout-region rounded-xl border border-(--border-subtle) bg-(--surface-panel) px-4 py-3 shadow-xs"
    >
      <header class="border-b border-(--border-subtle) pb-2 mb-1">
        <h2 class="text-sm font-semibold text-(--text-primary)">{{ section.title }}</h2>
        <p v-if="section.help" class="text-xs text-(--text-secondary) mt-0.5 whitespace-pre-line">
          {{ section.help }}
        </p>
      </header>

      <div>
        <SchemaField
          v-for="field in section.fields"
          :key="field.dottedKey"
          :field="field"
          :model-value="deepGet(configData, field.dottedKey)"
          :server-error="serverErrors[field.dottedKey]"
          @update="handleFieldUpdate"
        />
      </div>
    </section>
  </div>
</template>
