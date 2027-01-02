"""Checks the API files against each other, the database design and the official OpenAI library.

Needs: pip install openai openapi-spec-validator jsonschema pyyaml, and an empty database with schema.sql.
Run:   PSQL="psql -d gateway_checks" python3 api/tests/check_api.py
The stand-in Gateway below only replays the examples in gateway.openapi.yaml. It is not the product.

Against a real Gateway, the same library asks the same questions of all five operations, and the database checks
are left out. The models are those of the built-in test model, unless named:
       GATEWAY_URL=http://localhost:8000/v1 GATEWAY_KEY=gw_... python3 api/tests/check_api.py
       (optional: GATEWAY_CHAT_MODEL, GATEWAY_EMBEDDING_MODEL)
"""
import http.server, json, os, pathlib, re, shlex, subprocess, threading, uuid

import openai, yaml
from jsonschema import Draft202012Validator
from openapi_spec_validator import validate

API = pathlib.Path(__file__).resolve().parent.parent
gateway, control = (yaml.safe_load((API / f"{n}.openapi.yaml").read_text()) for n in ("gateway", "control"))
record_schema = json.loads((API / "usage-record.schema.json").read_text())
failed = total = 0


def check(name, ok, note=""):
    global failed, total
    total += 1; failed += not ok
    print(("PASS  " if ok else "FAIL  ") + name + ("" if ok else f"  ({note})"))


def sql(text):
    r = subprocess.run(shlex.split(os.environ.get("PSQL", "psql -d gateway_checks")) + ["-Atq", "-v", "ON_ERROR_STOP=1"], input=text, capture_output=True, text=True)
    if r.returncode: raise RuntimeError(r.stderr)
    return r.stdout.strip()


def problems(schema, value, spec=gateway):
    v = Draft202012Validator({**schema, "components": spec["components"]})
    return [f"{list(e.path)}: {e.message}" for e in v.iter_errors(value)]


def operations(spec):
    return [(m.upper() + " " + p, o) for p, ms in spec["paths"].items() for m, o in ms.items()]


# --- The files themselves -------------------------------------------------------------------------
validate(gateway); validate(control)
check("Both API files are valid OpenAPI 3.1", True)
bad = []
for name, o in operations(gateway):
    for part in [o.get("requestBody", {})] + list(o["responses"].values()):
        c = part.get("content", {}).get("application/json", {})
        if "example" in c: bad += [f"{name} {p}" for p in problems(c["schema"], c["example"])]
check("Every example matches its own definition", not bad, bad[:3])

def empty_values(s, at=""):
    """A comma inside unquoted YAML text splits it, leaving a stray key with no value. Examples may hold null."""
    if isinstance(s, dict):
        return [f"{at}.{k}" for k, v in s.items() if v is None and k not in ("default", "const")] +                [x for k, v in s.items() if k not in ("example", "examples") for x in empty_values(v, f"{at}.{k}")]
    return [x for i, v in enumerate(s) for x in empty_values(v, f"{at}[{i}]")] if isinstance(s, list) else []
broken = empty_values(gateway, "gateway") + empty_values(control, "control")
check("No definition holds a stray key from broken YAML", not broken, broken[:3])

REAL = os.environ.get("GATEWAY_URL")
if REAL: print("Asking the Gateway at", REAL)

if not REAL:
  known = set(sql("select distinct permission from tenancy.role_permissions").split())
  used = {p for _, o in operations(control) for p in o["x-permission"].split(" or ")} - {"public", "signed_in", "refresh_cookie"}
  check("Every permission an address needs is held by some role", used <= known, used - known)
  check("Every permission a role holds is used by some address", known - {"models.call"} <= used, known - used)
  only = [n for n, o in operations(control) if "prompts.read" in o["x-permission"]]
  check("Saved prompts can be read at one address only", len(only) == 1 and all(x.endswith("/content") for x in only), only)
  check("No organization address is open without a permission", not [n for n, o in operations(control) if "{organization_id}" in n and o["x-permission"] in ("public", "signed_in")])

  secret = re.compile(r"_hash$|vault|password|^secret$|token_hash|encrypted")
  def names(s, seen=()):
      if isinstance(s, dict):
          if "$ref" in s:
              n = s["$ref"].split("/")[-1]
              if n not in seen: yield from names(control["components"]["schemas"][n], (*seen, n))
          for k, v in s.items():
              if k == "properties": yield from v
              yield from names(v, seen)
      elif isinstance(s, list):
          for v in s: yield from names(v, seen)
  leaks = [f"{n}: {x}" for n, o in operations(control) for r in o["responses"].values() for c in r.get("content", {}).values() for x in names(c["schema"]) if secret.search(x)]
  check("No reply contains a password, fingerprint or vault address", not leaks, leaks[:3])

  ids = {o["operationId"]: o for _, o in operations(control)}
  body = lambda oid: ids[oid]["requestBody"]["content"]["application/json"]["schema"]
  props = lambda name: control["components"]["schemas"][name]["properties"]
  added = "listProjectRoutes allowProjectRoute removeProjectRoute listTagRules createTagRule changeTagRule removeTagRule previewTagRule remindTagOwners previewAlertRule listOrganizationTotals listAllowedModels listOrganizationModels replaceOrganizationModels openSetupLink createFirstOwner createEmergencyAccount listAbilityTests testAbilities assignOtherReviewer createRelease compareReleases listEmergencyAccounts".split()
  check("Every page of the first release has the operations it needs (step 1.01)", set(added) <= set(ids), set(added) - set(ids))
  check("A route's name cannot change after it is created (C19)", "name" not in props("RouteChange") and "name" in props("RouteInput"))
  check("One Playground message can go to two models (C16)", body("sendMessage")["properties"]["models"]["maxItems"] == 2)
  check("A new organization gets its budget and models in the same step (C9)", {"monthly_budget_usd", "model_ids"} <= set(body("createOrganization")["properties"]))
  check("An invitation can name a team (C5)", "team_id" in body("createInvitation")["properties"])
  check("An alert rule needs at least one channel and one recipient (C7)", {"channel_ids", "recipients"} <= set(control["components"]["schemas"]["AlertRuleInput"]["required"]))
  check("The first-setup link never travels in an address (C10)", not [n for n, o in operations(control) if n.split(" ")[1].startswith("/setup") and o.get("parameters")])
  check("Emergency accounts show only name, last use and second step (C15)",
        set(ids["listEmergencyAccounts"]["responses"]["200"]["content"]["application/json"]["schema"]["items"]["properties"]) == {"user_id", "display_name", "last_used_at", "has_second_factor"})

  codes = {c["code"]: c for c in gateway["x-error-codes"]}
  types = set(re.findall(r"'([a-z_]+)'::text", sql("select pg_get_constraintdef(oid) from pg_constraint where conname = 'requests_error_type_check'")))
  check("Every error code is saved under a type the database knows", all(c["recorded_as"] in types | {"not saved"} for c in codes.values()))

  # --- A usage record travels from the queue into the database ------------------------------------------
  U = lambda n: f"00000000-0000-0000-0000-{n:012d}"
  org, user, project, dep, req = U(1), U(2), U(3), U(8), str(uuid.uuid4())
  usage = {"record_version": 1, "tags": {"platform": "legal-portal"}, "warnings": [{"position": 1, "code": "value_reduced", "field": "max_completion_tokens", "asked_for": "200000", "used": "128000"}],
           "request": {"organization_id": org, "id": req, "project_id": project, "user_id": user, "kind": "chat", "source": "api", "api_format": "responses", "gateway_environment": "production",
                       "requested_name": "chat-default", "outcome": "success", "gateway_status": 200, "started_at": "2026-12-28T15:00:00Z", "total_ms": 900, "attempt_count": 2,
                       "input_tokens": 812, "cached_input_tokens": 512, "output_tokens": 64, "cost_usd": "0.0006640000", "run_id": "r1"},
           "attempts": [
               {"attempt": {"id": str(uuid.uuid4()), "attempt_number": 1, "stage": "first", "deployment_id": dep, "processing_location": "uae-1", "succeeded": False, "provider_status": 503,
                            "error_type": "provider_outage", "started_at": "2026-12-28T15:00:00Z", "model_ms": 80, "cost_usd": "0"}, "cost_lines": []},
               {"attempt": {"id": str(uuid.uuid4()), "attempt_number": 2, "stage": "fallback", "deployment_id": dep, "processing_location": "uae-1", "succeeded": True, "provider_status": 200,
                            "started_at": "2026-12-28T15:00:00Z", "model_ms": 700, "cost_usd": "0.0006640000"},
                "cost_lines": [{"unit": "input_token", "quantity": "812", "cost_usd": "0.0004080000"}, {"unit": "output_token", "quantity": "64", "cost_usd": "0.0002560000"}]}]}
  check("The sample usage record matches its definition", not list(Draft202012Validator(record_schema).iter_errors(usage)), [e.message for e in Draft202012Validator(record_schema).iter_errors(usage)][:3])


  def insert(table, row):
      cols = ", ".join(row)
      return f"insert into {table} ({cols}) select {cols} from jsonb_populate_record(null::{table}, $j${json.dumps(row)}$j$);\n"


  script = "begin;\n" + f"""insert into ops.approved_locations values ('uae-1','UAE',now(),'https://example.com');
  insert into identity.users(id,display_name,contact_email,status) values ('{user}','U','u@example.com','active');
  insert into tenancy.organizations(id,name,slug) values ('{org}','O','o');
  insert into tenancy.organization_members(organization_id,user_id) values ('{org}','{user}');
  insert into tenancy.projects(organization_id,id,name,owner_id) values ('{org}','{project}','P','{user}');
  insert into catalog.providers(id,code,name) values ('{U(4)}','p','P');
  insert into catalog.models(id,provider_id,name,made_by,kind) values ('{U(5)}','{U(4)}','m','M','chat');
  insert into gateway.organization_models(organization_id,model_id) values ('{org}','{U(5)}');
  insert into gateway.provider_subscriptions(organization_id,id,provider_id,name) values ('{org}','{U(6)}','{U(4)}','S');
  insert into gateway.provider_accounts(organization_id,id,subscription_id,name,connection_type,endpoint_host,owner_id) values ('{org}','{U(7)}','{U(6)}','A','openai','x','{user}');
  insert into gateway.deployments(organization_id,id,account_id,model_id,provider_model_name,accepts_formats,processing_location,status,approved_by) values ('{org}','{dep}','{U(7)}','{U(5)}','m','{{chat_completions}}','uae-1','enabled','{user}');
  set local role app_worker; set local app.organization_id = '{org}';
  """
  script += insert("usage.requests", usage["request"])
  for a in usage["attempts"]:
      script += insert("usage.attempts", {"organization_id": org, "request_id": req, **a["attempt"]})
      for c in a["cost_lines"]: script += insert("usage.cost_lines", {"organization_id": org, "attempt_id": a["attempt"]["id"], **c})
  for w in usage["warnings"]: script += insert("usage.request_warnings", {"organization_id": org, "request_id": req, **w})
  script += "select (select count(*) from usage.requests), (select count(*) from usage.attempts), (select sum(cost_usd) from usage.cost_lines) = (select cost_usd from usage.requests);\nrollback;"
  try: got = sql(script)
  except RuntimeError as e: got = str(e)
  check("The Worker's login can save it, and its cost adds up", got == "1|2|t", got)


# --- The official OpenAI library against a stand-in Gateway, or a real one ------------------------------------
example = lambda path, m="post": gateway["paths"][path][m]["responses"]["200"]["content"]["application/json"]["example"]
calls, seen = [], []


class StandIn(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    def log_message(self, *a): pass

    def reply(self, status, body, headers=(), kind="application/json"):
        data = body if isinstance(body, bytes) else json.dumps(body).encode()
        self.send_response(status)
        for k, v in [("Content-Type", kind), ("Content-Length", str(len(data))), ("x-request-id", "0197f3a2-6c1e-7d44-9b1a-2f6f0a9c1e55"), *headers]: self.send_header(k, v)
        self.end_headers(); self.wfile.write(data)

    def error(self, code, headers=()):
        c = codes[code]
        self.reply(c["status"], {"error": {"message": c["meaning"], "type": c["type"], "param": None, "code": code, "gateway": {"request_id": U(9), "should_retry": c["retry"]}}},
                   [("x-should-retry", str(c["retry"]).lower()), *headers])

    def do_GET(self):
        path = self.path.removeprefix("/v1")
        calls.append(path)
        self.reply(200, example("/models", "get") if path == "/models" else example("/models/{name}", "get"))

    def do_POST(self):
        path = self.path.removeprefix("/v1")
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        calls.append(path); seen.append((path, body, {k.lower(): v for k, v in self.headers.items()}))
        schema = gateway["paths"][path]["post"]["requestBody"]["content"]["application/json"]["schema"]
        if problems(schema, body): return self.error("unsupported_field")
        name = body["model"]
        if name in codes:
            first = sum(b["model"] == name for _, b, _ in seen) == 1
            if first or not codes[name]["retry"]: return self.error(name, [("Retry-After", "1")] if codes[name]["status"] == 429 else [])
        ok = example(path)
        if not body.get("stream"): return self.reply(200, ok)
        ev = lambda d, n=None: (f"event: {n}\n" if n else "") + f"data: {json.dumps(d)}\n\n"
        if path == "/responses":
            item, at = ok["output"][0], {"item_id": ok["output"][0]["id"], "output_index": 0, "content_index": 0}
            text, opened = item["content"][0]["text"], {**ok, "status": "in_progress", "output": [], "usage": None}
            out = "".join(ev({"type": t, "sequence_number": i, **x}, t) for i, (t, x) in enumerate([
                ("response.created", {"response": opened}), ("response.in_progress", {"response": opened}),
                ("response.output_item.added", {"output_index": 0, "item": {**item, "status": "in_progress", "content": []}}),
                ("response.content_part.added", {**at, "part": {**item["content"][0], "text": ""}}),
                ("response.output_text.delta", {**at, "delta": text, "logprobs": []}),
                ("response.output_text.done", {**at, "text": text, "logprobs": []}),
                ("response.content_part.done", {**at, "part": item["content"][0]}),
                ("response.output_item.done", {"output_index": 0, "item": item}),
                ("response.completed", {"response": ok})]))
        else:
            chunk = lambda choices, **x: {"id": "c", "object": "chat.completion.chunk", "created": 1, "model": "m", "choices": choices, **x}
            out = ev(chunk([{"index": 0, "delta": {"role": "assistant", "content": "Hello"}, "finish_reason": None}]))
            if name == "breaks-midway":
                out += ev({"error": {"message": "The model stopped early.", "type": "provider_error", "param": None, "code": "provider_error", "gateway": {"request_id": U(9), "should_retry": False}}})
            else:
                out += ev(chunk([{"index": 0, "delta": {}, "finish_reason": "stop"}]))
                if body.get("stream_options", {}).get("include_usage"): out += ev(chunk([], usage=ok["usage"], gateway=ok["gateway"]))
                out += "data: [DONE]\n\n"
        self.reply(200, out.encode(), kind="text/event-stream")


if REAL:
    chat_model, embedding_model = os.environ.get("GATEWAY_CHAT_MODEL", "test-chat"), os.environ.get("GATEWAY_EMBEDDING_MODEL", "test-embed")
    client = openai.OpenAI(base_url=REAL, api_key=os.environ["GATEWAY_KEY"], default_headers={"Gateway-Tags": "platform=legal-portal"})
    extra = {"gateway": {"tags": {"api_operation": "summarise"}}}
    costed = lambda g: bool(re.fullmatch(r"\d+\.\d{10}", g["cost"]["total_usd"])) and isinstance(g["warnings"], list)
    broken = dict(model=chat_model, messages=[{"role": "user", "content": "Hello [test:cut-off]"}])  # the test model stops halfway
else:
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), StandIn)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    client = openai.OpenAI(base_url=f"http://127.0.0.1:{server.server_port}/v1", api_key="gw_uae_example", default_headers={"Gateway-Tags": "platform=legal-portal"})
    chat_model, embedding_model = "chat-default", "text-embedding-3-large"
    extra = {"gateway": {"tags": {"api_operation": "summarise"}, "fallback": ["chat-small"]}}
    costed = lambda g: g["cost"]["total_usd"] == "0.0006640000" and g["warnings"]
    broken = dict(model="breaks-midway", messages=[{"role": "user", "content": "Hello"}])
hello = [{"role": "user", "content": "Hello"}]

r = client.chat.completions.create(model=chat_model, messages=hello, extra_body=extra)
check("A chat reply works, with cost and warnings attached", r.choices[0].message.content and costed(r.gateway))
check("The request ID reaches the caller", r._request_id == (r.gateway["request_id"] if REAL else "0197f3a2-6c1e-7d44-9b1a-2f6f0a9c1e55"))
if not REAL:
    check("Tags arrive from the header and the body", seen[-1][2].get("gateway-tags") == "platform=legal-portal" and seen[-1][1]["gateway"]["tags"]["api_operation"] == "summarise")
chunks = list(client.chat.completions.create(model=chat_model, messages=hello, stream=True, stream_options={"include_usage": True}))
check("Chat streaming works, with cost in the last part", "".join(c.choices[0].delta.content or "" for c in chunks if c.choices) and chunks[-1].gateway["cost"]["is_complete"])
chunks = list(client.chat.completions.create(model=chat_model, messages=hello, stream=True))
check("Without include_usage, every part has a choice, so simple code does not break", all(c.choices for c in chunks))
try: list(client.chat.completions.create(**broken, stream=True)); ok = False
except openai.APIError as e: ok = e.code == "provider_error"
check("A break in the middle of a stream raises an error", ok)
r = client.responses.create(model=chat_model, input="Hello", store=False, extra_body=extra)
check("The Responses format works, even when Claude answers", r.output_text and r.gateway["provider"] == ("test-model" if REAL else "bedrock") and r.store is False)
with client.responses.stream(model=chat_model, input="Hello") as stream:  # the library checks each event's place
    events = list(stream)
check("Responses streaming works, with cost in the last event", events[-1].type == "response.completed" and events[-1].response.gateway["attempts"] == (1 if REAL else 2))
r = client.embeddings.create(model=embedding_model, input=["First text", "Second text"], encoding_format="float")
check("Embeddings work", len(r.data) == 2 and costed(r.gateway))
ids = [m.id for m in client.models.list()]
check("Listing models works", (chat_model in ids if REAL else ids == ["chat-default"]) and "supports_tools" in client.models.retrieve(chat_model).gateway)


def refused(**k):
    try: client.responses.create(model=chat_model, input="Hello", **k); return False
    except openai.BadRequestError as e: return e.code == "unsupported_field"
check("Saving replies at the provider is refused", refused(store=True))
check("Features that need saved replies are refused", refused(previous_response_id="resp_1") and refused(background=True))
check("Provider-hosted tools are refused", refused(tools=[{"type": "code_interpreter", "container": {"type": "auto"}}]))


def attempts(code):  # the stand-in answers with the error code that a model is named after
    before = len(seen)
    try: client.chat.completions.create(model=code, messages=hello); worked = True
    except openai.APIStatusError as e: worked = e.code != code and "wrong code"
    return len(seen) - before, worked
if not REAL:
    wrong = {c: attempts(c) for c, d in codes.items() if not d["retry"]}
    wrong = {c: v for c, v in wrong.items() if v != (1, False)}
    check("The library does not repeat errors that cannot succeed", not wrong, wrong)
    wrong = {c: attempts(c) for c, d in codes.items() if d["retry"]}
    wrong = {c: v for c, v in wrong.items() if v != (2, True)}
    check("The library waits and repeats errors that can succeed", not wrong, wrong)
    server.shutdown()
print(f"{total - failed} of {total} checks passed")
raise SystemExit(bool(failed))
