import { useState } from 'react';
import {
  useAnalyzeMeetingMutation,
  useCreateDraftMutation,
  useGetMeetingTrendsQuery,
  useLazyCompareMeetingRunsQuery,
  useLazyGetDraftQuery,
  useListDraftsQuery,
  useListMeetingsQuery,
  useReplayMeetingRunMutation,
  useResumeMeetingRunMutation,
} from '../api/lumiApi';
import type { DraftArtifactRecord } from '../api/types';
import { Badge, Button, Input, Select, Textarea } from '../components/atoms';
import { AlertBox, FilterChips, ListStateView } from '../components/molecules';

export function RunsPage() {
  const [tab, setTab] = useState<'meetings' | 'compare' | 'drafts'>('meetings');
  const [transcript, setTranscript] = useState('');
  const [leftRun, setLeftRun] = useState('');
  const [rightRun, setRightRun] = useState('');
  const [draftKind, setDraftKind] = useState<'presentation' | 'email'>('presentation');
  const [draftBrief, setDraftBrief] = useState('');
  const [selectedDraft, setSelectedDraft] = useState<DraftArtifactRecord | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  const { data: meetings = [], isLoading: loadingMeetings } = useListMeetingsQuery();
  const { data: trends } = useGetMeetingTrendsQuery();
  const [analyzeMeeting, { isLoading: analyzing }] = useAnalyzeMeetingMutation();
  const [resumeRun, { isLoading: resuming }] = useResumeMeetingRunMutation();
  const [replayRun, { isLoading: replaying }] = useReplayMeetingRunMutation();
  const [triggerCompare, { data: comparison }] = useLazyCompareMeetingRunsQuery();
  const { data: drafts = [] } = useListDraftsQuery();
  const [fetchDraft, { isFetching: loadingDraft }] = useLazyGetDraftQuery();
  const [createDraft, { isLoading: creatingDraft }] = useCreateDraftMutation();

  function downloadHtml(draft: DraftArtifactRecord) {
    if (!draft.html) return;
    const blob = new Blob([draft.html], { type: 'text/html;charset=utf-8' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = `${draft.id}.html`;
    a.click();
    URL.revokeObjectURL(url);
  }

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 16 }}>
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: 10 }}>
        <div>
          <h2 style={{ margin: 0, fontSize: 18 }}>Assistants, runs & drafts</h2>
          <span style={{ fontSize: 12.5, color: 'var(--text-2)' }}>
            Inspect meeting notes, resume or replay runs, compare two runs, and preview sandboxed drafts.
          </span>
        </div>
        <FilterChips
          options={[
            { value: 'meetings', label: 'Meeting notes & runs' },
            { value: 'compare', label: 'Compare runs' },
            { value: 'drafts', label: 'Presentations & emails' },
          ]}
          activeValue={tab}
          onChange={(v) => setTab(v as typeof tab)}
        />
      </div>

      {notice && <AlertBox tone="info">{notice}</AlertBox>}

      {tab === 'meetings' && (
        <div style={{ display: 'grid', gridTemplateColumns: 'minmax(0, 1fr) 280px', gap: 16, alignItems: 'start' }}>
          <section className="lumi-card" style={{ padding: '16px 18px', display: 'flex', flexDirection: 'column', gap: 12 }}>
            <h3 style={{ margin: 0, fontSize: 15 }}>Analyze meeting transcript</h3>
            <Textarea
              value={transcript}
              onChange={(e) => setTranscript(e.target.value)}
              placeholder="Paste a meeting transcript (e.g. Alice: Action: Send budget by Friday)…"
              style={{ minHeight: 110 }}
            />
            <div>
              <Button
                variant="primary"
                disabled={analyzing || !transcript.trim()}
                onClick={async () => {
                  setNotice(null);
                  try {
                    await analyzeMeeting({ transcript: transcript.trim() }).unwrap();
                    setTranscript('');
                    setNotice('Meeting analyzed and saved.');
                  } catch {
                    setNotice('Could not analyze transcript. Check backend logs.');
                  }
                }}
              >
                {analyzing ? 'Analyzing…' : 'Analyze transcript'}
              </Button>
            </div>

            <h3 style={{ margin: '8px 0 0', fontSize: 15 }}>Run history</h3>
            {loadingMeetings ? (
              <ListStateView kind="loading" />
            ) : meetings.length === 0 ? (
              <ListStateView kind="empty" title="No meeting runs yet" description="Analyze a transcript above to create your first run." />
            ) : (
              meetings.map((m) => {
                const rid = String(m.run_id ?? m.id ?? m.thread_id ?? '');
                return (
                  <div key={rid} style={{ border: '1px solid var(--border)', borderRadius: 8, padding: 12, display: 'flex', flexDirection: 'column', gap: 6 }}>
                    <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: 8 }}>
                      <strong style={{ fontFamily: 'var(--font-mono)', fontSize: 12 }}>{rid}</strong>
                      <div style={{ display: 'flex', gap: 6, alignItems: 'center' }}>
                        <Badge tone={m.status === 'completed' ? 'ok' : m.status === 'failed' ? 'err' : 'warn'}>
                          {m.status ?? 'unknown'}
                        </Badge>
                        <Button
                          size="sm"
                          disabled={resuming}
                          onClick={async () => {
                            setNotice(null);
                            try {
                              await resumeRun(rid).unwrap();
                              setNotice(`Resumed run ${rid}.`);
                            } catch {
                              setNotice(`Could not resume run ${rid}.`);
                            }
                          }}
                        >
                          {resuming ? 'Resuming…' : 'Resume'}
                        </Button>
                        <Button
                          size="sm"
                          disabled={replaying}
                          onClick={async () => {
                            setNotice(null);
                            try {
                              await replayRun({ runId: rid }).unwrap();
                              setNotice(`Replayed run ${rid} — check Run history and Compare runs.`);
                            } catch {
                              setNotice(`Could not replay run ${rid}.`);
                            }
                          }}
                        >
                          {replaying ? 'Replaying…' : 'Replay'}
                        </Button>
                      </div>
                    </div>
                    {m.result?.summary && <p style={{ margin: 0, fontSize: 13 }}>{m.result.summary}</p>}
                    {(m.result?.speakers ?? []).length > 0 && (
                      <div style={{ fontSize: 12, color: 'var(--text-2)' }}>
                        Speakers: {(m.result?.speakers ?? []).join(', ')}
                      </div>
                    )}
                    {(m.linked_tasks ?? []).length > 0 && (
                      <div style={{ fontSize: 12, color: 'var(--primary-text)' }}>
                        Linked tasks: {(m.linked_tasks ?? []).map((t) => t.title).join(', ')}
                      </div>
                    )}
                  </div>
                );
              })
            )}
          </section>

          <aside className="lumi-card" style={{ padding: '16px 18px', display: 'flex', flexDirection: 'column', gap: 8 }}>
            <h3 style={{ margin: 0, fontSize: 14 }}>Trends across meetings</h3>
            <div style={{ fontSize: 13 }}>
              Original meetings: <strong>{trends?.total_meetings ?? 0}</strong>
            </div>
            {Object.entries(trends?.actions_by_owner ?? {}).map(([owner, count]) => (
              <div key={owner} style={{ fontSize: 12.5, display: 'flex', justifyContent: 'space-between' }}>
                <span>{owner}</span>
                <strong>{count}</strong>
              </div>
            ))}
          </aside>
        </div>
      )}

      {tab === 'compare' && (
        <section className="lumi-card" style={{ padding: '16px 18px', display: 'flex', flexDirection: 'column', gap: 12 }}>
          <h3 style={{ margin: 0, fontSize: 15 }}>Compare two runs side by side</h3>
          <div style={{ display: 'flex', gap: 10, flexWrap: 'wrap', alignItems: 'center' }}>
            <Select value={leftRun} onChange={(e) => setLeftRun(e.target.value)}>
              <option value="">Select left run…</option>
              {meetings.map((m) => {
                const rid = String(m.run_id ?? m.id ?? m.thread_id ?? '');
                return <option key={rid} value={rid}>{rid}</option>;
              })}
            </Select>
            <span>vs</span>
            <Select value={rightRun} onChange={(e) => setRightRun(e.target.value)}>
              <option value="">Select right run…</option>
              {meetings.map((m) => {
                const rid = String(m.run_id ?? m.id ?? m.thread_id ?? '');
                return <option key={rid} value={rid}>{rid}</option>;
              })}
            </Select>
            <Button
              variant="primary"
              disabled={!leftRun || !rightRun}
              onClick={() => triggerCompare({ left: leftRun, right: rightRun })}
            >
              Compare
            </Button>
          </div>
          {comparison && (
            <pre style={{ margin: 0, padding: 12, borderRadius: 8, background: 'var(--bg-sunken)', fontSize: 12, overflowX: 'auto' }}>
              {JSON.stringify(comparison, null, 2)}
            </pre>
          )}
        </section>
      )}

      {tab === 'drafts' && (
        <div style={{ display: 'grid', gridTemplateColumns: '340px minmax(0, 1fr)', gap: 16, alignItems: 'start' }}>
          <section className="lumi-card" style={{ padding: '16px 18px', display: 'flex', flexDirection: 'column', gap: 10 }}>
            <h3 style={{ margin: 0, fontSize: 15 }}>Generate draft</h3>
            <Select value={draftKind} onChange={(e) => setDraftKind(e.target.value as typeof draftKind)}>
              <option value="presentation">Presentation (HTML)</option>
              <option value="email">Email (draft only — never sent)</option>
            </Select>
            <Input
              value={draftBrief}
              onChange={(e) => setDraftBrief(e.target.value)}
              placeholder="Brief for the draft…"
            />
            <Button
              variant="primary"
              disabled={creatingDraft || !draftBrief.trim()}
              onClick={async () => {
                setNotice(null);
                try {
                  const created = await createDraft({ kind: draftKind, brief: draftBrief.trim() }).unwrap();
                  setSelectedDraft(created);
                  setDraftBrief('');
                  setNotice(`Draft created (${created.id}).`);
                } catch (err) {
                  const msg =
                    err && typeof err === 'object' && 'message' in err && typeof err.message === 'string'
                      ? err.message
                      : 'Could not create draft. Check your LLM provider/API key and backend logs.';
                  setNotice(msg);
                }
              }}
            >
              {creatingDraft ? 'Generating…' : 'Create draft'}
            </Button>
            {drafts.map((d) => (
              <button
                key={d.id}
                type="button"
                onClick={async () => {
                  setNotice(null);
                  setSelectedDraft(d);
                  try {
                    const full = await fetchDraft(d.id).unwrap();
                    setSelectedDraft(full);
                  } catch {
                    setNotice(`Could not load full preview for draft ${d.id}.`);
                  }
                }}
                style={{
                  textAlign: 'left',
                  padding: '8px 10px',
                  borderRadius: 6,
                  border: '1px solid var(--border)',
                  background: selectedDraft?.id === d.id ? 'var(--primary-soft)' : 'var(--bg-surface)',
                  cursor: 'pointer',
                  fontSize: 12.5,
                }}
              >
                <strong>
                  {d.kind === 'email'
                    ? `✉ ${d.subject ?? d.structure?.subject ?? d.title ?? 'Email draft'}`
                    : `📊 ${d.title ?? d.structure?.title ?? 'Presentation'}`}
                </strong>
              </button>
            ))}
          </section>

          <section className="lumi-card" style={{ padding: '16px 18px', display: 'flex', flexDirection: 'column', gap: 10 }}>
            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
              <h3 style={{ margin: 0, fontSize: 15 }}>
                Sandboxed preview {selectedDraft?.kind === 'email' ? '(draft only — nothing is sent)' : ''}
              </h3>
              {selectedDraft && (
                <div style={{ display: 'flex', gap: 8 }}>
                  {selectedDraft.kind === 'email' && (
                    <Button
                      size="sm"
                      disabled={!selectedDraft.body && !selectedDraft.structure?.body}
                      onClick={() => {
                        const subj = selectedDraft.subject ?? selectedDraft.structure?.subject ?? selectedDraft.title ?? '';
                        const body = selectedDraft.body ?? selectedDraft.structure?.body ?? '';
                        const text = `${subj}\n\n${body}`.trim();
                        navigator.clipboard?.writeText(text);
                        setNotice('Email draft copied to clipboard.');
                      }}
                    >
                      Copy draft
                    </Button>
                  )}
                  <Button size="sm" disabled={!selectedDraft.html} onClick={() => downloadHtml(selectedDraft)}>
                    Download HTML
                  </Button>
                </div>
              )}
            </div>
            {selectedDraft ? (
              selectedDraft.html ? (
                <iframe
                  title="Sandboxed draft preview"
                  sandbox=""
                  srcDoc={selectedDraft.html}
                  style={{ width: '100%', height: 420, border: '1px solid var(--border)', borderRadius: 8, background: '#fff' }}
                />
              ) : (
                <ListStateView
                  kind={loadingDraft ? 'loading' : 'empty'}
                  title={loadingDraft ? 'Loading draft preview…' : 'Draft HTML unavailable'}
                  description="Select the draft again to retry loading its HTML."
                />
              )
            ) : (
              <ListStateView kind="empty" title="Select or create a draft" description="Generated HTML renders inside a strict sandbox frame." />
            )}
          </section>
        </div>
      )}
    </div>
  );
}
