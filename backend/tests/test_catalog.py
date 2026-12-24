"""Run from backend: python tests/test_catalog.py
Optional real PostgreSQL: CATALOG_TEST_DATABASE_URL points ONLY to a disposable empty DB.
Uses mocked S3 responses; never contacts AWS or sends email.
"""
import json
import os
import sys
import unittest
from pathlib import Path
from unittest.mock import patch
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
TEST_URL = os.environ.get("CATALOG_TEST_DATABASE_URL")
os.environ["DATABASE_URL"] = TEST_URL or "sqlite://"
os.environ["TOKEN_SECRET"] = "catalog-test-only-secret"
from app import models, catalog, logic, catalog_storage as storage
from app.catalog_models import Upload, Version
from app.database import Base, get_db, engine as pg_engine
from app.main import app
from app.security import make_session_token
from app.config import Settings, settings
from fastapi.testclient import TestClient


class FakeS3:
    def __init__(self):
        self.objects = {}
        self.presigned_expirations = []
    def generate_presigned_post(self, **kwargs):
        self.presigned_expirations.append(kwargs["ExpiresIn"])
        return {"url": "https://test.example.com/upload", "fields": kwargs["Fields"]}
    def head_object(self, Bucket, Key, ChecksumMode):
        return self.objects[Key]
    def copy_object(self, Bucket, Key, CopySource, **kwargs):
        self.objects[Key] = self.objects[CopySource["Key"]].copy()
    def delete_object(self, Bucket, Key):
        self.objects.pop(Key, None)
    def generate_presigned_url(self, *args, **kwargs):
        return "https://test.example.com/private-file"


class CatalogTests(unittest.TestCase):
    def test_catalog_bucket_configuration_uses_supplied_bucket(self):
        config = Settings(DATABASE_URL="sqlite://", CATALOG_S3_BUCKET="")
        self.assertEqual(config.CATALOG_S3_BUCKET, "lower-env-bucket")
        self.assertEqual(config.CATALOG_S3_PREFIX, "software-catalog")

    def test_complete_http_flow(self):
        if TEST_URL:
            engine = pg_engine
            with engine.connect() as conn:
                # Refuse to touch an existing app database.
                existing = conn.execute(text("SELECT to_regclass('opsflow.users'), to_regclass('public.users')")).one()
                if any(existing):
                    self.fail("Use an empty, disposable PostgreSQL database for this test.")
                conn.execute(text("CREATE SCHEMA IF NOT EXISTS opsflow"))
                root = Path(__file__).resolve().parents[2]
                for name in ["db/schema.sql", "db/migrations/2026-12-19_software_catalog.sql", "db/migrations/2026-12-19_software_catalog_guides.sql", "db/migrations/2026-12-19_software_catalog.sql", "db/migrations/2026-12-19_software_catalog_guides.sql"]:
                    conn.exec_driver_sql((root/name).read_text(encoding="utf-8-sig"))
                conn.commit()
        else:
            engine = create_engine("sqlite://", connect_args={"check_same_thread":False}, poolclass=StaticPool)
            Base.metadata.create_all(engine)
        Session = sessionmaker(bind=engine, autoflush=False)
        roles = {"admin":("DevOps",True,None), "dev":("Developer",False,"Senior"), "qa":("QA",False,"Associate"),
                 "ordinary":("Developer",False,"Associate"), "cloud":("DevOps",False,None), "inactive":("QA",False,None),
                 "manager":("Manager",False,None)}
        with Session() as db:
            for i,(role,power,level) in roles.items():
                db.add(models.User(id=i,name=i,email=i+"@example.com",password_hash="unused",role=role,power=power,
                                   level=level,active=i!="inactive",status="APPROVED",deleted=False,preferences={}))
            db.commit()
        def dep():
            with Session() as db:
                yield db
        app.dependency_overrides[get_db] = dep
        c = TestClient(app)
        counters = {}
        from app.ids import PREFIXES
        def fake_id(db, kind):
            counters[kind] = counters.get(kind,0)+1
            return f"{PREFIXES[kind]}-{counters[kind]:06d}"
        def call(action, user="admin", data=None, good=True, read=False):
            headers = {"Authorization":"Bearer "+make_session_token(user+"@example.com")} if user else {}
            if read:
                r = c.get("/api", params={"action":action}, headers=headers).json()
            else:
                r = c.post("/api",json={"action":action,**(data or {})},headers=headers).json()
            self.assertEqual(r["ok"],good, f"{action} {user}: {r}")
            print("PASS",action,user,"allowed" if good else "denied")
            return r.get("data") if good else r["error"]
        def read(user):
            return call("listCatalog",user,read=True)["tools"]
        def grant(user, team, enabled=True):
            return call("catalogSetMaintainer",data={"userId":user,"team":team,"enabled":enabled})
        def add_version(tool, number, user="dev", **extra):
            return call("catalogSaveVersion",user,{"toolId":tool,"version":number,"os":"WINDOWS","sourceType":"LINK","url":"https://vendor.example/download",**extra})["id"]
        fake = FakeS3()
        try:
            with patch.object(catalog, "generate_id", wraps=catalog.generate_id if TEST_URL else fake_id), patch.object(logic, "generate_id", wraps=logic.generate_id if TEST_URL else fake_id), patch.object(storage, "client",return_value=fake), patch.object(settings,"CATALOG_S3_BUCKET","test-only"), patch("app.mailer.dispatch_pending"):
                call("listCatalog",None,good=False,read=True)
                call("listCatalog","inactive",good=False,read=True)
                call("catalogSaveTool","dev",{"name":"Illegal","ownerTeam":"Developer"},good=False)
                call("catalogSaveTool",data={"name":"Manager team denied","ownerTeam":"Manager"},good=False)
                self.assertNotIn("Manager",call("listCatalog",read=True)["teams"])
                people = call("catalogAdminPeople",read=True)
                self.assertTrue(all(person["active"] for person in people))
                self.assertNotIn("manager@example.com",[person["email"] for person in people])
                self.assertNotIn("inactive@example.com",[person["email"] for person in people])
                call("catalogSetMaintainer",data={"userId":"manager","team":"Manager","enabled":True},good=False)
                call("catalogSetMaintainer","qa",{"userId":"qa","team":"QA","enabled":True},good=False)
                grant("dev","Developer"); grant("qa","QA")
                call("catalogSetMaintainer",data={"userId":"ordinary","team":"QA","enabled":True},good=False)
                call("catalogSaveTool","dev",{"name":"Missing download source","ownerTeam":"Developer"},good=False)
                bare = call("catalogSaveTool","qa",{"name":"Optional guide example","ownerTeam":"QA",
                    "initialVersion":{"version":"0","os":"WINDOWS","sourceType":"LINK",
                                      "url":"https://vendor.example/optional-guide"}})["id"]
                bare_record = next(t for t in read("qa") if t["id"] == bare)
                self.assertEqual(bare_record["guide"], {"text":"","url":"","fileName":None,"hasFile":False})
                self.assertEqual(bare_record["createdBy"], "qa@example.com")
                self.assertEqual(bare_record["createdByName"], "qa")
                self.assertEqual(bare_record["versions"][0]["createdBy"], "qa@example.com")
                self.assertEqual(bare_record["versions"][0]["createdByName"], "qa")
                call("catalogSaveVersion","qa",{"toolId":bare,"version":"1","url":"https://vendor.example/download","guideText":"Plain steps only"})
                call("catalogArchiveTool","qa",{"id":bare})
                tool = call("catalogSaveTool","dev",{"name":"Java","ownerTeam":"Developer","category":"Runtime",
                      "guideText":"Install then verify java -version", "guideUrl":"https://docs.example.com/java",
                      "initialVersion":{"version":"0","os":"WINDOWS","sourceType":"LINK",
                                        "url":"https://vendor.example/java","recommended":False}})["id"]
                self.assertEqual(read("ordinary")[0]["guide"]["text"],"Install then verify java -version")
                unassigned_java = next(t for t in read("qa") if t["id"] == tool)
                self.assertIsNone(unassigned_java["requirement"])
                self.assertEqual(unassigned_java["audienceTeams"],["Developer"])
                call("catalogSaveTool","qa",{"id":tool,"name":"Hijacked"},good=False)
                v17 = add_version(tool,"17")
                v17_record = next(v for v in read("dev")[0]["versions"] if v["id"] == v17)
                self.assertEqual(v17_record["createdBy"], "dev@example.com")
                self.assertEqual(v17_record["createdByName"], "dev")
                ordinary_notices = call("listNotifications","ordinary",read=True)["items"]
                self.assertCountEqual([notice["message"] for notice in ordinary_notices],
                                      ["Java version 0 is now available. Check compatibility before updating.",
                                       "Java version 17 is now available. Check compatibility before updating."])
                self.assertTrue(all(notice["kind"] == "software" and notice["link"] == "/software-catalog"
                                    for notice in ordinary_notices))
                self.assertFalse(call("listNotifications","dev",read=True)["items"])
                self.assertFalse(call("listNotifications","qa",read=True)["items"])
                v21 = add_version(tool,"21",recommended=True,guideText="Java 21 steps",guideUrl="https://docs.example.com/java21")
                recommendation_notice = next(n for n in call("listNotifications","ordinary",read=True)["items"]
                                             if "company-recommended" in n["message"])
                self.assertIn("Java version 21", recommendation_notice["message"])
                self.assertEqual(call("catalogDownload","qa",{"toolId":tool,"versionId":v17})["url"],"https://vendor.example/download")
                call("catalogSaveVersion","qa",{"toolId":tool,"id":v21,"notes":"wrong"},good=False)
                call("catalogSaveVersion","dev",{"toolId":tool,"version":"21","os":"WINDOWS","url":"https://example.com"},good=False)
                call("catalogSaveVersion","dev",{"toolId":tool,"version":"22","url":"javascript:alert(1)"},good=False)
                call("catalogSaveTool","dev",{"id":tool,"name":"Java","guideUrl":"http://unsafe.example"},good=False)
                call("catalogSaveTool","dev",{"name":"Cross-team denied","ownerTeam":"Developer",
                      "assignments":[{"team":"Developer","requirement":"REQUIRED"},{"team":"QA","requirement":"REQUIRED"}]},good=False)
                call("catalogSaveAssignment","dev",{"toolId":tool,"team":"QA","requirement":"OPTIONAL"},good=False)
                call("catalogSaveAssignment",data={"toolId":tool,"team":"QA","level":"Associate","requirement":"RECOMMENDED"})
                self.assertEqual(read("qa")[0]["requirement"],"RECOMMENDED")
                self.assertEqual(call("catalogDownload","cloud",{"toolId":tool,"versionId":v21})["url"],"https://vendor.example/download")
                self.assertEqual(call("catalogDownload","qa",{"toolId":tool,"versionId":v17,"kind":"GUIDE_LINK"})["url"],"https://docs.example.com/java")
                self.assertEqual(call("catalogDownload","qa",{"toolId":tool,"versionId":v21,"kind":"GUIDE_LINK"})["url"],"https://docs.example.com/java21")
                call("catalogSetStatus","qa",{"toolId":tool,"versionId":v21,"installed":True})
                self.assertEqual(read("qa")[0]["installedVersionId"],v21)
                call("catalogSetStatus","qa",{"toolId":tool,"installed":False})
                self.assertIsNone(read("qa")[0]["installedVersionId"])
                call("catalogSaveAssignment","dev",{"toolId":tool,"team":"Developer","level":"Senior","requirement":"OPTIONAL"})
                self.assertEqual(read("dev")[0]["requirement"],"OPTIONAL")
                call("catalogSetLevel","ordinary",{"userId":"ordinary","level":"Senior"},good=False)
                call("catalogSetLevel",data={"userId":"ordinary","level":"Senior"})
                self.assertEqual(read("ordinary")[0]["requirement"],"OPTIONAL")
                call("catalogPrepareUpload","ordinary",{"team":"Developer","kind":"GUIDE"},good=False)
                sha = "a"*64
                upload = call("catalogPrepareUpload","dev",{"team":"Developer","kind":"GUIDE","fileName":"installation.pdf","size":12,"checksumSha256":sha})
                ticket = upload["ticket"]
                self.assertEqual(fake.presigned_expirations[-1], 600)
                with Session() as db:
                    self.assertTrue(db.get(Upload,ticket).s3_key.startswith("software-catalog/staging/"))
                call("catalogPrepareUpload","dev",{"team":"Developer","kind":"GUIDE","fileName":"guide.txt","size":storage.MAX_GUIDE,"checksumSha256":sha})
                call("catalogPrepareUpload","dev",{"team":"Developer","kind":"GUIDE","fileName":"guide.txt","size":storage.MAX_GUIDE+1,"checksumSha256":sha},good=False)
                self.assertEqual(storage.validate_file(
                    "INSTALLER", "large.zip", storage.MAX_INSTALLER, sha), sha)
                call("catalogPrepareUpload","dev",{"team":"Developer","kind":"INSTALLER","fileName":"large.zip",
                    "size":storage.MAX_INSTALLER+1,"checksumSha256":sha},good=False)
                with Session() as db:
                    row=db.get(Upload,ticket); fake.objects[row.s3_key]={"ContentLength":12,"ChecksumSHA256":storage.checksum_bytes(sha),"ETag":"etag"}
                call("catalogSaveVersion","admin",{"toolId":tool,"id":v21,"guideUploadTicket":ticket},good=False)
                with Session() as db:
                    row=db.get(Upload,ticket)
                    fake.objects[row.s3_key]["ChecksumSHA256"]="wrong"
                call("catalogSaveVersion","dev",{"toolId":tool,"id":v21,"guideUploadTicket":ticket},good=False)
                with Session() as db:
                    row=db.get(Upload,ticket)
                    fake.objects[row.s3_key]["ChecksumSHA256"]=storage.checksum_bytes(sha)
                call("catalogSaveVersion","dev",{"toolId":tool,"id":v21,"guideUploadTicket":ticket})
                with Session() as db:
                    self.assertTrue(db.get(Version,v21).guide_s3_key.startswith("software-catalog/files/guide/"))
                    self.assertNotIn(db.get(Upload,ticket).s3_key, fake.objects)
                self.assertTrue(next(v for v in read("qa")[0]["versions"] if v["id"] == v21)["guide"]["hasFile"])
                call("catalogDownload","qa",{"toolId":tool,"versionId":v21,"kind":"GUIDE_FILE"})
                call("catalogSaveVersion","dev",{"toolId":tool,"id":v17,"guideUploadTicket":ticket},good=False)
                call("catalogSaveVersion","dev",{"toolId":tool,"id":v21,"removeGuideFile":True,"guideText":"","guideUrl":""})
                self.assertEqual(call("catalogDownload","qa",{"toolId":tool,"versionId":v21,"kind":"GUIDE_LINK"})["url"],"https://docs.example.com/java")
                call("catalogPrepareUpload","dev",{"team":"Developer","kind":"GUIDE","fileName":"evil.exe","size":10,"checksumSha256":sha},good=False)
                installer = call("catalogPrepareUpload","dev",{"team":"Developer","kind":"INSTALLER","fileName":"java.zip","size":15,"checksumSha256":sha})
                self.assertEqual(fake.presigned_expirations[-1], 3600)
                with Session() as db:
                    row=db.get(Upload,installer["ticket"]); fake.objects[row.s3_key]={"ContentLength":15,"ChecksumSHA256":storage.checksum_bytes(sha),"ETag":"etag"}
                call("catalogSaveVersion","dev",{"toolId":tool,"version":"22","os":"LINUX","sourceType":"S3","uploadTicket":installer["ticket"]},good=False)
                v22 = call("catalogSaveVersion","dev",{"toolId":tool,"version":"22","os":"WINDOWS","sourceType":"S3","uploadTicket":installer["ticket"]})["id"]
                qa_notices = call("listNotifications","qa",read=True)["items"]
                self.assertTrue(any("Java version 22" in notice["message"] for notice in qa_notices))
                call("catalogDownload","qa",{"toolId":tool,"versionId":v22,"kind":"INSTALLER"})
                call("catalogSaveVersion","dev",{"toolId":tool,"id":v17,"deprecated":True,"recommended":True})
                legacy = next(v for v in read("qa")[0]["versions"] if v["id"]==v17)
                self.assertTrue(legacy["deprecated"]); self.assertFalse(legacy["recommended"])
                grant("dev","Developer",False)
                call("catalogSaveTool","dev",{"id":tool,"name":"Forbidden"},good=False)
                self.assertTrue(read("dev"))
                call("catalogArchiveTool",data={"id":tool})
                archived_notice = next(n for n in call("listNotifications","ordinary",read=True)["items"]
                                       if n["title"] == "Software archived")
                self.assertIn("Java and its listed versions have been archived", archived_notice["message"])
                self.assertIn("newer compatible release or replacement", archived_notice["message"])
                call("deleteNotification","ordinary",{"id":archived_notice["id"]})
                call("deleteNotification","ordinary",{"id":archived_notice["id"]})
                self.assertFalse(read("qa"))
                shared = call("catalogSaveTool",data={"name":"Shared onboarding tool","ownerTeam":"Developer",
                    "initialVersion":{"version":"1.0","os":"WINDOWS","sourceType":"LINK",
                                      "url":"https://vendor.example/shared"},
                    "assignments":[{"team":"Developer","requirement":"REQUIRED"},{"team":"QA","requirement":"REQUIRED"}]})["id"]
                self.assertEqual(next(t for t in read("qa") if t["id"] == shared)["requirement"],"REQUIRED")
                call("catalogArchiveTool",data={"id":shared})
                with_installer = call("catalogSaveTool",data={"name":"App with initial download","ownerTeam":"Developer",
                    "assignments":[{"team":"Developer","requirement":"REQUIRED"},{"team":"QA","requirement":"REQUIRED"}],
                    "initialVersion":{"version":"1.0","os":"WINDOWS","sourceType":"LINK",
                                      "url":"https://vendor.example/windows-app.exe","recommended":True}})["id"]
                qa_app = next(t for t in read("qa") if t["id"] == with_installer)
                self.assertEqual(qa_app["versions"][0]["version"],"1.0")
                self.assertEqual(qa_app["versions"][0]["os"],"WINDOWS")
                with Session() as db:
                    self.assertGreater(db.query(models.AuditLog).count(),10)
        finally:
            app.dependency_overrides.clear()
            c.close()
            engine.dispose()

if __name__ == "__main__":
    unittest.main(verbosity=2)
