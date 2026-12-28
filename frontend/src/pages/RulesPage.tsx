import { useState } from 'react';
import {
  useCheckSafetyRuleMutation,
  useCreateSafetyRuleMutation,
  useDeleteSafetyRuleMutation,
  useGetSafetyModeQuery,
  useListSafetyRulesQuery,
  useSetSafetyModeMutation,
} from '../api/lumiApi';
import { Badge, Button, Input, Select } from '../components/atoms';
import { AlertBox, ListStateView } from '../components/molecules';

export function RulesPage() {
  const { data: safetyMode } = useGetSafetyModeQuery();
  const [setSafetyMode] = useSetSafetyModeMutation();
  const { data: rules = [], isLoading, isError, refetch } = useListSafetyRulesQuery();
  const [createRule] = useCreateSafetyRuleMutation();
  const [deleteRule] = useDeleteSafetyRuleMutation();
  const [checkRule, { data: checkResult }] = useCheckSafetyRuleMutation();

  const [actor, setActor] = useState('user');
  const [action, setAction] = useState('file:write');
  const [effect, setEffect] = useState<'allow' | 'ask' | 'deny'>('ask');
  const [folderPrefix, setFolderPrefix] = useState('');
  const [maxSpend, setMaxSpend] = useState('');
  const [reason, setReason] = useState('');
  const [samplePath, setSamplePath] = useState('');
  const [sampleSpend, setSampleSpend] = useState('');

  const dryRunOn = safetyMode?.dry_run === true;

  function buildScope(): Record<string, unknown> {
    const scope: Record<string, unknown> = {};
    if (folderPrefix.trim()) scope.folder_prefix = folderPrefix.trim();
    if (maxSpend.trim()) scope.max_spend_usd = Number(maxSpend);
    return scope;
  }

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 16 }}>
      <section className="lumi-card" style={{ padding: '16px 18px', display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: 12 }}>
        <div>
          <h2 style={{ margin: 0, fontSize: 18 }}>Safety rules & dry-run mode</h2>
          <p style={{ margin: '3px 0 0', fontSize: 13, color: 'var(--text-2)' }}>
            When dry-run is on, Lumi records what it <em>would do</em> and changes nothing.
          </p>
        </div>
        <Button
          variant={dryRunOn ? 'primary' : 'default'}
          onClick={() => setSafetyMode(!dryRunOn)}
        >
          {dryRunOn ? 'Dry-run ON (click to turn off)' : 'Turn Dry-run ON'}
        </Button>
      </section>

      <div style={{ display: 'grid', gridTemplateColumns: '360px minmax(0, 1fr)', gap: 16, alignItems: 'start' }}>
        <section className="lumi-card" style={{ padding: '16px 18px', display: 'flex', flexDirection: 'column', gap: 10 }}>
          <h3 style={{ margin: 0, fontSize: 15 }}>Create & test a rule</h3>
          <Input value={actor} onChange={(e) => setActor(e.target.value)} placeholder="Actor (user, workflow, *)" />
          <Input value={action} onChange={(e) => setAction(e.target.value)} placeholder="Action (file:write, task:delete, *)" />
          <Select value={effect} onChange={(e) => setEffect(e.target.value as typeof effect)}>
            <option value="allow">Allow</option>
            <option value="ask">Ask (approval pop-up)</option>
            <option value="deny">Deny</option>
          </Select>
          <Input value={folderPrefix} onChange={(e) => setFolderPrefix(e.target.value)} placeholder="Optional folder prefix" />
          <Input value={maxSpend} onChange={(e) => setMaxSpend(e.target.value)} type="number" step="0.01" placeholder="Optional max spend USD" />
          <Input value={reason} onChange={(e) => setReason(e.target.value)} placeholder="Reason shown to user" />

          <div style={{ borderTop: '1px solid var(--border)', paddingTop: 8, display: 'flex', flexDirection: 'column', gap: 6 }}>
            <strong style={{ fontSize: 12 }}>Test on sample action before saving</strong>
            <Input value={samplePath} onChange={(e) => setSamplePath(e.target.value)} placeholder="Sample path" />
            <Input value={sampleSpend} onChange={(e) => setSampleSpend(e.target.value)} type="number" step="0.01" placeholder="Sample spend USD" />
            <div style={{ display: 'flex', gap: 8 }}>
              <Button
                size="sm"
                onClick={() =>
                  checkRule({
                    actor,
                    action,
                    effect,
                    scope: buildScope(),
                    reason,
                    sample_payload: {
                      ...(samplePath.trim() ? { path: samplePath.trim() } : {}),
                      ...(sampleSpend.trim() ? { spend_usd: Number(sampleSpend) } : {}),
                    },
                  })
                }
              >
                Check rule
              </Button>
              <Button
                size="sm"
                variant="primary"
                onClick={async () => {
                  await createRule({ actor, action, effect, scope: buildScope(), reason });
                  setReason('');
                }}
              >
                Save rule
              </Button>
            </div>
          </div>

          {checkResult && (
            <AlertBox tone={checkResult.sample_outcome === 'deny' ? 'warn' : 'info'}>
              Preview outcome: <strong>{String(checkResult.sample_outcome)}</strong>
            </AlertBox>
          )}
        </section>

        <section className="lumi-card" style={{ padding: '16px 18px' }}>
          <h3 style={{ margin: '0 0 12px', fontSize: 15 }}>Active & saved rules</h3>
          {isLoading ? (
            <ListStateView kind="loading" />
          ) : isError ? (
            <ListStateView kind="error" actionLabel="Try again" onAction={() => refetch()} />
          ) : rules.length === 0 ? (
            <ListStateView kind="empty" title="No rules configured" description="Add a rule on the left to control actors, folders, and spend." />
          ) : (
            <table style={{ width: '100%', borderCollapse: 'collapse' }}>
              <thead>
                <tr style={{ textAlign: 'left', fontSize: 11, textTransform: 'uppercase', color: 'var(--text-3)' }}>
                  <th style={{ padding: '6px 8px', borderBottom: '1px solid var(--border)' }}>Actor</th>
                  <th style={{ padding: '6px 8px', borderBottom: '1px solid var(--border)' }}>Action</th>
                  <th style={{ padding: '6px 8px', borderBottom: '1px solid var(--border)' }}>Effect</th>
                  <th style={{ padding: '6px 8px', borderBottom: '1px solid var(--border)' }}>Scope</th>
                  <th style={{ padding: '6px 8px', borderBottom: '1px solid var(--border)' }}>Status</th>
                </tr>
              </thead>
              <tbody>
                {rules.map((r) => (
                  <tr key={r.id}>
                    <td style={{ padding: '8px', borderBottom: '1px solid var(--border)' }}>{r.actor}</td>
                    <td style={{ padding: '8px', borderBottom: '1px solid var(--border)', fontFamily: 'var(--font-mono)', fontSize: 12 }}>{r.action}</td>
                    <td style={{ padding: '8px', borderBottom: '1px solid var(--border)' }}>
                      <Badge tone={r.effect === 'deny' ? 'err' : r.effect === 'ask' ? 'warn' : 'ok'}>{r.effect}</Badge>
                    </td>
                    <td style={{ padding: '8px', borderBottom: '1px solid var(--border)', fontSize: 11.5 }}>{JSON.stringify(r.scope)}</td>
                    <td style={{ padding: '8px', borderBottom: '1px solid var(--border)' }}>
                      {r.is_active ? (
                        <Button size="sm" onClick={() => deleteRule(r.id)}>Disable</Button>
                      ) : (
                        <Badge tone="neutral">Disabled</Badge>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </section>
      </div>
    </div>
  );
}
