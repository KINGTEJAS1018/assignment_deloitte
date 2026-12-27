import { useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { performLumiFetch } from '../api/lumiApi';
import { ConnectCard } from '../components/organisms';
import { useAppDispatch, useAppSelector } from '../store';
import { forgetToken, setBanners, setConnectionStatus, setCredentials } from '../store/connectionSlice';

export function ConnectPage() {
  const navigate = useNavigate();
  const dispatch = useAppDispatch();
  const conn = useAppSelector((s) => s.connection);

  const [busy, setBusy] = useState(false);
  const [errorKind, setErrorKind] = useState<'none' | 'wrong_token' | 'unreachable' | 'timeout'>('none');
  const [errorMessage, setErrorMessage] = useState('');

  async function handleConnect(rawUrl: string, token: string) {
    setErrorKind('none');
    setErrorMessage('');
    setBusy(true);
    dispatch(setConnectionStatus({ status: 'connecting' }));

    const trimmedUrl = rawUrl.trim().replace(/\/+$/, '');
    const res = await performLumiFetch(trimmedUrl, token, {
      url: '/api/v1/system/info',
      timeoutMs: 8000,
    });

    setBusy(false);
    if (res.error) {
      if (res.error.kind === 'wrong_token') {
        setErrorKind('wrong_token');
        setErrorMessage('The token was rejected. Check for a space at the end, or copy it again from your backend settings.');
        dispatch(setConnectionStatus({ status: 'wrong_token', error: res.error.message }));
      } else if (res.error.kind === 'timeout') {
        setErrorKind('timeout');
        setErrorMessage(res.error.message);
        dispatch(setConnectionStatus({ status: 'timeout', error: res.error.message }));
      } else {
        setErrorKind('unreachable');
        setErrorMessage(`Nothing answered at ${trimmedUrl}. Is the backend running, and is the port right?`);
        dispatch(setConnectionStatus({ status: 'unreachable', error: res.error.message }));
      }
      return;
    }

    dispatch(setCredentials({ baseUrl: trimmedUrl, token }));
    dispatch(setConnectionStatus({ status: 'connected' }));
    const info = res.data as { llm_default_model?: string };
    dispatch(setBanners({ llmKeyMissing: !info?.llm_default_model }));
    navigate('/settings');
  }

  return (
    <div style={{ minHeight: '100vh', display: 'grid', placeItems: 'center', padding: 24 }}>
      <ConnectCard
        initialUrl={conn.baseUrl || 'http://127.0.0.1:8000'}
        initialToken={conn.token}
        hasSavedToken={Boolean(conn.token)}
        busy={busy}
        errorKind={errorKind}
        errorMessage={errorMessage}
        onConnect={handleConnect}
        onForgetToken={() => dispatch(forgetToken())}
      />
    </div>
  );
}
