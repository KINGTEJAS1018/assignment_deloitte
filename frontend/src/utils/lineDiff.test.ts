import { describe, expect, it } from 'vitest';
import { computeLineDiff, computeWindowRange } from './lineDiff';

describe('M2 lineDiff helper', () => {
  it('detects added, removed, and unchanged lines accurately', () => {
    const res = computeLineDiff('alpha\nbeta\ngamma', 'alpha\nbeta 2\ngamma\ndelta');
    expect(res.removed).toBe(1);
    expect(res.added).toBe(2);
    expect(res.lines.some((l) => l.type === 'remove' && l.text === 'beta')).toBe(true);
    expect(res.lines.some((l) => l.type === 'add' && l.text === 'delta')).toBe(true);
  });
});

describe('M2 WindowedList math', () => {
  it('renders only a small visible slice for 5,000 items', () => {
    const range = computeWindowRange(2500, 460, 50, 5000, 5);
    expect(range.totalHeight).toBe(250000);
    expect(range.end - range.start).toBeLessThan(30);
    expect(range.offsetY).toBe(range.start * 50);
  });
});
