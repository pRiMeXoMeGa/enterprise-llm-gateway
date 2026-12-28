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
 ('d0000000-0000-0000-0000-000000000002','c0000000-0000-0000-0000-000000000001','model-2','M','chat');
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
select pg_temp.must_fail('The admin website cannot read prompts', 'permission denied', 'select * from usage.request_contents');
reset role; set local role app_reporting;
select pg_temp.must_fail('Dashboards cannot read prompts', 'permission denied', 'select * from usage.request_contents');
select pg_temp.must_fail('Dashboards cannot read credentials', 'permission denied', 'select * from gateway.credential_versions');
select pg_temp.must_fail('Dashboards cannot change anything', 'permission denied', 'delete from usage.requests');
reset role;
select pg_temp.must_fail('A password must be stored as an Argon2id hash', 'password_hash', $$
 insert into identity.password_logins(user_id,login_email,password_hash) values ('a0000000-0000-0000-0000-000000000001','ann@a.example','secret')$$);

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

select case when passed then 'PASS  ' else 'FAIL  ' end || check_name || case when passed then '' else '  ('||coalesce(note,'')||')' end from results order by n;
select count(*) filter (where passed) || ' of ' || count(*) || ' checks passed' from results;
do $$ begin if exists (select from results where not passed) then raise exception 'Some checks failed'; end if; end $$;
rollback;
