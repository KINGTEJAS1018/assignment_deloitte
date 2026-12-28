import { useState } from 'react';
import {
  useGetUsageSummaryQuery,
  useListLLMModelsQuery,
  useListLLMUsageQuery,
  useSetDefaultLLMModelMutation,
} from '../api/lumiApi';
import type { FriendlyApiError } from '../api/types';
import { Badge, Button } from '../components/atoms';
import { AlertBox, ListStateView } from '../components/molecules';

export function ModelsPage() {
  const { data: models = [], isLoading, isError, refetch } = useListLLMModelsQuery();
  const { data: summary } = useGetUsageSummaryQuery();
  const { data: usage = [] } = useListLLMUsageQuery(40);
  const [setDefaultModel] = useSetDefaultLLMModelMutation();
  const [switchError, setSwitchError] = useState<string | null>(null);
  const [switchOk, setSwitchOk] = useState<string | null>(null);

  const failedTries = usage.filter((u) => u.status !== 'success').length;

  async function handleSetDefault(modelId: string) {
    setSwitchError(null);
    setSwitchOk(null);
    try {
      await setDefaultModel(modelId).unwrap();
      setSwitchOk(`Default model switched to ${modelId}.`);
    } catch (err) {
      const f = err as FriendlyApiError;
      setSwitchError(`Cannot make '${modelId}' the default: ${f?.message ?? 'Model check failed.'}`);
    }
  }

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 16 }}>
      <div style={{ display: 'grid', gridTemplateColumns: 'repeat(3, minmax(0, 1fr))', gap: 12 }}>
        <div className="lumi-card" style={{ padding: '12px 16px' }}>
          <div style={{ fontSize: 12, color: 'var(--text-3)' }}>Total cost</div>
          <div style={{ fontSize: 22, fontWeight: 700 }}>${(summary?.total_cost_usd ?? 0).toFixed(4)}</div>
        </div>
        <div className="lumi-card" style={{ padding: '12px 16px' }}>
          <div style={{ fontSize: 12, color: 'var(--text-3)' }}>Total requests</div>
          <div style={{ fontSize: 22, fontWeight: 700 }}>{summary?.total_requests ?? usage.length}</div>
        </div>
        <div className="lumi-card" style={{ padding: '12px 16px' }}>
          <div style={{ fontSize: 12, color: 'var(--text-3)' }}>Failed tries</div>
          <div style={{ fontSize: 22, fontWeight: 700 }}>{failedTries}</div>
        </div>
      </div>

      <section className="lumi-card" style={{ padding: '16px 18px' }}>
        <h2 style={{ margin: '0 0 12px', fontSize: 16 }}>Providers, models & pricing</h2>
        {switchError && <AlertBox tone="err">{switchError}</AlertBox>}
        {switchOk && <AlertBox tone="info">{switchOk}</AlertBox>}

        {isLoading ? (
          <ListStateView kind="loading" />
        ) : isError ? (
          <ListStateView kind="error" actionLabel="Try again" onAction={() => refetch()} />
        ) : (
          <table style={{ width: '100%', borderCollapse: 'collapse' }}>
            <thead>
              <tr style={{ textAlign: 'left', fontSize: 11, textTransform: 'uppercase', color: 'var(--text-3)' }}>
                <th style={{ padding: '6px 8px', borderBottom: '1px solid var(--border)' }}>Provider</th>
                <th style={{ padding: '6px 8px', borderBottom: '1px solid var(--border)' }}>Model</th>
                <th style={{ padding: '6px 8px', borderBottom: '1px solid var(--border)' }}>Input / 1K</th>
                <th style={{ padding: '6px 8px', borderBottom: '1px solid var(--border)' }}>Output / 1K</th>
                <th style={{ padding: '6px 8px', borderBottom: '1px solid var(--border)' }}>Role</th>
                <th style={{ padding: '6px 8px', borderBottom: '1px solid var(--border)' }}>Action</th>
              </tr>
            </thead>
            <tbody>
              {models.map((m) => (
                <tr key={m.id}>
                  <td style={{ padding: '8px', borderBottom: '1px solid var(--border)' }}>{m.provider}</td>
                  <td style={{ padding: '8px', borderBottom: '1px solid var(--border)', fontFamily: 'var(--font-mono)', fontSize: 12.5 }}>{m.id}</td>
                  <td style={{ padding: '8px', borderBottom: '1px solid var(--border)' }}>${m.input_cost_per_1k.toFixed(4)}</td>
                  <td style={{ padding: '8px', borderBottom: '1px solid var(--border)' }}>${m.output_cost_per_1k.toFixed(4)}</td>
                  <td style={{ padding: '8px', borderBottom: '1px solid var(--border)' }}>
                    {m.is_default ? <Badge tone="ok">Default</Badge> : m.is_enabled ? <Badge tone="neutral">Available</Badge> : <Badge tone="err">Disabled</Badge>}
                  </td>
                  <td style={{ padding: '8px', borderBottom: '1px solid var(--border)' }}>
                    {!m.is_default && (
                      <Button size="sm" onClick={() => handleSetDefault(m.id)}>Set default</Button>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </section>

      <section className="lumi-card" style={{ padding: '16px 18px' }}>
        <h2 style={{ margin: '0 0 12px', fontSize: 16 }}>Recent attempts, fallbacks & cost</h2>
        {usage.length === 0 ? (
          <ListStateView kind="empty" title="No model calls yet" description="Chat with an assistant to see per-message cost and fallback history." />
        ) : (
          <table style={{ width: '100%', borderCollapse: 'collapse' }}>
            <thead>
              <tr style={{ textAlign: 'left', fontSize: 11, textTransform: 'uppercase', color: 'var(--text-3)' }}>
                <th style={{ padding: '6px 8px', borderBottom: '1px solid var(--border)' }}>Assistant</th>
                <th style={{ padding: '6px 8px', borderBottom: '1px solid var(--border)' }}>Model</th>
                <th style={{ padding: '6px 8px', borderBottom: '1px solid var(--border)' }}>Status</th>
                <th style={{ padding: '6px 8px', borderBottom: '1px solid var(--border)' }}>Reason</th>
                <th style={{ padding: '6px 8px', borderBottom: '1px solid var(--border)' }}>Cost</th>
              </tr>
            </thead>
            <tbody>
              {usage.map((u) => (
                <tr key={u.id}>
                  <td style={{ padding: '8px', borderBottom: '1px solid var(--border)' }}>{u.assistant_name}</td>
                  <td style={{ padding: '8px', borderBottom: '1px solid var(--border)', fontFamily: 'var(--font-mono)', fontSize: 12 }}>{u.model_id}</td>
                  <td style={{ padding: '8px', borderBottom: '1px solid var(--border)' }}>
                    <Badge tone={u.status === 'success' ? 'ok' : 'err'}>{u.status}</Badge>
                    {u.error_message && <div style={{ fontSize: 11, color: 'var(--err-text)' }}>{u.error_message}</div>}
                  </td>
                  <td style={{ padding: '8px', borderBottom: '1px solid var(--border)', fontSize: 12 }}>{u.selected_reason}</td>
                  <td style={{ padding: '8px', borderBottom: '1px solid var(--border)', fontFamily: 'var(--font-mono)', fontSize: 12 }}>${u.cost_usd.toFixed(5)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </section>
    </div>
  );
}
