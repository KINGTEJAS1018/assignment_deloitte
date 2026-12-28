import type { AssistantChatResponse, AssistantName } from './types';
import { assertSameBackendOrigin } from './urlGuard';

export interface StreamHandlers {
  onStarted?: (streamId: string) => void;
  onToken: (token: string, cursor: number) => void;
  onReset?: () => void;
  onCompleted: (result: AssistantChatResponse) => void;
  onCancelled: () => void;
  onError: (message: string, canResume: boolean, streamId?: string, lastCursor?: number) => void;
}

async function consumeSseStream(
  response: Response,
  handlers: StreamHandlers,
  initialStreamId = '',
  initialCursor = 0
): Promise<void> {
  if (!response.body) {
    handlers.onError('Backend returned an empty stream.', false);
    return;
  }

  const reader = response.body.getReader();
  const decoder = new TextDecoder('utf-8');
  let buffer = '';
  let streamId = initialStreamId;
  let cursor = initialCursor;
  let finished = false;

  try {
    while (true) {
      const { value, done } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true });

      const frames = buffer.split('\n\n');
      buffer = frames.pop() ?? '';

      for (const frame of frames) {
        let eventName = 'message';
        let dataRaw = '';
        for (const line of frame.split(/\r?\n/)) {
          if (line.startsWith('id:')) {
            const parsedId = Number(line.slice(3).trim());
            if (Number.isFinite(parsedId)) cursor = parsedId;
          } else if (line.startsWith('event:')) {
            eventName = line.slice(6).trim();
          } else if (line.startsWith('data:')) {
            dataRaw += line.slice(5).trim();
          }
        }
        if (!dataRaw) continue;
        try {
          const payload = JSON.parse(dataRaw) as Record<string, unknown>;
          if (typeof payload.stream_id === 'string' && payload.stream_id) {
            streamId = payload.stream_id;
          }
          if (typeof payload.cursor === 'number') {
            cursor = payload.cursor;
          }
          if (eventName === 'started') {
            handlers.onStarted?.(streamId);
          } else if (eventName === 'token') {
            handlers.onToken(String(payload.token ?? ''), cursor);
          } else if (eventName === 'reset') {
            handlers.onReset?.();
          } else if (eventName === 'completed') {
            finished = true;
            handlers.onCompleted(payload.result as AssistantChatResponse);
          } else if (eventName === 'cancelled') {
            finished = true;
            handlers.onCancelled();
          } else if (eventName === 'failed') {
            finished = true;
            handlers.onError(String(payload.message ?? 'Stream failed.'), false, streamId, cursor);
          }
        } catch {
          // Ignore malformed chunk frame without crashing UI
        }
      }
    }

    if (!finished) {
      handlers.onError('Connection lost. This reply is incomplete.', Boolean(streamId), streamId, cursor);
    }
  } catch (err) {
    if (err instanceof DOMException && err.name === 'AbortError') {
      handlers.onCancelled();
      return;
    }
    handlers.onError('Connection lost. This reply is incomplete.', Boolean(streamId), streamId, cursor);
  }
}

export async function startAssistantStream(
  baseUrl: string,
  token: string,
  body: { assistant: AssistantName; message: string; conversation_id?: string | null; model_id?: string | null },
  signal: AbortSignal,
  handlers: StreamHandlers
): Promise<void> {
  const url = assertSameBackendOrigin(baseUrl, `${baseUrl.replace(/\/+$/, '')}/api/v1/assistants/chat/stream`).toString();
  const response = await fetch(url, {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
      Authorization: `Bearer ${token.trim()}`,
    },
    body: JSON.stringify(body),
    signal,
  });
  if (!response.ok) {
    handlers.onError(`Could not start stream (HTTP ${response.status}).`, false);
    return;
  }
  await consumeSseStream(response, handlers);
}

export async function resumeAssistantStream(
  baseUrl: string,
  token: string,
  streamId: string,
  afterCursor: number,
  signal: AbortSignal,
  handlers: StreamHandlers
): Promise<void> {
  const url = assertSameBackendOrigin(
    baseUrl,
    `${baseUrl.replace(/\/+$/, '')}/api/v1/assistants/streams/${encodeURIComponent(streamId)}?after=${afterCursor}`
  ).toString();
  const response = await fetch(url, {
    method: 'GET',
    headers: { Authorization: `Bearer ${token.trim()}` },
    signal,
  });
  if (!response.ok) {
    handlers.onError(`Could not resume stream (HTTP ${response.status}).`, false);
    return;
  }
  await consumeSseStream(response, handlers, streamId, afterCursor);
}

export async function stopAssistantStreamRemote(
  baseUrl: string,
  token: string,
  streamId: string
): Promise<void> {
  const url = assertSameBackendOrigin(
    baseUrl,
    `${baseUrl.replace(/\/+$/, '')}/api/v1/assistants/streams/${encodeURIComponent(streamId)}`
  ).toString();
  try {
    await fetch(url, {
      method: 'DELETE',
      headers: { Authorization: `Bearer ${token.trim()}` },
    });
  } catch {
    // Best-effort server stop; local AbortController already aborted
  }
}
