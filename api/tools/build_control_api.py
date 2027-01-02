"""Builds control.openapi.yaml and usage-record.schema.json from the database design.

Usage: psql -Atq -d <database with schema.sql> -f api/tools/columns.sql | python3 api/tools/build_control_api.py
Once the Control service exists, its own code should produce this file instead.
"""
import json, pathlib, sys
import yaml

HERE = pathlib.Path(__file__).resolve().parent.parent
COLUMNS = {}
for c in json.load(sys.stdin):
    COLUMNS.setdefault(c["table"], []).append(c)

# Never returned by the API, whatever the table.
HIDDEN = ("_hash", "vault_ref", "vault_key_ref", "encrypted_data", "encrypted_body", "checksum", "signature", "_code_step")
TYPES = {
    "uuid": {"type": "string", "format": "uuid"}, "text": {"type": "string"}, "citext": {"type": "string"},
    "character": {"type": "string"}, "boolean": {"type": "boolean"}, "integer": {"type": "integer"},
    "bigint": {"type": "integer"}, "date": {"type": "string", "format": "date"}, "inet": {"type": "string"},
    "numeric": {"type": "string", "description": "Decimal text, so nothing is lost to rounding."},
    "timestamp with time zone": {"type": "string", "format": "date-time"}, "jsonb": {"type": "object"},
    "tstzrange": {"type": "object", "properties": {"from": {"type": "string", "format": "date-time"},
                  "until": {"type": ["string", "null"], "format": "date-time"}}},
    "_text": {"type": "array", "items": {"type": "string"}}, "_cidr": {"type": "array", "items": {"type": "string"}},
    "_int4": {"type": "array", "items": {"type": "integer"}},
}


def field(c, null_ok=True):
    s = dict(TYPES[c["udt"] if c["type"] == "ARRAY" else c["type"]])
    if c.get("allowed"):
        s["enum"] = sorted(c["allowed"])
    if c["nullable"] and null_ok:
        s["type"] = [s["type"], "null"]
        if "enum" in s:
            s["enum"] = s["enum"] + [None]
    return s


def columns(table):
    return [c for c in COLUMNS[table] if not c["name"].endswith(HIDDEN)]


# ---- Resources: API name -> table, and fields a caller may write ---------------------------------
R = {
    "User": ("identity.users", "display_name time_zone language release_notes_email"),
    "Session": ("identity.sessions", ""),
    "SecondFactor": ("identity.second_factors", "kind label"),
    "Organization": ("tenancy.organizations", "name display_currency time_zone default_language usage_retention_months allow_email_sign_in require_second_factor"),
    "Domain": ("tenancy.organization_domains", "domain require_microsoft"),
    "MicrosoftTenant": ("tenancy.microsoft_tenants", "create_users_on_first_sign_in"),  # the ID comes from Microsoft
    "MicrosoftRole": ("tenancy.microsoft_role_mappings", "tenant_id entra_role role_code"),
    "Member": ("tenancy.organization_members", "status"),
    "RoleAssignment": ("tenancy.role_assignments", "user_id role_code project_id expires_at"),
    "Invitation": ("tenancy.invitations", "email role_code project_id team_id"),
    "Project": ("tenancy.projects", "name owner_id cost_centre environment status data_level content_logging content_retention_days on_mismatch default_max_output_tokens"),
    "Team": ("tenancy.teams", "project_id name status"),
    "TeamMember": ("tenancy.team_members", "user_id is_lead"),
    "ServiceAccount": ("tenancy.service_accounts", "project_id name owner_id status"),
    "WorkloadIdentity": ("tenancy.workload_identities", "issuer subject audience"),
    "AccessReview": ("tenancy.access_reviews", "name reviewer_id due_at"),
    "AccessReviewItem": ("tenancy.access_review_items", "decision"),
    "AccessRequest": ("tenancy.access_requests", "project_id kind details reason access_expires_at"),
    "AccessDecision": ("tenancy.access_request_decisions", "decision comment"),
    "Comment": ("tenancy.access_request_comments", "body"),
    "Provider": ("catalog.providers", "code name status_page_url"),
    "Model": ("catalog.models", "provider_id name made_by is_open_weight kind lifecycle vector_space released_on retires_on"),
    "Capabilities": ("catalog.model_capabilities", "valid_during context_tokens max_output_tokens input_media supports_tools supports_streaming reasoning_levels extra source_url"),
    "ExchangeRate": ("catalog.exchange_rates", "currency rate_date units_per_usd source"),
    "Price": ("catalog.price_versions", "model_id service_tier valid_during basis source"),
    "Subscription": ("gateway.provider_subscriptions", "provider_id name renews_on"),
    "Account": ("gateway.provider_accounts", "subscription_id name connection_type sign_in_method is_self_hosted endpoint_host base_path owner_id status requests_per_minute tokens_per_minute plain_http"),
    "Credential": ("gateway.credential_versions", "rotate_by"),
    "Deployment": ("gateway.deployments", "account_id model_id provider_model_name service_tier accepts_formats processing_location status"),
    "ProjectModel": ("gateway.project_models", "model_id expires_at"),
    "ProjectRoute": ("gateway.project_routes", "route_id"),
    "OrganizationModel": ("gateway.organization_models", ""),
    "AbilityTest": ("gateway.ability_tests", ""),
    "Route": ("gateway.routes", "project_id name balance_by max_retries timeout_seconds status"),
    "RouteTarget": ("gateway.route_targets", "deployment_id step weight"),
    "ApiKey": ("gateway.api_keys", "project_id team_id service_account_id name allowed_ips expires_at"),
    "Limit": ("gateway.limits", "project_id team_id user_id api_key_id model_id measure maximum expires_at"),
    "Budget": ("gateway.budgets", "project_id team_id user_id api_key_id period time_zone amount_usd alert_percents at_limit cheaper_route_id cheaper_route_from_percent status"),
    "BudgetPeriod": ("gateway.budget_periods", ""),
    "EmergencyStop": ("gateway.emergency_stops", "provider_id model_id project_id user_id api_key_id reason is_security running_requests ends_at"),
    "Tag": ("usage.tag_values", "name parent_id status merged_into"),
    "TagRule": ("usage.tag_rules", "kind project_id environment level required_from"),
    "Request": ("usage.requests", ""),
    "Attempt": ("usage.attempts", ""),
    "CostLine": ("usage.cost_lines", ""),
    "HostingCost": ("usage.hosting_costs", "deployment_id starts_at ends_at servers cost_usd source"),
    "Warning": ("usage.request_warnings", ""),
    "Conversation": ("usage.playground_conversations", "project_id team_id title is_pinned settings"),
    "SettingsRelease": ("ops.settings_releases", ""),
    "GatewayInstance": ("ops.gateway_instances", ""),
    "HealthCheck": ("ops.health_checks", ""),
    "Channel": ("ops.notification_channels", "kind name"),
    "AlertRule": ("ops.alert_rules", "project_id name measure comparison threshold window_minutes minimum_requests is_active"),
    "AlertRecipient": ("ops.alert_rule_recipients", "kind role_code user_id"),
    "Alert": ("ops.alerts", ""),
    "Notification": ("ops.notifications", ""),
    "AuditEvent": ("ops.audit_events", ""),
    "JobRun": ("ops.job_runs", ""),
    "Location": ("ops.approved_locations", "code"),  # the rest comes from the region file
}
ref = lambda n: {"$ref": f"#/components/schemas/{n}"}
schemas = {}
for name, (table, writable) in R.items():
    cols = columns(table)
    schemas[name] = {"type": "object", "required": [c["name"] for c in cols if not c["nullable"]],
                     "properties": {c["name"]: field(c) for c in cols}}
    if writable:
        w = writable.split()
        by = {c["name"]: c for c in cols}
        schemas[name + "Input"] = {"type": "object", "additionalProperties": False,
                                   "required": [x for x in w if not by[x]["nullable"] and not by[x]["has_default"]],
                                   "properties": {x: field(by[x]) for x in w}}
        schemas[name + "Change"] = {"type": "object", "additionalProperties": False, "minProperties": 1,
                                    "properties": {x: field(by[x]) for x in w}}

for n, t in (("display_name", {"type": "string"}), ("contact_email", {"type": "string"}), ("last_seen_at", {"type": ["string", "null"], "format": "date-time"}),
             ("roles", {"type": "array", "items": ref("RoleAssignment")})):
    schemas["Member"]["properties"][n] = t
line = {"type": "object", "additionalProperties": False, "required": ["unit", "usd_per_million"],
        "properties": {c["name"]: field(c) for c in COLUMNS["catalog.price_lines"] if c["name"] != "price_version_id"}}
schemas["PriceLine"] = line
schemas["Session"]["properties"]["current"] = {"type": "boolean", "description": "The device that asks."}
# Records changed without a get operation carry their ETag, to send back in If-Match.
for k in ("Domain", "MicrosoftTenant"):
    schemas[k]["properties"]["etag"] = {"type": "string", "description": "Send it back in If-Match when changing the record."}
    schemas[k]["required"].append("etag")
schemas["Domain"]["properties"]["dns_record"] = {
    "type": "object", "required": ["type", "name", "value"], "description": "Publish this record at the domain, then verify it.",
    "properties": {"type": {"type": "string", "enum": ["TXT"]}, "name": {"type": "string"}, "value": {"type": "string"}}}
schemas["Domain"]["required"].append("dns_record")
schemas["Domain"]["properties"]["require_microsoft"]["description"] = "Once the domain is verified, its addresses sign in only with Microsoft. Platform owners keep their password."
schemas["MicrosoftRoleInput"]["properties"]["role_code"]["enum"] = ["analyst", "auditor", "finance_admin", "organization_admin", "security_admin"]
# Roles a person can be given here. The platform owner and service accounts are never given this way.
PERSON_ROLES = ["analyst", "auditor", "developer", "finance_admin", "organization_admin", "project_admin", "prompt_reader", "security_admin"]
schemas["RoleAssignmentInput"]["properties"]["role_code"]["enum"] = PERSON_ROLES
schemas["RoleAssignmentInput"]["properties"]["reason"] = {"type": "string", "minLength": 1, "maxLength": 500, "description": "Saved in the audit log. Needed for prompt_reader."}
schemas["Member"]["required"] += ["display_name", "contact_email", "last_seen_at", "roles"]
schemas["MemberChange"]["properties"]["status"]["enum"] = ["active", "suspended"]
schemas["Location"]["description"] = "A place where models may process requests for this region. Only codes in the region file can be added."
# Provider accounts carry what the page shows of their secret, never the secret: only its last four characters.
schemas["Account"]["properties"]["allowed_here"] = {"type": "boolean", "description": "The region lists the account's address, or it is our own server on the private network."}
schemas["Account"]["properties"]["current_secret"] = {"type": ["object", "null"], "description": "The active secret, without the secret. Null when there is none.",
    "required": ["id", "last_four", "created_at", "rotate_by", "last_test_ok"], "properties": {
        "id": {"type": "string", "format": "uuid"}, "last_four": {"type": ["string", "null"]}, "created_at": {"type": "string", "format": "date-time"},
        "rotate_by": {"type": ["string", "null"], "format": "date"}, "last_test_ok": {"type": ["boolean", "null"]}}}
schemas["Account"]["required"] += ["allowed_here", "current_secret"]
schemas["AccountInput"]["properties"].pop("status")  # the first test decides whether it starts switched on
schemas["AccountInput"]["properties"]["secret"] = {"type": "string", "minLength": 1, "maxLength": 4096, "writeOnly": True,
    "description": "Goes straight to the vault and is never returned. Leave it out only for our own server on the private network."}
schemas["Subscription"]["properties"]["etag"] = {"type": "string", "description": "Send it back in If-Match when changing the record."}
schemas["Subscription"]["required"].append("etag")
schemas["Price"]["properties"]["lines"] = {"type": "array", "items": ref("PriceLine")}
schemas["PriceInput"]["properties"]["lines"] = {"type": "array", "minItems": 1, "items": ref("PriceLine")}
schemas["PriceInput"]["required"].append("lines")
schemas["Model"]["properties"]["capabilities"] = {"type": ["object", "null"], "description": "What it can do now. Null when nothing is recorded for now.",
    "properties": {c["name"]: field(c) for c in COLUMNS["catalog.model_capabilities"] if c["name"] not in ("id", "model_id")}}
etag_field = {"type": "string", "description": "Send it back in If-Match when changing the record."}
for k in ("Model", "Provider", "Deployment"):
    schemas[k]["properties"]["etag"] = etag_field
    schemas[k]["required"].append("etag")
schemas["Model"]["required"].append("capabilities")
schemas["Deployment"]["properties"]["has_price"] = {"type": "boolean", "description": "An approved price covers this moment. Without one the model cannot be used."}
schemas["Deployment"]["required"].append("has_price")
for k in ("DeploymentInput", "DeploymentChange"):
    schemas[k]["properties"]["provider_model_name"]["description"] = "Exactly the name of the model in the catalog, with no line breaks."
schemas["DeploymentInput"]["properties"]["status"]["enum"] = ["waiting", "preview", "enabled"]
schemas["DeploymentChange"]["properties"]["status"]["enum"] = ["waiting", "preview", "enabled", "disabled"]
# A period is sent with from and until. Without from, it starts now; a price starts when it is approved, at the earliest.
for k in ("PriceInput", "CapabilitiesInput"):
    schemas[k]["required"].remove("valid_during")
quantity = {"type": ["integer", "string"], "description": "A whole number, or text with up to four decimals. Never a floating-point number."}
units = schemas["PriceLine"]["properties"]["unit"]
schemas["EstimateInput"] = {"type": "object", "additionalProperties": False, "required": ["model_id", "quantities"], "properties": {
    "model_id": {"type": "string", "format": "uuid"},
    "service_tier": {"type": "string", "enum": ["standard", "batch", "priority", "reserved"], "default": "standard"},
    "quantities": {"type": "object", "minProperties": 1, "description": "What one request uses, for each unit.", "propertyNames": units, "additionalProperties": quantity},
    "requests": {"type": "integer", "minimum": 1, "maximum": 10000000, "default": 1, "description": "How many such requests, for example in a day."},
    "at": {"type": "string", "format": "date-time", "description": "The moment whose price is used. Now without it."}}}
money = {"type": "string", "description": "US dollars, exact, with ten decimals."}
schemas["CostEstimate"] = {"type": "object", "additionalProperties": False, "required": ["price_id", "basis", "at", "lines", "unpriced_units", "total_usd", "per_request_usd", "currency", "display_total", "rate_date"], "properties": {
    "price_id": {"type": "string", "format": "uuid"}, "basis": {"type": "string"}, "at": {"type": "string", "format": "date-time"},
    "lines": {"type": "array", "items": {"type": "object", "additionalProperties": False, "required": ["unit", "quantity", "from_input_tokens", "usd_per_million", "cost_usd"], "properties": {
        "unit": {"type": "string"}, "quantity": {"type": "string"}, "from_input_tokens": {"type": "integer", "description": "The step used: chosen by the input of one request, for all its units."},
        "usd_per_million": {"type": "string"}, "cost_usd": money}}},
    "unpriced_units": {"type": "array", "items": {"type": "string"}, "description": "Units asked for that the price does not cover. Then the totals are null, never 0."},
    "total_usd": {**money, "type": ["string", "null"]}, "per_request_usd": {**money, "type": ["string", "null"]},
    "currency": {"type": "string", "description": "The organization's currency for showing amounts."},
    "display_total": {"type": ["string", "null"], "description": "The total in that currency with two decimals, from the latest rate on or before the day. Null in US dollars or without a rate."},
    "rate_date": {"type": ["string", "null"], "format": "date"}}}
schemas["HostingCostInput"]["required"].remove("source")
schemas["HostingCostInput"]["properties"]["source"]["default"] = "manual"
schemas["ExchangeRateInput"]["properties"]["currency"]["pattern"] = "^[A-Z]{3}$"
schemas["ExchangeRateInput"]["properties"]["currency"]["description"] = "Three capital letters, not USD: costs stay in US dollars."
# A period of abilities has only a start: the next period ends it, so nothing already asked changes meaning.
schemas["CapabilitiesInput"]["properties"]["valid_during"] = {
    "type": "object", "additionalProperties": False, "description": "From when, now or later. Without from, it starts now.",
    "properties": {"from": {"type": "string", "format": "date-time"}}}
schemas["PriceInput"]["properties"]["basis"]["description"] = "provider_price for a public price; contract_price (the default) or internal_rate, the rate of a model we host, for an organization."
for k in ("ModelInput",):
    schemas[k]["required"] = [x for x in schemas[k]["required"] if x != "lifecycle"]
ids = {"type": "array", "items": {"type": "string", "format": "uuid"}, "description": "Models this key may use. Empty means every model the project may use."}
for k in ("ApiKey", "ApiKeyInput"):
    schemas[k]["properties"]["model_ids"] = ids
schemas["Route"]["properties"]["targets"] = {"type": "array", "items": ref("RouteTarget")}
for k in ("RouteInput", "RouteChange"):
    schemas[k]["properties"]["targets"] = {"type": "array", "minItems": 1, "items": ref("RouteTargetInput")}
schemas["RouteInput"]["required"].append("targets")
schemas["RouteChange"]["properties"].pop("name")   # applications call routes by name, so it never changes
route_ids = {"type": "array", "items": {"type": "string", "format": "uuid"}, "description": "Routes the project may call. A call must also use a model the project may use."}
schemas["ServiceAccountInput"]["properties"]["status"]["enum"] = ["active", "suspended"]  # removed only exists after
schemas["WorkloadIdentityInput"]["required"] = ["issuer", "subject"]
schemas["WorkloadIdentityInput"]["properties"]["audience"] = {"type": "string", "description": "Leave it out: it is always the organization's own, <PUBLIC_URL>/organizations/<organization_id>."}
for k in ("Project", "ProjectInput"):
    schemas[k]["properties"]["route_ids"] = route_ids
schemas["AlertRule"]["properties"]["channel_ids"] = {"type": "array", "items": {"type": "string", "format": "uuid"}}
schemas["AlertRule"]["properties"]["recipients"] = {"type": "array", "items": ref("AlertRecipient")}
for k in ("AlertRuleInput", "AlertRuleChange"):
    schemas[k]["properties"]["channel_ids"] = {"type": "array", "minItems": 1, "items": {"type": "string", "format": "uuid"}}
    schemas[k]["properties"]["recipients"] = {"type": "array", "minItems": 1, "items": ref("AlertRecipientInput")}
schemas["AlertRuleInput"]["required"] += ["channel_ids", "recipients"]
schemas["AccessRequest"]["properties"]["decisions"] = {"type": "array", "items": ref("AccessDecision")}
schemas["AttemptDetail"] = {"allOf": [ref("Attempt"), {"type": "object", "properties": {"cost_lines": {"type": "array", "items": ref("CostLine")}}}]}
schemas["RequestDetail"] = {"allOf": [ref("Request"), {"type": "object", "properties": {
    "attempts": {"type": "array", "items": ref("AttemptDetail")}, "warnings": {"type": "array", "items": ref("Warning")},
    "has_saved_content": {"type": "boolean"}}}]}
schemas["Error"] = yaml.safe_load((HERE / "gateway.openapi.yaml").read_text())["components"]["schemas"]["Error"]
schemas["Error"] = json.loads(json.dumps(schemas["Error"]))
e = schemas["Error"]["properties"]["error"]
e["properties"].pop("gateway"); e["required"].remove("gateway")
e["properties"]["type"].pop("enum")
e["properties"]["request_id"] = {"type": "string", "format": "uuid"}
e["properties"]["fields"] = {"type": "object", "additionalProperties": {"type": "string"}, "description": "One message for each field that needs fixing."}


def obj(**props):
    """Small inline body. A trailing underscore marks an optional field."""
    kinds = {"s": {"type": "string"}, "b": {"type": "boolean"}, "u": {"type": "string", "format": "uuid"}, "i": {"type": "integer"},
             "o": {"type": "object"}, "l": {"type": "array", "items": {"type": "string"}}, "secret": {"type": "string", "writeOnly": True}}
    return {"type": "object", "additionalProperties": False, "required": [k for k in props if not k.endswith("_")],
            "properties": {k.rstrip("_"): kinds[v] if isinstance(v, str) else v for k, v in props.items()}}


reason = {"type": "string", "minLength": 1, "description": "Saved in the audit log."}
report = {"type": "object", "required": ["report", "as_of", "time_zone", "has_data", "totals", "series", "tables"], "properties": {
    "report": {"type": "string"}, "as_of": {"type": "string", "format": "date-time"}, "time_zone": {"type": "string"},
    "has_data": {"type": "boolean", "description": "False means no traffic, so pages show No data and not 0%."},
    "totals": {"type": "object"}, "series": {"type": "array", "items": {"type": "object"}}, "tables": {"type": "array", "items": {"type": "object"}}}}
schemas["Report"] = report

# ---- Operations ----------------------------------------------------------------------------------
paths, tags = {}, []
SHARED = "from until time_zone as_of scope project_id team_id user_id provider_id model_id outcome environment tag run_id".split()


def op(method, path, oid, summary, permission, body=None, reply=None, paged=False, step_up=False, filters=(), etag=False, status=None, notes=None, csv=False):
    params = [{"name": p, "in": "path", "required": True, "schema": {"type": "string"}} for p in
              [s[1:-1] for s in path.split("/") if s.startswith("{")]]
    params += [{"$ref": f"#/components/parameters/{f}"} if f in SHARED + ["limit", "cursor"] else
               {"name": f, "in": "query", "schema": {"type": "string"}} for f in list(filters) + (["limit", "cursor"] if paged else [])]
    if etag:
        params.append({"$ref": "#/components/parameters/IfMatch"})
    o = {"operationId": oid, "tags": [tags[-1]["name"]], "summary": summary, "x-permission": permission}
    text = " ".join(x for x in (notes, "Asks for the second factor again if the last check is more than 10 minutes old." if step_up else None) if x)
    if text:
        o["description"] = text
    if step_up:
        o["x-second-factor"] = True
    if permission in ("public", "refresh_cookie"):
        o["security"] = []
    if params:
        o["parameters"] = params
    if body:
        o["requestBody"] = {"required": True, "content": {"application/json": {"schema": ref(body) if isinstance(body, str) else body}}}
    code = str(status or (201 if method == "post" and isinstance(reply, str) else 200 if reply else 204))
    ok = {"description": "Done."}
    if reply:
        s = ref(reply) if isinstance(reply, str) else reply
        if paged:
            s = {"type": "object", "required": ["items", "next_cursor"], "properties": {"items": {"type": "array", "items": s}, "next_cursor": {"type": ["string", "null"]}}}
        ok["content"] = {"application/json": {"schema": s}}
        if csv:
            ok["content"]["text/csv"] = {"schema": {"type": "string"}}
            if paged:
                ok["headers"] = {"X-Next-Cursor": {"description": "Only on a CSV file that holds part of what was found: send it as cursor to get the next part.", "schema": {"type": "string"}}}
        if method == "get" and etag is False and not paged and path.endswith("}"):
            ok["headers"] = {"ETag": {"description": "Send it back in If-Match when changing the record.", "schema": {"type": "string"}}}
    o["responses"] = {code: ok, "default": {"$ref": "#/components/responses/Error"}}
    paths.setdefault(path, {})[method] = o


def group(name, text):
    tags.append({"name": name, "description": text})


def crud(path, one, many, name, read, write, ops="lcgud", filters=(), step_up=False):
    """l=list c=create g=get u=change d=remove"""
    key = path + "/{" + one + "_id}"
    label = one.replace("_", " ")
    camel = "".join(w.title() for w in one.split("_")); camels = "".join(w.title() for w in many.split("_"))
    a = "an" if label[0] in "aeiou" else "a"
    if "l" in ops: op("get", path, "list" + camels, f"List {many.replace('_', ' ')}", read, reply=name, paged=True, filters=filters)
    if "c" in ops: op("post", path, "create" + camel, f"Add {a} {label}", write, body=name + "Input", reply=name, step_up=step_up)
    if "g" in ops: op("get", key, "get" + camel, f"Show {a} {label}", read, reply=name)
    if "u" in ops: op("patch", key, "change" + camel, f"Change {a} {label}", write, body=name + "Change", reply=name, etag=True, step_up=step_up)
    if "d" in ops: op("delete", key, "remove" + camel, f"Remove {a} {label}", write, step_up=step_up)


O = "/organizations/{organization_id}"

group("Sign-in", "Microsoft company sign-in, or email and password. Replies never reveal whether an email address has an account.")
op("get", "/auth/microsoft/start", "startMicrosoftSignIn", "Go to Microsoft sign-in", "public", status=302, filters=["return_to"], notes="return_to accepts only addresses inside this website. Sets the cookie __Host-microsoft, which ties the sign-in to this browser for 10 minutes. Without Microsoft sign-in set up, goes to /sign-in#error=microsoft_not_set_up.")
op("get", "/auth/microsoft/callback", "finishMicrosoftSignIn", "Return from Microsoft sign-in", "public", status=302, filters=["code", "state", "error"], notes="Microsoft sends the browser here. The ID token is checked: signature, issuer, audience, nonce and times, and the tenant must be approved by an organization. People are known by tenant and object ID, never by email. Goes on to return_to, to /sign-in/second-step when a code from the person's app is still needed, or to /sign-in#error=<code> (tenant_not_approved, no_account, account_suspended, microsoft_refused, microsoft_cancelled, sign_in_expired). Also ends the trips of linkMicrosoft and createMicrosoftTenant.")
op("get", "/auth/methods", "listSignInMethods", "List the ways to sign in", "public", reply=obj(microsoft="b", email="b", region="s"), notes="The website shows the Microsoft button only when microsoft is true. email is sign-in with an email address and password, always there. region is this copy's region, such as uae, so the page can name it.")
op("post", "/auth/sign-up", "signUp", "Create an account with email and password", "public", body=obj(email="s", password="secret", display_name="s", invitation_token_="secret"), status=202)
op("post", "/auth/verify-email", "verifyEmail", "Confirm an email address", "public", body=obj(token="secret"))
op("post", "/auth/sign-in", "signIn", "Sign in with email and password", "public", body=obj(email="s", password="secret"), reply=obj(status={"type": "string", "enum": ["signed_in", "second_factor_needed"]}), notes="With an authenticator app, the answer is second_factor_needed and no session starts yet: finishSecondFactor follows within 5 minutes.")
op("post", "/auth/second-factor", "finishSecondFactor", "Enter the second factor", "public", body=obj(code="secret"), notes="Works only with the cookie __Host-second-step that signIn sets, for 5 minutes. A code from the app or a recovery code; each works once. Wrong codes are slowed down and locked like wrong passwords.")
op("post", "/auth/password/forgot", "forgotPassword", "Ask for a password reset email", "public", body=obj(email="s"), status=202)
op("post", "/auth/password/reset", "resetPassword", "Set a new password", "public", body=obj(token="secret", password="secret"), notes="Ends every session of this person. Also takes the link a new emergency account gets to choose its first password. 8 characters are enough with a second step, 15 without.")
op("post", "/auth/refresh", "refreshSession", "Renew the session", "refresh_cookie", notes="Sends the renewal cookie, __Secure-refresh, which the browser sends to this address only, and gives a new access cookie and a new renewal cookie. Each renewal token works once. A second use within 10 seconds, for example from another tab, is refused with 409 and changes nothing. A later second use ends the session, as does a session unused for 12 hours or older than 30 days.")
op("post", "/auth/sign-out", "signOut", "Sign out on this device", "signed_in")

group("First setup", "Creates the first platform owner of a new region from a link that works once, for one hour. Three steps: own account, second step, emergency account.")
op("post", "/setup/open", "openSetupLink", "Check a first-setup link", "public", body=obj(token="secret"), reply=obj(region="s", expires_at={"type": "string", "format": "date-time"}), status=200, notes="The token is sent in the body, so it never appears in an address or a log.")
op("post", "/setup/owner", "createFirstOwner", "Create the first platform owner", "public", body=obj(token="secret", display_name="s", email="s", password="secret"), status=201, notes="Uses up the link and signs the new owner in. The second step comes next, with addSecondFactor.")
op("post", "/setup/emergency-account", "createEmergencyAccount", "Add an emergency account", "region.manage", body=obj(display_name="s", email="s"), status=202, step_up=True, notes="Platform owners only. The other person gets a link, for 7 days, to choose a password, and then must add a second step. Setup is finished only after this step. Every sign-in of the account alerts all platform owners by email.")

group("My account", "What a signed-in person can do for themselves.")
op("get", "/me", "getMe", "Show my profile, organizations, roles and permissions", "signed_in", reply={"type": "object", "properties": {
    "user": ref("User"), "organizations": {"type": "array", "items": obj(id="u", name="s", permissions="l", project_permissions="o",
        roles={"type": "array", "description": "My roles here that have not run out.", "items": obj(role_code="s", project_id={"type": ["string", "null"], "format": "uuid"},
                                                                                                    expires_at={"type": ["string", "null"], "format": "date-time"})})}, "platform_owner": {"type": "boolean"},
    "has_second_step": {"type": "boolean"}, "second_step_needed": {"type": "boolean", "description": "The account must add an authenticator app before anything else."},
    "region_setup_finished": {"type": ["boolean", "null"], "description": "For platform owners only: whether the first setup is finished, with an owner's app and an emergency account. Null for everyone else."}},
    "required": ["user", "organizations", "platform_owner", "has_second_step", "second_step_needed", "region_setup_finished"]})
op("patch", "/me", "changeMe", "Change my name, language, time zone or release notes choice", "signed_in", body="UserChange", reply="User", notes="An empty language or time zone means the organization's.")
op("post", "/me/confirm", "confirmSecondFactor", "Repeat the second factor before a sensitive action", "signed_in", body=obj(code="secret"), notes="A code from the app or a recovery code. Operations marked x-second-factor then work for 10 minutes; before that they answer 403 confirm_it_is_you.")
op("post", "/me/password", "changePassword", "Change my password", "signed_in", body=obj(current_password="secret", new_password="secret"), step_up=True, notes="Ends every other session; this one stays. Wrong current passwords count like wrong sign-ins.")
op("get", "/me/sessions", "listMySessions", "List my devices", "signed_in", reply="Session", paged=True, notes="Open sessions only, newest first. current marks the device that asks.")
op("delete", "/me/sessions/{session_id}", "endMySession", "Sign out one device", "signed_in")
op("delete", "/me/sessions", "endAllMySessions", "Sign out all devices", "signed_in", notes="This device too.")
op("get", "/me/second-factors", "listMySecondFactors", "List my second factors", "signed_in", reply="SecondFactor", paged=True)
op("post", "/me/second-factors", "addSecondFactor", "Add an authenticator app", "signed_in", body="SecondFactorInput", reply=obj(id="u", setup_address="s", recovery_codes="l"), status=201, step_up=True, notes="Authenticator apps only; passkeys come later. The setup address and recovery codes are shown once. Ten recovery codes come with the first app only. The app works after confirmNewSecondFactor. Allowed while the account still needs its second step.")
op("post", "/me/second-factors/{factor_id}/confirm", "confirmNewSecondFactor", "Switch on a new authenticator app", "signed_in", body=obj(code="secret"), notes="The first code from the app. It also counts as confirming it is you.")
op("delete", "/me/second-factors/{factor_id}", "removeSecondFactor", "Remove a second factor", "signed_in", step_up=True, notes="The last one cannot be removed by someone who must have a second step (409 second_step_required), or while the password is shorter than 15 characters (409 password_too_short).")
op("post", "/me/microsoft-link", "linkMicrosoft", "Link my Microsoft account", "signed_in", reply=obj(address="s"), step_up=True, notes="Gives the Microsoft address to go to. Microsoft asks for the password again, then the browser comes back to /account, or to /account#error=<code> (already_linked, tenant_not_approved, microsoft_refused, microsoft_cancelled). A session that ended in the meantime goes to /sign-in#error=not_signed_in, and a return that is too late or from another browser to /sign-in#error=sign_in_expired. 409 microsoft_not_set_up when Microsoft sign-in is not set up.")
op("post", "/me/invitations/accept", "acceptInvitation", "Accept an invitation", "signed_in", body=obj(token="secret"), reply=obj(organization_id="u"), status=200,
   notes="Only for the invited address: confirmed for an email account, or for a Microsoft account from a tenant that the organization approved, at a domain that it proved. Otherwise 403 invitation_for_another_address. 400 link_not_valid when it ran out, was used or was withdrawn.")
op("get", "/me/notifications", "listMyNotifications", "List my notifications", "signed_in", reply="Notification", paged=True)
op("post", "/me/notifications/read", "markNotificationsRead", "Mark notifications as read", "signed_in", body=obj(ids="l"))

group("Organization", "Settings, company sign-in, people and roles.")
op("get", O, "getOrganization", "Show the organization", "organization.read", reply="Organization")
op("patch", O, "changeOrganization", "Change the organization", "organization.manage", body="OrganizationChange", reply="Organization", etag=True)
crud(O + "/domains", "domain", "domains", "Domain", "organization.read", "sign_in.manage", "lcud", step_up=True)
op("post", O + "/domains/{domain_id}/verify", "verifyDomain", "Check that we own a domain", "sign_in.manage", reply="Domain", status=200, notes="Looks up the TXT record in dns_record. 409 dns_record_not_found until it is published.")
op("post", O + "/microsoft-tenants", "createMicrosoftTenant", "Approve a Microsoft tenant", "sign_in.manage", body="MicrosoftTenantInput", reply=obj(address="s"), step_up=True, notes="Gives the Microsoft address to go to. The administrator signs in with Microsoft from the company's own tenant, and the tenant ID is taken from Microsoft's checked answer, never typed in, so nobody can approve another company's tenant. The browser then comes back to /organizations/{organization_id}/sign-in-settings, or to it with #error=<code> (tenant_taken, not_allowed, microsoft_refused, microsoft_cancelled). 409 microsoft_not_set_up when Microsoft sign-in is not set up.")
crud(O + "/microsoft-tenants", "microsoft_tenant", "microsoft_tenants", "MicrosoftTenant", "organization.read", "sign_in.manage", "lud", step_up=True)
op("get", O + "/microsoft-roles", "listMicrosoftRoles", "List links between Microsoft roles and ours", "organization.read", reply="MicrosoftRole", paged=True)
op("put", O + "/microsoft-roles", "replaceMicrosoftRoles", "Replace links between Microsoft roles and ours", "sign_in.manage", body={"type": "array", "maxItems": 500, "items": ref("MicrosoftRoleInput")}, step_up=True, notes="At each Microsoft sign-in, a person's roles from these links follow their Entra app roles: added, and removed once Entra no longer gives them. Roles given in this product are never removed this way.")
op("get", O + "/members", "listMembers", "List people, with last activity", "members.read", reply="Member", paged=True, filters=["search", "status", "inactive_days"])
op("get", O + "/member-names", "listMemberNames", "List names and addresses of active people", "members.read or projects.manage", paged=True, filters=["search"],
   reply=obj(user_id="u", display_name="s", contact_email="s"),
   notes="For choosing people, such as team members. A project admin may use it too: it shows no roles, projects or activity.")
op("get", O + "/members/{user_id}", "getMember", "Show a person", "members.read", reply="Member")
op("patch", O + "/members/{user_id}", "changeMember", "Approve, suspend or restore a person", "members.manage", body="MemberChange", reply="Member", etag=True, step_up=True, notes="status active approves a waiting person or restores a suspended one. Suspending ends their sessions and blocks their keys. 409 last_admin for the last organization admin.")
op("delete", O + "/members/{user_id}", "removeMember", "Remove a person", "members.manage", step_up=True, notes="Their roles here end, and the person keeps their own account. 409 last_admin for the last organization admin. They can be invited again.")
op("post", O + "/members/{user_id}/end-sessions", "endMemberSessions", "Sign a person out everywhere", "members.manage", notes="Affects every organization this person belongs to in the region.")
crud(O + "/role-assignments", "role_assignment", "role_assignments", "RoleAssignment", "members.read", "members.manage", "ld", step_up=True)
op("post", O + "/role-assignments", "createRoleAssignment", "Give a role", "members.manage", body="RoleAssignmentInput", reply="RoleAssignment", step_up=True, notes="Nobody gives a role with more rights than their own: 403 role_above_yours. The one exception is prompt_reader, which an organization admin may give to someone else, with a reason and an end date at most 30 days ahead. project_admin and developer need project_id. 409 last_admin when this would leave no organization admin.")
crud(O + "/invitations", "invitation", "invitations", "Invitation", "members.read", "members.manage", "ld")
op("post", O + "/invitations", "createInvitation", "Invite people", "members.manage",
   body=obj(emails={"type": "array", "minItems": 1, "maxItems": 100, "items": {"type": "string", "format": "email", "maxLength": 254}},
            role_code={"type": "string", "enum": [r for r in PERSON_ROLES if r != "prompt_reader"]},
            project_id_={"type": ["string", "null"], "format": "uuid"}, team_id_={"type": ["string", "null"], "format": "uuid"}),
   reply={"type": "object", "required": ["items"], "properties": {"items": {"type": "array", "items": ref("Invitation")}}}, status=201, step_up=True,
   notes="One invitation for each address, sent by email. An address given twice counts once. It works for 7 days, only for that address once confirmed. A new invitation for the same address replaces the open one. Nobody invites with a role above their own: 403 role_above_yours.")

group("Projects", "Projects, teams, applications and access.")
crud(O + "/projects", "project", "projects", "Project", "projects.read", "projects.manage", "lcgu")
op("get", O + "/projects/{project_id}/models", "listProjectModels", "List models a project may use", "projects.read", reply="ProjectModel", paged=True)
op("post", O + "/projects/{project_id}/models", "allowProjectModel", "Allow a model in a project", "models.manage", body="ProjectModelInput", reply="ProjectModel")
op("delete", O + "/projects/{project_id}/models/{model_id}", "removeProjectModel", "Remove a model from a project", "models.manage")
op("get", O + "/projects/{project_id}/routes", "listProjectRoutes", "List routes a project may call", "projects.read", reply="ProjectRoute", paged=True)
op("post", O + "/projects/{project_id}/routes", "allowProjectRoute", "Allow a route in a project", "projects.manage", body="ProjectRouteInput", reply="ProjectRoute")
op("delete", O + "/projects/{project_id}/routes/{route_id}", "removeProjectRoute", "Remove a route from a project", "projects.manage")
crud(O + "/teams", "team", "teams", "Team", "projects.read", "projects.manage", "lcgud", filters=["project_id"])
op("put", O + "/teams/{team_id}/members", "replaceTeamMembers", "Set the people in a team", "projects.manage", body={"type": "array", "items": ref("TeamMemberInput")})
op("get", O + "/teams/{team_id}/members", "listTeamMembers", "List the people in a team", "projects.read", reply="TeamMember", paged=True)
crud(O + "/service-accounts", "service_account", "service_accounts", "ServiceAccount", "projects.read", "service_accounts.manage", "lcgud", filters=["project_id"])
crud(O + "/service-accounts/{service_account_id}/workload-identities", "workload_identity", "workload_identities", "WorkloadIdentity", "projects.read", "service_accounts.manage", "lcd", step_up=True)
# What the operations of projects, teams and service accounts promise. Project roles count only in their project.
PROJECT_SCOPE = "Project admins and developers see only the projects their role is for. Anything of another project answers 404, and a project_id of another project 422, as for one that does not exist."
op("get", O + "/projects", "listProjects", "List projects", "projects.read", reply="Project", paged=True, notes=PROJECT_SCOPE)
op("post", O + "/projects", "createProject", "Add a project", "projects.manage", body="ProjectInput", reply="Project",
   notes="For the whole organization: a project role is not enough. owner_id is an active person of this organization, and gets no role from it. Saving prompts starts off. route_ids are routes of this organization. 409 name_taken.")
op("patch", O + "/projects/{project_id}", "changeProject", "Change a project", "projects.manage", body="ProjectChange", reply="Project", etag=True,
   notes="status archived keeps everything and lets no new team or service account in. Routes change with allowProjectRoute and removeProjectRoute. " + PROJECT_SCOPE)
op("patch", O + "/teams/{team_id}", "changeTeam", "Change a team", "projects.manage", body="TeamChange", reply="Team", etag=True,
   notes="project_id moves the team, only while no usage, key, budget, limit or invitation names it: 409 team_has_usage. " + PROJECT_SCOPE)
op("delete", O + "/teams/{team_id}", "removeTeam", "Remove a team", "projects.manage", notes="Archives the team and takes its people out. Its old usage stays with it.")
op("put", O + "/teams/{team_id}/members", "replaceTeamMembers", "Set the people in a team", "projects.manage",
   body={"type": "array", "maxItems": 1000, "items": ref("TeamMemberInput")},
   notes="Each person once, an active or waiting person of this organization: 422 otherwise. A lead also sees each member's usage. An archived team takes nobody: 409 team_archived.")
op("post", O + "/service-accounts", "createServiceAccount", "Add a service account", "service_accounts.manage", body="ServiceAccountInput", reply="ServiceAccount",
   notes="A service account is no person: it never signs in to the website. owner_id is an active person of this organization. 409 name_taken, or project_archived. " + PROJECT_SCOPE)
op("patch", O + "/service-accounts/{service_account_id}", "changeServiceAccount", "Change a service account", "service_accounts.manage", body="ServiceAccountChange", reply="ServiceAccount", etag=True,
   notes="status removed is the same as removeServiceAccount. Its old usage stays with the project that used it.")
op("delete", O + "/service-accounts/{service_account_id}", "removeServiceAccount", "Remove a service account", "service_accounts.manage",
   notes="Ends its workload identities at once. Afterwards it answers 404, and its name stays used in the project.")
op("post", O + "/service-accounts/{service_account_id}/workload-identities", "createWorkloadIdentity", "Add a workload identity", "service_accounts.manage", body="WorkloadIdentityInput", reply="WorkloadIdentity", step_up=True,
   notes="Lets an application sign in with a short-lived token from its own cloud, from step 1.18. issuer is written as https://, without a port, at a public name in the region file's token_issuer_hosts: 422 otherwise. The audience is always the organization's own, <PUBLIC_URL>/organizations/<organization_id>, so a token for one organization never works for another: the application asks its cloud for a token with it. 409 workload_registered when this organization has the same issuer and subject already.")
op("delete", O + "/service-accounts/{service_account_id}/workload-identities/{workload_identity_id}", "removeWorkloadIdentity", "Remove a workload identity", "service_accounts.manage", step_up=True,
   notes="Ends it at once. It stays in the list with revoked_at.")
crud(O + "/access-requests", "access_request", "access_requests", "AccessRequest", "access_requests.read", "access_requests.create", "lcg", filters=["status", "project_id"])
op("post", O + "/access-requests/{access_request_id}/decisions", "decideAccessRequest", "Approve or reject a request", "access_requests.decide", body="AccessDecisionInput", reply="AccessRequest", notes="An approval takes effect at once. Nobody can decide their own request.")
op("post", O + "/access-requests/{access_request_id}/withdraw", "withdrawAccessRequest", "Withdraw my request", "access_requests.create")
op("get", O + "/access-requests/{access_request_id}/comments", "listComments", "List comments on a request", "access_requests.read", reply="Comment", paged=True)
op("post", O + "/access-requests/{access_request_id}/comments", "addComment", "Comment on a request", "access_requests.read", body="CommentInput", reply="Comment")
crud(O + "/access-reviews", "access_review", "access_reviews", "AccessReview", "access_reviews.manage", "access_reviews.manage", "lcg")
op("get", O + "/access-reviews/{access_review_id}/items", "listReviewItems", "List access to review, person by person", "access_reviews.manage", reply="AccessReviewItem", paged=True, filters=["user_id", "decided"], notes="Sorted by person. People still undecided on the due date are suspended.")
op("post", O + "/access-reviews/{access_review_id}/decisions", "decideReviewItems", "Keep or remove access", "access_reviews.manage", body={"type": "array", "minItems": 1, "items": obj(subject_kind="s", subject_id="u", decision={"type": "string", "enum": ["keep", "remove"]})}, notes="Nobody decides about their own access. Each item can be decided only by the review's reviewer, or by the other reviewer named for it.")
op("post", O + "/access-reviews/{access_review_id}/reviewer", "assignOtherReviewer", "Let another administrator decide one item", "access_reviews.manage", body=obj(subject_kind="s", subject_id="u", reviewer_id="u"), reply="AccessReviewItem", status=200, notes="Used when the reviewer is the person being reviewed. The other reviewer is told.")

group("Providers and models", "Provider accounts, secrets, models and prices.")
op("get", O + "/providers", "listProviderChoices", "List the providers an account can be for", "providers.read", reply="Provider", paged=True)
crud(O + "/subscriptions", "subscription", "subscriptions", "Subscription", "providers.read", "providers.manage", "lcud")
crud(O + "/accounts", "account", "accounts", "Account", "providers.read", "providers.manage", "lcgud", filters=["subscription_id"], step_up=True)
paths[O + "/accounts"]["post"]["description"] = (
    "Saves the account, and its secret straight in the vault. One small call first: an account that does not answer, or whose address "
    "the region does not list, is saved but switched off. An address inside a private network is refused unless is_self_hosted, and the "
    "cloud machine's own key service always is. In this release accounts connect to the test model, OpenAI, servers of our own, "
    "Anthropic and Microsoft Foundry with a key; Amazon Bedrock and SageMaker come later and are refused with 422 not_ready_yet. " + paths[O + "/accounts"]["post"]["description"])
paths[O + "/accounts/{account_id}"]["patch"]["description"] = (
    "Switching an account on is refused with 409 not_allowed_here while the region does not list its address, and with 409 no_secret "
    "while it needs one and has none. A new address switches the account off until it is tested again. "
    + paths[O + "/accounts/{account_id}"]["patch"]["description"])
paths[O + "/accounts/{account_id}"]["delete"]["description"] = (
    "Refused with 409 in_use while models are connected through it. Its secrets are switched off in the vault. "
    + paths[O + "/accounts/{account_id}"]["delete"]["description"])
paths[O + "/subscriptions/{subscription_id}"]["delete"] = {**paths[O + "/subscriptions/{subscription_id}"]["delete"],
    "description": "Refused with 409 in_use while it has accounts."}
op("post", O + "/accounts/{account_id}/test", "testAccount", "Test the connection", "providers.manage", reply=obj(is_working="b", message="s"), status=200,
   notes="One small call with the current secret, through the region check. An account that fails the region check is switched off.")
found_model = obj(name="s", state={"type": "string", "enum": ["new", "not_allowed", "not_yet", "ready", "in_use", "missing"]},
                  model_id={"type": ["string", "null"], "format": "uuid"}, kind={"type": ["string", "null"]}, deployment_id={"type": ["string", "null"], "format": "uuid"})
op("post", O + "/accounts/{account_id}/discover", "discoverModels", "Look for models in an account", "providers.manage", status=200,
   reply=obj(items={"type": "array", "items": found_model}),
   notes="Asks the account which models it offers now and compares them with the catalog. new: not in the catalog, so the platform owner adds it first. "
         "not_allowed: in the catalog, but not chosen for this organization. not_yet: a kind that comes in a later release. ready: can be connected. "
         "in_use: connected. missing: connected, but the account no longer offers it. Nothing is saved. 409 account_off, not_allowed_here or provider_refused.")
op("get", O + "/accounts/{account_id}/credentials", "listCredentials", "List secret versions, never the secrets", "providers.read", reply="Credential", paged=True)
op("post", O + "/accounts/{account_id}/credentials", "saveCredential", "Save or rotate a secret", "credentials.manage", body=obj(secret="secret", rotate_by_={"type": "string", "format": "date"}), reply="Credential", step_up=True,
   notes="The change of a secret in three moves. 1: the new secret is tested with one small call, and refused with 422 secret_not_working if it does not work. "
         "2: it goes straight to the vault and becomes the active one; the old one becomes previous, so calls already running keep it. "
         "3: ten minutes later the old one is switched off in the vault and becomes revoked. The secret is never returned: only its last four characters. "
         "rotate_by is when to change it again, at most 90 days ahead; the list shows the account as due from then.")
op("post", O + "/accounts/{account_id}/credentials/{credential_id}/restore", "restoreCredential", "Return to an earlier secret", "credentials.manage", body=obj(reason=reason), reply="Credential", status=200, step_up=True,
   notes="Needs a second person: refused with 403 second_person_needed for the person who saved that secret. It is tested first, as a new one is, "
         "and then becomes the active one again; the one it replaces becomes previous.")
crud(O + "/deployments", "deployment", "deployments", "Deployment", "models.read", "models.manage", "lcgud", filters=["account_id", "status"])
op("get", O + "/deployments/{deployment_id}/ability-tests", "listAbilityTests", "Show what a model could do when tested", "models.read", reply="AbilityTest", paged=True)
op("post", O + "/deployments/{deployment_id}/ability-tests", "testAbilities", "Test what a model can do", "models.manage", status=200, reply=obj(items={"type": "array", "items": ref("AbilityTest")}),
   notes="Runs one short call for each ability: chat, streaming, tools, images, documents, fixed answer format and thinking levels, or one embedding. "
         "An ability works only when the answer shows the model used it. They are recorded as test calls, not as usage. "
         "An answer that the model no longer exists marks it retired at once, and the account's owner is told by email. "
         "A model that speaks only Anthropic's format is not tested yet: 409 not_ready_yet.")
op("get", O + "/locations", "listApprovedLocations", "List the places models may answer from", "models.read", reply=obj(items={"type": "array", "items": ref("Location")}, next_cursor={"type": ["string", "null"]}),
   notes="The places the platform owner approved for the region. A connected model names one of them.")
op("get", O + "/allowed-models", "listAllowedModels", "List models the organization may use", "models.read", reply="OrganizationModel", paged=True, notes="Set by the platform owner. Deployments and projects stay inside this list.")
op("get", "/models", "listCatalogModels", "List the model catalog", "signed_in", reply="Model", paged=True, filters=["search", "kind", "lifecycle"])
op("get", "/models/{model_id}", "getCatalogModel", "Show a model and its abilities", "signed_in", reply="Model")
op("get", O + "/prices", "listPrices", "List prices, including contract prices", "prices.read", reply="Price", paged=True, filters=["model_id", "status", "on_date"], csv=True,
   notes="Public prices of the region and this organization's contract prices. As text/csv: one row for each line of every price found, with provider and model by name, so the file can be imported elsewhere.")
op("post", O + "/prices/import", "importPrices", "Propose prices from a file", "prices.manage", reply=obj(items={"type": "array", "items": ref("Price")}), status=201,
   notes="A text/csv file of up to 1 MB and 2,000 lines, with the columns of the exported file; provider, model, unit, usd_per_million and source are needed. One proposal for each model, tier, kind, start and source. Nothing is saved unless every line is right: 422 names the line. Only proposes: a second person still approves each price.")
paths[O + "/prices/import"]["post"]["requestBody"] = {"required": True, "content": {"text/csv": {"schema": {"type": "string"}}}}
op("post", O + "/prices", "proposeContractPrice", "Propose a contract price", "prices.manage", body="PriceInput", reply="Price")
op("post", O + "/prices/{price_id}/approve", "approveContractPrice", "Approve a contract price", "prices.manage", reply="Price", status=200, step_up=True, notes="Refused for the person who proposed it.")
op("post", O + "/prices/{price_id}/decline", "declineContractPrice", "Decline a proposed contract price", "prices.manage", body=obj(reason=reason), reply="Price", status=200,
   notes="The person who proposed it may also take it back. 409 not_proposed for a price that is no longer proposed.")
op("post", O + "/cost-estimate", "estimateCost", "Calculate a cost", "prices.read", body="EstimateInput", reply="CostEstimate", status=200,
   notes="The price in force at the moment given, or now: the organization's contract price first, then the public price. 409 no_price without one. Exact US dollars with ten decimals; display_total is only for showing, in the organization's currency.")

group("Traffic control", "Routes, keys, limits, budgets and emergency stops. A change reaches every Gateway copy within 10 seconds.")
crud(O + "/routes", "route", "routes", "Route", "routes.read", "routes.manage", "lcgud", filters=["project_id"])
op("get", O + "/api-keys", "listApiKeys", "List API keys, never the keys themselves", "keys.read or keys.manage_own", reply="ApiKey", paged=True, filters=["project_id", "team_id", "user_id", "expires_before"])
op("post", O + "/api-keys", "createApiKey", "Create an API key", "keys.manage or keys.manage_own", body="ApiKeyInput", reply={"type": "object", "required": ["key", "record"], "properties": {"key": {"type": "string", "description": "Shown once and never again."}, "record": ref("ApiKey")}}, status=201, step_up=True, notes="Without service_account_id, the key belongs to the person who creates it.")
op("post", O + "/api-keys/{api_key_id}/rotate", "rotateApiKey", "Replace a key, with a short overlap", "keys.manage or keys.manage_own", body=obj(overlap_hours="i"), reply={"type": "object", "required": ["key", "record"], "properties": {"key": {"type": "string"}, "record": ref("ApiKey")}}, status=201, step_up=True)
op("delete", O + "/api-keys/{api_key_id}", "revokeApiKey", "Revoke a key", "keys.manage or keys.manage_own")
crud(O + "/limits", "limit", "limits", "Limit", "limits.read", "limits.manage", "lcud", filters=["project_id"])
crud(O + "/budgets", "budget", "budgets", "Budget", "budgets.read", "budgets.manage", "lcgud", filters=["project_id", "team_id"])
op("get", O + "/budgets/{budget_id}/periods", "listBudgetPeriods", "Show spending in each period", "budgets.read", reply="BudgetPeriod", paged=True)
op("get", O + "/emergency-stops", "listStops", "List emergency stops", "stops.read", reply="EmergencyStop", paged=True, filters=["active"])
op("post", O + "/emergency-stops/preview", "previewStop", "Show who a stop would affect", "stops.manage", body="EmergencyStopInput", reply=obj(projects="l", api_keys="i", requests_last_hour="i"), status=200)
op("post", O + "/emergency-stops", "startStop", "Stop a model, key, person, project or provider", "stops.manage", body="EmergencyStopInput", reply="EmergencyStop", notes="Needs no second factor, because speed matters more here.")
op("post", O + "/emergency-stops/{stop_id}/lift", "liftStop", "Lift a stop", "stops.manage", body=obj(reason=reason), reply="EmergencyStop", status=200, step_up=True, notes="A security stop must be lifted by a second person.")

group("Usage and cost", "Every page uses the same filters. scope is checked on the server, so changing a link never shows more.")
op("get", O + "/reports/{report}", "getReport", "Show one dashboard", "usage.read or cost.read", reply="Report", filters=SHARED, status=200, csv=True, notes="report is one of overview, errors, latency, fallback, cost, projects, tag-coverage or live-health. People with cost.read alone receive cost figures only.")
op("get", O + "/requests", "listRequests", "Search requests", "usage.read", reply="Request", paged=True, filters=SHARED + ["error_type", "minimum_cost_usd"], csv=True)
op("get", O + "/requests/{request_id}", "getRequest", "Show a request with every attempt", "usage.read", reply="RequestDetail")
op("post", O + "/requests/{request_id}/content", "readContent", "Read a saved prompt and reply", "prompts.read", body=obj(reason=reason), reply=obj(input="o", output="o", capture="s", expires_at="s"), status=200, step_up=True, notes="Uses POST because every view needs a reason and is logged.")
op("get", O + "/runs/{run_id}", "getRun", "Show every request of a run", "usage.read", reply="Request", paged=True)
op("get", O + "/hosting-costs", "listHostingCosts", "List what self-hosted models cost, busy or idle", "cost.read", reply="HostingCost", paged=True, filters=["from", "until", "deployment_id"], csv=True)
op("post", O + "/hosting-costs", "addHostingCost", "Enter a hosting cost by hand", "prices.manage", body="HostingCostInput", reply="HostingCost")
op("get", O + "/tags", "listTags", "List tag names", "usage.read or cost.read", reply="Tag", paged=True, filters=["kind", "status"])
op("post", O + "/tags", "createTag", "Add a tag name", "projects.manage", body={"allOf": [ref("TagInput"), obj(kind="s")]}, reply="Tag")
op("patch", O + "/tags/{tag_id}", "changeTag", "Approve, block, rename or merge a tag", "projects.manage", body="TagChange", reply="Tag", etag=True)
crud(O + "/tag-rules", "tag_rule", "tag_rules", "TagRule", "usage.read or cost.read", "projects.manage", "lcud", filters=["kind", "project_id"])
op("post", O + "/tag-rules/preview", "previewTagRule", "Show which keys a tag rule would refuse", "projects.manage", body="TagRuleInput", status=200, reply=obj(
    requests_per_day="i", api_keys={"type": "array", "items": obj(api_key_id="u", name="s", requests_per_day="i", spending_usd="s")}), notes="Based on the last 30 days. Nothing is changed.")
op("post", O + "/tag-rules/remind", "remindTagOwners", "Remind the owners of keys that send calls without a tag", "projects.manage", body=obj(kind="s"), reply=obj(owners_told="i"), status=200)
# allOf with closed objects would refuse every body, so the tag body is written out in full.
paths[O + "/tags"]["post"]["requestBody"]["content"]["application/json"]["schema"] = {
    "type": "object", "additionalProperties": False, "required": ["kind", "name"], "properties": {
        "kind": schemas["Tag"]["properties"]["kind"], "name": {"type": "string"}, "parent_id": {"type": ["string", "null"], "format": "uuid"}}}

group("Playground", "Test models in the browser. Control passes calls to the Gateway, so keys never reach the browser.")
crud(O + "/playground/conversations", "conversation", "conversations", "Conversation", "playground.use", "playground.use", "lcgud")
op("get", O + "/playground/conversations/{conversation_id}/messages", "listMessages", "List messages", "playground.use", reply=obj(position="i", author="s", model_name_={"type": ["string", "null"]}, content="o", request_id="u"), paged=True)
op("post", O + "/playground/conversations/{conversation_id}/messages", "sendMessage", "Send a message to one or two models and stream the replies", "playground.use",
   body=obj(content="o", models={"type": "array", "minItems": 1, "maxItems": 2, "items": {"type": "string"}, "description": "Route or model names. Two models answer side by side."}, settings_="o"),
   status=200, notes="Replies with a stream of events in the Gateway's Responses format. With two models, each event names the model it belongs to. The conversation's team pays.")
op("post", O + "/playground/embeddings", "tryEmbeddings", "Try an embedding model", "playground.use", body=obj(model="s", input="l"), reply=obj(result="o"), status=200)

group("Operations", "Health, alerts, settings history and the audit log.")
op("get", "/stand-ins", "listStandIns", "Show which built-in stand-ins this copy uses", "signed_in",
   reply=obj(stand_ins={"type": "array", "items": {"type": "string", "enum": ["test_model", "local_mailbox", "local_secret_store"]}}),
   notes="Names only, never an address or a secret. Only for administrators: platform owners, and people who manage an active organization. Others get 403.")
op("get", O + "/health", "getHealth", "Show the health of each deployment", "usage.read", reply="HealthCheck", paged=True)
crud(O + "/notification-channels", "channel", "channels", "Channel", "alerts.read", "alerts.manage", "lud")
op("post", O + "/notification-channels", "createChannel", "Add a notification channel", "alerts.manage", body=obj(kind="s", name="s", address_="secret"), reply="Channel", notes="A webhook address is saved in the vault and never returned.")
op("post", O + "/notification-channels/{channel_id}/test", "testChannel", "Send a test notification", "alerts.manage")
crud(O + "/alert-rules", "alert_rule", "alert_rules", "AlertRule", "alerts.read", "alerts.manage", "lcgud")
op("post", O + "/alert-rules/preview", "previewAlertRule", "Show how often a rule would have alerted", "alerts.read", body="AlertRuleInput", status=200, reply=obj(
    alerts_last_30_days="i", first_alerts={"type": "array", "items": obj(opened_at={"type": "string", "format": "date-time"}, value="s")}), notes="Based on the last 30 days. Nothing is saved or sent.")
op("get", O + "/alerts", "listAlerts", "List alerts", "alerts.read", reply="Alert", paged=True, filters=["severity", "open"])
op("post", O + "/alerts/{alert_id}/acknowledge", "acknowledgeAlert", "Take responsibility for an alert", "alerts.manage", reply="Alert", status=200)
op("get", O + "/settings-releases", "listReleases", "List published settings", "settings.read", reply="SettingsRelease", paged=True)
op("post", O + "/settings-releases", "createRelease", "Back up the settings now", "settings.restore", body=obj(reason=reason), reply="SettingsRelease", notes="Saved as a manual backup. Secrets are never inside.")
op("get", O + "/settings-releases/{version}", "getRelease", "Show one settings version and its changes", "settings.read", reply="SettingsRelease")
op("get", O + "/settings-releases/{version}/compare", "compareReleases", "Compare two settings versions", "settings.read", filters=["with_version"], status=200, reply=obj(
    changes={"type": "array", "items": obj(area="s", change={"type": "string", "enum": ["added", "removed", "changed"]}, before_={"type": ["object", "null"]}, after_={"type": ["object", "null"]})}),
   notes="Shows what going back would change. Keys, people and usage records are not part of a version.")
op("post", O + "/settings-releases/{version}/restore", "askRestore", "Ask to return to an earlier version", "settings.restore", body=obj(reason=reason), reply="SettingsRelease", step_up=True)
op("post", O + "/settings-releases/{version}/approve", "approveRestore", "Approve a restore", "settings.restore", reply="SettingsRelease", status=200, step_up=True, notes="Refused for the person who asked.")
op("post", O + "/settings-check", "checkSettings", "Find missing or broken settings", "settings.read", reply=obj(problems={"type": "array", "items": obj(area="s", message="s")}), status=200)
op("get", O + "/gateway-instances", "listInstances", "Show which settings each Gateway copy uses", "settings.read", reply="GatewayInstance", paged=True)
op("get", O + "/audit-events", "listAuditEvents", "Search the audit log", "audit.read", reply="AuditEvent", paged=True, filters=["from", "until", "actor_id", "action", "resource_kind", "succeeded", "include_reads"], csv=True,
   notes="Newest first. Changes only, unless include_reads is true: reads, checks, exports and refused tries are kept too. succeeded false finds what failed or was refused. Values whose name says they hold a secret show as [removed]. With Accept: text/csv, the entries found as a file, up to 10000 at a time: when there are more, X-Next-Cursor gives the next part; a cell that a spreadsheet would run as a formula starts with '. Each export is written down as a read.")
op("post", O + "/audit-events/verify", "verifyAudit", "Check that the audit log is intact", "audit.read",
   reply=obj(is_intact="b", first_broken_position={"type": ["integer", "null"]}, entries="i", last_copied_at={"type": ["string", "null"], "format": "date-time"}, copies_late="b", damaged_copies="i"), status=200,
   notes="Checks that no entry was changed or removed, and that every newest fingerprint copied to the separate place, every hour, is still there unchanged: so an end cut off is found too. first_broken_position is the first entry that is wrong or missing. Control works out every fingerprint itself, without trusting code inside the database. last_copied_at is null until the first copy; copies_late is true when entries older than two copy intervals are not covered by a copy yet. damaged_copies counts lines of the copies that cannot be read, such as one cut off by a crash. The check is written down as a read.")

group("Region", "For platform owners only. Applies to this region and no other.")
op("get", "/region/organizations", "listOrganizations", "List organizations", "region.manage", reply="Organization", paged=True)
op("post", "/region/organizations", "createOrganization", "Create an organization", "region.manage", body=obj(
    name={"type": "string", "minLength": 1, "maxLength": 120},
    slug={"type": "string", "pattern": "^[a-z0-9](-?[a-z0-9])*$", "maxLength": 60, "description": "Short name in addresses. Unique in the region."},
    first_admin_email={"type": "string", "format": "email", "maxLength": 254},
    monthly_budget_usd_={"type": "string", "pattern": "^[0-9]+(\\.[0-9]{1,2})?$", "description": "Decimal text. Becomes the organization's monthly budget."},
    model_ids_={"type": "array", "items": {"type": "string", "format": "uuid"}, "description": "Models it may use."}),
   reply="Organization", step_up=True, notes="The organization, its budget, its models and the invitation of its first administrator are saved together. The invitation works only for that address, for 7 days. 409 setup_not_finished until the region has an owner with a second step and an emergency account. 409 slug_taken.")
op("get", "/region/organization-totals", "listOrganizationTotals", "Show requests and cost of each organization", "region.manage", filters=["from", "until"], status=200,
   reply={"type": "array", "items": obj(organization_id="u", people="i", requests="i", requests_without_price="i", cost_usd={"type": "string", "description": "Decimal text."},
                                                 monthly_budget_usd={"type": ["string", "null"], "description": "Decimal text. The organization's own monthly budget, if it has one."})},
   notes="Totals only. Single requests, prompts and replies stay hidden.")
op("get", "/region/organizations/{organization_id}/models", "listOrganizationModels", "List models an organization may use", "region.manage", reply="OrganizationModel", paged=True)
op("put", "/region/organizations/{organization_id}/models", "replaceOrganizationModels", "Set the models an organization may use", "region.manage", body={"type": "array", "items": {"type": "string", "format": "uuid"}}, step_up=True, notes="Refused while a removed model is still connected or given to a project.")
op("get", "/region/emergency-accounts", "listEmergencyAccounts", "Show the emergency accounts", "region.manage", status=200,
   reply={"type": "array", "items": obj(user_id="u", display_name="s", last_used_at={"type": ["string", "null"], "format": "date-time"}, has_second_factor="b")},
   notes="Name, last use and second step only.")
op("post", "/region/organizations/{organization_id}/suspend", "suspendOrganization", "Suspend an organization", "region.manage", body=obj(reason=reason), reply="Organization", status=200, step_up=True, notes="At once, its people can no longer open it, and nobody signs in with Microsoft through its tenants. Their own accounts stay.")
op("post", "/region/organizations/{organization_id}/restore", "restoreOrganization", "Bring back a suspended organization", "region.manage", body=obj(reason=reason), reply="Organization", status=200, step_up=True, notes="Its people get back the access they had. 409 not_suspended for an organization that is not suspended.")
crud("/region/locations", "location", "locations", "Location", "region.manage", "region.manage", "lcd", step_up=True)
paths["/region/locations"]["post"]["description"] = ("Only a code from the region file, which gives its description and source. 422 location_not_in_region_file otherwise. "
                                                     + paths["/region/locations"]["post"]["description"])
crud("/region/providers", "provider", "providers", "Provider", "region.manage", "region.manage", "lcu")
op("post", "/region/models", "addCatalogModel", "Add a model to the catalog", "region.manage", body="ModelInput", reply="Model")
op("patch", "/region/models/{model_id}", "changeCatalogModel", "Change a catalog model", "region.manage", body="ModelChange", reply="Model", etag=True)
op("post", "/region/models/{model_id}/capabilities", "setCapabilities", "Record what a model can do from a date", "region.manage", body="CapabilitiesInput", reply="Capabilities")
op("get", "/region/exchange-rates", "listExchangeRates", "List exchange rates", "region.manage", reply="ExchangeRate", paged=True, filters=["currency"])
op("post", "/region/exchange-rates", "addExchangeRate", "Add an exchange rate", "region.manage", body="ExchangeRateInput", reply="ExchangeRate")
op("post", "/region/prices", "proposePublicPrice", "Propose a public price", "region.manage", body="PriceInput", reply="Price")
op("post", "/region/prices/{price_id}/approve", "approvePublicPrice", "Approve a public price", "region.manage", reply="Price", status=200, step_up=True, notes="Refused for the person who proposed it.")
op("post", "/region/prices/{price_id}/decline", "declinePublicPrice", "Decline a proposed public price", "region.manage", body=obj(reason=reason), reply="Price", status=200)
op("get", "/region/jobs", "listJobs", "Show background jobs", "region.manage", reply="JobRun", paged=True, filters=["job_name", "status"])

P = lambda n, t, d, **k: {"name": n, "in": "query", "description": d, "schema": {"type": t, **k}}
parameters = {
    "from": P("from", "string", "Start of the period, included.", format="date-time"), "until": P("until", "string", "End of the period, not included.", format="date-time"),
    "time_zone": P("time_zone", "string", "Used to group days. Defaults to the person's own."), "as_of": P("as_of", "string", "Freezes the totals while a person moves between pages.", format="date-time"),
    "scope": P("scope", "string", "My own usage, my team's, or all that my role allows. A team member sees team totals; a team lead also sees each member.", enum=["mine", "team", "all"], default="mine"),
    "project_id": P("project_id", "string", "", format="uuid"), "team_id": P("team_id", "string", "", format="uuid"), "user_id": P("user_id", "string", "", format="uuid"), "provider_id": P("provider_id", "string", "", format="uuid"),
    "model_id": P("model_id", "string", "", format="uuid"), "outcome": P("outcome", "string", "", enum=["success", "partial", "failed", "blocked", "cancelled"]),
    "environment": P("environment", "string", ""), "tag": {"name": "tag", "in": "query", "description": "kind:name, and can be repeated.", "schema": {"type": "array", "items": {"type": "string"}}},
    "run_id": P("run_id", "string", ""), "limit": P("limit", "integer", "", minimum=1, maximum=200, default=50), "cursor": P("cursor", "string", "next_cursor from the page before."),
    "IfMatch": {"name": "If-Match", "in": "header", "required": True, "description": "The ETag that was read. Refused with 412 if someone else changed the record.", "schema": {"type": "string"}},
}
for p in parameters.values():
    if not p.get("description"): p.pop("description", None)
spec = {
    "openapi": "3.1.0",
    "info": {"title": "Control API", "version": "1.0.0-draft", "summary": "The API behind the admin website.",
             "description": "Built from the database design by tools/build_control_api.py. x-permission names the permission each call needs, and x-second-factor marks calls that ask for the second factor again."},
    "servers": [{"url": "https://{region}.{domain}/api/v1", "variables": {"region": {"default": "uae", "enum": ["uae", "eu", "india", "us"]}, "domain": {"default": "example.com"}}}],
    "security": [{"session": []}], "tags": tags, "paths": paths,
    "components": {"securitySchemes": {"session": {"type": "apiKey", "in": "cookie", "name": "__Host-session", "description": "Short-lived, HttpOnly, Secure, SameSite=Lax. Every change (POST, PUT, PATCH, DELETE) must also send this website's own address as its Origin, or it is refused with 403 wrong_origin. Someone who must have a second step but has none yet gets 403 second_step_setup_needed everywhere except getMe, their devices, their second steps and signOut."}},
                   "parameters": parameters, "schemas": schemas,
                   "responses": {"Error": {"description": "Like the Gateway's errors: message, type, param and code, with the request ID and a message for each field that needs fixing.", "content": {"application/json": {"schema": ref("Error")}}}}},
}
for old, new in (("domain_id", "domain"), ("location_id", "code")):   # these records are named, not numbered
    for path in [p for p in paths if "{%s}" % old in p]:
        ops = paths.pop(path)
        for o in ops.values():
            for q in o["parameters"]:
                if q.get("name") == old: q["name"] = new
        paths[path.replace("{%s}" % old, "{%s}" % new)] = ops
text = json.dumps(spec)
for name in [n for n in schemas if f"schemas/{n}\"" not in text]:
    del schemas[name]


class Plain(yaml.SafeDumper):
    ignore_aliases = lambda self, data: True


# What each operation needs, for Control's one permission check. Control's image has no API file, so it reads this.
needs = {o["operationId"]: {"permission": o["x-permission"], "second_factor": o.get("x-second-factor", False)}
         for methods in paths.values() for o in methods.values()}
(HERE.parent / "services/control/src/llm_control/data/operations.json").write_text(json.dumps(dict(sorted(needs.items())), indent=1) + "\n", newline="\n")
(HERE / "control.openapi.yaml").write_text(yaml.dump(spec, Dumper=Plain, sort_keys=False, allow_unicode=True, width=120), newline="\n")

# ---- The record the Gateway puts on the queue for the Worker ----------------------------------------


def record(table, leave_out):
    cols = [c for c in COLUMNS[table] if c["name"] not in leave_out]
    return {"type": "object", "additionalProperties": False, "required": [c["name"] for c in cols if not c["nullable"] and not c["has_default"]],
            "properties": {c["name"]: field(c) for c in cols}}


tag_ids = [c["name"] for c in COLUMNS["usage.requests"] if c["name"] in
           [k + "_id" for k in "platform module sub_module process api_operation agent work_scope cost_centre".split()]]
usage = {"$schema": "https://json-schema.org/draft/2020-12/schema", "title": "Usage record", "description":
         "One finished request, sent by the Gateway through the queue. The Worker saves it in one step and ignores repeats of the same id. Tags are names here; the Worker turns them into registered tags.",
         "type": "object", "additionalProperties": False, "required": ["record_version", "request", "attempts", "tags"], "properties": {
             "record_version": {"const": 1}, "request": record("usage.requests", ["recorded_at"] + tag_ids),
             "tags": {"type": "object", "additionalProperties": False, "properties": {t[:-3]: {"type": "string"} for t in tag_ids}},
             "attempts": {"type": "array", "items": {"type": "object", "additionalProperties": False, "required": ["attempt", "cost_lines"], "properties": {
                 "attempt": record("usage.attempts", ["organization_id", "request_id"]),
                 "cost_lines": {"type": "array", "items": record("usage.cost_lines", ["organization_id", "attempt_id"])}}}},
             "warnings": {"type": "array", "items": record("usage.request_warnings", ["organization_id", "request_id"])},
             "content": {"description": "Present only when the project saves prompts. Already encrypted.", "type": ["object", "null"], "additionalProperties": False,
                         "required": ["capture", "encrypted_body", "vault_key_ref", "expires_at"], "properties": {
                             "capture": {"enum": ["redacted", "full"]}, "encrypted_body": {"type": "string", "contentEncoding": "base64"},
                             "vault_key_ref": {"type": "string"}, "expires_at": {"type": "string", "format": "date-time"}}}}}
(HERE / "usage-record.schema.json").write_text(json.dumps(usage, indent=2) + "\n", newline="\n")
print(sum(len(v) for v in paths.values()), "operations,", len(paths), "paths,", len(schemas), "schemas")
