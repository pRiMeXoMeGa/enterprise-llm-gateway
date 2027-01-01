import type { Page, Route } from "@playwright/test";
import { FAKE, FakeOrganization } from "./fake-org";

// A stand-in for the Control API, so the website can be tested without a server.
// Made-up people and organizations only.

export const ORG = { id: "0b8a3c1e-6c2f-4f7a-9d55-1f3e2a4b5c6d", name: "Northwind Traders" };
export const USER = {
  id: "5f1e2d3c-4b5a-4968-8776-655443322110",
  display_name: "Dana Fictional",
  contact_email: "dana@northwind.example",
  status: "active",
  language: "en",
  release_notes_email: false,
  created_at: "2026-01-05T09:00:00Z",
};
export const SETUP_ADDRESS = "otpauth://totp/LLM%20Gateway:dana?secret=JBSWY3DPEHPK3PXP&issuer=LLM%20Gateway";
export const RECOVERY = Array.from({ length: 10 }, (_, i) => `made-up-${String(i).padStart(4, "0")}`);

// What each role may do, copied from database/schema.sql, so each role sees what it would see in the product.
const PERMISSIONS = {
  organization_admin: [
    "organization.read",
    "organization.manage",
    "sign_in.manage",
    "members.read",
    "members.manage",
    "projects.read",
    "projects.manage",
    "service_accounts.manage",
    "access_reviews.manage",
    "audit.read",
    "providers.read",
    "providers.manage",
    "credentials.manage",
    "models.read",
    "models.manage",
    "prices.read",
    "routes.read",
    "routes.manage",
    "keys.read",
    "keys.manage",
    "keys.manage_own",
    "limits.read",
    "limits.manage",
    "budgets.read",
    "budgets.manage",
    "stops.read",
    "stops.manage",
    "access_requests.read",
    "access_requests.create",
    "access_requests.decide",
    "usage.read",
    "cost.read",
    "alerts.read",
    "alerts.manage",
    "settings.read",
    "settings.restore",
    "playground.use",
    "models.call",
  ],
  project_admin: [
    "organization.read",
    "members.read",
    "projects.read",
    "projects.manage",
    "service_accounts.manage",
    "models.read",
    "prices.read",
    "routes.read",
    "routes.manage",
    "keys.read",
    "keys.manage",
    "keys.manage_own",
    "limits.read",
    "limits.manage",
    "budgets.read",
    "stops.read",
    "stops.manage",
    "access_requests.read",
    "access_requests.create",
    "access_requests.decide",
    "usage.read",
    "cost.read",
    "alerts.read",
    "playground.use",
    "models.call",
  ],
  developer: [
    "organization.read",
    "projects.read",
    "models.read",
    "prices.read",
    "routes.read",
    "keys.manage_own",
    "limits.read",
    "budgets.read",
    "stops.read",
    "access_requests.read",
    "access_requests.create",
    "usage.read",
    "cost.read",
    "playground.use",
    "models.call",
  ],
  auditor: [
    "organization.read",
    "members.read",
    "projects.read",
    "audit.read",
    "providers.read",
    "models.read",
    "prices.read",
    "routes.read",
    "keys.read",
    "limits.read",
    "budgets.read",
    "stops.read",
    "access_requests.read",
    "usage.read",
    "cost.read",
    "alerts.read",
    "settings.read",
  ],
  finance_admin: [
    "organization.read",
    "projects.read",
    "models.read",
    "prices.read",
    "prices.manage",
    "budgets.read",
    "budgets.manage",
    "cost.read",
  ],
  analyst: [
    "organization.read",
    "projects.read",
    "models.read",
    "prices.read",
    "usage.read",
    "cost.read",
    "alerts.read",
  ],
};

type Who =
  "nobody" | "member" | "admin" | "owner" | "new-owner" | "project-admin" | "auditor" | "analyst" | "finance";

export class FakeApi {
  who: Who = "nobody";
  hasApp = false;
  needsSecondStep = false;
  confirmed = false; // a fresh "confirm it is you"
  setupFinished = false;
  sessionEnded = false; // the access cookie ran out; renewing gives a new one
  calls: { method: string; path: string; body: unknown }[] = [];
  org = new FakeOrganization(() => USER.id);

  constructor(public microsoft = false) {}

  me() {
    if (this.who === "nobody") return null;
    const owner = this.who === "owner" || this.who === "new-owner";
    // A member has a developer role in one project; a project admin too; the others hold a role for everything.
    const own = { member: "developer", "project-admin": "project_admin" } as const;
    const whole = {
      admin: "organization_admin",
      owner: "organization_admin",
      auditor: "auditor",
      analyst: "analyst",
      finance: "finance_admin",
    } as const;
    const projectRole = own[this.who as keyof typeof own];
    const orgRole = whole[this.who as keyof typeof whole];
    const roles = [
      ...(orgRole ? [{ role_code: orgRole, project_id: null, expires_at: null }] : []),
      ...(projectRole ? [{ role_code: projectRole, project_id: FAKE.help, expires_at: null }] : []),
    ];
    return {
      user: USER,
      organizations:
        this.who === "new-owner"
          ? []
          : [
              {
                ...ORG,
                permissions: orgRole ? PERMISSIONS[orgRole] : [],
                project_permissions: projectRole ? { [FAKE.help]: PERMISSIONS[projectRole] } : {},
                roles,
              },
            ],
      platform_owner: owner,
      has_second_step: this.hasApp,
      second_step_needed: this.needsSecondStep && !this.hasApp,
      region_setup_finished: owner ? this.setupFinished : null,
    };
  }

  async install(page: Page) {
    await page.route("**/api/v1/**", (route) => this.answer(route));
  }

  private async answer(route: Route) {
    const request = route.request();
    const path = new URL(request.url()).pathname.replace("/api/v1", "");
    const method = request.method();
    // A price file comes as text/csv, not JSON: it is kept as { text }.
    const csv = (request.headers()["content-type"] ?? "").startsWith("text/csv");
    const body = csv ? { text: request.postData() ?? "" } : (request.postDataJSON?.() ?? null);
    this.calls.push({ method, path, body });
    const reply = (status: number, json?: unknown, headers?: Record<string, string>) =>
      route.fulfill({
        status,
        contentType: "application/json",
        body: json === undefined ? "" : JSON.stringify(json),
        ...(headers ? { headers } : {}),
      });
    const fail = (status: number, code: string) =>
      reply(status, { error: { message: code, type: "x", param: null, code, request_id: "req_test" } });
    const signedIn = this.who !== "nobody";
    const key = `${method} ${path.replace(/[0-9a-f-]{36}/g, ":id")}`;
    if (key === "POST /auth/refresh" && signedIn) this.sessionEnded = false;
    if (this.sessionEnded && !path.startsWith("/auth/")) return fail(401, "not_signed_in");

    if (/^\/(organizations|region)\/|^\/models$/.test(path)) {
      // Like the server: the list of names needs members.read or projects.manage, in any project.
      const mine = this.me()?.organizations[0];
      const held = [...(mine?.permissions ?? []), ...Object.values(mine?.project_permissions ?? {}).flat()];
      if (
        path.endsWith("/member-names") &&
        !held.some((p) => p === "members.read" || p === "projects.manage")
      )
        return fail(403, "not_allowed");
      // Like the server: changing a provider account or its secret asks for a fresh code first.
      if (method !== "GET" && /\/accounts(\/[^/]+(\/credentials)?)?$/.test(path) && !this.confirmed)
        return fail(403, "confirm_it_is_you");
      // So do making and replacing an API key.
      if (method === "POST" && /\/api-keys(\/[^/]+\/rotate)?$/.test(path) && !this.confirmed)
        return fail(403, "confirm_it_is_you");
      // So do approving a price and choosing an organization's models.
      if (/\/prices\/[^/]+\/approve$|^\/region\/organizations\/[^/]+\/models$/.test(path) && method !== "GET")
        if (!this.confirmed) return fail(403, "confirm_it_is_you");
      const url = new URL(request.url());
      const found = this.org.answer(
        method,
        path,
        url.searchParams,
        body,
        request.headers()["if-match"] ?? null,
      );
      if (found) return reply(found.status, found.json, found.headers);
    }

    switch (key) {
      case "GET /auth/methods":
        return reply(200, { microsoft: this.microsoft, email: true, region: "uae" });
      case "GET /me":
        return signedIn ? reply(200, this.me()) : fail(401, "not_signed_in");
      case "PATCH /me":
        return signedIn ? reply(200, this.me()?.user) : fail(401, "not_signed_in");
      case "POST /auth/refresh":
        return signedIn ? reply(204) : fail(401, "not_signed_in");
      case "POST /auth/sign-out":
        this.who = "nobody";
        return reply(204);
      case "POST /auth/sign-in": {
        const { password } = body as { password: string };
        if (password !== "correct horse battery staple") return fail(401, "sign_in_failed");
        if (this.hasApp) return reply(200, { status: "second_factor_needed" });
        this.who = "admin";
        return reply(200, { status: "signed_in" });
      }
      case "POST /auth/second-factor": {
        const { code } = body as { code: string };
        if (code !== "123456") return fail(400, "code_wrong");
        this.who = "admin";
        return reply(200, { status: "signed_in" });
      }
      case "POST /auth/sign-up":
      case "POST /auth/password/forgot":
        return reply(202);
      case "POST /auth/verify-email":
      case "POST /auth/password/reset":
        return (body as { token: string }).token === "good-link" ? reply(204) : fail(400, "link_not_valid");
      case "GET /stand-ins":
        return reply(200, { stand_ins: ["local_mailbox", "local_secret_store"] });
      case "POST /setup/open":
        return (body as { token: string }).token === "good-link"
          ? reply(200, { region: "uae", expires_at: new Date(Date.now() + 3_600_000).toISOString() })
          : fail(400, "link_not_valid");
      case "POST /setup/owner":
        this.who = "new-owner";
        return reply(201);
      case "POST /me/microsoft-link":
        if (this.hasApp && !this.confirmed) return fail(403, "confirm_it_is_you");
        return reply(200, { address: "/linked-with-microsoft" });
      case "POST /me/second-factors":
        // Like the server: with an app already, adding another needs a fresh code.
        if (this.hasApp && !this.confirmed) return fail(403, "confirm_it_is_you");
        return reply(201, {
          id: "7c6b5a49-3827-4615-a4b3-c2d1e0f9a8b7",
          setup_address: SETUP_ADDRESS,
          recovery_codes: RECOVERY,
        });
      case "POST /me/second-factors/:id/confirm":
        if ((body as { code: string }).code !== "123456") return fail(400, "code_wrong");
        this.hasApp = true;
        return reply(204);
      case "GET /me/second-factors":
        return reply(200, {
          items: this.hasApp
            ? [
                {
                  id: "7c6b5a49-3827-4615-a4b3-c2d1e0f9a8b7",
                  user_id: USER.id,
                  kind: "authenticator",
                  label: "Phone",
                  confirmed_at: "2026-01-05T09:00:00Z",
                },
              ]
            : [],
          next_cursor: null,
        });
      case "GET /me/sessions":
        return reply(200, {
          items: [
            {
              id: "9a8b7c6d-5e4f-4a3b-8c2d-1e0f9a8b7c6d",
              sign_in_method: "password",
              device_name: "Firefox on a laptop",
              last_used_at: "2026-01-05T09:00:00Z",
              created_at: "2026-01-05T09:00:00Z",
              expires_at: "2026-01-06T09:00:00Z",
              current: true,
            },
            {
              id: "1a2b3c4d-5e6f-4a7b-8c9d-0e1f2a3b4c5d",
              sign_in_method: "microsoft",
              device_name: null,
              last_used_at: "2026-01-04T09:00:00Z",
              created_at: "2026-01-04T09:00:00Z",
              expires_at: "2026-01-05T21:00:00Z",
              current: false,
            },
          ],
          next_cursor: null,
        });
      case "POST /me/confirm":
        if ((body as { code: string }).code !== "123456") return fail(400, "code_wrong");
        this.confirmed = true;
        return reply(204);
      case "POST /setup/emergency-account":
        if (!this.confirmed) return fail(403, "confirm_it_is_you");
        this.setupFinished = true;
        return reply(201);
      default:
        return fail(404, "not_found");
    }
  }
}
