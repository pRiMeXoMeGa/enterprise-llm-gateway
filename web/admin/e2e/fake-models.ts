// The models behind the fake API: the region's catalog, the models an organization may use, connected models,
// their ability tests, prices and the projects that may use them. Made-up names only. The server's own rules,
// such as who may approve a price, are tested in services/control/tests; this keeps only what the pages show.

type Json = Record<string, unknown>;
type Answer = { status: number; json?: unknown; headers?: Record<string, string> };

const ISO = "2026-12-01T09:00:00Z";
let counter = 0;
const newId = () => `00000000-0000-4000-9000-${String(++counter).padStart(12, "0")}`;

function fail(status: number, code: string): Answer {
  return { status, json: { error: { message: code, type: "x", param: null, code, request_id: "req_test" } } };
}

/** What the made-up test model offers: three in the catalog and one the catalog does not know. */
export const OFFERED = ["test-chat", "test-embed", "test-small", "made-up-new"];

export class FakeModels {
  readonly catalog: Json[];
  allowed: Set<string>;
  deployments: Json[] = [];
  tests: Json[] = [];
  prices: Json[] = [];
  projectModels: Json[] = [];
  rates: Json[] = [];
  readonly locations = [
    { code: "this-computer", description: "This computer, for trying the product only", trial_only: true },
  ];

  constructor(
    private readonly org: string,
    provider: string,
    private readonly actor: () => string,
    private readonly log: (action: string, kind: string, id: string | null, after: unknown) => void,
  ) {
    const model = (name: string, kind: string, context: number) => ({
      id: newId(),
      provider_id: provider,
      name,
      made_by: "Test model",
      is_open_weight: false,
      kind,
      lifecycle: "available",
      vector_space: kind === "embedding" ? name : null,
      released_on: null,
      retires_on: null,
      first_seen_at: ISO,
      last_seen_at: null,
      capabilities: {
        valid_during: { from: ISO, until: null },
        context_tokens: context,
        max_output_tokens: kind === "chat" ? 4000 : null,
        supports_streaming: kind === "chat",
      },
      etag: '"m1"',
    });
    this.catalog = [model("test-chat", "chat", 32000), model("test-embed", "embedding", 8000)];
    this.catalog.push({ ...model("test-small", "chat", 16000) });
    // The organization may use the first two; test-small is in the catalog, but not chosen for it.
    this.allowed = new Set(this.catalog.slice(0, 2).map((m) => String(m.id)));
  }

  model(name: string): Json | undefined {
    return this.catalog.find((m) => m.name === name);
  }

  /** A connected model, with a price proposed by someone else: for the pages of one model. */
  connect(name: string, status = "waiting", proposedBy?: string): Json {
    const model = this.model(name);
    const made = this.newDeployment({
      account_id: newId(),
      model_id: model?.id,
      provider_model_name: name,
      accepts_formats: ["chat_completions"],
      processing_location: "this-computer",
    });
    made.status = status;
    if (proposedBy) this.propose(String(model?.id), proposedBy, "2", "10");
    this.tests.push(
      ...["chat", "streaming", "tools", "images", "documents", "structured_output", "reasoning_levels"].map(
        (ability) => this.test(String(made.id), ability),
      ),
      { ...this.test(String(made.id), "audio"), result: "not_possible", details: { planned: "release 2" } },
    );
    return made;
  }

  private hasPrice(model: unknown): boolean {
    return this.prices.some((p) => p.model_id === model && p.status === "approved");
  }

  private shown(d: Json): Json {
    return { ...d, has_price: this.hasPrice(d.model_id), etag: `"d-${String(d.status)}"` };
  }

  private newDeployment(b: Json): Json {
    const made = {
      organization_id: this.org,
      id: newId(),
      service_tier: "standard",
      status: "waiting",
      approved_by: null,
      approved_at: null,
      ...b,
    };
    this.deployments.push(made);
    return made;
  }

  private test(deployment: string, ability: string): Json {
    const details =
      ability === "streaming" ? { first_words_ms: 400 } : ability === "images" ? { expected: "red" } : {};
    return {
      organization_id: this.org,
      id: newId(),
      deployment_id: deployment,
      ability,
      result: ability === "reasoning_levels" ? "not_possible" : "works",
      details,
      measured_ms: 300,
      tested_at: new Date().toISOString(),
      started_by: this.actor(),
    };
  }

  private propose(model: string, by: string, input: string, output: string): Json {
    const made = {
      id: newId(),
      model_id: model,
      organization_id: this.org,
      service_tier: "standard",
      valid_during: { from: new Date().toISOString(), until: null },
      status: "proposed",
      basis: "internal_rate",
      source: "Our rate",
      proposed_by: by,
      approved_by: null,
      approved_at: null,
      lines: [
        { unit: "input_token", from_input_tokens: 0, usd_per_million: `${input}.00000000` },
        { unit: "output_token", from_input_tokens: 0, usd_per_million: `${output}.00000000` },
      ],
    };
    this.prices.push(made);
    return made;
  }

  /** The answer to a call about models, or null when it is about something else. */
  answer(key: string, ids: string[], query: URLSearchParams, b: Json, ifMatch: string | null): Answer | null {
    const ok = (json?: unknown, status = 200): Answer => ({ status, json });
    const page = (items: unknown[]) => ok({ items, next_cursor: null });
    const [id = "", second = ""] = ids;
    switch (key) {
      case "GET /models":
        return page(this.catalog);
      case "GET /locations":
        return page(this.locations);
      case "GET /allowed-models":
        return page(
          [...this.allowed].map((m) => ({
            organization_id: this.org,
            model_id: m,
            granted_by: null,
            granted_at: ISO,
          })),
        );
      case "POST /accounts/:id/discover": {
        const inUse = new Map(this.deployments.map((d) => [d.provider_model_name, d.id]));
        return ok({
          items: OFFERED.map((name) => {
            const m = this.model(name);
            const state = !m
              ? "new"
              : inUse.has(name)
                ? "in_use"
                : this.allowed.has(String(m.id))
                  ? "ready"
                  : "not_allowed";
            return {
              name,
              state,
              model_id: m?.id ?? null,
              kind: m?.kind ?? null,
              deployment_id: inUse.get(name) ?? null,
            };
          }),
        });
      }
      case "GET /deployments":
        return page(this.deployments.map((d) => this.shown(d)));
      case "POST /deployments": {
        if (!this.allowed.has(String(b.model_id))) return fail(422, "not_allowed");
        const made = this.newDeployment(b);
        this.log("deployment.create", "deployment", String(made.id), b);
        return ok(this.shown(made), 201);
      }
      case "GET /deployments/:id": {
        const found = this.deployments.find((d) => d.id === id);
        if (!found) return fail(404, "not_found");
        const shown = this.shown(found);
        return { status: 200, json: shown, headers: { ETag: String(shown.etag) } };
      }
      case "PATCH /deployments/:id": {
        const found = this.deployments.find((d) => d.id === id);
        if (!found) return fail(404, "not_found");
        if (ifMatch !== `"d-${String(found.status)}"`) return fail(412, "changed_by_someone_else");
        if ((b.status === "preview" || b.status === "enabled") && !this.hasPrice(found.model_id))
          return fail(409, "needs_price");
        Object.assign(found, b);
        this.log("deployment.change", "deployment", id, b);
        const shown = this.shown(found);
        return { status: 200, json: shown, headers: { ETag: String(shown.etag) } };
      }
      case "GET /deployments/:id/ability-tests":
        return page(this.tests.filter((t) => t.deployment_id === id));
      case "POST /deployments/:id/ability-tests": {
        const found = this.deployments.find((d) => d.id === id);
        if (!found) return fail(404, "not_found");
        if ((found.accepts_formats as string[]).includes("messages")) return fail(409, "not_ready_yet");
        const model = this.catalog.find((m) => m.id === found.model_id);
        const abilities =
          model?.kind === "embedding"
            ? ["embeddings"]
            : ["chat", "streaming", "tools", "images", "documents", "structured_output", "reasoning_levels"];
        const made = abilities.map((a) =>
          a === "embeddings" ? { ...this.test(id, a), details: { dimensions: 8 } } : this.test(id, a),
        );
        this.tests.push(...made);
        this.log("deployment.test_abilities", "deployment", id, null);
        return page(made);
      }
      case "GET /prices":
        return page(
          this.prices.filter((p) => !query.get("model_id") || p.model_id === query.get("model_id")),
        );
      case "POST /prices": {
        const made = this.propose(String(b.model_id), this.actor(), "0", "0");
        made.lines = b.lines;
        made.basis = b.basis;
        this.log("price.propose", "price", String(made.id), b);
        return ok(made, 201);
      }
      case "POST /prices/:id/approve": {
        const found = this.prices.find((p) => p.id === id);
        if (!found) return fail(404, "not_found");
        if (found.proposed_by === this.actor()) return fail(409, "second_person_needed");
        found.status = "approved";
        found.approved_by = this.actor();
        this.log("price.approve", "price", id, null);
        return ok(found);
      }
      case "POST /prices/:id/decline": {
        const found = this.prices.find((p) => p.id === id);
        if (!found) return fail(404, "not_found");
        if (found.status !== "proposed") return fail(409, "not_proposed");
        found.status = "rejected";
        this.log("price.decline", "price", id, b);
        return ok(found);
      }
      case "POST /prices/import": {
        // The file's lines, one proposal for each model: enough for what the page shows.
        const rows = String(b.text ?? "")
          .trim()
          .split("\n")
          .slice(1);
        const models = [...new Set(rows.map((row) => row.split(",")[1]))];
        const made = models.map((name) =>
          this.propose(String(this.model(String(name))?.id), this.actor(), "1", "2"),
        );
        return ok({ items: made }, 201);
      }
      case "POST /cost-estimate": {
        const price = this.prices.find((p) => p.model_id === b.model_id && p.status === "approved");
        if (!price) return fail(409, "no_price");
        const requests = Number(b.requests ?? 1);
        const quantities = b.quantities as Record<string, string>;
        // A fake only: the exact formula and its tests are in packages/shared.
        const lines = Object.entries(quantities).flatMap(([unit, amount]) => {
          const line = (price.lines as Json[]).find((l) => l.unit === unit);
          if (!line || Number(amount) === 0) return [];
          const quantity = Number(amount) * requests;
          const cost = (quantity * Number(line.usd_per_million)) / 1_000_000;
          return [
            {
              unit,
              quantity: String(quantity),
              from_input_tokens: 0,
              usd_per_million: line.usd_per_million,
              cost_usd: cost.toFixed(10),
            },
          ];
        });
        const total = lines.reduce((sum, l) => sum + Number(l.cost_usd), 0);
        return ok({
          price_id: price.id,
          basis: price.basis,
          at: new Date().toISOString(),
          lines,
          unpriced_units: [],
          total_usd: total.toFixed(10),
          per_request_usd: (total / requests).toFixed(10),
          currency: "USD",
          display_total: null,
          rate_date: null,
        });
      }
      case "GET /region/exchange-rates":
        return page([...this.rates].reverse());
      case "POST /region/exchange-rates": {
        if (this.rates.some((x) => x.currency === b.currency && x.rate_date === b.rate_date))
          return fail(409, "rate_added");
        this.rates.push(b);
        return ok(b, 201);
      }
      case "GET /projects/:id/models":
        return page(this.projectModels.filter((p) => p.project_id === id));
      case "POST /projects/:id/models": {
        if (this.projectModels.some((p) => p.project_id === id && p.model_id === b.model_id))
          return fail(409, "already_allowed");
        const made = {
          organization_id: this.org,
          project_id: id,
          model_id: b.model_id,
          granted_at: ISO,
          expires_at: null,
        };
        this.projectModels.push(made);
        this.log("project_model.allow", "project_model", id, b);
        return ok(made, 201);
      }
      case "DELETE /projects/:id/models/:id":
        this.projectModels = this.projectModels.filter(
          (p) => !(p.project_id === id && p.model_id === second),
        );
        this.log("project_model.remove", "project_model", id, null);
        return ok(undefined, 204);
      case "GET /region/organizations/:id/models":
        return page(
          [...this.allowed].map((m) => ({
            organization_id: id,
            model_id: m,
            granted_by: null,
            granted_at: ISO,
          })),
        );
      case "PUT /region/organizations/:id/models":
        this.allowed = new Set(b as unknown as string[]);
        return ok(undefined, 204);
      case "POST /region/models": {
        if (this.model(String(b.name))) return fail(409, "name_taken");
        const made = {
          id: newId(),
          is_open_weight: false,
          lifecycle: "available",
          released_on: null,
          retires_on: null,
          first_seen_at: ISO,
          last_seen_at: null,
          capabilities: null,
          etag: '"m1"',
          vector_space: null,
          ...b,
        };
        this.catalog.push(made);
        return ok(made, 201);
      }
      default:
        return null;
    }
  }
}
