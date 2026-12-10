# Run from the backend folder:  python tests/test_ist_time.py
# Proves that a time stored in UTC is shown in Indian time (API output and e-mails).
import os, sys
os.environ.setdefault("DATABASE_URL", "sqlite:///./unused-test.db")
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from datetime import datetime, timezone

from app.serializers import _iso
from app.email_templates import fmt_dt

utc = datetime(2026, 12, 10, 9, 50, tzinfo=timezone.utc)      # 09:50 UTC  ==  03:20 PM India
ok = fail = 0
def check(label, cond, extra=""):
    global ok, fail
    if cond: ok += 1; print("  PASS", label)
    else: fail += 1; print("  FAIL", label, extra)

check("API time: UTC value becomes +05:30", _iso(utc) == "2026-12-10T15:20:00+05:30", _iso(utc))
check("e-mail time: UTC value shows 03:20 PM IST", fmt_dt(utc) == "10 Dec 2026, 03:20 PM IST", fmt_dt(utc))
check("e-mail time never says UTC", "UTC" not in fmt_dt(utc))
print(f"\n{ok} passed, {fail} failed")
sys.exit(1 if fail else 0)