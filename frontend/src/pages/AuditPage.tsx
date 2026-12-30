import { useState } from 'react';
import {
  useEraseDataMutation,
  useExportDataMutation,
  useGetSafetyAuditQuery,
  useListRedactionsQuery,
  useRevealRedactionMutation,
  useScanRedactionsMutation,
} from '../api/lumiApi';
import { Badge, Button, Input, Textarea } from '../components/atoms';
import { AlertBox, FilterChips, SearchBar } from '../components/molecules';

export function AuditPage() {
  const [tab, setTab] = useState<'audit' | 'redactions' | 'data'>('audit');
  const [search, setSearch] = useState('');
  const [scanText, setScanText] = useState('');
  const [redactedResult, setRedactedResult] = useState<string | null>(null);
  const [redactionNotice, setRedactionNotice] = useState<string | null>(null);
  const [revealedMap, setRevealedMap] = useState<Record<string, string>>({});
  const [eraseToken, setEraseToken] = useState<string | null>(null);
  const [erasePreviewCounts, setErasePreviewCounts] = useState<Record<string, number> | null>(null);
  const [confirmWord, setConfirmWord] = useState('');
  const [dataNotice, setDataNotice] = useState<string | null>(null);

  const { data: audit, refetch: verifyAudit } = useGetSafetyAuditQuery({ q: search, limit: 150 });
  const { data: redactions = [] } = useListRedactionsQuery();
  const [scanRedactions] = useScanRedactionsMutation();
  const [revealRedaction] = useRevealRedactionMutation();
  const [exportData] = useExportDataMutation();
  const [eraseData] = useEraseDataMutation();

  async function handleExport() {
    const res = await exportData(['tasks', 'notes', 'memory']).unwrap();
    const blob = new Blob([JSON.stringify(res, null, 2)], { type: 'application/json' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = 'lumi-data-export.json';
    a.click();
    URL.revokeObjectURL(url);
    setDataNotice('Exported tasks, notes, and memory.');
  }

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 16 }}>
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: 10 }}>
        <h2 style={{ margin: 0, fontSize: 18 }}>Audit log, privacy & data controls</h2>
        <FilterChips
          options={[
            { value: 'audit', label: 'Audit log & verify' },
            { value: 'redactions', label: 'Hidden personal data' },
            { value: 'data', label: 'Export & erase' },
          ]}
          activeValue={tab}
          onChange={(v) => setTab(v as typeof tab)}
        />
      </div>

      {tab === 'audit' && (
        <section className="lumi-card" style={{ padding: '16px 18px', display: 'flex', flexDirection: 'column', gap: 12 }}>
          <div style={{ display: 'flex', gap: 10, alignItems: 'center', flexWrap: 'wrap' }}>
            <SearchBar value={search} placeholder="Search audit records…" onChange={setSearch} onClear={() => setSearch('')} />
            <Button variant="primary" onClick={() => verifyAudit()}>Verify chain</Button>
            {audit && (
              <Badge tone={audit.valid ? 'ok' : 'err'}>
                {audit.valid ? `Verified intact (${audit.checked} checked)` : 'TAMPER DETECTED'}
              </Badge>
            )}
          </div>

          <div style={{ maxHeight: 460, overflowY: 'auto' }}>
            <table style={{ width: '100%', borderCollapse: 'collapse' }}>
              <thead>
                <tr style={{ textAlign: 'left', fontSize: 11, textTransform: 'uppercase', color: 'var(--text-3)' }}>
                  <th style={{ padding: '6px 8px', borderBottom: '1px solid var(--border)' }}>#</th>
                  <th style={{ padding: '6px 8px', borderBottom: '1px solid var(--border)' }}>Actor</th>
                  <th style={{ padding: '6px 8px', borderBottom: '1px solid var(--border)' }}>Action</th>
                  <th style={{ padding: '6px 8px', borderBottom: '1px solid var(--border)' }}>Decision</th>
                  <th style={{ padding: '6px 8px', borderBottom: '1px solid var(--border)' }}>Hash</th>
                </tr>
              </thead>
              <tbody>
                {(audit?.records ?? []).map((r) => (
                  <tr key={r.id}>
                    <td style={{ padding: '7px 8px', borderBottom: '1px solid var(--border)' }}>{r.sequence}</td>
                    <td style={{ padding: '7px 8px', borderBottom: '1px solid var(--border)' }}>{r.actor}</td>
                    <td style={{ padding: '7px 8px', borderBottom: '1px solid var(--border)', fontFamily: 'var(--font-mono)', fontSize: 12 }}>{r.action}</td>
                    <td style={{ padding: '7px 8px', borderBottom: '1px solid var(--border)' }}>
                      <Badge tone={r.decision === 'denied' || r.decision === 'expired_denial' ? 'err' : r.decision === 'approval_required' ? 'warn' : 'ok'}>
                        {r.decision}
                      </Badge>
                    </td>
                    <td style={{ padding: '7px 8px', borderBottom: '1px solid var(--border)', fontFamily: 'var(--font-mono)', fontSize: 11, color: 'var(--text-3)' }}>
                      {r.record_hash.slice(0, 12)}…
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>
      )}

      {tab === 'redactions' && (
        <section className="lumi-card" style={{ padding: '16px 18px', display: 'flex', flexDirection: 'column', gap: 12 }}>
          <h3 style={{ margin: 0, fontSize: 15 }}>What personal data was hidden</h3>
          <Textarea value={scanText} onChange={(e) => setScanText(e.target.value)} placeholder="Paste text to scan & mask emails, phone numbers, API keys, SSNs…" style={{ minHeight: 80 }} />
          <div>
            <Button
              variant="primary"
              onClick={async () => {
                if (!scanText.trim()) return;
                setRedactionNotice(null);
                try {
                  const res = await scanRedactions({ text: scanText, source: 'ui_scan' }).unwrap();
                  setRedactedResult(res.redacted_text);
                  setScanText('');
                  if (res.count === 0) {
                    setRedactionNotice('No matching personal data found (try an email, phone, API key, SSN, or card number).');
                  }
                } catch (err) {
                  const msg =
                    err && typeof err === 'object' && 'message' in err && typeof err.message === 'string'
                      ? err.message
                      : 'Could not scan text for personal data.';
                  setRedactionNotice(msg);
                }
              }}
            >
              Scan & hide personal data
            </Button>
          </div>
          {redactionNotice && <AlertBox tone="warn">{redactionNotice}</AlertBox>}
          {redactedResult && <AlertBox tone="info">Redacted result: {redactedResult}</AlertBox>}

          {redactions.map((item) => (
            <div key={item.id} style={{ padding: '10px 12px', border: '1px solid var(--border)', borderRadius: 6, display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 8 }}>
              <div style={{ fontSize: 12.5 }}>
                <Badge tone="neutral">{item.category}</Badge>{' '}
                <strong style={{ fontFamily: 'var(--font-mono)' }}>
                  {revealedMap[item.id] ?? item.masked_preview}
                </strong>
              </div>
              {item.status !== 'revealed' && !revealedMap[item.id] && (
                <Button
                  size="sm"
                  onClick={async () => {
                    setRedactionNotice(null);
                    try {
                      const res = await revealRedaction(item.id).unwrap();
                      setRevealedMap((prev) => ({ ...prev, [item.id]: res.raw_value }));
                    } catch (err) {
                      const msg =
                        err && typeof err === 'object' && 'message' in err && typeof err.message === 'string'
                          ? err.message
                          : 'Could not undo hiding (check if Dry-run mode is ON).';
                      setRedactionNotice(msg);
                    }
                  }}
                >
                  Undo hiding
                </Button>
              )}
            </div>
          ))}
        </section>
      )}

      {tab === 'data' && (
        <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 16 }}>
          <section className="lumi-card" style={{ padding: '16px 18px', display: 'flex', flexDirection: 'column', gap: 10 }}>
            <h3 style={{ margin: 0, fontSize: 15 }}>Export my data</h3>
            <p style={{ margin: 0, fontSize: 13, color: 'var(--text-2)' }}>
              Download a full JSON copy of your tasks, notes, and memory.
            </p>
            <div>
              <Button variant="primary" onClick={handleExport}>Export my data</Button>
            </div>
            {dataNotice && <AlertBox tone="info">{dataNotice}</AlertBox>}
          </section>

          <section className="lumi-card" style={{ padding: '16px 18px', display: 'flex', flexDirection: 'column', gap: 10, borderColor: 'var(--err-border)' }}>
            <h3 style={{ margin: 0, fontSize: 15, color: 'var(--err-text)' }}>Erase my data</h3>
            <p style={{ margin: 0, fontSize: 13, color: 'var(--text-2)' }}>
              Removes tasks, notes, and memory from this computer. Opens a careful confirmation dialog where you must type <strong>ERASE</strong>.
            </p>
            <div>
              <Button
                style={{ borderColor: 'var(--err-border)', color: 'var(--err-text)' }}
                onClick={async () => {
                  const preview = await eraseData({ scope: ['tasks', 'notes', 'memory'] }).unwrap();
                  setEraseToken(String(preview.confirmation_token ?? ''));
                  setErasePreviewCounts((preview.counts as Record<string, number>) ?? {});
                }}
              >
                Erase everything…
              </Button>
            </div>
          </section>
        </div>
      )}

      {eraseToken && (
        <div
          role="dialog"
          aria-modal="true"
          aria-labelledby="erase-modal-title"
          onKeyDown={(e) => {
            if (e.key === 'Escape') {
              setEraseToken(null);
              setConfirmWord('');
            }
          }}
          style={{
            position: 'fixed',
            inset: 0,
            background: 'rgba(16, 36, 36, 0.5)',
            display: 'grid',
            placeItems: 'center',
            padding: 20,
            zIndex: 120,
          }}
        >
          <div
            className="lumi-card"
            style={{
              width: '100%',
              maxWidth: 420,
              padding: '22px 24px',
              display: 'flex',
              flexDirection: 'column',
              gap: 12,
              borderColor: 'var(--err-border)',
            }}
          >
            <h3 id="erase-modal-title" style={{ margin: 0, fontSize: 17, color: 'var(--err-text)' }}>
              Erase all your data?
            </h3>
            <p style={{ margin: 0, fontSize: 13, color: 'var(--text-2)' }}>
              This permanently removes: <strong>{erasePreviewCounts?.tasks ?? 0}</strong> tasks,{' '}
              <strong>{erasePreviewCounts?.notes ?? 0}</strong> notes, and{' '}
              <strong>{erasePreviewCounts?.memory ?? 0}</strong> memory facts. It cannot be undone.
            </p>
            <label style={{ fontSize: 12.5, fontWeight: 600 }}>
              Type <code>ERASE</code> to confirm
            </label>
            <Input
              autoFocus
              value={confirmWord}
              onChange={(e) => setConfirmWord(e.target.value)}
              placeholder="ERASE"
            />
            <div style={{ display: 'flex', justifyContent: 'flex-end', gap: 8, marginTop: 4 }}>
              <Button onClick={() => { setEraseToken(null); setConfirmWord(''); }}>Cancel</Button>
              <Button
                disabled={confirmWord !== 'ERASE'}
                style={{
                  borderColor: 'var(--err-border)',
                  background: confirmWord === 'ERASE' ? 'var(--err-bg)' : undefined,
                  color: 'var(--err-text)',
                }}
                onClick={async () => {
                  await eraseData({ scope: ['tasks', 'notes', 'memory'], confirmation_token: eraseToken }).unwrap();
                  setEraseToken(null);
                  setConfirmWord('');
                  setDataNotice('Data permanently erased.');
                }}
              >
                Erase everything
              </Button>
            </div>
            <span style={{ fontSize: 11.5, color: 'var(--text-3)' }}>
              Closing this dialog or pressing Esc does nothing to your data.
            </span>
          </div>
        </div>
      )}
    </div>
  );
}
