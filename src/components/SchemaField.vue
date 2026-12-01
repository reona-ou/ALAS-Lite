<script setup lang="ts">
import { computed, ref, watch } from 'vue';
import { validateFieldValue, type ResolvedField } from '../utils/schemaHelpers';

const props = defineProps<{
  field: ResolvedField;
  modelValue: any;
  serverError?: string;
}>();

const emit = defineEmits<{
  (e: 'update', key: string, value: any): void;
}>();

const localText = ref('');
const clientError = ref<string | null>(null);
const touched = ref(false);

const effectiveValue = computed(() =>
  props.modelValue !== undefined ? props.modelValue : props.field.defaultValue
);

watch(
  effectiveValue,
  (val) => {
    if (props.field.widgetType === 'storage') {
      localText.value =
        typeof val === 'string' ? val : JSON.stringify(val ?? {}, null, 2);
    } else if (props.field.widgetType !== 'checkbox') {
      localText.value = val == null ? '' : String(val);
    }
  },
  { immediate: true }
);

const errorMessage = computed(() => props.serverError || (touched.value ? clientError.value : null));
const errorId = computed(() => `${props.field.pinName}-err`);
const helpId = computed(() => `${props.field.pinName}-help`);
const describedBy = computed(() => {
  const ids: string[] = [];
  if (props.field.help) ids.push(helpId.value);
  if (errorMessage.value) ids.push(errorId.value);
  return ids.length ? ids.join(' ') : undefined;
});

function commitText(val: string) {
  touched.value = true;
  const err = validateFieldValue(val, props.field);
  clientError.value = err;
  if (!err) {
    emit('update', props.field.dottedKey, val);
  }
}

function onTextInput(e: Event) {
  const val = (e.target as HTMLInputElement | HTMLTextAreaElement).value;
  localText.value = val;
  if (touched.value) {
    clientError.value = validateFieldValue(val, props.field);
  }
  if (!validateFieldValue(val, props.field)) {
    emit('update', props.field.dottedKey, val);
  }
}

function onSelectChange(e: Event) {
  const val = (e.target as HTMLSelectElement).value;
  emit('update', props.field.dottedKey, val);
}

function onCheckboxChange(e: Event) {
  const checked = (e.target as HTMLInputElement).checked;
  emit('update', props.field.dottedKey, checked);
}

function onStorageClear() {
  localText.value = '{}';
  emit('update', props.field.dottedKey, {});
}

function onStorageBlur() {
  touched.value = true;
  try {
    const parsed = JSON.parse(localText.value || '{}');
    clientError.value = null;
    emit('update', props.field.dottedKey, parsed);
  } catch {
    clientError.value = '无效 JSON 格式';
  }
}

const storedEntries = computed(() => {
  const val = effectiveValue.value;
  if (!val || typeof val !== 'object') return [];
  return Object.entries(val).map(([k, v]) => ({
    key: k,
    val: typeof v === 'object' ? JSON.stringify(v) : String(v),
  }));
});

const stateBadgeClass = computed(() => {
  const v = String(effectiveValue.value ?? '');
  if (props.field.optionBold.has(v)) {
    return 'bg-sky-500/15 text-sky-600 dark:text-sky-300 border-sky-500/40 font-semibold';
  }
  if (props.field.optionLight.has(v)) {
    return 'bg-slate-500/10 text-(--text-muted) border-(--border-subtle)';
  }
  return 'bg-(--surface-elevated) text-(--text-primary) border-(--border-strong)';
});
</script>

<template>
  <div class="grid grid-cols-1 gap-2 py-3 sm:grid-cols-[minmax(0,1fr)_minmax(220px,280px)] sm:items-start sm:gap-4 border-b border-(--border-subtle) last:border-b-0">
    <div class="min-w-0">
      <label
        :for="field.pinName"
        class="block text-sm font-medium text-(--text-primary) leading-5"
      >
        {{ field.title }}
      </label>
      <p
        v-if="field.help"
        :id="helpId"
        class="mt-1 text-xs leading-relaxed text-(--text-secondary) whitespace-pre-line"
      >
        {{ field.help }}
      </p>
    </div>

    <div class="flex flex-col gap-1">
      <!-- Checkbox (Boolean Switch) -->
      <div v-if="field.widgetType === 'checkbox'" class="flex items-center sm:justify-end">
        <label class="inline-flex items-center gap-2.5 cursor-pointer select-none min-h-[36px]">
          <input
            :id="field.pinName"
            type="checkbox"
            :checked="Boolean(effectiveValue)"
            :disabled="field.disabled"
            class="size-5 rounded cursor-pointer"
            @change="onCheckboxChange"
          />
          <span class="text-xs font-medium text-(--text-secondary)">
            {{ Boolean(effectiveValue) ? 'ON' : 'OFF' }}
          </span>
        </label>
      </div>

      <!-- Select -->
      <select
        v-else-if="field.widgetType === 'select'"
        :id="field.pinName"
        :value="String(effectiveValue ?? '')"
        :disabled="field.disabled"
        :aria-invalid="errorMessage ? 'true' : 'false'"
        :aria-describedby="describedBy"
        class="field-control w-full px-3 py-2 text-sm min-h-[38px]"
        @change="onSelectChange"
      >
        <option v-for="opt in field.options" :key="opt" :value="opt">
          {{ field.optionLabels[opt] || opt }}
        </option>
      </select>

      <!-- State / Lock -->
      <div v-else-if="field.widgetType === 'state' || field.widgetType === 'lock'" class="flex sm:justify-end">
        <span
          :id="field.pinName"
          class="inline-flex items-center rounded-md border px-2.5 py-1 text-xs"
          :class="stateBadgeClass"
        >
          {{ field.optionLabels[String(effectiveValue)] || String(effectiveValue ?? '') }}
        </span>
      </div>

      <!-- Textarea -->
      <textarea
        v-else-if="field.widgetType === 'textarea'"
        :id="field.pinName"
        :value="localText"
        :disabled="field.disabled"
        :readonly="field.readonly"
        :aria-invalid="errorMessage ? 'true' : 'false'"
        :aria-describedby="describedBy"
        rows="3"
        class="field-control w-full px-3 py-2 font-mono text-xs"
        @input="onTextInput"
        @blur="commitText(localText)"
      />

      <!-- Storage (JSON + Clear) -->
      <div v-else-if="field.widgetType === 'storage'" class="flex flex-col gap-1.5">
        <textarea
          :id="field.pinName"
          v-model="localText"
          :disabled="field.disabled"
          :aria-invalid="errorMessage ? 'true' : 'false'"
          :aria-describedby="describedBy"
          rows="3"
          class="field-control w-full px-2.5 py-1.5 font-mono text-xs"
          @blur="onStorageBlur"
        />
        <div class="flex justify-end">
          <button
            type="button"
            class="rounded border border-(--border-strong) bg-(--surface-elevated) px-2.5 py-1 text-xs text-(--text-primary) hover:bg-rose-500/15 hover:text-rose-500 cursor-pointer"
            @click="onStorageClear"
          >
            清除
          </button>
        </div>
      </div>

      <!-- Stored (Read-only summary) -->
      <div
        v-else-if="field.widgetType === 'stored'"
        :id="field.pinName"
        class="rounded-lg border border-(--border-subtle) bg-(--surface-elevated) px-3 py-2 text-xs font-mono"
      >
        <div v-if="storedEntries.length === 0" class="text-(--text-muted)">—</div>
        <div v-for="item in storedEntries" :key="item.key" class="flex justify-between gap-2 py-0.5">
          <span class="text-(--text-secondary)">{{ item.key }}</span>
          <span class="text-(--text-primary) truncate">{{ item.val }}</span>
        </div>
      </div>

      <!-- Input / Datetime (with optional datalist) -->
      <template v-else>
        <input
          :id="field.pinName"
          type="text"
          :value="localText"
          :list="field.options.length > 0 ? `${field.pinName}-list` : undefined"
          :disabled="field.disabled"
          :readonly="field.readonly"
          :aria-invalid="errorMessage ? 'true' : 'false'"
          :aria-describedby="describedBy"
          autocorrect="off"
          autocapitalize="none"
          spellcheck="false"
          class="field-control w-full px-3 py-2 text-sm min-h-[38px]"
          @input="onTextInput"
          @blur="commitText(localText)"
        />
        <datalist v-if="field.options.length > 0" :id="`${field.pinName}-list`">
          <option v-for="opt in field.options" :key="opt" :value="opt">
            {{ field.optionLabels[opt] }}
          </option>
        </datalist>
      </template>

      <p
        v-if="errorMessage"
        :id="errorId"
        class="text-xs text-(--status-error) flex items-center gap-1"
      >
        <span aria-hidden="true">⚠</span>
        <span>{{ errorMessage }}</span>
      </p>
    </div>
  </div>
</template>
