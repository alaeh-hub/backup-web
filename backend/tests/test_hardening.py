"""Tests for the 1.11.0 hardening: safe saving, verified restores, atomic organize, headers and error answers."""
import json
import threading
import time

from alaeh_backup import state
from alaeh_backup.services import backup as backup_service, jobs, organize, persistence, restore, scan


def _backed_up(rig, text="v1"):
    p = rig.write("Docs/report.docx", text)
    scan.scan_job()
    rig.choose_all()
    backup_service.backup_job()
    return p


def test_dumps_stable_survives_a_dict_changed_by_another_thread():
    data = {str(i): {"n": i} for i in range(3000)}
    stop = threading.Event()

    def churn():
        i = 10_000
        while not stop.is_set():
            data[str(i)] = {"n": i}
            data.pop(str(i - 5), None)
            i += 1

    t = threading.Thread(target=churn)
    t.start()
    try:
        for _ in range(20):
            json.loads(persistence.dumps_stable(data))      # never raises "dictionary changed size during iteration"
    finally:
        stop.set()
        t.join()


def test_write_atomic_leaves_no_temp_file_and_replaces_the_old_one(tmp_path):
    f = tmp_path / "x.json"
    persistence.write_atomic(f, "one")
    persistence.write_atomic(f, "two")
    assert f.read_text("utf8") == "two" and [p.name for p in tmp_path.iterdir()] == ["x.json"]


def test_flush_keeps_a_good_backup_copy_and_stays_dirty_on_failure(rig, monkeypatch):
    rig.write("a.txt")
    scan.scan_job()
    persistence.flush()
    persistence.mark()
    persistence.flush()
    assert (state.DATA / "index.json").exists() and (state.DATA / "index.json.bak").exists()
    persistence.mark()
    monkeypatch.setattr(persistence, "write_atomic", lambda *a: (_ for _ in ()).throw(OSError("disk full")))
    try:
        persistence.flush()
    except OSError:
        pass
    assert state.SAVE.dirty                                   # retried later, not forgotten


def test_saver_thread_survives_an_unexpected_error(monkeypatch):
    calls = []

    def boom():
        calls.append(1)
        raise ValueError("unexpected")

    monkeypatch.setattr(persistence, "flush", boom)
    monkeypatch.setattr(state.SAVE, "dirty", True)
    monkeypatch.setattr(state.SAVE, "first", 0.0)
    real_sleep = time.sleep
    monkeypatch.setattr(persistence.time, "sleep", lambda s: real_sleep(0.01))
    t = threading.Thread(target=persistence.saver, daemon=True)
    t.start()
    for _ in range(100):
        if len(calls) >= 3:
            break
        real_sleep(0.02)
    assert len(calls) >= 3 and t.is_alive()                   # it kept trying instead of dying on the first error


def test_restore_refuses_a_damaged_backup_copy(rig):
    _backed_up(rig, "good content")
    rig.drive_copy("Docs", "report.docx").write_text("bad content")
    fid = rig.ids()["report.docx"]
    out = rig.root / "restored"
    restore.restore_job([{"id": fid, "dest": str(rig.dest)}], str(out), True)
    assert not list(out.rglob("report.docx"))                 # nothing damaged was handed back
    assert not list(out.rglob("*.restoring"))


def test_restore_of_a_good_copy_still_works(rig):
    _backed_up(rig, "good content")
    fid = rig.ids()["report.docx"]
    out = rig.root / "restored"
    restore.restore_job([{"id": fid, "dest": str(rig.dest)}], str(out), True)
    assert [p.read_text() for p in out.rglob("report.docx")] == ["good content"]


def test_organize_copies_leave_no_part_files(rig, tmp_path, monkeypatch):
    docs = tmp_path / "Documents"
    docs.mkdir()
    (docs / "a.pdf").write_text("pdf")
    monkeypatch.setattr(organize, "organize_roots", lambda scope: [str(docs)])
    target = tmp_path / "out"
    state.JOB["state"] = "running"
    try:
        organize.organize_job("personal", str(target))
    finally:
        state.JOB["state"] = "idle"
    assert [p.name for p in target.rglob("*") if p.is_file() and p.suffix != ".json"] == ["a.pdf"]
    assert not list(target.rglob("*.part"))


def test_security_headers_and_no_store_on_the_api(rig):
    r = rig.get("/api/stats")
    assert r.headers["X-Content-Type-Options"] == "nosniff"
    assert r.headers["X-Frame-Options"] == "SAMEORIGIN"
    assert r.headers["Cache-Control"] == "no-store"


def test_a_bad_json_body_is_a_clean_error_not_a_crash(rig, monkeypatch):
    started = []
    monkeypatch.setattr(jobs, "start_job", lambda *a: started.append(a) or True)    # never run a real job from a test
    r = rig.client.post("/api/organize", data="not json", headers={"Host": "127.0.0.1:5001", "Content-Type": "text/plain"})
    assert r.status_code == 202 and len(started) == 1          # read as an empty body, not an unhandled 415/500


def test_unexpected_errors_answer_in_json_and_are_logged(rig, monkeypatch):
    from alaeh_backup.api import settings as api_settings
    monkeypatch.setattr(api_settings.settings, "clean_settings", lambda b: (_ for _ in ()).throw(KeyError("boom")))
    web = rig.client.application
    web.config["PROPAGATE_EXCEPTIONS"] = False
    r = rig.post("/api/settings", {"x": 1})
    assert r.status_code == 500 and "error" in r.json
    assert any("KeyError" in x["message"] for x in persistence.read_logs("error", "boom"))


def test_token_bookkeeping_is_safe_under_parallel_logins():
    from alaeh_backup.api import auth
    errs = []

    def go():
        try:
            for _ in range(200):
                auth.issue_token()
        except Exception as e:
            errs.append(e)

    ts = [threading.Thread(target=go) for _ in range(6)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert not errs and len(state.TOKENS) <= auth.MAX_TOKENS


def test_scanning_a_paired_pc_with_many_files_does_not_crash(rig, monkeypatch):
    from alaeh_backup.services import filesystem, network
    peer = {"id": "p1", "name": "Other"}

    class Fake:
        def walk(self, root, rules_, maxb):
            return iter([(f"a{i}.txt", 10, 1.7e9) for i in range(40)])      # past 16 files the progress report runs

    monkeypatch.setattr(network.PEERS, "get", lambda pc: peer if pc == "p1" else None)
    monkeypatch.setattr(filesystem, "rclient", lambda pc: Fake())
    monkeypatch.setitem(state.SETTINGS, "remote_sources", [{"pc": "p1", "root": "Docs"}])
    rig.write("local.txt")
    scan.scan_job()
    assert sum(1 for f in state.INDEX.values() if f.get("remote")) == 40


def test_diagnostics_report_hides_paths_and_secrets(rig, monkeypatch):
    monkeypatch.setitem(state.SETTINGS, "webhook", "https://hooks.example.com/SECRET-TOKEN")
    persistence.log("error", "backup", r"C:\Users\Someone\Private\taxes.xlsx -> E:\Backup: disk full")
    text = rig.get("/api/diagnostics").get_data(as_text=True)
    assert "Ala Eh! File Backup" in text and "Webhook: set" in text
    assert "SECRET-TOKEN" not in text and "Someone" not in text and "Private" not in text
    assert "taxes.xlsx" in text and "disk full" in text


def test_login_lockout_is_per_address_and_forgets_old_failures(monkeypatch):
    from alaeh_backup.api import auth
    now = time.time()
    monkeypatch.setitem(state.FAILS, "1.1.1.1", [now - 120, now - 5])
    monkeypatch.setitem(state.FAILS, "2.2.2.2", [now - 200])
    auth.purge(now)
    assert state.FAILS["1.1.1.1"] == [now - 5] and "2.2.2.2" not in state.FAILS


def test_a_large_index_is_saved_and_read_back(rig, monkeypatch):
    big = {str(i): {"id": str(i), "path": f"C:\\f\\{i}.txt", "backed": {"E:\\": {"hash": "a" * 64}}} for i in range(50_000)}
    monkeypatch.setattr(state, "INDEX", big)
    persistence.mark()
    persistence.flush()
    assert len(persistence.read_json("index.json", {})) == 50_000 and not state.SAVE.dirty
