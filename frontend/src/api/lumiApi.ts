import { createApi, type BaseQueryFn } from '@reduxjs/toolkit/query/react';
import type {
  ApprovalRequestRecord,
  AuditRecordItem,
  AuditVerifyResponse,
  BriefingResponse,
  BudgetSimulationResponse,
  CalendarOccurrence,
  CustomAssistantRecord,
  DraftArtifactRecord,
  FriendlyApiError,
  HealthResponse,
  HistoryEntry,
  JobRecord,
  LLMModelRecord,
  LLMProviderGroup,
  LLMUsageRecord,
  ListQueryParams,
  MeetingRunRecord,
  MeetingTrendsResponse,
  MemoryFactRecord,
  MergeResponse,
  MonitoringRunDetail,
  NoteRecord,
  PagedResponse,
  ParsedDateResponse,
  PluginRecord,
  PromptComparisonResponse,
  QualitySummaryItem,
  RagAskResponse,
  RagIndexResponse,
  RagQualityCase,
  RagQualityRun,
  RecurrenceRule,
  RedactionItem,
  RouteDispatchResponse,
  SafetyRuleRecord,
  ScheduleRecord,
  SystemInfoResponse,
  SystemSettingsResponse,
  TaskRecord,
  UploadSession,
  UsageReportResponse,
  UsageSummaryResponse,
  WorkflowBuilderRunRecord,
  WorkflowDefinition,
  WorkflowRecord,
  WorkflowTriggerRecord,
  WorkflowVersionRecord,
  WorkspaceFileEntry,
} from './types';
import { assertSameBackendOrigin } from './urlGuard';
import { setConnectionStatus } from '../store/connectionSlice';

export interface LumiQueryArgs {
  url: string;
  method?: 'GET' | 'POST' | 'PUT' | 'PATCH' | 'DELETE';
  body?: unknown;
  headers?: Record<string, string>;
  timeoutMs?: number;
  skipAuth?: boolean;
}

function buildQueryString(params?: ListQueryParams): string {
  if (!params) return '';
  const search = new URLSearchParams();
  for (const [key, val] of Object.entries(params)) {
    if (val === undefined || val === null || val === '') continue;
    search.set(key, String(val));
  }
  const str = search.toString();
  return str ? `?${str}` : '';
}

export function createIdempotencyKey(): string {
  return typeof crypto !== 'undefined' && typeof crypto.randomUUID === 'function'
    ? crypto.randomUUID()
    : `${Date.now()}-${Math.random().toString(36).slice(2, 10)}`;
}

const DEFAULT_TIMEOUT_MS = 8000;

export async function performLumiFetch(
  baseUrl: string,
  token: string,
  args: LumiQueryArgs,
  externalSignal?: AbortSignal
): Promise<{ data?: unknown; error?: FriendlyApiError }> {
  let targetUrl: string;
  try {
    targetUrl = assertSameBackendOrigin(baseUrl, `${baseUrl.replace(/\/+$/, '')}${args.url}`).toString();
  } catch (err) {
    return {
      error: {
        kind: 'external_blocked',
        message: err instanceof Error ? err.message : 'External request blocked.',
        nextStep: 'Only requests to your configured local backend address are permitted.',
      },
    };
  }

  const controller = new AbortController();
  const timeoutId = window.setTimeout(() => controller.abort('timeout'), args.timeoutMs ?? DEFAULT_TIMEOUT_MS);
  const onExternalAbort = () => controller.abort('cancelled');
  externalSignal?.addEventListener('abort', onExternalAbort);

  const headers: Record<string, string> = { ...(args.headers ?? {}) };
  if (args.body !== undefined) {
    headers['Content-Type'] = 'application/json';
  }
  if (!args.skipAuth && token.trim()) {
    headers['Authorization'] = `Bearer ${token.trim()}`;
  }

  try {
    const response = await fetch(targetUrl, {
      method: args.method ?? 'GET',
      headers,
      body: args.body !== undefined ? JSON.stringify(args.body) : undefined,
      signal: controller.signal,
    });

    if (response.status === 401 || response.status === 403) {
      let msg = 'The token was rejected.';
      try {
        const json = (await response.json()) as { message?: string };
        if (json.message) msg = json.message;
      } catch {
        // Keep default message
      }
      return {
        error: {
          kind: 'wrong_token',
          status: response.status,
          code: 'access_denied',
          message: msg,
          nextStep: 'Check for a space at the end, or copy it again from your backend settings.',
        },
      };
    }

    if (!response.ok) {
      let message = `Request failed (${response.status})`;
      let code = 'http_error';
      try {
        const json = (await response.json()) as { message?: string; code?: string };
        if (json.message) message = json.message;
        if (json.code) code = json.code;
      } catch {
        // Keep default message
      }
      return {
        error: {
          kind: 'http_error',
          status: response.status,
          code,
          message,
          nextStep: 'Review the details and try again.',
        },
      };
    }

    if (response.status === 204) {
      return { data: null };
    }
    return { data: await response.json() };
  } catch {
    if (controller.signal.aborted && controller.signal.reason === 'timeout') {
      return {
        error: {
          kind: 'timeout',
          message: `The backend took longer than ${Math.round((args.timeoutMs ?? DEFAULT_TIMEOUT_MS) / 1000)} seconds to reply.`,
          nextStep: 'Check if a heavy task is running, then retry.',
        },
      };
    }
    return {
      error: {
        kind: 'unreachable',
        message: `Nothing answered at ${baseUrl}. Is the backend running, and is the port right?`,
        nextStep: 'Start the backend from its folder, check the port in its settings, and verify CORS.',
      },
    };
  } finally {
    window.clearTimeout(timeoutId);
    externalSignal?.removeEventListener('abort', onExternalAbort);
  }
}

const lumiBaseQuery: BaseQueryFn<LumiQueryArgs, unknown, FriendlyApiError> = async (args, api) => {
  const state = api.getState() as { connection: { baseUrl: string; token: string } };
  const result = await performLumiFetch(
    state.connection.baseUrl,
    state.connection.token,
    args,
    api.signal
  );

  if (result.error) {
    if (result.error.kind === 'wrong_token') {
      api.dispatch(setConnectionStatus({ status: 'wrong_token', error: result.error.message }));
    } else if (result.error.kind === 'unreachable') {
      api.dispatch(setConnectionStatus({ status: 'unreachable', error: result.error.message }));
    } else if (result.error.kind === 'timeout') {
      api.dispatch(setConnectionStatus({ status: 'timeout', error: result.error.message }));
    }
    return { error: result.error };
  }

  if (!args.skipAuth) {
    api.dispatch(setConnectionStatus({ status: 'connected' }));
  }
  return { data: result.data };
};

export const lumiApi = createApi({
  reducerPath: 'lumiApi',
  baseQuery: lumiBaseQuery,
  tagTypes: ['Settings', 'SystemInfo', 'Usage', 'Tasks', 'Notes', 'NoteHistory', 'Events', 'Workspaces', 'Files', 'Jobs', 'Schedules', 'Briefing', 'Models', 'RagQuality', 'Meetings', 'Drafts', 'Memory', 'SafetyRules', 'SafetyMode', 'Approvals', 'Audit', 'Redactions', 'CustomAssistants', 'Plugins', 'Workflows', 'Monitoring'],
  endpoints: (builder) => ({
    getHealth: builder.query<HealthResponse, void>({
      query: () => ({ url: '/api/v1/health', skipAuth: true }),
    }),
    getSystemInfo: builder.query<SystemInfoResponse, void>({
      query: () => ({ url: '/api/v1/system/info' }),
      providesTags: ['SystemInfo'],
    }),
    getSystemSettings: builder.query<SystemSettingsResponse, void>({
      query: () => ({ url: '/api/v1/system/settings' }),
      providesTags: ['Settings'],
    }),
    patchSystemSettings: builder.mutation<
      SystemSettingsResponse,
      Record<string, string | number | boolean>
    >({
      query: (body) => ({
        url: '/api/v1/system/settings',
        method: 'PATCH',
        body,
      }),
      invalidatesTags: ['Settings', 'SystemInfo'],
    }),
    getUsageSummary: builder.query<UsageSummaryResponse, void>({
      query: () => ({ url: '/api/v1/llm/usage/summary' }),
      providesTags: ['Usage'],
    }),
    getSafetyMode: builder.query<{ dry_run: boolean }, void>({
      query: () => ({ url: '/api/v1/safety/mode' }),
      providesTags: ['SafetyMode'],
    }),

    // M2: Tasks
    listTasks: builder.query<PagedResponse<TaskRecord>, ListQueryParams>({
      query: (params) => ({
        url: `/api/v1/tasks${buildQueryString({ limit: 50, offset: 0, ...params })}`,
      }),
      transformResponse: (raw: PagedResponse<TaskRecord> | TaskRecord[]) =>
        Array.isArray(raw)
          ? { items: raw, total: raw.length, offset: 0, limit: raw.length || 50 }
          : raw,
      providesTags: ['Tasks'],
    }),
    createTask: builder.mutation<
      TaskRecord,
      {
        title: string;
        description?: string;
        status?: string;
        priority?: number;
        due_at?: string | null;
        idempotencyKey?: string;
      }
    >({
      query: ({ idempotencyKey, ...body }) => ({
        url: '/api/v1/tasks',
        method: 'POST',
        body,
        headers: idempotencyKey ? { 'Idempotency-Key': idempotencyKey } : undefined,
      }),
      invalidatesTags: ['Tasks', 'Approvals', 'Audit'],
    }),
    updateTask: builder.mutation<
      MergeResponse<TaskRecord>,
      {
        id: string;
        expected_version: number;
        title?: string;
        description?: string;
        status?: string;
        priority?: number;
        due_at?: string | null;
        on_conflict?: 'auto_merge' | 'raise';
        idempotencyKey?: string;
      }
    >({
      query: ({ id, idempotencyKey, ...body }) => ({
        url: `/api/v1/tasks/${id}`,
        method: 'PATCH',
        body,
        headers: idempotencyKey ? { 'Idempotency-Key': idempotencyKey } : undefined,
      }),
      invalidatesTags: ['Tasks'],
    }),
    deleteTask: builder.mutation<TaskRecord, string>({
      query: (id) => ({ url: `/api/v1/tasks/${id}`, method: 'DELETE' }),
      invalidatesTags: ['Tasks'],
    }),
    restoreTask: builder.mutation<TaskRecord, string>({
      query: (id) => ({ url: `/api/v1/tasks/${id}/restore`, method: 'POST' }),
      invalidatesTags: ['Tasks'],
    }),

    // M2: Notes & History
    listNotes: builder.query<PagedResponse<NoteRecord>, ListQueryParams>({
      query: (params) => ({
        url: `/api/v1/notes${buildQueryString({ limit: 50, offset: 0, ...params })}`,
      }),
      transformResponse: (raw: PagedResponse<NoteRecord> | NoteRecord[]) =>
        Array.isArray(raw)
          ? { items: raw, total: raw.length, offset: 0, limit: raw.length || 50 }
          : raw,
      providesTags: ['Notes'],
    }),
    createNote: builder.mutation<
      NoteRecord,
      { title: string; content?: string; tags?: string[]; idempotencyKey?: string }
    >({
      query: ({ idempotencyKey, ...body }) => ({
        url: '/api/v1/notes',
        method: 'POST',
        body,
        headers: idempotencyKey ? { 'Idempotency-Key': idempotencyKey } : undefined,
      }),
      invalidatesTags: ['Notes'],
    }),
    updateNote: builder.mutation<
      MergeResponse<NoteRecord>,
      {
        id: string;
        expected_version: number;
        title?: string;
        content?: string;
        tags?: string[];
        on_conflict?: 'auto_merge' | 'raise';
        idempotencyKey?: string;
      }
    >({
      query: ({ id, idempotencyKey, ...body }) => ({
        url: `/api/v1/notes/${id}`,
        method: 'PATCH',
        body,
        headers: idempotencyKey ? { 'Idempotency-Key': idempotencyKey } : undefined,
      }),
      invalidatesTags: ['Notes', 'NoteHistory'],
    }),
    deleteNote: builder.mutation<NoteRecord, string>({
      query: (id) => ({ url: `/api/v1/notes/${id}`, method: 'DELETE' }),
      invalidatesTags: ['Notes'],
    }),
    restoreNote: builder.mutation<NoteRecord, string>({
      query: (id) => ({ url: `/api/v1/notes/${id}/restore`, method: 'POST' }),
      invalidatesTags: ['Notes', 'NoteHistory'],
    }),
    getNoteHistory: builder.query<HistoryEntry[], string>({
      query: (noteId) => ({ url: `/api/v1/notes/${noteId}/history` }),
      providesTags: ['NoteHistory'],
    }),
    restoreNoteVersion: builder.mutation<NoteRecord, { noteId: string; version: number }>({
      query: ({ noteId, version }) => ({
        url: `/api/v1/notes/${noteId}/restore/${version}`,
        method: 'POST',
      }),
      invalidatesTags: ['Notes', 'NoteHistory'],
    }),

    // M3: Calendar & Events
    listEvents: builder.query<CalendarOccurrence[], { start?: string; end?: string }>({
      query: ({ start, end }) => {
        const sp = new URLSearchParams();
        if (start) sp.set('start', start);
        if (end) sp.set('end', end);
        const qs = sp.toString();
        return { url: `/api/v1/events${qs ? `?${qs}` : ''}` };
      },
      providesTags: ['Events'],
    }),
    createEvent: builder.mutation<
      { event: Record<string, unknown>; clash_hints: string[] },
      {
        title: string;
        description?: string;
        timezone: string;
        start_at: string;
        end_at: string;
        recurrence?: RecurrenceRule | null;
        idempotencyKey?: string;
      }
    >({
      query: ({ idempotencyKey, ...body }) => ({
        url: '/api/v1/events',
        method: 'POST',
        body,
        headers: idempotencyKey ? { 'Idempotency-Key': idempotencyKey } : undefined,
      }),
      invalidatesTags: ['Events'],
    }),
    updateEvent: builder.mutation<
      { record: Record<string, unknown>; clash_hints: string[] },
      {
        id: string;
        expected_version: number;
        title?: string;
        description?: string;
        timezone?: string;
        start_at?: string;
        end_at?: string;
        recurrence?: RecurrenceRule | null;
        exdates?: string[];
        edit_scope?: 'occurrence' | 'following' | 'series';
        occurrence_key?: string;
      }
    >({
      query: ({ id, ...body }) => ({
        url: `/api/v1/events/${id}`,
        method: 'PATCH',
        body,
      }),
      invalidatesTags: ['Events'],
    }),
    deleteEvent: builder.mutation<Record<string, unknown>, string>({
      query: (id) => ({ url: `/api/v1/events/${id}`, method: 'DELETE' }),
      invalidatesTags: ['Events'],
    }),
    parseDatePhrase: builder.mutation<ParsedDateResponse, { text: string; timezone: string }>({
      query: (body) => ({
        url: '/api/v1/calendar/parse-date',
        method: 'POST',
        body,
      }),
    }),

    // M3: Allowed Folders & Files
    listWorkspaces: builder.query<{ items: string[] }, void>({
      query: () => ({ url: '/api/v1/workspaces' }),
      providesTags: ['Workspaces'],
    }),
    addWorkspace: builder.mutation<{ items: string[] }, string>({
      query: (path) => ({ url: '/api/v1/workspaces', method: 'POST', body: { path } }),
      invalidatesTags: ['Workspaces', 'Files'],
    }),
    removeWorkspace: builder.mutation<{ items: string[] }, string>({
      query: (path) => ({
        url: `/api/v1/workspaces?path=${encodeURIComponent(path)}`,
        method: 'DELETE',
      }),
      invalidatesTags: ['Workspaces', 'Files'],
    }),
    listFiles: builder.query<WorkspaceFileEntry[], string>({
      query: (path) => ({ url: `/api/v1/files?path=${encodeURIComponent(path || '.')}` }),
      providesTags: ['Files'],
    }),
    readFileContent: builder.query<{ path: string; content: string }, string>({
      query: (path) => ({ url: `/api/v1/files/content?path=${encodeURIComponent(path)}` }),
    }),
    writeFileContent: builder.mutation<{ path: string; bytes_written: number }, { path: string; content: string }>({
      query: (body) => ({ url: '/api/v1/files', method: 'POST', body }),
      invalidatesTags: ['Files'],
    }),
    deleteFileEntry: builder.mutation<{ deleted: string }, string>({
      query: (path) => ({
        url: `/api/v1/files?path=${encodeURIComponent(path)}`,
        method: 'DELETE',
      }),
      invalidatesTags: ['Files'],
    }),

    // M4: Jobs, Schedules, Briefing & Uploads
    listJobs: builder.query<JobRecord[], string | undefined>({
      query: (status) => ({
        url: `/api/v1/jobs${status ? `?status=${encodeURIComponent(status)}` : ''}`,
      }),
      providesTags: ['Jobs'],
    }),
    cancelJob: builder.mutation<JobRecord, string>({
      query: (jobId) => ({ url: `/api/v1/jobs/${jobId}/cancel`, method: 'POST' }),
      invalidatesTags: ['Jobs'],
    }),
    listSchedules: builder.query<ScheduleRecord[], void>({
      query: () => ({ url: '/api/v1/schedules' }),
      providesTags: ['Schedules'],
    }),
    createSchedule: builder.mutation<
      ScheduleRecord,
      {
        name: string;
        job_type: string;
        timezone: string;
        freq: 'once' | 'daily' | 'weekly' | 'monthly';
        interval: number;
        missed_policy: 'run_late' | 'drop' | 'merge';
        next_run_at: string;
      }
    >({
      query: (body) => ({ url: '/api/v1/schedules', method: 'POST', body }),
      invalidatesTags: ['Schedules'],
    }),
    updateSchedule: builder.mutation<
      ScheduleRecord,
      {
        id: string;
        name?: string;
        freq?: 'once' | 'daily' | 'weekly' | 'monthly';
        missed_policy?: 'run_late' | 'drop' | 'merge';
        is_active?: boolean;
      }
    >({
      query: ({ id, ...body }) => ({ url: `/api/v1/schedules/${id}`, method: 'PATCH', body }),
      invalidatesTags: ['Schedules'],
    }),
    getBriefing: builder.query<BriefingResponse, void>({
      query: () => ({ url: '/api/v1/briefing' }),
      providesTags: ['Briefing'],
    }),
    initUpload: builder.mutation<
      UploadSession,
      { filename: string; total_bytes: number; target_rel_path: string; declared_content_type?: string }
    >({
      query: (body) => ({ url: '/api/v1/uploads/init', method: 'POST', body }),
    }),
    cancelUpload: builder.mutation<UploadSession, string>({
      query: (uploadId) => ({ url: `/api/v1/uploads/${uploadId}/cancel`, method: 'POST' }),
    }),

    // M5: LLM Providers, Models, Default & Usage
    listLLMProviders: builder.query<LLMProviderGroup[], void>({
      query: () => ({ url: '/api/v1/llm/providers' }),
      providesTags: ['Models'],
    }),
    listLLMModels: builder.query<LLMModelRecord[], void>({
      query: () => ({ url: '/api/v1/llm/models' }),
      providesTags: ['Models'],
    }),
    setDefaultLLMModel: builder.mutation<Record<string, unknown>, string>({
      query: (model_id) => ({
        url: '/api/v1/llm/default-model',
        method: 'PUT',
        body: { model_id },
      }),
      invalidatesTags: ['Models', 'SystemInfo'],
    }),
    listLLMUsage: builder.query<LLMUsageRecord[], number | undefined>({
      query: (limit = 50) => ({ url: `/api/v1/llm/usage?limit=${limit}` }),
      providesTags: ['Usage'],
    }),

    // M6: Knowledge, Indexing, Cited Answers & Quality
    indexRagFolder: builder.mutation<RagIndexResponse, { folder: string; repair?: boolean }>({
      query: (body) => ({ url: '/api/v1/rag/index', method: 'POST', body, timeoutMs: 120000 }),
    }),
    enqueueRagIndexJob: builder.mutation<Record<string, unknown>, { folder: string; repair?: boolean }>({
      query: (body) => ({ url: '/api/v1/rag/index/jobs', method: 'POST', body }),
      invalidatesTags: ['Jobs'],
    }),
    askRag: builder.mutation<RagAskResponse, { question: string; top_k?: number }>({
      query: (body) => ({ url: '/api/v1/rag/ask', method: 'POST', body, timeoutMs: 60000 }),
    }),
    getRagQuality: builder.query<{ cases: RagQualityCase[] }, void>({
      query: () => ({ url: '/api/v1/rag/quality' }),
      providesTags: ['RagQuality'],
    }),
    saveRagQuality: builder.mutation<{ cases: RagQualityCase[] }, { cases: RagQualityCase[] }>({
      query: (body) => ({ url: '/api/v1/rag/quality', method: 'PUT', body }),
      invalidatesTags: ['RagQuality'],
    }),
    runRagQuality: builder.mutation<RagQualityRun, number | undefined>({
      query: (topK = 4) => ({ url: `/api/v1/rag/quality/run?top_k=${topK}`, method: 'POST', timeoutMs: 60000 }),
      invalidatesTags: ['RagQuality'],
    }),
    listRagQualityRuns: builder.query<{ runs?: RagQualityRun[]; items?: RagQualityRun[] } | RagQualityRun[], void>({
      query: () => ({ url: '/api/v1/rag/quality/runs' }),
      providesTags: ['RagQuality'],
    }),

    // M7: Meetings, Runs, Drafts & Memory
    listMeetings: builder.query<MeetingRunRecord[], void>({
      query: () => ({ url: '/api/v1/meetings' }),
      providesTags: ['Meetings'],
    }),
    getMeetingTrends: builder.query<MeetingTrendsResponse, void>({
      query: () => ({ url: '/api/v1/meetings/trends' }),
      providesTags: ['Meetings'],
    }),
    analyzeMeeting: builder.mutation<MeetingRunRecord, { transcript?: string; transcript_path?: string }>({
      query: (body) => ({ url: '/api/v1/workflows/meeting-analyze', method: 'POST', body }),
      invalidatesTags: ['Meetings', 'Tasks'],
    }),
    resumeMeetingRun: builder.mutation<MeetingRunRecord, string>({
      query: (runId) => ({ url: `/api/v1/workflows/runs/${runId}/resume`, method: 'POST' }),
      invalidatesTags: ['Meetings'],
    }),
    replayMeetingRun: builder.mutation<MeetingRunRecord, { runId: string; transcript?: string; model_id?: string }>({
      query: ({ runId, ...body }) => ({ url: `/api/v1/workflows/runs/${runId}/replay`, method: 'POST', body }),
      invalidatesTags: ['Meetings'],
    }),
    compareMeetingRuns: builder.query<Record<string, unknown>, { left: string; right: string }>({
      query: ({ left, right }) => ({ url: `/api/v1/workflows/compare?left=${encodeURIComponent(left)}&right=${encodeURIComponent(right)}` }),
    }),
    listDrafts: builder.query<DraftArtifactRecord[], void>({
      query: () => ({ url: '/api/v1/drafts' }),
      providesTags: ['Drafts'],
    }),
    getDraft: builder.query<DraftArtifactRecord, string>({
      query: (id) => ({ url: `/api/v1/drafts/${encodeURIComponent(id)}` }),
    }),
    createDraft: builder.mutation<DraftArtifactRecord, { kind: 'email' | 'presentation'; brief: string }>({
      query: ({ kind, brief }) => ({
        url: `/api/v1/drafts/${kind}`,
        method: 'POST',
        body: { brief },
        timeoutMs: 60000,
      }),
      invalidatesTags: ['Drafts'],
    }),
    searchMemory: builder.query<MemoryFactRecord[], string>({
      query: (q) => ({ url: `/api/v1/memory-facts/search?q=${encodeURIComponent(q)}` }),
      providesTags: ['Memory'],
    }),
    createMemory: builder.mutation<MemoryFactRecord, { subject: string; fact_text: string; source?: string; confidence?: number }>({
      query: (body) => ({ url: '/api/v1/memory-facts', method: 'POST', body }),
      invalidatesTags: ['Memory'],
    }),
    updateMemory: builder.mutation<MemoryFactRecord, { id: string; expected_version: number; fact_text: string; subject?: string }>({
      query: ({ id, ...body }) => ({ url: `/api/v1/memory-facts/${id}`, method: 'PATCH', body }),
      invalidatesTags: ['Memory'],
    }),
    forgetMemory: builder.mutation<Record<string, unknown>, string>({
      query: (id) => ({ url: `/api/v1/memory-facts/${id}`, method: 'DELETE' }),
      invalidatesTags: ['Memory'],
    }),
    explainMemory: builder.query<Record<string, unknown>, string>({
      query: (id) => ({ url: `/api/v1/memory-facts/${id}/why` }),
    }),

    // M8: Safety, Rules, Approvals, Audit, Redactions, Export & Erase
    setSafetyMode: builder.mutation<{ dry_run: boolean }, boolean>({
      query: (dry_run) => ({ url: '/api/v1/safety/mode', method: 'PUT', body: { dry_run } }),
      invalidatesTags: ['SafetyMode', 'Audit'],
    }),
    listSafetyRules: builder.query<SafetyRuleRecord[], void>({
      query: () => ({ url: '/api/v1/safety/rules' }),
      providesTags: ['SafetyRules'],
    }),
    createSafetyRule: builder.mutation<
      SafetyRuleRecord,
      { actor: string; action: string; effect: 'allow' | 'ask' | 'deny'; scope: Record<string, unknown>; reason: string }
    >({
      query: (body) => ({ url: '/api/v1/safety/rules', method: 'POST', body }),
      invalidatesTags: ['SafetyRules', 'Audit'],
    }),
    deleteSafetyRule: builder.mutation<Record<string, unknown>, string>({
      query: (id) => ({ url: `/api/v1/safety/rules/${id}`, method: 'DELETE' }),
      invalidatesTags: ['SafetyRules', 'Audit'],
    }),
    checkSafetyRule: builder.mutation<Record<string, unknown>, Record<string, unknown>>({
      query: (body) => ({ url: '/api/v1/safety/rules/check', method: 'POST', body }),
    }),
    listApprovals: builder.query<ApprovalRequestRecord[], string | undefined>({
      query: (status) => ({ url: `/api/v1/safety/approvals${status ? `?status=${encodeURIComponent(status)}` : ''}` }),
      providesTags: ['Approvals'],
    }),
    decideApproval: builder.mutation<Record<string, unknown>, { id: string; approved: boolean; reason?: string }>({
      query: ({ id, ...body }) => ({ url: `/api/v1/safety/approvals/${id}`, method: 'POST', body }),
      invalidatesTags: ['Approvals', 'Audit'],
    }),
    getSafetyAudit: builder.query<AuditVerifyResponse, { q?: string; limit?: number }>({
      query: ({ q = '', limit = 150 }) => ({ url: `/api/v1/safety/audit?limit=${limit}&q=${encodeURIComponent(q)}` }),
      providesTags: ['Audit'],
    }),
    getSafetyAlerts: builder.query<AuditRecordItem[], void>({
      query: () => ({ url: '/api/v1/safety/alerts' }),
      providesTags: ['Audit'],
    }),
    listRedactions: builder.query<RedactionItem[], void>({
      query: () => ({ url: '/api/v1/safety/redactions' }),
      providesTags: ['Redactions'],
    }),
    scanRedactions: builder.mutation<{ redacted_text: string; count: number; items: RedactionItem[] }, { text: string; source?: string }>({
      query: (body) => ({ url: '/api/v1/safety/redactions/scan', method: 'POST', body }),
      invalidatesTags: ['Redactions', 'Audit'],
    }),
    revealRedaction: builder.mutation<{ raw_value: string }, string>({
      query: (id) => ({ url: `/api/v1/safety/redactions/${id}/reveal`, method: 'POST' }),
      invalidatesTags: ['Redactions', 'Audit'],
    }),
    exportData: builder.mutation<Record<string, unknown>, string[]>({
      query: (scope) => ({ url: '/api/v1/safety/export', method: 'POST', body: { scope } }),
      invalidatesTags: ['Audit'],
    }),
    eraseData: builder.mutation<Record<string, unknown>, { scope: string[]; confirmation_token?: string }>({
      query: (body) => ({ url: '/api/v1/safety/erase', method: 'POST', body }),
      invalidatesTags: ['Audit', 'Tasks', 'Notes', 'Memory'],
    }),

    // M9: Router, Custom Assistants, Plug-ins & Workflow Builder
    dispatchRouter: builder.mutation<RouteDispatchResponse, { message: string }>({
      query: (body) => ({ url: '/api/v1/router/dispatch', method: 'POST', body }),
    }),
    submitRouterFeedback: builder.mutation<Record<string, unknown>, { message: string; predicted_assistants: string[]; corrected_assistant: string; note?: string }>({
      query: (body) => ({ url: '/api/v1/router/feedback', method: 'POST', body }),
    }),
    listCustomAssistants: builder.query<CustomAssistantRecord[], void>({
      query: () => ({ url: '/api/v1/assistants/custom' }),
      providesTags: ['CustomAssistants'],
    }),
    createCustomAssistant: builder.mutation<CustomAssistantRecord, { name: string; description: string; system_prompt: string; routing_keywords: string[]; permissions: string[] }>({
      query: (body) => ({ url: '/api/v1/assistants/custom', method: 'POST', body }),
      invalidatesTags: ['CustomAssistants'],
    }),
    toggleCustomAssistant: builder.mutation<CustomAssistantRecord, { id: string; is_active: boolean }>({
      query: ({ id, is_active }) => ({ url: `/api/v1/assistants/custom/${id}`, method: 'PATCH', body: { is_active } }),
      invalidatesTags: ['CustomAssistants'],
    }),
    listPlugins: builder.query<PluginRecord[], void>({
      query: () => ({ url: '/api/v1/plugins' }),
      providesTags: ['Plugins'],
    }),
    createPlugin: builder.mutation<PluginRecord, { name: string; description: string; kind: string; permissions: string[] }>({
      query: (body) => ({ url: '/api/v1/plugins', method: 'POST', body }),
      invalidatesTags: ['Plugins'],
    }),
    togglePlugin: builder.mutation<PluginRecord, { id: string; is_enabled: boolean }>({
      query: ({ id, is_enabled }) => ({ url: `/api/v1/plugins/${id}`, method: 'PATCH', body: { is_enabled } }),
      invalidatesTags: ['Plugins'],
    }),
    listWorkflows: builder.query<WorkflowRecord[], void>({
      query: () => ({ url: '/api/v1/workflows' }),
      providesTags: ['Workflows'],
    }),
    createWorkflow: builder.mutation<WorkflowRecord, { name: string; description?: string; definition: WorkflowDefinition }>({
      query: (body) => ({ url: '/api/v1/workflows', method: 'POST', body }),
      invalidatesTags: ['Workflows'],
    }),
    updateWorkflow: builder.mutation<WorkflowRecord, { id: string; definition: WorkflowDefinition; summary: string }>({
      query: ({ id, ...body }) => ({ url: `/api/v1/workflows/${id}`, method: 'PUT', body }),
      invalidatesTags: ['Workflows'],
    }),
    validateWorkflow: builder.mutation<{ valid: boolean; errors: Array<{ step_id: string; message: string }> }, { id: string; definition: WorkflowDefinition }>({
      query: ({ id, definition }) => ({ url: `/api/v1/workflows/${id}/validate`, method: 'POST', body: definition }),
    }),
    listWorkflowVersions: builder.query<WorkflowVersionRecord[], string>({
      query: (id) => ({ url: `/api/v1/workflows/${id}/versions` }),
      providesTags: ['Workflows'],
    }),
    compareWorkflowVersions: builder.query<Record<string, unknown>, { id: string; left: number; right: number }>({
      query: ({ id, left, right }) => ({ url: `/api/v1/workflows/${id}/versions/compare?left=${left}&right=${right}` }),
    }),
    restoreWorkflowVersion: builder.mutation<WorkflowRecord, { id: string; version: number }>({
      query: ({ id, version }) => ({ url: `/api/v1/workflows/${id}/versions/${version}/restore`, method: 'POST' }),
      invalidatesTags: ['Workflows'],
    }),
    simulateWorkflow: builder.mutation<WorkflowBuilderRunRecord, string>({
      query: (id) => ({ url: `/api/v1/workflows/${id}/simulate`, method: 'POST', body: { input: {} } }),
      invalidatesTags: ['Workflows'],
    }),
    runWorkflow: builder.mutation<WorkflowBuilderRunRecord, string>({
      query: (id) => ({ url: `/api/v1/workflows/${id}/run`, method: 'POST', body: { input: {} } }),
      invalidatesTags: ['Workflows', 'Tasks', 'Notes'],
    }),
    listWorkflowRuns: builder.query<WorkflowBuilderRunRecord[], string>({
      query: (id) => ({ url: `/api/v1/workflows/${id}/runs` }),
      providesTags: ['Workflows'],
    }),
    listWorkflowTriggers: builder.query<WorkflowTriggerRecord[], string>({
      query: (id) => ({ url: `/api/v1/workflows/${id}/triggers` }),
      providesTags: ['Workflows'],
    }),
    createWorkflowTrigger: builder.mutation<WorkflowTriggerRecord, { id: string; trigger_type: string; config?: Record<string, unknown> }>({
      query: ({ id, ...body }) => ({ url: `/api/v1/workflows/${id}/triggers`, method: 'POST', body }),
      invalidatesTags: ['Workflows'],
    }),

    // M10: Monitoring, Forecast, Quality & Crash Reports
    lookupMonitoringRun: builder.query<MonitoringRunDetail, string>({
      query: (runId) => ({ url: `/api/v1/monitoring/runs/${encodeURIComponent(runId)}` }),
    }),
    getUsageReport: builder.query<UsageReportResponse, number | undefined>({
      query: (days = 30) => ({ url: `/api/v1/monitoring/usage/report?days=${days}` }),
      providesTags: ['Monitoring'],
    }),
    simulateBudget: builder.query<BudgetSimulationResponse, { budget_usd: number; days?: number }>({
      query: ({ budget_usd, days = 30 }) => ({ url: `/api/v1/monitoring/usage/budget-simulation?budget_usd=${budget_usd}&days=${days}` }),
    }),
    getQualitySummary: builder.query<QualitySummaryItem[], void>({
      query: () => ({ url: '/api/v1/monitoring/quality/summary' }),
      providesTags: ['Monitoring'],
    }),
    recordQualityResult: builder.mutation<Record<string, unknown>, { request_type: string; prompt_version: string; score: number }>({
      query: (body) => ({ url: '/api/v1/monitoring/quality/results', method: 'POST', body }),
      invalidatesTags: ['Monitoring'],
    }),
    comparePrompts: builder.query<PromptComparisonResponse, { request_type: string; left: string; right: string }>({
      query: ({ request_type, left, right }) => ({
        url: `/api/v1/monitoring/quality/compare?request_type=${encodeURIComponent(request_type)}&left=${encodeURIComponent(left)}&right=${encodeURIComponent(right)}`,
      }),
    }),
    getCrashReportSettings: builder.query<{ enabled: boolean; default: boolean }, void>({
      query: () => ({ url: '/api/v1/monitoring/crash-reports/settings' }),
      providesTags: ['Monitoring'],
    }),
    setCrashReportSettings: builder.mutation<{ enabled: boolean; default: boolean }, boolean>({
      query: (enabled) => ({ url: '/api/v1/monitoring/crash-reports/settings', method: 'PUT', body: { enabled } }),
      invalidatesTags: ['Monitoring'],
    }),
    getCrashReportPreview: builder.query<Record<string, unknown>, void>({
      query: () => ({ url: '/api/v1/monitoring/crash-reports/preview' }),
      providesTags: ['Monitoring'],
    }),
  }),
});

export const {
  useLazyGetHealthQuery,
  useGetSystemInfoQuery,
  useGetSystemSettingsQuery,
  usePatchSystemSettingsMutation,
  useGetUsageSummaryQuery,
  useGetSafetyModeQuery,
  useListTasksQuery,
  useCreateTaskMutation,
  useUpdateTaskMutation,
  useDeleteTaskMutation,
  useRestoreTaskMutation,
  useListNotesQuery,
  useCreateNoteMutation,
  useUpdateNoteMutation,
  useDeleteNoteMutation,
  useRestoreNoteMutation,
  useGetNoteHistoryQuery,
  useRestoreNoteVersionMutation,
  useListEventsQuery,
  useCreateEventMutation,
  useUpdateEventMutation,
  useDeleteEventMutation,
  useParseDatePhraseMutation,
  useListWorkspacesQuery,
  useAddWorkspaceMutation,
  useRemoveWorkspaceMutation,
  useListFilesQuery,
  useLazyReadFileContentQuery,
  useWriteFileContentMutation,
  useDeleteFileEntryMutation,
  useListJobsQuery,
  useCancelJobMutation,
  useListSchedulesQuery,
  useCreateScheduleMutation,
  useUpdateScheduleMutation,
  useGetBriefingQuery,
  useInitUploadMutation,
  useCancelUploadMutation,
  useListLLMProvidersQuery,
  useListLLMModelsQuery,
  useSetDefaultLLMModelMutation,
  useListLLMUsageQuery,
  useIndexRagFolderMutation,
  useEnqueueRagIndexJobMutation,
  useAskRagMutation,
  useGetRagQualityQuery,
  useSaveRagQualityMutation,
  useRunRagQualityMutation,
  useListRagQualityRunsQuery,
  useListMeetingsQuery,
  useGetMeetingTrendsQuery,
  useAnalyzeMeetingMutation,
  useResumeMeetingRunMutation,
  useReplayMeetingRunMutation,
  useLazyCompareMeetingRunsQuery,
  useListDraftsQuery,
  useLazyGetDraftQuery,
  useCreateDraftMutation,
  useSearchMemoryQuery,
  useCreateMemoryMutation,
  useUpdateMemoryMutation,
  useForgetMemoryMutation,
  useLazyExplainMemoryQuery,
  useSetSafetyModeMutation,
  useListSafetyRulesQuery,
  useCreateSafetyRuleMutation,
  useDeleteSafetyRuleMutation,
  useCheckSafetyRuleMutation,
  useListApprovalsQuery,
  useDecideApprovalMutation,
  useGetSafetyAuditQuery,
  useGetSafetyAlertsQuery,
  useListRedactionsQuery,
  useScanRedactionsMutation,
  useRevealRedactionMutation,
  useExportDataMutation,
  useEraseDataMutation,
  useDispatchRouterMutation,
  useSubmitRouterFeedbackMutation,
  useListCustomAssistantsQuery,
  useCreateCustomAssistantMutation,
  useToggleCustomAssistantMutation,
  useListPluginsQuery,
  useCreatePluginMutation,
  useTogglePluginMutation,
  useListWorkflowsQuery,
  useCreateWorkflowMutation,
  useUpdateWorkflowMutation,
  useValidateWorkflowMutation,
  useListWorkflowVersionsQuery,
  useLazyCompareWorkflowVersionsQuery,
  useRestoreWorkflowVersionMutation,
  useSimulateWorkflowMutation,
  useRunWorkflowMutation,
  useListWorkflowRunsQuery,
  useListWorkflowTriggersQuery,
  useCreateWorkflowTriggerMutation,
  useLazyLookupMonitoringRunQuery,
  useGetUsageReportQuery,
  useSimulateBudgetQuery,
  useGetQualitySummaryQuery,
  useRecordQualityResultMutation,
  useLazyComparePromptsQuery,
  useGetCrashReportSettingsQuery,
  useSetCrashReportSettingsMutation,
  useGetCrashReportPreviewQuery,
} = lumiApi;
