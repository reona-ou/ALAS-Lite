import type { ArgSchema, I18nDict, WidgetType } from '../types/alas';

export const RE_DATETIME = /^\d{4}-\d{2}-\d{2}\s\d{2}:\d{2}:\d{2}$/;
export const INVALID_INSTANCE_CHARS = /[.\\/:*?"<>|]/;

export function toServer(packageName: string | undefined): string {
  if (!packageName || packageName === 'auto') return 'cn';
  if (packageName.includes('YoStarEN')) return 'en';
  if (packageName.includes('YoStarJP')) return 'jp';
  if (packageName.includes('hkmanjuu')) return 'tw';
  return 'cn';
}

export interface ResolvedField {
  dottedKey: string;
  pinName: string;
  task: string;
  group: string;
  arg: string;
  widgetType: WidgetType;
  disabled: boolean;
  readonly: boolean;
  options: string[];
  optionLabels: Record<string, string>;
  optionBold: Set<string>;
  optionLight: Set<string>;
  title: string;
  help: string;
  defaultValue: any;
  valuetype?: string;
  validate?: string;
}

export function resolveField(
  task: string,
  group: string,
  arg: string,
  schema: ArgSchema,
  i18n: I18nDict | undefined,
  server: string
): ResolvedField | null {
  if (schema.display === 'hide') return null;

  let widgetType: WidgetType = schema.type;
  let options = Array.isArray(schema.option) ? [...schema.option] : [];
  const serverOpts = schema[`option_${server}`];
  if (widgetType === 'select' && Array.isArray(serverOpts) && serverOpts.length > 0) {
    options = [...serverOpts];
  }

  if (
    task === 'GemsFarming' &&
    group === 'Campaign' &&
    arg === 'Event' &&
    widgetType === 'select' &&
    options.length === 1
  ) {
    return null;
  }

  const boldSet = new Set<string>(Array.isArray(schema.option_bold) ? schema.option_bold : []);
  const lightSet = new Set<string>(Array.isArray(schema.option_light) ? schema.option_light : []);

  if (widgetType === 'select' && options.length === 1 && boldSet.has(options[0])) {
    widgetType = 'state';
  }

  const groupI18n = i18n?.[group]?.[arg] ?? {};
  const optionLabels: Record<string, string> = {};
  for (const opt of options) {
    optionLabels[opt] = typeof groupI18n[opt] === 'string' && groupI18n[opt] ? groupI18n[opt] : opt;
  }

  return {
    dottedKey: `${task}.${group}.${arg}`,
    pinName: `${task}_${group}_${arg}`,
    task,
    group,
    arg,
    widgetType,
    disabled: schema.display === 'disabled' || widgetType === 'stored',
    readonly: schema.display === 'readonly',
    options,
    optionLabels,
    optionBold: boldSet,
    optionLight: lightSet,
    title: typeof groupI18n.name === 'string' && groupI18n.name ? groupI18n.name : arg,
    help: typeof groupI18n.help === 'string' ? groupI18n.help : '',
    defaultValue: schema.value,
    valuetype: schema.valuetype,
    validate: schema.validate,
  };
}

export function validateFieldValue(raw: any, field: ResolvedField): string | null {
  if (field.widgetType === 'checkbox' || field.widgetType === 'state' || field.widgetType === 'lock') {
    return null;
  }
  const str = raw == null ? '' : String(raw);
  if (str === '') return null;

  if (field.valuetype === 'int' && !/^-?\d+$/.test(str)) {
    return '请输入整数';
  }
  if (field.valuetype === 'float' && !/^-?\d+(\.\d+)?$/.test(str)) {
    return '请输入数字';
  }
  if (field.validate === 'datetime' || field.widgetType === 'datetime') {
    if (!RE_DATETIME.test(str)) {
      return '格式错误，示例: 2020-01-01 00:00:00';
    }
  } else if (field.validate) {
    try {
      const re = new RegExp(`^(?:${field.validate})$`);
      if (!re.test(str)) {
        return `格式不匹配 (${field.validate})`;
      }
    } catch {
      // Ignore non-JS regex dialects client-side; backend still validates
    }
  }
  return null;
}

export function validateInstanceNameClient(name: string, existing: string[]): string | null {
  if (!name || !name.trim()) return 'InvalidChar';
  if (INVALID_INSTANCE_CHARS.test(name)) return 'InvalidChar';
  if (name.toLowerCase().startsWith('template')) return 'InvalidPrefixTemplate';
  if (existing.includes(name)) return 'FileExist';
  return null;
}
