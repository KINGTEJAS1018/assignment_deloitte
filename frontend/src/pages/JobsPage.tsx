import { useRef, useState } from 'react';
import {
  useCancelJobMutation,
  useCreateScheduleMutation,
  useGetBriefingQuery,
  useInitUploadMutation,
  useListJobsQuery,
  useListSchedulesQuery,
  useUpdateScheduleMutation,
} from '../api/lumiApi';
import type { FriendlyApiError } from '../api/types';
import { Badge, Button, Input, Select } from '../components/atoms';
import { FilterChips, ListStateView } from '../components/molecules';
import { useAppSelector } from '../store';
import { getUserTimeZone } from '../utils/dateTime';

export function JobsPage() {
  const conn = useAppSelector((s) => s.connection);
  const [statusFilter, setStatusFilter] = useState<string>('');
  const { data: allJobs = [] } = useListJobsQuery(undefined);
  const { data: jobs = [], isLoading, isError, error, refetch } = useListJobsQuery(statusFilter || undefined);
  const [cancelJob] = useCancelJobMutation();
  const { data: schedules = [] } = useListSchedulesQuery();
  const [createSchedule] = useCreateScheduleMutation();
  const [updateSchedule] = useUpdateScheduleMutation();
  const { data: briefing } = useGetBriefingQuery();
  const [initUpload] = useInitUploadMutation();

  // Schedule form state
  const [schedName, setSchedName] = useState('');
  const [schedFreq, setSchedFreq] = useState<'once' | 'daily' | 'weekly' | 'monthly'>('daily');
  const [missedPolicy, setMissedPolicy] = useState<'run_late' | 'drop' | 'merge'>('run_late');
  const [editingSchedId, setEditingSchedId] = useState<string | null>(null);

  // Chunked upload state (pause/resume/cancel)
  const [uploadName, setUploadName] = useState('');
  const [uploadProgress, setUploadProgress] = useState(0);
  const [uploadState, setUploadState] = useState<'idle' | 'uploading' | 'paused' | 'done' | 'cancelled' | 'error'>('idle');
  const [uploadError, setUploadError] = useState<string | null>(null);
  const pausedRef = useRef(false);
  const cancelledRef = useRef(false);
  const fileRef = useRef<File | null>(null);
  const uploadIdRef = useRef<string | null>(null);
  const offsetRef = useRef<number>(0);

  const runningCount = allJobs.filter((j) => j.status === 'running').length;
  const waitingCount = allJobs.filter((j) => j.status === 'pending' || j.status === 'waiting').length;
  const failedCount = allJobs.filter((j) => j.status === 'failed' || j.status === 'dead_letter').length;
  const doneCount = allJobs.filter((j) => j.status === 'completed' || j.status === 'finished').length;
  const apiErr = error as FriendlyApiError | undefined;

  async function pumpUpload() {
    const file = fileRef.current;
    const uploadId = uploadIdRef.current;
    if (!file || !uploadId) return;
    const chunkSize = 64 * 1024;
    setUploadState('uploading');

    try {
      while (offsetRef.current < file.size) {
        if (cancelledRef.current) {
          await fetch(`${conn.baseUrl}/api/v1/uploads/${uploadId}/cancel`, {
            method: 'POST',
            headers: { Authorization: `Bearer ${conn.token}` },
          });
          setUploadState('cancelled');
          return;
        }
        if (pausedRef.current) {
          setUploadState('paused');
          return;
        }
        const slice = file.slice(offsetRef.current, offsetRef.current + chunkSize);
        const res = await fetch(
          `${conn.baseUrl}/api/v1/uploads/${uploadId}/chunk?offset=${offsetRef.current}`,
          {
            method: 'PUT',
            headers: { Authorization: `Bearer ${conn.token}` },
            body: slice,
          }
        );
        if (!res.ok) throw new Error(`Chunk failed (${res.status})`);
        offsetRef.current += slice.size;
        setUploadProgress(Math.round((offsetRef.current / Math.max(1, file.size)) * 100));
      }
      const fin = await fetch(`${conn.baseUrl}/api/v1/uploads/${uploadId}/finalize`, {
        method: 'POST',
        headers: { Authorization: `Bearer ${conn.token}` },
      });
      if (!fin.ok) throw new Error(`Finalize failed (${fin.status})`);
      setUploadState('done');
    } catch (err) {
      setUploadState('error');
      setUploadError(err instanceof Error ? err.message : 'Upload failed.');
    }
  }

  async function startUpload(file: File) {
    setUploadError(null);
    setUploadName(file.name);
    setUploadProgress(0);
    pausedRef.current = false;
    cancelledRef.current = false;
    offsetRef.current = 0;
    fileRef.current = file;
    try {
      const session = await initUpload({
        filename: file.name,
        total_bytes: file.size,
        target_rel_path: `uploads/${file.name}`,
        declared_content_type: file.type || 'application/octet-stream',
      }).unwrap();
      uploadIdRef.current = session.id;
      await pumpUpload();
    } catch {
      setUploadState('error');
      setUploadError('Could not start upload. File type may be blocked or backend unreachable.');
    }
  }

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 16 }}>
      <div style={{ display: 'grid', gridTemplateColumns: 'repeat(4, minmax(0, 1fr))', gap: 12 }}>
        {[
          { label: 'Running', value: runningCount },
          { label: 'Waiting', value: waitingCount },
          { label: 'Failed / Dead', value: failedCount },
          { label: 'Finished', value: doneCount },
        ].map((stat) => (
          <div key={stat.label} className="lumi-card" style={{ padding: '12px 16px' }}>
            <div style={{ fontSize: 12, color: 'var(--text-3)' }}>{stat.label}</div>
            <div style={{ fontSize: 22, fontWeight: 700 }}>{stat.value}</div>
          </div>
        ))}
      </div>

      <section className="lumi-card" style={{ padding: '16px 18px' }}>
        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 12, flexWrap: 'wrap', gap: 10 }}>
          <h2 style={{ margin: 0, fontSize: 16 }}>Background jobs</h2>
          <FilterChips
            options={[
              { value: '', label: 'All' },
              { value: 'running', label: 'Running' },
              { value: 'pending', label: 'Waiting' },
              { value: 'failed', label: 'Failed' },
              { value: 'dead_letter', label: 'Dead list' },
              { value: 'completed', label: 'Finished' },
            ]}
            activeValue={statusFilter}
            onChange={setStatusFilter}
          />
        </div>

        {isLoading ? (
          <ListStateView kind="loading" />
        ) : isError ? (
          <ListStateView kind={apiErr?.kind === 'unreachable' ? 'offline' : 'error'} actionLabel="Try again" onAction={() => refetch()} />
        ) : jobs.length === 0 ? (
          <ListStateView kind="empty" title="No jobs in this view" description="Background work will appear here automatically." />
        ) : (
          <table style={{ width: '100%', borderCollapse: 'collapse' }}>
            <thead>
              <tr style={{ textAlign: 'left', fontSize: 11, textTransform: 'uppercase', color: 'var(--text-3)' }}>
                <th style={{ padding: '6px 8px', borderBottom: '1px solid var(--border)' }}>Job</th>
                <th style={{ padding: '6px 8px', borderBottom: '1px solid var(--border)' }}>Priority</th>
                <th style={{ padding: '6px 8px', borderBottom: '1px solid var(--border)' }}>Status</th>
                <th style={{ padding: '6px 8px', borderBottom: '1px solid var(--border)' }}>Tries</th>
                <th style={{ padding: '6px 8px', borderBottom: '1px solid var(--border)' }}>Action</th>
              </tr>
            </thead>
            <tbody>
              {jobs.map((job) => (
                <tr key={job.id}>
                  <td style={{ padding: '8px', borderBottom: '1px solid var(--border)' }}>
                    <strong>{job.job_type}</strong>
                    {job.last_error && (
                      <div style={{ fontSize: 11.5, color: 'var(--err-text)' }}>{job.last_error}</div>
                    )}
                  </td>
                  <td style={{ padding: '8px', borderBottom: '1px solid var(--border)' }}>P{job.priority}</td>
                  <td style={{ padding: '8px', borderBottom: '1px solid var(--border)' }}>
                    <Badge tone={job.status === 'completed' ? 'ok' : job.status === 'failed' || job.status === 'dead_letter' ? 'err' : 'neutral'}>
                      {job.status} ({job.progress_pct}%)
                    </Badge>
                  </td>
                  <td style={{ padding: '8px', borderBottom: '1px solid var(--border)', fontSize: 12.5 }}>
                    {job.attempts} / {job.max_attempts}
                  </td>
                  <td style={{ padding: '8px', borderBottom: '1px solid var(--border)' }}>
                    {(job.status === 'pending' || job.status === 'running') && (
                      <Button size="sm" onClick={() => cancelJob(job.id)}>Cancel</Button>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </section>

      <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 16 }}>
        <section className="lumi-card" style={{ padding: '16px 18px', display: 'flex', flexDirection: 'column', gap: 10 }}>
          <h2 style={{ margin: 0, fontSize: 16 }}>Reminders & daily briefing</h2>
          {briefing && (
            <div style={{ padding: '10px 12px', borderRadius: 6, background: 'var(--primary-soft)', fontSize: 12.5 }}>
              <strong>Daily briefing</strong> · {briefing.open_tasks} open tasks · {briefing.total_notes} notes · {briefing.upcoming_events} events
              {briefing.cached ? ' (cached)' : ''}
            </div>
          )}
          <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
            <Input value={schedName} onChange={(e) => setSchedName(e.target.value)} placeholder="Reminder name…" style={{ flex: 1 }} />
            <Select value={schedFreq} onChange={(e) => setSchedFreq(e.target.value as typeof schedFreq)}>
              <option value="once">Once</option>
              <option value="daily">Daily</option>
              <option value="weekly">Weekly</option>
            </Select>
            <Select value={missedPolicy} onChange={(e) => setMissedPolicy(e.target.value as typeof missedPolicy)}>
              <option value="run_late">Run late if missed</option>
              <option value="merge">Merge if missed</option>
              <option value="drop">Drop if missed</option>
            </Select>
            <Button
              size="sm"
              variant="primary"
              onClick={async () => {
                if (!schedName.trim()) return;
                if (editingSchedId) {
                  await updateSchedule({
                    id: editingSchedId,
                    name: schedName.trim(),
                    freq: schedFreq,
                    missed_policy: missedPolicy,
                  });
                  setEditingSchedId(null);
                } else {
                  await createSchedule({
                    name: schedName.trim(),
                    job_type: 'daily_briefing',
                    timezone: getUserTimeZone(),
                    freq: schedFreq,
                    interval: 1,
                    missed_policy: missedPolicy,
                    next_run_at: new Date(Date.now() + 60 * 60 * 1000).toISOString(),
                  });
                }
                setSchedName('');
              }}
            >
              {editingSchedId ? 'Save' : '+ Add'}
            </Button>
            {editingSchedId && (
              <Button size="sm" onClick={() => { setEditingSchedId(null); setSchedName(''); }}>
                Cancel
              </Button>
            )}
          </div>
          {schedules.map((s) => (
            <div key={s.id} style={{ padding: '8px 10px', border: '1px solid var(--border)', borderRadius: 6, display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 8, fontSize: 12.5 }}>
              <div>
                <span><strong>{s.name}</strong> ({s.freq}){!s.is_active ? ' · paused' : ''}</span>
                <div style={{ fontSize: 11, color: 'var(--text-3)' }}>
                  Next: {new Date(s.next_run_at).toLocaleString()}
                  {s.last_run_at ? ` · Last: ${new Date(s.last_run_at).toLocaleString()}` : ''}
                </div>
              </div>
              <div style={{ display: 'flex', alignItems: 'center', gap: 6 }}>
                <Badge tone="neutral">{s.missed_policy}</Badge>
                <Button
                  size="sm"
                  onClick={() => {
                    setEditingSchedId(s.id);
                    setSchedName(s.name);
                    setSchedFreq(s.freq);
                    setMissedPolicy(s.missed_policy);
                  }}
                >
                  Edit
                </Button>
                <Button
                  size="sm"
                  onClick={() => updateSchedule({ id: s.id, is_active: !s.is_active })}
                >
                  {s.is_active ? 'Pause' : 'Resume'}
                </Button>
              </div>
            </div>
          ))}
        </section>

        <section className="lumi-card" style={{ padding: '16px 18px', display: 'flex', flexDirection: 'column', gap: 10 }}>
          <h2 style={{ margin: 0, fontSize: 16 }}>Uploads & imports</h2>
          <input
            type="file"
            onChange={(e) => {
              const f = e.target.files?.[0];
              if (f) startUpload(f);
            }}
          />
          {uploadState !== 'idle' && (
            <div style={{ padding: 10, border: '1px solid var(--border)', borderRadius: 6, display: 'flex', flexDirection: 'column', gap: 8 }}>
              <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: 12.5 }}>
                <strong>{uploadName}</strong>
                <span>{uploadProgress}% · {uploadState}</span>
              </div>
              <div style={{ height: 8, background: 'var(--bg-sunken)', borderRadius: 99, overflow: 'hidden' }}>
                <div style={{ width: `${uploadProgress}%`, height: '100%', background: 'var(--primary)' }} />
              </div>
              <div style={{ display: 'flex', gap: 8 }}>
                {uploadState === 'uploading' && (
                  <Button size="sm" onClick={() => { pausedRef.current = true; }}>Pause</Button>
                )}
                {uploadState === 'paused' && (
                  <Button size="sm" variant="primary" onClick={() => { pausedRef.current = false; pumpUpload(); }}>Resume</Button>
                )}
                {(uploadState === 'uploading' || uploadState === 'paused') && (
                  <Button size="sm" onClick={() => { cancelledRef.current = true; pausedRef.current = false; if (uploadState === 'paused') pumpUpload(); }}>Cancel</Button>
                )}
              </div>
              {uploadError && <span style={{ fontSize: 12, color: 'var(--err-text)' }}>{uploadError}</span>}
            </div>
          )}
        </section>
      </div>
    </div>
  );
}
