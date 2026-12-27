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
