import { afterEach, describe, expect, it, vi } from "vitest";
import { renewOnce, whenSignedOut } from "./client";

const refused = () =>
  new Response(JSON.stringify({ error: { code: "not_signed_in" } }), {
    status: 401,
    headers: { "Content-Type": "application/json" },
  });

/** Sends one request through the middleware, as openapi-fetch does, with `server` as the network. */
async function send(
  request: Request,
  server: (r: Request) => Response,
): Promise<{ answer: Response; seen: string[] }> {
  const seen: string[] = [];
  vi.stubGlobal("fetch", async (input: Request | string, init?: RequestInit) => {
    const r = input instanceof Request ? input : new Request(new URL(input, "http://site.example"), init);
    seen.push(
      `${r.method} ${new URL(r.url).pathname} ${r.method === "POST" || r.method === "PATCH" ? await r.clone().text() : ""}`.trim(),
    );
    return server(r);
  });
  const options = { id: "x", schemaPath: "", params: {}, options: {} } as never;
  const sent = ((await renewOnce.onRequest?.({ request, ...(options as object) } as never)) ??
    request) as Request;
  const first = await fetch(sent);
  const answer = ((await renewOnce.onResponse?.({
    request: sent,
    response: first,
    ...(options as object),
  } as never)) ?? first) as Response;
  return { answer, seen };
}

afterEach(() => vi.unstubAllGlobals());

describe("renewing the session", () => {
  it("renews and sends a change once more, with its body, after 401 not_signed_in", async () => {
    let renewed = false;
    const { answer, seen } = await send(
      new Request("http://site.example/api/v1/me", { method: "PATCH", body: '{"display_name":"Dana"}' }),
      (r) => {
        if (r.url.endsWith("/auth/refresh")) {
          renewed = true;
          return new Response(null, { status: 204 });
        }
        return renewed ? new Response("{}", { status: 200 }) : refused();
      },
    );
    expect(answer.status).toBe(200);
    expect(seen).toEqual([
      'PATCH /api/v1/me {"display_name":"Dana"}',
      "POST /api/v1/auth/refresh",
      'PATCH /api/v1/me {"display_name":"Dana"}',
    ]);
  });

  it("sends the person to sign in when the session cannot be renewed", async () => {
    const out = vi.fn();
    whenSignedOut(out);
    const { answer } = await send(new Request("http://site.example/api/v1/me/sessions"), () => refused());
    expect(answer.status).toBe(401);
    expect(out).toHaveBeenCalledOnce();
    await send(new Request("http://site.example/api/v1/me", { method: "PATCH", body: "{}" }), () =>
      refused(),
    );
    expect(out).toHaveBeenCalledTimes(2); // a change to one's own account is no exception
  });

  it("never renews for the sign-in calls themselves, nor for asking who is signed in", async () => {
    const out = vi.fn();
    whenSignedOut(out);
    for (const path of ["/api/v1/auth/sign-in", "/api/v1/me"]) {
      const { seen } = await send(
        new Request(`http://site.example${path}`, { method: path.includes("auth") ? "POST" : "GET" }),
        () => refused(),
      );
      expect(
        seen.some((s) => s.includes("/auth/refresh")),
        path,
      ).toBe(path === "/api/v1/me");
    }
    expect(out).not.toHaveBeenCalled(); // a signed-out person on a public page is not sent anywhere
  });

  it("does not renew for other refusals", async () => {
    const { seen } = await send(
      new Request("http://site.example/api/v1/me/sessions"),
      () => new Response(JSON.stringify({ error: { code: "not_allowed" } }), { status: 403 }),
    );
    expect(seen).toEqual(["GET /api/v1/me/sessions"]);
  });
});
