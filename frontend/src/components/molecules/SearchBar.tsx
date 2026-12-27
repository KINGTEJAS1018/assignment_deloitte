import { Button, Input } from '../atoms';
import styles from './SearchBar.module.scss';

export function SearchBar({
  value,
  placeholder,
  onChange,
  onClear,
}: {
  value: string;
  placeholder: string;
  onChange: (value: string) => void;
  onClear?: () => void;
}) {
  return (
    <div className={styles.wrap}>
      <Input
        type="search"
        value={value}
        placeholder={placeholder}
        onChange={(e) => onChange(e.target.value)}
        aria-label={placeholder}
      />
      {value && onClear && (
        <Button size="sm" onClick={onClear}>
          Clear
        </Button>
      )}
    </div>
  );
}
