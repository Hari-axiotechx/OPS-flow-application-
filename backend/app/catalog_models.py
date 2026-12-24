"""Catalog tables are created by the two explicit SQL migrations, never at startup."""
from sqlalchemy import Column, String, Boolean, DateTime, Text, BigInteger, ForeignKey
from sqlalchemy.sql import func
from .database import Base


class GuideFields:
    guide_text = Column(Text)
    guide_url = Column(String(2048))
    guide_s3_key = Column(String(500))
    guide_file_name = Column(String(150))
    guide_checksum_sha256 = Column(String(64))


class RecordFields:
    created_by = Column(String(50))
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_by = Column(String(50))
    updated_at = Column(DateTime(timezone=True), server_default=func.now())
    deleted = Column(Boolean, nullable=False, default=False)
    deleted_by = Column(String(50))
    deleted_at = Column(DateTime(timezone=True))


class Tool(GuideFields, RecordFields, Base):
    __tablename__ = "catalog_tools"
    id = Column(String(20), primary_key=True)
    name = Column(String(60), nullable=False)
    category = Column(String(30))
    description = Column(Text)
    owner_team = Column(String(10), nullable=False)


class Version(GuideFields, RecordFields, Base):
    __tablename__ = "catalog_versions"
    id = Column(String(20), primary_key=True)
    tool_id = Column(String(20), ForeignKey("catalog_tools.id"), nullable=False)
    version = Column(String(30), nullable=False)
    os = Column(String(10), nullable=False, default="ANY")
    source_type = Column(String(10), nullable=False, default="LINK")
    url = Column(String(2048))
    s3_key = Column(String(500))
    file_name = Column(String(150))
    checksum_sha256 = Column(String(64))
    is_recommended = Column(Boolean, nullable=False, default=False)
    is_deprecated = Column(Boolean, nullable=False, default=False)
    notes = Column(Text)
    last_verified = Column(DateTime(timezone=True))


class Assignment(Base):
    __tablename__ = "catalog_assignments"
    id = Column(String(20), primary_key=True)
    tool_id = Column(String(20), ForeignKey("catalog_tools.id"), nullable=False)
    team = Column(String(10), nullable=False)
    level = Column(String(20))
    requirement = Column(String(12), nullable=False, default="REQUIRED")
    created_by = Column(String(50))
    created_at = Column(DateTime(timezone=True), server_default=func.now())


class Maintainer(Base):
    __tablename__ = "catalog_maintainers"
    user_id = Column(String(20), primary_key=True)
    team = Column(String(10), primary_key=True)
    granted_by = Column(String(50))
    granted_at = Column(DateTime(timezone=True), server_default=func.now())


class UserStatus(Base):
    __tablename__ = "catalog_user_status"
    user_id = Column(String(20), primary_key=True)
    tool_id = Column(String(20), ForeignKey("catalog_tools.id"), primary_key=True)
    version_id = Column(String(20))
    status = Column(String(12), nullable=False, default="INSTALLED")
    updated_at = Column(DateTime(timezone=True), server_default=func.now())


class Upload(Base):
    __tablename__ = "catalog_uploads"
    id = Column(String(36), primary_key=True)
    user_id = Column(String(20), ForeignKey("users.id"), nullable=False)
    team = Column(String(10), nullable=False)
    kind = Column(String(10), nullable=False)
    s3_key = Column(String(500), nullable=False, unique=True)
    file_name = Column(String(150), nullable=False)
    size_bytes = Column(BigInteger, nullable=False)
    checksum_sha256 = Column(String(64), nullable=False)
    expires_at = Column(DateTime(timezone=True), nullable=False)
    consumed = Column(Boolean, nullable=False, default=False)
