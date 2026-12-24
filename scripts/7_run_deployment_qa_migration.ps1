# Run from project root against the existing LOCAL opsflow-db container.
# This adds columns only and does not recreate or wipe the database.
$ErrorActionPreference = "Stop"
$file = "2026-12-22_deployment_qa_testing.sql"
if (!(Test-Path "db/migrations/$file")) { throw "Missing migration $file. Run this from the project root." }
docker cp "db/migrations/$file" "opsflow-db:/tmp/$file"
if ($LASTEXITCODE -ne 0) { throw "Docker copy failed: $file" }
docker exec -e PGOPTIONS="-c search_path=opsflow" opsflow-db psql -v ON_ERROR_STOP=1 -U opsflow -d opsflow -f "/tmp/$file"
if ($LASTEXITCODE -ne 0) { throw "Migration failed: $file" }
$columnCount = docker exec -e PGOPTIONS="-c search_path=opsflow" opsflow-db psql -v ON_ERROR_STOP=1 -U opsflow -d opsflow -At -c "SELECT COUNT(*) FROM information_schema.columns WHERE table_schema = 'opsflow' AND table_name = 'deployments' AND column_name IN ('platforms', 'qa_test_results');"
if ($LASTEXITCODE -ne 0) { throw "Could not verify QA testing columns." }
if ([int](($columnCount -join '').Trim()) -ne 2) { throw "The QA testing columns are missing from opsflow.deployments. Confirm this script ran against the correct database." }
Write-Output "Verified QA testing columns on opsflow.deployments."
