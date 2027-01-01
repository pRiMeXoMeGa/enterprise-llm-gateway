// The organization behind the fake API: people, invitations, projects, teams, settings and the audit log,
// kept in memory so a browser test can change them and see the result. Made-up names only.

import { FakeModels } from "./fake-models";

type Json = Record<string, unknown>;
export type Answer = { status: number; json?: unknown; headers?: Record<string, string> };

const ids = {
  org: "0b8a3c1e-6c2f-4f7a-9d55-1f3e2a4b5c6d",
  other: "6a5b4c3d-2e1f-4a0b-9c8d-7e6f5a4b3c2d",
  dana: "5f1e2d3c-4b5a-4968-8776-655443322110",
  omar: "1b2c3d4e-5f60-4718-8293-a4b5c6d7e8f9",
  sara: "2c3d4e5f-6071-4829-93a4-b5c6d7e8f9a0",
  lina: "3d4e5f60-7182-4930-a4b5-c6d7e8f9a0b1",
  help: "4e5f6071-8293-4a41-b5c6-d7e8f9a0b1c2",
  legal: "5f607182-93a4-4b52-c6d7-e8f9a0b1c2d3",
  search: "60718293-a4b5-4c63-d7e8-f9a0b1c2d3e4",
};
export const FAKE = ids;

const ISO = "2026-12-01T09:00:00Z";
let counter = 0;
const newId = () => `00000000-0000-4000-8000-${String(++counter).padStart(12, "0")}`;
const role = (user: string, code: string, project: string | null = null, expires: string | null = null) => ({
  organization_id: ids.org,
  id: newId(),
  user_id: user,
  role_code: code,
  project_id: project,
  granted_by: ids.dana,
  granted_at: ISO,
  expires_at: expires,
  from_microsoft: false,
});

/** A record and its version: each change gives a new version, as the server's ETag does. */
class Versioned<T extends Json> {
  version = 1;
  constructor(public data: T) {}
  get etag() {
    return `"v${this.version}"`;
  }
  change(patch: Partial<T>) {
    this.data = { ...this.data, ...patch };
    this.version += 1;
  }
}

export class FakeOrganization {
  organization = new Versioned({
    id: ids.org,
    name: "Northwind Traders",
    slug: "northwind",
    status: "active",
    display_currency: "USD",
    time_zone: "Asia/Dubai",
    default_language: "en",
    usage_retention_months: 24,
    allow_email_sign_in: true,
    require_second_factor: true,
    created_at: ISO,
  } as Json);
  people = [
    {
      user_id: ids.dana,
      display_name: "Dana Fictional",
      contact_email: "dana@northwind.example",
      status: "active",
    },
    {
      user_id: ids.sara,
      display_name: "Sara Madeup",
      contact_email: "sara@northwind.example",
      status: "active",
    },
    {
      user_id: ids.omar,
      display_name: "Omar Example",
      contact_email: "omar@northwind.example",
      status: "active",
    },
    {
      user_id: ids.lina,
      display_name: "Lina Sample",
      contact_email: "lina@northwind.example",
      status: "waiting",
    },
  ].map((p) => new Versioned({ ...p, organization_id: ids.org, joined_at: ISO, last_seen_at: ISO } as Json));
  roles = [
    role(ids.dana, "organization_admin"),
    role(ids.sara, "project_admin", ids.help),
    role(ids.omar, "developer", ids.help),
  ];
  invitations: Json[] = [];
  projects = [
    { id: ids.help, name: "Customer help" },
    { id: ids.legal, name: "Legal portal" },
  ].map(
    (p) =>
      new Versioned({
        ...p,
        organization_id: ids.org,
        owner_id: ids.dana,
        environment: "production",
        status: "active",
        data_level: "internal",
        content_logging: "off",
        content_retention_days: 30,
        on_mismatch: "reject",
        default_max_output_tokens: 8000,
        created_at: ISO,
        route_ids: [],
      } as Json),
  );
  teams = [
    new Versioned({
      id: ids.search,
      organization_id: ids.org,
      project_id: ids.help,
      name: "Search team",
      status: "active",
    } as Json),
  ];
  teamMembers: { team_id: string; user_id: string; is_lead: boolean }[] = [
    { team_id: ids.search, user_id: ids.sara, is_lead: true },
    { team_id: ids.search, user_id: ids.omar, is_lead: false },
  ];
  domains: Json[] = [];
  tenants: Json[] = [];
  roleLinks: Json[] = [];
  audit: Json[] = [];
  providers = [
    ["test-model", "Test model"],
    ["openai", "OpenAI"],
    ["anthropic", "Anthropic"],
    ["own-server", "Our own server"],
  ].map(([code, name]) => ({ id: newId(), code, name, status_page_url: null }));
  subscriptions: Json[] = [];
  accounts: Json[] = [];
  models = new FakeModels(
    ids.org,
    String(this.providers[0]?.id),
    () => this.actor(),
    (action, kind, id, after) => this.log(action, kind, id, null, after),
  );
  /** What the made-up provider accepts: a secret that starts with "good-". */
  static works = (secret: unknown) => typeof secret === "string" && secret.startsWith("good-");
  regionOrganizations: Json[] = [
    { id: ids.other, name: "Falcon Logistics", slug: "falcon", status: "suspended", created_at: ISO },
  ];
  // One key of Omar's in Customer help. A new key is made-up too: "gw_uae_" and random letters.
  apiKeys: Json[] = [
    {
      organization_id: ids.org,
      id: newId(),
      project_id: ids.help,
      team_id: null,
      user_id: ids.omar,
      service_account_id: null,
      name: "Help desk bot",
      key_prefix: "gw_uae_Qx7m",
      last_four: "k2Pz",
      allowed_ips: [],
      created_by: ids.omar,
      created_at: ISO,
      expires_at: "2027-06-01T00:00:00Z",
      revoked_at: null,
      replaced_by: null,
      last_used_at: "2026-12-31T10:00:00Z",
      model_ids: [],
    },
  ];
  emergencyAccounts = [
    { user_id: newId(), display_name: "Emergency one", last_used_at: null, has_second_factor: true },
  ];

  constructor(private readonly actor: () => string) {}

  /** Someone else changes a record, as another person in another browser would. */
  changeBehind(kind: "organization" | "project" | "member", patch: Json, id?: string) {
    const record =
      kind === "organization"
        ? this.organization
        : kind === "project"
          ? this.projects.find((p) => p.data.id === (id ?? ids.help))
          : this.people.find((p) => p.data.user_id === id);
    record?.change(patch);
  }

  private newKey(settings: Json): { key: string; record: Json } {
    const key = `gw_uae_made-up-${String(++counter).padStart(36, "x")}`;
    const record = {
      ...settings,
      organization_id: ids.org,
      id: newId(),
      user_id: this.actor(),
      service_account_id: null,
      key_prefix: key.slice(0, 11),
      last_four: key.slice(-4),
      created_by: this.actor(),
      created_at: new Date().toISOString(),
      revoked_at: null,
      replaced_by: null,
      last_used_at: null,
      model_ids: (settings.model_ids as string[] | undefined) ?? [],
    };
    this.apiKeys.unshift(record);
    return { key, record };
  }

  private log(
    action: string,
    kind: string,
    id: string | null,
    before: unknown,
    after: unknown,
    reason?: string,
  ) {
    this.audit.unshift({
      organization_id: ids.org,
      position: this.audit.length + 1,
      id: newId(),
      happened_at: new Date().toISOString(),
      actor_kind: "user",
      actor_id: this.actor(),
      action,
      is_write: true,
      succeeded: true,
      resource_kind: kind,
      resource_id: id,
      before_value: before,
      after_value: after,
      reason: reason ?? null,
      ip_address: "192.0.2.18",
      session_id: null,
    });
  }

  member(user: string): Json | null {
    const person = this.people.find((p) => p.data.user_id === user);
    if (!person || person.data.status === "removed") return null;
    return { ...person.data, roles: this.roles.filter((r) => r.user_id === user) };
  }

  /** The answer to one call under /organizations/<id> or /region, or null when the fake does not know it. */
  answer(
    method: string,
    path: string,
    query: URLSearchParams,
    body: unknown,
    ifMatch: string | null,
  ): Answer | null {
    const ok = (json?: unknown, status = 200): Answer => ({ status, json });
    const versioned = (record: Versioned<Json>, json: unknown = record.data, status = 200): Answer => ({
      status,
      json,
      headers: { ETag: record.etag },
    });
    const changed = (record: Versioned<Json>) =>
      ifMatch === record.etag ? null : fail(412, "changed_by_someone_else");
    const page = (items: unknown[]) => ok({ items, next_cursor: null });
    const b = (body ?? {}) as Json;
    const org = `/organizations/${ids.org}`;
    if (path.startsWith("/organizations/") && !path.startsWith(org)) return fail(404, "not_found");
    const rest = path.startsWith(org) ? path.slice(org.length) : path;
    const key = `${method} ${rest.replace(/[0-9a-f]{8}-[0-9a-f-]{27}/g, ":id")}`;
    const id = rest.match(/[0-9a-f]{8}-[0-9a-f-]{27}/g)?.[0] ?? "";

    switch (key) {
      case "GET ":
        return versioned(this.organization);
      case "PATCH ": {
        const refused = changed(this.organization);
        if (refused) return refused;
        const before = Object.fromEntries(Object.keys(b).map((k) => [k, this.organization.data[k]]));
        this.organization.change(b);
        this.log("organization.change", "organization", ids.org, before, b);
        return versioned(this.organization);
      }
      case "GET /members": {
        const words = (query.get("search") ?? "").toLowerCase();
        const status = query.get("status");
        return page(
          this.people
            .map((p) => this.member(String(p.data.user_id)))
            .filter((m): m is Json => m !== null)
            .filter((m) => !status || m.status === status)
            .filter(
              (m) =>
                !words ||
                `${String(m.display_name)} ${String(m.contact_email)}`.toLowerCase().includes(words),
            ),
        );
      }
      case "GET /member-names":
        return page(
          this.people
            .filter((p) => p.data.status === "active")
            .map((p) => ({
              user_id: p.data.user_id,
              display_name: p.data.display_name,
              contact_email: p.data.contact_email,
            })),
        );
      case "GET /members/:id": {
        const person = this.people.find((p) => p.data.user_id === id);
        return person ? versioned(person, this.member(id)) : fail(404, "not_found");
      }
      case "PATCH /members/:id": {
        const person = this.people.find((p) => p.data.user_id === id);
        if (!person) return fail(404, "not_found");
        const refused = changed(person);
        if (refused) return refused;
        const before = { status: person.data.status };
        person.change({ status: b.status });
        this.log("member.change", "member", id, before, { status: b.status });
        return versioned(person, this.member(id));
      }
      case "DELETE /members/:id": {
        this.people.find((p) => p.data.user_id === id)?.change({ status: "removed" });
        this.roles = this.roles.filter((r) => r.user_id !== id);
        this.log("member.remove", "member", id, null, null);
        return ok(undefined, 204);
      }
      case "POST /members/:id/end-sessions":
        this.log("member.sign_out_everywhere", "member", id, null, null);
        return ok(undefined, 204);
      case "POST /role-assignments": {
        const made = role(
          String(b.user_id),
          String(b.role_code),
          (b.project_id as string) ?? null,
          (b.expires_at as string) ?? null,
        );
        this.roles.push(made);
        this.log(
          "role.give",
          "role_assignment",
          made.id,
          null,
          { role_code: made.role_code, project_id: made.project_id },
          b.reason as string,
        );
        return ok(made, 201);
      }
      case "DELETE /role-assignments/:id": {
        const gone = this.roles.find((r) => r.id === id);
        if (
          gone?.role_code === "organization_admin" &&
          this.roles.filter((r) => r.role_code === "organization_admin").length === 1
        )
          return fail(409, "last_admin");
        this.roles = this.roles.filter((r) => r.id !== id);
        this.log("role.take", "role_assignment", id, gone ? { role_code: gone.role_code } : null, null);
        return ok(undefined, 204);
      }
      case "GET /invitations":
        return page(this.invitations);
      case "POST /invitations": {
        const made = (b.emails as string[]).map((email) => ({
          organization_id: ids.org,
          id: newId(),
          email,
          role_code: b.role_code,
          project_id: b.project_id ?? null,
          team_id: b.team_id ?? null,
          invited_by: this.actor(),
          expires_at: new Date(Date.now() + 7 * 86_400_000).toISOString(),
          accepted_by: null,
          accepted_at: null,
          cancelled_at: null,
        }));
        this.invitations.push(...made);
        this.log("invitation.create", "invitation", made[0]?.id ?? null, null, {
          emails: b.emails,
          role_code: b.role_code,
        });
        return ok({ items: made }, 201);
      }
      case "DELETE /invitations/:id":
        this.invitations = this.invitations.filter((i) => i.id !== id);
        this.log("invitation.remove", "invitation", id, null, null);
        return ok(undefined, 204);
      case "GET /api-keys":
        return page(this.apiKeys);
      case "POST /api-keys": {
        const made = this.newKey({
          project_id: b.project_id,
          team_id: b.team_id ?? null,
          name: b.name,
          allowed_ips: ((b.allowed_ips as string[]) ?? []).map((a) => (a.includes("/") ? a : `${a}/32`)),
          expires_at: b.expires_at,
          model_ids: b.model_ids ?? [],
        });
        this.log("api_key.create", "api_key", String(made.record.id), null, { name: b.name });
        return ok(made, 201);
      }
      case "POST /api-keys/:id/rotate": {
        const old = this.apiKeys.find((k) => k.id === id);
        if (!old) return fail(404, "not_found");
        if (old.revoked_at || old.replaced_by) return fail(409, "key_not_active");
        const made = this.newKey({ ...old });
        old.replaced_by = made.record.id;
        old.expires_at = new Date(Date.now() + Number(b.overlap_hours) * 3_600_000).toISOString();
        this.log("api_key.rotate", "api_key", String(old.id), null, { replaced_by: made.record.id });
        return ok(made, 201);
      }
      case "DELETE /api-keys/:id": {
        const found = this.apiKeys.find((k) => k.id === id);
        if (!found) return fail(404, "not_found");
        if (found.revoked_at) return fail(409, "key_not_active");
        found.revoked_at = new Date().toISOString();
        this.log("api_key.revoke", "api_key", String(found.id), null, null);
        return ok(undefined, 204);
      }
      case "GET /projects":
        return page(this.projects.map((p) => p.data));
      case "POST /projects": {
        const made = new Versioned({
          ...this.projects[0]?.data,
          id: newId(),
          name: b.name,
          owner_id: b.owner_id,
          content_logging: "off",
        } as Json);
        this.projects.push(made);
        this.log("project.create", "project", String(made.data.id), null, { name: b.name });
        return versioned(made, made.data, 201);
      }
      case "GET /projects/:id": {
        const found = this.projects.find((p) => p.data.id === id);
        return found ? versioned(found) : fail(404, "not_found");
      }
      case "PATCH /projects/:id": {
        const found = this.projects.find((p) => p.data.id === id);
        if (!found) return fail(404, "not_found");
        const refused = changed(found);
        if (refused) return refused;
        const before = Object.fromEntries(Object.keys(b).map((k) => [k, found.data[k]]));
        found.change(b);
        this.log("project.change", "project", id, before, b);
        return versioned(found);
      }
      case "GET /teams":
        return page(this.teams.map((t) => t.data));
      case "POST /teams": {
        const made = new Versioned({
          id: newId(),
          organization_id: ids.org,
          project_id: b.project_id,
          name: b.name,
          status: "active",
        } as Json);
        this.teams.push(made);
        this.log("team.create", "team", String(made.data.id), null, { name: b.name });
        return versioned(made, made.data, 201);
      }
      case "GET /teams/:id": {
        const found = this.teams.find((t) => t.data.id === id);
        return found ? versioned(found) : fail(404, "not_found");
      }
      case "DELETE /teams/:id":
        this.teams.find((t) => t.data.id === id)?.change({ status: "archived" });
        this.teamMembers = this.teamMembers.filter((m) => m.team_id !== id);
        this.log("team.remove", "team", id, null, null);
        return ok(undefined, 204);
      case "GET /teams/:id/members":
        return page(
          this.teamMembers.filter((m) => m.team_id === id).map((m) => ({ ...m, organization_id: ids.org })),
        );
      case "PUT /teams/:id/members": {
        const before = this.teamMembers.filter((m) => m.team_id === id);
        this.teamMembers = [
          ...this.teamMembers.filter((m) => m.team_id !== id),
          ...(body as { user_id: string; is_lead: boolean }[]).map((m) => ({ team_id: id, ...m })),
        ];
        this.log("team.replace_members", "team", id, before, body);
        return ok(undefined, 204);
      }
      case "GET /audit-events":
        return page(this.audit.filter((e) => query.get("succeeded") !== "false" || !e.succeeded));
      case "POST /audit-events/verify":
        return ok({
          is_intact: true,
          first_broken_position: null,
          entries: this.audit.length,
          last_copied_at: null,
          copies_late: false,
          damaged_copies: 0,
        });
      case "GET /domains":
        return page(this.domains);
      case "POST /domains": {
        const made = {
          organization_id: ids.org,
          domain: b.domain,
          verified_at: null,
          require_microsoft: false,
          etag: '"d1"',
          dns_record: { type: "TXT", name: `_llm-gateway.${b.domain}`, value: "made-up-proof-value" },
        };
        this.domains.push(made);
        this.log("domain.create", "domain", null, null, { domain: b.domain });
        return ok(made, 201);
      }
      case "GET /microsoft-tenants":
        return page(this.tenants);
      case "GET /microsoft-roles":
        return page(this.roleLinks);
      case "GET /region/organizations":
        return page([{ ...this.organization.data }, ...this.regionOrganizations]);
      case "POST /region/organizations": {
        const made = { id: newId(), name: b.name, slug: b.slug, status: "active", created_at: ISO };
        this.regionOrganizations.push(made);
        return ok(made, 201);
      }
      case "GET /region/organization-totals":
        return ok([
          {
            organization_id: ids.org,
            people: 3,
            requests: 0,
            requests_without_price: 0,
            cost_usd: "0.00",
            monthly_budget_usd: "500.00",
          },
          {
            organization_id: ids.other,
            people: 2,
            requests: 0,
            requests_without_price: 0,
            cost_usd: "0.00",
            monthly_budget_usd: null,
          },
        ]);
      case "POST /region/organizations/:id/suspend":
      case "POST /region/organizations/:id/restore": {
        const found = this.regionOrganizations.find((o) => o.id === id);
        if (!found) return fail(404, "not_found");
        const to = key.endsWith("suspend") ? "suspended" : "active";
        if (to === "active" && found.status !== "suspended") return fail(409, "not_suspended");
        found.status = to;
        return ok(found);
      }
      case "GET /providers":
        return page(this.providers);
      case "GET /region/providers":
        return page(this.providers);
      case "GET /subscriptions":
        return page(this.subscriptions);
      case "POST /subscriptions": {
        const made = { organization_id: ids.org, id: newId(), renews_on: null, etag: '"s1"', ...b };
        this.subscriptions.push(made);
        this.log("subscription.create", "subscription", String(made.id), null, b);
        return ok(made, 201);
      }
      case "GET /accounts":
        return page(this.accounts);
      case "POST /accounts": {
        const { secret, ...fields } = b;
        const host = String(fields.endpoint_host);
        if (/^(10\.|127\.|169\.254\.)/.test(host) && !fields.is_self_hosted)
          return { status: 422, json: { error: { code: "validation_failed", param: "endpoint_host" } } };
        if (fields.plain_http && fields.sign_in_method !== "private_network")
          return { status: 422, json: { error: { code: "validation_failed", param: "plain_http" } } };
        const allowed = fields.is_self_hosted === true || host === "ae.api.openai.com";
        const working =
          allowed && (fields.sign_in_method === "private_network" || FakeOrganization.works(secret));
        const made = {
          organization_id: ids.org,
          id: newId(),
          base_path: "",
          requests_per_minute: null,
          tokens_per_minute: null,
          plain_http: false,
          ...fields,
          status: working ? "active" : "disabled",
          allowed_here: allowed,
          current_secret:
            typeof secret === "string"
              ? {
                  id: newId(),
                  last_four: secret.slice(-4),
                  created_at: ISO,
                  rotate_by: "2027-03-01",
                  last_test_ok: working,
                }
              : null,
        };
        this.accounts.push(made);
        this.log("provider_account.create", "provider_account", made.id, null, fields);
        return ok(made, 201);
      }
      case "GET /accounts/:id": {
        const found = this.accounts.find((a) => a.id === id);
        return found
          ? { status: 200, json: found, headers: { ETag: `"a-${String(found.status)}"` } }
          : fail(404, "not_found");
      }
      case "PATCH /accounts/:id": {
        const found = this.accounts.find((a) => a.id === id);
        if (!found) return fail(404, "not_found");
        if (ifMatch !== `"a-${String(found.status)}"`) return fail(412, "changed_by_someone_else");
        if (b.status === "active" && !found.allowed_here) return fail(409, "not_allowed_here");
        Object.assign(found, b);
        return { status: 200, json: found, headers: { ETag: `"a-${String(found.status)}"` } };
      }
      case "POST /accounts/:id/test": {
        const found = this.accounts.find((a) => a.id === id);
        if (!found) return fail(404, "not_found");
        const working =
          found.allowed_here === true && (found.current_secret as Json | null)?.last_test_ok !== false;
        return ok({ is_working: working, message: "x" });
      }
      case "POST /accounts/:id/credentials": {
        const found = this.accounts.find((a) => a.id === id);
        if (!found) return fail(404, "not_found");
        if (!FakeOrganization.works(b.secret)) return fail(422, "secret_not_working");
        const secret = String(b.secret);
        found.current_secret = {
          id: newId(),
          last_four: secret.slice(-4),
          created_at: new Date().toISOString(),
          rotate_by: "2027-03-31",
          last_test_ok: true,
        };
        this.log("credential.save", "credential", String((found.current_secret as Json).id), null, null);
        return ok({ ...(found.current_secret as Json), status: "active" }, 201);
      }
      case "GET /region/emergency-accounts":
        return ok(this.emergencyAccounts);
      // Published settings: version 4 is the newest; the second copy has not switched yet.
      case "GET /settings-releases":
        return page(
          [4, 3].map((version) => ({
            organization_id: ids.org,
            version,
            snapshot: {},
            signing_key_name: "ed25519-made-up",
            kind: "automatic",
            created_at: "2027-01-01T09:00:00Z",
            published_at: "2027-01-01T09:00:00Z",
          })),
        );
      case "GET /gateway-instances":
        return page([
          {
            organization_id: ids.org,
            instance_name: "gateway-1",
            settings_version: 4,
            confirmed_at: "2027-01-01T09:00:02Z",
          },
          {
            organization_id: ids.org,
            instance_name: "gateway-2",
            settings_version: 3,
            confirmed_at: "2026-12-31T17:00:00Z",
          },
        ]);
      default:
        return this.models.answer(key, rest.match(/[0-9a-f]{8}-[0-9a-f-]{27}/g) ?? [], query, b, ifMatch);
    }
  }
}

function fail(status: number, code: string): Answer {
  return { status, json: { error: { message: code, type: "x", param: null, code, request_id: "req_test" } } };
}
