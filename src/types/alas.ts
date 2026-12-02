export type InstanceStateCode = 1 | 2 | 3 | 4; // 1=running, 2=inactive, 3=warning, 4=updating

export interface InstanceSummary {
  name: string;
  mod: string;
  state: InstanceStateCode;
}

export type LogLevel = 'INFO' | 'WARNING' | 'ERROR' | 'CRITICAL';

export interface LogEntry {
  id: number;
  ts: string;
  level: LogLevel;
  msg: string;
  sentinel?: string;
}

export type WidgetType =
  | 'input'
  | 'select'
  | 'state'
  | 'lock'
  | 'datetime'
  | 'textarea'
  | 'checkbox'
  | 'storage'
  | 'stored';

export interface ArgSchema {
  type: WidgetType;
  value: any;
  valuetype?: 'str' | 'int' | 'float' | 'bool' | 'ignore' | string;
  option?: string[];
  option_bold?: string[];
  option_light?: string[];
  validate?: string;
  display?: 'hide' | 'disabled' | 'readonly';
  mode?: string;
  [key: string]: any;
}

export interface MenuGroup {
  menu: 'collapse' | 'plain' | string;
  page: 'setting' | 'tool';
  tasks: string[];
}

export type MenuSchema = Record<string, MenuGroup>;
export type ArgsSchema = Record<string, Record<string, Record<string, ArgSchema>>>;
export type I18nDict = Record<string, any>;

export interface SchemaBundle {
  lang: string;
  mod: string;
  menu: MenuSchema;
  args: ArgsSchema;
  i18n: I18nDict;
}

export interface SchedulerItem {
  command: string;
  next_run: string;
}

export interface SchedulerResponse {
  state: InstanceStateCode;
  running: SchedulerItem[];
  pending: SchedulerItem[];
  waiting: SchedulerItem[];
}

export interface SystemInfo {
  auth_required: boolean;
  language: string;
  theme: string;
  enable_reload: boolean;
  electron: boolean;
  mode?: string;
}

export interface CommitInfo {
  sha1: string;
  author: string;
  time: string;
  message: string;
}

export interface UpdaterStatus {
  state: number | string;
  has_update: boolean;
  app_version?: string;
  branch?: string;
  repository?: string;
  local?: CommitInfo | null;
  upstream?: CommitInfo | null;
  behind_count?: number;
  summary?: string;
  history?: CommitInfo[];
  can_apply_update?: boolean;
  error?: string | null;
}

export interface FrontendUpdaterStatus {
  current_version: string;
  mode: string;
  repository: string;
  auto_update?: boolean;
  latest_version?: string | null;
  has_update: boolean;
  release_name?: string | null;
  release_notes?: string;
  release_url?: string | null;
  published_at?: string | null;
  asset_name?: string | null;
  asset_url?: string | null;
  asset_size?: number;
  updating?: boolean;
  update_ready?: boolean;
  can_apply_update?: boolean;
  error?: string | null;
}

export interface AutoUpdateStatus {
  enabled: boolean;
  running: boolean;
  core_status: string;
  core_message: string;
  frontend_status: string;
  frontend_message: string;
}
