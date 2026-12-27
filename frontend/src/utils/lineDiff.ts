export interface DiffLine {
  type: 'equal' | 'add' | 'remove';
  text: string;
}

export interface DiffResult {
  lines: DiffLine[];
  added: number;
  removed: number;
}

/**
 * Pure TypeScript LCS line-by-line diff (no external dependency required).
 * Used by NoteHistoryCompare to show added/removed lines side by side.
 */
export function computeLineDiff(leftText: string, rightText: string): DiffResult {
  const a = leftText.split(/\r?\n/);
  const b = rightText.split(/\r?\n/);
  const m = a.length;
  const n = b.length;

  const dp: number[][] = Array.from({ length: m + 1 }, () => new Array<number>(n + 1).fill(0));
  for (let i = m - 1; i >= 0; i--) {
    for (let j = n - 1; j >= 0; j--) {
      dp[i][j] = a[i] === b[j] ? 1 + dp[i + 1][j + 1] : Math.max(dp[i + 1][j], dp[i][j + 1]);
    }
  }

  const lines: DiffLine[] = [];
  let added = 0;
  let removed = 0;
  let i = 0;
  let j = 0;
  while (i < m && j < n) {
    if (a[i] === b[j]) {
      lines.push({ type: 'equal', text: a[i] });
      i++;
      j++;
    } else if (dp[i + 1][j] >= dp[i][j + 1]) {
      lines.push({ type: 'remove', text: a[i] });
      removed++;
      i++;
    } else {
      lines.push({ type: 'add', text: b[j] });
      added++;
      j++;
    }
  }
  while (i < m) {
    lines.push({ type: 'remove', text: a[i++] });
    removed++;
  }
  while (j < n) {
    lines.push({ type: 'add', text: b[j++] });
    added++;
  }

  return { lines, added, removed };
}

export function computeWindowRange(
  scrollTop: number,
  viewportHeight: number,
  itemHeight: number,
  totalCount: number,
  overscan = 5
): { start: number; end: number; offsetY: number; totalHeight: number } {
  const safeHeight = Math.max(1, itemHeight);
  const start = Math.max(0, Math.floor(scrollTop / safeHeight) - overscan);
  const visibleCount = Math.ceil(viewportHeight / safeHeight) + overscan * 2;
  const end = Math.min(totalCount, start + visibleCount);
  return {
    start,
    end,
    offsetY: start * safeHeight,
    totalHeight: totalCount * safeHeight,
  };
}
