-- Fills an empty test database with one year of made-up traffic, then times the main dashboard questions.
-- 5,000 requests a day for 365 days. Never run this on a real database.
\set ON_ERROR_STOP on
\set QUIET on
set synchronous_commit = off;
insert into ops.approved_locations values ('uae-1','UAE', now(), 'https://example.com');
insert into identity.users(id,display_name,contact_email,status)
  select ('a0000000-0000-0000-0000-'||lpad(g::text,12,'0'))::uuid,'User '||g,'u'||g||'@example.com','active' from generate_series(1,100) g;
insert into tenancy.organizations(id,name,slug) values ('aaaaaaaa-0000-0000-0000-000000000000','A','a');
insert into tenancy.organization_members(organization_id,user_id) select 'aaaaaaaa-0000-0000-0000-000000000000',id from identity.users;
insert into tenancy.projects(organization_id,id,name,owner_id)
  select 'aaaaaaaa-0000-0000-0000-000000000000',('b0000000-0000-0000-0000-'||lpad(g::text,12,'0'))::uuid,'Project '||g,'a0000000-0000-0000-0000-000000000001' from generate_series(1,20) g;
insert into catalog.providers(id,code,name) values ('c0000000-0000-0000-0000-000000000001','p','P');
insert into catalog.models(id,provider_id,name,made_by,kind)
  select ('d0000000-0000-0000-0000-'||lpad(g::text,12,'0'))::uuid,'c0000000-0000-0000-0000-000000000001','model-'||g,'M','chat' from generate_series(1,10) g;
insert into gateway.organization_models(organization_id,model_id) select 'aaaaaaaa-0000-0000-0000-000000000000',id from catalog.models;
insert into gateway.provider_subscriptions(organization_id,id,provider_id,name) values
  ('aaaaaaaa-0000-0000-0000-000000000000','e0000000-0000-0000-0000-000000000001','c0000000-0000-0000-0000-000000000001','S');
insert into gateway.provider_accounts(organization_id,id,subscription_id,name,connection_type,endpoint_host,owner_id) values
  ('aaaaaaaa-0000-0000-0000-000000000000','e0000000-0000-0000-0000-000000000002','e0000000-0000-0000-0000-000000000001','Acc','openai','x','a0000000-0000-0000-0000-000000000001');
insert into gateway.deployments(organization_id,id,account_id,model_id,provider_model_name,accepts_formats,processing_location,status,approved_by)
  select 'aaaaaaaa-0000-0000-0000-000000000000',('f0000000-0000-0000-0000-'||lpad(g::text,12,'0'))::uuid,'e0000000-0000-0000-0000-000000000002',
   ('d0000000-0000-0000-0000-'||lpad(g::text,12,'0'))::uuid,'m'||g,'{chat_completions}','uae-1','enabled','a0000000-0000-0000-0000-000000000001' from generate_series(1,10) g;
insert into usage.tag_values(organization_id,id,kind,name,status)
  select 'aaaaaaaa-0000-0000-0000-000000000000',('10000000-0000-0000-0000-'||lpad(g::text,12,'0'))::uuid,'api_operation','operation-'||g,'approved' from generate_series(1,30) g;

create temp table r as
  select g, ('20000000-0000-0000-0000-'||lpad(g::text,12,'0'))::uuid as id,
   timestamptz '2026-12-28 00:00+00' - interval '365 days' + g * interval '17.28 seconds' as at,
   1+floor(random()*20)::int p, 1+floor(random()*100)::int u, 1+floor(random()*10)::int m, 1+floor(random()*30)::int o,
   random() luck, (400+random()*4000)::int ms, (100+random()*4000)::int i, (20+random()*900)::int t
  from generate_series(1,1825000) g;
insert into usage.requests(organization_id,id,project_id,user_id,kind,source,api_format,gateway_environment,requested_name,final_model_id,outcome,gateway_status,error_type,
   started_at,recorded_at,total_ms,gateway_ms,first_token_ms,attempt_count,input_tokens,output_tokens,cost_usd,api_operation_id,run_id)
  select 'aaaaaaaa-0000-0000-0000-000000000000',id,('b0000000-0000-0000-0000-'||lpad(p::text,12,'0'))::uuid,('a0000000-0000-0000-0000-'||lpad(u::text,12,'0'))::uuid,
   'chat','api','chat_completions','production','chat-default',('d0000000-0000-0000-0000-'||lpad(m::text,12,'0'))::uuid,
   case when luck<0.02 then 'failed' else 'success' end, case when luck<0.02 then 502 else 200 end, case when luck<0.02 then 'provider_error' end,
   at,at,ms,15,ms/3,case when luck<0.1 then 2 else 1 end,i,t,i*0.000001+t*0.000004,
   case when o<=25 then ('10000000-0000-0000-0000-'||lpad(o::text,12,'0'))::uuid end,'run-'||(g/4) from r;
insert into usage.attempts(organization_id,id,request_id,attempt_number,stage,deployment_id,processing_location,succeeded,provider_status,error_type,error_group,started_at,model_ms,cost_usd)
  select 'aaaaaaaa-0000-0000-0000-000000000000',('3'||n||'000000-0000-0000-0000-'||lpad(g::text,12,'0'))::uuid,id,n,case n when 1 then 'first' else 'fallback' end,
   ('f0000000-0000-0000-0000-'||lpad(m::text,12,'0'))::uuid,'uae-1',ok,case when ok then 200 else 503 end,case when not ok then 'provider_error' end,case when not ok then 'group-'||(m%5) end,
   at,ms-15,case when ok then i*0.000001+t*0.000004 else 0 end
  from r cross join lateral (select n, (luck>=0.1 or (n=2 and luck>=0.02)) ok from generate_series(1,case when luck<0.1 then 2 else 1 end) n) a;
insert into usage.cost_lines
  select 'aaaaaaaa-0000-0000-0000-000000000000',('3'||(case when luck<0.1 then 2 else 1 end)||'000000-0000-0000-0000-'||lpad(g::text,12,'0'))::uuid,unit,
   case unit when 'input_token' then i else t end, case unit when 'input_token' then i*0.000001 else t*0.000004 end
  from r cross join (values ('input_token'),('output_token')) x(unit) where luck>=0.02;
vacuum analyze usage.requests; vacuum analyze usage.attempts; vacuum analyze usage.cost_lines;

\echo 'Rows and size'
select (select count(*) from usage.requests) requests,(select count(*) from usage.attempts) attempts,(select count(*) from usage.cost_lines) cost_lines,
 pg_size_pretty(pg_total_relation_size('usage.requests')+pg_total_relation_size('usage.attempts')+pg_total_relation_size('usage.cost_lines')) size;

set role app_reporting; set app.organization_id='aaaaaaaa-0000-0000-0000-000000000000';
\timing on
\echo 'Overview, 24 hours'
select count(*),count(*) filter (where outcome='success') ok,sum(cost_usd),percentile_cont(array[0.5,0.95,0.99]) within group(order by total_ms) from usage.requests where started_at>='2026-12-27' ;
\echo 'Overview, 30 days'
select count(*),count(*) filter (where outcome='success') ok,sum(cost_usd),percentile_cont(array[0.5,0.95,0.99]) within group(order by total_ms) from usage.requests where started_at>='2026-11-28' ;
\echo 'Overview, 90 days'
select count(*),count(*) filter (where outcome='success') ok,sum(cost_usd),percentile_cont(array[0.5,0.95,0.99]) within group(order by total_ms) from usage.requests where started_at>='2026-09-29' ;
\echo 'Daily cost by project in Dubai time, 90 days'
select count(*) from (select date_trunc('day',started_at at time zone 'Asia/Dubai') d,project_id,sum(cost_usd) from usage.requests where started_at>='2026-09-29' group by 1,2) x;
\echo 'Errors by cause, 30 days'
select error_group,count(*) from usage.attempts where not succeeded and started_at>='2026-11-28' group by 1 order by 2 desc;
\echo 'Cost by type, 30 days'
select unit,sum(c.cost_usd) from usage.cost_lines c join usage.attempts a on a.organization_id=c.organization_id and a.id=c.attempt_id where a.started_at>='2026-11-28' group by 1;
\echo 'One run'
select count(*) from usage.requests where run_id='run-400000';
\echo 'Latest 50 requests'
select count(*) from (select * from usage.requests order by started_at desc limit 50) x;
\echo 'Whole year, cost by model'
select count(*) from (select final_model_id,sum(cost_usd),avg(total_ms) from usage.requests group by 1) x;
