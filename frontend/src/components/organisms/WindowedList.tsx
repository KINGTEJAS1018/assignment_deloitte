import { useState, type ReactNode } from 'react';
import { computeWindowRange } from '../../utils/lineDiff';
import styles from './WindowedList.module.scss';

/**
 * Custom virtualized/windowed list (no third-party library — M2 hard part).
 * Renders only the visible slice + overscan so thousands of items stay smooth.
 */
export function WindowedList<T>({
  items,
  itemHeight,
  maxHeight = 460,
  getKey,
  renderItem,
}: {
  items: T[];
  itemHeight: number;
  maxHeight?: number;
  getKey: (item: T) => string;
  renderItem: (item: T, index: number) => ReactNode;
}) {
  const [scrollTop, setScrollTop] = useState(0);
  const range = computeWindowRange(scrollTop, maxHeight, itemHeight, items.length);
  const visible = items.slice(range.start, range.end);

  return (
    <div
      className={styles.viewport}
      style={{ maxHeight }}
      onScroll={(e) => setScrollTop(e.currentTarget.scrollTop)}
    >
      <div className={styles.spacer} style={{ height: range.totalHeight }}>
        <div className={styles.slice} style={{ transform: `translateY(${range.offsetY}px)` }}>
          {visible.map((item, idx) => (
            <div key={getKey(item)} style={{ height: itemHeight }}>
              {renderItem(item, range.start + idx)}
            </div>
          ))}
        </div>
      </div>
    </div>
  );
}
