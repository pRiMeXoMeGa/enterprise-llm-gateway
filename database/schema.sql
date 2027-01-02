-- Enterprise LLM gateway: main database, release 1
-- Design draft for PostgreSQL 16 or later. One separate database per region.
--
-- Conventions
--   * Every customer table has organization_id. Row-level security hides other organizations.
--   * Links between customer tables include organization_id, so a row cannot point at another customer.
--   * The application creates ids as UUID version 7, so new rows sort by time.
--   * Times are stored in UTC. Costs are stored in US dollars and converted only for display.
--   * No secret is stored readable: only vault references, hashes or encrypted values.

create extension if not exists btree_gist;
create extension if not exists citext;

create schema identity;   -- people and sign-in
create schema tenancy;    -- organizations, projects, roles, approvals
create schema catalog;    -- public model, capability and price data
create schema gateway;    -- accounts, routes, keys, limits, budgets, stops
create schema usage;      -- requests, attempts, cost, playground
create schema ops;        -- audit log, alerts, settings releases, jobs

-- ---------------------------------------------------------------------------
-- Region
-- ---------------------------------------------------------------------------

create table ops.region (
  only_row       boolean primary key default true check (only_row),
  code           text not null,                    -- uae, eu, india, us
  web_address    text not null,
  time_zone      text not null,
  currency       char(3) not null,
  is_trial       boolean not null default false    -- trying the product with the built-in test model
);

-- The only places where a model may process requests for this region.
create table ops.approved_locations (
  code           text primary key,                 -- for example a cloud region name
  description    text not null,
  checked_at     timestamptz not null,
  source_url     text not null,
  trial_only     boolean not null default false    -- exists only in trial mode, for the built-in test model
);

-- ---------------------------------------------------------------------------
-- Identity: people and sign-in
-- ---------------------------------------------------------------------------

create table identity.users (
  id             uuid primary key default gen_random_uuid(),
  display_name   text not null,
  contact_email  citext not null,                  -- not unique: accounts are never joined by email
  status         text not null default 'pending'
                 check (status in ('pending','active','suspended','erased')),
  time_zone      text,
  language       text check (language ~ '^[a-z]{2}(-[A-Z]{2})?$'),   -- empty means the organization's default
  release_notes_email boolean not null default false,  -- "tell me by email" on the release notes page
  created_at     timestamptz not null default now(),
  last_seen_at   timestamptz
);

create table identity.microsoft_identities (
  tenant_id      uuid not null,
  object_id      uuid not null,
  user_id        uuid not null references identity.users,
  linked_at      timestamptz not null default now(),
  primary key (tenant_id, object_id)
);
create index on identity.microsoft_identities (user_id);

create table identity.password_logins (
  user_id        uuid primary key references identity.users,
  login_email    citext not null unique,
  password_hash  text not null check (password_hash like '$argon2id$%'),
  verified_at    timestamptz,
  failed_count   int not null default 0,
  locked_until   timestamptz,
  changed_at     timestamptz not null default now(),
  short_password boolean not null default false     -- under 15 characters: allowed only with a second step
);

create table identity.one_time_tokens (
  token_hash     bytea primary key check (octet_length(token_hash) = 32),
  user_id        uuid not null references identity.users,
  purpose        text not null check (purpose in ('verify_email','reset_password','choose_password')),  -- choose_password: a new emergency account
  expires_at     timestamptz not null,
  used_at        timestamptz,
  -- A link to confirm an address carries the password of its own sign-up, which confirming it sets.
  password_hash  text check (password_hash is null or (password_hash like '$argon2id$%' and purpose = 'verify_email'))
);
create index on identity.one_time_tokens (user_id);

create table identity.second_factors (
  id             uuid primary key default gen_random_uuid(),
  user_id        uuid not null references identity.users,
  kind           text not null check (kind in ('authenticator','passkey')),
  label          text not null,
  encrypted_data bytea not null,                   -- encrypted with a key held in the vault
  vault_key_ref  text not null,
  confirmed_at   timestamptz,
  last_used_at   timestamptz,
  last_code_step bigint                            -- the time step of the last accepted code: no code works twice
);
create index on identity.second_factors (user_id);

create table identity.recovery_codes (
  user_id        uuid not null references identity.users,
  code_hash      bytea not null check (octet_length(code_hash) = 32),
  used_at        timestamptz,
  primary key (user_id, code_hash)
);

-- One session per device. Its refresh tokens form one family.
create table identity.sessions (
  id             uuid primary key default gen_random_uuid(),
  user_id        uuid not null references identity.users,
  sign_in_method text not null check (sign_in_method in ('microsoft','password')),
  device_name    text,
  ip_address     inet,
  created_at     timestamptz not null default now(),
  last_used_at   timestamptz not null default now(),
  second_factor_at timestamptz,
  expires_at     timestamptz not null,
  ended_at       timestamptz,
  end_reason     text check (end_reason in ('sign_out','expired','admin','token_reuse','suspended','password_change'))
);
create index on identity.sessions (user_id) where ended_at is null;

create table identity.refresh_tokens (
  token_hash     bytea primary key check (octet_length(token_hash) = 32),
  session_id     uuid not null references identity.sessions on delete cascade,
  issued_at      timestamptz not null default now(),
  expires_at     timestamptz not null,
  used_at        timestamptz                       -- a second use ends the whole session
);
-- At most one unused token per session.
create unique index on identity.refresh_tokens (session_id) where used_at is null;

create table identity.platform_owners (
  user_id        uuid primary key references identity.users,
  is_emergency_account boolean not null default false,
  granted_by     uuid references identity.users,
  granted_at     timestamptz not null default now()
);

-- The link that creates the first platform owner of a new region. It works once, for one hour.
create table identity.setup_links (
  token_hash     bytea primary key check (octet_length(token_hash) = 32),
  created_at     timestamptz not null default now(),
  expires_at     timestamptz not null,
  used_at        timestamptz,
  owner_id       uuid references identity.users,   -- the platform owner it created
  constraint setup_link_works_one_hour check (expires_at <= created_at + interval '1 hour'),
  constraint setup_link_used_by_its_owner check ((used_at is null) = (owner_id is null))
);
create unique index one_open_setup_link on identity.setup_links ((true)) where used_at is null;

-- ---------------------------------------------------------------------------
-- Tenancy: organizations, projects, teams, roles, approvals
-- ---------------------------------------------------------------------------

create table tenancy.organizations (
  id             uuid primary key default gen_random_uuid(),
  name           text not null,
  slug           citext not null unique,
  status         text not null default 'active' check (status in ('active','suspended','closed')),
  display_currency char(3) not null default 'USD',
  time_zone      text not null default 'UTC',
  default_language text not null default 'en' check (default_language ~ '^[a-z]{2}(-[A-Z]{2})?$'),
  usage_retention_months int not null default 24 check (usage_retention_months between 1 and 120),
  allow_email_sign_in boolean not null default true,      -- for people outside the company
  require_second_factor boolean not null default true,    -- for everyone; administrators always need it
  created_at     timestamptz not null default now()
);

create table tenancy.organization_domains (
  organization_id uuid not null references tenancy.organizations,
  domain         citext not null,
  verified_at    timestamptz,
  require_microsoft boolean not null default false,
  primary key (organization_id, domain)
);
-- Several organizations may add a domain. The first to prove it keeps it.
create unique index one_proved_owner on tenancy.organization_domains (domain) where verified_at is not null;

create table tenancy.microsoft_tenants (
  organization_id uuid not null references tenancy.organizations,
  tenant_id      uuid not null unique,
  create_users_on_first_sign_in boolean not null default true,
  approved_by    uuid references identity.users,
  approved_at    timestamptz,
  primary key (organization_id, tenant_id)
);

create table tenancy.roles (
  code           text primary key,
  name           text not null,
  traffic_scope  text not null check (traffic_scope in ('all','organization','organization_cost','projects','own','none')),
  assignable_to  text not null check (assignable_to in ('user','service_account'))
);

create table tenancy.role_permissions (
  role_code      text not null references tenancy.roles,
  permission     text not null,
  primary key (role_code, permission)
);

create table tenancy.microsoft_role_mappings (
  organization_id uuid not null references tenancy.organizations,
  tenant_id      uuid not null,
  entra_role     text not null,
  role_code      text not null references tenancy.roles,
  primary key (organization_id, tenant_id, entra_role),
  foreign key (organization_id, tenant_id) references tenancy.microsoft_tenants (organization_id, tenant_id)
);

create table tenancy.organization_members (
  organization_id uuid not null references tenancy.organizations,
  user_id        uuid not null references identity.users,
  status         text not null default 'active' check (status in ('waiting','active','suspended','removed')),
  joined_at      timestamptz not null default now(),
  primary key (organization_id, user_id)
);
create index on tenancy.organization_members (user_id);

create table tenancy.projects (
  organization_id uuid not null references tenancy.organizations,
  id             uuid not null default gen_random_uuid() primary key,
  name           text not null,
  owner_id       uuid not null,
  cost_centre    text,
  environment    text not null default 'production' check (environment in ('development','test','production')),
  status         text not null default 'active' check (status in ('active','archived')),
  data_level     text not null default 'internal' check (data_level in ('public','internal','confidential','restricted')),
  content_logging text not null default 'off' check (content_logging in ('off','failed','sampled','redacted','full')),
  content_retention_days int not null default 30 check (content_retention_days between 1 and 3650),
  on_mismatch    text not null default 'reject' check (on_mismatch in ('adjust','reject')),
  default_max_output_tokens int not null default 8000 check (default_max_output_tokens > 0),  -- when the caller sets none
  created_at     timestamptz not null default now(),
  unique (organization_id, id),
  unique (organization_id, name),
  foreign key (organization_id, owner_id) references tenancy.organization_members (organization_id, user_id)
);

-- A team works inside one project and can have its own budget, limits and reports.
create table tenancy.teams (
  organization_id uuid not null references tenancy.organizations,
  id             uuid not null default gen_random_uuid() primary key,
  project_id     uuid not null,
  name           text not null,
  status         text not null default 'active' check (status in ('active','archived')),
  unique (organization_id, id),
  unique (organization_id, project_id, id),
  unique (organization_id, project_id, name),
  foreign key (organization_id, project_id) references tenancy.projects (organization_id, id)
);

create table tenancy.team_members (
  organization_id uuid not null,
  team_id        uuid not null,
  user_id        uuid not null,
  is_lead        boolean not null default false,   -- a lead also sees each member's usage
  primary key (organization_id, team_id, user_id),
  foreign key (organization_id, team_id) references tenancy.teams (organization_id, id),
  foreign key (organization_id, user_id) references tenancy.organization_members (organization_id, user_id)
);

create table tenancy.service_accounts (
  organization_id uuid not null references tenancy.organizations,
  id             uuid not null default gen_random_uuid() primary key,
  project_id     uuid not null,
  name           text not null,
  owner_id       uuid not null,
  status         text not null default 'active' check (status in ('active','suspended','removed')),
  created_at     timestamptz not null default now(),
  unique (organization_id, id),
  unique (organization_id, project_id, name),
  foreign key (organization_id, project_id) references tenancy.projects (organization_id, id),
  foreign key (organization_id, owner_id) references tenancy.organization_members (organization_id, user_id)
);

-- Lets an application sign in with a short-lived token from its own cloud, with no stored key.
create table tenancy.workload_identities (
  organization_id uuid not null,
  id             uuid not null default gen_random_uuid() primary key,
  service_account_id uuid not null,
  issuer         text not null check (issuer like 'https://%'),
  subject        text not null,
  audience       text not null,
  created_by     uuid not null references identity.users,
  created_at     timestamptz not null default now(),
  revoked_at     timestamptz,
  foreign key (organization_id, service_account_id) references tenancy.service_accounts (organization_id, id)
);
create unique index on tenancy.workload_identities (issuer, subject, audience) where revoked_at is null;

-- A role held by a person, for the whole organization or for one project.
create table tenancy.role_assignments (
  organization_id uuid not null references tenancy.organizations,
  id             uuid not null default gen_random_uuid() primary key,
  user_id        uuid not null,
  role_code      text not null references tenancy.roles,
  project_id     uuid,
  granted_by     uuid references identity.users,
  granted_at     timestamptz not null default now(),
  expires_at     timestamptz,
  from_microsoft boolean not null default false,   -- given by a Microsoft role link, so a later sign-in may remove it
  unique nulls not distinct (organization_id, user_id, role_code, project_id),
  foreign key (organization_id, user_id) references tenancy.organization_members (organization_id, user_id),
  foreign key (organization_id, project_id) references tenancy.projects (organization_id, id),
  check (role_code not in ('platform_owner','service_account')),
  constraint prompt_reading_ends check (role_code <> 'prompt_reader' or expires_at is not null),
  check (role_code not in ('project_admin','developer') or project_id is not null)
);

create table tenancy.invitations (
  organization_id uuid not null references tenancy.organizations,
  id             uuid not null default gen_random_uuid() primary key,
  email          citext not null,
  role_code      text not null references tenancy.roles,
  project_id     uuid,
  team_id        uuid,                             -- the team that pays for what they use
  token_hash     bytea not null unique check (octet_length(token_hash) = 32),
  invited_by     uuid not null references identity.users,
  expires_at     timestamptz not null,
  accepted_by    uuid references identity.users,
  accepted_at    timestamptz,
  cancelled_at   timestamptz,
  constraint invitation_team_names_its_project check (team_id is null or project_id is not null),
  foreign key (organization_id, project_id) references tenancy.projects (organization_id, id),
  foreign key (organization_id, project_id, team_id) references tenancy.teams (organization_id, project_id, id)
);

-- Someone who signed up from an invitation: confirming the address accepts it in the same step.
alter table identity.one_time_tokens add column invitation_id uuid references tenancy.invitations,
  add constraint invitation_only_to_confirm check (invitation_id is null or purpose = 'verify_email');

create table tenancy.access_reviews (
  organization_id uuid not null references tenancy.organizations,
  id             uuid not null default gen_random_uuid() primary key,
  name           text not null,
  reviewer_id    uuid not null references identity.users,
  due_at         timestamptz not null,
  completed_at   timestamptz,
  unique (organization_id, id)
);

-- Items are grouped by person. The job access_review_close suspends people still undecided on the due date.
create table tenancy.access_review_items (
  organization_id uuid not null,
  review_id      uuid not null,
  subject_kind   text not null check (subject_kind in ('role_assignment','api_key','model_access')),
  subject_id     uuid not null,
  description    text not null,                    -- kept even if the access is later removed
  user_id        uuid not null,                    -- whose access this is
  reviewer_id    uuid,                             -- another reviewer for this item; empty means the review's reviewer
  decision       text check (decision in ('keep','remove')),
  decided_by     uuid,
  decided_at     timestamptz,
  primary key (review_id, subject_kind, subject_id),
  foreign key (organization_id, review_id) references tenancy.access_reviews (organization_id, id),
  foreign key (organization_id, user_id) references tenancy.organization_members (organization_id, user_id),
  foreign key (organization_id, reviewer_id) references tenancy.organization_members (organization_id, user_id),
  foreign key (organization_id, decided_by) references tenancy.organization_members (organization_id, user_id),
  constraint nobody_reviews_themselves check (reviewer_id <> user_id),
  constraint nobody_decides_about_themselves check (decided_by <> user_id),
  constraint decision_names_who_decided check ((decision is null) = (decided_by is null) and (decision is null) = (decided_at is null))
);
create index on tenancy.access_review_items (review_id, user_id);

create table tenancy.access_requests (
  organization_id uuid not null references tenancy.organizations,
  id             uuid not null default gen_random_uuid() primary key,
  project_id     uuid not null,
  requested_by   uuid not null references identity.users,
  kind           text not null check (kind in ('model','api_key','limit','budget')),
  details        jsonb not null,
  reason         text not null,
  estimated_monthly_cost_usd numeric(14,2),
  approvals_needed int not null default 1 check (approvals_needed >= 0),  -- 0 means approved by rule
  status         text not null default 'open'
                 check (status in ('open','approved','rejected','withdrawn','expired')),
  access_expires_at timestamptz,
  created_at     timestamptz not null default now(),
  closed_at      timestamptz,
  unique (organization_id, id),
  unique (organization_id, id, requested_by),
  foreign key (organization_id, project_id) references tenancy.projects (organization_id, id)
);
create index on tenancy.access_requests (organization_id, status, created_at);

-- requested_by is copied through the link, so the database itself can refuse self-approval.
create table tenancy.access_request_decisions (
  organization_id uuid not null,
  request_id     uuid not null,
  requested_by   uuid not null,
  decided_by     uuid not null references identity.users,
  decision       text not null check (decision in ('approve','reject')),
  comment        text,
  decided_at     timestamptz not null default now(),
  primary key (request_id, decided_by),
  foreign key (organization_id, request_id, requested_by)
    references tenancy.access_requests (organization_id, id, requested_by),
  constraint nobody_approves_their_own_request check (decided_by <> requested_by)
);

create table tenancy.access_request_comments (
  organization_id uuid not null references tenancy.organizations,
  id             uuid not null default gen_random_uuid() primary key,
  request_id     uuid not null,
  author_id      uuid not null references identity.users,
  body           text not null,
  created_at     timestamptz not null default now(),
  foreign key (organization_id, request_id) references tenancy.access_requests (organization_id, id)
);
create index on tenancy.access_request_comments (request_id);

-- ---------------------------------------------------------------------------
-- Catalog: public data, filled from a release file, the same for every customer
-- ---------------------------------------------------------------------------

-- A provider is whoever runs the model. The same Claude model from Anthropic and from Amazon Bedrock
-- is two catalog rows, because price, region and abilities can differ. made_by joins them in reports.
create table catalog.providers (
  id             uuid primary key default gen_random_uuid(),
  code           text not null unique,
  name           text not null,
  status_page_url text
);

create table catalog.models (
  id             uuid primary key default gen_random_uuid(),
  provider_id    uuid not null references catalog.providers,
  name           text not null,
  made_by        text not null,                    -- for example Anthropic, OpenAI, Meta
  is_open_weight boolean not null default false,
  kind           text not null check (kind in ('chat','embedding','speech_to_text','text_to_speech','rerank','image','live_voice')),
  lifecycle      text not null default 'preview' check (lifecycle in ('preview','available','deprecated','retired')),
  vector_space   text,                             -- embeddings may only fall back inside one space
  released_on    date,
  retires_on     date,
  first_seen_at  timestamptz not null default now(),
  last_seen_at   timestamptz,
  unique (provider_id, name),
  check (kind <> 'embedding' or vector_space is not null)
);

create table catalog.model_capabilities (
  id             uuid primary key default gen_random_uuid(),
  model_id       uuid not null references catalog.models,
  valid_during   tstzrange not null,
  context_tokens int,
  max_output_tokens int,
  input_media    text[] not null default '{text}',
  supports_tools boolean not null default false,
  supports_streaming boolean not null default false,
  reasoning_levels text[] not null default '{}',
  extra          jsonb not null default '{}',
  source_url     text,
  exclude using gist (model_id with =, valid_during with &&)
);

-- A set of prices for a period. organization_id is filled only for a contract price.
create table catalog.price_versions (
  id             uuid primary key default gen_random_uuid(),
  model_id       uuid not null references catalog.models,
  organization_id uuid references tenancy.organizations,
  service_tier   text not null default 'standard' check (service_tier in ('standard','batch','priority','reserved')),
  valid_during   tstzrange not null,
  status         text not null default 'proposed' check (status in ('proposed','approved','rejected')),
  basis          text not null default 'provider_price'
                 check (basis in ('provider_price','contract_price','internal_rate')),  -- internal_rate: a model we host
  source         text not null,
  proposed_by    uuid references identity.users,   -- empty when an automatic sync proposed it
  approved_by    uuid references identity.users,
  approved_at    timestamptz,
  check (status <> 'approved' or approved_by is not null),
  constraint two_people_for_a_price check (approved_by is null or proposed_by is null or approved_by <> proposed_by),
  constraint one_price_at_a_time exclude using gist (
    model_id with =,
    (coalesce(organization_id, '00000000-0000-0000-0000-000000000000'::uuid)) with =,
    service_tier with =,
    valid_during with &&) where (status = 'approved')
);

create table catalog.price_lines (
  price_version_id uuid not null references catalog.price_versions,
  unit           text not null check (unit in (
                   'input_token','cached_input_token','cache_write_token','output_token','reasoning_token',
                   'audio_input_token','audio_output_token','image_input_token',
                   'audio_minute','character','image','search','hour')),
  from_input_tokens int not null default 0,        -- start of a long-context price step
  usd_per_million numeric(20,8) not null check (usd_per_million >= 0),
  primary key (price_version_id, unit, from_input_tokens)
);

-- Once approved, a price can only be ended. A new price needs a new version.
create function catalog.keep_approved_price() returns trigger language plpgsql as $$
begin
  if old.status = 'approved' and (tg_op = 'DELETE'
     or (to_jsonb(new) - 'valid_during') is distinct from (to_jsonb(old) - 'valid_during')
     or lower(new.valid_during) is distinct from lower(old.valid_during)) then
    raise exception 'An approved price cannot be changed';
  end if;
  return case tg_op when 'DELETE' then old else new end;
end $$;
create trigger keep_approved_price before update or delete on catalog.price_versions
  for each row execute function catalog.keep_approved_price();

create function catalog.keep_approved_lines() returns trigger language plpgsql as $$
begin
  if exists (select from catalog.price_versions v where v.status = 'approved'
             and (v.id = case tg_op when 'INSERT' then null else old.price_version_id end
               or v.id = case tg_op when 'DELETE' then null else new.price_version_id end)) then
    raise exception 'An approved price cannot be changed';
  end if;
  return case tg_op when 'DELETE' then old else new end;
end $$;
create trigger keep_approved_lines before insert or update or delete on catalog.price_lines
  for each row execute function catalog.keep_approved_lines();

create table catalog.exchange_rates (
  currency       char(3) not null,
  rate_date      date not null,
  units_per_usd  numeric(20,8) not null check (units_per_usd > 0),
  source         text not null,
  primary key (currency, rate_date)
);

-- ---------------------------------------------------------------------------
-- Gateway: accounts, deployments, routes, keys, limits, budgets, stops
-- ---------------------------------------------------------------------------

-- Models the platform owner allows an organization to use. Deployments and projects must stay inside this list.
create table gateway.organization_models (
  organization_id uuid not null references tenancy.organizations,
  model_id       uuid not null references catalog.models,
  granted_by     uuid references identity.users,
  granted_at     timestamptz not null default now(),
  primary key (organization_id, model_id)
);

create table gateway.provider_subscriptions (
  organization_id uuid not null references tenancy.organizations,
  id             uuid not null default gen_random_uuid() primary key,
  provider_id    uuid not null references catalog.providers,
  name           text not null,
  renews_on      date,
  unique (organization_id, id),
  unique (organization_id, provider_id, name)
);

create table gateway.provider_accounts (
  organization_id uuid not null references tenancy.organizations,
  id             uuid not null default gen_random_uuid() primary key,
  subscription_id uuid not null,
  name           text not null,
  connection_type text not null check (connection_type in (
                   'openai','anthropic','azure_foundry','bedrock','sagemaker','google','openai_compatible',
                   'test_model')),                  -- test_model: the built-in model with made-up answers, trial mode only
  sign_in_method text not null default 'api_key' check (sign_in_method in ('api_key','cloud_identity','private_network')),
  is_self_hosted boolean not null default false,
  endpoint_host  text not null,
  base_path      text not null default '',
  owner_id       uuid not null references identity.users,
  status         text not null default 'active' check (status in ('active','disabled')),
  requests_per_minute int,
  tokens_per_minute int,
  plain_http     boolean not null default false,   -- without TLS: only our own server that needs no key
  unique (organization_id, id),
  unique (organization_id, subscription_id, name),
  foreign key (organization_id, subscription_id) references gateway.provider_subscriptions (organization_id, id),
  -- Only our own server may work without a key, because the private network protects it.
  constraint no_key_only_when_self_hosted check (sign_in_method <> 'private_network' or is_self_hosted),
  -- A key never travels unencrypted.
  constraint plain_http_only_without_a_key check (not plain_http or (is_self_hosted and sign_in_method = 'private_network'))
);

-- Holds the address of a secret in the vault, never the secret.
create table gateway.credential_versions (
  organization_id uuid not null,
  id             uuid not null default gen_random_uuid() primary key,
  account_id     uuid not null,
  vault_ref      text not null,
  last_four      text check (length(last_four) <= 4),
  status         text not null default 'active' check (status in ('active','previous','revoked')),
  created_by     uuid not null references identity.users,
  created_at     timestamptz not null default now(),
  rotate_by      date,
  last_test_at   timestamptz,
  last_test_ok   boolean,
  restore_approved_by uuid references identity.users,
  replaced_at    timestamptz,                      -- when it became previous: it stays readable for ten minutes
  foreign key (organization_id, account_id) references gateway.provider_accounts (organization_id, id),
  constraint restore_needs_a_second_person check (restore_approved_by is null or restore_approved_by <> created_by),
  constraint previous_says_since_when check (status <> 'previous' or replaced_at is not null)
);
create unique index on gateway.credential_versions (account_id) where status = 'active';

-- One model reachable through one account.
create table gateway.deployments (
  organization_id uuid not null,
  id             uuid not null default gen_random_uuid() primary key,
  account_id     uuid not null,
  model_id       uuid not null references catalog.models,
  provider_model_name text not null,
  service_tier   text not null default 'standard',
  -- Request formats this deployment accepts. The Gateway translates between them.
  accepts_formats text[] not null check (cardinality(accepts_formats) > 0 and accepts_formats <@
                   array['chat_completions','responses','messages','converse','generate_content','embeddings']),
  processing_location text not null references ops.approved_locations,  -- the region lock
  -- preview: only the projects in project_models may use it, until it is approved.
  status         text not null default 'waiting' check (status in ('waiting','preview','enabled','disabled','retired')),
  approved_by    uuid references identity.users,
  approved_at    timestamptz,
  unique (organization_id, id),
  unique (account_id, provider_model_name, service_tier),
  foreign key (organization_id, account_id) references gateway.provider_accounts (organization_id, id),
  foreign key (organization_id, model_id) references gateway.organization_models (organization_id, model_id),
  check (status <> 'enabled' or approved_by is not null)
);
create index on gateway.deployments (model_id);

-- What the model could really do when we tested it, not only what the provider claims.
create table gateway.ability_tests (
  organization_id uuid not null,
  id             uuid not null default gen_random_uuid() primary key,
  deployment_id  uuid not null,
  ability        text not null check (ability in ('chat','streaming','tools','images','documents',
                   'structured_output','reasoning_levels','audio','embeddings')),
  result         text not null check (result in ('works','limited','not_possible','failed')),
  details        jsonb not null default '{}',      -- measured values, for example {"images_per_request": 20}
  measured_ms    int check (measured_ms >= 0),
  tested_at      timestamptz not null default now(),
  started_by     uuid references identity.users,   -- empty for the nightly test
  unique (organization_id, id),
  foreign key (organization_id, deployment_id) references gateway.deployments (organization_id, id)
);
create index on gateway.ability_tests (deployment_id, tested_at desc);

create table gateway.project_models (
  organization_id uuid not null,
  project_id     uuid not null,
  model_id       uuid not null references catalog.models,
  access_request_id uuid,
  granted_at     timestamptz not null default now(),
  expires_at     timestamptz,
  primary key (project_id, model_id),
  foreign key (organization_id, access_request_id) references tenancy.access_requests (organization_id, id),
  foreign key (organization_id, project_id) references tenancy.projects (organization_id, id),
  foreign key (organization_id, model_id) references gateway.organization_models (organization_id, model_id)
);

-- A name that callers use. An empty project_id is the organization default.
create table gateway.routes (
  organization_id uuid not null references tenancy.organizations,
  id             uuid not null default gen_random_uuid() primary key,
  project_id     uuid,
  name           text not null,
  balance_by     text not null default 'weight' check (balance_by in ('weight','least_busy','lowest_delay')),
  max_retries    int not null default 2 check (max_retries between 0 and 5),
  timeout_seconds int not null default 120 check (timeout_seconds > 0),
  status         text not null default 'active' check (status in ('active','disabled')),
  unique (organization_id, id),
  unique nulls not distinct (organization_id, project_id, name),
  foreign key (organization_id, project_id) references tenancy.projects (organization_id, id)
);

-- Same step = share the traffic by weight. Next step = fallback.
create table gateway.route_targets (
  organization_id uuid not null,
  route_id       uuid not null,
  step           int not null check (step >= 1),
  deployment_id  uuid not null,
  weight         int not null default 100 check (weight between 0 and 100),
  primary key (route_id, deployment_id),
  foreign key (organization_id, route_id) references gateway.routes (organization_id, id),
  foreign key (organization_id, deployment_id) references gateway.deployments (organization_id, id)
);

-- Routes a project may call. A call must pass both this list and the project's models.
create table gateway.project_routes (
  organization_id uuid not null,
  project_id     uuid not null,
  route_id       uuid not null,
  granted_at     timestamptz not null default now(),
  primary key (project_id, route_id),
  foreign key (organization_id, project_id) references tenancy.projects (organization_id, id),
  foreign key (organization_id, route_id) references gateway.routes (organization_id, id)
);

create table gateway.api_keys (
  organization_id uuid not null,
  id             uuid not null default gen_random_uuid() primary key,
  project_id     uuid not null,
  team_id        uuid,                             -- usage of this key counts for this team
  user_id        uuid,
  service_account_id uuid,
  name           text not null,
  key_prefix     text not null,
  last_four      text not null check (length(last_four) = 4),
  key_hash       bytea not null unique check (octet_length(key_hash) = 32),
  allowed_ips    cidr[] not null default '{}',
  created_by     uuid not null references identity.users,
  created_at     timestamptz not null default now(),
  expires_at     timestamptz not null,
  revoked_at     timestamptz,
  replaced_by    uuid,
  last_used_at   timestamptz,
  unique (organization_id, id),
  constraint one_owner check (num_nonnulls(user_id, service_account_id) = 1),
  foreign key (organization_id, replaced_by) references gateway.api_keys (organization_id, id),
  foreign key (organization_id, project_id, team_id) references tenancy.teams (organization_id, project_id, id),
  foreign key (organization_id, project_id) references tenancy.projects (organization_id, id),
  foreign key (organization_id, user_id) references tenancy.organization_members (organization_id, user_id),
  foreign key (organization_id, service_account_id) references tenancy.service_accounts (organization_id, id)
);
create index on gateway.api_keys (organization_id, project_id);

-- No rows means every model the project may use.
create table gateway.api_key_models (
  organization_id uuid not null,
  api_key_id     uuid not null,
  model_id       uuid not null references catalog.models,
  primary key (api_key_id, model_id),
  foreign key (organization_id, api_key_id) references gateway.api_keys (organization_id, id),
  foreign key (organization_id, model_id) references gateway.organization_models (organization_id, model_id)
);

-- Limits and budgets apply to every column that is filled in. A call must fit every budget it falls under:
-- key, person, team, project and organization. The first one to run out stops it.
create table gateway.limits (
  organization_id uuid not null references tenancy.organizations,
  id             uuid not null default gen_random_uuid() primary key,
  project_id     uuid,
  team_id        uuid,
  user_id        uuid,
  api_key_id     uuid,
  model_id       uuid references catalog.models,
  measure        text not null check (measure in ('requests_per_minute','tokens_per_minute','requests_at_once')),
  maximum        bigint not null check (maximum >= 0),
  expires_at     timestamptz,
  unique nulls not distinct (organization_id, project_id, team_id, user_id, api_key_id, model_id, measure),
  constraint team_limit_names_its_project check (team_id is null or project_id is not null),
  foreign key (organization_id, project_id, team_id) references tenancy.teams (organization_id, project_id, id),
  foreign key (organization_id, project_id) references tenancy.projects (organization_id, id),
  foreign key (organization_id, user_id) references tenancy.organization_members (organization_id, user_id),
  foreign key (organization_id, api_key_id) references gateway.api_keys (organization_id, id)
);

create table gateway.budgets (
  organization_id uuid not null references tenancy.organizations,
  id             uuid not null default gen_random_uuid() primary key,
  project_id     uuid,
  team_id        uuid,
  user_id        uuid,
  api_key_id     uuid,
  period         text not null default 'month' check (period in ('day','week','month')),
  time_zone      text not null,                    -- decides when the period starts
  amount_usd     numeric(14,2) not null check (amount_usd >= 0),
  alert_percents int[] not null default '{50,80,100}',
  at_limit       text not null default 'block' check (at_limit in ('alert_only','block','cheaper_route')),
  cheaper_route_id uuid,
  cheaper_route_from_percent int not null default 80 check (cheaper_route_from_percent between 1 and 100),
  status         text not null default 'active' check (status in ('active','disabled')),
  unique (organization_id, id),
  unique nulls not distinct (organization_id, project_id, team_id, user_id, api_key_id, period),
  constraint team_budget_names_its_project check (team_id is null or project_id is not null),
  foreign key (organization_id, project_id, team_id) references tenancy.teams (organization_id, project_id, id),
  foreign key (organization_id, project_id) references tenancy.projects (organization_id, id),
  foreign key (organization_id, user_id) references tenancy.organization_members (organization_id, user_id),
  foreign key (organization_id, api_key_id) references gateway.api_keys (organization_id, id),
  foreign key (organization_id, cheaper_route_id) references gateway.routes (organization_id, id),
  check (at_limit <> 'cheaper_route' or cheaper_route_id is not null)
);

-- Lasting record of each period. The live counter is in the fast store and can be rebuilt.
create table gateway.budget_periods (
  organization_id uuid not null,
  budget_id      uuid not null,
  starts_at      timestamptz not null,
  ends_at        timestamptz not null,
  amount_usd     numeric(14,2) not null,
  spent_usd      numeric(20,10) not null default 0,
  highest_alert_percent int not null default 0,
  counted_to     timestamptz,
  primary key (budget_id, starts_at),
  foreign key (organization_id, budget_id) references gateway.budgets (organization_id, id),
  check (ends_at > starts_at)
);

create table gateway.emergency_stops (
  organization_id uuid not null references tenancy.organizations,
  id             uuid not null default gen_random_uuid() primary key,
  provider_id    uuid references catalog.providers,
  model_id       uuid references catalog.models,
  project_id     uuid,
  user_id        uuid,
  api_key_id     uuid,
  reason         text not null check (length(trim(reason)) > 0),
  is_security    boolean not null default false,
  running_requests text not null default 'finish' check (running_requests in ('finish','cancel')),
  started_by     uuid not null references identity.users,
  started_at     timestamptz not null default now(),
  ends_at        timestamptz,
  lifted_by      uuid references identity.users,
  lifted_at      timestamptz,
  constraint one_target check (num_nonnulls(provider_id, model_id, project_id, user_id, api_key_id) = 1),
  constraint security_stop_has_no_end_time check (not is_security or ends_at is null),
  constraint lifting_a_security_stop_needs_a_second_person
    check (not is_security or lifted_by is null or lifted_by <> started_by),
  check ((lifted_by is null) = (lifted_at is null)),
  foreign key (organization_id, project_id) references tenancy.projects (organization_id, id),
  foreign key (organization_id, user_id) references tenancy.organization_members (organization_id, user_id),
  foreign key (organization_id, api_key_id) references gateway.api_keys (organization_id, id)
);
create index on gateway.emergency_stops (organization_id) where lifted_at is null;

-- ---------------------------------------------------------------------------
-- Usage: one row per user request, one row per attempt, one row per cost type
-- ---------------------------------------------------------------------------

-- Registry of allowed tag names, so spelling differences do not split a report.
create table usage.tag_values (
  organization_id uuid not null references tenancy.organizations,
  id             uuid not null default gen_random_uuid() primary key,
  kind           text not null check (kind in ('platform','module','sub_module','process','api_operation','agent','work_scope','cost_centre')),
  name           citext not null,
  parent_id      uuid,
  status         text not null default 'unreviewed' check (status in ('unreviewed','approved','blocked')),
  merged_into    uuid,
  first_seen_at  timestamptz not null default now(),
  unique (organization_id, id),
  unique nulls not distinct (organization_id, kind, parent_id, name),
  foreign key (organization_id, parent_id) references usage.tag_values (organization_id, id),
  foreign key (organization_id, merged_into) references usage.tag_values (organization_id, id)
);

-- How strictly a tag is asked for: optional, a warning, or required from a date. Empty project or
-- environment means every one. The Gateway receives the rules in the published settings.
create table usage.tag_rules (
  organization_id uuid not null references tenancy.organizations,
  id             uuid not null default gen_random_uuid() primary key,
  kind           text not null check (kind in ('platform','module','sub_module','process','api_operation','agent','work_scope','cost_centre')),
  project_id     uuid,
  environment    text check (environment in ('development','test','production')),
  level          text not null default 'optional' check (level in ('optional','warning','required')),
  required_from  timestamptz,                      -- owners get time to change their application
  changed_by     uuid not null references identity.users,
  changed_at     timestamptz not null default now(),
  unique (organization_id, id),
  unique nulls not distinct (organization_id, kind, project_id, environment),
  foreign key (organization_id, project_id) references tenancy.projects (organization_id, id),
  constraint required_has_a_start_date check (level <> 'required' or required_from is not null)
);

create table usage.requests (
  organization_id uuid not null references tenancy.organizations,
  id             uuid not null primary key,        -- created by the Gateway, so a repeat delivery is ignored
  project_id     uuid not null,
  team_id        uuid,                             -- from the key or a checked membership, never from the caller's text
  user_id        uuid,
  service_account_id uuid,
  api_key_id     uuid,
  kind           text not null check (kind in ('chat','embedding','speech_to_text','text_to_speech','rerank','image','live_voice')),
  source         text not null check (source in ('api','playground','documentation','test_call')),
  api_format     text not null check (api_format in ('chat_completions','responses','messages','embeddings','other')),
  gateway_environment text not null,
  caller_environment text,

  requested_name text not null,                    -- what the caller asked for
  route_id       uuid,
  final_model_id uuid references catalog.models,   -- what answered
  fallback_setting_from text check (fallback_setting_from in ('request','project','organization')),

  outcome        text not null check (outcome in ('success','partial','failed','blocked','cancelled')),
  gateway_status int not null,
  error_type     text check (error_type in ('model_retired','rate_limited','timeout','sign_in_failed','invalid_request',
                   'limit_reached','budget_reached','guardrail_block','emergency_stop','provider_outage','provider_error','gateway_error')),
  error_code     text,                             -- the exact code the caller received
  finish_reason  text,

  started_at     timestamptz not null,
  recorded_at    timestamptz not null default now(),   -- used to freeze totals while pages are open
  total_ms       int not null check (total_ms >= 0),
  gateway_ms     int check (gateway_ms >= 0),
  first_token_ms int check (first_token_ms >= 0),
  is_streaming   boolean not null default false,
  chunk_count    int,

  attempt_count  int not null check (attempt_count >= 0),
  input_tokens   bigint not null default 0,        -- includes cached tokens
  cached_input_tokens bigint not null default 0,
  output_tokens  bigint not null default 0,        -- includes reasoning tokens
  reasoning_tokens bigint not null default 0,
  cost_usd       numeric(20,10),                   -- empty means no price was known, not zero

  platform_id    uuid,
  module_id      uuid,
  sub_module_id  uuid,
  process_id     uuid,
  api_operation_id uuid,
  agent_id       uuid,
  work_scope_id  uuid,
  cost_centre_id uuid,
  run_id         text not null,                    -- created by the Gateway when missing
  run_id_was_created boolean not null default false,
  work_item      text,
  message_count  int,
  features       text[] not null default '{}',     -- images, audio, documents, tools, ...

  unique (organization_id, id),
  foreign key (organization_id, project_id) references tenancy.projects (organization_id, id),
  foreign key (organization_id, user_id) references tenancy.organization_members (organization_id, user_id),
  foreign key (organization_id, service_account_id) references tenancy.service_accounts (organization_id, id),
  foreign key (organization_id, api_key_id) references gateway.api_keys (organization_id, id),
  foreign key (organization_id, route_id) references gateway.routes (organization_id, id),
  foreign key (organization_id, project_id, team_id) references tenancy.teams (organization_id, project_id, id),
  foreign key (organization_id, platform_id) references usage.tag_values (organization_id, id),
  foreign key (organization_id, module_id) references usage.tag_values (organization_id, id),
  foreign key (organization_id, sub_module_id) references usage.tag_values (organization_id, id),
  foreign key (organization_id, process_id) references usage.tag_values (organization_id, id),
  foreign key (organization_id, api_operation_id) references usage.tag_values (organization_id, id),
  foreign key (organization_id, agent_id) references usage.tag_values (organization_id, id),
  foreign key (organization_id, work_scope_id) references usage.tag_values (organization_id, id),
  foreign key (organization_id, cost_centre_id) references usage.tag_values (organization_id, id),
  check ((outcome in ('success','partial')) or error_type is not null or outcome = 'cancelled'),
  check (outcome <> 'success' or error_type is null),
  check (cached_input_tokens <= input_tokens),
  check (reasoning_tokens <= output_tokens)
);
create index requests_by_time    on usage.requests (organization_id, started_at desc);
create index requests_by_project on usage.requests (organization_id, project_id, started_at desc);
create index requests_by_user    on usage.requests (organization_id, user_id, started_at desc);
create index requests_by_team    on usage.requests (organization_id, team_id, started_at desc) where team_id is not null;
create index requests_by_run     on usage.requests (organization_id, run_id);

create table usage.attempts (
  organization_id uuid not null,
  id             uuid not null primary key,
  request_id     uuid not null,
  attempt_number int not null check (attempt_number >= 1),
  stage          text not null check (stage in ('first','retry','fallback')),
  deployment_id  uuid not null,
  processing_location text not null references ops.approved_locations,
  succeeded      boolean not null,
  provider_status int,                             -- kept apart from the gateway's own status
  provider_request_id text,
  error_type     text,
  error_message  text,                             -- cleaned of prompts and secrets
  error_group    text,                             -- same cause, same group
  finish_reason  text,
  started_at     timestamptz not null,
  credential_ms  int,
  first_token_ms int,
  model_ms       int not null check (model_ms >= 0),
  price_version_id uuid references catalog.price_versions,  -- the exact price used
  cost_usd       numeric(20,10),
  unique (organization_id, id),
  unique (request_id, attempt_number),
  foreign key (organization_id, request_id) references usage.requests (organization_id, id) on delete cascade,
  foreign key (organization_id, deployment_id) references gateway.deployments (organization_id, id),
  check (succeeded = (error_type is null))
);
create index attempts_by_time   on usage.attempts (organization_id, started_at desc);
create index attempts_by_error  on usage.attempts (organization_id, error_group, started_at desc) where not succeeded;

-- Cost split by type. Adding the lines of a request gives its cost.
create table usage.cost_lines (
  organization_id uuid not null,
  attempt_id     uuid not null,
  unit           text not null,
  quantity       numeric(20,4) not null check (quantity >= 0),
  cost_usd       numeric(20,10),
  primary key (attempt_id, unit),
  foreign key (organization_id, attempt_id) references usage.attempts (organization_id, id) on delete cascade
);

-- What a self-hosted model really cost, busy or idle. Requests carry an internal rate, so budgets still work.
-- Reports show the difference as idle cost and never add the two together.
create table usage.hosting_costs (
  organization_id uuid not null,
  deployment_id  uuid not null,
  starts_at      timestamptz not null,
  ends_at        timestamptz not null,
  servers        numeric(8,2) not null check (servers > 0),
  cost_usd       numeric(20,10) not null check (cost_usd >= 0),
  source         text not null check (source in ('cloud_bill','estimate','manual')),
  primary key (deployment_id, starts_at),
  check (ends_at > starts_at),
  -- The same time is never counted twice: a new cost may start where the last one ended.
  constraint one_cost_at_a_time exclude using gist (deployment_id with =, tstzrange(starts_at, ends_at) with &&),
  foreign key (organization_id, deployment_id) references gateway.deployments (organization_id, id)
);

-- Every change the gateway made before sending, also returned to the caller.
create table usage.request_warnings (
  organization_id uuid not null,
  request_id     uuid not null,
  position       int not null,
  code           text not null,
  field          text,
  asked_for      text,
  used           text,
  primary key (request_id, position),
  foreign key (organization_id, request_id) references usage.requests (organization_id, id) on delete cascade
);

-- Prompts and replies, only when the project has switched logging on.
create table usage.request_contents (
  organization_id uuid not null,
  request_id     uuid not null primary key,
  capture        text not null check (capture in ('redacted','full')),
  encrypted_body bytea not null,
  vault_key_ref  text not null,
  expires_at     timestamptz not null,
  foreign key (organization_id, request_id) references usage.requests (organization_id, id) on delete cascade
);
create index on usage.request_contents (expires_at);

create table usage.playground_conversations (
  organization_id uuid not null,
  id             uuid not null default gen_random_uuid() primary key,
  project_id     uuid not null,
  team_id        uuid,                             -- the team that pays for these calls
  user_id        uuid not null,
  title          text not null,
  is_pinned      boolean not null default false,
  settings       jsonb not null default '{}',
  updated_at     timestamptz not null default now(),
  unique (organization_id, id),
  foreign key (organization_id, project_id) references tenancy.projects (organization_id, id),
  foreign key (organization_id, project_id, team_id) references tenancy.teams (organization_id, project_id, id),
  foreign key (organization_id, user_id) references tenancy.organization_members (organization_id, user_id)
);
create index on usage.playground_conversations (organization_id, user_id, updated_at desc);

create table usage.playground_messages (
  organization_id uuid not null,
  conversation_id uuid not null,
  position       int not null,
  author         text not null check (author in ('system','user','model','tool')),
  model_name     text,                             -- which of the two models wrote this reply
  encrypted_body bytea not null,
  vault_key_ref  text not null,
  request_id     uuid,                             -- cost and trace of a model reply
  created_at     timestamptz not null default now(),
  primary key (conversation_id, position),
  constraint model_reply_names_its_model check ((author = 'model') = (model_name is not null)),
  foreign key (organization_id, conversation_id)
    references usage.playground_conversations (organization_id, id) on delete cascade
);

-- ---------------------------------------------------------------------------
-- Operations: settings releases, health, alerts, audit log, jobs
-- ---------------------------------------------------------------------------

-- Each published copy of an organization's settings. Also the backup used for a restore.
create table ops.settings_releases (
  organization_id uuid not null references tenancy.organizations,
  version        bigint not null,
  snapshot       jsonb not null,                   -- vault references only, never secrets
  checksum       bytea not null,
  signature      bytea not null,                   -- the Gateway refuses a version it cannot verify
  signing_key_name text not null,                  -- which key in the vault signed it
  kind           text not null default 'automatic' check (kind in ('automatic','nightly','manual')),  -- automatic: before a change
  reason         text,
  created_by     uuid references identity.users,
  created_at     timestamptz not null default now(),
  restored_from  bigint,
  approved_by    uuid references identity.users,
  published_at   timestamptz,
  primary key (organization_id, version),
  foreign key (organization_id, restored_from) references ops.settings_releases (organization_id, version),
  constraint restore_needs_approval check (restored_from is null or published_at is null
    or (approved_by is not null and approved_by <> created_by))
);

-- Shows which settings each Gateway copy is using.
create table ops.gateway_instances (
  organization_id uuid not null references tenancy.organizations,
  instance_name  text not null,
  settings_version bigint not null,
  confirmed_at   timestamptz not null default now(),
  primary key (organization_id, instance_name)
);

create table ops.health_checks (
  organization_id uuid not null,
  deployment_id  uuid not null,
  checked_at     timestamptz not null default now(),
  is_healthy     boolean not null,
  total_ms       int,
  error_type     text,
  primary key (deployment_id, checked_at),
  foreign key (organization_id, deployment_id) references gateway.deployments (organization_id, id)
);

create table ops.notification_channels (
  organization_id uuid not null references tenancy.organizations,
  id             uuid not null default gen_random_uuid() primary key,
  kind           text not null check (kind in ('in_app','email','teams','slack','webhook')),
  name           text not null,
  vault_ref      text,                             -- a webhook address is a secret
  unique (organization_id, id)
);

create table ops.alert_rules (
  organization_id uuid not null references tenancy.organizations,
  id             uuid not null default gen_random_uuid() primary key,
  project_id     uuid,
  name           text not null,
  measure        text not null,
  comparison     text not null check (comparison in ('above','below')),
  threshold      numeric not null,
  window_minutes int not null check (window_minutes > 0),
  minimum_requests int not null default 20,        -- no alert from a tiny sample
  is_active      boolean not null default true,
  unique (organization_id, id),
  foreign key (organization_id, project_id) references tenancy.projects (organization_id, id)
);

-- How a rule tells people: email, Teams, an on-call webhook, and so on.
create table ops.alert_rule_channels (
  organization_id uuid not null,
  rule_id        uuid not null,
  channel_id     uuid not null,
  primary key (rule_id, channel_id),
  foreign key (organization_id, rule_id) references ops.alert_rules (organization_id, id) on delete cascade,
  foreign key (organization_id, channel_id) references ops.notification_channels (organization_id, id)
);

-- Who a rule tells: everyone with a role, one person, or the owner of what the alert is about.
create table ops.alert_rule_recipients (
  organization_id uuid not null,
  id             uuid not null default gen_random_uuid() primary key,
  rule_id        uuid not null,
  kind           text not null check (kind in ('role','person','owner')),
  role_code      text references tenancy.roles,
  user_id        uuid,
  unique nulls not distinct (rule_id, kind, role_code, user_id),
  foreign key (organization_id, rule_id) references ops.alert_rules (organization_id, id) on delete cascade,
  foreign key (organization_id, user_id) references tenancy.organization_members (organization_id, user_id),
  constraint recipient_names_one check ((kind = 'role') = (role_code is not null) and (kind = 'person') = (user_id is not null))
);

create table ops.alerts (
  organization_id uuid not null references tenancy.organizations,
  id             uuid not null default gen_random_uuid() primary key,
  rule_id        uuid,
  severity       text not null check (severity in ('info','warning','critical')),
  title          text not null,
  details        jsonb not null default '{}',
  opened_at      timestamptz not null default now(),
  acknowledged_by uuid references identity.users,
  closed_at      timestamptz,
  unique (organization_id, id),
  foreign key (organization_id, rule_id) references ops.alert_rules (organization_id, id)
);
create index on ops.alerts (organization_id, opened_at desc);

create table ops.notifications (
  organization_id uuid not null references tenancy.organizations,
  id             uuid not null default gen_random_uuid() primary key,
  user_id        uuid references identity.users,
  channel_id     uuid,
  alert_id       uuid,
  title          text not null,
  created_at     timestamptz not null default now(),
  sent_at        timestamptz,
  read_at        timestamptz,
  attempts       int not null default 0,
  last_error     text,
  foreign key (organization_id, channel_id) references ops.notification_channels (organization_id, id),
  foreign key (organization_id, alert_id) references ops.alerts (organization_id, id)
);
create index on ops.notifications (user_id, created_at desc);

-- Each entry carries a fingerprint of the one before it, so a change or a gap shows.
create table ops.audit_events (
  organization_id uuid references tenancy.organizations,  -- empty for region-wide events
  position       bigint not null,
  id             uuid not null default gen_random_uuid() primary key,
  happened_at    timestamptz not null default now(),
  actor_kind     text not null check (actor_kind in ('user','service_account','system')),
  actor_id       uuid,
  action         text not null,
  is_write       boolean not null,
  succeeded      boolean not null default true,
  resource_kind  text not null,
  resource_id    text,
  before_value   jsonb,
  after_value    jsonb,
  reason         text,
  ip_address     inet,
  session_id     uuid,
  previous_hash  bytea not null,
  entry_hash     bytea not null,
  unique nulls not distinct (organization_id, position)
);
create index on ops.audit_events (organization_id, happened_at desc);

create table ops.job_runs (
  id             uuid primary key default gen_random_uuid(),
  job_name       text not null,
  started_at     timestamptz not null default now(),
  finished_at    timestamptz,
  status         text not null default 'running' check (status in ('running','done','failed')),
  rows_changed   bigint,
  error          text
);
create index on ops.job_runs (job_name, started_at desc);

-- ---------------------------------------------------------------------------
-- Audit log: numbering, fingerprints and protection from change
-- ---------------------------------------------------------------------------

create function ops.audit_entry_hash(e ops.audit_events) returns bytea
language sql stable as $$
  select sha256(convert_to(concat_ws('|',
    encode(e.previous_hash,'hex'), coalesce(e.organization_id::text,'region'), e.position::text, e.id::text,
    extract(epoch from e.happened_at)::text, e.actor_kind, coalesce(e.actor_id::text,'-'), e.action,
    e.is_write::text, e.succeeded::text, e.resource_kind, coalesce(e.resource_id,'-'),
    coalesce(e.before_value::text,'-'), coalesce(e.after_value::text,'-'), coalesce(e.reason,'-'),
    coalesce(e.ip_address::text,'-'), coalesce(e.session_id::text,'-')), 'UTF8'))
$$;

create function ops.audit_before_insert() returns trigger
language plpgsql security definer set search_path = pg_catalog, ops as $$
declare last_position bigint; last_hash bytea;
begin
  -- The organization first, then its log: the check of the reference would otherwise wait while holding the log.
  if new.organization_id is not null then
    perform from tenancy.organizations where id = new.organization_id for key share;
  end if;
  perform pg_advisory_xact_lock(hashtextextended('audit:' || coalesce(new.organization_id::text,'region'), 0));
  -- "=" and "is null" find the newest entry through the index; "is not distinct from" would read the whole log.
  if new.organization_id is null then
    select position, entry_hash into last_position, last_hash from ops.audit_events
     where organization_id is null order by position desc limit 1;
  else
    select position, entry_hash into last_position, last_hash from ops.audit_events
     where organization_id = new.organization_id order by position desc limit 1;
  end if;
  new.position      := coalesce(last_position, 0) + 1;
  new.previous_hash := coalesce(last_hash, '\x00'::bytea);
  new.entry_hash    := ops.audit_entry_hash(new);
  return new;
end $$;

create trigger number_and_chain before insert on ops.audit_events
  for each row execute function ops.audit_before_insert();

create function ops.refuse_change() returns trigger language plpgsql as $$
begin raise exception 'The audit log cannot be changed'; end $$;

create trigger no_change before update or delete on ops.audit_events
  for each row execute function ops.refuse_change();
create trigger no_empty before truncate on ops.audit_events
  for each statement execute function ops.refuse_change();

-- Returns the first entry that was altered or follows a gap. No row means the log is intact.
create function ops.first_broken_audit_entry(org uuid) returns table (broken_position bigint)
language sql stable as $$
  select position from (
    select e.position, e.entry_hash <> ops.audit_entry_hash(e) as altered,
           e.previous_hash <> lag(e.entry_hash, 1, '\x00'::bytea) over (order by e.position) as unlinked,
           e.position <> row_number() over (order by e.position) as gap
    from ops.audit_events e where e.organization_id is not distinct from org) c
  where altered or unlinked or gap order by position limit 1
$$;

-- The newest position and fingerprint of each log, for the Worker to copy to a separate place every hour.
create function ops.audit_heads()
returns table (organization_id uuid, last_position bigint, entry_hash bytea)
language sql stable security definer set search_path = pg_catalog, pg_temp as $$
  select o.id, h.position, h.entry_hash from tenancy.organizations o
  cross join lateral (select e.position, e.entry_hash from ops.audit_events e
                      where e.organization_id = o.id order by e.position desc limit 1) h
  union all
  (select null, e.position, e.entry_hash from ops.audit_events e
   where e.organization_id is null order by e.position desc limit 1)
$$;
revoke execute on function ops.audit_heads() from public;
grant execute on function ops.audit_heads() to app_worker;

-- ---------------------------------------------------------------------------
-- Trial mode: the built-in test model works only while the region is a trial
-- ---------------------------------------------------------------------------

create function ops.is_trial() returns boolean language sql stable as
$$ select coalesce((select is_trial from ops.region), false) $$;

create function gateway.test_model_only_in_trial() returns trigger language plpgsql as $$
begin
  if new.connection_type = 'test_model' and not ops.is_trial() then
    raise exception 'The test model works only in trial mode';
  end if;
  return new;
end $$;
create trigger test_model_only_in_trial before insert or update of connection_type on gateway.provider_accounts
  for each row execute function gateway.test_model_only_in_trial();

create function gateway.trial_location_only_in_trial() returns trigger language plpgsql as $$
begin
  if not ops.is_trial() and exists (select from ops.approved_locations l where l.code = new.processing_location and l.trial_only) then
    raise exception 'This location exists only in trial mode';
  end if;
  return new;
end $$;
create trigger trial_location_only_in_trial before insert or update of processing_location on gateway.deployments
  for each row execute function gateway.trial_location_only_in_trial();

create function ops.keep_trial_while_used() returns trigger language plpgsql as $$
begin
  if old.is_trial and not new.is_trial and (
     exists (select from gateway.provider_accounts a where a.connection_type = 'test_model' and a.status = 'active')
     or exists (select from gateway.deployments d join ops.approved_locations l on l.code = d.processing_location
                where l.trial_only and d.status not in ('disabled','retired'))) then
    raise exception 'Trial mode cannot end while the test model is in use';
  end if;
  return new;
end $$;
create trigger keep_trial_while_used before update of is_trial on ops.region
  for each row execute function ops.keep_trial_while_used();

-- ---------------------------------------------------------------------------
-- Platform owner views: totals and names only, never single requests or secrets
-- ---------------------------------------------------------------------------

-- Requests and cost of each organization for a period. Cost without a known price is counted, not guessed.
create function ops.organization_totals(from_time timestamptz, until_time timestamptz)
returns table (organization_id uuid, people bigint, requests bigint, requests_without_price bigint, cost_usd numeric,
               monthly_budget_usd numeric)
language sql stable security definer set search_path = pg_catalog, pg_temp as $$
  select o.id,
         (select count(*) from tenancy.organization_members m where m.organization_id = o.id and m.status = 'active'),
         count(r.id), count(r.id) filter (where r.cost_usd is null), coalesce(sum(r.cost_usd), 0),
         -- The organization's own monthly budget: not one of a project, team, person or key.
         (select b.amount_usd from gateway.budgets b where b.organization_id = o.id and b.period = 'month'
            and b.status = 'active' and b.project_id is null and b.team_id is null and b.user_id is null
            and b.api_key_id is null)
  from tenancy.organizations o
  left join usage.requests r on r.organization_id = o.id and r.started_at >= from_time and r.started_at < until_time
  group by o.id
$$;

-- Emergency accounts: name, last use and whether the second step is set up. Nothing else.
create function ops.emergency_accounts()
returns table (user_id uuid, display_name text, last_used_at timestamptz, has_second_factor boolean)
language sql stable security definer set search_path = pg_catalog, pg_temp as $$
  select u.id, u.display_name, u.last_seen_at,
         exists (select from identity.second_factors f where f.user_id = u.id and f.confirmed_at is not null)
  from identity.platform_owners p join identity.users u on u.id = p.user_id
  where p.is_emergency_account
  order by u.display_name
$$;

-- ---------------------------------------------------------------------------
-- Database logins. The Gateway has none: it reads published settings and writes to the queue.
-- ---------------------------------------------------------------------------

do $$ declare r text; begin
  foreach r in array array['app_sign_in','app_control','app_worker','app_reporting','app_platform','app_prompt_reader'] loop
    if not exists (select from pg_roles where rolname = r) then execute format('create role %I nologin', r); end if;
  end loop;
end $$;

grant usage on schema identity, tenancy, catalog, gateway, usage, ops
  to app_sign_in, app_control, app_worker, app_reporting, app_platform, app_prompt_reader;

-- Sign-in code is the only code that can see passwords, sessions and tokens.
grant select, insert, update, delete on all tables in schema identity to app_sign_in;
grant select on tenancy.organizations, tenancy.organization_domains, tenancy.microsoft_tenants,
  tenancy.microsoft_role_mappings, tenancy.roles, tenancy.role_permissions,
  tenancy.organization_members, tenancy.role_assignments, tenancy.invitations to app_sign_in;
grant insert, update on tenancy.organization_members, tenancy.invitations to app_sign_in;
-- Roles from Microsoft follow Entra at each sign-in: added, and removed once Entra takes them away.
grant insert, delete on tenancy.role_assignments to app_sign_in;
grant select, insert on ops.audit_events to app_sign_in;

-- Admin website: one organization at a time.
grant select on identity.users to app_control;
grant select, insert, update, delete on all tables in schema tenancy, gateway to app_control;
grant select on all tables in schema catalog, usage, ops to app_control;
grant insert, update on usage.tag_values, usage.hosting_costs, ops.settings_releases, ops.alerts, ops.notifications to app_control;
grant insert, update, delete on usage.playground_conversations, usage.playground_messages, usage.tag_rules,
  ops.notification_channels, ops.alert_rules, ops.alert_rule_channels, ops.alert_rule_recipients to app_control;
grant insert on ops.audit_events to app_control;
revoke select on usage.request_contents from app_control;
revoke insert, update, delete on tenancy.organizations, tenancy.roles, tenancy.role_permissions from app_control;
-- Only the platform owner decides which models an organization may use.
revoke insert, update, delete on gateway.organization_models from app_control;
grant update (name, display_currency, time_zone, default_language, usage_retention_months,
  allow_email_sign_in, require_second_factor) on tenancy.organizations to app_control;
-- Contract prices only: row-level security refuses a price without the current organization.
grant insert, update on catalog.price_versions to app_control;
grant insert on catalog.price_lines to app_control;

-- Used only after the prompt-reading permission is checked. Every view is written to the audit log.
grant select on usage.requests, usage.request_contents to app_prompt_reader;
grant insert on ops.audit_events to app_prompt_reader;

-- Background work: writes usage, never edits settings.
grant select on identity.users to app_worker;
grant select on all tables in schema tenancy, catalog, gateway, usage, ops to app_worker;
grant insert on usage.requests, usage.attempts, usage.cost_lines, usage.request_warnings,
  usage.request_contents, usage.tag_values, ops.audit_events to app_worker;
grant insert, update on usage.hosting_costs to app_worker;
grant delete on usage.requests, usage.request_contents, ops.health_checks to app_worker;
grant update (last_used_at) on gateway.api_keys to app_worker;
grant insert, update on gateway.budget_periods, ops.gateway_instances, ops.health_checks,
  ops.alerts, ops.notifications, ops.job_runs to app_worker;
grant insert on gateway.ability_tests to app_worker;                      -- the nightly ability test
grant update (status) on tenancy.organization_members to app_worker;      -- the end of a yearly access check

-- Dashboards: read only, with no prompts, replies, keys or credentials.
grant select on identity.users to app_reporting;
grant select on all tables in schema catalog to app_reporting;
grant select on tenancy.organizations, tenancy.projects, tenancy.teams, tenancy.team_members, tenancy.service_accounts,
  tenancy.organization_members, gateway.provider_subscriptions, gateway.provider_accounts, gateway.deployments,
  gateway.routes, gateway.budgets, gateway.budget_periods, usage.tag_values, usage.requests, usage.attempts,
  usage.cost_lines, usage.hosting_costs, usage.request_warnings, usage.tag_rules, ops.health_checks, ops.alerts, ops.region to app_reporting;

-- Platform owner pages and region-wide jobs. Every use is written to the audit log.
grant select on all tables in schema tenancy, catalog, gateway, ops to app_platform;
grant insert, update on tenancy.organizations, catalog.providers, catalog.models, catalog.model_capabilities,
  catalog.price_versions, catalog.price_lines, catalog.exchange_rates, ops.approved_locations, ops.region to app_platform;
grant delete on ops.approved_locations to app_platform;  -- refused while a deployment uses it
grant insert on ops.audit_events to app_platform;
-- A new organization gets its models and its first monthly budget in the same step.
grant insert, delete on gateway.organization_models to app_platform;  -- refused while a deployment or project uses it
grant insert on gateway.budgets to app_platform;
-- ... and the invitation of its first administrator.
grant insert on tenancy.invitations to app_platform;
-- Totals and emergency accounts only through these functions, never the tables behind them.
revoke execute on function ops.organization_totals(timestamptz, timestamptz), ops.emergency_accounts() from public;
grant execute on function ops.organization_totals(timestamptz, timestamptz), ops.emergency_accounts() to app_platform;

-- Replaced secrets whose ten minutes are over, so Control can switch them off in the vault. Where they are, nothing else.
create function gateway.credentials_due(cutoff timestamptz)
returns table (organization_id uuid, id uuid)
language sql stable security definer set search_path = pg_catalog, pg_temp as $$
  select c.organization_id, c.id from gateway.credential_versions c
  where c.status = 'previous' and c.replaced_at <= cutoff
$$;
revoke execute on function gateway.credentials_due(timestamptz) from public;
grant execute on function gateway.credentials_due(timestamptz) to app_control;

-- Whether any company has connected a catalog model: yes or no, nothing else. The platform owner may not change
-- the provider, kind or name of a model in use.
create function catalog.model_is_connected(model uuid) returns boolean
language sql stable security definer set search_path = pg_catalog, pg_temp as $$
  select exists (select from gateway.deployments d where d.model_id = model)
$$;
revoke execute on function catalog.model_is_connected(uuid) from public;
grant execute on function catalog.model_is_connected(uuid) to app_platform;

-- Proving a domain removes other organizations' unproved claims to it. Only the organization that proved it may.
create function tenancy.remove_unproved_claims(claimed citext) returns int
language plpgsql security definer set search_path = pg_catalog, pg_temp as $$
declare r record; removed int := 0;
begin
  if not exists (select from tenancy.organization_domains d where d.domain = claimed
                 and d.organization_id = ops.current_organization() and d.verified_at is not null) then
    raise exception 'Only the organization that proved this domain may remove other claims to it';
  end if;
  for r in delete from tenancy.organization_domains d where d.domain = claimed and d.verified_at is null
           and d.organization_id <> ops.current_organization() returning d.organization_id loop
    insert into ops.audit_events (organization_id, actor_kind, action, is_write, resource_kind, resource_id, reason)
    values (r.organization_id, 'system', 'domain.remove', true, 'domain', claimed, 'Proved by another organization');
    removed := removed + 1;
  end loop;
  return removed;
end $$;
revoke execute on function tenancy.remove_unproved_claims(citext) from public;
grant execute on function tenancy.remove_unproved_claims(citext) to app_control;

-- Accepting an invitation that names a team puts the person in it.
grant insert on tenancy.team_members to app_sign_in;

-- ---------------------------------------------------------------------------
-- Row-level security: a login sees only the organization set for the current transaction
-- ---------------------------------------------------------------------------

create function ops.current_organization() returns uuid language sql stable as
$$ select nullif(current_setting('app.organization_id', true), '')::uuid $$;
create function ops.current_user_id() returns uuid language sql stable as
$$ select nullif(current_setting('app.user_id', true), '')::uuid $$;

do $$ declare t record; begin
  for t in
    select n.nspname as s, c.relname as r from pg_class c join pg_namespace n on n.oid = c.relnamespace
    join pg_attribute a on a.attrelid = c.oid and a.attname = 'organization_id' and not a.attisdropped
    where c.relkind = 'r' and n.nspname in ('tenancy','catalog','gateway','usage','ops')
  loop
    execute format('alter table %I.%I enable row level security', t.s, t.r);
    execute format('create policy own_organization on %I.%I to app_control, app_worker, app_reporting, app_prompt_reader
      using (organization_id = (select ops.current_organization()))
      with check (organization_id = (select ops.current_organization()))', t.s, t.r);
    if t.s <> 'usage' then
      execute format('create policy whole_region on %I.%I to app_platform using (true) with check (true)', t.s, t.r);
    end if;
  end loop;
end $$;

alter table tenancy.organizations enable row level security;
create policy own_organization on tenancy.organizations to app_control, app_worker, app_reporting
  using (id = (select ops.current_organization()));
create policy whole_region on tenancy.organizations to app_platform using (true) with check (true);

-- Public prices are visible to everyone. Contract prices only to their own organization.
create policy public_prices on catalog.price_versions for select
  to app_control, app_worker, app_reporting using (organization_id is null);
alter table catalog.price_lines enable row level security;
create policy visible_with_version on catalog.price_lines for select to app_control, app_worker, app_reporting
  using (exists (select from catalog.price_versions v where v.id = price_version_id));
create policy own_contract_lines on catalog.price_lines for insert to app_control
  with check (exists (select from catalog.price_versions v where v.id = price_version_id
                      and v.organization_id = (select ops.current_organization())));
create policy whole_region on catalog.price_lines to app_platform using (true) with check (true);

-- A person is visible to an organization only as a member of it.
alter table identity.users enable row level security;
create policy sign_in on identity.users to app_sign_in using (true) with check (true);
create policy members on identity.users for select to app_control, app_worker, app_reporting
  using (exists (select from tenancy.organization_members m where m.user_id = users.id));

-- Sign-in code needs these before an organization is known.
create policy sign_in on tenancy.organizations for select to app_sign_in using (true);
create policy sign_in on tenancy.organization_domains for select to app_sign_in using (true);
create policy sign_in on tenancy.microsoft_tenants for select to app_sign_in using (true);
create policy sign_in on tenancy.microsoft_role_mappings for select to app_sign_in using (true);
create policy sign_in on tenancy.organization_members to app_sign_in using (true) with check (true);
create policy sign_in on tenancy.role_assignments to app_sign_in using (true) with check (true);
-- Sign-in removes only roles from Microsoft and roles that ran out, never one a person gave.
create policy sign_in_removes on tenancy.role_assignments as restrictive for delete to app_sign_in
  using (from_microsoft or expires_at <= now());
create policy sign_in on tenancy.invitations to app_sign_in using (true) with check (true);
create policy sign_in on tenancy.team_members for insert to app_sign_in with check (true);
create policy sign_in on ops.audit_events to app_sign_in using (true) with check (true);

-- Playground chats are private to the person who wrote them.
create policy own_chats on usage.playground_conversations as restrictive to app_control
  using (user_id = (select ops.current_user_id())) with check (user_id = (select ops.current_user_id()));
create policy own_chats on usage.playground_messages as restrictive to app_control
  using (exists (select from usage.playground_conversations c where c.id = conversation_id));

-- ---------------------------------------------------------------------------
-- Starting data
-- ---------------------------------------------------------------------------

insert into tenancy.roles (code, name, traffic_scope, assignable_to) values
  ('platform_owner',     'Platform owner',     'all',               'user'),
  ('organization_admin', 'Organization admin', 'organization',      'user'),
  ('security_admin',     'Security admin',     'organization',      'user'),
  ('finance_admin',      'Finance admin',      'organization_cost', 'user'),
  ('project_admin',      'Project admin',      'projects',          'user'),
  ('developer',          'Developer',          'own',               'user'),
  ('analyst',            'Analyst',            'organization',      'user'),
  ('auditor',            'Auditor',            'organization',      'user'),
  ('service_account',    'Service account',    'none',              'service_account'),
  -- An extra role, held beside another one and given for a limited time.
  ('prompt_reader',      'Prompt reader',      'none',              'user');

-- The providers an account can be for. The website shows each by its code, in the person's language.
insert into catalog.providers (code, name) values
  ('test-model',       'Test model'),
  ('openai',           'OpenAI'),
  ('anthropic',        'Anthropic'),
  ('azure-foundry',    'Azure Foundry'),
  ('amazon-bedrock',   'Amazon Bedrock'),
  ('amazon-sagemaker', 'Amazon SageMaker'),
  ('own-server',       'Our own server');

-- What each role may do. The API checks these names. Project admins and developers are limited to their own projects.
insert into tenancy.role_permissions (role_code, permission)
  select role_code, unnest(string_to_array(permissions, ' ')) from (values
    ('platform_owner', 'organization.read organization.manage sign_in.manage members.read members.manage projects.read projects.manage service_accounts.manage access_reviews.manage audit.read providers.read providers.manage credentials.manage models.read models.manage prices.read prices.manage routes.read routes.manage keys.read keys.manage keys.manage_own limits.read limits.manage budgets.read budgets.manage stops.read stops.manage access_requests.read access_requests.create access_requests.decide usage.read cost.read alerts.read alerts.manage settings.read settings.restore playground.use models.call region.manage'),
    ('organization_admin', 'organization.read organization.manage sign_in.manage members.read members.manage projects.read projects.manage service_accounts.manage access_reviews.manage audit.read providers.read providers.manage credentials.manage models.read models.manage prices.read routes.read routes.manage keys.read keys.manage keys.manage_own limits.read limits.manage budgets.read budgets.manage stops.read stops.manage access_requests.read access_requests.create access_requests.decide usage.read cost.read alerts.read alerts.manage settings.read settings.restore playground.use models.call'),
    ('security_admin', 'organization.read members.read projects.read access_reviews.manage audit.read providers.read models.read routes.read keys.read stops.read stops.manage usage.read alerts.read alerts.manage settings.read'),
    ('finance_admin', 'organization.read projects.read models.read prices.read prices.manage budgets.read budgets.manage cost.read'),
    ('project_admin', 'organization.read members.read projects.read projects.manage service_accounts.manage models.read prices.read routes.read routes.manage keys.read keys.manage keys.manage_own limits.read limits.manage budgets.read stops.read stops.manage access_requests.read access_requests.create access_requests.decide usage.read cost.read alerts.read playground.use models.call'),
    ('developer', 'organization.read projects.read models.read prices.read routes.read keys.manage_own limits.read budgets.read stops.read access_requests.read access_requests.create usage.read cost.read playground.use models.call'),
    ('analyst', 'organization.read projects.read models.read prices.read usage.read cost.read alerts.read'),
    ('auditor', 'organization.read members.read projects.read audit.read providers.read models.read prices.read routes.read keys.read limits.read budgets.read stops.read access_requests.read usage.read cost.read alerts.read settings.read'),
    ('service_account', 'models.call'),
    ('prompt_reader', 'prompts.read')
  ) as starting_roles (role_code, permissions);
