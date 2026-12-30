import { useRef, useState } from 'react';
import {
  createIdempotencyKey,
  useCreateTaskMutation,
  useDeleteTaskMutation,
  useListTasksQuery,
  useRestoreTaskMutation,
  useUpdateTaskMutation,
} from '../api/lumiApi';
import type { FriendlyApiError, TaskRecord } from '../api/types';
import { Badge, Button, Select } from '../components/atoms';
import {
  FilterChips,
  ListStateView,
  PaginationBar,
  SearchBar,
  type SaveStatusKind,
} from '../components/molecules';
import {
  ConflictModal,
  TaskEditorDrawer,
  WindowedList,
  type TaskDraftValues,
} from '../components/organisms';

const PAGE_LIMIT = 50;

export function TasksPage() {
  const [search, setSearch] = useState('');
  const [tab, setTab] = useState<'all' | 'open' | 'completed' | 'trash'>('all');
  const [sortBy, setSortBy] = useState('updated_at');
  const [offset, setOffset] = useState(0);
  const [selected, setSelected] = useState<TaskRecord | null>(null);
  const [isCreating, setIsCreating] = useState(false);
  const [saveStatus, setSaveStatus] = useState<SaveStatusKind>('idle');
  const [conflict, setConflict] = useState<{
    values: TaskDraftValues;
    server: TaskRecord;
  } | null>(null);
  const pendingKeyRef = useRef<string | null>(null);

  const queryParams = {
    q: search.trim() || undefined,
    status: tab === 'open' || tab === 'completed' ? tab : undefined,
    include_deleted: tab === 'trash',
    sort_by: sortBy,
    descending: true,
    offset,
    limit: PAGE_LIMIT,
  };

  const { data, isLoading, isError, error, refetch } = useListTasksQuery(queryParams);
  const [createTask] = useCreateTaskMutation();
  const [updateTask] = useUpdateTaskMutation();
  const [deleteTask] = useDeleteTaskMutation();
  const [restoreTask] = useRestoreTaskMutation();

  const items = (data?.items ?? []).filter((t) =>
    tab === 'trash' ? Boolean(t.deleted_at) : !t.deleted_at
  );
  const total = data?.total ?? items.length;
  const apiErr = error as FriendlyApiError | undefined;

  async function handleSave(values: TaskDraftValues, onConflict: 'auto_merge' | 'raise' = 'raise', overrideVersion?: number) {
    setSaveStatus('saving');
    if (!pendingKeyRef.current) {
      pendingKeyRef.current = createIdempotencyKey();
    }
    const idempotencyKey = pendingKeyRef.current;

    try {
      if (isCreating || !selected) {
        const created = await createTask({
          title: values.title,
          description: values.description,
          status: values.status,
          priority: values.priority,
          due_at: values.due_at || null,
          idempotencyKey,
        }).unwrap();
        pendingKeyRef.current = null;
        setIsCreating(false);
        setSelected(created);
        setSaveStatus('saved');
      } else {
        const res = await updateTask({
          id: selected.id,
          expected_version: overrideVersion ?? selected.version,
          title: values.title,
          description: values.description,
          status: values.status,
          priority: values.priority,
          due_at: values.due_at || null,
          on_conflict: onConflict,
          idempotencyKey,
        }).unwrap();
        pendingKeyRef.current = null;
        setSelected(res.record);
        setConflict(null);
        setSaveStatus('saved');
      }
    } catch (err) {
      const f = err as FriendlyApiError;
      if (f?.status === 409 && selected) {
        pendingKeyRef.current = null;
        const refreshed = await refetch();
        const latest = refreshed.data?.items.find((item) => item.id === selected.id) ?? selected;
        setConflict({ values, server: latest });
        setSaveStatus('idle');
      } else {
        setSaveStatus('error');
      }
    }
  }

  return (
    <div style={{ display: 'grid', gridTemplateColumns: 'minmax(0, 1fr) 360px', gap: 16, alignItems: 'start' }}>
      <section className="lumi-card" style={{ overflow: 'hidden' }}>
        <div style={{ padding: '14px 16px', display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 10 }}>
          <div>
            <h2 style={{ margin: 0, fontSize: 18 }}>Tasks</h2>
            <span style={{ fontSize: 12.5, color: 'var(--text-2)' }}>{total} items</span>
          </div>
          <Button
            variant="primary"
            onClick={() => {
              pendingKeyRef.current = null;
              setSelected(null);
              setIsCreating(true);
              setSaveStatus('idle');
            }}
          >
            + New task
          </Button>
        </div>

        <div style={{ padding: '0 16px 12px', display: 'flex', flexWrap: 'wrap', gap: 10, alignItems: 'center' }}>
          <SearchBar
            value={search}
            placeholder="Search tasks…"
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
              { value: 'open', label: 'Open' },
              { value: 'completed', label: 'Done' },
              { value: 'trash', label: 'Trash' },
            ]}
            activeValue={tab}
            onChange={(v) => {
              setTab(v as typeof tab);
              setOffset(0);
              setSelected(null);
            }}
          />
          <Select value={sortBy} onChange={(e) => setSortBy(e.target.value)} aria-label="Sort tasks">
            <option value="updated_at">Updated</option>
            <option value="due_at">Due date</option>
            <option value="priority">Priority</option>
            <option value="title">Title</option>
          </Select>
        </div>

        {isLoading ? (
          <ListStateView kind="loading" />
        ) : isError ? (
          <ListStateView
            kind={apiErr?.kind === 'unreachable' ? 'offline' : 'error'}
            actionLabel={apiErr?.kind === 'unreachable' ? 'Retry now' : 'Try again'}
            onAction={() => refetch()}
          />
        ) : items.length === 0 ? (
          <ListStateView
            kind={search.trim() || tab !== 'all' ? 'no_results' : 'empty'}
            title={search.trim() ? `No matches for "${search}"` : tab === 'trash' ? 'Trash is empty' : 'No tasks yet'}
            actionLabel={search.trim() || tab !== 'all' ? 'Clear filters' : '+ New task'}
            onAction={() => {
              if (search.trim() || tab !== 'all') {
                setSearch('');
                setTab('all');
              } else {
                setIsCreating(true);
              }
            }}
          />
        ) : (
          <>
            <WindowedList
              items={items}
              itemHeight={54}
              maxHeight={460}
              getKey={(t) => t.id}
              renderItem={(task) => (
                <button
                  type="button"
                  onClick={() => {
                    pendingKeyRef.current = null;
                    setIsCreating(false);
                    setSelected(task);
                    setSaveStatus('idle');
                  }}
                  style={{
                    width: '100%',
                    height: '100%',
                    display: 'grid',
                    gridTemplateColumns: '1fr auto auto',
                    gap: 10,
                    alignItems: 'center',
                    padding: '0 16px',
                    textAlign: 'left',
                    border: 'none',
                    borderTop: '1px solid var(--border)',
                    background: selected?.id === task.id ? 'var(--primary-soft)' : 'transparent',
                    cursor: 'pointer',
                  }}
                >
                  <span style={{ fontWeight: 500, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
                    {task.status === 'completed' ? '☑ ' : '☐ '}
                    {task.title}
                  </span>
                  <Badge tone={task.priority <= 1 ? 'err' : task.priority === 2 ? 'warn' : 'neutral'}>
                    P{task.priority}
                  </Badge>
                  <span style={{ fontSize: 12, color: 'var(--text-3)' }}>
                    {task.due_at ? task.due_at.slice(0, 10) : `v${task.version}`}
                  </span>
                </button>
              )}
            />
            <PaginationBar
              total={total}
              offset={offset}
              limit={PAGE_LIMIT}
              onPageChange={setOffset}
            />
          </>
        )}
      </section>

      <TaskEditorDrawer
        task={selected}
        isNew={isCreating}
        saveStatus={saveStatus}
        onSave={(vals) => handleSave(vals)}
        onDelete={async (id) => {
          await deleteTask(id);
          setSelected(null);
        }}
        onRestore={async (id) => {
          await restoreTask(id);
          setSelected(null);
        }}
        onCancel={() => {
          setIsCreating(false);
          setSelected(null);
          setSaveStatus('idle');
        }}
      />

      <ConflictModal
        open={Boolean(conflict)}
        entityLabel="task"
        baseVersion={selected?.version ?? 1}
        serverVersion={conflict?.server.version ?? ((selected?.version ?? 1) + 1)}
        yoursText={conflict ? `${conflict.values.title}\n\n${conflict.values.description}` : ''}
        theirsText={conflict ? `${conflict.server.title}\n\n${conflict.server.description}` : ''}
        combinedHint="Choose 'Keep mine' to overwrite with your text, 'Take theirs' to reload, or 'Combine' to auto-merge."
        onKeepMine={() => conflict && handleSave(conflict.values, 'raise', conflict.server.version)}
        onTakeTheirs={() => {
          if (conflict) setSelected(conflict.server);
          setConflict(null);
          refetch();
        }}
        onCombine={() => {
          if (!conflict) return;
          const theirs = conflict.server.description.trim();
          const mine = conflict.values.description.trim();
          const mergedDesc = theirs && mine && theirs !== mine ? `${theirs}\n\n${mine}` : (mine || theirs);
          handleSave({ ...conflict.values, description: mergedDesc }, 'raise', conflict.server.version);
        }}
        onCancel={() => setConflict(null)}
      />
    </div>
  );
}
