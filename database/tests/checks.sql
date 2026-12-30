-- Tries to break the main rules of the design. Changes nothing: everything is rolled back.
-- Run on an empty database that has schema.sql:  psql -v ON_ERROR_STOP=1 -d <database> -f checks.sql
\set QUIET on
\pset format unaligned
\pset tuples_only on
begin;

create temp table results (n serial, check_name text, passed boolean, note text);
grant all on results to public; grant usage on sequence results_n_seq to public;

-- Passes only when the statement is refused for the expected reason.
create function pg_temp.must_fail(name text, reason text, statement text) returns void language plpgsql as $$
begin
  begin execute statement;
  exception when others then
    insert into results(check_name, passed, note) values (name, sqlerrm ilike '%'||reason||'%', sqlerrm); return;
  end;
  insert into results(check_name, passed, note) values (name, false, 'was accepted');
end $$;
create function pg_temp.must_be(name text, ok boolean) returns void language sql as
$$ insert into results(check_name, passed) values (name, coalesce(ok, false)) $$;
-- How many rows a statement changed, as the role running it.
create function pg_temp.rows_changed(statement text) returns bigint language plpgsql as $$
declare n bigint; begin execute statement; get diagnostics n = row_count; return n; end $$;

-- Two customers, A and B ----------------------------------------------------
insert into ops.region values (true,'uae','uae.example.com','Asia/Dubai','AED');
insert into ops.approved_locations values ('uae-1','UAE data centre', now(), 'https://example.com');
insert into identity.users(id, display_name, contact_email, status) values
 ('a0000000-0000-0000-0000-000000000001','Ann','ann@a.example','active'),
 ('a0000000-0000-0000-0000-000000000002','Alex','alex@a.example','active'),
 ('b0000000-0000-0000-0000-000000000001','Bea','bea@b.example','active');
insert into tenancy.organizations(id,name,slug) values
 ('aaaaaaaa-0000-0000-0000-000000000000','A','a'), ('bbbbbbbb-0000-0000-0000-000000000000','B','b');
insert into tenancy.organization_members(organization_id,user_id) values
 ('aaaaaaaa-0000-0000-0000-000000000000','a0000000-0000-0000-0000-000000000001'),
 ('aaaaaaaa-0000-0000-0000-000000000000','a0000000-0000-0000-0000-000000000002'),
 ('bbbbbbbb-0000-0000-0000-000000000000','b0000000-0000-0000-0000-000000000001');
insert into tenancy.projects(organization_id,id,name,owner_id) values
 ('aaaaaaaa-0000-0000-0000-000000000000','aaaaaaaa-0000-0000-0000-0000000000a1','A1','a0000000-0000-0000-0000-000000000001'),
 ('bbbbbbbb-0000-0000-0000-000000000000','bbbbbbbb-0000-0000-0000-0000000000b1','B1','b0000000-0000-0000-0000-000000000001');
insert into catalog.providers(id,code,name) values ('c0000000-0000-0000-0000-000000000001','p','P');
insert into catalog.models(id,provider_id,name,made_by,kind) values
 ('d0000000-0000-0000-0000-000000000001','c0000000-0000-0000-0000-000000000001','model-1','M','chat'),
 ('d0000000-0000-0000-0000-000000000002','c0000000-0000-0000-0000-000000000001','model-2','M','chat'),
 ('d0000000-0000-0000-0000-000000000003','c0000000-0000-0000-0000-000000000001','model-3','M','chat');
-- The platform owner allows A two of the three models.
insert into gateway.organization_models(organization_id,model_id) values
 ('aaaaaaaa-0000-0000-0000-000000000000','d0000000-0000-0000-0000-000000000001'),
 ('aaaaaaaa-0000-0000-0000-000000000000','d0000000-0000-0000-0000-000000000002');
insert into catalog.price_versions(id,model_id,valid_during,status,source,approved_by) values
 ('e0000000-0000-0000-0000-000000000001','d0000000-0000-0000-0000-000000000001','[2026-01-01,2026-07-01)','approved','x','a0000000-0000-0000-0000-000000000001'),
 ('e0000000-0000-0000-0000-000000000002','d0000000-0000-0000-0000-000000000001','[2026-07-01,)','approved','x','a0000000-0000-0000-0000-000000000001');
insert into catalog.price_versions(id,model_id,organization_id,valid_during,status,source,approved_by) values
 ('e0000000-0000-0000-0000-000000000003','d0000000-0000-0000-0000-000000000001','bbbbbbbb-0000-0000-0000-000000000000','[2026-01-01,)','proposed','contract',null);
insert into catalog.price_lines values ('e0000000-0000-0000-0000-000000000003','input_token',0,1);
update catalog.price_versions set status='approved', approved_by='b0000000-0000-0000-0000-000000000001' where source='contract';
insert into gateway.provider_subscriptions(organization_id,id,provider_id,name) values
 ('aaaaaaaa-0000-0000-0000-000000000000','aaaaaaaa-0000-0000-0000-0000000000a2','c0000000-0000-0000-0000-000000000001','S');
insert into gateway.provider_accounts(organization_id,id,subscription_id,name,connection_type,endpoint_host,owner_id) values
 ('aaaaaaaa-0000-0000-0000-000000000000','aaaaaaaa-0000-0000-0000-0000000000a3','aaaaaaaa-0000-0000-0000-0000000000a2','Acc','openai','uae.example.com','a0000000-0000-0000-0000-000000000001');
insert into gateway.deployments(organization_id,id,account_id,model_id,provider_model_name,accepts_formats,processing_location,status,approved_by) values
 ('aaaaaaaa-0000-0000-0000-000000000000','aaaaaaaa-0000-0000-0000-0000000000a4','aaaaaaaa-0000-0000-0000-0000000000a3','d0000000-0000-0000-0000-000000000001','m1','{chat_completions}','uae-1','enabled','a0000000-0000-0000-0000-000000000001'),
 ('aaaaaaaa-0000-0000-0000-000000000000','aaaaaaaa-0000-0000-0000-0000000000a5','aaaaaaaa-0000-0000-0000-0000000000a3','d0000000-0000-0000-0000-000000000002','m2','{chat_completions}','uae-1','enabled','a0000000-0000-0000-0000-000000000001');

-- Region -------------------------------------------------------------------
select pg_temp.must_fail('A model running outside the region cannot be added', 'foreign key', $$
 insert into gateway.deployments(organization_id,account_id,model_id,provider_model_name,accepts_formats,processing_location)
 values ('aaaaaaaa-0000-0000-0000-000000000000','aaaaaaaa-0000-0000-0000-0000000000a3','d0000000-0000-0000-0000-000000000001','m3','{chat_completions}','global')$$);
select pg_temp.must_fail('A database holds only one region', 'only_row', $$
 insert into ops.region values (false,'eu','eu.example.com','UTC','EUR')$$);

-- Many providers ------------------------------------------------------------
select pg_temp.must_fail('A provider account cannot work without a key', 'no_key_only_when_self_hosted', $$
 insert into gateway.provider_accounts(organization_id,subscription_id,name,connection_type,sign_in_method,endpoint_host,owner_id) values
 ('aaaaaaaa-0000-0000-0000-000000000000','aaaaaaaa-0000-0000-0000-0000000000a2','N','anthropic','private_network','x','a0000000-0000-0000-0000-000000000001')$$);
insert into gateway.provider_accounts(organization_id,subscription_id,name,connection_type,sign_in_method,is_self_hosted,endpoint_host,base_path,owner_id) values
 ('aaaaaaaa-0000-0000-0000-000000000000','aaaaaaaa-0000-0000-0000-0000000000a2','Claude','anthropic','api_key',false,'x','','a0000000-0000-0000-0000-000000000001'),
 ('aaaaaaaa-0000-0000-0000-000000000000','aaaaaaaa-0000-0000-0000-0000000000a2','Azure','azure_foundry','cloud_identity',false,'x','/openai/v1','a0000000-0000-0000-0000-000000000001'),
 ('aaaaaaaa-0000-0000-0000-000000000000','aaaaaaaa-0000-0000-0000-0000000000a2','Bedrock','bedrock','cloud_identity',false,'x','','a0000000-0000-0000-0000-000000000001'),
 ('aaaaaaaa-0000-0000-0000-000000000000','aaaaaaaa-0000-0000-0000-0000000000a2','SageMaker','sagemaker','cloud_identity',true,'x','/endpoints/e/openai/v1','a0000000-0000-0000-0000-000000000001'),
 ('aaaaaaaa-0000-0000-0000-000000000000','aaaaaaaa-0000-0000-0000-0000000000a2','Ollama','openai_compatible','private_network',true,'x','/v1','a0000000-0000-0000-0000-000000000001');
select pg_temp.must_be('Claude, Azure, Bedrock, SageMaker and Ollama accounts can all be saved', (select count(*)=6 from gateway.provider_accounts));
select pg_temp.must_fail('A deployment cannot claim an unknown request format', 'accepts_formats', $$
 insert into gateway.deployments(organization_id,account_id,model_id,provider_model_name,accepts_formats,processing_location)
 values ('aaaaaaaa-0000-0000-0000-000000000000','aaaaaaaa-0000-0000-0000-0000000000a3','d0000000-0000-0000-0000-000000000001','m4','{other}','uae-1')$$);

-- Separate customers ---------------------------------------------------------
select pg_temp.must_be('Every customer table is protected by row-level security', not exists (
 select from pg_class c join pg_namespace n on n.oid=c.relnamespace join pg_attribute a on a.attrelid=c.oid and a.attname='organization_id'
 where c.relkind='r' and n.nspname in ('tenancy','catalog','gateway','usage','ops') and not c.relrowsecurity));
select pg_temp.must_be('Every link between customer tables includes the organization', not exists (
 select from pg_constraint k
 join pg_attribute a on a.attrelid=k.conrelid and a.attname='organization_id'
 join pg_attribute b on b.attrelid=k.confrelid and b.attname='organization_id'
 where k.contype='f' and k.connamespace::regnamespace::text in ('tenancy','catalog','gateway','usage','ops')
 -- Prices are the one exception: public prices belong to no customer.
 and k.confrelid <> 'catalog.price_versions'::regclass
 and not a.attnum = any(k.conkey)));
select pg_temp.must_fail('A key cannot point at another customer''s project', 'foreign key', $$
 insert into gateway.api_keys(organization_id,project_id,user_id,name,key_prefix,last_four,key_hash,created_by,expires_at)
 values ('aaaaaaaa-0000-0000-0000-000000000000','bbbbbbbb-0000-0000-0000-0000000000b1','a0000000-0000-0000-0000-000000000001','k','gw_','abcd',sha256('k'),'a0000000-0000-0000-0000-000000000001',now()+interval '90 days')$$);
set local role app_control;
select pg_temp.must_be('With no organization set, nothing is visible', (select count(*)=0 from tenancy.projects));
set local app.organization_id = 'aaaaaaaa-0000-0000-0000-000000000000';
select pg_temp.must_be('A sees only its own projects', (select count(*)=1 and min(name)='A1' from tenancy.projects));
select pg_temp.must_be('A sees only its own people', (select count(*)=2 from identity.users));
select pg_temp.must_be('A sees public prices but not B''s contract price', (select count(*)=2 from catalog.price_versions) and (select count(*)=0 from catalog.price_lines));
select pg_temp.must_fail('A cannot write into B', 'row-level security', $$
 insert into tenancy.projects(organization_id,name,owner_id) values ('bbbbbbbb-0000-0000-0000-000000000000','X','b0000000-0000-0000-0000-000000000001')$$);

update tenancy.organizations set name='A2';
select pg_temp.must_be('An admin can rename only its own organization', (select count(*)=1 and min(name)='A2' from tenancy.organizations));
insert into catalog.price_versions(id,model_id,organization_id,valid_during,source,proposed_by) values
 ('e0000000-0000-0000-0000-000000000009','d0000000-0000-0000-0000-000000000002','aaaaaaaa-0000-0000-0000-000000000000','[2026-01-01,)','contract of A','a0000000-0000-0000-0000-000000000001');
insert into catalog.price_lines values ('e0000000-0000-0000-0000-000000000009','input_token',0,1);
select pg_temp.must_fail('A customer cannot add a public price', 'row-level security', $$
 insert into catalog.price_versions(model_id,valid_during,source) values ('d0000000-0000-0000-0000-000000000002','[2026-01-01,)','x')$$);

-- Teams -------------------------------------------------------------------------
insert into tenancy.projects(organization_id,id,name,owner_id) values
 ('aaaaaaaa-0000-0000-0000-000000000000','aaaaaaaa-0000-0000-0000-0000000000c1','A-other','a0000000-0000-0000-0000-000000000001');
insert into tenancy.teams(organization_id,id,project_id,name) values
 ('aaaaaaaa-0000-0000-0000-000000000000','aaaaaaaa-0000-0000-0000-0000000000d1','aaaaaaaa-0000-0000-0000-0000000000a1','Search team'),
 ('aaaaaaaa-0000-0000-0000-000000000000','aaaaaaaa-0000-0000-0000-0000000000d2','aaaaaaaa-0000-0000-0000-0000000000c1','Other team');
insert into gateway.budgets(organization_id,project_id,team_id,time_zone,amount_usd) values
 ('aaaaaaaa-0000-0000-0000-000000000000','aaaaaaaa-0000-0000-0000-0000000000a1',null,'Asia/Dubai',1000),
 ('aaaaaaaa-0000-0000-0000-000000000000','aaaaaaaa-0000-0000-0000-0000000000a1','aaaaaaaa-0000-0000-0000-0000000000d1','Asia/Dubai',200);
select pg_temp.must_be('A project and a team inside it can each have a budget', (select count(*)=2 from gateway.budgets));
select pg_temp.must_fail('A team budget must name the team''s own project', 'foreign key', $$
 insert into gateway.budgets(organization_id,project_id,team_id,time_zone,amount_usd) values
 ('aaaaaaaa-0000-0000-0000-000000000000','aaaaaaaa-0000-0000-0000-0000000000a1','aaaaaaaa-0000-0000-0000-0000000000d2','UTC',1)$$);
select pg_temp.must_fail('A team budget cannot leave the project out', 'names_its_project', $$
 insert into gateway.budgets(organization_id,team_id,time_zone,amount_usd) values
 ('aaaaaaaa-0000-0000-0000-000000000000','aaaaaaaa-0000-0000-0000-0000000000d1','UTC',1)$$);
select pg_temp.must_fail('A key cannot count for a team in another project', 'foreign key', $$
 insert into gateway.api_keys(organization_id,project_id,team_id,user_id,name,key_prefix,last_four,key_hash,created_by,expires_at)
 values ('aaaaaaaa-0000-0000-0000-000000000000','aaaaaaaa-0000-0000-0000-0000000000a1','aaaaaaaa-0000-0000-0000-0000000000d2','a0000000-0000-0000-0000-000000000001','k','gw_','abcd',sha256('k2'),'a0000000-0000-0000-0000-000000000001',now()+interval '90 days')$$);
update tenancy.organizations set default_language='ar';
select pg_temp.must_be('An organization can choose Arabic as its default language', (select default_language='ar' from tenancy.organizations));

-- Secrets and prompts ----------------------------------------------------------
select pg_temp.must_fail('The admin website cannot read passwords', 'permission denied', 'select * from identity.password_logins');
select pg_temp.must_fail('The admin website cannot read sessions', 'permission denied', 'select * from identity.refresh_tokens');
select pg_temp.must_fail('The admin website cannot read authenticator apps', 'permission denied', 'select * from identity.second_factors');
select pg_temp.must_fail('The admin website cannot read recovery codes', 'permission denied', 'select * from identity.recovery_codes');
select pg_temp.must_fail('The admin website cannot read setup links', 'permission denied', 'select * from identity.setup_links');
reset role; set local role app_sign_in;
select pg_temp.must_fail('Sign-in cannot change a role, only add or remove one', 'permission denied', 'update tenancy.role_assignments set role_code = role_code');
reset role;
insert into tenancy.role_assignments(organization_id,user_id,role_code,from_microsoft,expires_at) values
 ('aaaaaaaa-0000-0000-0000-000000000000','a0000000-0000-0000-0000-000000000001','analyst',false,null),
 ('aaaaaaaa-0000-0000-0000-000000000000','a0000000-0000-0000-0000-000000000001','auditor',true,null),
 ('aaaaaaaa-0000-0000-0000-000000000000','a0000000-0000-0000-0000-000000000002','analyst',false,now() - interval '1 day');
set local role app_sign_in;
select pg_temp.must_be('Sign-in cannot remove a role a person gave',
 pg_temp.rows_changed($$delete from tenancy.role_assignments where role_code = 'analyst' and expires_at is null$$) = 0);
select pg_temp.must_be('Sign-in can remove a role from Microsoft',
 pg_temp.rows_changed($$delete from tenancy.role_assignments where role_code = 'auditor'$$) = 1);
select pg_temp.must_be('Sign-in can remove a role that ran out',
 pg_temp.rows_changed($$delete from tenancy.role_assignments where role_code = 'analyst' and expires_at is not null$$) = 1);
reset role;
delete from tenancy.role_assignments where role_code = 'analyst';
insert into tenancy.organization_domains(organization_id, domain, verified_at) values
 ('bbbbbbbb-0000-0000-0000-000000000000', 'two.example', now()),
 ('aaaaaaaa-0000-0000-0000-000000000000', 'two.example', null);
select pg_temp.must_be('Several organizations may add a domain before it is proved',
 (select count(*) = 2 from tenancy.organization_domains where domain = 'two.example'));
select pg_temp.must_fail('A domain cannot be proved by two organizations', 'one_proved_owner', $$
 update tenancy.organization_domains set verified_at = now() where domain = 'two.example' and verified_at is null$$);
delete from tenancy.organization_domains where domain = 'two.example';
-- Organizations and invitations (step 1.09)
set local role app_platform;
select pg_temp.must_be('A new organization''s first invitation can be added with it',
 pg_temp.rows_changed($$insert into tenancy.invitations(organization_id,email,role_code,token_hash,invited_by,expires_at) values
 ('aaaaaaaa-0000-0000-0000-000000000000','first@a.example','organization_admin',sha256('first'),'a0000000-0000-0000-0000-000000000001',now()+interval '7 days')$$) = 1);
select pg_temp.must_fail('The platform login cannot change or remove an invitation', 'permission denied',
 'update tenancy.invitations set cancelled_at = now()');
reset role; set local role app_sign_in;
select pg_temp.must_be('Accepting an invitation can put the person in its team',
 pg_temp.rows_changed($$insert into tenancy.team_members(organization_id,team_id,user_id) values
 ('aaaaaaaa-0000-0000-0000-000000000000','aaaaaaaa-0000-0000-0000-0000000000d2','a0000000-0000-0000-0000-000000000001')
 on conflict do nothing$$) = 1);
select pg_temp.must_fail('Sign-in cannot take anyone out of a team', 'permission denied', 'delete from tenancy.team_members');
reset role;
select pg_temp.must_fail('Only a link that confirms an address carries an invitation', 'invitation_only_to_confirm', $$
 insert into identity.one_time_tokens(token_hash,user_id,purpose,expires_at,invitation_id)
 select sha256('reset'),'a0000000-0000-0000-0000-000000000001','reset_password',now()+interval '1 hour',id
 from tenancy.invitations where email = 'first@a.example'$$);
delete from tenancy.invitations where email = 'first@a.example';
set local role app_control;
select pg_temp.must_fail('The admin website cannot read prompts', 'permission denied', 'select * from usage.request_contents');
reset role; set local role app_reporting;
select pg_temp.must_fail('Dashboards cannot read prompts', 'permission denied', 'select * from usage.request_contents');
select pg_temp.must_fail('Dashboards cannot read credentials', 'permission denied', 'select * from gateway.credential_versions');
select pg_temp.must_fail('Dashboards cannot change anything', 'permission denied', 'delete from usage.requests');
reset role;
select pg_temp.must_fail('A password must be stored as an Argon2id hash', 'password_hash', $$
 insert into identity.password_logins(user_id,login_email,password_hash) values ('a0000000-0000-0000-0000-000000000001','ann@a.example','secret')$$);

select pg_temp.must_fail('Only a link to confirm an address carries a password', 'one_time_tokens_check', $$
 insert into identity.one_time_tokens(token_hash,user_id,purpose,expires_at,password_hash) values
 (sha256('r1'),'a0000000-0000-0000-0000-000000000001','reset_password',now()+interval '1 hour','$argon2id$v=19$m=47104,t=1,p=1$c2FsdA$aGFzaA')$$);
select pg_temp.must_fail('A link carries a password only as an Argon2id hash', 'one_time_tokens_check', $$
 insert into identity.one_time_tokens(token_hash,user_id,purpose,expires_at,password_hash) values
 (sha256('v1'),'a0000000-0000-0000-0000-000000000001','verify_email',now()+interval '1 hour','secret')$$);

-- Sign-in -----------------------------------------------------------------------
insert into identity.sessions(id,user_id,sign_in_method,expires_at) values
 ('f0000000-0000-0000-0000-000000000001','a0000000-0000-0000-0000-000000000001','password',now()+interval '1 day');
insert into identity.refresh_tokens(token_hash,session_id,expires_at) values (sha256('t1'),'f0000000-0000-0000-0000-000000000001',now()+interval '1 day');
select pg_temp.must_fail('A session has only one unused refresh token', 'duplicate key', $$
 insert into identity.refresh_tokens(token_hash,session_id,expires_at) values (sha256('t2'),'f0000000-0000-0000-0000-000000000001',now()+interval '1 day')$$);

-- Approvals and stops --------------------------------------------------------------
insert into tenancy.access_requests(organization_id,id,project_id,requested_by,kind,details,reason) values
 ('aaaaaaaa-0000-0000-0000-000000000000','f0000000-0000-0000-0000-0000000000aa','aaaaaaaa-0000-0000-0000-0000000000a1','a0000000-0000-0000-0000-000000000001','model','{}','need');
select pg_temp.must_fail('Nobody can approve their own request', 'nobody_approves', $$
 insert into tenancy.access_request_decisions(organization_id,request_id,requested_by,decided_by,decision) values
 ('aaaaaaaa-0000-0000-0000-000000000000','f0000000-0000-0000-0000-0000000000aa','a0000000-0000-0000-0000-000000000001','a0000000-0000-0000-0000-000000000001','approve')$$);
select pg_temp.must_fail('Nor by naming someone else as the requester', 'foreign key', $$
 insert into tenancy.access_request_decisions(organization_id,request_id,requested_by,decided_by,decision) values
 ('aaaaaaaa-0000-0000-0000-000000000000','f0000000-0000-0000-0000-0000000000aa','a0000000-0000-0000-0000-000000000002','a0000000-0000-0000-0000-000000000001','approve')$$);
insert into gateway.emergency_stops(organization_id,model_id,reason,is_security,started_by) values
 ('aaaaaaaa-0000-0000-0000-000000000000','d0000000-0000-0000-0000-000000000001','leak',true,'a0000000-0000-0000-0000-000000000001');
select pg_temp.must_fail('Lifting a security stop needs a second person', 'second_person', $$
 update gateway.emergency_stops set lifted_by=started_by, lifted_at=now()$$);

select pg_temp.must_fail('Permission to read prompts always has an end date', 'prompt_reading_ends', $$
 insert into tenancy.role_assignments(organization_id,user_id,role_code) values
 ('aaaaaaaa-0000-0000-0000-000000000000','a0000000-0000-0000-0000-000000000001','prompt_reader')$$);
select pg_temp.must_be('Only the prompt reader role can read prompts',
 (select array_agg(role_code)='{prompt_reader}' from tenancy.role_permissions where permission='prompts.read'));
select pg_temp.must_be('Auditors and analysts can only read',
 (select bool_and(permission like '%.read') from tenancy.role_permissions where role_code in ('auditor','analyst')));
select pg_temp.must_be('Service accounts can only call models',
 (select array_agg(permission)='{models.call}' from tenancy.role_permissions where role_code='service_account'));

-- Prices ------------------------------------------------------------------------------
select pg_temp.must_fail('Two approved prices cannot cover the same day', 'one_price_at_a_time', $$
 insert into catalog.price_versions(model_id,valid_during,status,source,approved_by) values
 ('d0000000-0000-0000-0000-000000000001','[2026-06-01,2026-08-01)','approved','x','a0000000-0000-0000-0000-000000000001')$$);
select pg_temp.must_fail('An approved price cannot be edited', 'cannot be changed', 'update catalog.price_lines set usd_per_million=2');
select pg_temp.must_fail('An approved price cannot be moved to an earlier start', 'cannot be changed', $$
 update catalog.price_versions set valid_during='[2025-01-01,)' where source='contract'$$);
update catalog.price_versions set valid_during='[2026-01-01,2027-01-01)' where source='contract';
select pg_temp.must_be('An approved price can be ended', (select upper(valid_during)='2027-01-01' from catalog.price_versions where source='contract'));

-- One failed attempt, then a fallback that worked ----------------------------------------
set local role app_worker; set local app.organization_id = 'aaaaaaaa-0000-0000-0000-000000000000';
insert into usage.requests(organization_id,id,project_id,team_id,user_id,kind,source,api_format,gateway_environment,requested_name,outcome,gateway_status,
  started_at,total_ms,attempt_count,input_tokens,output_tokens,cost_usd,run_id) values
 ('aaaaaaaa-0000-0000-0000-000000000000','10000000-0000-0000-0000-000000000001','aaaaaaaa-0000-0000-0000-0000000000a1','aaaaaaaa-0000-0000-0000-0000000000d1','a0000000-0000-0000-0000-000000000001',
  'chat','api','chat_completions','production','chat-default','success',200,now(),900,2,100,50,0.0003,'r1');
insert into usage.requests(organization_id,id,project_id,kind,source,api_format,gateway_environment,requested_name,outcome,gateway_status,started_at,total_ms,attempt_count,run_id)
 values ('aaaaaaaa-0000-0000-0000-000000000000','10000000-0000-0000-0000-000000000001','aaaaaaaa-0000-0000-0000-0000000000a1','chat','api','chat_completions','production','x','success',200,now(),1,1,'r1')
 on conflict (id) do nothing;
insert into usage.attempts(organization_id,id,request_id,attempt_number,stage,deployment_id,processing_location,succeeded,provider_status,error_type,started_at,model_ms,cost_usd) values
 ('aaaaaaaa-0000-0000-0000-000000000000','20000000-0000-0000-0000-000000000001','10000000-0000-0000-0000-000000000001',1,'first','aaaaaaaa-0000-0000-0000-0000000000a4','uae-1',false,404,'model_retired',now(),80,0),
 ('aaaaaaaa-0000-0000-0000-000000000000','20000000-0000-0000-0000-000000000002','10000000-0000-0000-0000-000000000001',2,'fallback','aaaaaaaa-0000-0000-0000-0000000000a5','uae-1',true,200,null,now(),800,0.0003);
insert into usage.cost_lines values
 ('aaaaaaaa-0000-0000-0000-000000000000','20000000-0000-0000-0000-000000000002','input_token',100,0.0001),
 ('aaaaaaaa-0000-0000-0000-000000000000','20000000-0000-0000-0000-000000000002','output_token',50,0.0002);
reset role; set local role app_reporting;
select pg_temp.must_be('A rescued request counts as one success and two attempts, even if delivered twice',
 (select count(*)=1 and bool_and(outcome='success') from usage.requests) and (select count(*)=2 from usage.attempts));
select pg_temp.must_be('Cost lines, attempts and request add up to the same total',
 (select sum(cost_usd) from usage.cost_lines)=(select sum(cost_usd) from usage.attempts) and (select sum(cost_usd) from usage.attempts)=(select sum(cost_usd) from usage.requests));
select pg_temp.must_be('A team''s report shows its own spending', (select sum(cost_usd)=0.0003 from usage.requests where team_id='aaaaaaaa-0000-0000-0000-0000000000d1'));
reset role;

-- Audit log ----------------------------------------------------------------------------------
set local role app_control;
insert into ops.audit_events(organization_id,position,actor_kind,action,is_write,resource_kind,previous_hash,entry_hash)
 select 'aaaaaaaa-0000-0000-0000-000000000000',0,'system','test.'||g,true,'test','','' from generate_series(1,5) g;
select pg_temp.must_fail('The admin website cannot edit the audit log', 'permission denied', 'update ops.audit_events set action=''x''');
reset role;
select pg_temp.must_fail('Even the database owner is refused by default', 'cannot be changed', 'delete from ops.audit_events');
select pg_temp.must_be('An untouched audit log is reported as intact', (select count(*)=0 from ops.first_broken_audit_entry('aaaaaaaa-0000-0000-0000-000000000000')));
alter table ops.audit_events disable trigger no_change;
update ops.audit_events set reason='changed later' where position=3;
select pg_temp.must_be('A forced change is found at the right entry', (select broken_position=3 from ops.first_broken_audit_entry('aaaaaaaa-0000-0000-0000-000000000000')));
update ops.audit_events set reason=null where position=3; delete from ops.audit_events where position=2;
select pg_temp.must_be('A removed entry is found', (select broken_position=3 from ops.first_broken_audit_entry('aaaaaaaa-0000-0000-0000-000000000000')));
alter table ops.audit_events enable trigger no_change;

-- Design corrections of step 1.01 (C1 to C21) ----------------------------------------------------
-- Safe start values
select pg_temp.must_be('A project''s standard output limit starts at 8,000 tokens (C1)', (select bool_and(default_max_output_tokens=8000) from tenancy.projects));
select pg_temp.must_fail('A standard output limit must be above zero (C1)', 'default_max_output_tokens', 'update tenancy.projects set default_max_output_tokens=0');
select pg_temp.must_be('A budget moves to its cheaper route from 80% (C3)', (select bool_and(cheaper_route_from_percent=80) from gateway.budgets));
select pg_temp.must_fail('The cheaper-route percentage stays between 1 and 100 (C3)', 'cheaper_route_from_percent', 'update gateway.budgets set cheaper_route_from_percent=101');
select pg_temp.must_be('A new organization allows email sign-in and needs the second step from everyone (C14)',
 (select bool_and(allow_email_sign_in and require_second_factor) from tenancy.organizations));
select pg_temp.must_be('Nobody gets release notes by email until they ask (C18)', (select bool_and(not release_notes_email) from identity.users));
update tenancy.projects set content_logging='failed' where name='A1';
select pg_temp.must_be('A project can save failed requests only (C21)', (select content_logging='failed' from tenancy.projects where name='A1'));
set local role app_control; set local app.organization_id = 'aaaaaaaa-0000-0000-0000-000000000000';
update tenancy.organizations set require_second_factor=false, allow_email_sign_in=false;
select pg_temp.must_be('An admin can change the ways to sign in (C14)', (select not require_second_factor and not allow_email_sign_in from tenancy.organizations));
reset role;

-- C2: routes a project may call
insert into gateway.routes(organization_id,id,name) values
 ('aaaaaaaa-0000-0000-0000-000000000000','30000000-0000-0000-0000-000000000001','chat-default');
insert into gateway.project_routes(organization_id,project_id,route_id) values
 ('aaaaaaaa-0000-0000-0000-000000000000','aaaaaaaa-0000-0000-0000-0000000000a1','30000000-0000-0000-0000-000000000001');
select pg_temp.must_fail('A project cannot be given another customer''s route (C2)', 'foreign key', $$
 insert into gateway.project_routes(organization_id,project_id,route_id) values
 ('aaaaaaaa-0000-0000-0000-000000000000','bbbbbbbb-0000-0000-0000-0000000000b1','30000000-0000-0000-0000-000000000001')$$);

-- C4, C13: signed settings versions and kinds of backup
select pg_temp.must_fail('A published settings version must carry a signature (C4)', 'signature', $$
 insert into ops.settings_releases(organization_id,version,snapshot,checksum,signing_key_name) values
 ('aaaaaaaa-0000-0000-0000-000000000000',1,'{}',sha256('v1'),'settings-key-1')$$);
insert into ops.settings_releases(organization_id,version,snapshot,checksum,signature,signing_key_name) values
 ('aaaaaaaa-0000-0000-0000-000000000000',1,'{}',sha256('v1'),sha256('signed v1'),'settings-key-1');
insert into ops.settings_releases(organization_id,version,snapshot,checksum,signature,signing_key_name,kind) values
 ('aaaaaaaa-0000-0000-0000-000000000000',2,'{}',sha256('v2'),sha256('signed v2'),'settings-key-1','nightly'),
 ('aaaaaaaa-0000-0000-0000-000000000000',3,'{}',sha256('v3'),sha256('signed v3'),'settings-key-1','manual');
select pg_temp.must_be('A backup is marked as automatic, nightly or manual (C13)',
 (select array_agg(kind order by version)='{automatic,nightly,manual}' from ops.settings_releases));
select pg_temp.must_fail('A backup cannot have an unknown kind (C13)', 'kind', $$
 update ops.settings_releases set kind='weekly' where version=1$$);

-- C5: an invitation can name a team
select pg_temp.must_fail('An invitation''s team must be in the invitation''s project (C5)', 'foreign key', $$
 insert into tenancy.invitations(organization_id,email,role_code,project_id,team_id,token_hash,invited_by,expires_at) values
 ('aaaaaaaa-0000-0000-0000-000000000000','noor@a.example','developer','aaaaaaaa-0000-0000-0000-0000000000a1','aaaaaaaa-0000-0000-0000-0000000000d2',sha256('i1'),'a0000000-0000-0000-0000-000000000001',now()+interval '7 days')$$);
select pg_temp.must_fail('An invitation to a team names its project (C5)', 'team_names_its_project', $$
 insert into tenancy.invitations(organization_id,email,role_code,team_id,token_hash,invited_by,expires_at) values
 ('aaaaaaaa-0000-0000-0000-000000000000','noor@a.example','analyst','aaaaaaaa-0000-0000-0000-0000000000d1',sha256('i2'),'a0000000-0000-0000-0000-000000000001',now()+interval '7 days')$$);
insert into tenancy.invitations(organization_id,email,role_code,project_id,team_id,token_hash,invited_by,expires_at) values
 ('aaaaaaaa-0000-0000-0000-000000000000','noor@a.example','developer','aaaaaaaa-0000-0000-0000-0000000000a1','aaaaaaaa-0000-0000-0000-0000000000d1',sha256('i3'),'a0000000-0000-0000-0000-000000000001',now()+interval '7 days');
select pg_temp.must_be('An invitation can name the team that pays (C5)', (select count(*)=1 from tenancy.invitations where team_id is not null));

-- C6: tag rules
insert into usage.tag_rules(organization_id,kind,level,changed_by) values
 ('aaaaaaaa-0000-0000-0000-000000000000','platform','warning','a0000000-0000-0000-0000-000000000001');
insert into usage.tag_rules(organization_id,kind,environment,level,required_from,changed_by) values
 ('aaaaaaaa-0000-0000-0000-000000000000','api_operation','production','required','2027-01-11','a0000000-0000-0000-0000-000000000001');
select pg_temp.must_fail('A required tag has a start date, so owners get time to change (C6)', 'required_has_a_start_date', $$
 insert into usage.tag_rules(organization_id,kind,level,changed_by) values
 ('aaaaaaaa-0000-0000-0000-000000000000','agent','required','a0000000-0000-0000-0000-000000000001')$$);
select pg_temp.must_fail('A tag has one rule for each project and environment (C6)', 'duplicate key', $$
 insert into usage.tag_rules(organization_id,kind,level,changed_by) values
 ('aaaaaaaa-0000-0000-0000-000000000000','platform','optional','a0000000-0000-0000-0000-000000000001')$$);

-- C7: an alert rule has several channels and recipients
insert into ops.notification_channels(organization_id,id,kind,name) values
 ('aaaaaaaa-0000-0000-0000-000000000000','30000000-0000-0000-0000-000000000011','email','Email'),
 ('aaaaaaaa-0000-0000-0000-000000000000','30000000-0000-0000-0000-000000000012','teams','Teams');
insert into ops.alert_rules(organization_id,id,name,measure,comparison,threshold,window_minutes) values
 ('aaaaaaaa-0000-0000-0000-000000000000','30000000-0000-0000-0000-000000000013','Many failures','failed_share','above',5,15);
insert into ops.alert_rule_channels(organization_id,rule_id,channel_id) values
 ('aaaaaaaa-0000-0000-0000-000000000000','30000000-0000-0000-0000-000000000013','30000000-0000-0000-0000-000000000011'),
 ('aaaaaaaa-0000-0000-0000-000000000000','30000000-0000-0000-0000-000000000013','30000000-0000-0000-0000-000000000012');
insert into ops.alert_rule_recipients(organization_id,rule_id,kind,role_code) values
 ('aaaaaaaa-0000-0000-0000-000000000000','30000000-0000-0000-0000-000000000013','role','organization_admin');
insert into ops.alert_rule_recipients(organization_id,rule_id,kind,user_id) values
 ('aaaaaaaa-0000-0000-0000-000000000000','30000000-0000-0000-0000-000000000013','person','a0000000-0000-0000-0000-000000000002');
insert into ops.alert_rule_recipients(organization_id,rule_id,kind) values
 ('aaaaaaaa-0000-0000-0000-000000000000','30000000-0000-0000-0000-000000000013','owner');
select pg_temp.must_be('An alert rule can tell several channels and people (C7)',
 (select count(*)=2 from ops.alert_rule_channels) and (select count(*)=3 from ops.alert_rule_recipients));
select pg_temp.must_fail('A recipient names a role or a person, as its kind says (C7)', 'recipient_names_one', $$
 insert into ops.alert_rule_recipients(organization_id,rule_id,kind) values
 ('aaaaaaaa-0000-0000-0000-000000000000','30000000-0000-0000-0000-000000000013','person')$$);
select pg_temp.must_fail('A rule cannot tell someone outside the organization (C7)', 'foreign key', $$
 insert into ops.alert_rule_recipients(organization_id,rule_id,kind,user_id) values
 ('aaaaaaaa-0000-0000-0000-000000000000','30000000-0000-0000-0000-000000000013','person','b0000000-0000-0000-0000-000000000001')$$);

-- C8: the platform owner sees only totals
set local role app_platform;
select pg_temp.must_be('The platform owner sees requests and cost for each organization (C8)',
 (select count(*)=2 and sum(requests)=1 and sum(cost_usd)=0.0003 from ops.organization_totals('2000-01-01','2100-01-01')));
select pg_temp.must_fail('The platform owner cannot read single requests (C8)', 'permission denied', 'select * from usage.requests');
reset role; set local role app_control;
select pg_temp.must_fail('The admin website cannot read the totals of all organizations (C8)', 'permission denied',
 $$select * from ops.organization_totals('2000-01-01','2100-01-01')$$);
reset role;

-- C9: models an organization may use
select pg_temp.must_fail('A customer can connect only models the platform owner allowed (C9)', 'foreign key', $$
 insert into gateway.deployments(organization_id,account_id,model_id,provider_model_name,accepts_formats,processing_location)
 values ('aaaaaaaa-0000-0000-0000-000000000000','aaaaaaaa-0000-0000-0000-0000000000a3','d0000000-0000-0000-0000-000000000003','m3','{chat_completions}','uae-1')$$);
select pg_temp.must_fail('A project can get only models its organization may use (C9)', 'foreign key', $$
 insert into gateway.project_models(organization_id,project_id,model_id) values
 ('aaaaaaaa-0000-0000-0000-000000000000','aaaaaaaa-0000-0000-0000-0000000000a1','d0000000-0000-0000-0000-000000000003')$$);
set local role app_control;
select pg_temp.must_fail('Organization admins cannot widen their own model list (C9)', 'permission denied', $$
 insert into gateway.organization_models(organization_id,model_id) values
 ('aaaaaaaa-0000-0000-0000-000000000000','d0000000-0000-0000-0000-000000000003')$$);
reset role; set local role app_platform;
insert into gateway.organization_models(organization_id,model_id) values
 ('aaaaaaaa-0000-0000-0000-000000000000','d0000000-0000-0000-0000-000000000003');
reset role;
select pg_temp.must_be('The platform owner can allow another model (C9)', (select count(*)=3 from gateway.organization_models));

-- C10: the first-setup link
insert into identity.setup_links(token_hash,expires_at) values (sha256('setup-1'), now()+interval '1 hour');
select pg_temp.must_fail('A first-setup link works for one hour at most (C10)', 'setup_link_works_one_hour', $$
 update identity.setup_links set expires_at=now()+interval '2 hours'$$);
select pg_temp.must_fail('Only one first-setup link is open at a time (C10)', 'duplicate key', $$
 insert into identity.setup_links(token_hash,expires_at) values (sha256('setup-2'), now()+interval '30 minutes')$$);
select pg_temp.must_fail('A used first-setup link names the owner it created (C10)', 'used_by_its_owner', $$
 update identity.setup_links set used_at=now()$$);
set local role app_control;
select pg_temp.must_fail('The admin website cannot read first-setup links (C10)', 'permission denied', 'select * from identity.setup_links');
reset role;

-- C11: tested abilities and the preview state
insert into gateway.deployments(organization_id,id,account_id,model_id,provider_model_name,accepts_formats,processing_location,status) values
 ('aaaaaaaa-0000-0000-0000-000000000000','30000000-0000-0000-0000-000000000021','aaaaaaaa-0000-0000-0000-0000000000a3','d0000000-0000-0000-0000-000000000002','m2-new','{chat_completions}','uae-1','preview');
select pg_temp.must_be('A new model can start as a preview (C11)', (select status='preview' from gateway.deployments where provider_model_name='m2-new'));
insert into gateway.ability_tests(organization_id,deployment_id,ability,result,details) values
 ('aaaaaaaa-0000-0000-0000-000000000000','30000000-0000-0000-0000-000000000021','tools','works','{"at_once": 1}');
select pg_temp.must_fail('An ability test has a known result (C11)', 'result', $$
 insert into gateway.ability_tests(organization_id,deployment_id,ability,result) values
 ('aaaaaaaa-0000-0000-0000-000000000000','30000000-0000-0000-0000-000000000021','images','maybe')$$);

-- C12: the yearly check decides for each person
insert into tenancy.access_reviews(organization_id,id,name,reviewer_id,due_at) values
 ('aaaaaaaa-0000-0000-0000-000000000000','30000000-0000-0000-0000-000000000031','Yearly check','a0000000-0000-0000-0000-000000000001',now()+interval '30 days');
insert into tenancy.access_review_items(organization_id,review_id,subject_kind,subject_id,description,user_id) values
 ('aaaaaaaa-0000-0000-0000-000000000000','30000000-0000-0000-0000-000000000031','role_assignment','30000000-0000-0000-0000-000000000032','Developer','a0000000-0000-0000-0000-000000000002');
insert into tenancy.access_review_items(organization_id,review_id,subject_kind,subject_id,description,user_id,reviewer_id) values
 ('aaaaaaaa-0000-0000-0000-000000000000','30000000-0000-0000-0000-000000000031','role_assignment','30000000-0000-0000-0000-000000000033','Organization admin','a0000000-0000-0000-0000-000000000001','a0000000-0000-0000-0000-000000000002');
select pg_temp.must_be('A review lists each item under its person, with another reviewer where needed (C12)',
 (select count(distinct user_id)=2 and count(reviewer_id)=1 from tenancy.access_review_items));
select pg_temp.must_fail('Nobody decides about their own access (C12)', 'nobody_decides_about_themselves', $$
 update tenancy.access_review_items set decision='keep', decided_by=user_id, decided_at=now() where description='Organization admin'$$);
select pg_temp.must_fail('Nobody is named to review themselves (C12)', 'nobody_reviews_themselves', $$
 update tenancy.access_review_items set reviewer_id=user_id where description='Developer'$$);
select pg_temp.must_fail('A decision names who made it (C12)', 'decision_names_who_decided', $$
 update tenancy.access_review_items set decision='keep' where description='Developer'$$);

-- C15: emergency accounts, for platform owners only
insert into identity.platform_owners(user_id,is_emergency_account) values ('a0000000-0000-0000-0000-000000000002',true);
select pg_temp.must_be('Emergency accounts show only name, last use and second step (C15)',
 (select proargnames from pg_proc where oid='ops.emergency_accounts()'::regprocedure)='{user_id,display_name,last_used_at,has_second_factor}');
set local role app_platform;
select pg_temp.must_be('The platform owner sees the emergency accounts (C15)', (select count(*)=1 from ops.emergency_accounts()));
reset role; set local role app_control;
select pg_temp.must_fail('The admin website cannot list emergency accounts (C15)', 'permission denied', 'select * from ops.emergency_accounts()');
reset role;

-- C16, C20: two models answer in the Playground, and a team pays
insert into usage.playground_conversations(organization_id,id,project_id,user_id,title,team_id) values
 ('aaaaaaaa-0000-0000-0000-000000000000','30000000-0000-0000-0000-000000000041','aaaaaaaa-0000-0000-0000-0000000000a1','a0000000-0000-0000-0000-000000000001','Returns','aaaaaaaa-0000-0000-0000-0000000000d1');
select pg_temp.must_fail('A chat''s paying team must be in the chat''s project (C20)', 'foreign key', $$
 insert into usage.playground_conversations(organization_id,project_id,user_id,title,team_id) values
 ('aaaaaaaa-0000-0000-0000-000000000000','aaaaaaaa-0000-0000-0000-0000000000a1','a0000000-0000-0000-0000-000000000001','X','aaaaaaaa-0000-0000-0000-0000000000d2')$$);
insert into usage.playground_messages(organization_id,conversation_id,position,author,encrypted_body,vault_key_ref) values
 ('aaaaaaaa-0000-0000-0000-000000000000','30000000-0000-0000-0000-000000000041',1,'user','\x00','local-key-1');
insert into usage.playground_messages(organization_id,conversation_id,position,author,model_name,encrypted_body,vault_key_ref) values
 ('aaaaaaaa-0000-0000-0000-000000000000','30000000-0000-0000-0000-000000000041',2,'model','chat-default','\x00','local-key-1'),
 ('aaaaaaaa-0000-0000-0000-000000000000','30000000-0000-0000-0000-000000000041',3,'model','our-open-model','\x00','local-key-1');
select pg_temp.must_be('Each reply stores which model wrote it (C16)', (select count(distinct model_name)=2 from usage.playground_messages));
select pg_temp.must_fail('A model reply always names its model (C16)', 'model_reply_names_its_model', $$
 insert into usage.playground_messages(organization_id,conversation_id,position,author,encrypted_body,vault_key_ref) values
 ('aaaaaaaa-0000-0000-0000-000000000000','30000000-0000-0000-0000-000000000041',4,'model','\x00','local-key-1')$$);

-- C17: the built-in test model, only in trial mode
insert into ops.approved_locations(code,description,checked_at,source_url,trial_only) values
 ('this-computer','This computer, for trying the product only',now(),'https://example.com',true);
select pg_temp.must_fail('The test model cannot be connected outside trial mode (C17)', 'trial mode', $$
 insert into gateway.provider_accounts(organization_id,id,subscription_id,name,connection_type,sign_in_method,is_self_hosted,endpoint_host,owner_id) values
 ('aaaaaaaa-0000-0000-0000-000000000000','30000000-0000-0000-0000-000000000051','aaaaaaaa-0000-0000-0000-0000000000a2','Test model','test_model','private_network',true,'localhost','a0000000-0000-0000-0000-000000000001')$$);
select pg_temp.must_fail('Nothing can run at a trial location outside trial mode (C17)', 'trial mode', $$
 insert into gateway.deployments(organization_id,account_id,model_id,provider_model_name,accepts_formats,processing_location)
 values ('aaaaaaaa-0000-0000-0000-000000000000','aaaaaaaa-0000-0000-0000-0000000000a3','d0000000-0000-0000-0000-000000000001','m-local','{chat_completions}','this-computer')$$);
update ops.region set is_trial=true;
insert into gateway.provider_accounts(organization_id,id,subscription_id,name,connection_type,sign_in_method,is_self_hosted,endpoint_host,owner_id) values
 ('aaaaaaaa-0000-0000-0000-000000000000','30000000-0000-0000-0000-000000000051','aaaaaaaa-0000-0000-0000-0000000000a2','Test model','test_model','private_network',true,'localhost','a0000000-0000-0000-0000-000000000001');
insert into gateway.deployments(organization_id,account_id,model_id,provider_model_name,accepts_formats,processing_location,status,approved_by) values
 ('aaaaaaaa-0000-0000-0000-000000000000','30000000-0000-0000-0000-000000000051','d0000000-0000-0000-0000-000000000001','test-chat','{chat_completions,responses}','this-computer','enabled','a0000000-0000-0000-0000-000000000001');
select pg_temp.must_be('In trial mode the test model works on this computer (C17)', (select count(*)=1 from gateway.deployments where processing_location='this-computer'));
select pg_temp.must_fail('Trial mode cannot end while the test model is in use (C17)', 'trial mode', 'update ops.region set is_trial=false');

-- Every new customer table keeps customers apart
set local role app_control; set local app.organization_id = 'bbbbbbbb-0000-0000-0000-000000000000';
select pg_temp.must_be('B sees none of A''s rows in the new tables',
 (select count(*) from gateway.project_routes) + (select count(*) from gateway.organization_models) + (select count(*) from usage.tag_rules)
 + (select count(*) from ops.alert_rule_channels) + (select count(*) from ops.alert_rule_recipients) + (select count(*) from gateway.ability_tests) = 0);
select pg_temp.must_fail('B cannot add a tag rule to A', 'row-level security', $$
 insert into usage.tag_rules(organization_id,kind,level,changed_by) values
 ('aaaaaaaa-0000-0000-0000-000000000000','agent','optional','b0000000-0000-0000-0000-000000000001')$$);
select pg_temp.must_fail('B cannot give a route to A''s project', 'row-level security', $$
 insert into gateway.project_routes(organization_id,project_id,route_id) values
 ('aaaaaaaa-0000-0000-0000-000000000000','aaaaaaaa-0000-0000-0000-0000000000c1','30000000-0000-0000-0000-000000000001')$$);
select pg_temp.must_fail('B cannot add itself to A''s alert rule', 'row-level security', $$
 insert into ops.alert_rule_recipients(organization_id,rule_id,kind,user_id) values
 ('aaaaaaaa-0000-0000-0000-000000000000','30000000-0000-0000-0000-000000000013','person','b0000000-0000-0000-0000-000000000001')$$);
select pg_temp.must_fail('B cannot add an ability test to A''s model', 'row-level security', $$
 insert into gateway.ability_tests(organization_id,deployment_id,ability,result) values
 ('aaaaaaaa-0000-0000-0000-000000000000','30000000-0000-0000-0000-000000000021','chat','works')$$);
set local app.organization_id = 'aaaaaaaa-0000-0000-0000-000000000000';
select pg_temp.must_be('A sees its own rows in each new table',
 (select count(*)>0 from gateway.project_routes) and (select count(*)>0 from gateway.organization_models) and (select count(*)>0 from usage.tag_rules)
 and (select count(*)>0 from ops.alert_rule_channels) and (select count(*)>0 from ops.alert_rule_recipients) and (select count(*)>0 from gateway.ability_tests));
reset role;

select case when passed then 'PASS  ' else 'FAIL  ' end || check_name || case when passed then '' else '  ('||coalesce(note,'')||')' end from results order by n;
select count(*) filter (where passed) || ' of ' || count(*) || ' checks passed' from results;
do $$ begin if exists (select from results where not passed) then raise exception 'Some checks failed'; end if; end $$;
rollback;
