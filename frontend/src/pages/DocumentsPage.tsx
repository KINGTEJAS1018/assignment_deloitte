import { useState, type ReactNode } from 'react';
import {
  useAskRagMutation,
  useEnqueueRagIndexJobMutation,
  useGetRagQualityQuery,
  useIndexRagFolderMutation,
  useListRagQualityRunsQuery,
  useListWorkspacesQuery,
  useRunRagQualityMutation,
  useSaveRagQualityMutation,
} from '../api/lumiApi';
import type { FriendlyApiError, RagAskResponse, RagIndexResponse, RagQualityRun } from '../api/types';
import { Badge, Button, Input, Textarea } from '../components/atoms';
import { AlertBox, FilterChips, ListStateView } from '../components/molecules';

/** Safely highlights matching terms or offset spans inside a passage using React elements (no HTML injection). */
function highlightPassage(text: string, terms: unknown[]): ReactNode {
  const safeText = typeof text === 'string' ? text : String(text ?? '');
  if (!Array.isArray(terms) || terms.length === 0) return safeText;

  // Backend may return character-offset span objects ({start, end}) instead of string terms.
  const spans = terms
    .filter((t): t is { start: number; end: number } =>
      Boolean(t && typeof t === 'object' && typeof (t as { start?: unknown }).start === 'number' && typeof (t as { end?: unknown }).end === 'number')
    )
    .sort((a, b) => a.start - b.start);

  if (spans.length > 0) {
    const out: ReactNode[] = [];
    let cursor = 0;
    spans.forEach((sp, idx) => {
      const s = Math.max(cursor, Math.min(safeText.length, sp.start));
      const e = Math.max(s, Math.min(safeText.length, sp.end));
      if (s > cursor) out.push(safeText.slice(cursor, s));
      if (e > s) {
        out.push(
          <mark key={`sp-${idx}`} style={{ background: 'var(--warn-bg)', color: 'inherit', padding: '0 2px', borderRadius: 2 }}>
            {safeText.slice(s, e)}
          </mark>
        );
      }
      cursor = e;
    });
    if (cursor < safeText.length) out.push(safeText.slice(cursor));
    return out;
  }

  const cleanTerms = terms
    .filter((t): t is string => typeof t === 'string')
    .map((t) => t.trim())
    .filter((t) => t.length >= 2);
  if (cleanTerms.length === 0) return safeText;
  const escaped = cleanTerms.map((t) => t.replace(/[.*+?^${}()|[\]\\]/g, '\\$&'));
  const re = new RegExp(`(${escaped.join('|')})`, 'gi');
  const parts = safeText.split(re);
  return parts.map((part, idx) =>
    cleanTerms.some((t) => t.toLowerCase() === part.toLowerCase()) ? (
      <mark key={idx} style={{ background: 'var(--warn-bg)', color: 'inherit', padding: '0 2px', borderRadius: 2 }}>
        {part}
      </mark>
    ) : (
      part
    )
  );
}

function QualityTrendChart({ runs }: { runs: RagQualityRun[] }) {
  if (runs.length === 0) {
    return <p style={{ fontSize: 12.5, color: 'var(--text-3)', margin: 0 }}>Run your question set to plot score over time.</p>;
  }
  const w = 420;
  const h = 120;
  const pad = 18;
  const maxIdx = Math.max(1, runs.length - 1);
  const points = runs
    .map((r, i) => {
      const x = pad + (i / maxIdx) * (w - pad * 2);
      const y = h - pad - Math.max(0, Math.min(1, r.score)) * (h - pad * 2);
      return `${x},${y}`;
    })
    .join(' ');

  return (
    <svg viewBox={`0 0 ${w} ${h}`} style={{ width: '100%', maxWidth: w, height: h }} role="img" aria-label="Retrieval quality over time">
      <line x1={pad} y1={h - pad} x2={w - pad} y2={h - pad} stroke="var(--border)" />
      <line x1={pad} y1={pad} x2={pad} y2={h - pad} stroke="var(--border)" />
      <polyline fill="none" stroke="var(--primary)" strokeWidth="2.5" points={points} />
      {runs.map((r, i) => {
        const x = pad + (i / maxIdx) * (w - pad * 2);
        const y = h - pad - Math.max(0, Math.min(1, r.score)) * (h - pad * 2);
        return <circle key={i} cx={x} cy={y} r="4" fill="var(--primary-text)" />;
      })}
    </svg>
  );
}

export function DocumentsPage() {
  const [tab, setTab] = useState<'ask' | 'index' | 'quality'>('ask');
  const [question, setQuestion] = useState('');
  const [askResult, setAskResult] = useState<RagAskResponse | null>(null);
  const [askError, setAskError] = useState<string | null>(null);
  const [lastIndex, setLastIndex] = useState<RagIndexResponse | null>(null);
  const [indexNotice, setIndexNotice] = useState<string | null>(null);
  const [newQ, setNewQ] = useState('');
  const [newExpected, setNewExpected] = useState('');

  const { data: wsData } = useListWorkspacesQuery();
  const [indexFolder, { isLoading: indexing }] = useIndexRagFolderMutation();
  const [enqueueJob] = useEnqueueRagIndexJobMutation();
  const [askRag, { isLoading: asking }] = useAskRagMutation();
  const { data: qualitySet } = useGetRagQualityQuery();
  const [saveQuality] = useSaveRagQualityMutation();
  const [runQuality, { isLoading: runningEval }] = useRunRagQualityMutation();
  const { data: qualityRunsRaw } = useListRagQualityRunsQuery();

  const folders = wsData?.items ?? [];
  const qualityRuns: RagQualityRun[] = Array.isArray(qualityRunsRaw)
    ? qualityRunsRaw
    : qualityRunsRaw?.runs ?? qualityRunsRaw?.items ?? [];
  const cases = qualitySet?.cases ?? [];
  const contradictions = askResult?.contradictions ?? askResult?.conflict_hints ?? [];
  const notFound = askResult !== null && (askResult.found === false || (askResult.sources?.length ?? 0) === 0);

  async function handleAsk() {
    if (!question.trim()) return;
    setAskError(null);
    try {
      const res = await askRag({ question: question.trim(), top_k: 4 }).unwrap();
      setAskResult(res);
    } catch (err) {
      const f = err as FriendlyApiError;
      setAskError(f?.message ?? 'Could not search your documents right now.');
    }
  }

  async function handleIndex(folder: string, repair = false) {
    setIndexNotice(null);
    try {
      const res = await indexFolder({ folder, repair }).unwrap();
      setLastIndex(res);
      setIndexNotice(repair ? 'Repair index finished.' : 'Folder indexing finished.');
    } catch (err) {
      const f = err as FriendlyApiError;
      setIndexNotice(f?.message ?? 'Indexing failed.');
    }
  }

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 16 }}>
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: 10 }}>
        <div>
          <h2 style={{ margin: 0, fontSize: 18 }}>Documents & knowledge</h2>
          <span style={{ fontSize: 12.5, color: 'var(--text-2)' }}>
            Only files inside your allowed folders can be indexed or quoted.
          </span>
        </div>
        <FilterChips
          options={[
            { value: 'ask', label: 'Ask with sources' },
            { value: 'index', label: 'Indexed folders & repair' },
            { value: 'quality', label: 'Contradictions & quality' },
          ]}
          activeValue={tab}
          onChange={(v) => setTab(v as typeof tab)}
        />
      </div>

      {tab === 'ask' && (
        <div style={{ display: 'grid', gridTemplateColumns: 'minmax(0, 1fr) 360px', gap: 16, alignItems: 'start' }}>
          <section className="lumi-card" style={{ padding: '16px 18px', display: 'flex', flexDirection: 'column', gap: 12 }}>
            <h3 style={{ margin: 0, fontSize: 15 }}>Ask your documents</h3>
            <form
              onSubmit={(e) => {
                e.preventDefault();
                handleAsk();
              }}
              style={{ display: 'flex', gap: 8 }}
            >
              <Input
                value={question}
                onChange={(e) => setQuestion(e.target.value)}
                placeholder="Ask a question about your indexed documents…"
              />
              <Button type="submit" variant="primary" disabled={asking || !question.trim()}>
                {asking ? 'Searching…' : 'Ask'}
              </Button>
            </form>

            {askError && <AlertBox tone="err">{askError}</AlertBox>}

            {!askResult && !asking && (
              <ListStateView
                kind="empty"
                title="Ask anything from your files"
                description="Every answer links back to the exact passage it came from."
              />
            )}

            {notFound && (
              <AlertBox tone="info">
                <strong>I could not find this in your allowed documents.</strong>{' '}
                Try rephrasing your question or indexing another folder.
              </AlertBox>
            )}

            {askResult && !notFound && (
              <div style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
                <div style={{ padding: '12px 14px', borderRadius: 8, background: 'var(--bg-sunken)', border: '1px solid var(--border)', lineHeight: 1.55 }}>
                  {askResult.answer}
                </div>
                {contradictions.length > 0 && (
                  <AlertBox tone="warn">
                    <strong>Contradiction found between sources.</strong>{' '}
                    Lumi never hides disagreements.{' '}
                    <Button size="sm" onClick={() => setTab('quality')} style={{ marginLeft: 6 }}>
                      Compare the sources
                    </Button>
                  </AlertBox>
                )}
              </div>
            )}
          </section>

          <aside className="lumi-card" style={{ padding: '16px 18px', display: 'flex', flexDirection: 'column', gap: 10 }}>
            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
              <h3 style={{ margin: 0, fontSize: 14 }}>Sources</h3>
              <Badge tone="neutral">{askResult?.sources?.length ?? 0} used</Badge>
            </div>
            {(askResult?.sources ?? []).map((src, i) => (
              <div
                key={src.passage_id ?? src.chunk_id ?? src.id ?? i}
                style={{
                  padding: '10px 12px',
                  borderRadius: 8,
                  border: '1px solid var(--border)',
                  background: 'var(--bg-base)',
                  fontSize: 12.5,
                  display: 'flex',
                  flexDirection: 'column',
                  gap: 6,
                }}
              >
                <div style={{ display: 'flex', justifyContent: 'space-between', gap: 8 }}>
                  <strong style={{ fontFamily: 'var(--font-mono)', fontSize: 11.5, overflowWrap: 'anywhere' }}>
                    [{i + 1}] {src.path ?? src.file_path ?? 'Source'}
                  </strong>
                  {typeof src.score === 'number' && <Badge tone="ok">{src.score.toFixed(2)}</Badge>}
                </div>
                <p style={{ margin: 0, color: 'var(--text-2)', lineHeight: 1.45 }}>
                  {highlightPassage(src.content, src.matches ?? question.split(/\s+/))}
                </p>
              </div>
            ))}
            <p style={{ margin: 0, fontSize: 11.5, color: 'var(--text-3)' }}>
              Only files inside your allowed folders can appear here.
            </p>
          </aside>
        </div>
      )}

      {tab === 'index' && (
        <div style={{ display: 'grid', gridTemplateColumns: 'minmax(0, 1fr) 280px', gap: 16, alignItems: 'start' }}>
          <section className="lumi-card" style={{ padding: '16px 18px', display: 'flex', flexDirection: 'column', gap: 12 }}>
            <h3 style={{ margin: 0, fontSize: 15 }}>Indexed folders</h3>
            {indexNotice && <AlertBox tone="info">{indexNotice}</AlertBox>}
            {folders.length === 0 ? (
              <ListStateView
                kind="empty"
                title="No allowed folders yet"
                description="Add an allowed folder on the Files screen before indexing."
              />
            ) : (
              folders.map((folder) => (
                <div
                  key={folder}
                  style={{
                    padding: '10px 12px',
                    border: '1px solid var(--border)',
                    borderRadius: 8,
                    display: 'flex',
                    justifyContent: 'space-between',
                    alignItems: 'center',
                    gap: 10,
                    flexWrap: 'wrap',
                  }}
                >
                  <span style={{ fontFamily: 'var(--font-mono)', fontSize: 12.5 }}>📁 {folder}</span>
                  <div style={{ display: 'flex', gap: 6 }}>
                    <Button size="sm" disabled={indexing} onClick={() => handleIndex(folder, false)}>
                      Re-index
                    </Button>
                    <Button size="sm" disabled={indexing} onClick={() => handleIndex(folder, true)}>
                      Repair index
                    </Button>
                    <Button
                      size="sm"
                      onClick={async () => {
                        await enqueueJob({ folder, repair: false });
                        setIndexNotice('Queued indexing as a background job (see Jobs).');
                      }}
                    >
                      Run as job
                    </Button>
                  </div>
                </div>
              ))
            )}
          </section>

          <aside className="lumi-card" style={{ padding: '16px 18px', display: 'flex', flexDirection: 'column', gap: 8 }}>
            <h3 style={{ margin: 0, fontSize: 14 }}>Last run</h3>
            {lastIndex ? (
              <>
                <div style={{ fontSize: 12.5 }}>
                  Changed (re-indexed): <strong>{lastIndex.indexed_files ?? lastIndex.indexed ?? 0}</strong>
                </div>
                <div style={{ fontSize: 12.5 }}>
                  Unchanged (skipped): <strong>{lastIndex.skipped_unchanged ?? lastIndex.unchanged ?? 0}</strong>
                </div>
                <div style={{ fontSize: 12.5 }}>
                  Removed: <strong>{lastIndex.removed_files ?? lastIndex.removed ?? 0}</strong>
                </div>
                <div style={{ fontSize: 12.5 }}>
                  Chunks written: <strong>{lastIndex.chunks_written ?? 0}</strong>
                </div>
                <div style={{ fontSize: 12.5 }}>
                  Could not read:{' '}
                  <strong>
                    {lastIndex.failed_files ??
                      lastIndex.failed?.length ??
                      (lastIndex.files ?? []).filter((f) => f.status === 'failed').length}
                  </strong>
                </div>
                {(lastIndex.files ?? [])
                  .filter((f) => f.status === 'failed')
                  .map((f, i) => (
                    <div key={i} style={{ fontSize: 11.5, color: 'var(--err-text)' }}>
                      {f.path}: {f.error}
                    </div>
                  ))}
              </>
            ) : (
              <p style={{ margin: 0, fontSize: 12.5, color: 'var(--text-3)' }}>Run an index to see counts and failures.</p>
            )}
          </aside>
        </div>
      )}

      {tab === 'quality' && (
        <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 16, alignItems: 'start' }}>
          <section className="lumi-card" style={{ padding: '16px 18px', display: 'flex', flexDirection: 'column', gap: 10 }}>
            <h3 style={{ margin: 0, fontSize: 15 }}>Contradictions side by side</h3>
            {contradictions.length === 0 ? (
              <p style={{ margin: 0, fontSize: 12.5, color: 'var(--text-2)' }}>
                No contradictions detected in the latest answer. When two documents disagree, both appear here side by side.
              </p>
            ) : (
              contradictions.map((c, idx) => (
                <div key={idx} style={{ border: '1px solid var(--warn-border)', background: 'var(--warn-bg)', borderRadius: 8, padding: 12 }}>
                  <strong style={{ fontSize: 13 }}>{String(c.topic ?? c.summary ?? c.reason ?? 'Document disagreement')}</strong>
                  <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 8, marginTop: 8 }}>
                    <div style={{ padding: 8, background: 'var(--bg-surface)', borderRadius: 6, fontSize: 12 }}>
                      <strong>{String(c.file_a ?? c.left_source ?? 'Source A')}</strong>
                      <p style={{ margin: '4px 0 0' }}>{String(c.left_text ?? c.reason ?? '')}</p>
                    </div>
                    <div style={{ padding: 8, background: 'var(--bg-surface)', borderRadius: 6, fontSize: 12 }}>
                      <strong>{String(c.file_b ?? c.right_source ?? 'Source B')}</strong>
                      <p style={{ margin: '4px 0 0' }}>{String(c.right_text ?? c.reason ?? '')}</p>
                    </div>
                  </div>
                </div>
              ))
            )}
          </section>

          <section className="lumi-card" style={{ padding: '16px 18px', display: 'flex', flexDirection: 'column', gap: 10 }}>
            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
              <h3 style={{ margin: 0, fontSize: 15 }}>Retrieval quality over time</h3>
              <Button size="sm" variant="primary" disabled={runningEval} onClick={() => runQuality(4)}>
                {runningEval ? 'Running…' : 'Run my question set'}
              </Button>
            </div>
            <QualityTrendChart runs={qualityRuns} />

            <div style={{ display: 'flex', flexDirection: 'column', gap: 6, borderTop: '1px solid var(--border)', paddingTop: 10 }}>
              <Input value={newQ} onChange={(e) => setNewQ(e.target.value)} placeholder="Question…" />
              <Textarea
                value={newExpected}
                onChange={(e) => setNewExpected(e.target.value)}
                placeholder="Expected absolute source path(s), one per line…"
                style={{ minHeight: 56 }}
              />
              <Button
                size="sm"
                onClick={async () => {
                  const expected = newExpected.split(/\r?\n/).map((s) => s.trim()).filter(Boolean);
                  if (!newQ.trim() || expected.length === 0) return;
                  await saveQuality({ cases: [...cases, { question: newQ.trim(), expected_sources: expected }] });
                  setNewQ('');
                  setNewExpected('');
                }}
              >
                + Add question case
              </Button>
            </div>

            {cases.map((c, i) => (
              <div key={i} style={{ padding: '8px 10px', border: '1px solid var(--border)', borderRadius: 6, fontSize: 12.5 }}>
                <strong>{c.question}</strong>
                <div style={{ fontSize: 11.5, color: 'var(--text-3)' }}>{c.expected_sources.join(', ')}</div>
              </div>
            ))}
          </section>
        </div>
      )}
    </div>
  );
}
