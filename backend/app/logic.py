"""
Every function here is a direct port of the matching handler in the old
Google Apps Script backend (backend/Code.gs in the original project).
Same validation, same status transitions, same audit trail — just
running against Postgres instead of a spreadsheet.
"""
from datetime import date, datetime
from zoneinfo import ZoneInfo
import hashlib
import json
import random
import re
from urllib.parse import urlparse

from sqlalchemy import func, or_, String, Text
from sqlalchemy.orm import Session, defer

from .models import (
    User, Deployment, AccessRequest, Issue, AwsIssue, AuditLog, ConfigValue,
    Notification, Application,
)
from .auth_helpers import (
    Ctx, ROLES, REQUESTER_ROLES, require_auth, require_role, require_admin, is_admin,
    is_manager, require_manager,
    find_user_by_email, find_user_by_normalized_mobile, find_user_by_identifier,
    normalize_mobile,
)
from .security import hash_password, verify_password, make_session_token
from .ids import generate_id, generate_deployment_id
from .config import settings
from .errors import ApiError
from . import email_events
from .serializers import (
    user_public, user_admin_row, deployment_record, access_record, issue_record, audit_entry,
    notification_record, application_record,
)

DEFAULT_APPS = ["PG-Desk", "Stylo-Customer", "Stylo-Captain", "Axiokidz"]
DEFAULT_ENVS = ["DEV", "QA", "UAT", "PROD"]
DEFAULT_ACCESS_TYPES = ["RDS", "IAM", "IAM Permissions", "App Access", "Jenkins", "AWS Permissions", "Other"]
DEFAULT_PRIORITIES = ["Low", "Medium", "High", "Critical"]
APP_EMAIL_TO_PREFIX = "APP_TO_"
APP_EMAIL_CC_PREFIX = "APP_CC_"
APP_EMAIL_DEFAULTS_INITIALIZED_KEY = "APP_EMAIL_DEFAULTS_INITIALIZED_V1"
DB_CHANGE_FILE_NAME_MAX_LENGTH = 100


def _app_email_config_key(prefix: str, application: str) -> str:
    digest = hashlib.sha256(application.strip().casefold().encode("utf-8")).hexdigest()[:40]
    return prefix + digest

DEPLOYMENT_TRANSITIONS = {
    # PENDING_MANAGER has no DevOps transitions: only a Manager decision can
    # move it into the normal deployment workflow.
    "REQUESTED": ["APPROVED", "REJECTED"],
    "APPROVED": ["IN_PROGRESS"],
    "IN_PROGRESS": ["DEPLOYED", "COMPLETED_SUCCESS", "COMPLETED_FAILED", "ROLLED_BACK"],
    "REDEPLOYMENT_NEEDED": ["IN_PROGRESS"],
}
ACCESS_TRANSITIONS = {
    # PENDING_MANAGER is deliberately missing: only a Manager can move a Read / Write
    # request out of it (handle_manager_decide_access) — not DevOps, not even an admin.
    "REQUESTED": ["APPROVED", "REJECTED"],
    "APPROVED": ["IN_PROGRESS"],
    "IN_PROGRESS": ["ACCESS_GIVEN"],
}
LISTABLE_TYPES = ["DEPLOYMENT", "ACCESS", "ISSUE", "AWS_ISSUE"]
# The Issue Tracker module was removed from the UI, so it is no longer searched.
SEARCH_TYPES = ["DEPLOYMENT", "ACCESS", "AWS_ISSUE"]

# Common AWS services offered in the AWS Issue "Service" dropdown. The
# frontend also lets the user type any value that isn't in this list
# (a custom service), so this is a suggestion list, not a hard enum.
AWS_SERVICES = [
    "EC2", "S3", "RDS", "Lambda", "VPC", "IAM", "CloudFront", "Route 53",
    "ECS", "EKS", "DynamoDB", "CloudWatch", "SNS", "SQS", "API Gateway",
    "Elastic Beanstalk", "ELB / ALB", "EBS", "CloudFormation", "KMS",
    "Secrets Manager", "ElastiCache", "Redshift", "Kinesis",
    "Step Functions", "SES", "WAF", "ACM", "CodePipeline", "CodeBuild",
    "CodeDeploy", "Auto Scaling", "Elastic IP", "NAT Gateway", "EFS",
    "Athena", "Glue", "CloudTrail", "Systems Manager", "Other",
]


def now() -> datetime:
    return datetime.now(ZoneInfo("Asia/Kolkata"))


def parse_dt(value):
    """Best-effort parse of a datetime string (accepts the value coming
    straight out of an HTML <input type="datetime-local">, or a full ISO
    timestamp). Falls back to `now()` if it can't be parsed."""
    if isinstance(value, datetime):
        return value.replace(tzinfo=ZoneInfo("Asia/Kolkata")) if value.tzinfo is None else value
    if not value:
        return now()
    text = str(value).strip()
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
        return parsed.replace(tzinfo=ZoneInfo("Asia/Kolkata")) if parsed.tzinfo is None else parsed
    except ValueError:
        return now()


def is_past(dt: datetime) -> bool:
    """Safely check whether `dt` is already in the past.

    Values coming straight out of an HTML <input type="datetime-local">
    (e.g. "2026-09-26T14:09") have no timezone info at all, so `parse_dt`
    returns a naive `datetime`. Comparing a naive datetime directly against
    the timezone-aware `now()` above raises
    `TypeError: can't compare offset-naive and offset-aware datetimes` —
    which was silently turning every "createDeployment" call into an error
    response, no matter what date/time was picked. This picks the right
    "now" to compare against depending on whether `dt` is aware.
    """
    if dt.tzinfo is not None:
        return dt < now()
    return dt < now().replace(tzinfo=None)


def _require_not_past_date(value: str, label: str) -> None:
    try:
        selected_date = date.fromisoformat(str(value).strip())
    except (TypeError, ValueError):
        raise ApiError(f"{label} must be a valid date.")
    if selected_date < now().date():
        raise ApiError(f"{label} cannot be in the past.")


def log_audit(db: Session, related_id: str, action: str, performed_by: str,
               new_value: str = "", reason: str = "", previous_value: str = ""):
    record_id = generate_id(db, "AUDIT")
    db.add(AuditLog(
        id=record_id, audit_action=action, related_record_id=related_id,
        performed_by=performed_by, previous_value=previous_value or "",
        new_value=new_value or "", reason=reason or "", created_by=performed_by,
        created_at=now(), deleted=False,
    ))


def get_audit_trail(db: Session, record_id: str) -> list[dict]:
    rows = (
        db.query(AuditLog)
        .filter(AuditLog.related_record_id == record_id)
        .order_by(AuditLog.created_at.asc())
        .all()
    )
    return [audit_entry(a) for a in rows]


# =====================================================================
# Notifications (bell icon, top-right of the header)
# =====================================================================

STATUS_LABELS = {
    "REQUESTED": "Requested", "APPROVED": "Approved", "REJECTED": "Rejected",
    "IN_PROGRESS": "In progress", "DEPLOYED": "Deploy completed",
    "TESTING": "QA testing", "REDEPLOYMENT_NEEDED": "Redeployment needed",
    "COMPLETED_SUCCESS": "Deployed successfully",
    "COMPLETED_FAILED": "Deployment failed", "ROLLED_BACK": "Rolled back",
    "ACCESS_GIVEN": "Access given", "OPEN": "Open", "RESOLVED": "Resolved",
    "PENDING_MANAGER": "Waiting for Manager approval",
}

ROLE_MSG = "Please select a valid role (Developer, QA, DevOps or Manager)."


def is_write_permission(permission) -> bool:
    """'Read / Write' (or any custom level that grants write) needs a Manager's approval first."""
    return "write" in str(permission or "").lower()


def _label(status) -> str:
    return STATUS_LABELS.get(status, str(status or "").replace("_", " ").title())


def _active_user_ids(db: Session, role: str | None = None, admins_only: bool = False) -> list[str]:
    q = db.query(User).filter(User.active.is_(True), User.status == "APPROVED", User.deleted.is_(False))
    if role:
        q = q.filter(User.role == role)
    if admins_only:
        q = q.filter(User.role == "DevOps", User.power.is_(True))
    return [u.id for u in q.all()]


def notify(db: Session, recipient_ids, title: str, message: str = "", *, kind: str = "info",
           link: str = "", record_id: str = "", actor: User | None = None):
    """Create one notification per recipient. The person who performed the
    action never notifies themselves. Duplicate ids are collapsed."""
    seen = set()
    actor_id = actor.id if actor else None
    for rid in recipient_ids or []:
        if not rid or rid in seen or rid == actor_id:
            continue
        seen.add(rid)
        db.add(Notification(
            id=generate_id(db, "NOTIFICATION"), recipient_id=rid, kind=kind,
            title=title, message=message, link=link, record_id=record_id or None,
            actor=(actor.name if actor else "System"), read=False, created_at=now(),
        ))


def handle_list_notifications(db: Session, params: dict, ctx: Ctx) -> dict:
    user = require_auth(ctx)
    try:
        limit = max(1, min(int(params.get("limit") or 50), 200))
    except (TypeError, ValueError):
        limit = 50
    base = db.query(Notification).filter(Notification.recipient_id == user.id)
    unread = base.filter(Notification.read.is_(False)).count()
    rows = base.order_by(Notification.read.asc(), Notification.created_at.desc()).limit(limit).all()
    return {"items": [notification_record(n) for n in rows], "unreadCount": unread}


def handle_mark_notification_read(db: Session, body: dict, ctx: Ctx) -> dict:
    user = require_auth(ctx)
    n = db.get(Notification, body.get("id"))
    if not n or n.recipient_id != user.id:
        raise ApiError("Notification not found.")
    n.read = True
    return {"id": n.id}


def handle_delete_notification(db: Session, body: dict, ctx: Ctx) -> dict:
    user = require_auth(ctx)
    notification_id = body.get("id")
    if not isinstance(notification_id, str) or not notification_id:
        raise ApiError("Notification not found.")
    n = db.get(Notification, notification_id)
    if not n or n.recipient_id != user.id:
        return {"id": notification_id}
    db.delete(n)
    return {"id": n.id}


def handle_mark_all_notifications_read(db: Session, body: dict, ctx: Ctx) -> dict:
    user = require_auth(ctx)
    updated = (
        db.query(Notification)
        .filter(Notification.recipient_id == user.id, Notification.read.is_(False))
        .update({Notification.read: True}, synchronize_session=False)
    )
    return {"updated": updated}


# ---------------------------------------------------------------------
# Generic record lookup across all four record types, by ID prefix
# (DEP-/ACC-/ISS-/AWS-), same trick the old backend used.
# ---------------------------------------------------------------------

_MODEL_BY_TYPE = {
    "DEPLOYMENT": Deployment,
    "ACCESS": AccessRequest,
    "ISSUE": Issue,
    "AWS_ISSUE": AwsIssue,
    "USER": User,
}


def find_record(db: Session, record_id: str):
    """Returns (obj, type) or (None, None)."""
    prefix = str(record_id).split("-")[0]
    prefix_to_type = {"DEP": "DEPLOYMENT", "ACC": "ACCESS", "ISS": "ISSUE",
                       "AWS": "AWS_ISSUE", "USR": "USER"}
    rtype = prefix_to_type.get(prefix)
    if not rtype:
        return None, None
    model = _MODEL_BY_TYPE[rtype]
    obj = db.get(model, record_id)
    return obj, rtype


def _to_dict(obj, rtype: str, full: bool = False) -> dict:
    """full=True is used only when a single record is opened (it includes the uploaded DB file)."""
    if rtype == "DEPLOYMENT":
        return deployment_record(obj, with_file=full)
    if rtype == "ACCESS":
        return access_record(obj)
    if rtype in ("ISSUE", "AWS_ISSUE"):
        return issue_record(obj, rtype, with_file=full)
    raise ApiError("Unsupported record type.")


def light_query(db: Session, model):
    """Query for lists / search: never loads the big base64 DB-change file column."""
    q = db.query(model)
    if model is Deployment:
        q = q.options(defer(Deployment.db_change_file_data), defer(Deployment.attachments))
    elif model is AwsIssue:
        q = q.options(defer(AwsIssue.error_file_data), defer(AwsIssue.impact_file_data))
    return q


def can_view_record(user: User, rtype: str) -> bool:
    if is_admin(user):
        return True
    if rtype == "AWS_ISSUE":
        return user.role in ("Developer", "QA", "DevOps", "Manager")
    return True


def sees_all_records(user: User) -> bool:
    """DevOps engineers and the Admin see every deployment / access / AWS request."""
    return bool(user) and (user.role == "DevOps" or is_admin(user))


def _deployment_recipient_ids(dep) -> set[str]:
    try:
        recipients = json.loads(getattr(dep, "email_recipients", "") or "{}")
    except (TypeError, ValueError):
        recipients = {}
    return set(email_events._ids(recipients.get("to")) + email_events._ids(recipients.get("cc")))


def _deployment_qa_users(db: Session, dep) -> list[User]:
    recipient_ids = _deployment_recipient_ids(dep)
    if not recipient_ids:
        return []
    return (
        db.query(User)
        .filter(
            User.id.in_(recipient_ids), User.role == "QA", User.active.is_(True),
            User.status == "APPROVED", User.deleted.is_(False),
        )
        .order_by(User.name)
        .all()
    )


def _required_qa_tests(platforms) -> list[dict]:
    if isinstance(platforms, str):
        try:
            platforms = json.loads(platforms or "[]")
        except (TypeError, ValueError):
            platforms = []
    selected = {str(platform).upper() for platform in platforms or []}
    checks = []
    if "WEB" in selected:
        checks.append({"key": "web_app", "platform": "WEB", "label": "Test the deployed web application"})
    if "ANDROID" in selected:
        checks.extend([
            {"key": "android_play_store", "platform": "ANDROID", "label": "Test the current Play Store version"},
            {"key": "android_new_apk", "platform": "ANDROID", "label": "Test the new APK"},
        ])
    if "IOS" in selected:
        checks.extend([
            {"key": "ios_app_store", "platform": "IOS", "label": "Test the current App Store version"},
            {"key": "ios_testflight", "platform": "IOS", "label": "Test the new TestFlight build"},
        ])
    return checks


def _qa_test_attempts(dep) -> dict:
    try:
        results = json.loads(getattr(dep, "qa_test_results", None) or "{}")
    except (TypeError, ValueError):
        raise ApiError("Saved QA test results are invalid.")
    if not isinstance(results, dict):
        raise ApiError("Saved QA test results are invalid.")
    for attempts in results.values():
        if not isinstance(attempts, list) or any(not isinstance(item, dict) for item in attempts):
            raise ApiError("Saved QA test results are invalid.")
    return results


def _require_deployment_qa(db: Session, dep, ctx: Ctx) -> User:
    user = require_role(ctx, ["QA"])
    if user.id not in _deployment_recipient_ids(dep):
        raise ApiError("Only QA users selected in this deployment's To or Cc list can test it.")
    if user not in _deployment_qa_users(db, dep):
        raise ApiError("Your QA account is no longer active for this deployment.")
    return user


def _notify_deployment_qa_participants(db: Session, dep, title: str, message: str, actor: User):
    recipient_ids = [dep.requester_id, dep.assigned_devops_id]
    recipient_ids.extend(qa.id for qa in _deployment_qa_users(db, dep))
    notify(db, recipient_ids, title, message, kind="deployment",
           link=f"/deployments/{dep.id}", record_id=dep.id, actor=actor)


def can_view_item(user: User, rtype: str, obj) -> bool:
    """One specific record: allowed kind of record AND (sees everything OR raised by this user)."""
    if not can_view_record(user, rtype):
        return False
    if sees_all_records(user) or getattr(obj, "requester_id", None) == user.id:
        return True
    if rtype in ("ACCESS", "DEPLOYMENT") and is_manager(user) and bool(
        getattr(obj, "manager_required", False)
    ):
        return True
    return rtype == "DEPLOYMENT" and user.id in _deployment_recipient_ids(obj)


def active_devops_users(db: Session) -> list[dict]:
    rows = (
        db.query(User)
        .filter(User.role == "DevOps", User.active.is_(True), User.status == "APPROVED")
        .all()
    )
    return [user_public(u) for u in rows]


# =====================================================================
# Profile
# =====================================================================

def handle_update_profile(db: Session, body: dict, ctx: Ctx) -> dict:
    user = require_auth(ctx)

    name = str(body.get("name") or "").strip()
    preferences = body.get("preferences") if isinstance(body.get("preferences"), dict) else (user.preferences or {})

    if name:
        user.name = name

    if body.get("mobile") is not None:
        mobile = normalize_mobile(body.get("mobile"))
        if not (len(mobile) == 10 and mobile.isdigit()):
            raise ApiError("Enter a valid 10-digit mobile number.")
        duplicate = find_user_by_normalized_mobile(db, mobile, user.id)
        if duplicate:
            raise ApiError("That mobile number is already registered to another account.")
        old_mobile = user.mobile
        user.mobile = mobile
        if old_mobile != mobile:
            log_audit(db, user.id, "PROFILE_MOBILE_CHANGE", user.email, mobile, "", old_mobile or "")

    if body.get("newPassword"):
        if not body.get("currentPassword"):
            raise ApiError("Current password is required to set a new password.")
        if not verify_password(body["currentPassword"], user.password_hash):
            raise ApiError("Current password is incorrect.")
        _check_password_strength(body["newPassword"])
        if body["newPassword"] != body.get("confirmPassword"):
            raise ApiError("New passwords do not match.")
        user.password_hash = hash_password(body["newPassword"])
        log_audit(db, user.id, "PASSWORD_CHANGE", user.email, "Password updated")

    user.preferences = preferences
    user.updated_by = user.email
    user.updated_at = now()
    if body.get("preferences"):
        log_audit(db, user.id, "PREFERENCES_CHANGE", user.email, json.dumps(preferences))

    db.flush()
    return {"user": user_public(user)}


# =====================================================================
# Auth
# =====================================================================

PASSWORD_RULE_MSG = ("Password must be at least 8 characters and include 1 capital letter, "
                     "1 number and 1 special character.")


def _check_password_strength(password) -> None:
    p = str(password or "")
    if (len(p) < 8 or not re.search(r"[A-Z]", p) or not re.search(r"\d", p)
            or not re.search(r"[^A-Za-z0-9]", p)):
        raise ApiError(PASSWORD_RULE_MSG)


def handle_register(db: Session, body: dict) -> dict:
    name, email, password = body.get("name"), body.get("email"), body.get("password")
    mobile, role = body.get("mobile"), body.get("role")
    if not name or not email or not password:
        raise ApiError("Name, email and password are required.")
    allowed_domain = (settings.ALLOWED_EMAIL_DOMAIN or "").strip().lower()
    if allowed_domain and not email.strip().lower().endswith("@" + allowed_domain):
        raise ApiError(f"Only @{allowed_domain} email addresses can register.")
    if not mobile:
        raise ApiError("Mobile number is required.")
    normalized_mobile = normalize_mobile(mobile)
    if not re.fullmatch(r"[6-9]\d{9}", normalized_mobile):
        raise ApiError("Enter a valid 10-digit mobile number starting with 6, 7, 8 or 9.")
    _check_password_strength(password)
    if not role or role not in ROLES:
        raise ApiError(ROLE_MSG)
    if find_user_by_email(db, email):
        raise ApiError("An account with this email already exists.")
    if find_user_by_normalized_mobile(db, normalized_mobile):
        raise ApiError("An account with this mobile number already exists.")

    record_id = generate_id(db, "USER")
    ts = now()
    db.add(User(
        id=record_id, name=name, email=email, mobile=normalized_mobile,
        password_hash=hash_password(password), role=None, requested_role=role,
        power=False, active=False, status="PENDING",
        created_by=email, created_at=ts, updated_by=email, updated_at=ts, deleted=False,
        preferences={},
    ))
    log_audit(db, record_id, "CREATED", email, role, "Registered, pending approval")
    notify(db, _active_user_ids(db, admins_only=True), "New user waiting for approval",
           f"{name} ({email}) registered as {role}.", kind="user", link="/users", record_id=record_id)
    db.flush()
    email_events.user_registered(db, db.get(User, record_id), role)
    return {"message": "Registration submitted. An admin will approve your account."}


def handle_admin_create_user(db: Session, body: dict, ctx: Ctx) -> dict:
    admin = require_admin(ctx)
    name = str(body.get("name") or "").strip()
    email = str(body.get("email") or "").strip().lower()
    mobile = normalize_mobile(body.get("mobile"))
    password = body.get("password")
    role = body.get("role")
    power = role == "DevOps" and body.get("power") is True

    if not name or not email or not mobile or not isinstance(password, str) or not password:
        raise ApiError("Name, email, mobile number and password are required.")
    if len(name) > 30:
        raise ApiError("Name must be 30 characters or fewer.")
    if len(email) > 254:
        raise ApiError("Email address must be 254 characters or fewer.")
    _check_password_strength(password)
    if len(password.encode("utf-8")) > 72:
        raise ApiError("Password must be 72 bytes or fewer.")
    if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email):
        raise ApiError("Enter a valid email address.")
    allowed_domain = (settings.ALLOWED_EMAIL_DOMAIN or "").strip().lower()
    if allowed_domain and not email.endswith("@" + allowed_domain):
        raise ApiError(f"Only @{allowed_domain} email addresses can be added.")
    if not re.fullmatch(r"[6-9]\d{9}", mobile):
        raise ApiError("Enter a valid 10-digit mobile number starting with 6, 7, 8 or 9.")
    if role not in ROLES:
        raise ApiError(ROLE_MSG)
    if find_user_by_email(db, email):
        raise ApiError("An account with this email already exists.")
    if db.query(User).filter(User.mobile == mobile).first():
        raise ApiError("An account with this mobile number already exists.")

    record_id = generate_id(db, "USER")
    ts = now()
    user = User(
        id=record_id, name=name, email=email, mobile=mobile,
        password_hash=hash_password(password), role=role, requested_role=None,
        power=power, active=True, status="APPROVED",
        created_by=admin.email, created_at=ts, updated_by=admin.email, updated_at=ts,
        deleted=False, preferences={},
    )
    db.add(user)
    db.flush()
    log_audit(db, record_id, "CREATED", admin.email, role,
              "Created by admin; active and approved" + (" with admin power" if power else ""))
    email_events.queue_admin_created_user_email(db, admin, user)
    return {"user": user_admin_row(user), "emailQueued": True}


def handle_login(db: Session, body: dict) -> dict:
    identifier = body.get("identifier") or body.get("email")
    password = body.get("password")
    user = find_user_by_identifier(db, identifier)
    if not user or not verify_password(password or "", user.password_hash):
        raise ApiError("Invalid email/mobile or password.")
    if user.status == "PENDING":
        raise ApiError("Your account is pending admin approval.")
    if user.status == "REJECTED":
        raise ApiError("Your registration was rejected. Contact an admin.")
    if not user.active:
        raise ApiError("Your account has been deactivated.")

    token = make_session_token(user.email)
    return {"token": token, "user": user_public(user)}


def handle_request_password_reset(db: Session, body: dict) -> dict:
    email = body.get("email")
    if not email:
        raise ApiError("Email is required.")
    user = find_user_by_email(db, email)
    # Don't reveal whether the email exists — respond the same way either way.
    if user:
        otp = f"{random.randint(100000, 999999)}"
        user.reset_otp = otp
        user.reset_otp_expiry = int((now().timestamp() + settings.OTP_TTL_MINUTES * 60) * 1000)
        email_events.queue_password_reset_email(db, user, otp)
    return {"message": "If that email is registered, a reset code has been sent to it."}


def handle_reset_password(db: Session, body: dict) -> dict:
    email, otp, new_password = body.get("email"), body.get("otp"), body.get("newPassword")
    if not email or not otp or not new_password:
        raise ApiError("Email, code and new password are all required.")
    user = find_user_by_email(db, email)
    if not user:
        raise ApiError("Invalid code. Please request a new one.")
    stored_otp = str(user.reset_otp or "")
    expiry = user.reset_otp_expiry or 0
    if not stored_otp or stored_otp != str(otp).strip():
        raise ApiError("Invalid code. Please check and try again.")
    if not expiry or now().timestamp() * 1000 > expiry:
        raise ApiError("This code has expired. Please request a new one.")
    _check_password_strength(new_password)

    user.password_hash = hash_password(new_password)
    user.reset_otp = None
    user.reset_otp_expiry = None
    user.updated_by = user.email
    user.updated_at = now()
    log_audit(db, user.id, "PASSWORD_RESET", user.email, "", "Reset via emailed OTP")
    return {"message": "Password updated. You can now sign in with your email or mobile number."}


# =====================================================================
# Bootstrap / config / listing / search
# =====================================================================

def handle_bootstrap(db: Session, ctx: Ctx) -> dict:
    user = require_auth(ctx)
    return {"user": user_public(user), "config": handle_get_config(db)}


def handle_get_config_for_user(db: Session, ctx: Ctx) -> dict:
    require_auth(ctx)
    return handle_get_config(db)


def handle_get_config(db: Session) -> dict:
    rows = db.query(ConfigValue).filter(ConfigValue.deleted.is_(False)).all()
    by_key: dict[str, list[str]] = {}
    app_email_defaults: dict[str, dict[str, list[str]]] = {}
    for r in rows:
        if r.config_key.startswith(APP_EMAIL_TO_PREFIX):
            app_email_defaults.setdefault(r.config_key, {"to": [], "cc": []})["to"].append(r.config_value)
            continue
        elif r.config_key.startswith(APP_EMAIL_CC_PREFIX):
            app_email_defaults.setdefault(r.config_key, {"to": [], "cc": []})["cc"].append(r.config_value)
            continue
        if r.config_value not in by_key.setdefault(r.config_key, []):
            by_key[r.config_key].append(r.config_value)
    applications = list(by_key.get("APPLICATION") or DEFAULT_APPS)
    for a in db.query(Application).order_by(Application.created_at.asc()).all():
        if a.name.lower() not in {x.lower() for x in applications}:
            applications.append(a.name)
    defaults = {}
    for name in applications:
        recipient_defaults = app_email_defaults.get(_app_email_config_key(APP_EMAIL_TO_PREFIX, name), {})
        cc_defaults = app_email_defaults.get(_app_email_config_key(APP_EMAIL_CC_PREFIX, name), {})
        if recipient_defaults.get("to") or cc_defaults.get("cc"):
            defaults[name] = {
                "to": recipient_defaults.get("to", []),
                "cc": cc_defaults.get("cc", []),
            }
    return {
        "applications": applications,
        "applicationEmailDefaults": defaults,
        "environments": by_key.get("ENVIRONMENT") or DEFAULT_ENVS,
        "accessTypes": by_key.get("ACCESS_TYPE") or DEFAULT_ACCESS_TYPES,
        "priorities": DEFAULT_PRIORITIES,
        "roles": ROLES,
    }


def handle_list_records(db: Session, params: dict, ctx: Ctx) -> list[dict] | dict:
    user = require_auth(ctx)
    rtype = params.get("type")
    if rtype not in LISTABLE_TYPES:
        raise ApiError(f"Unknown record type: {rtype}")
    paginated_deployments = rtype == "DEPLOYMENT" and params.get("limit") not in (None, "")
    limit = None
    offset = 0
    if paginated_deployments:
        try:
            limit = max(1, min(100, int(params.get("limit"))))
            offset = max(0, int(params.get("offset") or 0))
        except (TypeError, ValueError):
            raise ApiError("Deployment list pagination values must be valid integers.")
    include_deleted = str(params.get("includeDeleted")) == "true"
    mine_only = str(params.get("mineOnly")) == "true" or not sees_all_records(user)
    status = params.get("status")

    if not can_view_record(user, rtype):
        return []

    model = _MODEL_BY_TYPE[rtype]
    q = light_query(db, model)
    if not include_deleted and hasattr(model, "deleted"):
        q = q.filter(model.deleted.is_(False))
    if status:
        if paginated_deployments:
            statuses = [value.strip() for value in str(status).split(",") if value.strip()]
            if statuses:
                q = q.filter(model.status.in_(statuses))
        else:
            q = q.filter(model.status == status)
    if paginated_deployments:
        if mine_only:
            visible_to_user = [
                Deployment.requester_id == user.id,
                Deployment.email_recipients.contains(f'"{user.id}"'),
            ]
            if is_manager(user):
                visible_to_user.append(Deployment.manager_required.is_(True))
            q = q.filter(or_(*visible_to_user))
        if str(params.get("view") or "").lower() == "raised":
            q = q.filter(Deployment.requester_id == user.id)
        if params.get("component"):
            q = q.filter(Deployment.component == params["component"])
        if params.get("app"):
            q = q.filter(func.lower(Deployment.project) == str(params["app"]).lower())
        page_rows = (
            q.order_by(model.created_at.desc(), model.id.desc())
            .offset(offset)
            .limit(limit + 1)
            .all()
        )
        has_more = len(page_rows) > limit
        rows = page_rows[:limit]
    else:
        rows = q.order_by(model.created_at.desc()).all()

    if rtype == "DEPLOYMENT" and mine_only and not paginated_deployments:
        rows = [row for row in rows if can_view_item(user, rtype, row)]
        if str(params.get("view") or "").lower() == "raised":
            rows = [row for row in rows if row.requester_id == user.id]
    elif mine_only and rtype != "DEPLOYMENT":
        rows = [row for row in rows if row.requester_id == user.id]
    records = [_to_dict(r, rtype) for r in rows]
    if rtype == "DEPLOYMENT" and rows:
        requester_ids = {row.requester_id for row in rows if row.requester_id}
        requesters = {
            requester.id: requester
            for requester in db.query(User).filter(User.id.in_(requester_ids)).all()
        } if requester_ids else {}
        for row, record in zip(rows, records):
            requester = requesters.get(row.requester_id)
            record["RequesterName"] = requester.name if requester else ""
            record["RequesterEmail"] = requester.email if requester else ""
    if paginated_deployments:
        return {
            "records": records,
            "hasMore": has_more,
            "nextOffset": offset + len(records),
        }
    return records


def handle_get_record(db: Session, record_id: str, ctx: Ctx) -> dict:
    user = require_auth(ctx)
    obj, rtype = find_record(db, record_id)
    if not obj or getattr(obj, "deleted", False) or rtype not in LISTABLE_TYPES:
        raise ApiError("Record not found.")
    if not can_view_record(user, rtype):
        raise ApiError("Forbidden.")
    if not can_view_item(user, rtype, obj):
        raise ApiError("Record not found.")   # someone else's request: behaves as if it does not exist
    record = _to_dict(obj, rtype, full=True)
    if rtype == "ACCESS":
        requester = db.get(User, obj.requester_id) if obj.requester_id else None
        manager = db.get(User, obj.manager_id) if obj.manager_id else None
        record["RequesterName"] = requester.name if requester else ""
        record["ManagerName"] = manager.name if manager else ""
    elif rtype == "DEPLOYMENT":
        requester = db.get(User, obj.requester_id) if obj.requester_id else None
        manager = db.get(User, obj.manager_id) if obj.manager_id else None
        record["RequesterName"] = requester.name if requester else ""
        record["RequesterEmail"] = requester.email if requester else ""
        record["ManagerName"] = manager.name if manager else ""
        record["CanTest"] = user.role == "QA" and user.id in _deployment_recipient_ids(obj)
        record["QATesters"] = [
            {"id": qa.id, "name": qa.name, "email": qa.email}
            for qa in _deployment_qa_users(db, obj)
        ]
        record["RequiredQATests"] = _required_qa_tests(getattr(obj, "platforms", None))
    return {"record": record, "audit": get_audit_trail(db, record_id)}


def handle_list_users(db: Session, ctx: Ctx) -> list[dict]:
    require_admin(ctx)
    rows = db.query(User).order_by(User.created_at.desc()).all()
    return [user_admin_row(u) for u in rows]


def handle_list_devops_users(db: Session, ctx: Ctx) -> list[dict]:
    require_auth(ctx)
    return active_devops_users(db)


def handle_list_email_recipients(db: Session, ctx: Ctx) -> list[dict]:
    """People that can be searched and picked in the To / Cc boxes of the request forms."""
    require_auth(ctx)
    return email_events.list_recipient_options(db)


def handle_send_test_email(db: Session, body: dict, ctx: Ctx) -> dict:
    """Admin only. Sends a real test e-mail RIGHT NOW (not in the background) and returns the
    mail server's real answer, so a broken SMTP / SES set-up can be diagnosed from the app."""
    from . import mailer
    user = require_admin(ctx)
    target = (body.get("to") or user.email or "").strip()
    if "@" not in target:
        raise ApiError("Enter a valid e-mail address.")
    if not mailer.settings.MAIL_ENABLED:
        raise ApiError("E-mail is switched off on the server: set MAIL_ENABLED=true in the .env file and restart the backend.")
    try:
        result = mailer.send_test(target)
    except mailer.MailError as e:
        raise ApiError(f"Test e-mail failed: {e}")
    except Exception as e:
        raise ApiError(f"Test e-mail failed: {mailer._short(e, 300)}")
    failed = result.get("failed") or {}
    if failed:
        raise ApiError("Not delivered: " + "; ".join(f"{a}: {w}" for a, w in failed.items()))
    return {"sentTo": target, "provider": mailer.settings.MAIL_PROVIDER}


def handle_search(db: Session, q: str, ctx: Ctx) -> list[dict]:
    user = require_auth(ctx)
    if not q or not q.strip():
        return []
    needle = q.strip()
    esc = needle.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    results = []
    for rtype in SEARCH_TYPES:
        if not can_view_record(user, rtype):
            continue
        model = _MODEL_BY_TYPE[rtype]
        # The database does the matching (text columns only, never the big file column);
        # only the matching rows are loaded and turned into dicts.
        cols = [c for c in model.__table__.columns
                if isinstance(c.type, (String, Text))
                and c.name not in ("db_change_file_data", "error_file_data", "impact_file_data")]
        query = light_query(db, model)
        if hasattr(model, "deleted"):
            query = query.filter(model.deleted.is_(False))
        if not sees_all_records(user):
            query = query.filter(model.requester_id == user.id)
        query = query.filter(or_(*[c.ilike(f"%{esc}%", escape="\\") for c in cols]))
        for r in query.order_by(model.created_at.desc()).limit(30).all():
            if not can_view_item(user, rtype, r):
                continue
            results.append(_to_dict(r, rtype))
            if len(results) >= 30:
                return results
    return results


# =====================================================================
# Deployment Requests
# =====================================================================

def find_deployment_conflict(db: Session, project, environment, date_time_raw, exclude_id=None):
    if not project or not environment or not date_time_raw:
        return None
    target = parse_dt(date_time_raw)
    window_seconds = 4 * 60 * 60
    open_statuses = ["REQUESTED", "APPROVED", "IN_PROGRESS"]
    q = db.query(Deployment).filter(
        Deployment.project == project,
        Deployment.environment == environment,
        Deployment.status.in_(open_statuses),
    )
    if exclude_id:
        q = q.filter(Deployment.id != exclude_id)
    for d in q.all():
        if not d.date_time:
            continue
        existing_time = d.date_time.replace(tzinfo=d.date_time.tzinfo or ZoneInfo("Asia/Kolkata"))
        target_time = target.replace(tzinfo=target.tzinfo or ZoneInfo("Asia/Kolkata"))
        delta = abs((existing_time - target_time).total_seconds())
        if delta <= window_seconds:
            return {
                "message": f"Another open deployment exists for {project} / {environment} around this time.",
                "conflictingId": d.id,
            }
    return None


def _require_fields(f: dict, required: list[tuple[str, str]]) -> None:
    """Raise ApiError naming the first mandatory field that is empty."""
    for key, label in required:
        value = f.get(key)
        if value is None or (isinstance(value, str) and not value.strip()):
            raise ApiError(f"{label} is required.")


def _pr_required(environment) -> bool:
    """The Pull Request link is mandatory only for PROD. QA requests may leave it empty."""
    return str(environment or "").strip().upper() == "PROD"


def _check_pull_request(environment, value) -> str:
    """Return the cleaned PR link. PROD must have one; QA may skip it (but if given it must be valid)."""
    text = str(value or "").strip()
    if not text:
        if _pr_required(environment):
            raise ApiError("Pull Request URL is required for PROD deployments.")
        return ""
    _validate_pull_request_url(text)
    return text


def _validate_pull_request_url(value: str) -> None:
    text = str(value or "").strip()
    parsed = urlparse(text)
    if len(text) > 2048:
        raise ApiError("Pull Request URL must be 2048 characters or fewer.")
    if parsed.scheme != "https" or not parsed.netloc:
        raise ApiError("Pull Request URL must be a valid HTTPS link.")


def _email_choice(body: dict) -> bool:
    """Is an e-mail being sent for this request? If so, a To recipient must be picked.

    All e-mails are mandatory; legacy `sendEmail` flags are ignored.
    Raises before anything is saved, so nothing is created half-way.
    """
    if not email_events._ids(body.get("emailTo")):
        raise ApiError("Select at least one 'To' email recipient. The email notification is mandatory for this request.")
    return True


def _env_var_rows(raw) -> list:
    try:
        rows = json.loads(raw or "[]")
    except (TypeError, ValueError):
        return []
    return [r for r in rows if isinstance(r, dict) and str(r.get("key", "")).strip()]


MAX_WORDS_LONG = 500      # Application change details / Additional information
MAX_WORDS_API = 250       # Third party API details (text box)
MAX_APPLICATION_CHANGE_CHARS = 300
MAX_DB_FILES = 10
MAX_ENV_FILES = 3
MAX_FILE_CHARS = 7_500_000   # ~5 MB file as a base64 data URL


def _word_count(text) -> int:
    return len(str(text or "").split())


def _check_words(text, limit: int, label: str) -> None:
    if _word_count(text) > limit:
        raise ApiError(f"{label} must be {limit} words or fewer (it has {_word_count(text)}).")


def _validate_application_change(fields: dict, attachments: dict) -> None:
    details = str(fields.get("applicationChangeDetails") or "").strip()
    if len(details) > MAX_APPLICATION_CHANGE_CHARS:
        raise ApiError(f"Application Change Details must be {MAX_APPLICATION_CHANGE_CHARS} characters or fewer.")
    if not details and not attachments.get("appChangeFile"):
        raise ApiError("Application Change Details are required. Enter up to 300 characters or upload a file.")


def _clean_file(f):
    if not isinstance(f, dict):
        return None
    name, data = str(f.get("name") or "").strip()[:255], str(f.get("data") or "")
    if not name or not data:
        return None
    if len(data) > MAX_FILE_CHARS:
        raise ApiError(f"File '{name}' is too large (max 5MB).")
    return {"name": name, "data": data}


def _clean_attachments(raw) -> dict:
    """Only known keys survive; files are {name, data(base64 data URL)}."""
    raw = raw if isinstance(raw, dict) else {}
    out = {}
    db_files = [x for x in (_clean_file(f) for f in (raw.get("dbFiles") or [])) if x]
    if len(db_files) > MAX_DB_FILES:
        raise ApiError(f"You can upload at most {MAX_DB_FILES} DB / Schema change files.")
    if db_files:
        out["dbFiles"] = db_files
    tp_files = [x for x in (_clean_file(f) for f in (raw.get("thirdPartyFiles") or [])[:1]) if x]
    if tp_files:
        out["thirdPartyFiles"] = tp_files
    pairs = [{"key": str(p.get("key", "")).strip(), "value": str(p.get("value", ""))}
             for p in (raw.get("thirdPartyPairs") or []) if isinstance(p, dict) and str(p.get("key", "")).strip()]
    if pairs:
        out["thirdPartyPairs"] = pairs
    raw_env_files = raw.get("envFiles") or []
    if not isinstance(raw_env_files, list):
        raise ApiError("Environment variable files must be uploaded as a list.")
    env_files = [x for x in (_clean_file(f) for f in raw_env_files) if x]
    legacy_env_file = _clean_file(raw.get("envFile"))
    if legacy_env_file:
        if "envFiles" in raw:
            env_files.append(legacy_env_file)
        else:
            out["envFile"] = legacy_env_file
    if len(env_files) > MAX_ENV_FILES:
        raise ApiError(f"You can upload at most {MAX_ENV_FILES} environment variable files.")
    if env_files:
        out["envFiles"] = env_files
    for k in ("appChangeFile", "additionalFile"):
        one = _clean_file(raw.get(k))
        if one:
            out[k] = one
    return out


def _deployment_db_file_name(fields: dict, attachments: dict) -> str:
    file_name = fields.get("dbChangeFileName") or ", ".join(
        item["name"] for item in attachments.get("dbFiles", [])
    )
    return str(file_name)[:DB_CHANGE_FILE_NAME_MAX_LENGTH]


def _normalize_deployment_platforms(raw) -> list[str]:
    if not isinstance(raw, list):
        raise ApiError("Select at least one deployment platform.")
    allowed = {"WEB", "ANDROID", "IOS"}
    platforms = []
    for value in raw:
        platform = str(value or "").strip().upper()
        if platform not in allowed:
            raise ApiError("Deployment platforms can only be Web, Android, or iOS.")
        if platform not in platforms:
            platforms.append(platform)
    if not platforms:
        raise ApiError("Select at least one deployment platform.")
    return platforms


def _deployment_platforms(dep) -> list[str]:
    raw = getattr(dep, "platforms", None)
    if not raw:
        return []
    try:
        platforms = json.loads(raw)
    except (TypeError, ValueError):
        raise ApiError("Saved deployment platforms are invalid.")
    return _normalize_deployment_platforms(platforms) if platforms else []


def _deployment_testing_platforms(fields: dict, existing=None) -> list[str]:
    if "platformTestingApplicable" in fields:
        applicable = fields.get("platformTestingApplicable")
        if not isinstance(applicable, bool):
            raise ApiError("Choose whether dependent platform testing is applicable.")
        if not applicable:
            return []
        return _normalize_deployment_platforms(fields.get("platforms"))
    if "platforms" in fields:
        raw = fields.get("platforms")
        if isinstance(raw, list) and not raw:
            return []
        return _normalize_deployment_platforms(raw)
    return _deployment_platforms(existing) if existing else []


def _require_tagged_qa_recipient(db: Session, recipient_ids: list[str]) -> None:
    ids = set(email_events._ids(recipient_ids))
    if not ids or not db.query(User.id).filter(
        User.id.in_(ids), User.role == "QA", User.active.is_(True),
        User.status == "APPROVED", User.deleted.is_(False),
    ).first():
        raise ApiError("Select at least one active QA user in the deployment email To or Cc list.")


def handle_create_deployment(db: Session, body: dict, ctx: Ctx) -> dict:
    # Only Developers / QA / Managers raise deployment requests. DevOps
    # (engineers and admins) act on requests but never create them.
    user = require_role(ctx, REQUESTER_ROLES)
    managers = _active_managers(db)
    raised_by_manager = is_manager(user)
    if not managers and not raised_by_manager:
        raise ApiError("A deployment needs a Manager's approval, but there is no active Manager yet. "
                       "Ask an admin to add a Manager before raising the deployment.")
    f = body.get("fields") or {}
    platforms = _deployment_testing_platforms(f)
    _require_fields(f, [
        ("project", "Project / App"), ("component", "Frontend / Backend"),
        ("environment", "Environment"), ("dateTime", "Date & Time"),
        ("githubUrl", "GitHub Repository URL"), ("githubBranch", "GitHub Branch"),
    ])
    pr_url = _check_pull_request(f.get("environment"), f.get("pullRequestUrl"))   # PROD: required, QA: optional
    _check_words(f.get("additionalInfo"), MAX_WORDS_LONG, "Additional Information")
    att = _clean_attachments(f.get("attachments"))
    _validate_application_change(f, att)
    att["pullRequestUrl"] = pr_url
    picked_to_ids = email_events._ids(body.get("emailTo"))
    picked_cc_ids = email_events._ids(body.get("emailCc"))
    if platforms:
        _require_tagged_qa_recipient(db, picked_to_ids + picked_cc_ids)
    to_ids = list(picked_to_ids)
    cc_ids = list(picked_cc_ids)
    if not raised_by_manager:
        to_ids.extend(m.id for m in managers if m.id not in to_ids and m.id != user.id)
    cc_ids = [i for i in cc_ids if i not in to_ids]
    att["emailToIds"] = picked_to_ids
    att["emailCcIds"] = picked_cc_ids
    if f.get("component") != "Backend":
        for k in ("dbFiles", "thirdPartyFiles", "thirdPartyPairs", "envFile", "envFiles"):
            att.pop(k, None)
    send_email = _email_choice(body)   # deployment e-mail is mandatory
    if f.get("component") == "Backend":
        if f.get("dbChange") and not ((f.get("dbChangeFileData") or "").strip() or att.get("dbFiles")):
            raise ApiError("DB / Schema change file is required.")
        if f.get("thirdPartyApiChange"):
            _check_words(f.get("thirdPartyApiDetails"), MAX_WORDS_API, "Third Party API text")
            if not ((f.get("thirdPartyApiDetails") or "").strip() or att.get("thirdPartyFiles") or att.get("thirdPartyPairs")):
                raise ApiError("Third Party API details are required (text, a file, or key & values).")
        if f.get("envVarChange"):
            rows = _env_var_rows(f.get("envVarDetails"))
            if not rows and not (att.get("envFile") or att.get("envFiles")):
                raise ApiError("Environment variables are required.")
            if any(not str(r.get("value", "")).strip() for r in rows):
                raise ApiError("Every environment variable needs a value.")
    record_id = generate_deployment_id(db, f.get("project"))   # per-application series
    ts = now()

    requested_dt = parse_dt(f.get("dateTime"))
    if is_past(requested_dt):
        raise ApiError("Deployment date & time cannot be in the past.")

    # Requesters (Developer/QA) never pick the DevOps assignee themselves —
    # that only happens later via reassignment. Any assignedDevOpsId sent
    # from the client on creation is ignored server-side.
    assigned_id = ""
    if assigned_id:
        devops = next((u for u in active_devops_users(db) if u["id"] == assigned_id), None)
        if not devops:
            raise ApiError("Selected DevOps user is not active or approved.")

    conflict = find_deployment_conflict(db, f.get("project"), f.get("environment"), f.get("dateTime"))

    status = "REQUESTED" if raised_by_manager else "PENDING_MANAGER"
    dep = Deployment(
        id=record_id, project=f.get("project"), component=f.get("component"),
        platforms=json.dumps(platforms) if platforms else None,
        environment=f.get("environment"), date_time=requested_dt,
        github_url=f.get("githubUrl") or "",
        github_branch=f.get("githubBranch") or "",
        github_commit=f.get("githubCommit") or "",
        pull_request_url=pr_url,
        rollback_branch=f.get("rollbackBranch") or "",
        db_change=bool(f.get("dbChange")),
        db_change_details=f.get("dbChangeDetails") or "",
        db_change_file_name=_deployment_db_file_name(f, att),
        db_change_file_data=f.get("dbChangeFileData") or "",
        env_var_change=bool(f.get("envVarChange")),
        env_var_details=f.get("envVarDetails") or "",
        third_party_api_change=bool(f.get("thirdPartyApiChange")),
        third_party_api_details=f.get("thirdPartyApiDetails") or "",
        additional_info=f.get("additionalInfo") or "",
        application_change_details=f.get("applicationChangeDetails") or "",
        attachments=json.dumps(att) if att else "",
        requester_id=user.id, assigned_devops_id=assigned_id or None, status=status,
        manager_required=True, manager_status="APPROVED" if raised_by_manager else "PENDING",
        manager_id=user.id if raised_by_manager else None,
        manager_at=ts if raised_by_manager else None,
        manager_note="Raised by a Manager — Manager approval given automatically." if raised_by_manager else None,
        email_recipients=json.dumps({"to": to_ids, "cc": cc_ids}),
        qa_test_results=json.dumps({}) if platforms else None,
        qa_cycle=1,
        created_by=user.email, created_at=ts, updated_by=user.email, updated_at=ts,
    )
    db.add(dep)
    db.flush()
    log_audit(db, record_id, "CREATED", user.email, status)
    if raised_by_manager:
        log_audit(db, record_id, "MANAGER_APPROVED", user.email, status, "Raised by a Manager")
    if assigned_id:
        log_audit(db, record_id, "ASSIGNED", user.email, assigned_id, "Assigned on creation")
    if status == "PENDING_MANAGER":
        notify(db, [m.id for m in managers], "Deployment needs your approval",
               f"{user.name} requested {dep.project or 'a deployment'} → {dep.environment or ''} ({record_id}).",
               kind="deployment", link=f"/deployments/{record_id}", record_id=record_id, actor=user)
    notify(db, _active_user_ids(db, role="DevOps"), "New deployment request",
           f"{user.name} requested {dep.project or 'a deployment'} → {dep.environment or ''} ({record_id})."
           + (" Waiting for Manager approval." if status == "PENDING_MANAGER" else ""),
           kind="deployment", link=f"/deployments/{record_id}", record_id=record_id, actor=user)
    mail_info = email_events.deployment_created(db, user, dep, f, send_email, conflict,
                                                body.get("emailTo"), body.get("emailCc"), mandatory=True)
    return {"record": deployment_record(dep), "conflict": conflict, "email": mail_info,
            "managerApprovalRequired": status == "PENDING_MANAGER"}


def handle_resubmit_deployment(db: Session, body: dict, ctx: Ctx) -> dict:
    user = require_role(ctx, REQUESTER_ROLES)
    dep = db.get(Deployment, body.get("id"))
    if not dep:
        raise ApiError("Deployment not found.")
    if dep.requester_id != user.id:
        raise ApiError("Only the person who requested this deployment can edit it.")
    if dep.status != "REJECTED":
        raise ApiError("Only a rejected deployment can be edited and resubmitted.")
    managers = _active_managers(db)
    raised_by_manager = is_manager(user)
    if not managers and not raised_by_manager:
        raise ApiError("A deployment needs a Manager's approval, but there is no active Manager yet. "
                       "Ask an admin to add a Manager before resubmitting.")
    send_email = _email_choice(body)
    fields = body.get("fields") or {}
    platforms = _deployment_testing_platforms(fields, dep)
    _require_fields(fields, [
        ("project", "Project / App"), ("component", "Frontend / Backend"),
        ("environment", "Environment"), ("dateTime", "Date & Time"),
        ("githubUrl", "GitHub Repository URL"), ("githubBranch", "GitHub Branch"),
    ])
    pr_url = _check_pull_request(fields.get("environment"), fields.get("pullRequestUrl"))   # PROD: required, QA: optional
    _check_words(fields.get("additionalInfo"), MAX_WORDS_LONG, "Additional Information")
    attachments = _clean_attachments(fields.get("attachments"))
    _validate_application_change(fields, attachments)
    attachments["pullRequestUrl"] = pr_url
    picked_to_ids = email_events._ids(body.get("emailTo"))
    picked_cc_ids = email_events._ids(body.get("emailCc"))
    if platforms:
        _require_tagged_qa_recipient(db, picked_to_ids + picked_cc_ids)
    to_ids = list(picked_to_ids)
    cc_ids = list(picked_cc_ids)
    if not raised_by_manager:
        to_ids.extend(m.id for m in managers if m.id not in to_ids and m.id != user.id)
    cc_ids = [i for i in cc_ids if i not in to_ids]
    attachments["emailToIds"] = picked_to_ids
    attachments["emailCcIds"] = picked_cc_ids
    if fields.get("component") != "Backend":
        for key in ("dbFiles", "thirdPartyFiles", "thirdPartyPairs", "envFile", "envFiles"):
            attachments.pop(key, None)

    if fields.get("component") == "Backend":
        if fields.get("dbChange") and not ((fields.get("dbChangeFileData") or "").strip() or attachments.get("dbFiles")):
            raise ApiError("DB / Schema change file is required.")
        if fields.get("thirdPartyApiChange"):
            _check_words(fields.get("thirdPartyApiDetails"), MAX_WORDS_API, "Third Party API details")
            if not ((fields.get("thirdPartyApiDetails") or "").strip()
                    or attachments.get("thirdPartyFiles") or attachments.get("thirdPartyPairs")):
                raise ApiError("Third Party API details are required (text, a file, or key & values).")
        if fields.get("envVarChange"):
            rows = _env_var_rows(fields.get("envVarDetails"))
            if not rows and not (attachments.get("envFile") or attachments.get("envFiles")):
                raise ApiError("Environment variables are required.")
            if any(not str(row.get("value", "")).strip() for row in rows):
                raise ApiError("Every environment variable needs a value.")

    requested_dt = parse_dt(fields.get("dateTime"))
    if is_past(requested_dt):
        raise ApiError("Deployment date & time cannot be in the past.")

    conflict = find_deployment_conflict(
        db, fields.get("project"), fields.get("environment"), fields.get("dateTime")
    )
    previous = dep.status
    dep.project = fields.get("project")
    dep.component = fields.get("component")
    dep.platforms = json.dumps(platforms) if platforms else None
    dep.environment = fields.get("environment")
    dep.date_time = requested_dt
    dep.github_url = fields.get("githubUrl") or ""
    dep.github_branch = fields.get("githubBranch") or ""
    dep.github_commit = fields.get("githubCommit") or ""
    dep.pull_request_url = pr_url
    dep.rollback_branch = fields.get("rollbackBranch") or ""
    dep.db_change = bool(fields.get("dbChange")) if dep.component == "Backend" else False
    dep.db_change_details = fields.get("dbChangeDetails") or "" if dep.component == "Backend" else ""
    dep.db_change_file_name = _deployment_db_file_name(fields, attachments) if dep.component == "Backend" else ""
    dep.db_change_file_data = fields.get("dbChangeFileData") or "" if dep.component == "Backend" else ""
    dep.env_var_change = bool(fields.get("envVarChange")) if dep.component == "Backend" else False
    dep.env_var_details = fields.get("envVarDetails") or "" if dep.component == "Backend" else ""
    dep.third_party_api_change = bool(fields.get("thirdPartyApiChange")) if dep.component == "Backend" else False
    dep.third_party_api_details = fields.get("thirdPartyApiDetails") or "" if dep.component == "Backend" else ""
    dep.application_change_details = fields.get("applicationChangeDetails") or ""
    dep.additional_info = fields.get("additionalInfo") or ""
    dep.attachments = json.dumps(attachments) if attachments else ""
    dep.status = "REQUESTED" if raised_by_manager else "PENDING_MANAGER"
    dep.manager_required = True
    dep.manager_status = "APPROVED" if raised_by_manager else "PENDING"
    dep.manager_id = user.id if raised_by_manager else None
    dep.manager_at = now() if raised_by_manager else None
    dep.manager_note = "Resubmitted by a Manager — approval given automatically." if raised_by_manager else None
    dep.email_recipients = json.dumps({"to": to_ids, "cc": cc_ids})
    dep.qa_test_results = json.dumps({}) if platforms else None
    dep.qa_cycle = 1
    dep.rejection_reason = ""
    dep.failure_reason = ""
    dep.rollback_reason = ""
    dep.resolved_by = None
    dep.resolved_at = None
    dep.updated_by = user.email
    dep.updated_at = now()

    log_audit(db, dep.id, "RESUBMITTED", user.email, dep.status, "", previous)
    if dep.status == "PENDING_MANAGER":
        notify(db, [m.id for m in managers], "Deployment needs your approval",
               f"{user.name} resubmitted {dep.project or 'a deployment'} → {dep.environment or ''} ({dep.id}).",
               kind="deployment", link=f"/deployments/{dep.id}", record_id=dep.id, actor=user)
    notify(db, _active_user_ids(db, role="DevOps"), "Deployment request resubmitted",
           f"{user.name} resubmitted {dep.project or 'a deployment'} → {dep.environment or ''} ({dep.id})."
           + (" Waiting for Manager approval." if dep.status == "PENDING_MANAGER" else ""),
           kind="deployment", link=f"/deployments/{dep.id}", record_id=dep.id, actor=user)
    mail_info = email_events.deployment_created(
        db, user, dep, fields, send_email, conflict, body.get("emailTo"), body.get("emailCc"),
        mandatory=True, resubmitted=True
    )
    return {"record": deployment_record(dep), "conflict": conflict, "email": mail_info,
            "managerApprovalRequired": dep.status == "PENDING_MANAGER"}


def handle_update_deployment_status(db: Session, body: dict, ctx: Ctx) -> dict:
    user = require_role(ctx, ["DevOps"])
    record_id, new_status, reason = body.get("id"), body.get("newStatus"), body.get("reason")
    dep = db.get(Deployment, record_id)
    if not dep:
        raise ApiError("Deployment not found.")
    if dep.manager_required and dep.manager_status != "APPROVED":
        raise ApiError("This deployment is waiting for a Manager's approval.")
    if not dep.assigned_devops_id:
        raise ApiError("Assign this deployment to a DevOps engineer before changing its status.")
    if not is_admin(user) and dep.assigned_devops_id != user.id:
        raise ApiError("Only the assigned DevOps engineer or a DevOps admin can change this deployment's status.")
    current = dep.status
    platforms = _deployment_platforms(dep)
    has_qa_workflow = bool(platforms)

    if has_qa_workflow and new_status == "COMPLETED_SUCCESS":
        raise ApiError("A platform deployment can only be marked successful by its tagged QA tester after all checks pass.")
    if new_status == "DEPLOYED" and not has_qa_workflow:
        raise ApiError("Deploy Completed is only available for platform-based deployments.")
    if new_status == "DEPLOYED":
        if current != "IN_PROGRESS":
            raise ApiError("Deploy Completed is only available while a deployment is in progress.")
        if not _deployment_qa_users(db, dep):
            raise ApiError("This deployment has no active tagged QA testers. Update the recipients before completing deployment.")
    if current in ("DEPLOYED", "TESTING"):
        raise ApiError("Only tagged QA users can start testing or complete a platform deployment.")
    if current == "REDEPLOYMENT_NEEDED" and new_status != "IN_PROGRESS":
        raise ApiError("The assigned DevOps engineer must start the redeployment before QA can test again.")

    if new_status == "REJECTED" and not reason:
        raise ApiError("Rejection reason is mandatory.")
    if new_status == "REJECTED" and len(str(reason)) > 100:
        raise ApiError("Rejection reason must be 100 characters or fewer.")
    if new_status == "COMPLETED_FAILED" and not reason:
        raise ApiError("Failure reason is mandatory.")
    if new_status == "ROLLED_BACK" and not reason:
        raise ApiError("Rollback reason is mandatory.")

    allowed = DEPLOYMENT_TRANSITIONS.get(current, [])
    if new_status not in allowed and not is_admin(user):
        raise ApiError(f"Cannot move deployment from {current} to {new_status}.")

    # Status-change e-mails require at least one selected To recipient.
    # Checked before anything is saved, so nothing is changed half-way.
    outcome_mail = new_status in ("REJECTED", "COMPLETED_SUCCESS", "COMPLETED_FAILED", "ROLLED_BACK")
    if (outcome_mail and "emailTo" in body and body.get("sendEmail") is not False
            and not email_events._ids(body.get("emailTo"))):
        raise ApiError("Select at least one 'To' email recipient.")

    restarting_redeployment = current == "REDEPLOYMENT_NEEDED" and new_status == "IN_PROGRESS"
    completing_redeployment = (
        current == "IN_PROGRESS"
        and new_status == "DEPLOYED"
        and max(1, int(dep.qa_cycle or 1)) > 1
    )
    dep.status = new_status
    if restarting_redeployment:
        dep.qa_cycle = max(1, int(dep.qa_cycle or 1)) + 1
        dep.resolved_by = None
        dep.resolved_at = None
        dep.failure_reason = ""
    dep.updated_by = user.email
    dep.updated_at = now()
    if new_status == "REJECTED":
        dep.rejection_reason = reason
    if new_status == "COMPLETED_FAILED":
        dep.failure_reason = reason
    if new_status == "ROLLED_BACK":
        dep.rollback_reason = reason
    if new_status in ("COMPLETED_SUCCESS", "COMPLETED_FAILED", "ROLLED_BACK"):
        dep.resolved_by = user.email
        dep.resolved_at = now()

    log_audit(db, record_id, "STATUS_CHANGE", user.email, new_status, reason or "", current)
    msg = f"{record_id} ({dep.project or ''} / {dep.environment or ''}) is now {_label(new_status)}."
    if reason:
        msg += f" Reason: {reason}"
    notify(db, [dep.requester_id, dep.assigned_devops_id], f"Deployment {_label(new_status).lower()}",
           msg, kind="deployment", link=f"/deployments/{record_id}", record_id=record_id, actor=user)
    if new_status == "DEPLOYED":
        qa_users = _deployment_qa_users(db, dep)
        notify(db, [qa.id for qa in qa_users], "Deployment ready for QA testing",
               f"{dep.project or 'Deployment'} ({dep.id}) is deployed to {dep.environment or 'the selected environment'} and ready for testing.",
               kind="deployment", link=f"/deployments/{record_id}", record_id=record_id, actor=user)
    if completing_redeployment:
        email_events.deployment_redeployment_completed(db, user, dep)
    if restarting_redeployment:
        qa_users = _deployment_qa_users(db, dep)
        notify(db, [qa.id for qa in qa_users], "Redeployment started",
               f"{user.name} started redeployment cycle {dep.qa_cycle} for {dep.project or 'deployment'} ({dep.id}).",
               kind="deployment", link=f"/deployments/{record_id}", record_id=record_id, actor=user)
    if new_status == "APPROVED" and current != "APPROVED":
        email_events.deployment_acknowledged(db, user, dep)
    # Status-change email is queued and sent only after the transaction commits.
    email_events.deployment_outcome(db, user, dep, new_status, reason, body.get("sendEmail") is not False,
                                    body.get("emailTo"), body.get("emailCc"))
    return {"id": record_id, "newStatus": new_status}


def handle_request_deployment_redeployment(db: Session, body: dict, ctx: Ctx) -> dict:
    dep = db.get(Deployment, body.get("id"))
    if not dep or getattr(dep, "deleted", False):
        raise ApiError("Deployment not found.")
    user = _require_deployment_qa(db, dep, ctx)
    platforms = _deployment_platforms(dep)
    if not platforms:
        raise ApiError("This deployment does not require platform testing.")
    if dep.status != "TESTING":
        raise ApiError("A redeployment can only be requested while QA testing is in progress.")
    results = _qa_test_attempts(dep)
    cycle = max(1, int(dep.qa_cycle or 1))
    failed_checks = []
    for check in _required_qa_tests(platforms):
        attempts = results.get(check["key"]) or []
        if not attempts:
            continue
        latest = attempts[-1]
        if (
            latest.get("result") == "FAILED"
            and int(latest.get("cycle", 1) or 1) == cycle
        ):
            failed_checks.append({
                "label": check["label"],
                "reason": str(latest.get("reason") or "").strip(),
            })
    if not failed_checks:
        raise ApiError("Record a failed QA check with its reason before requesting redeployment.")

    previous = dep.status
    dep.status = "REDEPLOYMENT_NEEDED"
    dep.updated_by = user.email
    dep.updated_at = now()
    log_audit(db, dep.id, "REDEPLOYMENT_REQUESTED", user.email, dep.status,
              "QA requested a redeployment after a failed check.", previous)
    qa_users = _deployment_qa_users(db, dep)
    notify(db, [dep.requester_id, dep.assigned_devops_id] + [qa.id for qa in qa_users],
           "QA requested a redeployment",
           f"{user.name} requested a redeployment for {dep.project or 'deployment'} ({dep.id}). Review the QA failures and start redeployment.",
           kind="deployment", link=f"/deployments/{dep.id}", record_id=dep.id, actor=user)
    email_events.deployment_redeployment_requested(db, user, dep, failed_checks)
    return {"id": dep.id, "newStatus": dep.status}


def handle_start_deployment_testing(db: Session, body: dict, ctx: Ctx) -> dict:
    dep = db.get(Deployment, body.get("id"))
    if not dep or getattr(dep, "deleted", False):
        raise ApiError("Deployment not found.")
    user = _require_deployment_qa(db, dep, ctx)
    if not _deployment_platforms(dep):
        raise ApiError("This deployment does not use the platform QA workflow.")
    if dep.status != "DEPLOYED":
        raise ApiError("QA testing can only start after DevOps marks deployment completed.")
    dep.status = "TESTING"
    dep.updated_by = user.email
    dep.updated_at = now()
    log_audit(db, dep.id, "QA_TESTING_STARTED", user.email, "TESTING", "", "DEPLOYED")
    _notify_deployment_qa_participants(
        db, dep, "QA testing started",
        f"{user.name} started QA testing for {dep.project or 'deployment'} ({dep.id}).", user
    )
    return {"id": dep.id, "newStatus": dep.status}


def handle_record_deployment_test(db: Session, body: dict, ctx: Ctx) -> dict:
    dep = db.get(Deployment, body.get("id"))
    if not dep or getattr(dep, "deleted", False):
        raise ApiError("Deployment not found.")
    user = _require_deployment_qa(db, dep, ctx)
    if dep.status != "TESTING":
        raise ApiError("Test results can only be recorded while QA testing is in progress.")

    key = str(body.get("testKey") or "").strip()
    test = next((item for item in _required_qa_tests(_deployment_platforms(dep)) if item["key"] == key), None)
    if not test:
        raise ApiError("Select a valid test for one of this deployment's platforms.")
    result = str(body.get("result") or "").strip().upper()
    if result not in ("PASSED", "FAILED"):
        raise ApiError("A test result must be Passed or Not working.")
    reason = str(body.get("reason") or "").strip()
    if result == "FAILED" and not reason:
        raise ApiError("Enter a reason when a test is not working.")
    if len(reason) > 1000:
        raise ApiError("The test reason must be 1000 characters or fewer.")

    results = _qa_test_attempts(dep)
    attempts = results.setdefault(key, [])
    attempt = {
        "result": result,
        "reason": reason,
        "cycle": max(1, int(dep.qa_cycle or 1)),
        "performedBy": user.email,
        "performedByName": user.name,
        "at": now().isoformat(),
    }
    attempts.append(attempt)
    dep.qa_test_results = json.dumps(results)
    dep.updated_by = user.email
    dep.updated_at = now()
    log_audit(
        db, dep.id, "QA_TEST_RESULT", user.email,
        f"{test['label']}: {result}", reason, ""
    )
    _notify_deployment_qa_participants(
        db, dep, f"QA test {result.lower()}",
        f"{user.name} marked {test['label']} as {result.lower()} for {dep.id}."
        + (f" Reason: {reason}" if reason else ""), user
    )
    return {"id": dep.id, "testKey": key, "attempt": attempt}


def handle_complete_deployment_testing(db: Session, body: dict, ctx: Ctx) -> dict:
    dep = db.get(Deployment, body.get("id"))
    if not dep or getattr(dep, "deleted", False):
        raise ApiError("Deployment not found.")
    user = _require_deployment_qa(db, dep, ctx)
    if dep.status != "TESTING":
        raise ApiError("QA testing must be in progress before it can be completed.")
    required = _required_qa_tests(_deployment_platforms(dep))
    if not required:
        raise ApiError("No QA checks are configured for this deployment. Ask an admin to review its platform settings.")
    results = _qa_test_attempts(dep)
    incomplete = [
        item["label"] for item in required
        if not results.get(item["key"])
        or results[item["key"]][-1].get("result") != "PASSED"
        or int(results[item["key"]][-1].get("cycle", 1) or 1) != max(1, int(dep.qa_cycle or 1))
    ]
    if incomplete:
        raise ApiError("Every required QA check must pass before completion: " + ", ".join(incomplete))

    previous = dep.status
    dep.status = "COMPLETED_SUCCESS"
    dep.resolved_by = user.email
    dep.resolved_at = now()
    dep.updated_by = user.email
    dep.updated_at = dep.resolved_at
    log_audit(db, dep.id, "QA_TESTING_COMPLETED", user.email, dep.status, "", previous)
    _notify_deployment_qa_participants(
        db, dep, "Deployment testing successful",
        f"{user.name} completed all required QA checks for {dep.project or 'deployment'} ({dep.id}).",
        user
    )
    email_events.deployment_outcome(db, user, dep, dep.status, None)
    return {"id": dep.id, "newStatus": dep.status}


def handle_reassign_deployment(db: Session, body: dict, ctx: Ctx) -> dict:
    # Assigning a deployment to a DevOps engineer is an Admin-only power.
    # A regular DevOps user (no `power` flag) is never allowed to assign —
    # not even to themselves or back to whoever had it before.
    user = require_admin(ctx)
    record_id, new_devops_id = body.get("id"), body.get("newDevOpsId")
    dep = db.get(Deployment, record_id)
    if not dep:
        raise ApiError("Deployment not found.")
    if dep.manager_required and dep.manager_status != "APPROVED":
        raise ApiError("This deployment is waiting for a Manager's approval.")
    selected = next((u for u in active_devops_users(db) if u["id"] == new_devops_id), None)
    if not selected:
        raise ApiError("Selected DevOps user is not active or approved.")
    previous = dep.assigned_devops_id
    dep.assigned_devops_id = new_devops_id
    dep.updated_by = user.email
    dep.updated_at = now()
    log_audit(db, record_id, "REASSIGNED", user.email, new_devops_id, "", previous or "")
    notify(db, [new_devops_id], "Deployment assigned to you",
           f"Admin ({user.name}) assigned {record_id} ({dep.project or ''} / {dep.environment or ''}) to you.",
           kind="deployment", link=f"/deployments/{record_id}", record_id=record_id, actor=user)
    notify(db, [dep.requester_id], "Deployment reassigned",
           f"{record_id} was assigned to {selected['name']}.",
           kind="deployment", link=f"/deployments/{record_id}", record_id=record_id, actor=user)
    return {"id": record_id, "newDevOpsId": new_devops_id}


# Fields a DevOps user is allowed to edit on a deployment request, at any
# time and regardless of the current status — this is the "whoever can
# approve deployments can also fix up the schema / env / third-party API
# details on the request" permission. Maps the camelCase key the frontend
# sends to the ORM column name.
DEPLOYMENT_EDITABLE_FIELDS = {
    "rollbackBranch": "rollback_branch",
    "dbChange": "db_change",
    "dbChangeDetails": "db_change_details",
    "dbChangeFileName": "db_change_file_name",
    "dbChangeFileData": "db_change_file_data",
    "envVarChange": "env_var_change",
    "envVarDetails": "env_var_details",
    "thirdPartyApiChange": "third_party_api_change",
    "thirdPartyApiDetails": "third_party_api_details",
    "additionalInfo": "additional_info",
}


def handle_update_deployment(db: Session, body: dict, ctx: Ctx) -> dict:
    """Lets the assigned DevOps engineer or a DevOps admin edit request details.
    Only the fields present in `fields` are touched, so a partial edit never clobbers
    the rest of the record.
    Every changed field is written to the audit trail individually so the
    history stays inspectable."""
    user = require_role(ctx, ["DevOps"])
    record_id = body.get("id")
    fields = body.get("fields") or {}
    dep = db.get(Deployment, record_id)
    if not dep:
        raise ApiError("Deployment not found.")
    if not dep.assigned_devops_id:
        raise ApiError("Assign this deployment to a DevOps engineer before editing it.")
    if not is_admin(user) and dep.assigned_devops_id != user.id:
        raise ApiError("Only the assigned DevOps engineer or a DevOps admin can edit this deployment.")
    changed = []
    for key, column in DEPLOYMENT_EDITABLE_FIELDS.items():
        if key not in fields:
            continue
        is_flag = key.endswith("Change")
        new_value = bool(fields[key]) if is_flag else (fields[key] or "")
        old_value = getattr(dep, column)
        old_normalized = bool(old_value) if is_flag else (old_value or "")
        if old_normalized == new_value:
            continue
        setattr(dep, column, new_value)
        changed.append((key, old_value, new_value))

    if not changed:
        return {"record": deployment_record(dep)}

    dep.updated_by = user.email
    dep.updated_at = now()
    for key, old_value, new_value in changed:
        # File contents / long text are logged by field name only, not the
        # full payload, so the audit trail stays readable.
        if key in ("dbChangeFileData",):
            log_audit(db, record_id, "DETAILS_EDITED", user.email, "file updated", key)
        else:
            log_audit(db, record_id, "DETAILS_EDITED", user.email, str(new_value), key, str(old_value or ""))

    return {"record": deployment_record(dep)}


# =====================================================================
# Access Requests
# =====================================================================

def _active_managers(db: Session) -> list[User]:
    return (db.query(User)
            .filter(User.role == "Manager", User.active.is_(True), User.status == "APPROVED",
                    User.deleted.is_(False))
            .order_by(User.name).all())


def _stored_recipients(acc) -> dict:
    try:
        data = json.loads(acc.email_recipients or "{}")
    except (TypeError, ValueError):
        data = {}
    return {"to": email_events._ids(data.get("to")), "cc": email_events._ids(data.get("cc"))}


def handle_create_access(db: Session, body: dict, ctx: Ctx) -> dict:
    user = require_role(ctx, ["Developer", "QA", "DevOps", "Manager"])
    f = body.get("fields") or {}
    _require_fields(f, [
        ("accessType", "Access Type"), ("project", "Project / App"),
        ("environment", "Environment"), ("permission", "Access Level"), ("reason", "Reason"),
        ("expiryDate", "Expiry Date"),
    ])
    if (
        str(f.get("accessType") or "").strip().lower() != "application"
        and not str(f.get("userResource") or "").strip()
    ):
        raise ApiError("User / Resource is required.")
    _require_not_past_date(f.get("expiryDate"), "Expiry Date")
    send_email = _email_choice(body)   # access e-mail is mandatory

    # Read / Write: a Manager approves first, then an admin can act on it.
    needs_manager = is_write_permission(f.get("permission"))
    managers = _active_managers(db) if needs_manager else []
    raised_by_manager = needs_manager and is_manager(user)
    if needs_manager and not managers and not raised_by_manager:
        raise ApiError("Read / Write requests need a Manager's approval, but there is no active Manager yet. "
                       "Ask an admin to add a Manager, or request Read Only access.")

    to_ids = email_events._ids(body.get("emailTo"))
    cc_ids = email_events._ids(body.get("emailCc"))
    if needs_manager and not raised_by_manager:
        # Every Manager is put in To automatically, whatever the requester picked.
        to_ids = to_ids + [m.id for m in managers if m.id not in to_ids and m.id != user.id]
        cc_ids = [i for i in cc_ids if i not in to_ids]

    record_id = generate_id(db, "ACCESS")
    ts = now()
    if not needs_manager:
        status, manager_status = "REQUESTED", None
    elif raised_by_manager:
        status, manager_status = "REQUESTED", "APPROVED"   # a Manager's own request is already manager-approved
    else:
        status, manager_status = "PENDING_MANAGER", "PENDING"
    acc = AccessRequest(
        id=record_id, access_type=f.get("accessType"), project=f.get("project"),
        environment=f.get("environment"), user_resource=f.get("userResource"),
        permission=f.get("permission"), reason=f.get("reason"), expiry_date=f.get("expiryDate") or "",
        requester_id=user.id, status=status, created_by=user.email, created_at=ts,
        updated_by=user.email, updated_at=ts,
        manager_required=needs_manager, manager_status=manager_status,
        manager_id=user.id if raised_by_manager else None,
        manager_at=ts if raised_by_manager else None,
        manager_note="Raised by a Manager — Manager approval given automatically." if raised_by_manager else None,
        email_recipients=json.dumps({"to": to_ids, "cc": cc_ids}),
    )
    db.add(acc)
    db.flush()
    log_audit(db, record_id, "CREATED", user.email, status)
    if raised_by_manager:
        log_audit(db, record_id, "MANAGER_APPROVED", user.email, "REQUESTED", "Raised by a Manager", "PENDING_MANAGER")

    summary = f"{acc.access_type or 'access'} on {acc.project or ''} / {acc.environment or ''} ({record_id})"
    if status == "PENDING_MANAGER":
        notify(db, [m.id for m in managers], "Read / Write access needs your approval",
               f"{user.name} requested Read / Write {summary}.",
               kind="access", link=f"/access/{record_id}", record_id=record_id, actor=user)
        notify(db, _active_user_ids(db, role="DevOps"), "New Read / Write access request",
               f"{user.name} requested Read / Write {summary}. Waiting for Manager approval.",
               kind="access", link=f"/access/{record_id}", record_id=record_id, actor=user)
    else:
        notify(db, _active_user_ids(db, role="DevOps"), "New access request",
               f"{user.name} requested {summary}.",
               kind="access", link=f"/access/{record_id}", record_id=record_id, actor=user)
    mail_info = email_events.access_created(db, user, acc, send_email, to_ids, cc_ids, mandatory=True)
    return {"record": access_record(acc), "email": mail_info, "managerApprovalRequired": status == "PENDING_MANAGER"}


def handle_list_manager_approvals(db: Session, params: dict, ctx: Ctx) -> list[dict]:
    """Manager dashboard: every Read / Write access request (waiting + already decided)."""
    require_manager(ctx)
    q = db.query(AccessRequest).filter(AccessRequest.manager_required.is_(True))
    status = str(params.get("managerStatus") or "").upper()
    if status in ("PENDING", "APPROVED", "REJECTED"):
        q = q.filter(AccessRequest.manager_status == status)
    rows = q.order_by(AccessRequest.created_at.desc()).all()
    names = {u.id: u.name for u in db.query(User).filter(
        User.id.in_({r.requester_id for r in rows} | {r.manager_id for r in rows if r.manager_id})).all()} if rows else {}
    out = []
    for r in rows:
        rec = access_record(r)
        rec["RequesterName"] = names.get(r.requester_id, r.requester_id or "")
        rec["ManagerName"] = names.get(r.manager_id, "") if r.manager_id else ""
        out.append(rec)
    return out


def handle_manager_decide_access(db: Session, body: dict, ctx: Ctx) -> dict:
    """A Manager approves or rejects a Read / Write access request.
    Approve -> the request becomes REQUESTED and the normal admin flow takes over.
    Reject  -> the request is REJECTED (admin never has to look at it)."""
    manager = require_manager(ctx)
    acc = db.get(AccessRequest, body.get("id"))
    if not acc:
        raise ApiError("Access request not found.")
    if not acc.manager_required:
        raise ApiError("This access request does not need Manager approval.")
    if acc.status != "PENDING_MANAGER":
        raise ApiError("This request has already been decided by a Manager.")
    if acc.requester_id == manager.id:
        raise ApiError("You cannot approve your own request.")
    decision = str(body.get("decision") or "").upper()
    reason = str(body.get("reason") or "").strip()
    if decision not in ("APPROVE", "REJECT"):
        raise ApiError("Decision must be APPROVE or REJECT.")
    if decision == "REJECT" and not reason:
        raise ApiError("Rejection reason is mandatory.")
    if len(reason) > 500:
        raise ApiError("Comment must be 500 characters or fewer.")

    ts = now()
    acc.manager_id = manager.id
    acc.manager_at = ts
    acc.manager_note = reason
    acc.updated_by = manager.email
    acc.updated_at = ts
    requester = db.get(User, acc.requester_id) if acc.requester_id else None
    summary = f"{acc.id} ({acc.access_type or ''} · {acc.project or ''} · Read / Write)"
    if decision == "APPROVE":
        acc.manager_status = "APPROVED"
        acc.status = "REQUESTED"
        log_audit(db, acc.id, "MANAGER_APPROVED", manager.email, "REQUESTED", reason, "PENDING_MANAGER")
        notify(db, _active_user_ids(db, role="DevOps"), "Manager approved a Read / Write request",
               f"{manager.name} approved {summary}. It is ready for an admin to grant.",
               kind="access", link=f"/access/{acc.id}", record_id=acc.id, actor=manager)
        notify(db, [acc.requester_id], "Manager approved your Read / Write request",
               f"{manager.name} approved {summary}. An admin will now grant the access.",
               kind="access", link=f"/access/{acc.id}", record_id=acc.id, actor=manager)
    else:
        acc.manager_status = "REJECTED"
        acc.status = "REJECTED"
        acc.rejection_reason = reason
        log_audit(db, acc.id, "MANAGER_REJECTED", manager.email, "REJECTED", reason, "PENDING_MANAGER")
        notify(db, [acc.requester_id], "Manager rejected your Read / Write request",
               f"{manager.name} rejected {summary}. Reason: {reason}",
               kind="access", link=f"/access/{acc.id}", record_id=acc.id, actor=manager)
    # Other Managers: the request is no longer waiting for them.
    notify(db, [m.id for m in _active_managers(db)], f"Read / Write request {decision.lower()}d",
           f"{manager.name} {decision.lower()}d {summary}.",
           kind="access", link=f"/access/{acc.id}", record_id=acc.id, actor=manager)

    stored = _stored_recipients(acc)
    to_ids = body.get("emailTo") if email_events._ids(body.get("emailTo")) else stored["to"]
    cc_ids = body.get("emailCc") if email_events._ids(body.get("emailTo")) else stored["cc"]
    mail_info = email_events.access_manager_decision(db, manager, acc, decision, reason, requester, to_ids, cc_ids)
    return {"record": access_record(acc), "email": mail_info}


def handle_list_manager_deployment_approvals(db: Session, params: dict, ctx: Ctx) -> list[dict]:
    """Manager dashboard: every deployment awaiting or already decided by a Manager."""
    require_manager(ctx)
    q = db.query(Deployment).filter(Deployment.manager_required.is_(True))
    status = str(params.get("managerStatus") or "").upper()
    if status in ("PENDING", "APPROVED", "REJECTED"):
        q = q.filter(Deployment.manager_status == status)
    rows = q.order_by(Deployment.created_at.desc()).all()
    ids = {r.requester_id for r in rows} | {r.manager_id for r in rows if r.manager_id}
    names = {u.id: u.name for u in db.query(User).filter(User.id.in_(ids)).all()} if ids else {}
    out = []
    for row in rows:
        rec = deployment_record(row, with_file=False)
        rec["RequesterName"] = names.get(row.requester_id, row.requester_id or "")
        rec["ManagerName"] = names.get(row.manager_id, "") if row.manager_id else ""
        out.append(rec)
    return out


def handle_manager_decide_deployment(db: Session, body: dict, ctx: Ctx) -> dict:
    """A Manager approves or rejects a deployment before DevOps can act on it."""
    manager = require_manager(ctx)
    dep = db.get(Deployment, body.get("deploymentId") or body.get("id"))
    if not dep:
        raise ApiError("Deployment not found.")
    if not dep.manager_required:
        raise ApiError("This deployment does not need Manager approval.")
    if dep.status != "PENDING_MANAGER" or dep.manager_status != "PENDING":
        raise ApiError("This deployment has already been decided by a Manager.")
    if dep.requester_id == manager.id:
        raise ApiError("You cannot approve your own deployment request.")

    decision = str(body.get("decision") or "").upper()
    reason = str(body.get("note") or body.get("reason") or "").strip()
    if decision not in ("APPROVE", "REJECT"):
        raise ApiError("Decision must be APPROVE or REJECT.")
    if decision == "REJECT" and not reason:
        raise ApiError("Rejection reason is mandatory.")
    if len(reason) > 500:
        raise ApiError("Comment must be 500 characters or fewer.")

    ts = now()
    previous = dep.status
    dep.manager_id = manager.id
    dep.manager_at = ts
    dep.manager_note = reason
    dep.updated_by = manager.email
    dep.updated_at = ts
    requester = db.get(User, dep.requester_id) if dep.requester_id else None
    summary = f"{dep.id} ({dep.project or ''} / {dep.environment or ''})"
    if decision == "APPROVE":
        dep.manager_status = "APPROVED"
        dep.status = "REQUESTED"
        log_audit(db, dep.id, "MANAGER_APPROVED", manager.email, "REQUESTED", reason, previous)
        notify(db, _active_user_ids(db, role="DevOps"), "Manager approved a deployment request",
               f"{manager.name} approved {summary}. It is ready for an admin to assign.",
               kind="deployment", link=f"/deployments/{dep.id}", record_id=dep.id, actor=manager)
        notify(db, [dep.requester_id], "Manager approved your deployment request",
               f"{manager.name} approved {summary}. An admin will assign a DevOps engineer.",
               kind="deployment", link=f"/deployments/{dep.id}", record_id=dep.id, actor=manager)
    else:
        dep.manager_status = "REJECTED"
        dep.status = "REJECTED"
        dep.rejection_reason = reason
        log_audit(db, dep.id, "MANAGER_REJECTED", manager.email, "REJECTED", reason, previous)
        notify(db, [dep.requester_id], "Manager rejected your deployment request",
               f"{manager.name} rejected {summary}. Reason: {reason}",
               kind="deployment", link=f"/deployments/{dep.id}", record_id=dep.id, actor=manager)
    notify(db, [m.id for m in _active_managers(db)], f"Deployment request {decision.lower()}d",
           f"{manager.name} {decision.lower()}d {summary}.",
           kind="deployment", link=f"/deployments/{dep.id}", record_id=dep.id, actor=manager)
    mail_info = email_events.deployment_manager_decision(db, manager, dep, decision, reason)
    rec = deployment_record(dep)
    rec["RequesterName"] = requester.name if requester else (dep.requester_id or "")
    return {"record": rec, "email": mail_info}


def handle_update_access_status(db: Session, body: dict, ctx: Ctx) -> dict:
    user = require_role(ctx, ["DevOps"])
    record_id, new_status, reason = body.get("id"), body.get("newStatus"), body.get("reason")
    acc = db.get(AccessRequest, record_id)
    if not acc:
        raise ApiError("Access request not found.")
    current = acc.status

    # Read / Write: nobody in DevOps (admin included) can act until a Manager has approved it.
    if acc.manager_required and acc.manager_status == "REJECTED":
        raise ApiError("A Manager rejected this Read / Write request, so it cannot be changed.")
    if current == "PENDING_MANAGER" or (acc.manager_required and acc.manager_status != "APPROVED"):
        raise ApiError("This Read / Write request is waiting for a Manager's approval. "
                       "It can be approved only after a Manager approves it.")
    if new_status == "PENDING_MANAGER":
        raise ApiError("Only the Manager approval step can use that status.")

    if new_status == "REJECTED" and not reason:
        raise ApiError("Rejection reason is mandatory.")
    if new_status in ("ACCESS_GIVEN", "REJECTED") and "emailTo" in body and not email_events._ids(body.get("emailTo")):
        raise ApiError("Select at least one 'To' email recipient.")
    allowed = ACCESS_TRANSITIONS.get(current, [])
    if new_status not in allowed and not is_admin(user):
        raise ApiError(f"Cannot move access request from {current} to {new_status}.")

    acc.status = new_status
    acc.updated_by = user.email
    acc.updated_at = now()
    if new_status == "REJECTED":
        acc.rejection_reason = reason
    if new_status == "ACCESS_GIVEN":
        acc.resolved_by = user.email
        acc.resolved_at = now()

    log_audit(db, record_id, "STATUS_CHANGE", user.email, new_status, reason or "", current)
    msg = f"{record_id} ({acc.access_type or ''} · {acc.project or ''}) is now {_label(new_status)}."
    if reason:
        msg += f" Reason: {reason}"
    notify(db, [acc.requester_id, acc.manager_id if acc.manager_required else None],
           f"Access request {_label(new_status).lower()}", msg,
           kind="access", link=f"/access/{record_id}", record_id=record_id, actor=user)
    mail_info = email_events.access_status_changed(
        db, user, acc, new_status, reason, body.get("emailTo"), body.get("emailCc")
    )
    return {"id": record_id, "newStatus": new_status, "email": mail_info}


# =====================================================================
# Issue Tracker (DEV/QA/UAT — all three roles)
# =====================================================================

_ISSUE_FIELD_MAP = {
    "rootCause": "root_cause", "whatWasDone": "what_was_done", "resolution": "resolution",
    "symptoms": "symptoms", "impact": "impact", "priority": "priority",
}


def handle_create_issue(db: Session, body: dict, ctx: Ctx) -> dict:
    user = require_role(ctx, ["Developer", "QA", "DevOps", "Manager"])
    f = body.get("fields") or {}
    if f.get("environment") == "PROD":
        raise ApiError("PROD issues must be filed as AWS Issues.")
    record_id = generate_id(db, "ISSUE")
    ts = now()
    issue = Issue(
        id=record_id, project=f.get("project"), environment=f.get("environment"),
        date_time=parse_dt(f.get("dateTime")) if f.get("dateTime") else ts,
        error_message=f.get("errorMessage"), symptoms=f.get("symptoms") or "",
        impact=f.get("impact") or "", priority=f.get("priority") or "Medium",
        linked_deployment_id=f.get("linkedDeploymentId") or None, requester_id=user.id,
        status="OPEN", created_by=user.email, created_at=ts, updated_by=user.email,
        updated_at=ts,
    )
    db.add(issue)
    db.flush()
    log_audit(db, record_id, "CREATED", user.email, "OPEN")
    return {"record": issue_record(issue, "ISSUE")}


def handle_update_issue(db: Session, body: dict, ctx: Ctx) -> dict:
    user = require_role(ctx, ["Developer", "QA", "DevOps", "Manager"])
    record_id, fields, new_status = body.get("id"), body.get("fields"), body.get("newStatus")
    issue = db.get(Issue, record_id)
    if not issue:
        raise ApiError("Issue not found.")
    if issue.status == "RESOLVED" and not is_admin(user):
        raise ApiError("This issue is resolved and read-only.")

    if fields:
        for k, col in _ISSUE_FIELD_MAP.items():
            if k in fields and fields[k] is not None:
                setattr(issue, col, fields[k])

    previous = issue.status
    if new_status:
        issue.status = new_status
        if new_status == "RESOLVED":
            issue.resolved_by = user.email
            issue.resolved_at = now()
    issue.updated_by = user.email
    issue.updated_at = now()

    log_audit(db, record_id, "STATUS_CHANGE" if new_status else "UPDATED",
              user.email, new_status or "EDITED", "", previous)
    return {"id": record_id}


# =====================================================================
# AWS Issues (PROD only — DevOps only)
# =====================================================================

_AWS_ISSUE_FIELD_MAP = {
    "rootCause": "root_cause", "whatWasDone": "what_was_done", "resolution": "resolution",
    "symptoms": "symptoms", "impact": "impact", "priority": "priority", "service": "service",
    "errorMessage": "error_message", "project": "project",
}


MAX_ISSUE_WORDS = 500                 # Error / Message and Impact: 500 words each
MAX_ISSUE_FILE_CHARS = 7_200_000      # about 5 MB file once base64-encoded


def _check_issue_text_and_files(f: dict) -> None:
    for key, label in (("errorMessage", "Error / Message"), ("impact", "Impact")):
        if len(str(f.get(key) or "").split()) > MAX_ISSUE_WORDS:
            raise ApiError(f"{label} is over {MAX_ISSUE_WORDS} words. Shorten it, or upload a file for the rest.")
    for key, label in (("errorFileData", "Error / Message file"), ("impactFileData", "Impact file")):
        if len(str(f.get(key) or "")) > MAX_ISSUE_FILE_CHARS:
            raise ApiError(f"{label} is too large (maximum 5 MB).")


def handle_create_aws_issue(db: Session, body: dict, ctx: Ctx) -> dict:
    user = require_role(ctx, ["Developer", "QA", "DevOps", "Manager"])
    f = body.get("fields") or {}
    _require_fields(f, [
        ("project", "Project / App"), ("service", "Service"),
        ("errorMessage", "Error / Message"), ("impact", "Impact"),
    ])
    _check_issue_text_and_files(f)
    send_email = _email_choice(body)
    record_id = generate_id(db, "AWS_ISSUE")
    ts = now()
    issue = AwsIssue(
        id=record_id, project=f.get("project"), environment="PROD",
        date_time=parse_dt(f.get("dateTime")) if f.get("dateTime") else ts,
        error_message=f.get("errorMessage"), symptoms=f.get("symptoms") or "",
        impact=f.get("impact") or "", priority=f.get("priority") or "High",
        service=f.get("service") or None, requester_id=user.id,
        error_file_name=f.get("errorFileName") or "", error_file_data=f.get("errorFileData") or "",
        impact_file_name=f.get("impactFileName") or "", impact_file_data=f.get("impactFileData") or "",
        status="OPEN", created_by=user.email, created_at=ts, updated_by=user.email,
        updated_at=ts,
    )
    db.add(issue)
    db.flush()
    log_audit(db, record_id, "CREATED", user.email, "OPEN")
    notify(db, _active_user_ids(db, role="DevOps"), f"New AWS issue ({issue.priority})",
           f"{(issue.service + ' · ') if issue.service else ''}{issue.project or ''}: {(issue.error_message or '')[:140]}",
           kind="aws", link=f"/aws-issues/{record_id}", record_id=record_id, actor=user)
    mail_info = email_events.aws_issue_created(db, user, issue, send_email, body.get("emailTo"), body.get("emailCc"))
    return {"record": issue_record(issue, "AWS_ISSUE"), "email": mail_info}


def handle_update_aws_issue(db: Session, body: dict, ctx: Ctx) -> dict:
    user = require_role(ctx, ["Developer", "QA", "DevOps", "Manager"])
    record_id, fields, new_status = body.get("id"), body.get("fields"), body.get("newStatus")
    issue = db.get(AwsIssue, record_id)
    if not issue:
        raise ApiError("AWS issue not found.")
    if not can_view_item(user, "AWS_ISSUE", issue):
        raise ApiError("AWS issue not found.")
    if issue.status == "RESOLVED" and not is_admin(user):
        raise ApiError("This AWS issue is resolved and read-only.")

    if fields:
        for k, col in _AWS_ISSUE_FIELD_MAP.items():
            if k in fields and fields[k] is not None:
                setattr(issue, col, fields[k])

    previous = issue.status
    if new_status:
        issue.status = new_status
        if new_status == "RESOLVED":
            issue.resolved_by = user.email
            issue.resolved_at = now()
    issue.updated_by = user.email
    issue.updated_at = now()

    log_audit(db, record_id, "STATUS_CHANGE" if new_status else "UPDATED",
              user.email, new_status or "EDITED", "", previous)
    if new_status and new_status != previous:
        # The person who reported the issue always hears about status changes.
        notify(db, [issue.requester_id], f"AWS issue {_label(new_status).lower()}",
               f"{record_id} ({issue.project or ''}) is now {_label(new_status)}.",
               kind="aws", link=f"/aws-issues/{record_id}", record_id=record_id, actor=user)
        email_events.aws_issue_status_changed(db, user, issue, new_status, previous)
    return {"id": record_id}


def handle_reopen_aws_issue(db: Session, body: dict, ctx: Ctx) -> dict:
    user = require_admin(ctx)
    record_id, reason = body.get("id"), body.get("reason")
    issue = db.get(AwsIssue, record_id)
    if not issue:
        raise ApiError("AWS issue not found.")
    if issue.status != "RESOLVED":
        raise ApiError("Only a resolved AWS issue can be reopened.")

    issue.status = "OPEN"
    issue.resolved_by = None
    issue.resolved_at = None
    issue.updated_by = user.email
    issue.updated_at = now()

    log_audit(db, record_id, "REOPENED", user.email, "OPEN", reason or "", "RESOLVED")
    notify(db, _active_user_ids(db, role="DevOps") + [issue.requester_id], "AWS issue reopened",
           f"{issue.project or ''}: {(issue.error_message or '')[:140]}",
           kind="aws", link=f"/aws-issues/{record_id}", record_id=record_id, actor=user)
    email_events.aws_issue_status_changed(db, user, issue, "OPEN", "RESOLVED", reason=reason)
    return {"id": record_id}

# =====================================================================
# Applications (Admin only)
# =====================================================================

def _all_app_names(db: Session) -> list[str]:
    return handle_get_config(db)["applications"]


def handle_list_applications(db: Session, ctx: Ctx) -> list[dict]:
    """Default apps (shown as 'system' rows, can't be deleted) followed by
    the custom apps an admin added."""
    require_admin(ctx)
    custom = db.query(Application).order_by(Application.created_at.asc()).all()
    custom_names = {a.name.lower() for a in custom}
    config = handle_get_config(db)
    rows = [
        {"id": "", "name": n, "date": "", "createdBy": "system", "createdAt": ""}
        for n in config["applications"] if n.lower() not in custom_names
    ]
    rows.extend(application_record(a) for a in custom)
    for row in rows:
        defaults = config["applicationEmailDefaults"].get(row["name"], {})
        row["emailTo"] = defaults.get("to", [])
        row["emailCc"] = defaults.get("cc", [])
    return rows


def handle_admin_add_application(db: Session, body: dict, ctx: Ctx) -> dict:
    user = require_admin(ctx)
    name = str(body.get("name") or "").strip()
    date = str(body.get("date") or "").strip()
    if not name:
        raise ApiError("Application name is required.")
    if not date:
        raise ApiError("Date is required.")
    _require_not_past_date(date, "Date")
    if name.lower() in {n.lower() for n in _all_app_names(db)}:
        raise ApiError(f'"{name}" already exists.')

    ts = now()
    app_row = Application(
        id=generate_id(db, "APPLICATION"), name=name, launch_date=date,
        created_by=user.email, created_at=ts,
    )
    db.add(app_row)
    db.flush()
    log_audit(db, app_row.id, "CREATED", user.email, name, "Application added")
    notify(db, _active_user_ids(db), "New application added", f"{name} is now available in dropdowns.",
           kind="application", link="/applications", record_id=app_row.id, actor=user)
    return {"record": application_record(app_row), "config": handle_get_config(db)}


def handle_admin_remove_application(db: Session, body: dict, ctx: Ctx) -> dict:
    user = require_admin(ctx)
    name = str(body.get("name") or "").strip()
    app_row = db.query(Application).filter(Application.name == name).first()
    if not app_row:
        raise ApiError("Only applications added by an admin can be deleted.")
    app_id = app_row.id
    for prefix in (APP_EMAIL_TO_PREFIX, APP_EMAIL_CC_PREFIX):
        key = _app_email_config_key(prefix, name)
        db.query(ConfigValue).filter(ConfigValue.config_key == key).delete(synchronize_session=False)
    db.delete(app_row)      # real delete: the applications table has no 'deleted' column
    db.flush()
    log_audit(db, app_id, "DELETED", user.email, name, "Application removed")
    return {"config": handle_get_config(db)}


APP_NAME_MAX_LENGTH = 30   # matches the project VARCHAR(30) columns in db/schema.sql


def handle_admin_rename_application(db: Session, body: dict, ctx: Ctx) -> dict:
    """Admin: change an application's name (default or admin-added).
    Everything that points at the old name moves with it: the dropdown entry, the default
    To / Cc e-mail recipients, the deployment ID series, and existing requests' Project / App."""
    from .ids import series_for_app
    from .models import DeploymentSeries
    user = require_admin(ctx)
    old = str(body.get("oldName") or "").strip()
    new = str(body.get("newName") or "").strip()
    if not old:
        raise ApiError("Select the application to rename.")
    if not new:
        raise ApiError("New application name is required.")
    if len(new) > APP_NAME_MAX_LENGTH:
        raise ApiError(f"Application name must be {APP_NAME_MAX_LENGTH} characters or fewer.")
    names = _all_app_names(db)
    current = next((n for n in names if n.lower() == old.lower()), None)
    if not current:
        raise ApiError(f'"{old}" was not found.')
    if new == current:
        return {"config": handle_get_config(db)}
    if new.lower() != current.lower() and new.lower() in {n.lower() for n in names}:
        raise ApiError(f'"{new}" already exists.')

    ts = now()
    # 1) The dropdown entry: admin-added application row and/or default config row.
    app_row = db.query(Application).filter(Application.name == current).first()
    if app_row:
        app_row.name = new
    cfg_rows = db.query(ConfigValue).filter(
        ConfigValue.config_key == "APPLICATION", ConfigValue.config_value == current,
        ConfigValue.deleted.is_(False)).all()
    for row in cfg_rows:
        row.config_value = new
    if cfg_rows:
        # Tombstone so the startup seed does not add the old default name back.
        db.add(ConfigValue(id=generate_id(db, "CONFIG"), config_key="APPLICATION", config_value=current,
                           created_by=user.email, created_at=ts, deleted=True))
    if not app_row and not cfg_rows:
        # Built-in default that was never stored as a config row: store the full list, renamed.
        for n in names:
            if not db.query(Application).filter(Application.name == n).first():
                db.add(ConfigValue(id=generate_id(db, "CONFIG"), config_key="APPLICATION",
                                   config_value=new if n == current else n,
                                   created_by=user.email, created_at=ts, deleted=False))
        db.add(ConfigValue(id=generate_id(db, "CONFIG"), config_key="APPLICATION", config_value=current,
                           created_by=user.email, created_at=ts, deleted=True))

    # 2) Default To / Cc recipients are keyed by the name.
    for prefix in (APP_EMAIL_TO_PREFIX, APP_EMAIL_CC_PREFIX):
        old_key, new_key = _app_email_config_key(prefix, current), _app_email_config_key(prefix, new)
        if old_key != new_key:
            db.query(ConfigValue).filter(ConfigValue.config_key == old_key).update(
                {ConfigValue.config_key: new_key}, synchronize_session=False)

    # 3) Deployment ID series stays the same number (DEP-1000001 ... keeps counting).
    series = series_for_app(db, current)
    old_series_key, new_series_key = current.lower(), new.lower()
    if old_series_key != new_series_key:
        row = db.get(DeploymentSeries, old_series_key)
        if row:
            db.delete(row)
            db.flush()
            db.add(DeploymentSeries(app_key=new_series_key, app_name=new, series=series))
    else:
        row = db.get(DeploymentSeries, old_series_key)
        if row:
            row.app_name = new

    # 4) Existing requests now show the new name (filters and reports keep working).
    updated = 0
    for model in (Deployment, AccessRequest, AwsIssue, Issue):
        updated += db.query(model).filter(model.project == current).update(
            {model.project: new}, synchronize_session=False)
    db.flush()
    log_audit(db, app_row.id if app_row else "APP", "RENAMED", user.email, new,
              f"Application renamed ({updated} request(s) updated)", current)
    notify(db, _active_user_ids(db), "Application renamed", f'"{current}" is now called "{new}".',
           kind="application", link="/applications", actor=user)
    return {"config": handle_get_config(db), "updatedRecords": updated}


def handle_admin_set_application_email_defaults(db: Session, body: dict, ctx: Ctx) -> dict:
    user = require_admin(ctx)
    name = str(body.get("name") or "").strip()
    if name.lower() not in {app.lower() for app in _all_app_names(db)}:
        raise ApiError("Select an existing application.")

    to_ids = email_events._ids(body.get("emailTo"))
    cc_ids = [rid for rid in email_events._ids(body.get("emailCc")) if rid not in to_ids]
    allowed = {
        row["id"] for row in email_events.list_recipient_options(db)
    }
    if any(rid not in allowed for rid in to_ids + cc_ids):
        raise ApiError("Only active, approved OPSFlow users can be set as default recipients.")

    for prefix, values in ((APP_EMAIL_TO_PREFIX, to_ids), (APP_EMAIL_CC_PREFIX, cc_ids)):
        key = _app_email_config_key(prefix, name)
        db.query(ConfigValue).filter(ConfigValue.config_key == key).delete(synchronize_session=False)
        for recipient_id in values:
            db.add(ConfigValue(
                id=generate_id(db, "CONFIG"), config_key=key, config_value=recipient_id,
                created_by=user.email, created_at=now(), deleted=False,
            ))
    db.flush()
    return {"config": handle_get_config(db)}


def handle_initialize_application_email_defaults(db: Session, body: dict, ctx: Ctx) -> dict:
    user = require_admin(ctx)
    initialized = db.query(ConfigValue).filter(
        ConfigValue.config_key == APP_EMAIL_DEFAULTS_INITIALIZED_KEY,
        ConfigValue.deleted.is_(False),
    ).first()
    if not initialized:
        for row in db.query(ConfigValue).all():
            if row.config_key and row.config_key.startswith((APP_EMAIL_TO_PREFIX, APP_EMAIL_CC_PREFIX)):
                db.delete(row)
        db.add(ConfigValue(
            id=generate_id(db, "CONFIG"),
            config_key=APP_EMAIL_DEFAULTS_INITIALIZED_KEY,
            config_value="true",
            created_by=user.email,
            created_at=now(),
            deleted=False,
        ))
        db.flush()
    return {"config": handle_get_config(db)}


def handle_admin_add_config_value(db: Session, body: dict, ctx: Ctx) -> dict:
    user = require_admin(ctx)
    key = str(body.get("configKey") or "").strip()
    value = str(body.get("configValue") or "").strip()
    if key not in ("APPLICATION", "ENVIRONMENT", "ACCESS_TYPE"):
        raise ApiError("Unknown config key.")
    if not value:
        raise ApiError("Config value is required.")
    exists = db.query(ConfigValue).filter(
        ConfigValue.config_key == key, ConfigValue.deleted.is_(False)
    ).all()
    if value.lower() in {c.config_value.lower() for c in exists}:
        raise ApiError(f'"{value}" already exists.')
    db.add(ConfigValue(id=generate_id(db, "CONFIG"), config_key=key, config_value=value,
                       created_by=user.email, created_at=now(), deleted=False))
    db.flush()
    return {"config": handle_get_config(db)}


# =====================================================================
# User management (Admin only)
# =====================================================================

def _get_user(db: Session, user_id) -> User:
    u = db.get(User, user_id)
    if not u or u.deleted:
        raise ApiError("User not found.")
    return u


def handle_admin_approve_user(db: Session, body: dict, ctx: Ctx) -> dict:
    admin = require_admin(ctx)
    u = _get_user(db, body.get("id"))
    previously_approved = u.status == "APPROVED" and u.active
    role = body.get("role")
    if role not in ROLES:
        raise ApiError(ROLE_MSG)
    u.role = role
    u.power = bool(body.get("power")) if role == "DevOps" else False
    u.active = True
    u.status = "APPROVED"
    u.updated_by, u.updated_at = admin.email, now()
    log_audit(db, u.id, "APPROVED", admin.email, role, "Power" if u.power else "")
    notify(db, [u.id], "Your account was approved", f"You can now sign in as {role}.",
           kind="user", actor=admin)
    if not previously_approved:
        email_events.user_approved(db, admin, u)
    return {"user": user_admin_row(u)}


def handle_admin_reject_user(db: Session, body: dict, ctx: Ctx) -> dict:
    admin = require_admin(ctx)
    u = _get_user(db, body.get("id"))
    u.status = "REJECTED"
    u.active = False
    u.role = None
    u.power = False
    u.updated_by, u.updated_at = admin.email, now()
    log_audit(db, u.id, "REJECTED", admin.email, "REJECTED", body.get("reason") or "")
    return {"user": user_admin_row(u)}


def handle_admin_update_user(db: Session, body: dict, ctx: Ctx) -> dict:
    admin = require_admin(ctx)
    u = _get_user(db, body.get("id"))
    role = body.get("role")
    if role not in ROLES:
        raise ApiError(ROLE_MSG)
    power = bool(body.get("power")) if role == "DevOps" else False
    if u.id == admin.id and (role != u.role or not power):
        raise ApiError("You cannot change your own role or admin power.")
    prev = f"{u.role}{' (Admin)' if u.power else ''}"
    was_power = bool(u.power)
    u.role, u.power = role, power
    u.updated_by, u.updated_at = admin.email, now()
    log_audit(db, u.id, "ROLE_CHANGE", admin.email, f"{role}{' (Admin)' if power else ''}", "", prev)
    if power and not was_power:
        notify(db, [u.id], "Admin access granted",
               f"{admin.name} gave you admin access. Refresh the page to see the admin menu.",
               kind="user", actor=admin)
    elif was_power and not power:
        notify(db, [u.id], "Admin access removed",
               f"{admin.name} removed your admin access. Refresh the page to update your menu.",
               kind="user", actor=admin)
    return {"user": user_admin_row(u)}


def handle_admin_deactivate_user(db: Session, body: dict, ctx: Ctx) -> dict:
    admin = require_admin(ctx)
    u = _get_user(db, body.get("id"))
    active = bool(body.get("active"))
    if u.id == admin.id and not active:
        raise ApiError("You cannot deactivate your own account.")
    u.active = active
    u.updated_by, u.updated_at = admin.email, now()
    log_audit(db, u.id, "ACTIVATED" if active else "DEACTIVATED", admin.email,
              "ACTIVE" if active else "INACTIVE")
    return {"user": user_admin_row(u)}


# =====================================================================
# Legacy soft delete (Admin only) — only models retaining soft-delete columns
# =====================================================================

def handle_soft_delete(db: Session, body: dict, ctx: Ctx) -> dict:
    user = require_admin(ctx)
    record_id = body.get("id")
    obj, rtype = find_record(db, record_id)
    if not obj or getattr(obj, "deleted", False) or rtype not in LISTABLE_TYPES:
        raise ApiError("Record not found.")
    if not hasattr(obj, "deleted"):
        raise ApiError("Deleting this record is not supported.")
    obj.deleted = True
    obj.deleted_by = user.email
    obj.deleted_at = now()
    log_audit(db, record_id, "DELETED", user.email, "DELETED")
    return {"id": record_id}