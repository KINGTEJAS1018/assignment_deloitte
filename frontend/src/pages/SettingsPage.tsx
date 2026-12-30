import { useEffect, useState } from 'react';
import {
  useGetSystemInfoQuery,
  useGetSystemSettingsQuery,
  useLazyGetHealthQuery,
  usePatchSystemSettingsMutation,
} from '../api/lumiApi';
import type { FriendlyApiError } from '../api/types';
import { Button } from '../components/atoms';
import { SettingsSidebar, SettingsTable } from '../components/organisms';
import { useAppDispatch, useAppSelector } from '../store';
import { setTheme } from '../store/connectionSlice';

const SETTING_LIMITS: Record<string, { min: number; max: number }> = {
  rate_limit_per_minute: { min: 1, max: 100000 },
  max_request_bytes: { min: 512, max: 50000000 },
  max_concurrent_jobs: { min: 1, max: 64 },
  max_upload_bytes: { min: 1024, max: 500000000 },
};

export function SettingsPage() {
  const dispatch = useAppDispatch();
  const conn = useAppSelector((s) => s.connection);
  const { data: settings, isLoading, isError, refetch } = useGetSystemSettingsQuery();
  const { data: info } = useGetSystemInfoQuery();
  const [patchSettings, { isLoading: isSaving }] = usePatchSystemSettingsMutation();
  const [triggerHealth, { isFetching: testingConn }] = useLazyGetHealthQuery();

  const [draft, setDraft] = useState<Record<string, string>>({});
  const [fieldErrors, setFieldErrors] = useState<Record<string, string>>({});
  const [saveMessage, setSaveMessage] = useState<string | null>(null);
  const [testResult, setTestResult] = useState<string | null>(null);

  useEffect(() => {
    if (!settings) return;
    const next: Record<string, string> = {};
    for (const [k, v] of Object.entries(settings.values)) {
      next[k] = Array.isArray(v) ? v.join(', ') : String(v);
    }
    setDraft(next);
    setFieldErrors({});
  }, [settings]);

  async function handleSave() {
    if (!settings) return;
    const errors: Record<string, string> = {};
    const payload: Record<string, string | number | boolean> = {};

    for (const key of settings.editable) {
      const raw = (draft[key] ?? '').trim();
      const original = settings.values[key];
      if (raw === String(original)) continue;

      if (typeof original === 'number') {
        const num = Number(raw);
        const limits = SETTING_LIMITS[key];
        if (!raw || !Number.isInteger(num) || num <= 0) {
          errors[key] = 'Enter a whole positive number.';
          continue;
        }
        if (limits && (num < limits.min || num > limits.max)) {
          errors[key] = `Enter a whole number between ${limits.min} and ${limits.max}.`;
          continue;
        }
        payload[key] = num;
      } else if (typeof original === 'boolean') {
        payload[key] = raw === 'true';
      } else {
        payload[key] = raw;
      }
    }

    if (Object.keys(errors).length > 0) {
      setFieldErrors(errors);
      return;
    }

    setFieldErrors({});
    if (Object.keys(payload).length === 0) {
      setSaveMessage('No changes to save.');
      return;
    }

    try {
      await patchSettings(payload).unwrap();
      setSaveMessage('Changes saved for this running backend session.');
    } catch (err) {
      const f = err as FriendlyApiError;
      setSaveMessage(f?.message || 'Could not save changes. Check the values and try again.');
    }
  }

  function handleDiscard() {
    if (!settings) return;
    const reset: Record<string, string> = {};
    for (const [k, v] of Object.entries(settings.values)) {
      reset[k] = Array.isArray(v) ? v.join(', ') : String(v);
    }
    setDraft(reset);
    setFieldErrors({});
    setSaveMessage(null);
  }

  async function handleTestConnection() {
    setTestResult(null);
    const res = await triggerHealth();
    setTestResult(res.data ? 'Backend responded OK.' : 'Could not reach backend.');
  }

  if (isLoading) {
    return <div className="lumi-card" style={{ padding: 20 }}>Loading runtime settings…</div>;
  }

  if (isError || !settings) {
    return (
      <div className="lumi-card" style={{ padding: 20 }}>
        <p style={{ marginTop: 0 }}>Could not load settings from the backend.</p>
        <Button variant="primary" onClick={() => refetch()}>
          Try again
        </Button>
      </div>
    );
  }

  return (
    <div
      style={{
        display: 'grid',
        gridTemplateColumns: 'minmax(0, 1fr) 270px',
        gap: 18,
        alignItems: 'start',
      }}
    >
      <SettingsTable
        settings={settings}
        draft={draft}
        fieldErrors={fieldErrors}
        saveMessage={saveMessage}
        isSaving={isSaving}
        onChange={(key, value) => {
          setDraft((prev) => ({ ...prev, [key]: value }));
          setFieldErrors((prev) => ({ ...prev, [key]: '' }));
        }}
        onDiscard={handleDiscard}
        onSave={handleSave}
      />
      <SettingsSidebar
        baseUrl={conn.baseUrl}
        alembicRevision={info?.alembic_revision}
        testingConn={testingConn}
        testResult={testResult}
        theme={conn.theme}
        onTestConnection={handleTestConnection}
        onThemeChange={(mode) => dispatch(setTheme(mode))}
      />
    </div>
  );
}
