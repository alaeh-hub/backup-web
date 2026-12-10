import json
import os
import shutil

import pytest



from alaeh_backup import state
from alaeh_backup.services import backup as backup_service, filesystem, organize, queries, restore, scan
def bump(path, seconds=5):
    st = os.stat(path)
    os.utime(path, (st.st_atime + seconds, st.st_mtime + seconds))


# ---------------------------------------------------------------- scan

def test_first_scan_holds_every_file_for_review(rig):
    rig.write("Docs/a.docx")
    rig.write("Docs/b.txt")
    msg = scan.scan_job()
    stats = rig.get("/api/stats").json
    assert stats["review_files"] == 2 and stats["backed_files"] == 0 and stats["pending_files"] == 0
    assert "2 new files are waiting for your review" in msg


def test_scan_skips_junk(rig):
    rig.write("Docs/keep.docx")
    rig.write("node_modules/x/lib.js")
    rig.write("Windows/system.dll")
    rig.write("Docs/~$lock.docx")
    rig.write("Docs/cache.tmp")
    scan.scan_job()
    assert sorted(rig.ids()) == ["keep.docx"]


def test_scan_with_nothing_to_scan_keeps_the_list(rig, monkeypatch):
    rig.write("a.txt")
    scan.scan_job()
    assert len(state.INDEX) == 1
    monkeypatch.setitem(state.SETTINGS, "sources", [])
    with pytest.raises(RuntimeError):
        scan.scan_job()
    assert len(state.INDEX) == 1


def test_a_folder_that_cannot_be_read_keeps_its_records(rig, monkeypatch):
    rig.write("Docs/a.txt")
    rig.write("Other/b.txt")
    scan.scan_job()
    real = os.scandir

    def flaky(p):
        if str(p).endswith("Docs"):
            raise PermissionError("locked")
        return real(p)

    monkeypatch.setattr(os, "scandir", flaky)
    scan.scan_job()
    assert sorted(rig.ids()) == ["a.txt", "b.txt"]


def test_the_backup_drive_is_never_scanned(rig, monkeypatch):
    rig.write("a.txt")
    (rig.dest / "somewhere").mkdir()
    (rig.dest / "somewhere" / "old.txt").write_text("x")
    monkeypatch.setitem(state.SETTINGS, "sources", [str(rig.dest)])
    scan.scan_job()
    assert state.INDEX == {}


# ---------------------------------------------------------------- choosing and backing up

def test_only_chosen_files_are_copied(rig):
    rig.write("Docs/a.docx", "one")
    rig.write("Docs/b.txt", "two")
    scan.scan_job()
    rig.post("/api/files/select", {"selected": True, "ids": [rig.ids()["a.docx"]]})
    backup_service.backup_job()
    assert rig.on_drive() == [os.path.join(filesystem.pc_folder(str(rig.dest)), "src", "Docs", "a.docx")]


def test_quick_pick_previews_before_it_changes_anything(rig):
    rig.write("Documents/report.docx")
    rig.write("Videos/clip.mp4")
    scan.scan_job()
    dry = rig.post("/api/presets/apply", {"preset": "office", "replace_all": True, "dry": True}).json
    assert dry["backed"] == 1 and dry["skipped"] == 1
    assert rig.get("/api/stats").json["review_files"] == 2          # nothing changed yet
    rig.post("/api/presets/apply", {"preset": "office", "replace_all": True})
    stats = rig.get("/api/stats").json
    assert stats["pending_files"] == 1 and stats["skipped_files"] == 1 and stats["review_files"] == 0


def test_a_changed_file_replaces_its_backup_and_keeps_no_versions(rig):
    p = rig.write("Docs/report.docx", "v1")
    scan.scan_job()
    rig.choose_all()
    backup_service.backup_job()
    p.write_text("v1 and more text")
    bump(p)
    backup_service.backup_job(scan_first=True)
    assert rig.drive_copy("Docs", "report.docx").read_text() == "v1 and more text"
    assert not any(".versions" in f for f in rig.on_drive())


def test_everything_backed_up_says_so(rig):
    rig.write("a.txt")
    scan.scan_job()
    rig.choose_all()
    assert "waiting to back up" in scan.scan_job()
    backup_service.backup_job()
    assert "Everything is backed up" in scan.scan_job()
    assert "already backed up" in backup_service.backup_job()


def test_new_files_are_held_and_skipped_files_stay_skipped(rig):
    a = rig.write("Docs/a.txt")
    s = rig.write("Docs/skip.txt")
    scan.scan_job()
    rig.post("/api/files/select", {"selected": True, "ids": [rig.ids()["a.txt"]]})
    rig.post("/api/files/select", {"selected": False, "ids": [rig.ids()["skip.txt"]]})
    backup_service.backup_job()
    bump(s)
    rig.write("Docs/new.txt")
    scan.scan_job()
    review = [i["name"] for i in rig.get("/api/review").json["items"]]
    assert review == ["new.txt"]
    assert rig.get("/api/stats").json["skipped_files"] == 1
    assert a.exists()


def test_new_files_inside_a_skipped_folder_stay_skipped(rig):
    rig.write("A/B/old.txt")
    rig.write("Docs/keep.txt")
    scan.scan_job()
    rig.post("/api/files/select", {"selected": False, "prefix": str(rig.src / "A")})
    rig.write("A/B/C/new.txt")
    rig.write("A/new2.txt")
    rig.write("Docs/new3.txt")
    scan.scan_job()
    review = [i["name"] for i in rig.get("/api/review").json["items"]]
    assert "new.txt" not in review and "new2.txt" not in review
    assert any("keep.txt" in n or "new3.txt" in n or n == "Docs" for n in review)
    assert rig.get("/api/stats").json["skipped_files"] == 3


def test_skipped_folder_rule_holds_with_include_new_files(rig, monkeypatch):
    rig.write("A/old.txt")
    scan.scan_job()
    rig.post("/api/files/select", {"selected": False, "prefix": str(rig.src / "A")})
    monkeypatch.setitem(state.SETTINGS, "new_files", "include")
    rig.write("A/new.txt")
    rig.write("Other/new.txt")
    scan.scan_job()
    sel = {f["path"]: f["selected"] for f in state.INDEX.values()}
    assert sel[str(rig.src / "A" / "new.txt")] == 0
    assert sel[str(rig.src / "Other" / "new.txt")] == 1


def test_backing_a_skipped_folder_up_again_lifts_the_rule(rig):
    rig.write("A/old.txt")
    scan.scan_job()
    rig.post("/api/files/select", {"selected": False, "prefix": str(rig.src / "A")})
    rig.post("/api/files/select", {"selected": True, "prefix": str(rig.src / "A")})
    rig.write("A/new.txt")
    scan.scan_job()
    assert [i["name"] for i in rig.get("/api/review").json["items"]] == ["new.txt"]


def test_a_choice_made_during_a_scan_is_kept(rig, monkeypatch):
    rig.write("Docs/a.txt")
    scan.scan_job()
    fid = rig.ids()["a.txt"]
    real = os.scandir

    def scan_then_choose(p):
        rig.post("/api/files/select", {"selected": True, "ids": [fid]})   # the user clicks mid-scan
        monkeypatch.setattr(os, "scandir", real)
        return real(p)

    monkeypatch.setattr(os, "scandir", scan_then_choose)
    scan.scan_job()
    assert state.INDEX[fid]["selected"] == 1


def test_select_never_treats_an_empty_request_as_everything(rig):
    rig.write("a.txt")
    scan.scan_job()
    assert rig.post("/api/files/select", {"selected": True, "ids": []}).json["changed"] == 0
    assert rig.post("/api/files/select", {"selected": True}).status_code == 400
    assert rig.get("/api/stats").json["review_files"] == 1


# ---------------------------------------------------------------- safety of the copies

def test_an_interrupted_copy_keeps_the_old_backup(rig, monkeypatch):
    p = rig.write("a.txt", "good copy")
    scan.scan_job()
    rig.choose_all()
    backup_service.backup_job()
    target = rig.drive_copy("a.txt")
    p.write_text("new content")
    bump(p)
    scan.scan_job()

    def boom(src, dst, **kw):          # the copy is written, then the drive fails while it is being finished
        raise OSError("disk full")

    monkeypatch.setattr(shutil, "copystat", boom)
    backup_service.backup_job()
    monkeypatch.undo()
    assert target.read_text() == "good copy"
    assert not any(f.endswith(".part") for f in rig.on_drive())


def test_a_deleted_file_can_still_be_restored(rig):
    p = rig.write("Docs/a.docx", "important")
    scan.scan_job()
    rig.choose_all()
    backup_service.backup_job()
    p.unlink()
    scan.scan_job()
    assert any(r["path"] == str(p) for r in rig.get("/api/files?status=has_backup").json["rows"])
    fid = next(iter(state.GONE))
    restore.restore_job([{"id": fid, "dest": str(rig.dest)}], "", False)
    assert p.read_text() == "important"


def test_restore_does_not_overwrite_unless_asked(rig):
    p = rig.write("a.txt", "backed up")
    scan.scan_job()
    rig.choose_all()
    backup_service.backup_job()
    p.write_text("changed on the PC")
    fid = rig.ids()["a.txt"]
    restore.restore_job([{"id": fid, "dest": str(rig.dest)}], "", False)
    assert p.read_text() == "changed on the PC"
    restore.restore_job([{"id": fid, "dest": str(rig.dest)}], "", True)
    assert p.read_text() == "backed up"


# ---------------------------------------------------------------- devices

def test_two_pcs_with_one_name_get_separate_folders(rig):
    folder = rig.dest / filesystem._folder_name(state.PC["name"])
    folder.mkdir()
    (folder / "pc-id.json").write_text(json.dumps({"id": "another-pc", "name": filesystem._folder_name(state.PC["name"])}))
    got = filesystem.pc_folder(str(rig.dest), create=True)
    assert got != filesystem._folder_name(state.PC["name"]) and got.startswith(filesystem._folder_name(state.PC["name"]) + "-")
    state._PCF.clear()
    assert filesystem.pc_folder(str(rig.dest)) == got          # and it is recognised again next time


def test_devices_lists_every_pc_folder_on_the_drive(rig):
    rig.write("a.txt")
    scan.scan_job()
    rig.choose_all()
    backup_service.backup_job()
    other = rig.dest / "OFFICE-2"
    other.mkdir()
    (other / "pc-id.json").write_text(json.dumps({"id": "zzz", "name": "OFFICE-2", "user": "Ana"}))
    (rig.dest / "not-a-pc").mkdir()
    devices = rig.get("/api/devices").json[0]["devices"]
    assert [(d["name"], d["this_pc"]) for d in devices] == [(state.PC["name"], True), ("OFFICE-2", False)]
    assert rig.get(f"/api/devices/size?dest={rig.dest}&folder=..").status_code == 400


def test_labels_are_safe_and_unique():
    out = queries.labels(["C:/..", "D:/CON", "E:/Docs", "F:/docs"])
    assert len(set(v.lower() for v in out.values())) == 4
    assert all(v not in ("", ".", "..") and v.upper() != "CON" for v in out.values())


# ---------------------------------------------------------------- who may call the API

def test_other_sites_cannot_use_the_api(rig):
    assert rig.client.get("/api/job", headers={"Host": "evil.example:5001"}).status_code == 403
    assert rig.post("/api/scan", headers={"Origin": "http://evil.example"}).status_code == 403
    assert rig.post("/api/job/cancel", headers={"Origin": "http://127.0.0.1:5174"}).status_code == 204   # the dev page
    assert rig.post("/api/job/cancel", headers={"Origin": "http://127.0.0.1:3000"}).status_code == 403


def test_network_paths_are_refused(rig):
    unc = "\\\\server\\share"
    assert rig.get("/api/browse", query_string={"path": unc}).status_code == 400
    assert rig.post("/api/restore", {"items": [{"id": "x", "dest": "y"}], "target": unc}).status_code == 400
    body = {**rig.get("/api/settings").json, "destinations": [unc]}
    assert rig.post("/api/settings", body).status_code == 400


def test_wrong_passwords_are_throttled(rig, monkeypatch):
    monkeypatch.setattr(state, "PASSWORD", "right-password")
    codes = [rig.post("/api/auth/login", {"password": "nope"}).status_code for _ in range(6)]
    assert codes[:5] == [401] * 5 and codes[5] == 429
    state.FAILS.clear()
    assert rig.post("/api/auth/login", {"password": 12345}).status_code == 401      # not a string
    assert rig.post("/api/auth/login", {"password": "right-password"}).status_code == 200
    assert rig.get("/api/job").status_code == 200
    monkeypatch.setattr(state, "TOKENS", set())
    assert rig.get("/api/job").status_code == 401


# ---------------------------------------------------------------- self-update

def test_update_versions_and_trust():
    import updater
    assert updater.parse("v1.10.0") > updater.parse("1.9.9") and updater.parse("1.2") == (1, 2, 0)
    assert updater.trusted("https://github.com/x/y/releases/download/v1/a.exe")
    assert updater.trusted("https://objects.githubusercontent.com/a")
    assert not updater.trusted("http://github.com/a") and not updater.trusted("https://evil.example/github.com")
    assert not updater.trusted("https://github.com.evil.example/a")


def test_update_status_and_install_guard(rig, monkeypatch):
    import updater
    monkeypatch.setattr(updater, "current_version", lambda: "1.1.0")
    release = {"version": "1.2.0", "page": updater.PAGE, "notes": "n", "url": "https://github.com/a/b/releases/download/v1.2.0/AlaEhBackup-Setup.exe", "size": 1, "sha256": ""}
    monkeypatch.setattr(updater, "fetch_latest", lambda: release)
    st = rig.get("/api/update?force=1").json
    assert st["available"] and st["latest"] == "1.2.0" and st["current"] == "1.1.0" and not st["can_install"]
    assert rig.post("/api/update/install").status_code == 400          # only the installed exe may self-update
    release["version"] = "1.1.0"
    assert not rig.get("/api/update?force=1").json["available"]
    monkeypatch.setattr(updater, "fetch_latest", lambda: (_ for _ in ()).throw(OSError("offline")))
    st = rig.get("/api/update?force=1").json
    assert not st["available"] and "Could not check" in st["error"]      # offline never breaks the app
    body = {**rig.get("/api/settings").json, "update_check": False}
    assert rig.post("/api/settings", body).json["update_check"] is False
    assert rig.get("/api/update?force=1").json["enabled"] is False


def test_update_download_checks_integrity(tmp_path, monkeypatch):
    import hashlib, io, updater

    class Resp(io.BytesIO):
        def __init__(self, data, url): super().__init__(data); self._u = url
        def geturl(self): return self._u
        def __enter__(self): return self
        def __exit__(self, *a): return False

    monkeypatch.setattr(updater.tempfile, "gettempdir", lambda: str(tmp_path))      # never touch the real temp folder
    data = b"installer-bytes"
    ok = {"url": "https://github.com/a/b/releases/download/v1/AlaEhBackup-Setup.exe", "size": len(data), "sha256": hashlib.sha256(data).hexdigest()}
    path = updater.download(ok, opener=lambda req, timeout: Resp(data, ok["url"]))
    assert path.read_bytes() == data
    for bad in ({**ok, "sha256": "0" * 64}, {**ok, "size": 3}, {**ok, "sha256": ""}, {**ok, "size": 0}):
        with pytest.raises(RuntimeError):
            updater.download(bad, opener=lambda req, timeout: Resp(data, ok["url"]))
    with pytest.raises(RuntimeError):                                    # redirected off GitHub
        updater.download(ok, opener=lambda req, timeout: Resp(data, "https://evil.example/x"))


def test_update_installer_kills_leftover_wrapper_first(monkeypatch):
    import updater
    seen = {}
    monkeypatch.setattr(updater.subprocess, "Popen", lambda cmd, **kw: seen.update(cmd=cmd))
    updater.run_installer(r"C:	mp\AlaEhBackup-Setup.exe")
    cmd = seen["cmd"]
    assert "taskkill /F /IM" in cmd and cmd.index("taskkill") < cmd.index("AlaEhBackup-Setup.exe")
    assert " /T " not in cmd          # /T would kill the helper too: it is a child of the app
    assert "/SILENT" in cmd


def test_update_helper_never_shows_a_console_window(monkeypatch):
    """A detached helper has no console, so ping and taskkill each opened a visible window during an update."""
    import os, subprocess, updater
    seen = {}
    monkeypatch.setattr(updater.subprocess, "Popen", lambda cmd, **kw: seen.update(kw))
    updater.run_installer(r"C:	mp\AlaEhBackup-Setup.exe")
    assert seen.get("stdin") is subprocess.DEVNULL and seen.get("stdout") is subprocess.DEVNULL
    if os.name == "nt":
        flags = seen["creationflags"]
        assert flags & subprocess.CREATE_NO_WINDOW
        assert not flags & subprocess.DETACHED_PROCESS
        si = seen["startupinfo"]
        assert si.dwFlags & subprocess.STARTF_USESHOWWINDOW and si.wShowWindow == 0
    else:
        assert updater.hidden() == {}


def test_update_picks_highest_version_not_latest_published():
    import io, json, updater

    def rel(tag, **kw):
        base = {"tag_name": tag, "draft": False, "prerelease": False, "html_url": f"https://github.com/alaeh-hub/backup-web/releases/tag/{tag}", "body": "",
                "assets": [{"name": updater.ASSET, "size": 5, "browser_download_url": f"https://github.com/x/y/releases/download/{tag}/{updater.ASSET}"}]}
        return {**base, **kw}

    # newest-published first (as GitHub lists them), but 1.2.4 is the highest installable version
    releases = [rel("v1.2.3"), rel("v9.9.9", draft=True), rel("v8.0.0", prerelease=True), rel("v7.0.0", assets=[]), rel("v1.2.10"), rel("v1.2.4")]
    opener = lambda req, timeout: io.BytesIO(json.dumps(releases).encode())
    assert updater.fetch_latest(opener)["version"] == "1.2.10"            # numeric compare: 10 > 4 > 3
    assert updater.fetch_latest(lambda r, timeout: io.BytesIO(json.dumps(releases[:1] + releases[-1:]).encode()))["version"] == "1.2.4"
    with pytest.raises(RuntimeError):
        updater.fetch_latest(lambda r, timeout: io.BytesIO(b"[]"))


def test_current_version_ignores_stale_stamp_when_running_from_source(monkeypatch):
    import sys, updater
    from pathlib import Path
    stamp = Path(updater.__file__).parent / "_version.py"
    existed = stamp.exists()
    old = stamp.read_text() if existed else None
    stamp.write_text('VERSION = "0.0.1-stale"\n')
    try:
        monkeypatch.delattr(sys, "frozen", raising=False)
        assert updater.current_version() != "0.0.1-stale"
    finally:
        stamp.write_text(old) if existed else stamp.unlink()


def test_status_reports_version_for_the_desktop_launcher(rig):
    import updater
    assert rig.get("/api/auth/status").json["version"] == updater.current_version()


# ---------------------------------------------------------------- audit fixes

def test_vercel_api_is_closed_without_a_password(rig, monkeypatch):
    monkeypatch.setattr(state, "ON_VERCEL", True)
    r = rig.get("/api/stats")
    assert r.status_code == 403 and "download page" in r.json["error"]
    assert rig.post("/api/settings", {}).status_code == 403
    assert rig.get("/api/auth/status").status_code == 403            # nothing under /api answers there


def test_same_size_same_date_edit_is_caught_by_the_content_check(rig, monkeypatch):
    p = rig.write("a.txt", "aaaa")
    scan.scan_job()
    rig.choose_all()
    backup_service.backup_job()
    st = os.stat(p)
    p.write_text("bbbb")
    os.utime(p, (st.st_atime, st.st_mtime))                          # a different file with the same size and date
    scan.scan_job()
    assert "Everything is already backed up" in backup_service.backup_job()  # default: size and date only (fast)
    assert rig.drive_copy("a.txt").read_text() == "aaaa"
    monkeypatch.setitem(state.SETTINGS, "deep_check", True)
    backup_service.backup_job()
    assert rig.drive_copy("a.txt").read_text() == "bbbb"
    assert "Everything is already backed up" in backup_service.backup_job()  # and then it is current again


def test_a_file_that_changes_while_it_is_copied_is_refused(rig, tmp_path):
    import hashlib
    p = rig.write("a.txt", "hello")
    scan.scan_job()
    f = next(iter(state.INDEX.values()))
    part = tmp_path / "out.part"
    assert backup_service.copy_hashed(f, part, False) == hashlib.sha256(b"hello").hexdigest()   # hash of the bytes copied
    assert part.read_bytes() == b"hello"
    p.write_text("hello world")                                      # edited after it was measured
    with pytest.raises(RuntimeError, match="changed while"):
        backup_service.copy_hashed(f, part, False)


def test_overlapping_scan_roots_keep_the_backup_reachable(rig, monkeypatch):
    rig.write("Docs/a.txt", "x")
    monkeypatch.setitem(state.SETTINGS, "sources", [str(rig.src), str(rig.src / "Docs")])
    scan.scan_job()
    assert len(state.INDEX) == 1                                    # one file, not two records
    rig.choose_all()
    backup_service.backup_job()
    f = next(iter(state.INDEX.values()))
    where = (f["label"], f["rel"])
    monkeypatch.setitem(state.SETTINGS, "sources", [str(rig.src / "Docs"), str(rig.src)])     # roots reordered
    scan.scan_job()
    f = next(iter(state.INDEX.values()))
    assert (f["label"], f["rel"]) == where                           # still filed where its copy is
    path, _ = filesystem.find_backup(str(rig.dest), f)
    assert path and path.exists() and queries.status(f, [str(rig.dest)]) == "backed_up"


def test_a_source_inside_the_backup_drive_is_refused(rig):
    base = rig.get("/api/settings").json
    for src in (rig.dest, rig.dest / "stuff"):
        r = rig.post("/api/settings", {**base, "sources": [str(src)], "destinations": [str(rig.dest)]})
        assert r.status_code == 400 and "outside" in r.json["error"]
    ok = rig.post("/api/settings", {**base, "sources": [str(rig.root)], "destinations": [str(rig.dest)]})
    assert ok.status_code == 200                                     # the drive inside a scanned folder is fine: it is skipped


def test_restore_only_lists_files_that_are_on_the_chosen_drive(rig, monkeypatch):
    rig.write("a.txt", "x")
    scan.scan_job()
    rig.choose_all()
    backup_service.backup_job()                                              # backed up to dest only
    other = rig.root / "other-drive"
    other.mkdir()
    monkeypatch.setitem(state.SETTINGS, "destinations", [str(rig.dest), str(other)])
    here = rig.get("/api/files", query_string={"status": "has_backup", "dest": str(rig.dest)}).json
    there = rig.get("/api/files", query_string={"status": "has_backup", "dest": str(other)}).json
    assert here["total"] == 1 and there["total"] == 0
    assert rig.get("/api/files?status=has_backup").json["total"] == 1


def test_organize_does_not_reread_its_own_output(rig, monkeypatch, tmp_path):
    target = tmp_path / "organized"
    (target / "Documents" / "2026").mkdir(parents=True)
    (target / "Documents" / "2026" / "x.pdf").write_text("x")
    monkeypatch.setattr(organize, "organize_roots", lambda scope: [str(target)])     # the target is itself a scanned folder
    for _ in range(2):
        assert "0 copied" in organize.organize_job("personal", str(target))
    assert sorted(p.name for p in (target / "Documents" / "2026").iterdir()) == ["x.pdf"]


# ---------------------------------------------------------------- hardening (auth, webhook, updater)

def test_sign_ins_expire_and_are_capped(rig, monkeypatch):
    import time
    from alaeh_backup.api import auth
    monkeypatch.setattr(state, "PASSWORD", "pw")
    monkeypatch.setattr(state, "TOKENS", set())
    monkeypatch.setattr(state, "TOKEN_AGE", {})
    r = rig.post("/api/auth/login", {"password": "pw"})
    assert r.status_code == 200 and "Max-Age" in r.headers["Set-Cookie"]
    tok = next(iter(state.TOKENS))
    assert auth.valid_token(tok)
    state.TOKEN_AGE[tok] = time.time() - auth.TOKEN_TTL - 1
    assert not auth.valid_token(tok) and tok not in state.TOKENS
    for _ in range(auth.MAX_TOKENS + 10):
        auth.issue_token()
    assert len(state.TOKENS) == auth.MAX_TOKENS == len(state.TOKEN_AGE)


def test_old_failed_attempts_are_forgotten(rig):
    import time
    from alaeh_backup.api import auth
    state.FAILS["1.2.3.4"] = [time.time() - 500]
    state.FAILS["5.6.7.8"] = [time.time()]
    auth.purge()
    assert list(state.FAILS) == ["5.6.7.8"]


def test_webhook_addresses_are_checked(rig):
    from alaeh_backup.services.settings import check_webhook
    for ok in ("https://hooks.example.com/x", "http://localhost:8123/h", "http://192.168.1.5/h", "http://127.0.0.1/h"):
        check_webhook(ok)
    for bad in ("http://hooks.example.com/x", "http://169.254.169.254/latest", "ftp://x.example/h", "https:///nohost", "http://8.8.8.8/h"):
        with pytest.raises(ValueError):
            check_webhook(bad)
    body = {**rig.get("/api/settings").json, "webhook": "http://169.254.169.254/x"}
    assert rig.post("/api/settings", body).status_code == 400


def test_updater_refuses_unsafe_names(tmp_path):
    import updater
    with pytest.raises(RuntimeError):
        updater.run_installer(tmp_path / 'a" & calc & ".exe')
    with pytest.raises(RuntimeError):
        updater.run_installer(tmp_path / "Setup.exe", exe='x" & calc & ".exe')


def test_updater_rejects_bad_downloads(monkeypatch):
    import io, hashlib, updater

    class Resp(io.BytesIO):
        def __init__(self, data, url):
            super().__init__(data)
            self.url = url
        def geturl(self):
            return self.url
        def __enter__(self):
            return self
        def __exit__(self, *a):
            return False

    data = b"installer"
    good = {"url": "https://github.com/a/b/releases/download/v1/AlaEhBackup-Setup.exe", "size": len(data), "sha256": hashlib.sha256(data).hexdigest()}
    assert updater.download(good, opener=lambda req, timeout: Resp(data, good["url"])).read_bytes() == data
    with pytest.raises(RuntimeError, match="untrusted"):
        updater.download(good, opener=lambda req, timeout: Resp(data, "https://evil.example/x"))
    with pytest.raises(RuntimeError, match="incomplete"):
        updater.download({**good, "size": 99}, opener=lambda req, timeout: Resp(data, good["url"]))
    with pytest.raises(RuntimeError, match="integrity"):
        updater.download({**good, "sha256": "0" * 64}, opener=lambda req, timeout: Resp(data, good["url"]))
    with pytest.raises(RuntimeError, match="checksum"):
        updater.download({**good, "sha256": ""}, opener=lambda req, timeout: Resp(data, good["url"]))
