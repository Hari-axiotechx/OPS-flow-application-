import json
import os
import sys

os.environ["DATABASE_URL"] = "sqlite:///./unused-test.db"
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import app.database as database
engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
database.engine = engine
Session = sessionmaker(bind=engine)
from app import models, logic
from app.auth_helpers import Ctx
from app.errors import ApiError
database.Base.metadata.create_all(engine)

db = Session()
counter = 0


def gen_id(_db, record_type):
    global counter
    counter += 1
    return f"{record_type[:3].upper()}-{counter:06d}"


logic.generate_id = gen_id


def user(user_id, name, email, role):
    person = models.User(
        id=user_id, name=name, email=email, password_hash="x", role=role,
        active=True, status="APPROVED", deleted=False, preferences={},
    )
    db.add(person)
    return person


devops = user("USR-1", "DevOps Engineer", "devops@example.com", "DevOps")
tagged_qa = user("USR-2", "Tagged QA", "tagged@example.com", "QA")
other_qa = user("USR-3", "Other QA", "other@example.com", "QA")
requester = user("USR-4", "Developer", "developer@example.com", "Developer")
observer = user("USR-5", "Tagged Developer", "observer@example.com", "Developer")
deployment = models.Deployment(
    id="DEP-1",
    project="Example",
    component="Frontend",
    platforms=json.dumps(["ANDROID"]),
    environment="QA",
    requester_id=requester.id,
    assigned_devops_id=devops.id,
    status="IN_PROGRESS",
    manager_required=False,
    email_recipients=json.dumps({"to": [tagged_qa.id], "cc": [observer.id]}),
    qa_test_results="{}",
    created_by=requester.email,
    updated_by=requester.email,
)
db.add(deployment)
db.commit()


def ctx(person):
    return Ctx(email=person.email, user=person)


def check(label, condition):
    if not condition:
        raise AssertionError(label)
    print("PASS", label)


def rejects(label, call, expected):
    try:
        call()
    except ApiError as error:
        check(label, expected.lower() in str(error).lower())
        db.rollback()
        return
    raise AssertionError(f"{label}: expected ApiError")


rejects(
    "DevOps cannot mark platform deployment successful directly",
    lambda: logic.handle_update_deployment_status(
        db, {"id": deployment.id, "newStatus": "COMPLETED_SUCCESS"}, ctx(devops)
    ),
    "tagged QA tester",
)

logic.handle_update_deployment_status(
    db, {"id": deployment.id, "newStatus": "DEPLOYED"}, ctx(devops)
)
db.commit()
check("Deploy Completed moves to DEPLOYED", deployment.status == "DEPLOYED")
check(
    "only selected QA gets ready notification",
    db.query(models.Notification).filter_by(recipient_id=tagged_qa.id, record_id=deployment.id).count() == 1
    and db.query(models.Notification).filter_by(recipient_id=other_qa.id, record_id=deployment.id).count() == 0,
)
rejects(
    "untagged QA cannot start testing",
    lambda: logic.handle_start_deployment_testing(db, {"id": deployment.id}, ctx(other_qa)),
    "selected",
)

logic.handle_start_deployment_testing(db, {"id": deployment.id}, ctx(tagged_qa))
db.commit()
check("tagged QA can start testing", deployment.status == "TESTING")

rejects(
    "test failure requires a reason",
    lambda: logic.handle_record_deployment_test(
        db, {"id": deployment.id, "testKey": "android_play_store", "result": "FAILED"}, ctx(tagged_qa)
    ),
    "reason",
)
rejects(
    "unknown platform test is refused",
    lambda: logic.handle_record_deployment_test(
        db, {"id": deployment.id, "testKey": "ios_testflight", "result": "PASSED"}, ctx(tagged_qa)
    ),
    "valid test",
)

logic.handle_record_deployment_test(
    db, {
        "id": deployment.id, "testKey": "android_play_store",
        "result": "FAILED", "reason": "The installed version will not launch.",
    }, ctx(tagged_qa)
)
db.commit()
logic.handle_record_deployment_test(
    db, {"id": deployment.id, "testKey": "android_play_store", "result": "PASSED"}, ctx(tagged_qa)
)
db.commit()
check(
    "retest retains the failed attempt and records the passing result",
    len(json.loads(deployment.qa_test_results)["android_play_store"]) == 2,
)
rejects(
    "all platform checks are required for completion",
    lambda: logic.handle_complete_deployment_testing(db, {"id": deployment.id}, ctx(tagged_qa)),
    "new apk",
)

logic.handle_record_deployment_test(
    db, {"id": deployment.id, "testKey": "android_new_apk", "result": "PASSED"}, ctx(tagged_qa)
)
db.commit()
logic.handle_complete_deployment_testing(db, {"id": deployment.id}, ctx(tagged_qa))
db.commit()
check("QA can complete after every required check passes", deployment.status == "COMPLETED_SUCCESS")
check(
    "tagged email recipient can see completed deployment",
    logic.can_view_item(observer, "DEPLOYMENT", deployment)
    and deployment.id in [
        row["Record ID"]
        for row in logic.handle_list_records(db, {"type": "DEPLOYMENT"}, ctx(observer))
    ],
)
check(
    "QA recipient still sees deployment after completion",
    deployment.id in [
        row["Record ID"]
        for row in logic.handle_list_records(db, {"type": "DEPLOYMENT"}, ctx(tagged_qa))
    ],
)
qa_list_record = next(
    row for row in logic.handle_list_records(db, {"type": "DEPLOYMENT"}, ctx(tagged_qa))
    if row["Record ID"] == deployment.id
)
check(
    "shared deployment identifies its requester",
    qa_list_record["RequesterName"] == requester.name
    and qa_list_record["RequesterEmail"] == requester.email,
)
check(
    "untagged QA cannot see someone else's deployment",
    not logic.can_view_item(other_qa, "DEPLOYMENT", deployment),
)

redeployment = models.Deployment(
    id="DEP-2",
    project="Redeployment Example",
    component="Backend",
    platforms=json.dumps(["IOS"]),
    environment="QA",
    requester_id=requester.id,
    assigned_devops_id=devops.id,
    status="TESTING",
    manager_required=False,
    email_recipients=json.dumps({"to": [tagged_qa.id], "cc": []}),
    qa_test_results=json.dumps({
        "ios_app_store": [{"result": "FAILED", "reason": "Old build crashes.", "cycle": 1}],
        "ios_testflight": [{"result": "PASSED", "reason": "", "cycle": 1}],
    }),
    qa_cycle=1,
    created_by=requester.email,
    updated_by=requester.email,
)
db.add(redeployment)
db.commit()
logic.handle_request_deployment_redeployment(db, {"id": redeployment.id}, ctx(tagged_qa))
db.commit()
check("failed QA can request redeployment", redeployment.status == "REDEPLOYMENT_NEEDED")
check(
    "assigned DevOps is notified of redeployment",
    db.query(models.Notification).filter_by(
        recipient_id=devops.id, record_id=redeployment.id,
        title="QA requested a redeployment",
    ).count() == 1,
)
redeployment_mail = next(
    (mail for mail in db.info.get("pending_emails", [])
     if mail.record_id == redeployment.id and "Redeployment Requested" in mail.subject),
    None,
)
check("QA redeployment request queues an email", redeployment_mail is not None)
if redeployment_mail:
    mail_recipients = {email.lower() for _, email in redeployment_mail.to + redeployment_mail.cc}
    check(
        "redeployment email reaches requester, assigned DevOps, and tagged QA",
        {requester.email, devops.email, tagged_qa.email}.issubset(mail_recipients),
    )
    check(
        "redeployment email includes failed QA check and reason",
        "Test the current App Store version" in redeployment_mail.text
        and "Old build crashes." in redeployment_mail.text,
    )
logic.handle_update_deployment_status(
    db, {"id": redeployment.id, "newStatus": "IN_PROGRESS"}, ctx(devops)
)
db.commit()
check("DevOps starts a new redeployment cycle", redeployment.status == "IN_PROGRESS" and redeployment.qa_cycle == 2)
logic.handle_update_deployment_status(
    db, {"id": redeployment.id, "newStatus": "DEPLOYED"}, ctx(devops)
)
db.commit()
testing_ready_mail = next(
    (mail for mail in db.info.get("pending_emails", [])
     if mail.record_id == redeployment.id and "Redeployment Complete" in mail.subject),
    None,
)
check("completed redeployment queues a QA retest email", testing_ready_mail is not None)
if testing_ready_mail:
    check(
        "retest email goes to tagged QA with a start-testing instruction",
        tagged_qa.email in {email for _, email in testing_ready_mail.to}
        and "Please start testing from your side" in testing_ready_mail.text
        and f"/deployments/{redeployment.id}" in testing_ready_mail.text,
    )
logic.handle_start_deployment_testing(db, {"id": redeployment.id}, ctx(tagged_qa))
db.commit()
logic.handle_record_deployment_test(
    db, {"id": redeployment.id, "testKey": "ios_app_store", "result": "PASSED"}, ctx(tagged_qa)
)
db.commit()
rejects(
    "prior cycle's passed test cannot satisfy new cycle",
    lambda: logic.handle_complete_deployment_testing(db, {"id": redeployment.id}, ctx(tagged_qa)),
    "testflight",
)
logic.handle_record_deployment_test(
    db, {"id": redeployment.id, "testKey": "ios_testflight", "result": "PASSED"}, ctx(tagged_qa)
)
db.commit()
logic.handle_complete_deployment_testing(db, {"id": redeployment.id}, ctx(tagged_qa))
db.commit()
redeployment_results = json.loads(redeployment.qa_test_results)
check(
    "retesting after redeployment preserves previous attempts",
    redeployment.status == "COMPLETED_SUCCESS"
    and redeployment_results["ios_app_store"][0]["cycle"] == 1
    and redeployment_results["ios_app_store"][-1]["cycle"] == 2,
)
first_page = logic.handle_list_records(
    db, {"type": "DEPLOYMENT", "limit": "1", "offset": "0"}, ctx(requester)
)
second_page = logic.handle_list_records(
    db, {"type": "DEPLOYMENT", "limit": "1", "offset": "1"}, ctx(requester)
)
check(
    "deployment list returns one row and indicates more results",
    len(first_page["records"]) == 1 and first_page["hasMore"],
)
check(
    "deployment list returns the next row without duplicates",
    len(second_page["records"]) == 1
    and first_page["records"][0]["Record ID"] != second_page["records"][0]["Record ID"],
)
filtered_page = logic.handle_list_records(
    db,
    {"type": "DEPLOYMENT", "limit": "20", "app": "Redeployment Example", "component": "Backend"},
    ctx(requester),
)
check(
    "deployment filters apply before pagination",
    [row["Record ID"] for row in filtered_page["records"]] == [redeployment.id]
    and not filtered_page["hasMore"],
)
shared_page = logic.handle_list_records(
    db, {"type": "DEPLOYMENT", "limit": "20"}, ctx(observer)
)
check(
    "paged deployments preserve shared-recipient visibility",
    [row["Record ID"] for row in shared_page["records"]] == [deployment.id],
)

check(
    "applicable platform testing requires platform selection",
    logic._deployment_testing_platforms({"platformTestingApplicable": True, "platforms": ["WEB"]}) == ["WEB"],
)
try:
    logic._deployment_testing_platforms({"platformTestingApplicable": True, "platforms": []})
except ApiError as error:
    check("applicable testing cannot omit all platforms", "at least one" in str(error).lower())
else:
    raise AssertionError("Applicable platform testing must require at least one platform")
check(
    "not-applicable testing requires no platform list",
    logic._deployment_testing_platforms({"platformTestingApplicable": False, "platforms": []}) == [],
)

db.close()
print("Deployment QA workflow checks passed.")
