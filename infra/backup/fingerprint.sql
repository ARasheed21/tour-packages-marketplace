-- One line per table (rows and a hash of their contents) and per sequence, in a fixed order.
-- Two databases with the same lines hold the same data. The contents of the tables
-- left out below are not in the copies (backup.sh says why), so they are not compared.
\set QUIET on
\pset format unaligned
\pset tuples_only on
\pset fieldsep ' '
SET timezone = 'UTC';
SET datestyle = 'ISO';
SET intervalstyle = 'postgres';
SET extra_float_digits = 1;
SET bytea_output = 'hex';
SET search_path = pg_catalog;

SELECT format(
    'SELECT %L, count(*), coalesce(sum(hashtextextended(t::text, 0)::numeric), 0) FROM %I.%I t',
    'table ' || schemaname || '.' || tablename, schemaname, tablename)
FROM pg_tables
WHERE schemaname NOT LIKE 'pg\_%' AND schemaname NOT LIKE 'neon%' AND schemaname <> 'information_schema'
  AND tablename NOT IN ('analytics_salts', 'analytics_events', 'search_entries', 'search_answers')
ORDER BY schemaname COLLATE "C", tablename COLLATE "C"
\gexec

SELECT format('SELECT %L, last_value, is_called FROM %I.%I',
    'sequence ' || schemaname || '.' || sequencename, schemaname, sequencename)
FROM pg_sequences
WHERE schemaname NOT LIKE 'pg\_%' AND schemaname NOT LIKE 'neon%'
ORDER BY schemaname COLLATE "C", sequencename COLLATE "C"
\gexec
