"""Software Catalog actions. Every read/write checks the authenticated database user."""
import json
from datetime import datetime, timezone
from urllib.parse import urlsplit

from sqlalchemy import func
from .auth_helpers import require_auth, require_admin, is_admin, ROLES
from .catalog_models import Tool, Version, Assignment, Maintainer, UserStatus
from .config import settings
from .errors import ApiError
from .ids import generate_id
from .logic import log_audit, notify
from .models import User
from . import catalog_storage as storage

TEAMS = [role for role in ROLES if role != "Manager"]
LEVELS = ["Associate", "Intermediate", "Senior"]
REQUIREMENTS = ["REQUIRED", "RECOMMENDED", "OPTIONAL"]
OS_OPTIONS = ["WINDOWS"]


def now():
    return datetime.now(timezone.utc)


def actor(ctx):
    u = require_auth(ctx)
    if u.deleted:
        raise ApiError("Your account is not active.")
    return u


def choice(value, allowed, label):
    if value not in allowed:
        raise ApiError(f"Invalid {label}.")
    return value


def string(value, max_len, label, required=False):
    if value is None:
        value = ""
    if not isinstance(value, str) or len(value.strip()) > max_len or "\x00" in value:
        raise ApiError(f"{label} must be text of at most {max_len} characters.")
    value = value.strip()
    if required and not value:
        raise ApiError(f"{label} is required.")
    return value or None


def boolean(value, label):
    if type(value) is not bool:
        raise ApiError(f"{label} must be true or false.")
    return value


def link(value, label, required=False):
    value = string(value, 2048, label, required)
    if value is None:
        return None
    try:
        parsed = urlsplit(value)
        if (parsed.scheme.lower() != "https" or not parsed.hostname or parsed.username is not None
                or parsed.password is not None or any(c.isspace() or ord(c) < 32 for c in value)
                or "\\" in value):
            raise ValueError()
    except ValueError:
        raise ApiError(f"{label} must be a valid HTTPS URL.")
    return value


def maintained_teams(db, u):
    if is_admin(u):
        return list(TEAMS)
    # Grants are effective only while the employee is still in the granted team.
    return [u.role] if u.role in TEAMS and db.get(Maintainer, (u.id, u.role)) else []


def can_edit(db, u, team):
    return team in maintained_teams(db, u)


def editor(db, ctx, team):
    u = actor(ctx)
    choice(team, TEAMS, "owning team")
    if not can_edit(db, u, team):
        raise ApiError("Forbidden: you cannot modify software owned by this team.")
    return u


def tool_row(db, tool_id, lock=False):
    q = db.query(Tool).filter_by(id=tool_id, deleted=False)
    row = (q.with_for_update() if lock else q).first()
    if not row:
        raise ApiError("Software not found.")
    return row


def version_row(db, tool_id, version_id):
    row = db.query(Version).filter_by(id=version_id, tool_id=tool_id, deleted=False).first()
    if not row:
        raise ApiError("Software version not found.")
    return row


def requirement_for(assignments, user):
    rows = [a for a in assignments if a.team == user.role]
    match = next((a for a in rows if a.level and a.level == user.level), None)
    match = match or next((a for a in rows if a.level is None), None)
    return match.requirement if match else None


def assignments_for(db, tool_id):
    return db.query(Assignment).filter_by(tool_id=tool_id).all()


def notify_catalog_audience(db, tool, user, title, message, record_id):
    assignments = assignments_for(db, tool.id)
    if not assignments:
        return
    teams = {assignment.team for assignment in assignments}
    audience = db.query(User).filter(
        User.active.is_(True), User.status == "APPROVED", User.deleted.is_(False),
        User.role.in_(teams),
    ).all()
    recipients = [person.id for person in audience if requirement_for(assignments, person)]
    notify(db, recipients, title, message, kind="software", link="/software-catalog",
           record_id=record_id, actor=user)


def can_view(db, u, t):
    # All authenticated employees can browse/download; edit actions remain team-restricted.
    return bool(u and not u.deleted)


def visible_tool(db, u, tool_id):
    t = tool_row(db, tool_id)
    if not can_view(db, u, t):
        raise ApiError("Software is not available.")
    return t


def guide(row):
    return {"text": row.guide_text or "", "url": row.guide_url or "",
            "fileName": row.guide_file_name, "hasFile": bool(row.guide_s3_key)}


def has_guide(row):
    return bool(row.guide_text or row.guide_url or row.guide_s3_key)


def snapshot(row):
    if isinstance(row, Tool):
        return {"name": row.name, "category": row.category, "description": row.description,
                "ownerTeam": row.owner_team, "guide": guide(row), "deleted": row.deleted}
    return {"version": row.version, "os": row.os, "sourceType": row.source_type,
            "url": row.url, "fileName": row.file_name,
            "recommended": row.is_recommended, "deprecated": row.is_deprecated,
            "notes": row.notes, "guide": guide(row), "deleted": row.deleted}


def audit(db, rid, action, user, before=None, after=None):
    # Audit metadata, never upload tickets or signed URLs.
    log_audit(db, rid, action, user.email, new_value=json.dumps(after, default=str) if after is not None else "",
              previous_value=json.dumps(before, default=str) if before is not None else "")


def update_guide(db, u, team, row, body):
    if "guideText" in body:
        row.guide_text = string(body["guideText"], 15000, "Installation instructions")
    if "guideUrl" in body:
        row.guide_url = link(body["guideUrl"], "Installation guide URL")
    if body.get("guideUploadTicket"):
        row.guide_s3_key, row.guide_file_name, row.guide_checksum_sha256 = storage.consume(
            db, u, team, "GUIDE", body["guideUploadTicket"])
    elif body.get("removeGuideFile") is True:
        row.guide_s3_key = row.guide_file_name = row.guide_checksum_sha256 = None


def initial_assignments(body, owner_team, user):
    rows = body.get("assignments", [{"team": owner_team, "requirement": "REQUIRED"}])
    if not isinstance(rows, list) or not rows or len(rows) > len(TEAMS) * (len(LEVELS) + 1):
        raise ApiError("Select at least one valid team assignment.")
    normalized, seen = [], set()
    for row in rows:
        if not isinstance(row, dict):
            raise ApiError("Invalid team assignment.")
        team = choice(row.get("team"), TEAMS, "assigned team")
        if not is_admin(user) and team != owner_team:
            raise ApiError("Only an admin may assign software across teams.")
        level = row.get("level") or None
        if level is not None:
            choice(level, LEVELS, "designation")
        requirement = choice(row.get("requirement", "REQUIRED"), REQUIREMENTS, "requirement")
        key = (team, level)
        if key in seen:
            raise ApiError("A team and designation can only be assigned once.")
        seen.add(key)
        normalized.append((team, level, requirement))
    if (owner_team, None) not in seen:
        raise ApiError("Include the owning team in the software assignments.")
    return normalized


def packed_version(v, editable):
    data = {"id": v.id, "version": v.version, "os": v.os, "sourceType": v.source_type,
            "fileName": v.file_name, "notes": v.notes,
            "createdBy": v.created_by or "",
            "recommended": bool(v.is_recommended), "deprecated": bool(v.is_deprecated),
            "guide": guide(v), "lastVerified": v.last_verified}
    if editable:
        data["url"] = v.url
    return data


def list_catalog(db, body, ctx):
    u = actor(ctx)
    teams = maintained_teams(db, u)
    all_assignments = db.query(Assignment).all()
    by_tool = {}
    for a in all_assignments:
        by_tool.setdefault(a.tool_id, []).append(a)
    statuses = {s.tool_id: s for s in db.query(UserStatus).filter_by(user_id=u.id)}
    versions = {}
    for v in db.query(Version).filter_by(deleted=False).order_by(
            Version.is_deprecated, Version.created_at.desc(), Version.id).all():
        versions.setdefault(v.tool_id, []).append(v)
    tools = db.query(Tool).filter_by(deleted=False).order_by(func.lower(Tool.name)).all()
    creator_emails = {
        email.lower()
        for email in [
            *(tool.created_by for tool in tools),
            *(version.created_by for rows in versions.values() for version in rows),
        ]
        if email
    }
    creator_names = {
        user.email.lower(): user.name
        for user in db.query(User).filter(func.lower(User.email).in_(creator_emails)).all()
    } if creator_emails else {}
    result = []
    for t in tools:
        assignments = by_tool.get(t.id, [])
        req = requirement_for(assignments, u)
        editable = t.owner_team in teams
        s = statuses.get(t.id)
        packed_versions = [packed_version(v, editable) for v in versions.get(t.id, [])]
        for version in packed_versions:
            version["createdByName"] = creator_names.get(version["createdBy"].lower(), "")
        result.append({"id": t.id, "name": t.name, "category": t.category, "description": t.description,
            "ownerTeam": t.owner_team, "createdBy": t.created_by or "",
            "createdByName": creator_names.get((t.created_by or "").lower(), ""),
            "canEdit": editable, "requirement": req,
            "audienceTeams": sorted({a.team for a in assignments}), "guide": guide(t),
            "assignments": [{"id": a.id, "team": a.team, "level": a.level, "requirement": a.requirement}
                            for a in assignments] if editable else [],
            "versions": packed_versions,
            "installedVersionId": s.version_id if s and s.status == "INSTALLED" else None})
    return {"tools": result, "role": u.role, "level": u.level, "isAdmin": is_admin(u),
            "editorTeams": teams, "teams": TEAMS, "levels": LEVELS,
            "uploadsEnabled": bool(settings.CATALOG_S3_BUCKET.strip())}


def save_tool(db, body, ctx):
    if body.get("id"):
        if "assignments" in body or "initialVersion" in body:
            raise ApiError("Edit assignments and versions from their catalog actions.")
        t = tool_row(db, body["id"], lock=True)
        u = editor(db, ctx, t.owner_team)
        before = snapshot(t)
        if "ownerTeam" in body and body["ownerTeam"] != t.owner_team:
            raise ApiError("Tool ownership cannot be changed in this form.")
    else:
        team = choice(body.get("ownerTeam"), TEAMS, "owning team")
        u = editor(db, ctx, team)
        new_assignments = initial_assignments(body, team, u)
        initial_version = body.get("initialVersion")
        if not isinstance(initial_version, dict) or initial_version.get("id"):
            raise ApiError("Add an initial version with a download link or uploaded package.")
        t = Tool(id=generate_id(db, "CATALOG_TOOL"), owner_team=team, created_by=u.email, deleted=False)
        before = None
    name = string(body.get("name", t.name), 60, "Software name", True)
    duplicate = db.query(Tool).filter(func.lower(Tool.name) == name.lower(), Tool.deleted.is_(False), Tool.id != t.id).first()
    if duplicate:
        raise ApiError("A software entry with this name already exists.")
    t.name = name
    t.category = string(body.get("category", t.category), 30, "Category")
    t.description = string(body.get("description", t.description), 5000, "Description")
    update_guide(db, u, t.owner_team, t, body)
    t.updated_by, t.updated_at = u.email, now()
    if before is None:
        db.add(t)
        db.flush()
        for team, level, requirement in new_assignments:
            db.add(Assignment(id=generate_id(db, "CATALOG_ASSIGNMENT"), tool_id=t.id,
                              team=team, level=level, requirement=requirement, created_by=u.email))
            audit(db, t.id, "CATALOG_ASSIGNMENT_CHANGE", u, None,
                  {"team": team, "level": level, "requirement": requirement})
        db.flush()
        if initial_version is not None:
            version_body = {**initial_version, "toolId": t.id}
            save_version(db, version_body, ctx)
    after = snapshot(t)
    audit(db, t.id, "CATALOG_TOOL_CREATE" if before is None else "CATALOG_TOOL_UPDATE", u, before, after)
    if before is not None and before != after:
        notify_catalog_audience(db, t, u, "Software details updated",
                                f"{t.name} details were updated.", t.id)
    return {"id": t.id}


def save_version(db, body, ctx):
    t = tool_row(db, body.get("toolId"), lock=True)
    u = editor(db, ctx, t.owner_team)
    if body.get("id"):
        v = version_row(db, t.id, body["id"])
        before = snapshot(v)
    else:
        v = Version(id=generate_id(db, "CATALOG_VERSION"), tool_id=t.id,
                    created_by=u.email, deleted=False, is_recommended=False, is_deprecated=False)
        before = None
    v.version = string(body.get("version", v.version), 30, "Version", True)
    v.os = choice(body.get("os", v.os or "WINDOWS"), OS_OPTIONS, "operating system")
    if db.query(Version).filter_by(tool_id=t.id, version=v.version, os=v.os, deleted=False).filter(Version.id != v.id).first():
        raise ApiError("This version and operating system already exist.")
    v.source_type = choice(body.get("sourceType", v.source_type or "LINK"), ["LINK", "S3"], "download source")
    if v.source_type == "LINK":
        v.url = link(body.get("url", v.url), "Download URL", True)
        v.s3_key = v.file_name = None
        v.checksum_sha256 = None
    else:
        v.url = None
        if body.get("uploadTicket"):
            v.s3_key, v.file_name, v.checksum_sha256 = storage.consume(db, u, t.owner_team, "INSTALLER", body["uploadTicket"])
        if not v.s3_key:
            raise ApiError("Please upload the installer file.")
    v.notes = string(body.get("notes", v.notes), 5000, "Version notes")
    v.is_recommended = boolean(body.get("recommended", bool(v.is_recommended)), "Recommended")
    v.is_deprecated = boolean(body.get("deprecated", bool(v.is_deprecated)), "Deprecated")
    if v.is_deprecated:
        v.is_recommended = False
    update_guide(db, u, t.owner_team, v, body)
    v.updated_by, v.updated_at = u.email, now()
    if before is None:
        db.add(v)
    audit(db, v.id, "CATALOG_VERSION_CREATE" if before is None else "CATALOG_VERSION_UPDATE", u, before, snapshot(v))
    if v.is_recommended:
        message = f"{t.name} version {v.version} is company-recommended. Use it if it is compatible with your project."
    elif before is None:
        message = f"{t.name} version {v.version} is now available. Check compatibility before updating."
    else:
        message = f"{t.name} version {v.version} was updated. Review the changes before updating."
    notify_catalog_audience(
        db, t, u,
        "New software version available" if before is None else "Software version updated",
        message,
        v.id,
    )
    return {"id": v.id}


def archive_tool(db, body, ctx):
    t = tool_row(db, body.get("id"), lock=True)
    u = editor(db, ctx, t.owner_team)
    before = snapshot(t)
    latest = db.query(Version).filter_by(tool_id=t.id, deleted=False).order_by(
        Version.is_deprecated, Version.created_at.desc(), Version.id).first()
    message = f"{t.name} and its listed versions have been archived and are no longer available."
    if latest:
        message += f" The most recent release was {latest.version}; check All software for a newer compatible release or replacement."
    else:
        message += " Check All software for an approved replacement."
    notify_catalog_audience(db, t, u, "Software archived", message, t.id)
    t.deleted, t.deleted_by, t.deleted_at = True, u.email, now()
    audit(db, t.id, "CATALOG_TOOL_ARCHIVE", u, before, snapshot(t))
    return {"id": t.id}


def save_assignment(db, body, ctx):
    t = tool_row(db, body.get("toolId"), lock=True)
    u = editor(db, ctx, t.owner_team)
    team = choice(body.get("team"), TEAMS, "assigned team")
    if not is_admin(u) and team != t.owner_team:
        raise ApiError("Only an admin may assign software across teams.")
    level = body.get("level") or None
    if level is not None:
        choice(level, LEVELS, "designation")
    a = db.query(Assignment).filter_by(tool_id=t.id, team=team, level=level).first()
    before = {"team": team, "level": level, "requirement": a.requirement} if a else None
    if body.get("remove") is True:
        if a:
            db.delete(a)
        after = None
    else:
        req = choice(body.get("requirement"), REQUIREMENTS, "requirement")
        if a:
            a.requirement = req
        else:
            db.add(Assignment(id=generate_id(db, "CATALOG_ASSIGNMENT"), tool_id=t.id,
                              team=team, level=level, requirement=req, created_by=u.email))
        after = {"team": team, "level": level, "requirement": req}
    audit(db, t.id, "CATALOG_ASSIGNMENT_CHANGE", u, before, after)
    return {"id": t.id}


def admin_people(db, body, ctx):
    u = actor(ctx)
    require_admin(ctx)
    grants = {(m.user_id, m.team) for m in db.query(Maintainer).all()}
    people = []
    for p in db.query(User).filter_by(deleted=False).order_by(User.name).all():
        active = bool(p.active and p.status == "APPROVED")
        if not ((active and p.role in TEAMS) or (p.id, p.role) in grants):
            continue
        people.append({"id": p.id, "name": p.name, "email": p.email, "role": p.role, "level": p.level,
                       "maintainer": (p.id, p.role) in grants, "active": active})
    return people


def set_maintainer(db, body, ctx):
    u = actor(ctx)
    require_admin(ctx)
    enabled = boolean(body.get("enabled"), "Maintainer access")
    team = choice(body.get("team"), TEAMS if enabled else [*TEAMS, "Manager"], "team")
    target = db.query(User).filter_by(id=body.get("userId"), deleted=False).with_for_update().first()
    if not target:
        raise ApiError("Employee not found.")
    if enabled and (target.role != team or not target.active or target.status != "APPROVED"):
        raise ApiError("Select an approved, active employee of the owning team.")
    old = db.get(Maintainer, (target.id, team))
    if enabled and not old:
        db.add(Maintainer(user_id=target.id, team=team, granted_by=u.email))
    elif not enabled and old:
        db.delete(old)
    audit(db, target.id, "CATALOG_MAINTAINER_CHANGE", u, {"team": team, "enabled": bool(old)}, {"team": team, "enabled": enabled})
    return {"id": target.id}


def set_level(db, body, ctx):
    u = actor(ctx)
    require_admin(ctx)
    target = db.query(User).filter_by(id=body.get("userId"), deleted=False).with_for_update().first()
    if not target:
        raise ApiError("Employee not found.")
    level = body.get("level") or None
    if level is not None:
        choice(level, LEVELS, "designation")
    old = target.level
    target.level = level
    target.updated_by, target.updated_at = u.email, now()
    audit(db, target.id, "CATALOG_LEVEL_CHANGE", u, old, level)
    return {"id": target.id, "level": level}


def set_status(db, body, ctx):
    u = actor(ctx)
    t = tool_row(db, body.get("toolId"), lock=True)
    if not can_view(db, u, t):
        raise ApiError("Software is not available.")
    installed = boolean(body.get("installed"), "Installed")
    row = db.get(UserStatus, (u.id, t.id))
    if installed:
        v = version_row(db, t.id, body.get("versionId"))
        if row is None:
            row = UserStatus(user_id=u.id, tool_id=t.id)
            db.add(row)
        row.version_id, row.status, row.updated_at = v.id, "INSTALLED", now()
    elif row:
        db.delete(row)
    return {"id": t.id, "installed": installed}


def download(db, body, ctx):
    u = actor(ctx)
    t = visible_tool(db, u, body.get("toolId"))
    kind = choice(body.get("kind", "INSTALLER"), ["INSTALLER", "GUIDE_FILE", "GUIDE_LINK"], "download type")
    v = version_row(db, t.id, body["versionId"]) if body.get("versionId") else None
    if kind == "INSTALLER":
        if not v:
            raise ApiError("Select a software version.")
        url = link(v.url, "Download URL", True) if v.source_type == "LINK" else storage.download(v.s3_key, v.file_name)
        rid = v.id
    else:
        g = v if v and has_guide(v) else t
        rid = g.id
        if kind == "GUIDE_LINK":
            url = link(g.guide_url, "Guide link", True)
        else:
            if not g.guide_s3_key:
                raise ApiError("No installation document is attached.")
            url = storage.download(g.guide_s3_key, g.guide_file_name)
    audit(db, rid, "CATALOG_DOWNLOAD_REQUEST", u, after={"kind": kind, "toolId": t.id})
    return {"url": url}


def prepare_upload(db, body, ctx):
    team = choice(body.get("team"), TEAMS, "owning team")
    u = editor(db, ctx, team)
    return storage.prepare(db, u, team, body)
