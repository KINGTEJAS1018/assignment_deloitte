import { describe, expect, it } from 'vitest';
import { createHistory, pushHistory, redoHistory, undoHistory } from './undoRedo';

describe('M9 custom undo/redo stack', () => {
  it('supports undo, redo, and clears future branch on new edit', () => {
    let h = createHistory(1);
    h = pushHistory(h, 2);
    h = pushHistory(h, 3);
    expect(h.present).toBe(3);

    h = undoHistory(h);
    expect(h.present).toBe(2);
    h = undoHistory(h);
    expect(h.present).toBe(1);
    expect(undoHistory(h).present).toBe(1);

    h = redoHistory(h);
    expect(h.present).toBe(2);

    h = pushHistory(h, 99);
    expect(h.present).toBe(99);
    expect(redoHistory(h).present).toBe(99);
  });
});
