import { Input, type InputProps } from '../atoms';
import styles from './FormField.module.scss';

export interface FormFieldProps extends InputProps {
  id: string;
  label: string;
  hint?: string;
  errorText?: string;
}

export function FormField({ id, label, hint, errorText, tone, ...inputProps }: FormFieldProps) {
  return (
    <div className={styles.field}>
      <label className={styles.label} htmlFor={id}>
        {label}
      </label>
      <Input id={id} tone={errorText ? 'error' : tone} {...inputProps} />
      {errorText ? (
        <span className={styles.hintErr}>{errorText}</span>
      ) : hint ? (
        <span className={styles.hint}>{hint}</span>
      ) : null}
    </div>
  );
}
