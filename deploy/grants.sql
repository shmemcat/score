\set ON_ERROR_STOP on
GRANT USAGE ON SCHEMA public TO score_runtime;
GRANT SELECT, INSERT, UPDATE, DELETE ON score_lobbies_v1, score_results_v1, score_receipts_v1, score_deleted_accounts_v1 TO score_runtime;
GRANT SELECT ON score_schema_version TO score_runtime;
