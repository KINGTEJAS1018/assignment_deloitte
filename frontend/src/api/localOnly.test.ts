import { describe, expect, it } from 'vitest';
import { assertSameBackendOrigin, normalizeBaseUrl } from './urlGuard';

describe('M1 local-only guard', () => {
  it('allows requests to the configured local backend origin', () => {
    const allowed = assertSameBackendOrigin(
      'http://127.0.0.1:8000',
      'http://127.0.0.1:8000/api/v1/health'
    );
    expect(allowed.origin).toBe('http://127.0.0.1:8000');
    expect(allowed.pathname).toBe('/api/v1/health');
  });

  it('allows relative API paths resolved against the backend origin', () => {
    const allowed = assertSameBackendOrigin('http://127.0.0.1:8000', '/api/v1/system/settings');
    expect(allowed.toString()).toBe('http://127.0.0.1:8000/api/v1/system/settings');
  });

  it('blocks any request targeting a different origin or port', () => {
    expect(() =>
      assertSameBackendOrigin('http://127.0.0.1:8000', 'https://example.com/analytics')
    ).toThrow(/Blocked external request/);

    expect(() =>
      assertSameBackendOrigin('http://127.0.0.1:8000', 'http://127.0.0.1:9999/api/v1/health')
    ).toThrow(/Blocked external request/);
  });

  it('normalizes trailing slashes and rejects non-HTTP protocols', () => {
    expect(normalizeBaseUrl('http://127.0.0.1:8000///')).toBe('http://127.0.0.1:8000');
    expect(() => normalizeBaseUrl('ftp://127.0.0.1:8000')).toThrow(/http/);
  });
});
