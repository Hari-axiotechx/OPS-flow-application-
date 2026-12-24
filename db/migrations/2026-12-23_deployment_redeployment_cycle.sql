-- Preserve QA attempt history while requiring every check to pass in each redeployment cycle.
ALTER TABLE opsflow.deployments ADD COLUMN IF NOT EXISTS qa_cycle INTEGER NOT NULL DEFAULT 1;
