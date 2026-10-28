-- Runs once, when the database volume is first created.
-- 001_master_records.sql needs btree_gist for its no-overlap EXCLUDE constraint.
CREATE EXTENSION IF NOT EXISTS btree_gist;
