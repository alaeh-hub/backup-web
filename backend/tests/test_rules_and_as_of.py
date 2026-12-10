import os
import time
from datetime import datetime

import pytest



from alaeh_backup import state
from alaeh_backup.services import backup as backup_service, persistence, restore, rules, scan, settings
def set_mtime(path, when):
    t = datetime.strptime(when, "%Y-%m-%d %H:%M").timestamp()
    os.utime(path, (t, t))


# ---------------------------------------------------------------- rule tester and presets

def test_tester_names_the_built_in_rule_and_the_folder_that_hides_a_file(rig):
    r = rig.post("/api/rules/test", {"path": str(rig.src / "node_modules" / "x" / "lib.js")}).json
    assert r["skipped"] and r["origin"] == "built-in" and r["rule"] == "node_modules" and r["inside"] is True
    assert rig.post("/api/rules/test", {"path": str(rig.src / "Docs" / "a.docx")}).json == {"skipped": False}


def test_tester_uses_your_own_rules_and_the_junk_switch(rig, monkeypatch):
    monkeypatch.setitem(state.SETTINGS, "excludes", ["*.mkv", "/Private"])
    f = str(rig.src / "Movies" / "film.MKV")
    assert rig.post("/api/rules/test", {"path": f}).json["rule"] == "*.mkv"
    assert rig.post("/api/rules/test", {"path": str(rig.src / "Private" / "a.txt")}).json["origin"] == "yours"
    assert not rig.post("/api/rules/test", {"path": str(rig.src / "Docs" / "Private" / "a.txt")}).json["skipped"]   # "/" anchors to the top
    monkeypatch.setitem(state.SETTINGS, "skip_junk", False)
    assert not rig.post("/api/rules/test", {"path": str(rig.src / "node_modules" / "a.js")}).json["skipped"]


def test_tester_agrees_with_what_a_scan_does(rig, monkeypatch):
    monkeypatch.setitem(state.SETTINGS, "excludes", ["*.log", "Cache2", "/Private"])
    paths = ["Docs/a.docx", "Docs/run.log", "Docs/Cache2/b.txt", "Private/c.txt", "Docs/Private/d.txt", "x/.git/e", "Docs/~$lock.docx"]
    for p in paths:
        rig.write(p)
    scan.scan_job()
    scanned = {os.path.normpath(f["path"]) for f in state.INDEX.values()}
    for p in paths:
        full = os.path.normpath(str(rig.src / p))
        assert (full not in scanned) == rig.post("/api/rules/test", {"path": full}).json["skipped"], p


def test_tester_reports_the_size_limit(rig, monkeypatch):
    big = rig.write("big.bin", "x" * 3000)
    monkeypatch.setitem(state.SETTINGS, "max_size_mb", 1)
    assert not rig.post("/api/rules/test", {"path": str(big)}).json["skipped"]
    monkeypatch.setattr(os.path, "getsize", lambda p: 5 * 1048576)
    r = rig.post("/api/rules/test", {"path": str(big)}).json
    assert r["skipped"] and r["origin"] == "size"


def test_tester_rejects_an_empty_path(rig):
    assert rig.post("/api/rules/test", {"path": "  "}).status_code == 400


def test_rules_are_deduplicated_and_limited():
    s = settings.clean_settings({"excludes": ["*.LOG", "*.log", " ", "dist"], "schedule": {"time": "22:00", "days": []}})
    assert s["excludes"] == ["*.LOG", "dist"]
    with pytest.raises(ValueError):
        settings.clean_settings({"excludes": ["x" * 300], "schedule": {"time": "22:00", "days": []}})
    with pytest.raises(ValueError):
        settings.clean_settings({"excludes": [f"r{i}" for i in range(501)], "schedule": {"time": "22:00", "days": []}})


def test_presets_are_sent_with_the_settings_and_every_rule_compiles(rig):
    presets = rig.get("/api/settings").json["rule_presets"]
    assert {p["key"] for p in presets} >= {"developer", "logs", "videos"}
    for p in presets:
        assert p["rules"] and rules.compile_rules(p["rules"])


# ---------------------------------------------------------------- restore as of a date

def make_history(rig, monkeypatch):
    """v1 dated 2026-01-10, v2 dated 2026-02-10, v3 (current) dated 2026-03-10, all backed up."""
    monkeypatch.setitem(state.SETTINGS, "keep_versions", 5)
    p = rig.write("Docs/plan.txt", "v1")
    set_mtime(p, "2026-01-10 09:00")
    scan.scan_job(); rig.choose_all(); backup_service.backup_job()
    for text, when in (("v2 text", "2026-02-10 09:00"), ("v3 text!", "2026-03-10 09:00")):
        p.write_text(text); set_mtime(p, when)
        backup_service.backup_job(scan_first=True)
    return p, rig.ids()["plan.txt"]


def restore_as_of(rig, fid, when, target):
    r = rig.post("/api/restore", {"items": [{"id": fid, "dest": str(rig.dest)}], "target": str(target), "as_of": when})
    assert r.status_code == 202, r.json
    for _ in range(200):
        if rig.get("/api/job").json["state"] != "running":
            break
        time.sleep(0.05)


def test_restore_as_of_picks_the_copy_that_was_current_that_day(rig, monkeypatch, tmp_path):
    p, fid = make_history(rig, monkeypatch)
    out = tmp_path / "out"
    restore_as_of(rig, fid, "2026-02-20", out)
    got = list(out.rglob("plan*"))
    assert [g.read_text() for g in got] == ["v2 text"] and "version 20260210-090000" in got[0].name


def test_restore_as_of_a_late_date_restores_the_current_copy_by_name(rig, monkeypatch, tmp_path):
    p, fid = make_history(rig, monkeypatch)
    out = tmp_path / "out"
    restore_as_of(rig, fid, "2026-12-01", out)
    assert [g.name for g in out.rglob("plan*")] == ["plan.txt"]
    assert (out / "src" / "Docs" / "plan.txt").read_text() == "v3 text!"


def test_restore_as_of_before_any_copy_fails_clearly_and_writes_nothing(rig, monkeypatch, tmp_path):
    p, fid = make_history(rig, monkeypatch)
    out = tmp_path / "out"
    restore_as_of(rig, fid, "2025-12-31", out)
    assert not list(out.rglob("plan*"))
    assert any("on or before 2025-12-31" in r["message"] for r in persistence.read_logs(level="error"))


def test_restore_as_of_never_overwrites_the_file_on_the_pc(rig, monkeypatch, tmp_path):
    p, fid = make_history(rig, monkeypatch)
    restore_as_of(rig, fid, "2026-01-31", "")
    assert p.read_text() == "v3 text!"
    assert (p.parent / "plan (version 20260110-090000).txt").read_text() == "v1"


def test_a_bad_date_is_refused(rig):
    r = rig.post("/api/restore", {"items": [{"id": "x", "dest": "y"}], "as_of": "last tuesday"})
    assert r.status_code == 400


def test_parse_as_of_accepts_a_day_or_a_minute():
    assert restore.parse_as_of("2026-03-01") == datetime(2026, 3, 1, 23, 59, 59)
    assert restore.parse_as_of("2026-03-01 14:30") == datetime(2026, 3, 1, 14, 30, 59)
    assert restore.parse_as_of("") is None


def test_versions_are_listed_for_a_file_deleted_from_the_pc(rig, monkeypatch):
    p, fid = make_history(rig, monkeypatch)
    p.unlink()
    scan.scan_job()
    assert fid in state.GONE
    assert len(rig.get(f"/api/files/{fid}/versions").json) == 2
