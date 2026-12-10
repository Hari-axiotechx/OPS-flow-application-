-- 2026-12-10: Manager role + Manager approval for Read / Write access requests.
--   users.role can now also be 'Manager' (fits the existing VARCHAR(10)).
--   access_requests.status can now also be 'PENDING_MANAGER' (waiting for a Manager).
ALTER TABLE access_requests ADD COLUMN IF NOT EXISTS manager_required BOOLEAN NOT NULL DEFAULT FALSE;
ALTER TABLE access_requests ADD COLUMN IF NOT EXISTS manager_status   VARCHAR(20);   -- PENDING | APPROVED | REJECTED
ALTER TABLE access_requests ADD COLUMN IF NOT EXISTS manager_id       VARCHAR(20);   -- Manager who decided
ALTER TABLE access_requests ADD COLUMN IF NOT EXISTS manager_at       TIMESTAMPTZ;
ALTER TABLE access_requests ADD COLUMN IF NOT EXISTS manager_note     TEXT;
ALTER TABLE access_requests ADD COLUMN IF NOT EXISTS email_recipients TEXT;          -- JSON {"to":[ids],"cc":[ids]}
CREATE INDEX IF NOT EXISTS ix_access_requests_manager_status ON access_requests (manager_status);
