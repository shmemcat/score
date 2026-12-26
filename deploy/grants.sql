\set ON_ERROR_STOP on
GRANT SELECT, INSERT, UPDATE, DELETE ON score_lobbies_v1, score_results_v1, score_receipts_v1, score_deleted_accounts_v1 TO score_runtime;
GRANT USAGE, SELECT ON SEQUENCE score_results_v1_id_seq TO score_runtime;
GRANT SELECT ON score_schema_version TO score_runtime;
