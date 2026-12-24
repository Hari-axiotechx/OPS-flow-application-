"""Private S3 files. Browser uploads directly; the API never proxies large installers."""
import base64
import logging
import re
from datetime import datetime, timedelta, timezone
from pathlib import PurePath
from urllib.parse import quote
from uuid import uuid4

from .catalog_models import Upload
from .config import settings
from .errors import ApiError

logger = logging.getLogger(__name__)

GUIDE_EXT = {".pdf", ".doc", ".docx", ".txt", ".md", ".rtf", ".odt", ".xls", ".xlsx",
             ".ppt", ".pptx", ".csv", ".png", ".jpg", ".jpeg", ".webp"}
INSTALLER_EXT = {".zip", ".jar", ".msi", ".exe", ".tar", ".gz", ".tgz", ".7z", ".whl"}
MAX_GUIDE = 3 * 1024**2
MAX_INSTALLER = 1024 * 1024**2


def catalog_prefix():
    prefix = (settings.CATALOG_S3_PREFIX or "").strip().strip("/")
    if not prefix or any(part in {"", ".", ".."} for part in prefix.split("/")):
        raise ApiError("Invalid catalog storage prefix.")
    return prefix


def client():
    if not settings.CATALOG_S3_BUCKET.strip():
        raise ApiError("File uploads are not configured. Ask the admin to configure private catalog storage.")
    import boto3
    from botocore.config import Config
    return boto3.client("s3", region_name=settings.CATALOG_S3_REGION,
                        config=Config(signature_version="s3v4"))


def checksum_bytes(hex_value):
    return base64.b64encode(bytes.fromhex(hex_value)).decode("ascii")


def utcnow():
    return datetime.now(timezone.utc)


def validate_file(kind, name, size, checksum):
    if kind not in {"GUIDE", "INSTALLER"}:
        raise ApiError("Invalid upload type.")
    if (not isinstance(name, str) or not name.strip() or len(name) > 150
            or name in {".", ".."} or any(c in name for c in '/\\')
            or any(ord(c) < 32 or ord(c) == 127 for c in name)):
        raise ApiError("Invalid file name (maximum 150 characters).")
    if PurePath(name).suffix.lower() not in (GUIDE_EXT if kind == "GUIDE" else INSTALLER_EXT):
        raise ApiError("Unsupported file extension.")
    limit = MAX_GUIDE if kind == "GUIDE" else MAX_INSTALLER
    if type(size) is not int or size <= 0 or size > limit:
        raise ApiError(f"File must be between 1 byte and {limit // 1024**2} MiB.")
    if not isinstance(checksum, str) or not re.fullmatch(r"[a-fA-F0-9]{64}", checksum):
        raise ApiError("Invalid SHA-256 checksum.")
    return checksum.lower()


def prepare(db, user, team, body):
    kind, name, size = body.get("kind"), body.get("fileName"), body.get("size")
    sha = validate_file(kind, name, size, body.get("checksumSha256"))
    ticket = str(uuid4())
    # Never use a client-controlled filename as the object key.
    prefix = catalog_prefix()
    key = f"{prefix}/staging/{ticket}"
    checksum = checksum_bytes(sha)
    fields = {"Content-Type": "application/octet-stream",
              "x-amz-checksum-algorithm": "SHA256", "x-amz-checksum-sha256": checksum}
    conditions = [{k: v} for k, v in fields.items()] + [["content-length-range", size, size]]
    try:
        post = client().generate_presigned_post(Bucket=settings.CATALOG_S3_BUCKET,
            Key=key, Fields=fields, Conditions=conditions,
            ExpiresIn=3600 if kind == "INSTALLER" else 600)
    except ApiError:
        raise
    except Exception:
        logger.exception("Could not prepare a software catalog S3 upload")
        raise ApiError("Could not prepare file upload. Check the catalog storage configuration.")
    db.add(Upload(id=ticket, user_id=user.id, team=team, kind=kind, s3_key=key,
                  file_name=name, size_bytes=size, checksum_sha256=sha,
                  expires_at=utcnow() + (timedelta(hours=2) if kind == "INSTALLER" else timedelta(minutes=30)),
                  consumed=False))
    return {"ticket": ticket, "url": post["url"], "fields": post["fields"]}


def consume(db, user, team, kind, ticket):
    if not isinstance(ticket, str) or len(ticket) != 36:
        raise ApiError("Invalid upload ticket.")
    row = db.query(Upload).filter_by(id=ticket).with_for_update().first()
    if not row or row.consumed or row.user_id != user.id or row.team != team or row.kind != kind:
        raise ApiError("Upload ticket not available for this operation.")
    expiry = row.expires_at
    if expiry.tzinfo is None:
        expiry = expiry.replace(tzinfo=timezone.utc)
    if expiry <= utcnow():
        raise ApiError("Upload expired. Select the file and upload again.")
    bucket = settings.CATALOG_S3_BUCKET
    key = f"{catalog_prefix()}/files/{kind.lower()}/{row.id}"
    try:
        s3 = client()
        head = s3.head_object(Bucket=bucket, Key=row.s3_key, ChecksumMode="ENABLED")
        if head["ContentLength"] != row.size_bytes or head.get("ChecksumSHA256") != checksum_bytes(row.checksum_sha256):
            raise ApiError("Uploaded file size or checksum does not match.")
        source = {"Bucket": bucket, "Key": row.s3_key}
        if head.get("VersionId") and head["VersionId"] != "null":
            source["VersionId"] = head["VersionId"]
        # Publish a separate object never writable via the browser's upload URL.
        s3.copy_object(Bucket=bucket, Key=key, CopySource=source,
                       CopySourceIfMatch=head["ETag"], ChecksumAlgorithm="SHA256",
                       MetadataDirective="REPLACE", ContentType="application/octet-stream",
                       ContentDisposition="attachment")
        published = s3.head_object(Bucket=bucket, Key=key, ChecksumMode="ENABLED")
        if published["ContentLength"] != row.size_bytes or published.get("ChecksumSHA256") != checksum_bytes(row.checksum_sha256):
            raise ApiError("Published file verification failed.")
        try:
            s3.delete_object(Bucket=bucket, Key=row.s3_key)
        except Exception:
            logger.warning("Published catalog upload but could not remove staging object %s", row.id, exc_info=True)
    except ApiError:
        raise
    except Exception:
        logger.exception("Could not verify or publish a software catalog S3 upload")
        raise ApiError("Could not verify the uploaded file. Please upload again or contact the admin.")
    row.consumed = True
    return key, row.file_name, row.checksum_sha256


def download(key, name):
    legacy_prefix = "catalog/files/"
    current_prefix = f"{catalog_prefix()}/files/"
    if not isinstance(key, str) or not (key.startswith(current_prefix) or key.startswith(legacy_prefix)):
        raise ApiError("Invalid catalog file location.")
    try:
        return client().generate_presigned_url("get_object", Params={
            "Bucket": settings.CATALOG_S3_BUCKET, "Key": key,
            "ResponseContentDisposition": "attachment; filename*=UTF-8''" + quote(name or "download", safe=""),
            "ResponseContentType": "application/octet-stream",
        }, ExpiresIn=300)
    except ApiError:
        raise
    except Exception:
        logger.exception("Could not create a software catalog S3 download URL")
        raise ApiError("Could not create the secure download link.")
