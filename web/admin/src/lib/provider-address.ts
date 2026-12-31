/** plain_http: the person typed http://. The server accepts it only for our own server without a key. */
export type ProviderAddress = { endpoint_host: string; base_path: string; plain_http: boolean };

/** The server's name (with its port) and the path, as the API takes them, from what a person types. The server
 * decides which addresses are allowed: this only splits the text, and refuses what is clearly no address. */
export function splitAddress(text: string): ProviderAddress | null {
  const trimmed = text.trim();
  if (!trimmed) return null;
  const withScheme = /^[a-z][a-z0-9+.-]*:\/\//i.test(trimmed) ? trimmed : `https://${trimmed}`;
  let url: URL;
  try {
    url = new URL(withScheme);
  } catch {
    return null;
  }
  if (!["http:", "https:"].includes(url.protocol) || !url.hostname) return null;
  if (url.username || url.password || url.search || url.hash) return null;
  const path = url.pathname.replace(/\/+$/, "");
  return { endpoint_host: url.host, base_path: path, plain_http: url.protocol === "http:" };
}
