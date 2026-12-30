import { useEffect, useRef, useState } from 'react';
import { Link } from 'react-router-dom';
import {
  resumeAssistantStream,
  startAssistantStream,
  stopAssistantStreamRemote,
} from '../api/streamClient';
import type { AssistantActionCard, AssistantName } from '../api/types';
import { Badge, Button, Input } from '../components/atoms';
import { AlertBox, FilterChips } from '../components/molecules';
import { useAppSelector } from '../store';
import { parseSafeMarkdown } from '../utils/safeMarkdown';

interface ChatMessage {
  id: string;
  role: 'user' | 'assistant';
  assistant?: AssistantName;
  text: string;
  status: 'done' | 'streaming' | 'stopped' | 'dropped' | 'resumed' | 'error';
  errorMessage?: string;
  costUsd?: number;
  tokens?: number;
  modelId?: string;
  actions?: AssistantActionCard[];
  streamId?: string;
  lastCursor?: number;
  expanded?: boolean;
}

const LONG_MSG_THRESHOLD = 900;

function SafeMarkdownView({ text }: { text: string }) {
  const blocks = parseSafeMarkdown(text);
  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 6 }}>
      {blocks.map((block, i) => {
        if (block.type === 'heading') {
          return <strong key={i} style={{ fontSize: 14.5 }}>{block.text}</strong>;
        }
        if (block.type === 'code') {
          return (
            <pre
              key={i}
              style={{
                margin: 0,
                padding: '8px 10px',
                borderRadius: 6,
                background: 'var(--bg-sunken)',
                border: '1px solid var(--border)',
                fontFamily: 'var(--font-mono)',
                fontSize: 12,
                overflowX: 'auto',
              }}
            >
              {block.text}
            </pre>
          );
        }
        if (block.type === 'list') {
          return (
            <ul key={i} style={{ margin: '2px 0', paddingLeft: 18 }}>
              {block.items.map((item, j) => (
                <li key={j}>{item}</li>
              ))}
            </ul>
          );
        }
        return <p key={i} style={{ margin: 0, overflowWrap: 'anywhere' }}>{block.text}</p>;
      })}
    </div>
  );
}

function actionLinkFor(card: AssistantActionCard): string {
  if (card.entity_type === 'task') return '/tasks';
  if (card.entity_type === 'note') return '/notes';
  if (card.entity_type === 'event') return '/calendar';
  return '/chat';
}

const CHAT_STORAGE_KEY = 'lumi_chat_state';

function loadStoredChat(): { messages: ChatMessage[]; conversationId: string | null } {
  try {
    const raw = window.sessionStorage.getItem(CHAT_STORAGE_KEY);
    if (!raw) return { messages: [], conversationId: null };
    const parsed = JSON.parse(raw) as { messages?: ChatMessage[]; conversationId?: string | null };
    return {
      messages: Array.isArray(parsed.messages) ? parsed.messages : [],
      conversationId: parsed.conversationId ?? null,
    };
  } catch {
    return { messages: [], conversationId: null };
  }
}

export function ChatPage() {
  const conn = useAppSelector((s) => s.connection);
  const [assistant, setAssistant] = useState<AssistantName>('general');
  const [input, setInput] = useState('');
  const [messages, setMessages] = useState<ChatMessage[]>(() => loadStoredChat().messages);
  const [conversationId, setConversationId] = useState<string | null>(() => loadStoredChat().conversationId);
  const [isStreaming, setIsStreaming] = useState(false);

  useEffect(() => {
    try {
      window.sessionStorage.setItem(
        CHAT_STORAGE_KEY,
        JSON.stringify({ messages, conversationId })
      );
    } catch {
      // Ignore storage errors
    }
  }, [messages, conversationId]);

  const abortRef = useRef<AbortController | null>(null);
  const activeStreamIdRef = useRef<string>('');

  function patchMessage(id: string, patch: Partial<ChatMessage>) {
    setMessages((prev) => prev.map((m) => (m.id === id ? { ...m, ...patch } : m)));
  }

  async function handleSend(overrideText?: string) {
    const text = (overrideText ?? input).trim();
    if (!text || isStreaming) return;
    if (!overrideText) setInput('');

    const userMsg: ChatMessage = {
      id: `u-${Date.now()}`,
      role: 'user',
      text,
      status: 'done',
    };
    const asstId = `a-${Date.now() + 1}`;
    const asstMsg: ChatMessage = {
      id: asstId,
      role: 'assistant',
      assistant,
      text: '',
      status: 'streaming',
    };
    setMessages((prev) => [...prev, userMsg, asstMsg]);
    setIsStreaming(true);

    const controller = new AbortController();
    abortRef.current = controller;
    activeStreamIdRef.current = '';
    let accText = '';

    await startAssistantStream(
      conn.baseUrl,
      conn.token,
      { assistant, message: text, conversation_id: conversationId },
      controller.signal,
      {
        onStarted: (sid) => {
          activeStreamIdRef.current = sid;
          patchMessage(asstId, { streamId: sid });
        },
        onReset: () => {
          accText = '';
          patchMessage(asstId, { text: '' });
        },
        onToken: (tok, cursor) => {
          accText += tok;
          patchMessage(asstId, { text: accText, lastCursor: cursor });
        },
        onCompleted: (res) => {
          if (res?.conversation_id) setConversationId(res.conversation_id);
          patchMessage(asstId, {
            text: res?.reply || accText,
            status: 'done',
            modelId: res?.model_id,
            costUsd: res?.cost_usd,
            tokens: (res?.input_tokens ?? 0) + (res?.output_tokens ?? 0),
            actions: res?.actions,
          });
          setIsStreaming(false);
        },
        onCancelled: () => {
          patchMessage(asstId, { status: 'stopped' });
          setIsStreaming(false);
        },
        onError: (msg, _canResume, sid, lastCursor) => {
          patchMessage(asstId, {
            status: 'dropped',
            errorMessage: msg,
            streamId: sid,
            lastCursor,
          });
          setIsStreaming(false);
        },
      }
    );
  }

  async function handleStop() {
    abortRef.current?.abort();
    const sid = activeStreamIdRef.current;
    if (sid) {
      await stopAssistantStreamRemote(conn.baseUrl, conn.token, sid);
    }
    setIsStreaming(false);
  }

  async function handleResume(msg: ChatMessage) {
    if (!msg.streamId || isStreaming) return;
    setIsStreaming(true);
    patchMessage(msg.id, { status: 'streaming', errorMessage: undefined });
    const controller = new AbortController();
    abortRef.current = controller;
    let accText = msg.text;

    await resumeAssistantStream(
      conn.baseUrl,
      conn.token,
      msg.streamId,
      msg.lastCursor ?? 0,
      controller.signal,
      {
        onToken: (tok, cursor) => {
          accText += tok;
          patchMessage(msg.id, { text: accText, lastCursor: cursor });
        },
        onCompleted: (res) => {
          patchMessage(msg.id, {
            text: res?.reply || accText,
            status: 'resumed',
            modelId: res?.model_id,
            costUsd: res?.cost_usd,
            tokens: (res?.input_tokens ?? 0) + (res?.output_tokens ?? 0),
            actions: res?.actions,
          });
          setIsStreaming(false);
        },
        onCancelled: () => {
          patchMessage(msg.id, { status: 'stopped' });
          setIsStreaming(false);
        },
        onError: (errMsg, _canResume, sid, cursor) => {
          patchMessage(msg.id, { status: 'dropped', errorMessage: errMsg, streamId: sid, lastCursor: cursor });
          setIsStreaming(false);
        },
      }
    );
  }

  return (
    <section className="lumi-card" style={{ display: 'flex', flexDirection: 'column', height: 'calc(100vh - 108px)', overflow: 'hidden' }}>
      <div style={{ padding: '12px 16px', borderBottom: '1px solid var(--border)', display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: 10 }}>
        <FilterChips
          options={[
            { value: 'general', label: 'General' },
            { value: 'personalised', label: 'Personal' },
            { value: 'calendar', label: 'Calendar' },
            { value: 'task', label: 'Tasks' },
          ]}
          activeValue={assistant}
          onChange={(v) => setAssistant(v as AssistantName)}
        />
        <Button
          size="sm"
          onClick={() => {
            setMessages([]);
            setConversationId(null);
          }}
        >
          + New chat
        </Button>
      </div>

      <div style={{ flex: 1, overflowY: 'auto', padding: 18, display: 'flex', flexDirection: 'column', gap: 14 }}>
        {messages.length === 0 ? (
          <div style={{ textAlign: 'center', margin: 'auto', maxWidth: 500 }}>
            <div style={{ fontSize: 30, marginBottom: 6 }} aria-hidden="true">✦</div>
            <h2 style={{ margin: '0 0 6px', fontSize: 20 }}>Good day!</h2>
            <p style={{ margin: '0 0 14px', color: 'var(--text-2)' }}>
              Ask about your week, your tasks, your notes, or your documents.
            </p>
            <div style={{ display: 'flex', flexWrap: 'wrap', gap: 8, justifyContent: 'center' }}>
              {[
                'What is on my calendar tomorrow?',
                'Add a task to review the budget',
                'Remember my preferred meeting time is 10am',
              ].map((prompt) => (
                <Button key={prompt} size="sm" onClick={() => handleSend(prompt)}>
                  {prompt}
                </Button>
              ))}
            </div>
          </div>
        ) : (
          messages.map((msg) => {
            const isLong = msg.text.length > LONG_MSG_THRESHOLD && !msg.expanded;
            const displayText = isLong ? `${msg.text.slice(0, LONG_MSG_THRESHOLD)}…` : msg.text;
            return (
              <div
                key={msg.id}
                style={{
                  alignSelf: msg.role === 'user' ? 'flex-end' : 'flex-start',
                  maxWidth: '78%',
                  padding: '10px 14px',
                  borderRadius: 'var(--radius-md)',
                  border: '1px solid var(--border)',
                  background: msg.role === 'user' ? 'var(--primary-soft)' : 'var(--bg-surface)',
                }}
              >
                {msg.role === 'assistant' ? (
                  <>
                    <SafeMarkdownView text={displayText || (msg.status === 'streaming' ? 'Waiting for reply…' : '')} />
                    {isLong && (
                      <Button size="sm" onClick={() => patchMessage(msg.id, { expanded: true })} style={{ marginTop: 6 }}>
                        Show more ({msg.text.length} characters)
                      </Button>
                    )}

                    {msg.actions && msg.actions.length > 0 && (
                      <div style={{ marginTop: 10, display: 'flex', flexDirection: 'column', gap: 6 }}>
                        {msg.actions.map((card, i) => (
                          <div
                            key={i}
                            style={{
                              padding: '8px 10px',
                              borderRadius: 'var(--radius-sm)',
                              border: '1px solid var(--ok-border)',
                              background: 'var(--ok-bg)',
                              fontSize: 12.5,
                              display: 'flex',
                              justifyContent: 'space-between',
                              alignItems: 'center',
                              gap: 10,
                            }}
                          >
                            <span>{card.summary}</span>
                            <Link to={actionLinkFor(card)} style={{ color: 'var(--primary-text)', fontWeight: 600 }}>
                              View
                            </Link>
                          </div>
                        ))}
                      </div>
                    )}

                    {msg.status === 'stopped' && (
                      <div style={{ marginTop: 8, display: 'flex', gap: 8, alignItems: 'center' }}>
                        <Badge tone="warn">Stopped by you</Badge>
                        <Button
                          size="sm"
                          onClick={() =>
                            handleSend(
                              msg.text
                                ? `Continue from: ${msg.text.slice(-120)}`
                                : messages[messages.indexOf(msg) - 1]?.text
                            )
                          }
                        >
                          Continue
                        </Button>
                      </div>
                    )}

                    {msg.status === 'dropped' && (
                      <div style={{ marginTop: 8 }}>
                        <AlertBox tone="err">
                          {msg.errorMessage ?? 'Connection lost. This reply is incomplete.'}
                        </AlertBox>
                        <div style={{ display: 'flex', gap: 8 }}>
                          <Button size="sm" onClick={() => handleSend(messages[messages.indexOf(msg) - 1]?.text)}>
                            Retry
                          </Button>
                          {msg.streamId && (
                            <Button size="sm" variant="primary" onClick={() => handleResume(msg)}>
                              Continue from here
                            </Button>
                          )}
                        </div>
                      </div>
                    )}

                    <div style={{ marginTop: 8, fontSize: 11.5, color: 'var(--text-3)', display: 'flex', gap: 8, flexWrap: 'wrap' }}>
                      <span>{msg.assistant}</span>
                      {msg.modelId && <span>· {msg.modelId}</span>}
                      {msg.tokens ? <span>· {msg.tokens} tokens</span> : null}
                      {msg.costUsd !== undefined && <span>· ${msg.costUsd.toFixed(4)}</span>}
                      {msg.status === 'resumed' && <Badge tone="ok">Resumed after reconnecting</Badge>}
                    </div>
                  </>
                ) : (
                  <span style={{ overflowWrap: 'anywhere' }}>{msg.text}</span>
                )}
              </div>
            );
          })
        )}
      </div>

      <form
        onSubmit={(e) => {
          e.preventDefault();
          handleSend();
        }}
        style={{ padding: '12px 16px', borderTop: '1px solid var(--border)', display: 'flex', gap: 8 }}
      >
        <Input
          value={input}
          onChange={(e) => setInput(e.target.value)}
          placeholder="Message Lumi…"
          disabled={isStreaming}
        />
        {isStreaming ? (
          <Button onClick={handleStop} style={{ borderColor: 'var(--err-border)', color: 'var(--err-text)' }}>
            Stop
          </Button>
        ) : (
          <Button type="submit" variant="primary" disabled={!input.trim()}>
            Send
          </Button>
        )}
      </form>
    </section>
  );
}
