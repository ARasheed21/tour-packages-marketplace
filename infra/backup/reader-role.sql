-- The account the daily backup signs in with: it can read everything and change nothing.
-- Run it once as the database's owner (Neon → SQL Editor), with a password of your own.
-- Tables added by later migrations are readable by it too.
CREATE ROLE backup_reader LOGIN PASSWORD 'CHANGE-ME';
GRANT USAGE ON SCHEMA public TO backup_reader;
GRANT SELECT ON ALL TABLES IN SCHEMA public TO backup_reader;
GRANT SELECT ON ALL SEQUENCES IN SCHEMA public TO backup_reader;
ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT SELECT ON TABLES TO backup_reader;
ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT SELECT ON SEQUENCES TO backup_reader;
