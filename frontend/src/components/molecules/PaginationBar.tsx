import { Button } from '../atoms';
import styles from './PaginationBar.module.scss';

export function PaginationBar({
  total,
  offset,
  limit,
  onPageChange,
}: {
  total: number;
  offset: number;
  limit: number;
  onPageChange: (nextOffset: number) => void;
}) {
  const start = total === 0 ? 0 : offset + 1;
  const end = Math.min(offset + limit, total);
  const canPrev = offset > 0;
  const canNext = offset + limit < total;

  return (
    <div className={styles.bar}>
      <span>
        {start}–{end} of {total}
      </span>
      <div className={styles.controls}>
        <Button size="sm" disabled={!canPrev} onClick={() => onPageChange(Math.max(0, offset - limit))}>
          Previous
        </Button>
        <Button size="sm" disabled={!canNext} onClick={() => onPageChange(offset + limit)}>
          Next
        </Button>
      </div>
    </div>
  );
}
