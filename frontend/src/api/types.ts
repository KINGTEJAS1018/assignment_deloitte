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

// ------------------------------------------------------------------
// M4: Streaming, Jobs, Schedules, Briefing & Uploads
// ------------------------------------------------------------------
export interface JobRecord {
  id: string;
  job_type: string;
  payload: Record<string, unknown>;
  priority: number;
  status: string;
  attempts: number;
  max_attempts: number;
  progress_pct: number;
  last_error: string | null;
  created_at: string;
  updated_at: string;
}

export interface ScheduleRecord {
  id: string;
  name: string;
  job_type: string;
  payload: Record<string, unknown>;
  timezone: string;
  freq: 'once' | 'daily' | 'weekly' | 'monthly';
  interval: number;
  missed_policy: 'run_late' | 'drop' | 'merge';
  next_run_at: string;
  last_run_at: string | null;
  is_active: boolean;
}

export interface BriefingResponse {
  open_tasks: number;
  total_notes: number;
  upcoming_events: number;
  top_task: string | null;
  cached?: boolean;
}

export interface UploadSession {
  id: string;
  filename: string;
  target_rel_path: string;
  total_bytes: number;
  received_bytes: number;
  status: string;
}

// ------------------------------------------------------------------
// M5: Models, Cost & First Assistants
// ------------------------------------------------------------------
export interface LLMModelRecord {
  id: string;
  provider: string;
  model_name: string;
  tier: number;
  input_cost_per_1k: number;
  output_cost_per_1k: number;
  api_key_env_var: string;
  is_enabled: boolean;
  is_default: boolean;
}

export interface LLMProviderGroup {
  provider: string;
  api_key_env_var?: string;
  key_configured?: boolean;
  models: LLMModelRecord[];
}

export interface LLMUsageRecord {
  id: string;
  run_id: string | null;
  assistant_name: string;
  model_id: string;
  provider: string;
  attempt_number: number;
  status: string;
  selected_reason: string;
  input_tokens: number;
  output_tokens: number;
  cost_usd: number;
  error_message: string | null;
  created_at: string;
}

export type AssistantName = 'general' | 'personalised' | 'calendar' | 'task';

export interface AssistantActionCard {
  kind: string;
  summary: string;
  entity_type?: string;
  entity_id?: string;
}

export interface AssistantChatResponse {
  assistant: AssistantName;
  conversation_id: string;
  reply: string;
  model_id?: string;
  provider?: string;
  cost_usd?: number;
  input_tokens?: number;
  output_tokens?: number;
  attempts?: Array<{ model_id: string; status: string; error?: string }>;
  actions?: AssistantActionCard[];
  warnings?: string[];
}

// ------------------------------------------------------------------
// M6: Knowledge, Indexing, Cited Answers, Contradictions & Quality
// ------------------------------------------------------------------
export interface RagIndexResponse {
  indexed?: number;
  unchanged?: number;
  removed?: number;
  indexed_files?: number;
  skipped_unchanged?: number;
  removed_files?: number;
  chunks_written?: number;
  failed_files?: number;
  failed?: Array<{ path?: string; file?: string; error?: string; reason?: string }>;
  files?: Array<{ path: string; status: string; error?: string }>;
  [key: string]: unknown;
}

export interface RagSourcePassage {
  chunk_id?: string;
  passage_id?: string;
  id?: string;
  file_path?: string;
  path?: string;
  file_hash?: string;
  content: string;
  score?: number;
  start_offset?: number;
  end_offset?: number;
  matches?: string[];
}

export interface RagContradiction {
  topic?: string;
  summary?: string;
  left_source?: string;
  right_source?: string;
  left_text?: string;
  right_text?: string;
  values?: string[];
  [key: string]: unknown;
}

export interface RagAskResponse {
  answer: string;
  found?: boolean;
  sources: RagSourcePassage[];
  contradictions?: RagContradiction[];
  conflict_hints?: RagContradiction[];
  model_id?: string;
  cost_usd?: number;
}

export interface RagQualityCase {
  question: string;
  expected_sources: string[];
}

export interface RagQualityRun {
  id?: string;
  run_at?: string;
  created_at?: string;
  score: number;
  total?: number;
  hits?: number;
  details?: Array<{ question: string; hit: boolean }>;
}

// ------------------------------------------------------------------
// M7: Meetings, Drafts, Durable Runs & Memory
// ------------------------------------------------------------------
export interface MeetingRunRecord {
  run_id?: string;
  id?: string;
  thread_id?: string;
  status?: string;
  transcript?: string;
  result?: {
    summary?: string;
    speakers?: string[];
    action_items?: Array<{ action?: string; owner?: string; text?: string }>;
  };
  linked_tasks?: Array<{ id?: string; title?: string }>;
  parent_run_id?: string | null;
  source_checkpoint_id?: string | null;
  attempts?: number;
  created_at?: string;
  [key: string]: unknown;
}

export interface MeetingTrendsResponse {
  total_meetings?: number;
  speakers?: Record<string, number>;
  actions_by_owner?: Record<string, number>;
  [key: string]: unknown;
}

export interface DraftArtifactRecord {
  id: string;
  kind: 'email' | 'presentation';
  brief?: string;
  subject?: string;
  body?: string;
  title?: string;
  slides?: Array<{ title?: string; bullets?: string[] }>;
  structure?: {
    subject?: string;
    body?: string;
    title?: string;
    slides?: Array<{ title?: string; bullets?: string[] }>;
  };
  html?: string;
  created_at?: string;
}

export interface MemoryFactRecord {
  id: string;
  version: number;
  subject: string;
  fact_text: string;
  source: string;
  confidence: number;
  created_at?: string;
  updated_at?: string;
  deleted_at?: string | null;
}

// ------------------------------------------------------------------
// M8: Safety, Approvals, Rules, Audit, Redactions & Data Controls
// ------------------------------------------------------------------
export interface SafetyRuleRecord {
  id: string;
  actor: string;
  action: string;
  effect: 'allow' | 'ask' | 'deny';
  scope: { folder_prefix?: string; max_spend_usd?: number };
  reason: string;
  is_active: boolean;
  created_at?: string;
}

export interface ApprovalRequestRecord {
  id: string;
  actor: string;
  action: string;
  payload: Record<string, unknown>;
  status: string;
  expires_at: string;
  decision_reason?: string | null;
  created_at?: string;
}

export interface AuditRecordItem {
  id: string;
  sequence: number;
  actor: string;
  action: string;
  decision: string;
  payload: Record<string, unknown>;
  record_hash: string;
}

export interface AuditVerifyResponse {
  valid: boolean;
  checked: number;
  total: number;
  records: AuditRecordItem[];
}

export interface RedactionItem {
  id: string;
  category: string;
  source: string;
  masked_preview: string;
  status: string;
  created_at?: string;
}

// ------------------------------------------------------------------
// M9: Single-Entry Router, Custom Assistants, Plug-ins & Workflows
// ------------------------------------------------------------------
export interface RouteDispatchResponse {
  message: string;
  none_fits: boolean;
  handled_by: string[];
  reason: string;
  candidates: Array<{
    assistant: string;
    kind: string;
    score: number;
    reason: string;
    permissions: string[];
  }>;
}

export interface CustomAssistantRecord {
  id: string;
  name: string;
  description: string;
  system_prompt: string;
  routing_keywords: string[];
  permissions: string[];
  model_id: string | null;
  is_active: boolean;
}

export interface PluginRecord {
  id: string;
  name: string;
  description: string;
  kind: string;
  endpoint: string;
  permissions: string[];
  is_enabled: boolean;
}

export interface WorkflowStepDef {
  id: string;
  type: 'action' | 'condition' | 'loop' | 'subworkflow' | 'approval' | 'variable';
  label?: string;
  config: Record<string, unknown>;
}

export interface WorkflowEdgeDef {
  from: string;
  to: string;
  condition?: string;
}

export interface WorkflowDefinition {
  variables?: Record<string, unknown>;
  steps: WorkflowStepDef[];
  edges: WorkflowEdgeDef[];
}

export interface WorkflowRecord {
  id: string;
  name: string;
  description: string;
  version: number;
  definition: WorkflowDefinition;
  is_active: boolean;
}

export interface WorkflowVersionRecord {
  id: string;
  workflow_id: string;
  version: number;
  summary: string;
  definition: WorkflowDefinition;
  created_at?: string;
}

export interface WorkflowTriggerRecord {
  id: string;
  workflow_id: string;
  trigger_type: 'schedule' | 'file_change' | 'inbox_item' | 'calendar_event' | 'workflow_completed';
  config: Record<string, unknown>;
  is_active: boolean;
}

export interface WorkflowBuilderRunRecord {
  id: string;
  workflow_id: string;
  workflow_version: number;
  status: string;
  dry_run: boolean;
  trigger_source: string;
  steps: Array<Record<string, unknown>>;
  compensated_steps: Array<Record<string, unknown>>;
  error_message?: string | null;
  started_at?: string;
}

// ------------------------------------------------------------------
// M10: Monitoring, Cost Forecast, Quality & Opt-in Crash Reports
// ------------------------------------------------------------------
export interface MonitoringRunDetail {
  run_id: string;
  private_data_included: boolean;
  status: string;
  duration_ms: number | null;
  assistants: string[];
  models: string[];
  attempts: number;
  input_tokens: number;
  output_tokens: number;
  total_cost_usd: number;
  steps: Array<Record<string, unknown>>;
}

export interface UsageReportResponse {
  window_days: number;
  active_days: number;
  totals: { requests: number; input_tokens: number; output_tokens: number; cost_usd: number };
  daily_series: Array<{ date: string; requests: number; cost_usd: number }>;
  forecast: {
    horizon_days: number;
    avg_daily_cost_usd: number;
    projected_cost_usd: number;
    confidence: string;
    limitations: string;
  };
}

export interface BudgetSimulationResponse {
  budget_usd: number;
  projected_30d_cost_usd: number;
  surplus_or_deficit_usd: number;
  status: 'within_budget' | 'over_budget';
  daily_allowance_usd: number;
  estimated_days_until_exhausted: number | null;
  recommended_cheaper_model: { id: string } | null;
  confidence: string;
  note: string;
}

export interface QualitySummaryItem {
  request_type: string;
  prompt_version: string;
  count: number;
  mean_score: number;
  std_dev: number;
}

export interface PromptComparisonResponse {
  request_type: string;
  left_version: string;
  right_version: string;
  left_mean?: number;
  right_mean?: number;
  diff?: number;
  t_stat?: number | null;
  verdict: string;
  is_real_difference: boolean;
  explanation: string;
}

