import { Button } from '../atoms';
import type { ThemeMode } from '../../api/types';
import styles from './SettingsSidebar.module.scss';

export function SettingsSidebar({
  baseUrl,
  alembicRevision,
  testingConn,
  testResult,
  theme,
  onTestConnection,
  onThemeChange,
}: {
  baseUrl: string;
  alembicRevision: string | null | undefined;
  testingConn: boolean;
  testResult: string | null;
  theme: ThemeMode;
  onTestConnection: () => void;
  onThemeChange: (mode: ThemeMode) => void;
}) {
  return (
    <aside className={styles.col}>
      <div className={`lumi-card ${styles.card}`}>
        <h2>Connection</h2>
        <p>
          {baseUrl}
          {alembicRevision ? ` · DB v${alembicRevision}` : ''}
        </p>
        <Button size="sm" onClick={onTestConnection} disabled={testingConn}>
          {testingConn ? 'Testing…' : 'Test connection'}
        </Button>
        {testResult && <p style={{ marginTop: 8, marginBottom: 0, color: 'var(--text)' }}>{testResult}</p>}
      </div>

      <div className={`lumi-card ${styles.card}`}>
        <h2>Appearance</h2>
        <div className={styles.themeGroup}>
          {(['light', 'dark', 'system'] as ThemeMode[]).map((mode) => (
            <Button
              key={mode}
              size="sm"
              variant={theme === mode ? 'primary' : 'default'}
              onClick={() => onThemeChange(mode)}
            >
              {mode[0].toUpperCase() + mode.slice(1)}
            </Button>
          ))}
        </div>
      </div>

      <div className={`lumi-card ${styles.card}`}>
        <h2>Which value wins</h2>
        <ol className={styles.precedence}>
          <li>Command line</li>
          <li>Environment</li>
          <li>Settings file</li>
          <li>Built-in default</li>
        </ol>
      </div>
    </aside>
  );
}
