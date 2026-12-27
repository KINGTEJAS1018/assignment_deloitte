/**
 * Ensures every outgoing HTTP request strictly targets the configured local backend origin.
 * Required by M1 ground rules: "Local only. No outside requests."
 */
export function normalizeBaseUrl(raw: string): string {
  const trimmed = raw.trim().replace(/\/+$/, '');
  const parsed = new URL(trimmed);
  if (parsed.protocol !== 'http:' && parsed.protocol !== 'https:') {
    throw new Error('Backend address must start with http:// or https://');
  }
  return `${parsed.origin}${parsed.pathname}`.replace(/\/+$/, '');
}

export function assertSameBackendOrigin(baseUrl: string, targetUrl: string): URL {
  const allowed = new URL(normalizeBaseUrl(baseUrl));
  const resolved = new URL(targetUrl, `${allowed.origin}/`);
  if (resolved.origin !== allowed.origin) {
    throw new Error(
      `Blocked external request to '${resolved.origin}'. Only '${allowed.origin}' is allowed.`
    );
  }
  return resolved;
}
