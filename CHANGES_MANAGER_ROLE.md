# OPSFlow — Manager role (10 Dec 2026)

## 1. Database — run this once on your existing database
`db/schema.sql` is still safe to run again. Or run only the new part:

```
psql -h localhost -U opsflow -d opsflow -f db/migrations/2026-12-10_manager_role.sql
```

It only ADDs columns to `access_requests` (`manager_required`, `manager_status`, `manager_id`,
`manager_at`, `manager_note`, `email_recipients`). No data is changed or deleted.
Then restart the backend and the frontend.

## 2. New role: Manager
* Admin → User Management: the role list now has **Manager** (also on the Register page).
* The Manager dashboard is the same as Developer / QA (My Deployments, My Access Requests,
  AWS Issues, "+ New"), plus:
  * a **Read / Write Approvals** card and a box with the requests waiting for them,
  * a **Manager → Read / Write Approvals** menu item (yellow count badge) with tabs
    Waiting for me / Approved / Rejected / All.
* Managers do NOT get the admin menus (User Management, Applications).

## 3. Read / Write access requests
1. When anyone picks **Access Level = Read / Write**, a popup explains that a Manager must
   approve first. ("Use Read Only" switches back.)
2. Every active Manager is added to **To** automatically (the server also enforces this).
3. The request is saved as **Manager Approval Pending** (`PENDING_MANAGER`).
   Admin / DevOps can open it, but **Approve / Reject are disabled** with a yellow
   "Waiting for Manager approval" banner. The server refuses it too.
4. The Manager opens it → **Approve Read / Write** or **Reject** (reason required).
5. On approve, an email goes out automatically (same layout as the access-request email,
   signed by the Manager at the end) to the To / Cc the requester picked + all admins +
   the requester + the Manager. The request becomes **Requested** and the normal admin flow
   continues: Approve → Start Processing → Mark Access Given (success).
6. On reject the request is closed (Rejected) and the requester is emailed with the reason.
   Admins cannot override a Manager rejection.

Read Only requests work exactly as before (no Manager step).
If a **Manager** raises a Read / Write request themselves, the Manager step is marked as
approved automatically and it goes straight to the admins.
If there is **no active Manager**, a Read / Write request is refused with a clear message
(so it can never get stuck).

## 4. The requester always gets the email
The person who raised a request now gets a copy of every email about it, even if the
admin did not pick them in To / Cc:
* deployment outcome (success / failed / rolled back / rejected),
* access request outcome (access given / rejected) — and the approving Manager too,
* AWS issues: new emails when the status changes (In Progress / Resolved / Reopened),
  sent to the person who reported it (admins in Cc).

## 5. Applications → Edit name
Admin → Applications: every application (default or added) has an **Edit** button next to
its name. Renaming updates the dropdowns, its default To / Cc, its deployment ID series
(numbers keep counting), and the Project / App of existing requests.

## Files changed
Backend: `auth_helpers.py`, `models.py`, `serializers.py`, `logic.py`, `email_events.py`,
`main.py`, `voice.py`, `voice_form.py`, new test `tests/test_manager_role.py`.
DB: `db/schema.sql`, new `db/migrations/2026-12-10_manager_role.sql`.
Frontend: new `pages/ManagerApprovals.jsx`, new `constants/roles.js`; updated `App.jsx`,
`AuthContext.jsx`, `Sidebar.jsx`, `Dashboard.jsx`, `AccessRequests.jsx`, `AccessDetail.jsx`,
`Applications.jsx`, `UserManagement.jsx`, `Login.jsx`, `DeploymentRequests.jsx`,
`DeploymentDetail.jsx`, `AwsIssues.jsx`, `Badge.jsx`, `accessService.js`,
`applicationService.js`. `frontend/dist` rebuilt.
