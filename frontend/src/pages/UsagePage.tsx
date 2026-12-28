import { useState } from 'react';
import {
  useGetCrashReportPreviewQuery,
  useGetCrashReportSettingsQuery,
  useGetQualitySummaryQuery,
  useGetUsageReportQuery,
  useLazyComparePromptsQuery,
  useLazyLookupMonitoringRunQuery,
  useRecordQualityResultMutation,
  useSetCrashReportSettingsMutation,
  useSimulateBudgetQuery,
} from '../api/lumiApi';
import { Badge, Button, Input } from '../components/atoms';
import { AlertBox } from '../components/molecules';

export function UsagePage() {
  const [budget, setBudget] = useState(40);
  const [runLookupId, setRunLookupId] = useState('');
  const [reqType, setReqType] = useState('summary');
  const [leftPrompt, setLeftPrompt] = useState('v1');
  const [rightPrompt, setRightPrompt] = useState('v2');
  const [evalScore, setEvalScore] = useState('0.85');
  const [evalVer, setEvalVer] = useState('v1');

  const { data: report } = useGetUsageReportQuery(30);
  const { data: budgetSim } = useSimulateBudgetQuery({ budget_usd: budget, days: 30 });
  const [triggerLookup, { data: runDetail, isError: lookupError }] = useLazyLookupMonitoringRunQuery();
  const { data: qualitySummary = [] } = useGetQualitySummaryQuery();
  const [recordQuality] = useRecordQualityResultMutation();
  const [triggerCompare, { data: promptCmp }] = useLazyComparePromptsQuery();
  const { data: crashSettings } = useGetCrashReportSettingsQuery();
  const [setCrashSettings] = useSetCrashReportSettingsMutation();
  const { data: crashPreview } = useGetCrashReportPreviewQuery();

  const series = report?.daily_series ?? [];
  const maxCost = Math.max(0.01, ...series.map((s) => s.cost_usd));

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 16 }}>
      <div style={{ display: 'grid', gridTemplateColumns: 'repeat(4, minmax(0, 1fr))', gap: 12 }}>
        <div className="lumi-card" style={{ padding: '12px 16px' }}>
          <div style={{ fontSize: 12, color: 'var(--text-3)' }}>This month so far</div>
          <div style={{ fontSize: 22, fontWeight: 700 }}>${(report?.totals.cost_usd ?? 0).toFixed(2)}</div>
        </div>
        <div className="lumi-card" style={{ padding: '12px 16px' }}>
          <div style={{ fontSize: 12, color: 'var(--text-3)' }}>Forecast (30 days)</div>
          <div style={{ fontSize: 22, fontWeight: 700 }}>${(report?.forecast.projected_cost_usd ?? 0).toFixed(2)}</div>
        </div>
        <div className="lumi-card" style={{ padding: '12px 16px' }}>
          <div style={{ fontSize: 12, color: 'var(--text-3)' }}>Budget</div>
          <div style={{ fontSize: 22, fontWeight: 700 }}>${budget}</div>
        </div>
        <div className="lumi-card" style={{ padding: '12px 16px' }}>
          <div style={{ fontSize: 12, color: 'var(--text-3)' }}>Confidence</div>
          <div style={{ fontSize: 18, fontWeight: 700 }}>{report?.forecast.confidence ?? 'low'}</div>
        </div>
      </div>

      <div style={{ display: 'grid', gridTemplateColumns: 'minmax(0, 1fr) 320px', gap: 16 }}>
        <section className="lumi-card" style={{ padding: '16px 18px', display: 'flex', flexDirection: 'column', gap: 10 }}>
          <h3 style={{ margin: 0, fontSize: 15 }}>Daily cost with forecast (USD)</h3>
          <svg viewBox="0 0 460 120" style={{ width: '100%', height: 120 }} role="img" aria-label="Daily cost chart">
            <line x1="16" y1="104" x2="444" y2="104" stroke="var(--border)" />
            <line x1="16" y1="12" x2="16" y2="104" stroke="var(--border)" />
            {series.length > 0 && (
              <polyline
                fill="none"
                stroke="var(--primary)"
                strokeWidth="2.5"
                points={series
                  .map((p, i) => {
                    const x = 16 + (i / Math.max(1, series.length - 1)) * 428;
                    const y = 104 - (p.cost_usd / maxCost) * 86;
                    return `${x},${y}`;
                  })
                  .join(' ')}
              />
            )}
          </svg>
          <p style={{ margin: 0, fontSize: 12, color: 'var(--text-3)' }}>
            {report?.forecast.limitations ?? 'Linear projection based on recent active days only.'}
          </p>
        </section>

        <section className="lumi-card" style={{ padding: '16px 18px', display: 'flex', flexDirection: 'column', gap: 10 }}>
          <h3 style={{ margin: 0, fontSize: 15 }}>What if my budget were…</h3>
          <div style={{ fontSize: 22, fontWeight: 700 }}>${budget}</div>
          <input
            type="range"
            min={1}
            max={200}
            value={budget}
            onChange={(e) => setBudget(Number(e.target.value))}
            aria-label="What-if budget slider"
          />
          {budgetSim && (
            <AlertBox tone={budgetSim.status === 'within_budget' ? 'info' : 'warn'}>
              {budgetSim.status === 'within_budget'
                ? `Within budget! Surplus: $${budgetSim.surplus_or_deficit_usd.toFixed(2)}`
                : `Over budget by $${Math.abs(budgetSim.surplus_or_deficit_usd).toFixed(2)}`}
              {budgetSim.recommended_cheaper_model && (
                <div>Cheaper model available: <strong>{budgetSim.recommended_cheaper_model.id}</strong></div>
              )}
            </AlertBox>
          )}
        </section>
      </div>

      <section className="lumi-card" style={{ padding: '16px 18px', display: 'flex', flexDirection: 'column', gap: 10 }}>
        <h3 style={{ margin: 0, fontSize: 15 }}>Find a run by ID (no private data shown)</h3>
        <div style={{ display: 'flex', gap: 8 }}>
          <Input value={runLookupId} onChange={(e) => setRunLookupId(e.target.value)} placeholder="Paste run_id…" />
          <Button variant="primary" disabled={!runLookupId.trim()} onClick={() => triggerLookup(runLookupId.trim())}>
            Look up
          </Button>
        </div>
        {lookupError && <AlertBox tone="warn">Run not found.</AlertBox>}
        {runDetail && (
          <div style={{ fontSize: 12.5, padding: 10, borderRadius: 6, background: 'var(--bg-sunken)' }}>
            <strong>{runDetail.run_id}</strong> · {runDetail.assistants.join(', ')} · {runDetail.attempts} attempt(s) · ${runDetail.total_cost_usd.toFixed(5)} · <Badge tone="ok">private data hidden</Badge>
          </div>
        )}
      </section>

      <div style={{ display: 'grid', gridTemplateColumns: 'minmax(0, 1fr) 340px', gap: 16 }}>
        <section className="lumi-card" style={{ padding: '16px 18px', display: 'flex', flexDirection: 'column', gap: 10 }}>
          <h3 style={{ margin: 0, fontSize: 15 }}>Quality & prompt version comparison</h3>
          <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
            <Input value={reqType} onChange={(e) => setReqType(e.target.value)} placeholder="Request type" style={{ width: 130 }} />
            <Input value={evalVer} onChange={(e) => setEvalVer(e.target.value)} placeholder="Version" style={{ width: 80 }} />
            <Input value={evalScore} onChange={(e) => setEvalScore(e.target.value)} type="number" step="0.01" min="0" max="1" style={{ width: 80 }} />
            <Button size="sm" onClick={() => recordQuality({ request_type: reqType, prompt_version: evalVer, score: Number(evalScore) })}>
              Record score
            </Button>
          </div>

          {qualitySummary.map((q) => (
            <div key={`${q.request_type}-${q.prompt_version}`} style={{ display: 'flex', justifyContent: 'space-between', fontSize: 12.5, borderBottom: '1px solid var(--border)', paddingBottom: 6 }}>
              <span>{q.request_type} · <strong>{q.prompt_version}</strong> (n={q.count})</span>
              <span>mean {q.mean_score.toFixed(3)} ± {q.std_dev.toFixed(3)}</span>
            </div>
          ))}

          <div style={{ display: 'flex', gap: 8, alignItems: 'center', flexWrap: 'wrap', paddingTop: 6 }}>
            <Input value={leftPrompt} onChange={(e) => setLeftPrompt(e.target.value)} style={{ width: 80 }} />
            <span>vs</span>
            <Input value={rightPrompt} onChange={(e) => setRightPrompt(e.target.value)} style={{ width: 80 }} />
            <Button size="sm" variant="primary" onClick={() => triggerCompare({ request_type: reqType, left: leftPrompt, right: rightPrompt })}>
              Run comparison
            </Button>
          </div>
          {promptCmp && (
            <AlertBox tone={promptCmp.is_real_difference ? 'info' : 'warn'}>
              <strong>{promptCmp.verdict}:</strong> {promptCmp.explanation}
            </AlertBox>
          )}
        </section>

        <section className="lumi-card" style={{ padding: '16px 18px', display: 'flex', flexDirection: 'column', gap: 10 }}>
          <h3 style={{ margin: 0, fontSize: 15 }}>Crash reports (off by default)</h3>
          <Button
            variant={crashSettings?.enabled ? 'primary' : 'default'}
            onClick={() => setCrashSettings(!crashSettings?.enabled)}
          >
            {crashSettings?.enabled ? 'Opted in (click to turn off)' : 'Off — stays on this computer'}
          </Button>
          {crashPreview && (
            <pre style={{ margin: 0, padding: 8, borderRadius: 6, background: 'var(--bg-sunken)', fontSize: 11, overflowX: 'auto' }}>
              {JSON.stringify(crashPreview, null, 2)}
            </pre>
          )}
        </section>
      </div>
    </div>
  );
}
