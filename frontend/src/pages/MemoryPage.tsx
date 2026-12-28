import { useState } from 'react';
import {
  useCreateMemoryMutation,
  useForgetMemoryMutation,
  useLazyExplainMemoryQuery,
  useSearchMemoryQuery,
  useUpdateMemoryMutation,
} from '../api/lumiApi';
import type { FriendlyApiError, MemoryFactRecord } from '../api/types';
import { Badge, Button, Input, Textarea } from '../components/atoms';
import { AlertBox, ListStateView, SearchBar } from '../components/molecules';

export function MemoryPage() {
  const [query, setQuery] = useState('');
  const [subject, setSubject] = useState('');
  const [factText, setFactText] = useState('');
  const [editing, setEditing] = useState<MemoryFactRecord | null>(null);
  const [editError, setEditError] = useState<string | null>(null);

  const { data: facts = [], isLoading, isError, refetch } = useSearchMemoryQuery(query);
  const [createMemory] = useCreateMemoryMutation();
  const [updateMemory] = useUpdateMemoryMutation();
  const [forgetMemory] = useForgetMemoryMutation();
  const [triggerWhy, { data: whyData }] = useLazyExplainMemoryQuery();

  async function handleSave() {
    if (!subject.trim() || !factText.trim()) return;
    setEditError(null);
    try {
      if (editing) {
        await updateMemory({
          id: editing.id,
          expected_version: editing.version,
          subject: subject.trim(),
          fact_text: factText.trim(),
        }).unwrap();
        setEditing(null);
      } else {
        await createMemory({ subject: subject.trim(), fact_text: factText.trim() }).unwrap();
      }
      setSubject('');
      setFactText('');
    } catch (err) {
      const f = err as FriendlyApiError;
      setEditError(f?.message ?? 'Could not save memory (duplicate or stale version).');
    }
  }

  return (
    <div style={{ display: 'grid', gridTemplateColumns: 'minmax(0, 1fr) 340px', gap: 16, alignItems: 'start' }}>
      <section className="lumi-card" style={{ padding: '16px 18px', display: 'flex', flexDirection: 'column', gap: 12 }}>
        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 10 }}>
          <h2 style={{ margin: 0, fontSize: 18 }}>Memory</h2>
          <SearchBar value={query} placeholder="Search what Lumi remembers…" onChange={setQuery} onClear={() => setQuery('')} />
        </div>

        {isLoading ? (
          <ListStateView kind="loading" />
        ) : isError ? (
          <ListStateView kind="error" actionLabel="Try again" onAction={() => refetch()} />
        ) : facts.length === 0 ? (
          <ListStateView kind="empty" title="No matching memories" description="Add a preference or fact on the right." />
        ) : (
          facts.map((fact) => (
            <div key={fact.id} style={{ border: '1px solid var(--border)', borderRadius: 8, padding: 12, display: 'flex', flexDirection: 'column', gap: 6 }}>
              <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 8 }}>
                <div style={{ display: 'flex', gap: 6, alignItems: 'center' }}>
                  <strong>{fact.subject}</strong>
                  <Badge tone="neutral">v{fact.version}</Badge>
                  <Badge tone="ok">{Math.round(fact.confidence * 100)}%</Badge>
                </div>
                <div style={{ display: 'flex', gap: 6 }}>
                  <Button size="sm" onClick={() => triggerWhy(fact.id)}>Why?</Button>
                  <Button
                    size="sm"
                    onClick={() => {
                      setEditing(fact);
                      setSubject(fact.subject);
                      setFactText(fact.fact_text);
                      setEditError(null);
                    }}
                  >
                    Edit
                  </Button>
                  <Button size="sm" onClick={() => forgetMemory(fact.id)}>Forget</Button>
                </div>
              </div>
              <p style={{ margin: 0, fontSize: 13 }}>{fact.fact_text}</p>
              <span style={{ fontSize: 11.5, color: 'var(--text-3)' }}>Source: {fact.source}</span>
            </div>
          ))
        )}
      </section>

      <aside className="lumi-card" style={{ padding: '16px 18px', display: 'flex', flexDirection: 'column', gap: 10 }}>
        <h3 style={{ margin: 0, fontSize: 15 }}>{editing ? 'Edit memory' : 'Add memory'}</h3>
        {editError && <AlertBox tone="warn">{editError}</AlertBox>}
        <Input value={subject} onChange={(e) => setSubject(e.target.value)} placeholder="Subject (e.g. meeting_preference)" />
        <Textarea value={factText} onChange={(e) => setFactText(e.target.value)} placeholder="What should Lumi remember?" style={{ minHeight: 90 }} />
        <div style={{ display: 'flex', gap: 8 }}>
          {editing && (
            <Button size="sm" onClick={() => { setEditing(null); setSubject(''); setFactText(''); }}>
              Cancel
            </Button>
          )}
          <Button size="sm" variant="primary" onClick={handleSave}>
            {editing ? 'Save update' : 'Remember'}
          </Button>
        </div>

        {whyData && (
          <div style={{ borderTop: '1px solid var(--border)', paddingTop: 10 }}>
            <h4 style={{ margin: '0 0 6px', fontSize: 13 }}>Why do you know this?</h4>
            <pre style={{ margin: 0, padding: 8, background: 'var(--bg-sunken)', borderRadius: 6, fontSize: 11.5, overflowX: 'auto' }}>
              {JSON.stringify(whyData, null, 2)}
            </pre>
          </div>
        )}
      </aside>
    </div>
  );
}
