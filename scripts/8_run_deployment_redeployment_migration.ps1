# Run from project root against the existing LOCAL opsflow-db container.
# This adds one QA-cycle column and does not recreate or wipe the database.
$ErrorActionPreference = "Stop"
$file = "2026-12-23_deployment_redeployment_cycle.sql"
if (!(Test-Path "db/migrations/$file")) { throw "Missing migration $file. Run this from the project root." }
docker cp "db/migrations/$file" "opsflow-db:/tmp/$file"
if ($LASTEXITCODE -ne 0) { throw "Docker copy failed: $file" }
docker exec -e PGOPTIONS="-c search_path=opsflow" opsflow-db psql -v ON_ERROR_STOP=1 -U opsflow -d opsflow -f "/tmp/$file"
if ($LASTEXITCODE -ne 0) { throw "Migration failed: $file" }
$columnCount = docker exec -e PGOPTIONS="-c search_path=opsflow" opsflow-db psql -v ON_ERROR_STOP=1 -U opsflow -d opsflow -At -c "SELECT COUNT(*) FROM information_schema.columns WHERE table_schema = 'opsflow' AND table_name = 'deployments' AND column_name = 'qa_cycle';"
if ($LASTEXITCODE -ne 0) { throw "Could not verify QA cycle column." }
if ([int](($columnCount -join '').Trim()) -ne 1) { throw "The qa_cycle column is missing from opsflow.deployments." }
Write-Output "Verified QA cycle column on opsflow.deployments."
