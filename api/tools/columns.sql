-- Describes every column, with the allowed values taken from simple "in (...)" checks.
select json_agg(json_build_object('table', c.table_schema||'.'||c.table_name, 'name', c.column_name, 'type',
         case when c.udt_name = 'citext' then 'citext' else c.data_type end, 'udt', c.udt_name,
         'nullable', c.is_nullable = 'YES', 'has_default', c.column_default is not null, 'allowed', (
           select array_agg(m[1]) from pg_constraint k, regexp_matches(pg_get_constraintdef(k.oid), '''([^'']+)''::text', 'g') m
           where k.contype = 'c' and k.conrelid = format('%I.%I', c.table_schema, c.table_name)::regclass
             and pg_get_constraintdef(k.oid) ~ ('^CHECK \(\(\(?' || c.column_name || ' = ANY')
             and cardinality(k.conkey) = 1))
       order by c.table_schema, c.table_name, c.ordinal_position)
from information_schema.columns c where c.table_schema in ('identity','tenancy','catalog','gateway','usage','ops');
