"""Providers and the change of a secret (step 1.14).

The catalog of models comes in step 1.15. Accounts need their provider first, so the list starts here. A copy that
already has one of these, such as the test model from the example data, keeps its own.

A replaced secret stays readable for ten minutes, for the calls still running with it. replaced_at says when that
started, and Control finds the ones that are due through one function, which shows no more than where they are.

Revision ID: 0007
"""

from alembic import op

PROVIDERS = """insert into catalog.providers (code, name) values
  ('test-model',       'Test model'),
  ('openai',           'OpenAI'),
  ('anthropic',        'Anthropic'),
  ('azure-foundry',    'Azure Foundry'),
  ('amazon-bedrock',   'Amazon Bedrock'),
  ('amazon-sagemaker', 'Amazon SageMaker'),
  ('own-server',       'Our own server')
on conflict (code) do nothing"""

DUE = """create function gateway.credentials_due(cutoff timestamptz)
returns table (organization_id uuid, id uuid)
language sql stable security definer set search_path = pg_catalog, pg_temp as $$
  select c.organization_id, c.id from gateway.credential_versions c
  where c.status = 'previous' and c.replaced_at <= cutoff
$$;"""

revision = "0007"
down_revision = "0006"


def upgrade() -> None:
    op.execute(PROVIDERS)
    op.execute("alter table gateway.credential_versions add column replaced_at timestamptz")
    op.execute(
        "alter table gateway.credential_versions add constraint previous_says_since_when"
        " check (status <> 'previous' or replaced_at is not null)"
    )
    op.execute(DUE)
    op.execute("revoke execute on function gateway.credentials_due(timestamptz) from public")
    op.execute("grant execute on function gateway.credentials_due(timestamptz) to app_control")


def downgrade() -> None:
    op.execute("drop function gateway.credentials_due(timestamptz)")
    op.execute("alter table gateway.credential_versions drop constraint previous_says_since_when")
    op.execute("alter table gateway.credential_versions drop column replaced_at")
    # Only providers nothing uses: a provider with accounts or models stays.
    op.execute(
        "delete from catalog.providers p where p.code in ('openai','anthropic','azure-foundry','amazon-bedrock',"
        "'amazon-sagemaker','own-server') and not exists (select from gateway.provider_subscriptions s"
        " where s.provider_id = p.id) and not exists (select from catalog.models m where m.provider_id = p.id)"
    )
