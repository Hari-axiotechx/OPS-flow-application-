-- Platform-specific QA test workflow for deployments.
ALTER TABLE opsflow.deployments ADD COLUMN IF NOT EXISTS platforms TEXT;
ALTER TABLE opsflow.deployments ADD COLUMN IF NOT EXISTS qa_test_results TEXT;
