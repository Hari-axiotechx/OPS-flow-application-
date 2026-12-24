# Fresh database only; existing databases use the additive migration scripts.
# Run from the project root. The backend expects search_path=opsflow.
$ErrorActionPreference = "Stop"
docker exec opsflow-db psql -v ON_ERROR_STOP=1 -U opsflow -d opsflow -c "CREATE SCHEMA IF NOT EXISTS opsflow;"
if ($LASTEXITCODE -ne 0) { throw "Schema creation failed." }
docker cp db/schema.sql opsflow-db:/tmp/schema.sql
if ($LASTEXITCODE -ne 0) { throw "Schema copy failed." }
docker exec -e PGOPTIONS="-c search_path=opsflow" opsflow-db psql -v ON_ERROR_STOP=1 -U opsflow -d opsflow -f /tmp/schema.sql
if ($LASTEXITCODE -ne 0) { throw "Schema setup failed." }
& "$PSScriptRoot/5_run_catalog_migrations.ps1"
& "$PSScriptRoot/6_run_manager_deployment_migration.ps1"
& "$PSScriptRoot/7_run_deployment_qa_migration.ps1"
& "$PSScriptRoot/8_run_deployment_redeployment_migration.ps1"
