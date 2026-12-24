# OPSFlow Software Catalog upgrade

This patch is based on the source ZIP supplied on 19 December 2026. Copy/merge the files in this package into your existing repository root (not into a new nested folder). It does not contain a replacement .env, virtual environment, node_modules, .git or generated frontend/dist. Keep your local settings, Git history and Docker database volume. Commit or back up any uncommitted local changes before overwriting files.

## 1. Local database and app setup (Windows / PowerShell)

Stop the frontend and backend terminals with Ctrl+C. Keep Docker Desktop and the existing opsflow-db container running.

From your repository root:

```powershell
git status --short
docker ps --filter name=opsflow-db
# Optional backup before change. Store this private backup securely.
docker exec opsflow-db pg_dump -U opsflow -d opsflow -Fc -f /tmp/opsflow-before-catalog.dump
docker cp opsflow-db:/tmp/opsflow-before-catalog.dump .\opsflow-before-catalog.dump
.\scripts\5_run_catalog_migrations.ps1
```

The migration creates/updates the five existing catalog tables and adds catalog_uploads (six total). It adds nullable guide columns to both catalog_tools and catalog_versions. It does not create or delete a user, change passwords or delete any database records. The script stops on SQL errors. Do NOT reset your PostgreSQL container or volume. If you already ran the original catalog migration from the chat, both files can still be run.

The standalone installation-guide table proposed earlier in chat is not needed (this patch uses columns to support text + link + attachment together). If you populated that older table, do NOT drop it; migrate its content into the new columns after reviewing the data. This patch does not import that table automatically.

Verify in DBeaver:

```sql
SELECT table_name FROM information_schema.tables
WHERE table_schema = 'opsflow' AND table_name LIKE 'catalog_%'
ORDER BY table_name;
SELECT table_name, column_name FROM information_schema.columns
WHERE table_schema='opsflow'
AND table_name IN ('catalog_tools','catalog_versions')
AND column_name LIKE 'guide_%'
ORDER BY table_name,column_name;
```

Two separate PowerShell terminals, from the repo root:
```powershell
.\scripts\3_run_backend.ps1
```
```powershell
.\scripts\4_run_frontend.ps1
```

The backend script installs the updated requirements, including boto3. Use Python 3.12 and the existing PostgreSQL 16 image. Ensure frontend/.env has VITE_API_URL=/api (already used in your local setup). Open https://localhost:5173, log in, and click Software Catalog in the sidebar.

For a fresh clone/database only: scripts/2_run_schema.ps1 now creates the opsflow schema, runs the base schema, then invokes the catalog migrations.

## 2. How to use the catalog

* Admin: go to Software Catalog → Maintainers & designations. Give one approved, active user from each team maintainer access, and set employee designation (Associate / Intermediate / Senior). DevOps is the Cloud team in this app. Maintainer grants only work while the employee is active, approved and in the granted team. Remove the grant when no longer required.
* Admin or maintainer: Manage catalog → Add software. Enter name, category, owner team and description. The owner's team is always assigned; admins can also select additional teams so the tool appears in those teams' My software lists. New assignments start as Required / All levels. Manager is not a catalog team. Use the team filter in Manage catalog to browse tools by assigned team.
* Add an initial Windows version and app/Drive link or private installer upload in the Add software form, or add versions later from the software card. Each app entry (such as Java or Python) groups its project-specific versions together. Versions are Windows-only and may have recommendation/deprecation flags, notes, and guides. Java/JDK versions are added separately (common releases 17–21). Accepted installer types: ZIP, JAR, MSI, EXE, TAR/GZ, 7Z and WHL; up to 1 GiB. Installer and guide bytes are SHA-256 hashed in 8 MiB chunks before the direct-to-S3 presigned POST, with transfer progress shown in the form.
* Each software or version has an OPTIONAL installation guide. Select written instructions, a documentation link, or upload a document. Guide formats: PDF, Word, text, Markdown, RTF, Office/ODF, CSV and common images; up to 3 MiB.
* A version-specific guide (any populated guide field) overrides the entire tool's general guide. With no version guide the general guide appears automatically. Clear the text/link and check the file removal box to return to fallback behavior.
* Use Assignments to target any supported level or "All levels"; an exact designation takes precedence over All levels. Requirements: Required, Recommended, Optional. Only admins may share a tool across teams; maintainers may change their own team's assignments and their owned tools/versions. Shared tool has a single owner. Admin can edit everything.
* Employee: My software displays assigned tools; All software lets everyone browse the Developer, QA and DevOps catalog. Filter by team or category, choose a version, open its guide, download, and mark installed. Private downloads show transfer percentage in the catalog when the browser supports streaming to a selected file; otherwise the browser manages the download and its progress. The installed checklist is self-reported, not device inventory or proof of installation. Deprecated versions stay available for legitimate legacy projects. Archive hides a tool without deleting its history.
* No sample software is inserted automatically. Add company-approved software versions and links through the UI. Do not put credentials, tokens or license keys in guide text or document URLs.

## 3. Private S3 files (only needed for upload)

Links and written instructions work immediately, without an AWS account. For actual document/installer uploads, configure a dedicated private S3 bucket.

1. The supplied bucket is `lower-env-bucket`, with catalog objects under the `software-catalog/` prefix. Confirm the bucket's AWS region in the S3 console; the current application default is `ap-south-1`. Keep Block Public Access enabled, Object Ownership = Bucket owner enforced, default SSE-S3 encryption, and enable versioning if desired. Do not publish installers or attachments publicly.
2. Append to your EXISTING backend/.env (do not overwrite credentials):

```dotenv
CATALOG_S3_BUCKET=lower-env-bucket
CATALOG_S3_REGION=ap-south-1
CATALOG_S3_PREFIX=software-catalog
```

3. Grant the backend's AWS runtime identity this prefix-scoped IAM policy. Replace BUCKET_NAME. For local development use AWS CLI/SSO credentials (e.g. AWS_PROFILE via PowerShell if needed); never embed access keys in React or Git. For deployed Lambda use its execution role, or EC2/ECS the instance/task role. If using SSE-KMS, also configure the relevant KMS key policy and scoped permissions for signing/checksum/copy operations.

```json
{
  "Version": "2012-10-17",
  "Statement": [
    {"Effect":"Allow","Action":["s3:PutObject"],"Resource":[
      "arn:aws:s3:::lower-env-bucket/software-catalog/staging/*",
      "arn:aws:s3:::lower-env-bucket/software-catalog/files/*"
    ]},
    {"Effect":"Allow","Action":["s3:DeleteObject"],"Resource":[
      "arn:aws:s3:::lower-env-bucket/software-catalog/staging/*"
    ]},
    {"Effect":"Allow","Action":["s3:GetObject","s3:GetObjectVersion"],"Resource":[
      "arn:aws:s3:::lower-env-bucket/software-catalog/staging/*",
      "arn:aws:s3:::lower-env-bucket/software-catalog/files/*"
    ]}
  ]
}
```

4. Bucket Permissions → CORS. Use only the real frontend origins. The local frontend uses HTTPS.

```json
[
  {
    "AllowedOrigins": ["https://localhost:5173", "https://127.0.0.1:5173", "https://YOUR-DEPLOYED-FRONTEND"],
    "AllowedMethods": ["POST", "GET", "HEAD"],
    "AllowedHeaders": ["*"],
    "ExposeHeaders": ["ETag", "Content-Length"],
    "MaxAgeSeconds": 300
  }
]
```

Replace/remove the placeholder. If API Gateway handles its own CORS, allow the Authorization and Content-Type headers and the real frontend origin; catalog requests use Bearer headers, not query tokens.

5. Add an S3 lifecycle rule for **software-catalog/staging/** only: expire current objects after one day; if versioned, expire noncurrent staging versions and expired markers appropriately. Do NOT apply this rule to software-catalog/files/; published files remain available.
6. Restart the backend, sign in as maintainer or admin, upload a harmless sample PDF, save the tool or version, then verify that an authenticated user can download it. Installer limit: 1 GiB supported package; document limit 3 MiB. The browser and backend verify uploaded bytes internally; users do not need to provide or inspect a checksum. S3 enforces signed POST size/checksum, server verifies and copies to a private published object. A short-lived signed GET URL is issued after authorization.

**Production gate:** this initial version validates extensions, size and checksum, not file content safety. A checksum only verifies integrity, not trust. Before allowing arbitrary installer/document uploads in production, implement malware scanning and quarantine/approval (e.g. scan staging before publishing), vendor allowlisting, rate limits and upload monitoring. Download audit entries record issuance/requests, not actual transfer completion. A failed save/replaced file can leave an orphan published object; configure an audited reconciliation/cleanup routine, do not blanket-expire published files. Verify link licensing and access permissions. Private links are bearer URLs for five minutes; do not share them.

## 4. Code locations

| File | Change |
|---|---|
| backend/app/catalog.py | Catalog actions, role/designation filtering, team authorization, tool/version CRUD, assignments, guide fallback, install status and audit |
| backend/app/catalog_models.py | ORM models matching six database tables |
| backend/app/catalog_storage.py | Scoped S3 upload tickets and signed downloads |
| backend/app/main.py | Registered GET/POST actions, optional Authorization header and no-store catalog responses |
| backend/app/models.py, serializers.py | User designation |
| backend/app/ids.py | TOOL, TVER and TASG counters |
| backend/app/config.py, .env.example, requirements.txt | S3 settings and SDK |
| frontend/src/api/catalogService.js | Authenticated catalog API, direct file upload |
| frontend/src/pages/SoftwareCatalog.jsx | Catalog, maintainer/admin tools, forms and guide viewer |
| frontend/src/App.jsx, components/layout/Sidebar.jsx | Route and navigation |
| db/migrations/2026-12-19_software_catalog*.sql | Database migrations |
| scripts/2_run_schema.ps1, scripts/5_run_catalog_migrations.ps1 | Fresh setup and existing-DB migration |
| backend/tests/test_catalog.py | Authenticated API flow and mocked S3 tests |

## 5. Tests and known limits

```powershell
cd backend
.\venv\Scripts\python.exe tests\test_catalog.py
cd ..\frontend
npm run build
```

The test passed 57 authenticated API requests (allow/deny checks and additional assertions) using an isolated SQLite DB with mocked S3 by default. Set CATALOG_TEST_DATABASE_URL only to a separate empty PostgreSQL database to run the same tests against real PostgreSQL (never your normal local or production database). In this workspace direct PostgreSQL server sockets were blocked; SQL migrations were separately executed twice using PostgreSQL/WASM (PGlite), including nullable guide and content checks. The frontend production build passed. Original test_selected_recipients.py has an already-existing unrelated Cc assertion failure; the original source reproduces it. Voice STT tests require DATABASE_URL=sqlite:// and pass with it. Actual AWS upload/download, browser click-through, and your local database are not verified here.

Use a long, random TOKEN_SECRET and change any source-default admin password before deploying. The new catalog uses bearer authorization, while existing legacy pages still use their original token transport. No Python/Node/PostgreSQL major upgrade is required for this feature. Future enhancements: multi-document guides, architecture/project-specific versions, admin approvals for new binary uploads, link health checks, onboarding manager reports, managed endpoint deployment/winget scripts.
