# OPSFlow database (manual setup)

The backend never creates or alters tables. On a fresh local Docker database:

1. Run `scripts/1_create_db_container.ps1`.
2. Run `scripts/2_run_schema.ps1` from the project root. It creates the opsflow schema, original tables, and additive migrations.
3. Run `scripts/3_run_backend.ps1`.

On an existing database that already has OPSFlow's original tables, run `scripts/5_run_catalog_migrations.ps1`, `scripts/6_run_manager_deployment_migration.ps1`, `scripts/7_run_deployment_qa_migration.ps1`, and `scripts/8_run_deployment_redeployment_migration.ps1` before starting the updated backend.
These migrations are additive and repeatable. Do not drop schemas, containers or volumes.
The deployment migrations explicitly target `opsflow.deployments`; apply them to the same database used by the backend. If the deployment form or QA workflow returns a database error mentioning `manager_required`, `manager_status`, `platforms`, `qa_test_results`, or `qa_cycle`, run migrations 6–8 against that database.

For DBeaver, connect to the local opsflow database, run `db/schema.sql` (new installation only, prepend `CREATE SCHEMA IF NOT EXISTS opsflow; SET search_path TO opsflow;`), then execute the migrations in order as full SQL scripts. Use the correct connection and schema.

Default local Docker connection: localhost:5432, database opsflow, username opsflow; use the configured local container password. Do not use those defaults for production.

See `README_SOFTWARE_CATALOG.md` for deployment, S3 configuration, permissions and tests.
