-- Run after db/schema.sql in the opsflow database. Safe for the original five-table migration.
BEGIN;
SET LOCAL search_path TO opsflow;
ALTER TABLE users ADD COLUMN IF NOT EXISTS level VARCHAR(20);

CREATE TABLE IF NOT EXISTS catalog_tools (
    id VARCHAR(20) PRIMARY KEY, name VARCHAR(60) NOT NULL, category VARCHAR(30), description TEXT,
    owner_team VARCHAR(10) NOT NULL, created_by VARCHAR(50), created_at TIMESTAMPTZ DEFAULT now(),
    updated_by VARCHAR(50), updated_at TIMESTAMPTZ DEFAULT now(), deleted BOOLEAN NOT NULL DEFAULT FALSE,
    deleted_by VARCHAR(50), deleted_at TIMESTAMPTZ
);
CREATE UNIQUE INDEX IF NOT EXISTS ux_catalog_tools_name ON catalog_tools (lower(name)) WHERE deleted = FALSE;
CREATE INDEX IF NOT EXISTS ix_catalog_tools_owner_team ON catalog_tools (owner_team);
CREATE TABLE IF NOT EXISTS catalog_versions (
    id VARCHAR(20) PRIMARY KEY, tool_id VARCHAR(20) NOT NULL REFERENCES catalog_tools(id),
    version VARCHAR(30) NOT NULL, os VARCHAR(10) NOT NULL DEFAULT 'ANY',
    source_type VARCHAR(10) NOT NULL DEFAULT 'LINK', url VARCHAR(2048), s3_key VARCHAR(500),
    file_name VARCHAR(150), checksum_sha256 VARCHAR(64), is_recommended BOOLEAN NOT NULL DEFAULT FALSE,
    is_deprecated BOOLEAN NOT NULL DEFAULT FALSE, notes TEXT, last_verified TIMESTAMPTZ,
    created_by VARCHAR(50), created_at TIMESTAMPTZ DEFAULT now(), updated_by VARCHAR(50),
    updated_at TIMESTAMPTZ DEFAULT now(), deleted BOOLEAN NOT NULL DEFAULT FALSE,
    deleted_by VARCHAR(50), deleted_at TIMESTAMPTZ,
    CONSTRAINT ck_catalog_versions_source CHECK (
      (source_type = 'LINK' AND url IS NOT NULL) OR (source_type = 'S3' AND s3_key IS NOT NULL))
);
CREATE UNIQUE INDEX IF NOT EXISTS ux_catalog_versions_tool_ver_os ON catalog_versions (tool_id, version, os) WHERE deleted = FALSE;
CREATE INDEX IF NOT EXISTS ix_catalog_versions_tool_id ON catalog_versions (tool_id);
CREATE TABLE IF NOT EXISTS catalog_assignments (
    id VARCHAR(20) PRIMARY KEY, tool_id VARCHAR(20) NOT NULL REFERENCES catalog_tools(id),
    team VARCHAR(10) NOT NULL, level VARCHAR(20), requirement VARCHAR(12) NOT NULL DEFAULT 'REQUIRED',
    created_by VARCHAR(50), created_at TIMESTAMPTZ DEFAULT now()
);
CREATE UNIQUE INDEX IF NOT EXISTS ux_catalog_assignments ON catalog_assignments (tool_id, team, COALESCE(level, ''));
CREATE INDEX IF NOT EXISTS ix_catalog_assignments_team ON catalog_assignments (team);
CREATE TABLE IF NOT EXISTS catalog_maintainers (
    user_id VARCHAR(20) NOT NULL, team VARCHAR(10) NOT NULL, granted_by VARCHAR(50),
    granted_at TIMESTAMPTZ DEFAULT now(), PRIMARY KEY (user_id, team)
);
CREATE TABLE IF NOT EXISTS catalog_user_status (
    user_id VARCHAR(20) NOT NULL, tool_id VARCHAR(20) NOT NULL REFERENCES catalog_tools(id),
    version_id VARCHAR(20), status VARCHAR(12) NOT NULL DEFAULT 'INSTALLED',
    updated_at TIMESTAMPTZ DEFAULT now(), PRIMARY KEY (user_id, tool_id)
);
INSERT INTO id_counters(prefix, current_value) VALUES ('TOOL',0),('TVER',0),('TASG',0) ON CONFLICT (prefix) DO NOTHING;
COMMIT;
