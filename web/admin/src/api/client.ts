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

const renewOnce: Middleware = {
  async onResponse({ request, response }) {
    // Only a read is sent again: a change's body is used up, and the person can simply try it once more.
    if (response.status !== 401 || request.method !== "GET" || request.url.includes("/auth/"))
      return response;
    const body = (await response
      .clone()
      .json()
      .catch(() => ({}))) as ErrorBody;
    if (body.error?.code !== "not_signed_in" || !(await renew())) return response;
    return fetch(request.url, { credentials: "same-origin", headers: request.headers });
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
