import {
  useDecideApprovalMutation,
  useGetSafetyAlertsQuery,
  useListApprovalsQuery,
} from '../api/lumiApi';
import { Badge, Button } from '../components/atoms';
import { ListStateView } from '../components/molecules';

export function ApprovalsPage() {
  const { data: approvals = [], isLoading, isError, refetch } = useListApprovalsQuery(undefined, {
    refetchOnMountOrArgChange: true,
  });
  const { data: alerts = [] } = useGetSafetyAlertsQuery(undefined, {
    refetchOnMountOrArgChange: true,
  });
  const [decideApproval] = useDecideApprovalMutation();

  return (
    <div style={{ display: 'grid', gridTemplateColumns: 'minmax(0, 1fr) 340px', gap: 16, alignItems: 'start' }}>
      <section className="lumi-card" style={{ padding: '16px 18px', display: 'flex', flexDirection: 'column', gap: 12 }}>
        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 8 }}>
          <h2 style={{ margin: 0, fontSize: 18 }}>Approvals</h2>
          <Button size="sm" onClick={() => refetch()}>Refresh</Button>
        </div>
        {isLoading ? (
          <ListStateView kind="loading" />
        ) : isError ? (
          <ListStateView kind="error" actionLabel="Try again" onAction={() => refetch()} />
        ) : approvals.length === 0 ? (
          <ListStateView kind="empty" title="No approval requests" description="When a rule uses 'ask', pending actions show up here with a 15-minute time-out." />
        ) : (
          approvals.map((ap) => (
            <div key={ap.id} style={{ border: '1px solid var(--border)', borderRadius: 8, padding: 12, display: 'flex', flexDirection: 'column', gap: 8 }}>
              <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 8 }}>
                <strong>{ap.actor} → {ap.action}</strong>
                <Badge tone={ap.status === 'approved' ? 'ok' : ap.status === 'denied' ? 'err' : 'warn'}>
                  {ap.status}
                </Badge>
              </div>
              <pre style={{ margin: 0, padding: 8, borderRadius: 6, background: 'var(--bg-sunken)', fontSize: 11.5, overflowX: 'auto' }}>
                {JSON.stringify(ap.payload, null, 2)}
              </pre>
              <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', fontSize: 12, color: 'var(--text-3)' }}>
                <span>Expires: {new Date(ap.expires_at).toLocaleString()}</span>
                {ap.status === 'pending' && (
                  <div style={{ display: 'flex', gap: 8 }}>
                    <Button size="sm" onClick={() => decideApproval({ id: ap.id, approved: false, reason: 'Denied in UI' })}>
                      Deny
                    </Button>
                    <Button size="sm" variant="primary" onClick={() => decideApproval({ id: ap.id, approved: true, reason: 'Approved in UI' })}>
                      Approve
                    </Button>
                  </div>
                )}
              </div>
            </div>
          ))
        )}
      </section>

      <aside className="lumi-card" style={{ padding: '16px 18px', display: 'flex', flexDirection: 'column', gap: 10 }}>
        <h3 style={{ margin: 0, fontSize: 15 }}>Safety alerts</h3>
        {alerts.length === 0 ? (
          <p style={{ margin: 0, fontSize: 12.5, color: 'var(--text-3)' }}>No unusual spend, blocked access, or denials.</p>
        ) : (
          alerts.map((al) => (
            <div key={al.id} style={{ padding: '8px 10px', borderRadius: 6, border: '1px solid var(--err-border)', background: 'var(--err-bg)', fontSize: 12 }}>
              <strong>{al.action}</strong> · {al.decision}
              <div style={{ color: 'var(--text-2)' }}>Actor: {al.actor}</div>
            </div>
          ))
        )}
      </aside>
    </div>
  );
}
