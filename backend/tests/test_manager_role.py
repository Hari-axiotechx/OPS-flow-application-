# Run from the backend folder:  python tests/test_manager_role.py
# Manager role: Read / Write access requests need a Manager's approval before an admin can act,
# Managers are e-mailed automatically, requesters always get a copy, and applications can be renamed.
import json, os, sys
os.environ["DATABASE_URL"] = "sqlite:///./unused-test.db"
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool
import app.database as database
engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
database.engine = engine
Session = sessionmaker(bind=engine)
from app import models, logic, ids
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
def user(i, name, email, role, power=False, active=True):
    u = models.User(id=i, name=name, email=email, password_hash="x", role=role, power=power, active=active,
                    status="APPROVED", preferences={})
    db.add(u); return u
admin = user("USR-1", "Hari Admin", "hari@axiotechx.com", "DevOps", True)
eng   = user("USR-2", "Eswar DevOps", "eswar@axiotechx.com", "DevOps")
dev   = user("USR-3", "Keshava Dev", "keshava@axiotechx.com", "Developer")
qa    = user("USR-4", "Quincy QA", "qa@axiotechx.com", "QA")
mgr   = user("USR-5", "Mona Manager", "mona@axiotechx.com", "Manager")
mgr2  = user("USR-6", "Mark Manager", "mark@axiotechx.com", "Manager")
db.commit()
def ctx(u): return Ctx(email=u.email, user=u)

ok = fail = 0
def check(label, cond, extra=""):
    global ok, fail
    if cond: ok += 1; print("  PASS", label)
    else: fail += 1; print("  FAIL", label, extra)
def raises(label, fn, needle=""):
    try:
        fn(); check(label, False, "no error raised")
    except ApiError as e:
        check(label, needle.lower() in str(e).lower(), str(e))
        db.rollback(); pending()
def pending(): return db.info.pop("pending_emails", [])
def addrs(pairs): return {e for _, e in pairs}
def everyone(m): return addrs(m.to) | addrs(m.cc)

ACCESS = {"accessType": "RDS", "project": "PG-Desk", "environment": "PROD", "userResource": "keshava",
          "permission": "Read Only", "reason": "Debug", "expiryDate": "2030-01-01"}
RW = {**ACCESS, "permission": "Read / Write", "reason": "Hotfix data"}

print("== role ==")
check("Manager is a valid role", "Manager" in logic.handle_get_config(db)["roles"])
r = logic.handle_admin_create_user(db, {"name": "New Mgr", "email": "newmgr@axiotechx.com", "mobile": "9876543210",
                                        "password": "Secret1!x", "role": "Manager"}, ctx(admin))
check("admin can create a Manager user", r["user"]["role"] == "Manager"); db.commit(); pending()
newmgr = db.get(models.User, r["user"]["id"]); newmgr.active = False; db.commit()   # keep the rest simple

print("== Read Only: normal flow, no Manager ==")
email_access = logic.handle_create_access(db, {"fields": ACCESS, "emailTo": ["USR-2"]}, ctx(dev))
access_request_mail = pending()
check("access request is sent inline and always copies active admins",
      len(access_request_mail) == 1 and access_request_mail[0].send_inline
      and "hari@axiotechx.com" in addrs(access_request_mail[0].cc))
ro = logic.handle_create_access(db, {"fields": ACCESS, "emailTo": ["USR-1"]}, ctx(dev)); db.commit()
mails = pending()
check("Read Only starts as REQUESTED", ro["record"]["Status"] == "REQUESTED")
check("Read Only does not need a Manager", ro["record"]["ManagerRequired"] is False)
check("Managers are NOT mailed for Read Only", not (everyone(mails[0]) & {"mona@axiotechx.com", "mark@axiotechx.com"}))

print("== Read / Write: Manager first ==")
rw = logic.handle_create_access(db, {"fields": RW, "emailTo": ["USR-1"], "emailCc": ["USR-4"]}, ctx(dev)); db.commit()
rid = rw["record"]["Record ID"]
mails = pending()
check("Read / Write starts as PENDING_MANAGER", rw["record"]["Status"] == "PENDING_MANAGER")
check("response tells the browser a Manager is needed", rw["managerApprovalRequired"] is True)
check("every Manager is put in To automatically",
      {"mona@axiotechx.com", "mark@axiotechx.com"} <= addrs(mails[0].to), mails[0].to)
check("requester still gets a copy", "keshava@axiotechx.com" in everyone(mails[0]))
check("subject says Manager approval is needed", "Manager approval" in mails[0].subject, mails[0].subject)
n = db.query(models.Notification).filter_by(recipient_id="USR-5", record_id=rid).count()
check("Manager gets an in-app notification", n == 1)

raises("admin CANNOT approve before the Manager",
       lambda: logic.handle_update_access_status(db, {"id": rid, "newStatus": "APPROVED"}, ctx(admin)), "Manager")
raises("admin CANNOT reject before the Manager",
       lambda: logic.handle_update_access_status(db, {"id": rid, "newStatus": "REJECTED", "reason": "x"}, ctx(admin)), "Manager")
raises("a Developer cannot decide", lambda: logic.handle_manager_decide_access(
    db, {"id": rid, "decision": "APPROVE"}, ctx(dev)), "Manager only")
raises("Manager rejection needs a reason", lambda: logic.handle_manager_decide_access(
    db, {"id": rid, "decision": "REJECT"}, ctx(mgr)), "reason")

print("== Manager can see it ==")
rows = logic.handle_list_manager_approvals(db, {}, ctx(mgr))
check("Manager approvals list has the R/W request only", [x["Record ID"] for x in rows] == [rid], rows)
check("list shows requester name", rows[0]["RequesterName"] == "Keshava Dev")
check("pending filter works", len(logic.handle_list_manager_approvals(db, {"managerStatus": "PENDING"}, ctx(mgr))) == 1)
check("Manager can open the R/W record", logic.handle_get_record(db, rid, ctx(mgr))["record"]["Status"] == "PENDING_MANAGER")
raises("Manager cannot open someone's Read Only record",
       lambda: logic.handle_get_record(db, ro["record"]["Record ID"], ctx(mgr)), "not found")
mine = logic.handle_list_records(db, {"type": "ACCESS"}, ctx(mgr))
check("Manager's own list (My Access Requests) is empty", mine == [])
raises("DevOps cannot use the Manager list", lambda: logic.handle_list_manager_approvals(db, {}, ctx(admin)), "Manager only")

print("== Manager approves ==")
res = logic.handle_manager_decide_access(db, {"id": rid, "decision": "APPROVE", "reason": "OK for 7 days"}, ctx(mgr)); db.commit()
mails = pending()
check("status moves to REQUESTED (admin's turn)", res["record"]["Status"] == "REQUESTED")
check("ManagerStatus APPROVED, decided by Mona", res["record"]["ManagerStatus"] == "APPROVED" and res["record"]["ManagerID"] == "USR-5")
m = mails[0]
check("approval mail goes to admins in To", "hari@axiotechx.com" in addrs(m.to), m.to)
check("approval mail reuses the requester's To/Cc (QA in Cc)", "qa@axiotechx.com" in everyone(m))
check("requester and Manager get the approval mail",
      {"keshava@axiotechx.com", "mona@axiotechx.com"} <= everyone(m))
check("approval mail is signed by the Manager", "Mona Manager" in m.text and "Manager" in m.text)
check("approval mail subject", "Approved by Manager" in m.subject, m.subject)
check("reply-to is the Manager", m.reply_to and m.reply_to[1] == "mona@axiotechx.com")
raises("second decision is refused", lambda: logic.handle_manager_decide_access(
    db, {"id": rid, "decision": "REJECT", "reason": "x"}, ctx(mgr2)), "already")

print("== then the normal admin flow ==")
logic.handle_update_access_status(db, {"id": rid, "newStatus": "APPROVED"}, ctx(admin)); db.commit(); pending()
logic.handle_update_access_status(db, {"id": rid, "newStatus": "IN_PROGRESS"}, ctx(admin)); db.commit(); pending()
logic.handle_update_access_status(db, {"id": rid, "newStatus": "ACCESS_GIVEN", "emailTo": ["USR-1"]}, ctx(admin)); db.commit()
mails = pending()
check("access given", db.get(models.AccessRequest, rid).status == "ACCESS_GIVEN")
check("access-given mail reaches requester even when admin picked only himself",
      "keshava@axiotechx.com" in everyone(mails[0]), everyone(mails[0]))
check("access-given mail reaches the approving Manager", "mona@axiotechx.com" in everyone(mails[0]))

print("== Manager rejects ==")
rw2 = logic.handle_create_access(db, {"fields": RW, "emailTo": ["USR-1"]}, ctx(qa)); db.commit(); pending()
rid2 = rw2["record"]["Record ID"]
logic.handle_manager_decide_access(db, {"id": rid2, "decision": "REJECT", "reason": "Not needed"}, ctx(mgr2)); db.commit()
mails = pending()
acc2 = db.get(models.AccessRequest, rid2)
check("rejected by Manager -> REJECTED", acc2.status == "REJECTED" and acc2.rejection_reason == "Not needed")
check("rejection mail to requester", "qa@axiotechx.com" in everyone(mails[0]))
check("rejection mail does not pull admins into To", "hari@axiotechx.com" in everyone(mails[0]))  # they were picked
raises("admin cannot override a Manager rejection",
       lambda: logic.handle_update_access_status(db, {"id": rid2, "newStatus": "APPROVED"}, ctx(admin)), "rejected")

print("== Manager raises their own Read / Write ==")
own = logic.handle_create_access(db, {"fields": RW, "emailTo": ["USR-1"]}, ctx(mgr)); db.commit(); pending()
check("own R/W skips the Manager step", own["record"]["Status"] == "REQUESTED" and own["record"]["ManagerStatus"] == "APPROVED")
logic.handle_update_access_status(db, {"id": own["record"]["Record ID"], "newStatus": "APPROVED"}, ctx(admin)); db.commit(); pending()
check("admin can approve it straight away", db.get(models.AccessRequest, own["record"]["Record ID"]).status == "APPROVED")

print("== no active Manager ==")
mgr.active = False; mgr2.active = False; db.commit()
raises("R/W is refused when nobody can approve it",
       lambda: logic.handle_create_access(db, {"fields": RW, "emailTo": ["USR-1"]}, ctx(dev)), "no active Manager")
raises("deployment is refused when nobody can approve it",
       lambda: logic.handle_create_deployment(db, {"fields": {}, "emailTo": ["USR-1"]}, ctx(dev)), "no active Manager")
mgr.active = True; mgr2.active = True; db.commit()

print("== Manager raises deployments / AWS issues like a Developer ==")
DEP = {"project": "PG-Desk", "component": "Frontend", "environment": "QA", "dateTime": "2030-01-01T10:00",
       "githubUrl": "https://github.com/axiotechx/x", "githubBranch": "main",
       "applicationChangeDetails": "Deploy the reviewed application changes."}
d = logic.handle_create_deployment(db, {"fields": DEP, "emailTo": ["USR-1"]}, ctx(mgr)); db.commit(); pending()
check("Manager can raise a deployment", d["record"]["Status"] == "REQUESTED")
deployment_rows = logic.handle_list_records(db, {"type": "DEPLOYMENT"}, ctx(eng))
check("deployment list includes requester name and email",
      deployment_rows[0]["RequesterName"] == "Mona Manager"
      and deployment_rows[0]["RequesterEmail"] == "mona@axiotechx.com")
dep = db.get(models.Deployment, d["record"]["Record ID"])
dep.assigned_devops_id = "USR-2"; db.commit()
for st in ("APPROVED", "IN_PROGRESS"):
    logic.handle_update_deployment_status(db, {"id": dep.id, "newStatus": st}, ctx(eng)); db.commit(); pending()
logic.handle_update_deployment_status(db, {"id": dep.id, "newStatus": "COMPLETED_SUCCESS", "emailTo": ["USR-1"]}, ctx(eng)); db.commit()
mails = pending()
check("deployment outcome mail reaches the requester even if not picked",
      "mona@axiotechx.com" in everyone(mails[-1]), everyone(mails[-1]))

print("== Developer deployment needs Manager approval ==")
dev_dep_result = logic.handle_create_deployment(
    db, {"fields": {**DEP, "dateTime": "2030-02-01T10:00"}, "emailTo": ["USR-2"]}, ctx(dev)
)
dev_dep_id = dev_dep_result["record"]["Record ID"]
dev_dep = db.get(models.Deployment, dev_dep_id)
db.commit()
request_mail = pending()
check("Developer deployment waits for Manager", dev_dep.status == "PENDING_MANAGER"
      and dev_dep.manager_status == "PENDING")
check("request email is synchronous and reaches Manager plus admin",
      len(request_mail) == 1 and request_mail[0].send_inline
      and "mona@axiotechx.com" in addrs(request_mail[0].to)
      and "hari@axiotechx.com" in addrs(request_mail[0].cc))
check("Manager deployment approval list contains pending request",
      dev_dep_id in [r["Record ID"] for r in logic.handle_list_manager_deployment_approvals(
          db, {"managerStatus": "PENDING"}, ctx(mgr))])
raises("DevOps cannot change status before Manager approval",
       lambda: logic.handle_update_deployment_status(
           db, {"id": dev_dep_id, "newStatus": "APPROVED"}, ctx(admin)), "Manager")
raises("admin cannot assign before Manager approval",
       lambda: logic.handle_reassign_deployment(
           db, {"id": dev_dep_id, "newDevOpsId": eng.id}, ctx(admin)), "Manager")
approval = logic.handle_manager_decide_deployment(
    db, {"deploymentId": dev_dep_id, "decision": "APPROVE", "note": "Approved for release"}, ctx(mgr)
)
db.commit()
approval_mail = pending()
check("Manager approval moves deployment to DevOps queue",
      approval["record"]["Status"] == "REQUESTED" and approval["record"]["ManagerStatus"] == "APPROVED")
check("Manager decision email reaches requester, Manager, and admin",
      len(approval_mail) == 1 and approval_mail[0].send_inline
      and {"hari@axiotechx.com", "keshava@axiotechx.com", "mona@axiotechx.com"}
      <= everyone(approval_mail[0]))
logic.handle_reassign_deployment(db, {"id": dev_dep_id, "newDevOpsId": eng.id}, ctx(admin))
logic.handle_update_deployment_status(db, {"id": dev_dep_id, "newStatus": "APPROVED"}, ctx(eng))
db.commit(); pending()
check("normal DevOps workflow proceeds after Manager approval", dev_dep.status == "APPROVED")

rejected_dep_result = logic.handle_create_deployment(
    db, {"fields": {**DEP, "dateTime": "2030-03-01T10:00"}, "emailTo": ["USR-1"]}, ctx(qa)
)
rejected_dep_id = rejected_dep_result["record"]["Record ID"]
db.commit()
pending()
rejected_decision = logic.handle_manager_decide_deployment(
    db, {"deploymentId": rejected_dep_id, "decision": "REJECT", "note": "Not ready"}, ctx(mgr2)
)
db.commit(); pending()
check("Manager rejection closes deployment and records reason",
      rejected_decision["record"]["Status"] == "REJECTED"
      and rejected_decision["record"]["ManagerStatus"] == "REJECTED"
      and rejected_decision["record"]["ManagerNote"] == "Not ready")

aws = logic.handle_create_aws_issue(db, {"fields": {"project": "PG-Desk", "service": "RDS", "errorMessage": "Timeout",
                                                    "impact": "Down"}, "emailTo": ["USR-1"]}, ctx(mgr)); db.commit(); pending()
aid = aws["record"]["Record ID"]
logic.handle_update_aws_issue(db, {"id": aid, "newStatus": "IN_PROGRESS"}, ctx(eng)); db.commit()
mails = pending()
check("AWS issue status change e-mails the reporter", mails and "mona@axiotechx.com" in addrs(mails[0].to))
logic.handle_update_aws_issue(db, {"id": aid, "newStatus": "RESOLVED", "fields": {"resolution": "Restarted"}}, ctx(eng)); db.commit()
mails = pending()
check("AWS issue resolved e-mail to reporter, mentions resolution",
      mails and "mona@axiotechx.com" in addrs(mails[0].to) and "Restarted" in mails[0].text)

print("== rename application ==")
logic.handle_admin_set_application_email_defaults(db, {"name": "PG-Desk", "emailTo": ["USR-1"], "emailCc": ["USR-2"]}, ctx(admin))
# The real app stores default names as config rows (seed); do the same here.
import app.seed as seed_mod
seed_mod.generate_id = gen
_add_config_if_missing = seed_mod._add_config_if_missing
for a in logic.DEFAULT_APPS: _add_config_if_missing(db, "APPLICATION", a)
db.commit()
raises("rename to an existing name is refused",
       lambda: logic.handle_admin_rename_application(db, {"oldName": "PG-Desk", "newName": "axiokidz"}, ctx(admin)), "already exists")
raises("non-admin cannot rename",
       lambda: logic.handle_admin_rename_application(db, {"oldName": "PG-Desk", "newName": "X"}, ctx(mgr)), "Admin only")
res = logic.handle_admin_rename_application(db, {"oldName": "PG-Desk", "newName": "PG Desk Pro"}, ctx(admin)); db.commit()
cfg = res["config"]
check("new name in dropdowns, old name gone", "PG Desk Pro" in cfg["applications"] and "PG-Desk" not in cfg["applications"])
check("dropdown keeps its position", cfg["applications"][0] == "PG Desk Pro", cfg["applications"])
check("default To/Cc moved to the new name", cfg["applicationEmailDefaults"].get("PG Desk Pro") == {"to": ["USR-1"], "cc": ["USR-2"]})
check("existing requests renamed", db.query(models.AccessRequest).filter_by(project="PG-Desk").count() == 0
      and db.query(models.AccessRequest).filter_by(project="PG Desk Pro").count() >= 3)
check("deployment series kept (1)", db.get(models.DeploymentSeries, "pg desk pro").series == 1)
_add_config_if_missing(db, "APPLICATION", "PG-Desk"); db.commit()
check("startup seed does not bring the old name back", "PG-Desk" not in logic.handle_get_config(db)["applications"])
logic.handle_admin_add_application(db, {"name": "Stylo-New", "date": "2030-01-01"}, ctx(admin)); db.commit()
res = logic.handle_admin_rename_application(db, {"oldName": "Stylo-New", "newName": "Stylo-Next"}, ctx(admin)); db.commit()
check("admin-added application can be renamed", "Stylo-Next" in res["config"]["applications"]
      and db.query(models.Application).filter_by(name="Stylo-Next").count() == 1)
raises("name longer than 30 characters is refused",
       lambda: logic.handle_admin_rename_application(db, {"oldName": "Stylo-Next", "newName": "x" * 31}, ctx(admin)), "30")

print(f"\nRESULT: {ok} passed, {fail} failed")
sys.exit(1 if fail else 0)
