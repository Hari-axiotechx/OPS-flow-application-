# Run from project root against the existing LOCAL opsflow-db container.
# This does not recreate or wipe the database. Stop if any SQL step fails.
$ErrorActionPreference = "Stop"
$files = @(
  "2026-12-19_software_catalog.sql",
  "2026-12-19_software_catalog_guides.sql"
)
foreach ($file in $files) {
  if (!(Test-Path "db/migrations/$file")) { throw "Missing migration $file. Run this from the project root." }
  docker cp "db/migrations/$file" "opsflow-db:/tmp/$file"
  if ($LASTEXITCODE -ne 0) { throw "Docker copy failed: $file" }
  docker exec opsflow-db psql -v ON_ERROR_STOP=1 -U opsflow -d opsflow -f "/tmp/$file"
  if ($LASTEXITCODE -ne 0) { throw "Migration failed: $file" }
}
docker exec opsflow-db psql -v ON_ERROR_STOP=1 -U opsflow -d opsflow -c "\dt opsflow.catalog_*"
if ($LASTEXITCODE -ne 0) { throw "Could not verify catalog tables." }
