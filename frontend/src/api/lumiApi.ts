import { createApi, type BaseQueryFn } from '@reduxjs/toolkit/query/react';
import type {
  FriendlyApiError,
  HealthResponse,
  SystemInfoResponse,
  SystemSettingsResponse,
  UsageSummaryResponse,
} from './types';
import { assertSameBackendOrigin } from './urlGuard';
import { setConnectionStatus } from '../store/connectionSlice';

export interface LumiQueryArgs {
  url: string;
  method?: 'GET' | 'POST' | 'PUT' | 'PATCH' | 'DELETE';
  body?: unknown;
  timeoutMs?: number;
  skipAuth?: boolean;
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

  const headers: Record<string, string> = {};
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
  tagTypes: ['Settings', 'SystemInfo', 'Usage'],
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
} = lumiApi;
