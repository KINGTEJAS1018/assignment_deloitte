import styles from './FilterChips.module.scss';

export interface ChipOption {
  value: string;
  label: string;
}

export function FilterChips({
  options,
  activeValue,
  onChange,
}: {
  options: ChipOption[];
  activeValue: string;
  onChange: (value: string) => void;
}) {
  return (
    <div className={styles.row} role="tablist">
      {options.map((opt) => (
        <button
          key={opt.value}
          type="button"
          role="tab"
          aria-selected={activeValue === opt.value}
          className={`${styles.chip} ${activeValue === opt.value ? styles.active : ''}`}
          onClick={() => onChange(opt.value)}
        >
          {opt.label}
        </button>
      ))}
    </div>
  );
}
