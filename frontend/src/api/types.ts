// Hand-written TypeScript contracts matching the FastAPI v1 backend (M1–M10).

export type ConnectionState =
  | 'disconnected'
  | 'connecting'
  | 'connected'
  | 'wrong_token'
  | 'unreachable'
  | 'timeout';

export type ThemeMode = 'light' | 'dark' | 'system';

export interface FriendlyApiError {
  kind: 'wrong_token' | 'unreachable' | 'timeout' | 'http_error' | 'external_blocked';
  status?: number;
  code?: string;
  message: string;
  nextStep: string;
}

export interface HealthResponse {
  status: string;
  api_version: string;
}

export interface SystemInfoResponse {
  app_name: string;
  api_version: string;
  alembic_revision: string | null;
  data_dir: string;
  allowed_workspaces: string[];
  rate_limit_per_minute: number;
  max_concurrent_jobs: number;
  max_upload_bytes: number;
  llm_default_model: string;
  llm_fallback_models: string[];
}

export interface SystemSettingsResponse {
  values: Record<string, string | number | boolean | string[]>;
  editable: string[];
  restart_required: string[];
  changes_persist_on_restart: boolean;
}

export interface UsageSummaryResponse {
  total_cost_usd?: number;
  total_requests?: number;
}

// ------------------------------------------------------------------
// M2: Tasks, Notes, History, Conflicts & Search
// ------------------------------------------------------------------
export type TaskStatus = 'open' | 'in_progress' | 'completed';

export interface TaskRecord {
  id: string;
  version: number;
  title: string;
  description: string;
  status: TaskStatus;
  priority: number;
  due_at: string | null;
  created_at: string;
  updated_at: string;
  deleted_at: string | null;
}

export interface NoteRecord {
  id: string;
  version: number;
  title: string;
  content: string;
  summary?: string | null;
  tags: string[];
  rel_path?: string | null;
  created_at: string;
  updated_at: string;
  deleted_at: string | null;
}

export interface PagedResponse<T> {
  items: T[];
  total: number;
  offset: number;
  limit: number;
}

export interface MergeResponse<T> {
  record: T;
  had_conflict: boolean;
  conflicted_fields: string[];
}

export interface HistoryEntry {
  id: string;
  entity_type: string;
  entity_id: string;
  version: number;
  operation: string;
  snapshot: Record<string, unknown>;
  changed_by: string;
  changed_at: string;
}

export interface ListQueryParams {
  q?: string;
  sort_by?: string;
  descending?: boolean;
  offset?: number;
  limit?: number;
  status?: string;
  include_deleted?: boolean;
}

// ------------------------------------------------------------------
// M3: Calendar & Allowed-Workspace Files
// ------------------------------------------------------------------
export interface RecurrenceRule {
  freq: 'daily' | 'weekly' | 'monthly';
  interval: number;
  until?: string | null;
  count?: number | null;
}

export interface CalendarOccurrence {
  event_id: string;
  occurrence_key: string;
  title: string;
  description: string;
  timezone: string;
  start_at: string;
  end_at: string;
  version: number;
  is_recurring: boolean;
  is_override?: boolean;
  recurrence?: RecurrenceRule | null;
  exdates?: string[];
}

export interface ParsedDateResponse {
  input: string;
  parsed_at: string;
  timezone: string;
  interpretation: string;
}

export interface WorkspaceFileEntry {
  name: string;
  path: string;
  is_dir: boolean;
  size_bytes: number;
}

