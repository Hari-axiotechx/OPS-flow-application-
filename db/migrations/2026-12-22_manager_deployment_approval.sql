-- Manager approval gate and original email recipient tracking for deployments.
ALTER TABLE opsflow.deployments ADD COLUMN IF NOT EXISTS email_recipients TEXT;
ALTER TABLE opsflow.deployments ADD COLUMN IF NOT EXISTS manager_required BOOLEAN NOT NULL DEFAULT FALSE;
ALTER TABLE opsflow.deployments ADD COLUMN IF NOT EXISTS manager_status VARCHAR(20);
ALTER TABLE opsflow.deployments ADD COLUMN IF NOT EXISTS manager_id VARCHAR(20);
ALTER TABLE opsflow.deployments ADD COLUMN IF NOT EXISTS manager_at TIMESTAMPTZ;
ALTER TABLE opsflow.deployments ADD COLUMN IF NOT EXISTS manager_note TEXT;
CREATE INDEX IF NOT EXISTS ix_deployments_manager_status ON opsflow.deployments (manager_status);
