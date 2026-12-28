/**
 * Safe text & Markdown block parser (zero dangerouslySetInnerHTML, zero script/link injection).
 * Strips <script>/<iframe> tags and blocks javascript:/data: links.
 */

export type SafeBlock =
  | { type: 'heading'; text: string }
  | { type: 'code'; text: string }
  | { type: 'list'; items: string[] }
  | { type: 'paragraph'; text: string };

export function sanitizeModelText(raw: string): string {
  return raw
    .replace(/<script[\s\S]*?<\/script>/gi, '[script removed]')
    .replace(/<iframe[\s\S]*?<\/iframe>/gi, '[iframe removed]')
    .replace(/on[a-z]+\s*=\s*["'][^"']*["']/gi, '')
    .replace(/\[([^\]]+)\]\(\s*(javascript|data|vbscript):[^)]*\)/gi, '$1 [blocked link]');
}

export function isSafeHttpUrl(url: string): boolean {
  try {
    const parsed = new URL(url);
    return parsed.protocol === 'http:' || parsed.protocol === 'https:';
  } catch {
    return false;
  }
}

export function parseSafeMarkdown(raw: string): SafeBlock[] {
  const cleaned = sanitizeModelText(raw);
  const lines = cleaned.split(/\r?\n/);
  const blocks: SafeBlock[] = [];
  let inCode = false;
  let codeLines: string[] = [];
  let listItems: string[] = [];

  const flushList = () => {
    if (listItems.length > 0) {
      blocks.push({ type: 'list', items: listItems });
      listItems = [];
    }
  };

  for (const line of lines) {
    if (line.trim().startsWith('```')) {
      flushList();
      if (inCode) {
        blocks.push({ type: 'code', text: codeLines.join('\n') });
        codeLines = [];
        inCode = false;
      } else {
        inCode = true;
      }
      continue;
    }
    if (inCode) {
      codeLines.push(line);
      continue;
    }
    const trimmed = line.trim();
    if (!trimmed) {
      flushList();
      continue;
    }
    if (trimmed.startsWith('#')) {
      flushList();
      blocks.push({ type: 'heading', text: trimmed.replace(/^#+\s*/, '') });
    } else if (/^[-*•]\s+/.test(trimmed)) {
      listItems.push(trimmed.replace(/^[-*•]\s+/, ''));
    } else {
      flushList();
      blocks.push({ type: 'paragraph', text: trimmed });
    }
  }

  flushList();
  if (inCode && codeLines.length > 0) {
    blocks.push({ type: 'code', text: codeLines.join('\n') });
  }
  return blocks;
}
