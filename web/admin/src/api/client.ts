import createClient, { type Middleware } from "openapi-fetch";
import type { components, paths } from "./schema";

export type Schemas = components["schemas"];

/** A refusal from the API: its fixed code is what the website shows, in the person's language. */
export class ApiFailure extends Error {
  constructor(
    readonly status: number,
    readonly code: string,
    readonly param: string | null = null,
    readonly fields: Record<string, string> = {},
  ) {
    super(code);
  }
}

type ErrorBody = { error?: { code?: string; param?: string | null; fields?: Record<string, string> } };

let renewing: Promise<boolean> | null = null;

/** The access cookie lasts 10 minutes; the renewal cookie gets a new one. Several calls at once share one try. */
export function renew(): Promise<boolean> {
  renewing ??= fetch("/api/v1/auth/refresh", { method: "POST", credentials: "same-origin" })
    .then((r) => r.ok || r.status === 409) // 409: another tab renewed it a moment ago, so the cookie is new
    .catch(() => false)
    .finally(() => {
      renewing = null;
    });
  return renewing;
}

// A copy of each request, so a change can be sent again with its body after the session is renewed.
const copies = new WeakMap<Request, Request>();

let signedOut = () => {
  const here = `${window.location.pathname}${window.location.search}`;
  window.location.assign(`/sign-in?return_to=${encodeURIComponent(here)}`);
};

/** What happens when the session has ended and cannot be renewed. Tests replace it. */
export function whenSignedOut(run: () => void): void {
  signedOut = run;
}

const pathOf = (request: Request) => new URL(request.url).pathname;

/** After 401 not_signed_in: renew once, then send the same request again. The server refused it
 * before doing anything, so sending a change again cannot do it twice. */
export const renewOnce: Middleware = {
  onRequest({ request }) {
    if (!pathOf(request).includes("/auth/")) copies.set(request, request.clone());
    return request;
  },
  async onResponse({ request, response }) {
    const copy = copies.get(request);
    copies.delete(request);
    if (response.status !== 401 || !copy) return response;
    const body = (await response
      .clone()
      .json()
      .catch(() => ({}))) as ErrorBody;
    if (body.error?.code !== "not_signed_in") return response;
    if (await renew()) return fetch(copy);
    // Asking who is signed in is how a signed-out page learns it, so that alone goes nowhere.
    if (!(request.method === "GET" && pathOf(request) === "/api/v1/me")) signedOut();
    return response;
  },
};

export const api = createClient<paths>({ baseUrl: "/api/v1", credentials: "same-origin" });
api.use(renewOnce);

/** Turns an openapi-fetch answer into its data, or throws ApiFailure with the API's code. */
export async function call<T>(
  answer: Promise<{ data?: T; error?: unknown; response: Response }>,
): Promise<T> {
  let result: Awaited<typeof answer>;
  try {
    result = await answer;
  } catch {
    throw new ApiFailure(0, "offline");
  }
  if (result.response.ok) return result.data as T;
  const body = (result.error ?? {}) as ErrorBody;
  const error = body.error ?? {};
  throw new ApiFailure(
    result.response.status,
    error.code ?? "unknown",
    error.param ?? null,
    error.fields ?? {},
  );
}

/** A record and its version, which a change sends back so nobody overwrites a change they have not seen. */
export type Versioned<T> = { data: T; etag: string };

/** Like call, for a record whose reply carries its version in the ETag header. */
export async function callVersioned<T>(
  answer: Promise<{ data?: T; error?: unknown; response: Response }>,
): Promise<Versioned<T>> {
  let etag = "";
  const data = await call(
    answer.then((result) => {
      etag = result.response.headers.get("ETag") ?? "";
      return result;
    }),
  );
  return { data, etag };
}
