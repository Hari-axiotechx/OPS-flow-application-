-- Optional plain text, HTTPS link and private attachment can coexist.
-- All fields remain NULL for an installation guide that has not been provided.
-- Run after 2026-12-19_software_catalog.sql, including on existing installations.
BEGIN;
SET LOCAL search_path TO opsflow;
ALTER TABLE catalog_tools
  ADD COLUMN IF NOT EXISTS guide_text TEXT,
  ADD COLUMN IF NOT EXISTS guide_url VARCHAR(2048),
  ADD COLUMN IF NOT EXISTS guide_s3_key VARCHAR(500),
  ADD COLUMN IF NOT EXISTS guide_file_name VARCHAR(150),
  ADD COLUMN IF NOT EXISTS guide_checksum_sha256 VARCHAR(64);
ALTER TABLE catalog_versions
  ADD COLUMN IF NOT EXISTS guide_text TEXT,
  ADD COLUMN IF NOT EXISTS guide_url VARCHAR(2048),
  ADD COLUMN IF NOT EXISTS guide_s3_key VARCHAR(500),
  ADD COLUMN IF NOT EXISTS guide_file_name VARCHAR(150),
  ADD COLUMN IF NOT EXISTS guide_checksum_sha256 VARCHAR(64);
-- A server-created, single-use upload ticket scopes the staged object to its
-- authenticated uploader, owning team and purpose. Only finalized files are published.
CREATE TABLE IF NOT EXISTS catalog_uploads (
  id VARCHAR(36) PRIMARY KEY, user_id VARCHAR(20) NOT NULL REFERENCES users(id),
  team VARCHAR(10) NOT NULL, kind VARCHAR(10) NOT NULL CHECK (kind IN ('GUIDE','INSTALLER')),
  s3_key VARCHAR(500) NOT NULL UNIQUE,
  file_name VARCHAR(150) NOT NULL, size_bytes BIGINT NOT NULL CHECK (size_bytes > 0),
  checksum_sha256 VARCHAR(64) NOT NULL,
  expires_at TIMESTAMPTZ NOT NULL, consumed BOOLEAN NOT NULL DEFAULT FALSE
);
CREATE INDEX IF NOT EXISTS ix_catalog_uploads_expiry ON catalog_uploads(expires_at);

COMMIT;
