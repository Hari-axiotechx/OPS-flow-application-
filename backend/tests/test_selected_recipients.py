# Run from the backend folder:  python tests/test_selected_recipients.py
# Deployment, Access and AWS-issue e-mails all copy the person who raised the request.
import json, os, sys
from datetime import timedelta
# The app's first (unused) engine config includes QueuePool options, which
# SQLite only accepts with a file-backed URL. The test replaces this engine
# immediately with its own in-memory StaticPool engine below.
os.environ["DATABASE_URL"] = "sqlite:///./unused-test.db"
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool
import app.database as database
engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
database.engine = engine
Session = sessionmaker(bind=engine)
from app import models, logic, ids, email_events
from app.config import settings
from app.errors import ApiError
from app.auth_helpers import Ctx
database.Base.metadata.create_all(engine)

_c = {}
def gen(db, rt):
    _c[rt] = _c.get(rt, 0) + 1
    return f"{ids.PREFIXES[rt]}-{_c[rt]:06d}"
logic.generate_id = gen
logic.generate_deployment_id = lambda db, project: gen(db, "DEPLOYMENT")

db = Session()
def user(i, name, email, role, power=False, prefs=None):
    u = models.User(id=i, name=name, email=email, password_hash="x", role=role, power=power, active=True,
                    status="APPROVED", preferences=prefs or {})
    db.add(u); return u
admin = user("USR-1", "Hari Admin", "hari@axiotechx.com", "DevOps", True)
eng   = user("USR-2", "Eswar DevOps", "eswar@axiotechx.com", "DevOps")
dev   = user("USR-3", "Keshava Dev", "keshava@axiotechx.com", "Developer")
qa    = user("USR-4", "Quincy QA", "qa@axiotechx.com", "QA")
quiet = user("USR-5", "Quiet Dev", "quiet@axiotechx.com", "Developer", prefs={"emailNotifications": False})
mgr   = user("USR-7", "Mona Manager", "mona@axiotechx.com", "Manager")
db.commit()
def ctx(u): return Ctx(email=u.email, user=u)

ok = fail = 0
def check(label, cond, extra=""):
    global ok, fail
    if cond: ok += 1; print("  PASS", label)
    else: fail += 1; print("  FAIL", label, extra)

def pending():
    return db.info.pop("pending_emails", [])
def addrs(pairs): return sorted(e for _, e in pairs)

ACCESS = {"accessType": "RDS", "project": "PG-Desk", "environment": "PROD", "userResource": "keshava",
          "permission": "Read Only", "reason": "Debug", "expiryDate": "2030-01-01"}
AWS = {"project": "PG-Desk", "service": "RDS", "errorMessage": "Timeout", "impact": "Login down"}
DEP = {"project": "PG-Desk", "component": "Frontend", "environment": "PROD", "dateTime": "2030-01-01T10:00",
       "githubUrl": "https://github.com/axiotechx/x", "githubBranch": "main",
       "pullRequestUrl": "https://github.com/axiotechx/x/pull/42",
       "applicationChangeDetails": "Deploy the reviewed application changes."}

print("== sender ==")
check("default sender is no-reply@axiotechx.com", settings.MAIL_FROM_ADDRESS == "no-reply@axiotechx.com", settings.MAIL_FROM_ADDRESS)
check("application clock uses India Standard Time", logic.now().utcoffset().total_seconds() == 19800)
check("datetime-local values are interpreted as India Standard Time",
      logic.parse_dt("2030-01-01T10:00").utcoffset().total_seconds() == 19800)

print("== recipient list for the search box ==")
opts = email_events.list_recipient_options(db)
check("all 6 active users listed", len(opts) == 6)
check("legacy opt-out does not disable email", [o for o in opts if o["id"] == "USR-5"][0]["emailOn"] is True)

print("== application email defaults ==")
try:
    logic.handle_admin_add_application(
        db,
        {"name": "Past date test application", "date": (logic.now().date() - timedelta(days=1)).isoformat()},
        ctx(admin),
    )
    check("past application date is rejected", False)
except ApiError as e:
    check("past application date is rejected", "past" in str(e))
    db.rollback(); pending()

saved = logic.handle_admin_set_application_email_defaults(
    db, {"name": "PG-Desk", "emailTo": ["USR-1"], "emailCc": ["USR-2"]}, ctx(admin)
)
check("per-application To/Cc defaults stored in existing config rows",
      saved["config"]["applicationEmailDefaults"]["PG-Desk"] == {"to": ["USR-1"], "cc": ["USR-2"]})
initialized = logic.handle_initialize_application_email_defaults(db, {}, ctx(admin))
check("first Applications page initialization clears previous To/Cc defaults",
      "PG-Desk" not in initialized["config"]["applicationEmailDefaults"])
saved = logic.handle_admin_set_application_email_defaults(
    db, {"name": "PG-Desk", "emailTo": ["USR-1"], "emailCc": ["USR-2"]}, ctx(admin)
)
reinitialized = logic.handle_initialize_application_email_defaults(db, {}, ctx(admin))
check("initialization does not clear defaults saved afterward",
      reinitialized["config"]["applicationEmailDefaults"]["PG-Desk"] == {"to": ["USR-1"], "cc": ["USR-2"]})
listed_apps = logic.handle_list_applications(db, ctx(admin))
pgdesk = next(row for row in listed_apps if row["name"] == "PG-Desk")
check("admin application table includes its email defaults",
      pgdesk["emailTo"] == ["USR-1"] and pgdesk["emailCc"] == ["USR-2"])

print("== access request ==")
application_request = logic.handle_create_access(
    db,
    {"fields": {"accessType": "Application", "project": "Ops Portal", "environment": "QA",
                "permission": "Testing", "reason": "Validate the release", "expiryDate": "2030-01-01"},
     "emailTo": ["USR-1"]},
    ctx(dev),
)
application_record = db.get(models.AccessRequest, application_request["record"]["Record ID"])
check("application access request does not require a server resource",
      application_record.user_resource in (None, "") and application_record.permission == "Testing")
pending()
try:
    logic.handle_create_access(
        db, {"fields": {**ACCESS, "expiryDate": (logic.now().date() - timedelta(days=1)).isoformat()}},
        ctx(dev),
    )
    check("past access expiry date is rejected", False)
except ApiError as e:
    check("past access expiry date is rejected", "past" in str(e))
    db.rollback(); pending()

try:
    logic.handle_create_access(
        db, {"fields": {**ACCESS, "userResource": ""}, "emailTo": ["USR-1"]}, ctx(dev)
    )
    check("server access still requires a user or resource", False)
except ApiError as e:
    check("server access still requires a user or resource", "User / Resource" in str(e))
    db.rollback(); pending()

r = logic.handle_create_access(db, {"fields": ACCESS, "sendEmail": True,
        "emailTo": ["USR-1"], "emailCc": ["USR-2", "USR-4"]}, ctx(dev))
m = pending()
check("one mail queued", len(m) == 1)
check("To = only the selected person", addrs(m[0].to) == ["hari@axiotechx.com"], m[0].to)
check("Cc = the selected people plus the requester",
      addrs(m[0].cc) == ["eswar@axiotechx.com", "keshava@axiotechx.com", "qa@axiotechx.com"], m[0].cc)
check("requester is auto-copied on the access request", "keshava@axiotechx.com" in addrs(m[0].cc))
check("reply-to is the requester", m[0].reply_to and m[0].reply_to[1] == "keshava@axiotechx.com")

print("== rules ==")
try:
    logic.handle_create_access(db, {"fields": ACCESS, "sendEmail": True, "emailTo": [], "emailCc": ["USR-2"]}, ctx(dev))
    check("ticked + no To -> refused", False)
except ApiError as e:
    check("ticked + no To -> refused", "To" in str(e)); db.rollback(); pending()
try:
    logic.handle_create_access(db, {"fields": ACCESS, "sendEmail": False, "emailTo": [], "emailCc": []}, ctx(dev))
    check("access: legacy sendEmail=false with no To -> still refused", False)
except ApiError:
    check("access: legacy sendEmail=false with no To -> still refused", True); db.rollback(); pending()
r = logic.handle_create_access(db, {"fields": ACCESS, "sendEmail": False, "emailTo": ["USR-1"], "emailCc": []}, ctx(dev))
check("access: sendEmail=false is ignored, mail is sent anyway", len(pending()) == 1)
check("access: API tells the browser who gets the mail", r["email"]["queued"] and r["email"]["to"] == ["Hari Admin"], r.get("email"))
logic.handle_create_access(db, {"fields": ACCESS, "sendEmail": True, "emailTo": ["USR-1", "USR-5"], "emailCc": ["USR-1", "USR-2"]}, ctx(dev))
m = pending()[0]
check("mandatory mail still reaches a person whose profile e-mail switch is off", "quiet@axiotechx.com" in addrs(m.to + m.cc), (m.to, m.cc))
check("same person in To and Cc stays in To only", addrs(m.to) == ["hari@axiotechx.com", "quiet@axiotechx.com"] and addrs(m.cc) == ["eswar@axiotechx.com", "keshava@axiotechx.com"], (m.to, m.cc))
logic.handle_create_access(db, {"fields": ACCESS, "sendEmail": True, "emailTo": ["USR-1"]}, ctx(quiet))
m = pending()
check("requester opted out in Profile -> access mail is STILL sent", len(m) == 1 and addrs(m[0].to) == ["hari@axiotechx.com"], m and m[0].to)
logic.handle_create_access(db, {"fields": ACCESS, "sendEmail": True, "emailTo": ["USR-999", "evil@x.com"]}, ctx(dev))
m = pending()
check("unknown ids / typed addresses never mailed; DevOps admin gets it instead of dropping it",
      len(m) == 1 and addrs(m[0].to + m[0].cc) == ["hari@axiotechx.com", "keshava@axiotechx.com"], m and (m[0].to, m[0].cc))

logic.handle_create_access(db, {"fields": ACCESS, "sendEmail": True, "emailTo": ["USR-1", "USR-3"]}, ctx(dev))
m = pending()[0]
check("requester already picked in To is not mailed twice",
      addrs(m.to + m.cc).count("keshava@axiotechx.com") == 1, (m.to, m.cc))

print("== deployment request ==")
try:
    logic.handle_create_deployment(
        db, {"fields": {**DEP, "pullRequestUrl": "not-a-url"}, "emailTo": ["USR-1"]}, ctx(dev)
    )
    check("deployment request requires an HTTPS PR URL", False)
except ApiError as e:
    check("deployment request requires an HTTPS PR URL", "HTTPS" in str(e))
    db.rollback(); pending()

deployment_result = logic.handle_create_deployment(
    db, {"fields": DEP, "sendEmail": True, "emailTo": ["USR-2", "USR-1"], "emailCc": ["USR-4"]}, ctx(dev)
)
m = pending()
check("deployment application change details are saved",
      deployment_result["record"]["ApplicationChangeDetails"] == DEP["applicationChangeDetails"])
check("deployment mail includes selected To, Manager approval recipient, and requester copy",
      len(m) == 1 and addrs(m[0].to) == ["eswar@axiotechx.com", "hari@axiotechx.com", "mona@axiotechx.com"]
      and addrs(m[0].cc) == ["keshava@axiotechx.com", "qa@axiotechx.com"], m and (m[0].to, m[0].cc))
check("deployment email contains the pull request but no acknowledge action",
      "https://github.com/axiotechx/x/pull/42" in m[0].html and "I acknowledge" not in m[0].html)
created_dep = db.get(models.Deployment, deployment_result["record"]["Record ID"])
saved_recipients = json.loads(created_dep.attachments)
check("pull request URL is stored in its dedicated deployment database column",
      created_dep.pull_request_url == DEP["pullRequestUrl"]
      and deployment_result["record"]["PullRequestURL"] == DEP["pullRequestUrl"])
check("original deployment To/Cc ids persist in existing attachment metadata",
      saved_recipients["emailToIds"] == ["USR-2", "USR-1"]
      and saved_recipients["emailCcIds"] == ["USR-4"])

try:
    logic.handle_create_deployment(
        db, {"fields": {**DEP, "applicationChangeDetails": ""}, "emailTo": ["USR-1"]}, ctx(dev)
    )
    check("application change details are mandatory", False)
except ApiError as e:
    check("application change details are mandatory", "required" in str(e).lower())
    db.rollback(); pending()
try:
    logic.handle_create_deployment(
        db, {"fields": {**DEP, "applicationChangeDetails": "x" * 301}, "emailTo": ["USR-1"]}, ctx(dev)
    )
    check("application change details are limited to 300 characters", False)
except ApiError as e:
    check("application change details are limited to 300 characters", "300 characters" in str(e))
    db.rollback(); pending()
char_limit_result = logic.handle_create_deployment(
    db, {"fields": {**DEP, "applicationChangeDetails": "x" * 300}, "emailTo": ["USR-1"]}, ctx(dev)
)
check("application change details allow exactly 300 characters",
      len(char_limit_result["record"]["ApplicationChangeDetails"]) == 300)
pending()

app_change_file = {
    "name": "application-changes.pdf",
    "data": "data:application/pdf;base64,JVBERi0xLjQ=",
}
app_file_result = logic.handle_create_deployment(
    db,
    {"fields": {**DEP, "project": "Application file test", "dateTime": "2031-01-01T10:00",
                "applicationChangeDetails": "", "attachments": {"appChangeFile": app_change_file}},
     "emailTo": ["USR-1"]},
    ctx(dev),
)
app_file_record = db.get(models.Deployment, app_file_result["record"]["Record ID"])
check("application change file is saved and returned with the deployment",
      json.loads(app_file_record.attachments)["appChangeFile"] == app_change_file
      and json.loads(app_file_result["record"]["Attachments"])["appChangeFile"] == app_change_file)
pending()

long_db_files = [
    {"name": f"{'QA Automation Environment Documentation ' * 2}{index}.docx",
     "data": "data:application/vnd.openxmlformats-officedocument.wordprocessingml.document;base64,AA=="}
    for index in range(1, 4)
]
long_name_result = logic.handle_create_deployment(
    db,
    {"fields": {**DEP, "component": "Backend", "dbChange": True,
                "attachments": {"dbFiles": long_db_files}},
     "emailTo": ["USR-1"]},
    ctx(dev),
)
long_name_record = db.get(models.Deployment, long_name_result["record"]["Record ID"])
check("deployment filename summary fits the production VARCHAR(100) column",
      len(long_name_record.db_change_file_name) <= 100, long_name_record.db_change_file_name)
check("all uploaded DB filenames remain stored in the attachments JSON",
      all(file["name"] in long_name_record.attachments for file in long_db_files))
pending()

print("== approval acknowledgement ==")
ack_request = logic.handle_create_deployment(
    db, {"fields": {**DEP, "dateTime": "2032-01-01T10:00"}, "emailTo": ["USR-1", "USR-2"],
          "emailCc": ["USR-4"]}, ctx(dev)
)
pending()
ack_dep = db.get(models.Deployment, ack_request["record"]["Record ID"])
logic.handle_manager_decide_deployment(
    db, {"deploymentId": ack_dep.id, "decision": "APPROVE"}, ctx(mgr)
)
pending()
ack_dep.assigned_devops_id = eng.id
logic.handle_update_deployment_status(db, {"id": ack_dep.id, "newStatus": "APPROVED"}, ctx(eng))
ack_mail = pending()
check("approval automatically queues the I acknowledge message to original To recipients",
      len(ack_mail) == 1 and addrs(ack_mail[0].to) == ["eswar@axiotechx.com", "hari@axiotechx.com"]
      and "I acknowledge" in ack_mail[0].text and eng.name in ack_mail[0].text,
      (ack_mail[0].to, ack_mail[0].text) if ack_mail else "no email")
check("approval acknowledgement retains original Cc and requester copy",
      addrs(ack_mail[0].cc) == ["keshava@axiotechx.com", "qa@axiotechx.com"])

try:
    logic.handle_create_deployment(
        db, {"fields": {**DEP, "pullRequestUrl": ""}, "emailTo": ["USR-1"]}, ctx(dev)
    )
    check("deployment request requires PR link", False)
except ApiError as e:
    check("deployment request requires PR link", "Pull Request URL" in str(e))
    db.rollback(); pending()

# PR link is mandatory for PROD only - QA may leave it empty.
qa_ok = logic.handle_create_deployment(
    db, {"fields": {**DEP, "environment": "QA", "pullRequestUrl": "", "dateTime": "2033-01-01T10:00"},
         "emailTo": ["USR-1"]}, ctx(dev)
)
check("QA deployment can be raised without a PR link", qa_ok["record"]["PullRequestURL"] == "")
pending()
try:
    logic.handle_create_deployment(
        db, {"fields": {**DEP, "environment": "QA", "pullRequestUrl": "not-a-url", "dateTime": "2033-02-01T10:00"},
             "emailTo": ["USR-1"]}, ctx(dev)
    )
    check("QA deployment still rejects a malformed PR link", False)
except ApiError as e:
    check("QA deployment still rejects a malformed PR link", "Pull Request URL" in str(e))
    db.rollback(); pending()

try:
    logic.handle_create_deployment(db, {"fields": DEP, "sendEmail": False, "emailTo": []}, ctx(dev))
    check("deployment: no To -> refused (mail is mandatory)", False)
except ApiError as e:
    check("deployment: no To -> refused (mail is mandatory)", "To" in str(e)); db.rollback(); pending()
r = logic.handle_create_deployment(db, {"fields": DEP, "sendEmail": False, "emailTo": ["USR-1"]}, ctx(dev))
check("deployment: sendEmail=false ignored, mail sent", len(pending()) == 1 and r["email"]["queued"])
logic.handle_create_deployment(db, {"fields": DEP, "emailTo": ["USR-1"]}, ctx(quiet))
check("deployment: requester with e-mail switch off still sends", len(pending()) == 1)
check("recipient list marks DevOps admins (used to pre-fill 'To')",
      [o["id"] for o in email_events.list_recipient_options(db) if o["admin"]] == ["USR-1"])

print("== rejected deployment resubmission ==")
rejected_request = logic.handle_create_deployment(
    db, {"fields": {**DEP, "dateTime": "2031-01-15T10:00"}, "emailTo": ["USR-1"]}, ctx(dev)
)
pending()
rejected_dep = db.get(models.Deployment, rejected_request["record"]["Record ID"])
logic.handle_manager_decide_deployment(
    db, {"deploymentId": rejected_dep.id, "decision": "APPROVE"}, ctx(mgr)
)
pending()
try:
    logic.handle_update_deployment_status(
        db, {"id": rejected_dep.id, "newStatus": "APPROVED"}, ctx(admin)
    )
    check("cannot approve before assignment", False)
except ApiError as e:
    check("cannot approve before assignment", "Assign" in str(e))
rejected_dep.assigned_devops_id = eng.id
rejected_result = logic.handle_update_deployment_status(
    db, {
        "id": rejected_request["record"]["Record ID"],
        "newStatus": "REJECTED",
        "reason": "Please update the rollout plan.",
        "emailTo": ["USR-3", "USR-1"],
    }, ctx(admin)
)
rejected_mail = pending()
check("reject action queues an email to selected requester and admin",
      rejected_result["newStatus"] == "REJECTED" and len(rejected_mail) == 1
      and addrs(rejected_mail[0].to) == ["hari@axiotechx.com", "keshava@axiotechx.com"])
check("rejection email includes the reason and red failure accent",
      "Please update the rollout plan." in rejected_mail[0].html and "#fee2e2" in rejected_mail[0].html)
check("deployment outcome email includes the person who performed the action",
      "hari@axiotechx.com" in addrs(rejected_mail[0].to + rejected_mail[0].cc))

resubmit_fields = {**DEP, "project": "Resubmit Test", "dateTime": "2031-02-01T10:00"}
created = logic.handle_create_deployment(
    db, {"fields": resubmit_fields, "emailTo": ["USR-1"]}, ctx(dev)
)
pending()
resubmit_dep = db.get(models.Deployment, created["record"]["Record ID"])
logic.handle_manager_decide_deployment(
    db, {"deploymentId": resubmit_dep.id, "decision": "APPROVE"}, ctx(mgr)
)
pending()
resubmit_dep.status = "REJECTED"
resubmit_dep.rejection_reason = "Please correct the rollout details."
resubmit_dep.failure_reason = "stale failure"
resubmit_dep.rollback_reason = "stale rollback"
resubmit_dep.resolved_by = admin.email
resubmit_dep.resolved_at = logic.now()
db.flush()
try:
    logic.handle_resubmit_deployment(
        db, {"id": resubmit_dep.id, "fields": resubmit_fields, "emailTo": ["USR-1"]}, ctx(qa)
    )
    check("another requester cannot edit and resubmit", False)
except ApiError:
    check("another requester cannot edit and resubmit", resubmit_dep.status == "REJECTED")

resubmit_fields["githubBranch"] = "release"
resubmit_fields["pullRequestUrl"] = "https://github.com/axiotechx/x/pull/43"
resubmitted = logic.handle_resubmit_deployment(
    db, {"id": resubmit_dep.id, "fields": resubmit_fields, "emailTo": ["USR-1"]}, ctx(dev)
)
mail = pending()
check("requester can resubmit and re-enter Manager approval", resubmitted["record"]["Status"] == "PENDING_MANAGER")
check("resubmission updates the edited fields", resubmit_dep.github_branch == "release")
check("resubmission updates the dedicated pull request URL column",
      resubmit_dep.pull_request_url == resubmit_fields["pullRequestUrl"])
check("resubmission clears rejection and stale resolution details",
      not resubmit_dep.rejection_reason and not resubmit_dep.failure_reason
      and not resubmit_dep.rollback_reason and resubmit_dep.resolved_by is None
      and resubmit_dep.resolved_at is None)
check("resubmission queues the mandatory deployment email with the sky-blue accent",
      len(mail) == 1 and mail[0].to[0][1] == "hari@axiotechx.com"
      and "Resubmitted" in mail[0].subject and "#e0f2fe" in mail[0].html)

access_created = logic.handle_create_access(
    db, {"fields": ACCESS, "emailTo": ["USR-1"]}, ctx(dev)
)
pending()
access_record = db.get(models.AccessRequest, access_created["record"]["Record ID"])
email_events.access_status_changed(db, admin, access_record, "REJECTED", "Not approved", ["USR-1"], [])
access_mail = pending()
check("rejected access-request emails retain the yellow-green access accent",
      len(access_mail) == 1 and "#ecfccb" in access_mail[0].html and "#fee2e2" not in access_mail[0].html)

print("== AWS (production) issue ==")
aws_created = logic.handle_create_aws_issue(
    db, {"fields": AWS, "sendEmail": True, "emailTo": ["USR-2"], "emailCc": ["USR-1"]}, ctx(dev)
)
m = pending()
check("AWS issue now sends mail", len(m) == 1 and "AWS Issue" in m[0].subject)
check("AWS To/Cc as picked plus requester copy",
      addrs(m[0].to) == ["eswar@axiotechx.com"]
      and addrs(m[0].cc) == ["hari@axiotechx.com", "keshava@axiotechx.com"])
check("Developer can view own AWS issue",
      logic.handle_get_record(db, aws_created["record"]["Record ID"], ctx(dev))["record"]["Record ID"] == aws_created["record"]["Record ID"])
logic.handle_create_aws_issue(db, {"fields": AWS, "sendEmail": False, "emailTo": ["USR-5"]}, ctx(admin))
m = pending()
check("legacy opt-out and sendEmail=false cannot disable AWS email",
      len(m) == 1 and addrs(m[0].to) == ["quiet@axiotechx.com"]
      and addrs(m[0].cc) == ["hari@axiotechx.com"], m and (m[0].to, m[0].cc))
try:
    logic.handle_create_aws_issue(db, {"fields": AWS, "sendEmail": True, "emailTo": []}, ctx(admin))
    check("AWS email with no To -> refused", False)
except ApiError:
    check("AWS email with no To -> refused", True); db.rollback(); pending()

print("== user approval email ==")
new_user = models.User(id="USR-6", name="New User", email="new.user@axiotechx.com",
                       password_hash="x", requested_role="QA", active=False, status="PENDING")
db.add(new_user)
db.flush()
logic.handle_admin_approve_user(db, {"id": new_user.id, "role": "QA"}, ctx(admin))
approval_mail = pending()
check("newly approved account automatically receives an approval email",
      len(approval_mail) == 1 and addrs(approval_mail[0].to) == ["new.user@axiotechx.com"]
      and "approved" in approval_mail[0].subject.lower())

print(f"\nRESULT: {ok} passed, {fail} failed")
sys.exit(1 if fail else 0)