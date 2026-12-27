import { useState, type FormEvent } from 'react';
import { BrandMark, Button } from '../atoms';
import { AlertBox, FormField } from '../molecules';
import styles from './ConnectCard.module.scss';

export interface ConnectCardProps {
  initialUrl: string;
  initialToken: string;
  hasSavedToken: boolean;
  busy: boolean;
  errorKind: 'none' | 'wrong_token' | 'unreachable' | 'timeout';
  errorMessage: string;
  onConnect: (baseUrl: string, token: string) => void;
  onForgetToken: () => void;
}

export function ConnectCard({
  initialUrl,
  initialToken,
  hasSavedToken,
  busy,
  errorKind,
  errorMessage,
  onConnect,
  onForgetToken,
}: ConnectCardProps) {
  const [baseUrl, setBaseUrl] = useState(initialUrl);
  const [token, setToken] = useState(initialToken);

  function handleSubmit(e: FormEvent) {
    e.preventDefault();
    onConnect(baseUrl, token);
  }

  return (
    <form className={`lumi-card ${styles.card}`} onSubmit={handleSubmit} noValidate>
      <div className={styles.header}>
        <BrandMark size="md" />
        <h1 className={styles.title}>Connect to Lumi</h1>
      </div>
      <p className={styles.subtitle}>
        Lumi runs on this computer. Enter where your backend is running and your local access token.
      </p>

      {errorKind === 'wrong_token' && <AlertBox tone="warn">{errorMessage}</AlertBox>}
      {(errorKind === 'unreachable' || errorKind === 'timeout') && (
        <AlertBox tone="err">{errorMessage}</AlertBox>
      )}

      <FormField
        id="backend-url"
        label="Backend address *"
        type="url"
        value={baseUrl}
        onChange={(e) => setBaseUrl(e.target.value)}
        placeholder="http://127.0.0.1:8000"
        tone={errorKind === 'unreachable' ? 'error' : 'default'}
        disabled={busy}
        required
      />

      <FormField
        id="api-token"
        label="Access token *"
        type="password"
        value={token}
        onChange={(e) => setToken(e.target.value)}
        placeholder="Paste ASSISTANT_API_TOKEN"
        tone={errorKind === 'wrong_token' ? 'warn' : 'default'}
        errorText={errorKind === 'wrong_token' ? 'Token rejected by the backend' : undefined}
        hint="Kept for this browser session only. It is never put in the address bar or in logs."
        disabled={busy}
        autoComplete="off"
        required
      />

      <Button
        type="submit"
        variant="primary"
        fullWidth
        disabled={busy || !baseUrl.trim() || !token.trim()}
      >
        {busy ? 'Connecting…' : 'Connect'}
      </Button>

      {errorKind === 'unreachable' && (
        <ol className={styles.tryList}>
          <li>Start the backend from its folder</li>
          <li>Check the port in its settings</li>
          <li>Allow this address in its CORS list</li>
        </ol>
      )}

      {hasSavedToken && (
        <div className={styles.footer}>
          <Button
            size="sm"
            onClick={() => {
              onForgetToken();
              setToken('');
            }}
          >
            Forget this token
          </Button>
        </div>
      )}
    </form>
  );
}
