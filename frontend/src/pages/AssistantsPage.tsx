import { useState } from 'react';
import {
  useCreateCustomAssistantMutation,
  useCreatePluginMutation,
  useDispatchRouterMutation,
  useListCustomAssistantsQuery,
  useListPluginsQuery,
  useSubmitRouterFeedbackMutation,
  useToggleCustomAssistantMutation,
  useTogglePluginMutation,
} from '../api/lumiApi';
import type { RouteDispatchResponse } from '../api/types';
import { Badge, Button, Input, Select, Textarea } from '../components/atoms';
import { AlertBox, FilterChips } from '../components/molecules';

export function AssistantsPage() {
  const [tab, setTab] = useState<'router' | 'manage'>('router');
  const [query, setQuery] = useState('');
  const [result, setResult] = useState<RouteDispatchResponse | null>(null);
  const [wrongTarget, setWrongTarget] = useState('task');
  const [notice, setNotice] = useState<string | null>(null);

  const [caName, setCaName] = useState('');
  const [caKeywords, setCaKeywords] = useState('');
  const [caPerms, setCaPerms] = useState('notes:read');
  const [caPrompt, setCaPrompt] = useState('');

  const [plName, setPlName] = useState('');
  const [plPerms, setPlPerms] = useState('files:read');

  const [dispatchRouter, { isLoading: routing }] = useDispatchRouterMutation();
  const [sendFeedback] = useSubmitRouterFeedbackMutation();
  const { data: customAssistants = [] } = useListCustomAssistantsQuery();
  const [createCustom] = useCreateCustomAssistantMutation();
  const [toggleCustom] = useToggleCustomAssistantMutation();
  const { data: plugins = [] } = useListPluginsQuery();
  const [createPlugin] = useCreatePluginMutation();
  const [togglePlugin] = useTogglePluginMutation();

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 16 }}>
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: 10 }}>
        <div>
          <h2 style={{ margin: 0, fontSize: 18 }}>One place to ask, assistants & plug-ins</h2>
          <span style={{ fontSize: 12.5, color: 'var(--text-2)' }}>
            Lumi picks the right assistant(s), shows why, and lists every permission up front.
          </span>
        </div>
        <FilterChips
          options={[
            { value: 'router', label: 'One place to ask' },
            { value: 'manage', label: 'Your assistants & plug-ins' },
          ]}
          activeValue={tab}
          onChange={(v) => setTab(v as typeof tab)}
        />
      </div>

      {notice && <AlertBox tone="info">{notice}</AlertBox>}

      {tab === 'router' && (
        <section className="lumi-card" style={{ padding: '20px 22px', display: 'flex', flexDirection: 'column', gap: 14 }}>
          <form
            onSubmit={async (e) => {
              e.preventDefault();
              if (!query.trim()) return;
              setNotice(null);
              const res = await dispatchRouter({ message: query.trim() }).unwrap();
              setResult(res);
            }}
            style={{ display: 'flex', gap: 8 }}
          >
            <Input
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              placeholder="Ask anything — e.g. 'Sort out my week and add a budget task'…"
            />
            <Button type="submit" variant="primary" disabled={routing || !query.trim()}>
              {routing ? 'Routing…' : 'Go'}
            </Button>
          </form>

          {result && result.none_fits && (
            <AlertBox tone="warn">
              <strong>No assistant fits this request.</strong> Create a custom assistant or add a plug-in with matching keywords.
              <div style={{ marginTop: 8 }}>
                <Button size="sm" onClick={() => setTab('manage')}>+ Create an assistant / tool</Button>
              </div>
            </AlertBox>
          )}

          {result && !result.none_fits && (
            <div style={{ border: '1px solid var(--border)', borderRadius: 10, padding: 14, display: 'flex', flexDirection: 'column', gap: 10, background: 'var(--bg-base)' }}>
              <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
                <Badge tone="ok">Sent to {result.handled_by.length} assistant(s): {result.handled_by.join(', ')}</Badge>
              </div>
              <div style={{ fontSize: 13, color: 'var(--text-2)' }}>
                <strong>Why:</strong> {result.reason}
              </div>
              <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(220px, 1fr))', gap: 10 }}>
                {result.candidates.map((c) => (
                  <div key={c.assistant} className="lumi-card" style={{ padding: 10, fontSize: 12.5 }}>
                    <strong>{c.assistant}</strong> <Badge tone="neutral">{c.kind}</Badge>
                    <div style={{ color: 'var(--text-2)', marginTop: 4 }}>{c.reason}</div>
                    <div style={{ marginTop: 6, display: 'flex', gap: 4, flexWrap: 'wrap' }}>
                      {c.permissions.map((p) => <Badge key={p} tone="neutral">{p}</Badge>)}
                    </div>
                  </div>
                ))}
              </div>
              <div style={{ display: 'flex', gap: 8, alignItems: 'center', borderTop: '1px solid var(--border)', paddingTop: 10, flexWrap: 'wrap' }}>
                <span style={{ fontSize: 12.5, color: 'var(--text-2)' }}>Wrong assistant?</span>
                <Select value={wrongTarget} onChange={(e) => setWrongTarget(e.target.value)}>
                  <option value="general">general</option>
                  <option value="personalised">personalised</option>
                  <option value="calendar">calendar</option>
                  <option value="task">task</option>
                  {customAssistants.map((ca) => (
                    <option key={ca.id} value={ca.name}>{ca.name}</option>
                  ))}
                </Select>
                <Button
                  size="sm"
                  onClick={async () => {
                    await sendFeedback({
                      message: result.message,
                      predicted_assistants: result.handled_by,
                      corrected_assistant: wrongTarget,
                    });
                    setNotice(`Feedback saved — preferred assistant: ${wrongTarget}.`);
                  }}
                >
                  Send to a different assistant
                </Button>
              </div>
            </div>
          )}
        </section>
      )}

      {tab === 'manage' && (
        <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 16, alignItems: 'start' }}>
          <section className="lumi-card" style={{ padding: '16px 18px', display: 'flex', flexDirection: 'column', gap: 10 }}>
            <h3 style={{ margin: 0, fontSize: 15 }}>Your custom assistants</h3>
            <Input value={caName} onChange={(e) => setCaName(e.target.value)} placeholder="Assistant name (e.g. budget_helper)" />
            <Input value={caKeywords} onChange={(e) => setCaKeywords(e.target.value)} placeholder="Routing keywords (comma separated)" />
            <Input value={caPerms} onChange={(e) => setCaPerms(e.target.value)} placeholder="Permissions (e.g. notes:read, tasks:write)" />
            <Textarea value={caPrompt} onChange={(e) => setCaPrompt(e.target.value)} placeholder="System instructions…" style={{ minHeight: 70 }} />
            <Button
              size="sm"
              variant="primary"
              onClick={async () => {
                if (!caName.trim()) return;
                await createCustom({
                  name: caName.trim(),
                  description: 'Custom assistant',
                  system_prompt: caPrompt,
                  routing_keywords: caKeywords.split(',').map((s) => s.trim()).filter(Boolean),
                  permissions: caPerms.split(',').map((s) => s.trim()).filter(Boolean),
                });
                setCaName('');
                setCaKeywords('');
                setCaPrompt('');
              }}
            >
              + New assistant
            </Button>
            {customAssistants.map((ca) => (
              <div key={ca.id} style={{ padding: 10, border: '1px solid var(--border)', borderRadius: 6, display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 8 }}>
                <div>
                  <strong>{ca.name}</strong>
                  <div style={{ fontSize: 11.5, color: 'var(--text-3)' }}>
                    Permissions: {ca.permissions.join(', ') || 'none'}
                  </div>
                </div>
                <Button size="sm" onClick={() => toggleCustom({ id: ca.id, is_active: !ca.is_active })}>
                  {ca.is_active ? 'On' : 'Off'}
                </Button>
              </div>
            ))}
          </section>

          <section className="lumi-card" style={{ padding: '16px 18px', display: 'flex', flexDirection: 'column', gap: 10 }}>
            <h3 style={{ margin: 0, fontSize: 15 }}>Plug-ins & outside tools</h3>
            <Input value={plName} onChange={(e) => setPlName(e.target.value)} placeholder="Plug-in name (e.g. invoice_checker)" />
            <Input value={plPerms} onChange={(e) => setPlPerms(e.target.value)} placeholder="Permissions (e.g. files:read)" />
            <Button
              size="sm"
              variant="primary"
              onClick={async () => {
                if (!plName.trim()) return;
                await createPlugin({
                  name: plName.trim(),
                  description: 'Local tool plug-in',
                  kind: 'local_tool',
                  permissions: plPerms.split(',').map((s) => s.trim()).filter(Boolean),
                });
                setPlName('');
              }}
            >
              + Add plug-in
            </Button>
            {plugins.map((pl) => (
              <div key={pl.id} style={{ padding: 10, border: '1px solid var(--border)', borderRadius: 6, display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 8 }}>
                <div>
                  <strong>{pl.name}</strong>
                  <div style={{ fontSize: 11.5, color: 'var(--text-3)' }}>
                    Permissions: {pl.permissions.join(', ') || 'none'}
                  </div>
                </div>
                <Button size="sm" onClick={() => togglePlugin({ id: pl.id, is_enabled: !pl.is_enabled })}>
                  {pl.is_enabled ? 'On' : 'Off'}
                </Button>
              </div>
            ))}
          </section>
        </div>
      )}
    </div>
  );
}
