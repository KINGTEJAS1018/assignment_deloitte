import { useEffect, useRef, useState } from 'react';
import {
  createIdempotencyKey,
  useCreateNoteMutation,
  useDeleteNoteMutation,
  useGetNoteHistoryQuery,
  useListNotesQuery,
  useRestoreNoteMutation,
  useRestoreNoteVersionMutation,
  useUpdateNoteMutation,
} from '../api/lumiApi';
import type { FriendlyApiError, NoteRecord } from '../api/types';
import { Badge, Button, Input, Textarea } from '../components/atoms';
import {
  FilterChips,
  ListStateView,
  PaginationBar,
  SaveStatusPill,
  SearchBar,
  type SaveStatusKind,
} from '../components/molecules';
import { ConflictModal, NoteHistoryCompare, WindowedList } from '../components/organisms';

const PAGE_LIMIT = 50;

function highlightMatch(text: string, query: string) {
  if (!query.trim()) return text;
  const idx = text.toLowerCase().indexOf(query.trim().toLowerCase());
  if (idx === -1) return text;
  const end = idx + query.trim().length;
  return (
    <>
      {text.slice(0, idx)}
      <mark style={{ background: 'var(--warn-bg)', color: 'inherit', padding: '0 2px', borderRadius: 2 }}>
        {text.slice(idx, end)}
      </mark>
      {text.slice(end)}
    </>
  );
}

export function NotesPage() {
  const [search, setSearch] = useState('');
  const [tab, setTab] = useState<'all' | 'trash'>('all');
  const [offset, setOffset] = useState(0);
  const [selected, setSelected] = useState<NoteRecord | null>(null);
  const [isCreating, setIsCreating] = useState(false);
  const [showHistory, setShowHistory] = useState(false);

  const [title, setTitle] = useState('');
  const [content, setContent] = useState('');
  const [tagsInput, setTagsInput] = useState('');
  const [saveStatus, setSaveStatus] = useState<SaveStatusKind>('idle');
  const [conflictServer, setConflictServer] = useState<NoteRecord | null>(null);
  const [conflictOpen, setConflictOpen] = useState(false);
  const pendingKeyRef = useRef<string | null>(null);

  const { data, isLoading, isError, error, refetch } = useListNotesQuery({
    q: search.trim() || undefined,
    include_deleted: tab === 'trash',
    sort_by: 'updated_at',
    descending: true,
    offset,
    limit: PAGE_LIMIT,
  });

  const { data: historyEntries = [] } = useGetNoteHistoryQuery(selected?.id ?? '', {
    skip: !selected || !showHistory,
  });

  const [createNote] = useCreateNoteMutation();
  const [updateNote] = useUpdateNoteMutation();
  const [deleteNote] = useDeleteNoteMutation();
  const [restoreNote] = useRestoreNoteMutation();
  const [restoreNoteVersion] = useRestoreNoteVersionMutation();

  const items = (data?.items ?? []).filter((n) =>
    tab === 'trash' ? Boolean(n.deleted_at) : !n.deleted_at
  );
  const total = data?.total ?? items.length;
  const apiErr = error as FriendlyApiError | undefined;

  useEffect(() => {
    setTitle(selected?.title ?? '');
    setContent(selected?.content ?? '');
    setTagsInput((selected?.tags ?? []).join(', '));
  }, [selected]);

  async function handleSave(onConflict: 'auto_merge' | 'raise' = 'raise', overrideVersion?: number) {
    if (!title.trim()) {
      setSaveStatus('error');
      return;
    }
    setSaveStatus('saving');
    if (!pendingKeyRef.current) {
      pendingKeyRef.current = createIdempotencyKey();
    }
    const tags = tagsInput
      .split(',')
      .map((t) => t.trim())
      .filter(Boolean);

    try {
      if (isCreating || !selected) {
        const created = await createNote({
          title: title.trim(),
          content,
          tags,
          idempotencyKey: pendingKeyRef.current,
        }).unwrap();
        pendingKeyRef.current = null;
        setIsCreating(false);
        setSelected(created);
        setSaveStatus('saved');
      } else {
        const res = await updateNote({
          id: selected.id,
          expected_version: overrideVersion ?? selected.version,
          title: title.trim(),
          content,
          tags,
          on_conflict: onConflict,
          idempotencyKey: pendingKeyRef.current,
        }).unwrap();
        pendingKeyRef.current = null;
        setSelected(res.record);
        setConflictOpen(false);
        setConflictServer(null);
        setSaveStatus('saved');
      }
    } catch (err) {
      const f = err as FriendlyApiError;
      if (f?.status === 409 && selected) {
        pendingKeyRef.current = null;
        const refreshed = await refetch();
        const latest = refreshed.data?.items.find((item) => item.id === selected.id) ?? selected;
        setConflictServer(latest);
        setConflictOpen(true);
        setSaveStatus('idle');
      } else {
        setSaveStatus('error');
      }
    }
  }

  return (
    <div style={{ display: 'grid', gridTemplateColumns: '320px minmax(0, 1fr)', gap: 16, alignItems: 'start' }}>
      <section className="lumi-card" style={{ overflow: 'hidden' }}>
        <div style={{ padding: '12px 14px', display: 'flex', flexDirection: 'column', gap: 10 }}>
          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
            <h2 style={{ margin: 0, fontSize: 16 }}>Notes</h2>
            <Button
              size="sm"
              variant="primary"
              onClick={() => {
                pendingKeyRef.current = null;
                setSelected(null);
                setIsCreating(true);
                setShowHistory(false);
                setTitle('');
                setContent('');
                setTagsInput('');
                setSaveStatus('idle');
              }}
            >
              + New
            </Button>
          </div>
          <SearchBar
            value={search}
            placeholder="Search notes…"
            onChange={(v) => {
              setSearch(v);
              setOffset(0);
            }}
            onClear={() => {
              setSearch('');
              setOffset(0);
            }}
          />
          <FilterChips
            options={[
              { value: 'all', label: 'All' },
              { value: 'trash', label: 'Trash' },
            ]}
            activeValue={tab}
            onChange={(v) => {
              setTab(v as typeof tab);
              setOffset(0);
              setSelected(null);
              setShowHistory(false);
            }}
          />
        </div>

        {isLoading ? (
          <ListStateView kind="loading" />
        ) : isError ? (
          <ListStateView
            kind={apiErr?.kind === 'unreachable' ? 'offline' : 'error'}
            actionLabel="Try again"
            onAction={() => refetch()}
          />
        ) : items.length === 0 ? (
          <ListStateView
            kind={search.trim() ? 'no_results' : 'empty'}
            title={tab === 'trash' ? 'Trash is empty' : 'No notes yet'}
          />
        ) : (
          <>
            <WindowedList
              items={items}
              itemHeight={70}
              maxHeight={480}
              getKey={(n) => n.id}
              renderItem={(note) => (
                <button
                  type="button"
                  onClick={() => {
                    pendingKeyRef.current = null;
                    setIsCreating(false);
                    setSelected(note);
                    setShowHistory(false);
                    setSaveStatus('idle');
                  }}
                  style={{
                    width: '100%',
                    height: '100%',
                    display: 'flex',
                    flexDirection: 'column',
                    justifyContent: 'center',
                    gap: 3,
                    padding: '0 14px',
                    textAlign: 'left',
                    border: 'none',
                    borderTop: '1px solid var(--border)',
                    background: selected?.id === note.id ? 'var(--primary-soft)' : 'transparent',
                    cursor: 'pointer',
                  }}
                >
                  <strong style={{ fontSize: 13.5, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
                    {highlightMatch(note.title, search)}
                  </strong>
                  <span style={{ fontSize: 12, color: 'var(--text-2)', overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
                    {highlightMatch(note.summary || note.content || 'Empty note', search)}
                  </span>
                </button>
              )}
            />
            <PaginationBar total={total} offset={offset} limit={PAGE_LIMIT} onPageChange={setOffset} />
          </>
        )}
      </section>

      {showHistory && selected ? (
        <NoteHistoryCompare
          entries={historyEntries}
          currentVersion={selected.version}
          onBack={() => setShowHistory(false)}
          onRestoreVersion={async (version) => {
            const restored = await restoreNoteVersion({ noteId: selected.id, version }).unwrap();
            setSelected(restored);
            setShowHistory(false);
            setSaveStatus('saved');
          }}
        />
      ) : (
        <section className="lumi-card" style={{ padding: '18px 20px', display: 'flex', flexDirection: 'column', gap: 12 }}>
          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 10, flexWrap: 'wrap' }}>
            <div style={{ display: 'flex', alignItems: 'center', gap: 10 }}>
              <Badge tone="neutral">{selected ? `v${selected.version}` : 'New note'}</Badge>
              <SaveStatusPill status={saveStatus} />
            </div>
            <div style={{ display: 'flex', gap: 8 }}>
              {selected && !selected.deleted_at && (
                <>
                  <Button size="sm" onClick={() => setShowHistory(true)}>
                    History
                  </Button>
                  <Button
                    size="sm"
                    onClick={async () => {
                      await deleteNote(selected.id);
                      setSelected(null);
                    }}
                  >
                    Move to Trash
                  </Button>
                </>
              )}
              {selected?.deleted_at ? (
                <Button
                  size="sm"
                  variant="primary"
                  onClick={async () => {
                    await restoreNote(selected.id);
                    setSelected(null);
                  }}
                >
                  Restore note
                </Button>
              ) : (
                <Button size="sm" variant="primary" onClick={() => handleSave('raise')}>
                  Save
                </Button>
              )}
            </div>
          </div>

          <Input
            value={title}
            onChange={(e) => setTitle(e.target.value)}
            placeholder="Note title…"
            disabled={Boolean(selected?.deleted_at)}
            style={{ fontSize: 17, fontWeight: 700 }}
          />
          <Input
            value={tagsInput}
            onChange={(e) => setTagsInput(e.target.value)}
            placeholder="Tags (comma separated)"
            disabled={Boolean(selected?.deleted_at)}
          />
          <Textarea
            value={content}
            onChange={(e) => setContent(e.target.value)}
            placeholder="Write your note here…"
            disabled={Boolean(selected?.deleted_at)}
            style={{ minHeight: 340, fontFamily: 'var(--font-sans)' }}
          />
        </section>
      )}

      <ConflictModal
        open={conflictOpen}
        entityLabel="note"
        baseVersion={selected?.version ?? 1}
        serverVersion={conflictServer?.version ?? ((selected?.version ?? 1) + 1)}
        yoursText={content}
        theirsText={conflictServer?.content ?? selected?.content ?? ''}
        combinedHint="Choose 'Keep mine' to save your version, 'Take theirs' to load the saved version, or 'Combine' to append both cleanly without conflict markers."
        onKeepMine={() => handleSave('raise', conflictServer?.version ?? selected?.version)}
        onTakeTheirs={() => {
          if (conflictServer) {
            setSelected(conflictServer);
            setTitle(conflictServer.title);
            setContent(conflictServer.content);
            setTagsInput((conflictServer.tags ?? []).join(', '));
          }
          setConflictOpen(false);
          setConflictServer(null);
          refetch();
        }}
        onCombine={async () => {
          const theirs = (conflictServer?.content ?? '').trim();
          const mine = content.trim();
          const merged = theirs && mine && theirs !== mine ? `${theirs}\n\n${mine}` : (mine || theirs);
          setContent(merged);
          if (!selected) return;
          const res = await updateNote({
            id: selected.id,
            expected_version: conflictServer?.version ?? selected.version,
            title: title.trim() || selected.title,
            content: merged,
            tags: tagsInput.split(',').map((t) => t.trim()).filter(Boolean),
            on_conflict: 'raise',
          }).unwrap();
          setSelected(res.record);
          setConflictOpen(false);
          setConflictServer(null);
          setSaveStatus('saved');
        }}
        onCancel={() => {
          setConflictOpen(false);
          setConflictServer(null);
        }}
      />
    </div>
  );
}
