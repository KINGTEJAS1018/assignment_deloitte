import { createSlice, type PayloadAction } from '@reduxjs/toolkit';
import type { ConnectionState, ThemeMode } from '../api/types';

const KEY_BASE_URL = 'lumi_backend_url';
const KEY_TOKEN = 'lumi_api_token';
const KEY_THEME = 'lumi_theme';

function safeSessionGet(key: string, fallback = ''): string {
  try {
    return window.sessionStorage.getItem(key) ?? fallback;
  } catch {
    return fallback;
  }
}

export interface ConnectionSliceState {
  baseUrl: string;
  token: string;
  status: ConnectionState;
  lastError: string | null;
  lastConnectedAt: string | null;
  llmKeyMissing: boolean;
  dryRunActive: boolean;
  staleBanner: boolean;
  theme: ThemeMode;
}

const initialState: ConnectionSliceState = {
  baseUrl: safeSessionGet(KEY_BASE_URL, 'http://127.0.0.1:8000'),
  token: safeSessionGet(KEY_TOKEN, ''),
  status: 'disconnected',
  lastError: null,
  lastConnectedAt: null,
  llmKeyMissing: false,
  dryRunActive: false,
  staleBanner: false,
  theme: (safeSessionGet(KEY_THEME, 'light') as ThemeMode) || 'light',
};

const connectionSlice = createSlice({
  name: 'connection',
  initialState,
  reducers: {
    setCredentials(state, action: PayloadAction<{ baseUrl: string; token: string }>) {
      state.baseUrl = action.payload.baseUrl.trim().replace(/\/+$/, '');
      state.token = action.payload.token;
      try {
        window.sessionStorage.setItem(KEY_BASE_URL, state.baseUrl);
        window.sessionStorage.setItem(KEY_TOKEN, state.token);
      } catch {
        // Ignore storage errors in restricted contexts
      }
    },
    forgetToken(state) {
      state.token = '';
      state.status = 'disconnected';
      state.lastError = null;
      try {
        window.sessionStorage.removeItem(KEY_TOKEN);
      } catch {
        // Ignore storage errors
      }
    },
    setConnectionStatus(
      state,
      action: PayloadAction<{ status: ConnectionState; error?: string | null }>
    ) {
      state.status = action.payload.status;
      state.lastError = action.payload.error ?? null;
      if (action.payload.status === 'connected') {
        state.lastConnectedAt = new Date().toISOString();
        state.lastError = null;
      }
    },
    setBanners(
      state,
      action: PayloadAction<{ llmKeyMissing?: boolean; dryRunActive?: boolean; staleBanner?: boolean }>
    ) {
      if (action.payload.llmKeyMissing !== undefined) state.llmKeyMissing = action.payload.llmKeyMissing;
      if (action.payload.dryRunActive !== undefined) state.dryRunActive = action.payload.dryRunActive;
      if (action.payload.staleBanner !== undefined) state.staleBanner = action.payload.staleBanner;
    },
    setTheme(state, action: PayloadAction<ThemeMode>) {
      state.theme = action.payload;
      try {
        window.sessionStorage.setItem(KEY_THEME, action.payload);
      } catch {
        // Ignore storage errors
      }
    },
  },
});

export const {
  setCredentials,
  forgetToken,
  setConnectionStatus,
  setBanners,
  setTheme,
} = connectionSlice.actions;

export default connectionSlice.reducer;
