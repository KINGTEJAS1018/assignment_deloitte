import { useState } from 'react';
import {
  useCreateWorkflowMutation,
  useCreateWorkflowTriggerMutation,
  useLazyCompareWorkflowVersionsQuery,
  useListWorkflowRunsQuery,
  useListWorkflowsQuery,
  useListWorkflowTriggersQuery,
  useListWorkflowVersionsQuery,
  useRestoreWorkflowVersionMutation,
  useRunWorkflowMutation,
  useSimulateWorkflowMutation,
  useUpdateWorkflowMutation,
  useValidateWorkflowMutation,
} from '../api/lumiApi';
import type { WorkflowDefinition, WorkflowStepDef } from '../api/types';
import { Badge, Button, Input, Select } from '../components/atoms';
import { AlertBox, FilterChips, ListStateView } from '../components/molecules';
import { createHistory, pushHistory, redoHistory, undoHistory } from '../utils/undoRedo';

const EMPTY_DEF: WorkflowDefinition = {
  variables: {},
  steps: [{ id: 's1', type: 'action', label: 'First step', config: { action_kind: 'noop' } }],
  edges: [],
};

export function WorkflowsPage() {
  const [tab, setTab] = useState<'builder' | 'versions' | 'runs'>('builder');
  const [selectedId, setSelectedId] = useState<string>('');
  const [newName, setNewName] = useState('');
  const [history, setHistory] = useState(() => createHistory<WorkflowDefinition>(EMPTY_DEF));
  const [checkErrors, setCheckErrors] = useState<Array<{ step_id: string; message: string }>>([]);
  const [notice, setNotice] = useState<string | null>(null);
  const [leftVer, setLeftVer] = useState(1);
  const [rightVer, setRightVer] = useState(1);
  const [triggerType, setTriggerType] = useState<'schedule' | 'file_change' | 'inbox_item' | 'calendar_event' | 'workflow_completed'>('schedule');

  const { data: workflows = [] } = useListWorkflowsQuery();
  const [createWorkflow] = useCreateWorkflowMutation();
  const [updateWorkflow] = useUpdateWorkflowMutation();
  const [validateWorkflow] = useValidateWorkflowMutation();
  const { data: versions = [] } = useListWorkflowVersionsQuery(selectedId, { skip: !selectedId });
  const [triggerCompare, { data: comparison }] = useLazyCompareWorkflowVersionsQuery();
  const [restoreVersion] = useRestoreWorkflowVersionMutation();
  const [simulateWorkflow] = useSimulateWorkflowMutation();
  const [runWorkflow] = useRunWorkflowMutation();
  const { data: runs = [] } = useListWorkflowRunsQuery(selectedId, { skip: !selectedId });
  const { data: triggers = [] } = useListWorkflowTriggersQuery(selectedId, { skip: !selectedId });
  const [createTrigger] = useCreateWorkflowTriggerMutation();

  const def = history.present;

  function addStep(type: WorkflowStepDef['type']) {
    const id = `s${def.steps.length + 1}`;
    const config: Record<string, unknown> =
      type === 'condition'
        ? { expression: 'ok == true' }
        : type === 'loop'
          ? { max_iterations: 2 }
          : type === 'approval'
            ? { prompt: 'Approve before continuing?' }
            : type === 'variable'
              ? { key: 'summary', value: 'ready' }
              : { action_kind: 'create_task', title: 'Workflow follow-up' };
    const nextSteps = [...def.steps, { id, type, label: `${type} ${id}`, config }];
    const nextEdges =
      def.steps.length > 0
        ? [...def.edges, { from: def.steps[def.steps.length - 1].id, to: id }]
        : def.edges;
    setHistory(pushHistory(history, { ...def, steps: nextSteps, edges: nextEdges }));
  }

  function removeStep(id: string) {
    setHistory(
      pushHistory(history, {
        ...def,
        steps: def.steps.filter((s) => s.id !== id),
        edges: def.edges.filter((e) => e.from !== id && e.to !== id),
      })
    );
  }

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 16 }}>
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: 10 }}>
        <div style={{ display: 'flex', gap: 8, alignItems: 'center', flexWrap: 'wrap' }}>
          <h2 style={{ margin: 0, fontSize: 18 }}>Workflow builder</h2>
          <Select
            value={selectedId}
            onChange={(e) => {
              const id = e.target.value;
              setSelectedId(id);
              const found = workflows.find((w) => w.id === id);
              if (found) setHistory(createHistory(found.definition));
              setCheckErrors([]);
            }}
          >
            <option value="">Select workflow…</option>
            {workflows.map((w) => (
              <option key={w.id} value={w.id}>{w.name} (v{w.version})</option>
            ))}
          </Select>
        </div>
        <FilterChips
          options={[
            { value: 'builder', label: 'Builder' },
            { value: 'versions', label: 'Versions & triggers' },
            { value: 'runs', label: 'Run history' },
          ]}
          activeValue={tab}
          onChange={(v) => setTab(v as typeof tab)}
        />
      </div>

      {notice && <AlertBox tone="info">{notice}</AlertBox>}

      {tab === 'builder' && (
        <div style={{ display: 'grid', gridTemplateColumns: 'minmax(0, 1fr) 280px', gap: 16, alignItems: 'start' }}>
          <section className="lumi-card" style={{ padding: '16px 18px', display: 'flex', flexDirection: 'column', gap: 12 }}>
            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: 8 }}>
              <div style={{ display: 'flex', gap: 6 }}>
                <Button size="sm" disabled={history.past.length === 0} onClick={() => setHistory(undoHistory(history))}>
                  ↶ Undo ({history.past.length})
                </Button>
                <Button size="sm" disabled={history.future.length === 0} onClick={() => setHistory(redoHistory(history))}>
                  ↷ Redo ({history.future.length})
                </Button>
              </div>
              <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap' }}>
                {selectedId ? (
                  <>
                    <Button
                      size="sm"
                      onClick={async () => {
                        const res = await validateWorkflow({ id: selectedId, definition: def }).unwrap();
                        setCheckErrors(res.errors);
                        setNotice(res.valid ? 'Workflow check passed.' : `${res.errors.length} problem(s) found.`);
                      }}
                    >
                      Check
                    </Button>
                    <Button
                      size="sm"
                      onClick={async () => {
                        await simulateWorkflow(selectedId).unwrap();
                        setNotice('Dry-run simulation finished (see Run history).');
                      }}
                    >
                      Simulate
                    </Button>
                    <Button
                      size="sm"
                      variant="primary"
                      onClick={async () => {
                        await updateWorkflow({ id: selectedId, definition: def, summary: 'Saved from builder' }).unwrap();
                        setNotice('Saved new workflow version.');
                      }}
                    >
                      Save version
                    </Button>
                    <Button
                      size="sm"
                      onClick={async () => {
                        await runWorkflow(selectedId).unwrap();
                        setNotice('Workflow executed (see Run history).');
                      }}
                    >
                      Run now
                    </Button>
                  </>
                ) : (
                  <>
                    <Input value={newName} onChange={(e) => setNewName(e.target.value)} placeholder="New workflow name…" style={{ width: 200 }} />
                    <Button
                      size="sm"
                      variant="primary"
                      onClick={async () => {
                        if (!newName.trim()) return;
                        const created = await createWorkflow({ name: newName.trim(), definition: def }).unwrap();
                        setSelectedId(created.id);
                        setNewName('');
                        setNotice(`Created '${created.name}' (v1).`);
                      }}
                    >
                      Create workflow
                    </Button>
                  </>
                )}
              </div>
            </div>

            {checkErrors.length > 0 && (
              <AlertBox tone="err">
                {checkErrors.map((err, i) => (
                  <div key={i}><strong>Step {err.step_id}:</strong> {err.message}</div>
                ))}
              </AlertBox>
            )}

            <div style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
              {def.steps.map((step, i) => {
                const hasErr = checkErrors.some((e) => e.step_id === step.id);
                return (
                  <div key={step.id} style={{ display: 'flex', flexDirection: 'column', alignItems: 'stretch', gap: 4 }}>
                    {i > 0 && (
                      <div style={{ textAlign: 'center', fontSize: 12, color: 'var(--text-3)' }}>↓ linked</div>
                    )}
                    <div
                      style={{
                        border: `1px solid ${hasErr ? 'var(--err-border)' : 'var(--border)'}`,
                        background: hasErr ? 'var(--err-bg)' : 'var(--bg-base)',
                        borderRadius: 8,
                        padding: '10px 12px',
                        display: 'flex',
                        justifyContent: 'space-between',
                        alignItems: 'center',
                        gap: 8,
                      }}
                    >
                      <div>
                        <Badge tone="neutral">{step.type}</Badge>{' '}
                        <strong>{step.label ?? step.id}</strong>{' '}
                        <span style={{ fontSize: 11.5, color: 'var(--text-3)' }}>({step.id})</span>
                      </div>
                      <Button size="sm" onClick={() => removeStep(step.id)}>Remove</Button>
                    </div>
                  </div>
                );
              })}
            </div>
          </section>

          <aside className="lumi-card" style={{ padding: '16px 18px', display: 'flex', flexDirection: 'column', gap: 8 }}>
            <h3 style={{ margin: '0 0 4px', fontSize: 14 }}>Add a step</h3>
            {(['action', 'condition', 'loop', 'variable', 'subworkflow', 'approval'] as WorkflowStepDef['type'][]).map((t) => (
              <Button key={t} size="sm" onClick={() => addStep(t)} style={{ justifyContent: 'flex-start' }}>
                + {t}
              </Button>
            ))}
            <p style={{ margin: '8px 0 0', fontSize: 11.5, color: 'var(--text-3)' }}>
              Fully keyboard-accessible. Every edit supports Undo / Redo before saving.
            </p>
          </aside>
        </div>
      )}

      {tab === 'versions' && (
        <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 16 }}>
          <section className="lumi-card" style={{ padding: '16px 18px', display: 'flex', flexDirection: 'column', gap: 10 }}>
            <h3 style={{ margin: 0, fontSize: 15 }}>Saved versions</h3>
            <div style={{ display: 'flex', gap: 8, alignItems: 'center', flexWrap: 'wrap' }}>
              <Select value={leftVer} onChange={(e) => setLeftVer(Number(e.target.value))}>
                {versions.map((v) => <option key={v.id} value={v.version}>v{v.version}</option>)}
              </Select>
              <span>→</span>
              <Select value={rightVer} onChange={(e) => setRightVer(Number(e.target.value))}>
                {versions.map((v) => <option key={v.id} value={v.version}>v{v.version}</option>)}
              </Select>
              <Button size="sm" disabled={!selectedId} onClick={() => triggerCompare({ id: selectedId, left: leftVer, right: rightVer })}>
                Compare
              </Button>
              <Button size="sm" variant="primary" disabled={!selectedId} onClick={() => restoreVersion({ id: selectedId, version: leftVer })}>
                Restore v{leftVer}
              </Button>
            </div>
            {comparison && (
              <pre style={{ margin: 0, padding: 10, borderRadius: 6, background: 'var(--bg-sunken)', fontSize: 12, overflowX: 'auto' }}>
                {JSON.stringify(comparison, null, 2)}
              </pre>
            )}
          </section>

          <section className="lumi-card" style={{ padding: '16px 18px', display: 'flex', flexDirection: 'column', gap: 10 }}>
            <h3 style={{ margin: 0, fontSize: 15 }}>What starts it (triggers)</h3>
            <div style={{ display: 'flex', gap: 8 }}>
              <Select value={triggerType} onChange={(e) => setTriggerType(e.target.value as typeof triggerType)}>
                <option value="schedule">Schedule</option>
                <option value="file_change">File change</option>
                <option value="inbox_item">New inbox item</option>
                <option value="calendar_event">Calendar event</option>
                <option value="workflow_completed">Another workflow ends</option>
              </Select>
              <Button
                size="sm"
                variant="primary"
                disabled={!selectedId}
                onClick={() => createTrigger({ id: selectedId, trigger_type: triggerType })}
              >
                + Add trigger
              </Button>
            </div>
            {triggers.map((t) => (
              <div key={t.id} style={{ padding: '8px 10px', border: '1px solid var(--border)', borderRadius: 6, display: 'flex', justifyContent: 'space-between', fontSize: 12.5 }}>
                <span>{t.trigger_type}</span>
                <Badge tone="ok">{t.is_active ? 'On' : 'Off'}</Badge>
              </div>
            ))}
          </section>
        </div>
      )}

      {tab === 'runs' && (
        <section className="lumi-card" style={{ padding: '16px 18px', display: 'flex', flexDirection: 'column', gap: 10 }}>
          <h3 style={{ margin: 0, fontSize: 15 }}>Workflow run history</h3>
          {runs.length === 0 ? (
            <ListStateView kind="empty" title="No runs yet" description="Simulate or run this workflow to inspect step results and undo history." />
          ) : (
            runs.map((run) => (
              <div key={run.id} style={{ border: '1px solid var(--border)', borderRadius: 8, padding: 12, display: 'flex', flexDirection: 'column', gap: 6 }}>
                <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
                  <strong>v{run.workflow_version} · {run.trigger_source}</strong>
                  <Badge tone={run.status === 'completed' ? 'ok' : run.status === 'failed' ? 'err' : 'warn'}>
                    {run.dry_run ? 'Would do (simulated)' : run.status}
                  </Badge>
                </div>
                <div style={{ fontSize: 12, color: 'var(--text-2)' }}>
                  Steps: {run.steps.length} · Undone on failure: {run.compensated_steps.length}
                </div>
                {run.error_message && (
                  <div style={{ fontSize: 12, color: 'var(--err-text)' }}>{run.error_message}</div>
                )}
              </div>
            ))
          )}
        </section>
      )}
    </div>
  );
}
