import os

from test_backup import bump


from alaeh_backup import state
from alaeh_backup.services import backup as backup_service, filesystem, jobs, queries, scan
def _backed_up(rig, text="v1"):
    p = rig.write("Docs/report.docx", text)
    scan.scan_job()
    rig.choose_all()
    backup_service.backup_job()
    return p


def test_verify_remembers_its_result_and_alerts_on_damage(rig, monkeypatch):
    monkeypatch.setitem(state.META, "last_verify", None)
    _backed_up(rig)
    backup_service.verify_job()
    assert state.META["last_verify"]["bad"] == 0 and rig.get("/api/stats").json["last_verify"]["ok"] == 1
    rig.drive_copy("Docs", "report.docx").write_text("damaged")
    backup_service.verify_job()
    st = rig.get("/api/stats").json
    assert st["last_verify"]["bad"] == 1 and any(a["key"].startswith("verify:") for a in st["alerts"])
    monkeypatch.setitem(state.META, "last_verify", None)


def test_older_versions_are_kept_and_restored_beside_the_file(rig, monkeypatch):
    monkeypatch.setitem(state.SETTINGS, "keep_versions", 2)
    p = _backed_up(rig, "first")
    p.write_text("second version")
    bump(p)
    backup_service.backup_job(scan_first=True)
    assert any(".versions" in f for f in rig.on_drive())
    fid = rig.ids()["report.docx"]
    vs = rig.get(f"/api/files/{fid}/versions").json
    assert len(vs) == 1
    out = rig.root / "restored"
    rig.post("/api/restore", {"items": [{"id": fid, "dest": str(rig.dest), "version": vs[0]["version"]}], "target": str(out)})
    for _ in range(100):
        if state.JOB["state"] != "running":
            break
        import time; time.sleep(0.05)
    got = [f for f in out.rglob("*") if f.is_file()]
    assert len(got) == 1 and "(version " in got[0].name and got[0].read_text() == "first"


def test_alerts_for_a_full_drive_a_stale_backup_and_a_failed_run(rig, monkeypatch):
    _backed_up(rig)
    monkeypatch.setitem(state.META, "last_backup", "2020-01-01 10:00:00")
    monkeypatch.setitem(state.SETTINGS, "alert_stale_days", 7)
    keys = [a["key"] for a in rig.get("/api/stats").json["alerts"]]
    assert "stale" in keys
    monkeypatch.setitem(state.SETTINGS, "alert_stale_days", 0)
    assert "stale" not in [a["key"] for a in rig.get("/api/stats").json["alerts"]]
    monkeypatch.setitem(state.SETTINGS, "alert_low_space_pct", 100)
    assert any(a["key"].startswith("low:") for a in rig.get("/api/stats").json["alerts"])
    monkeypatch.setitem(state.SETTINGS, "alert_low_space_pct", 0)
    state.HISTORY.append({"at": "2026-01-01 00:00:00", "failed": 2, "copied": 0, "skipped": 0, "copied_bytes": 0, "seconds": 0, "trigger": "manual"})
    assert any(a["key"].startswith("failed:") for a in rig.get("/api/stats").json["alerts"])


def test_a_missing_drive_is_an_alert(rig, monkeypatch):
    _backed_up(rig)
    monkeypatch.setitem(state.SETTINGS, "dest_vols", {str(rig.dest): "DEADBEEF"})
    monkeypatch.setattr(filesystem, "volume_info", lambda p: ("X", "00000001"))
    a = rig.get("/api/stats").json["alerts"]
    assert any(x["key"].startswith("drive:") and x["level"] == "error" for x in a)


def test_alerts_reach_the_webhook_once_a_day(rig, monkeypatch):
    _backed_up(rig)
    sent = []
    monkeypatch.setattr(jobs, "notify", lambda t: sent.append(t) or (True, ""))
    monkeypatch.setitem(state.SETTINGS, "webhook", "http://example.invalid/hook")
    monkeypatch.setitem(state.SETTINGS, "alert_low_space_pct", 100)
    monkeypatch.setitem(state.META, "alerted", {})
    queries.ALERT_EVERY[0] = 0
    queries.alert_check()
    n = len(sent)
    assert n >= 1
    queries.ALERT_EVERY[0] = 0
    queries.alert_check()
    assert len(sent) == n


def test_the_new_settings_are_saved_and_clamped(rig):
    s = rig.get("/api/settings").json
    s.update(keep_versions=99, alert_low_space_pct=5, alert_stale_days=-3)
    out = rig.post("/api/settings", s).json
    assert out["keep_versions"] == 20 and out["alert_low_space_pct"] == 5 and out["alert_stale_days"] == 0
    s.update(keep_versions=0, alert_low_space_pct=10, alert_stale_days=7)
    rig.post("/api/settings", s)


def test_packaged_build_finds_the_ui_next_to_the_exe(monkeypatch, tmp_path):
    """The frozen exe unpacks the UI into sys._MEIPASS; reading it from an environment variable crashed the app on start."""
    from alaeh_backup import state
    monkeypatch.setattr(state.sys, "frozen", True, raising=False)
    monkeypatch.setattr(state.sys, "_MEIPASS", str(tmp_path), raising=False)
    assert state.resolve_dist() == tmp_path / "frontend_dist"
