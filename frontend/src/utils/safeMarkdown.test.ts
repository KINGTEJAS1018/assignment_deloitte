import { describe, expect, it } from 'vitest';
import { isSafeHttpUrl, parseSafeMarkdown, sanitizeModelText } from './safeMarkdown';

describe('M5 safeMarkdown sanitizer', () => {
  it('strips script tags and blocks javascript: links', () => {
    const dirty = 'Hello <script>alert(1)</script> [click](javascript:alert(2))';
    const clean = sanitizeModelText(dirty);
    expect(clean).not.toContain('<script>');
    expect(clean).toContain('[script removed]');
    expect(clean).toContain('[blocked link]');
    expect(isSafeHttpUrl('javascript:alert(1)')).toBe(false);
    expect(isSafeHttpUrl('https://example.com')).toBe(true);
  });

  it('parses headings, bullet lists, code blocks, and paragraphs safely', () => {
    const blocks = parseSafeMarkdown('# Summary\n- item 1\n- item 2\n```\nconst x = 1;\n```\nDone.');
    expect(blocks.map((b) => b.type)).toEqual(['heading', 'list', 'code', 'paragraph']);
  });
});
