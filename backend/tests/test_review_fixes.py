"""Regression tests for a code review: links into secrets, updates during jobs, verify with an unplugged drive,
restore points in the same second, a big ZIP preview, Cancel during one large file, and a shared app server."""
import io
import os
import struct
import threading
import zipfile

import pytest

import app as backup
import preview
from test_wireless import pr  # noqa: F401  (fixture)


def link(target, where, dir_=True):
    try:
        os.symlink(target, where, target_is_directory=dir_)
    except (OSError, NotImplementedError):
        pytest.skip("this account cannot create symbolic links")


# ---------------------------------------------------------------- 1. links to secrets inside the shared folder

def test_a_link_to_a_secrets_folder_inside_the_share_is_neither_listed_nor_readable(pr):
    (pr.docs / ".aws").mkdir()
    (pr.docs / ".aws" / "credentials").write_text("secret")
    pr.write("ok.txt", "fine")
    link(pr.docs / ".aws", pr.docs / "innocent")
    link(pr.docs / ".aws" / "credentials", pr.docs / "creds.txt", dir_=False)
    assert pr.b.resolve("docs", "ok.txt")
    assert pr.b.resolve("docs", "innocent/credentials") is None
    assert pr.b.resolve("docs", "creds.txt") is None
    names = {e["name"] for e in pr.client().list("docs", "")}
    assert "ok.txt" in names and "innocent" not in names and "creds.txt" not in names


# ---------------------------------------------------------------- 2. update vs running job

def test_an_update_is_refused_while_a_job_runs_and_blocks_new_jobs(rig, monkeypatch):
    monkeypatch.setitem(backup.JOB, "state", "running")
    assert rig.post("/api/update/install").status_code == 409
    monkeypatch.setitem(backup.JOB, "state", "idle")
    backup.INSTALLING.set()
    try:
        assert backup.start_job("scan", lambda: "x") is False
        assert rig.post("/api/scan").status_code == 409
    finally:
        backup.INSTALLING.clear()


def test_a_failed_update_check_lets_jobs_start_again(rig, monkeypatch):
    monkeypatch.setattr(backup, "update_status", lambda force=False: {"can_install": False, "available": False})
    assert rig.post("/api/update/install").status_code == 400
    assert not backup.INSTALLING.is_set()


# ---------------------------------------------------------------- 3. verify with an unplugged drive

def test_verify_leaves_the_records_of_an_unplugged_drive_alone(rig, monkeypatch):
    rig.write("Docs/a.txt", "hello")
    backup.scan_job()
    rig.choose_all()
    backup.backup_job()
    fid = rig.ids()["a.txt"]
    gone = str(rig.dest / "unplugged")
    monkeypatch.setitem(backup.SETTINGS, "destinations", [str(rig.dest), gone])
    backup.INDEX[fid]["backed"][gone] = dict(backup.INDEX[fid]["backed"][str(rig.dest)])
    backup.verify_job()
    assert gone in backup.INDEX[fid]["backed"]                      # not treated as a missing copy
    assert backup.META["last_verify"]["bad"] == 0
    monkeypatch.setitem(backup.SETTINGS, "destinations", [gone])
    with pytest.raises(RuntimeError, match="No backup drive"):
        backup.verify_job()
    assert gone in backup.INDEX[fid]["backed"]


# ---------------------------------------------------------------- 5. restore points in the same second

def test_two_restore_points_with_the_same_timestamp_do_not_overwrite_each_other(rig):
    f = {"rel": "a.txt", "label": "Docs", "id": "x"}
    dest = str(rig.dest)
    tgt = backup.target_of(dest, f, False, create=True)
    tgt.parent.mkdir(parents=True, exist_ok=True)
    stamp = 1_700_000_000
    for text in ("one", "two"):
        tgt.write_text(text)
        os.utime(tgt, (stamp, stamp))                                # identical modification time
        backup.archive_version(dest, f, tgt, 5)
    kept = sorted(p.read_text() for p in backup.vdir(dest, f).iterdir())
    assert kept == ["one", "two"]


# ---------------------------------------------------------------- 7. huge ZIP preview

def _zip_with_directory(entries, size=None):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("a.txt", "x")
    data = bytearray(buf.getvalue())
    k = data.rfind(b"PK\x05\x06")
    struct.pack_into("<HH", data, k + 8, entries, entries)
    if size is not None:
        struct.pack_into("<I", data, k + 12, size)
    return io.BytesIO(bytes(data))


def test_a_zip_that_lists_too_many_files_is_not_opened():
    with pytest.raises(ValueError, match="too many files"):
        preview.zip_preview(_zip_with_directory(60000, size=preview.MAX_ZIP_DIRECTORY + 1))
    with pytest.raises(ValueError, match="too many files"):
        preview.zip_preview(_zip_with_directory(60000))
    with pytest.raises(ValueError, match="too many files"):
        preview.zip_preview(_zip_with_directory(0xFFFF))             # ZIP64 marker without a readable ZIP64 record


def test_a_normal_zip_still_previews():
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("a.txt", "x")
        z.writestr("b/c.txt", "yy")
    out = preview.zip_preview(buf)
    assert out["total"] == 2 and {e["name"] for e in out["entries"]} == {"a.txt", "b/c.txt"}


# ---------------------------------------------------------------- 8. Cancel during one large file

def test_cancel_stops_in_the_middle_of_a_large_file(rig, monkeypatch):
    p = rig.write("Docs/big.bin", "x")
    backup.scan_job()
    rig.choose_all()
    f = next(iter(backup.INDEX.values()))
    p.write_bytes(b"x" * (3 << 20))
    st = backup.src_stat(f)
    f["size"], f["mtime"] = st.st_size, st.st_mtime
    monkeypatch.setitem(backup.JOB, "state", "running")
    backup.CANCEL.set()
    try:
        with pytest.raises(backup.Cancelled):
            backup.copy_hashed(f, rig.dest / "big.part", False)
        with pytest.raises(backup.Cancelled):
            backup.hash_file(str(p), cancellable=True)
    finally:
        backup.CANCEL.clear()
    monkeypatch.setitem(backup.JOB, "state", "idle")
    backup.CANCEL.set()                                              # a stale flag outside a job must not break a copy
    try:
        assert backup.hash_file(str(p), cancellable=True)
    finally:
        backup.CANCEL.clear()


def test_cancel_in_a_big_folder_is_noticed_during_the_scan(rig, monkeypatch):
    for i in range(1200):
        rig.write(f"Docs/f{i}.txt")
    seen = {"n": 0}
    real = backup.check_cancel

    def stop_late():
        seen["n"] += 1
        if seen["n"] > 2:
            raise backup.Cancelled()
        real()
    monkeypatch.setattr(backup, "check_cancel", stop_late)
    with pytest.raises(backup.Cancelled):
        backup.scan_job()


# ---------------------------------------------------------------- 6. a shared server stays up for the second window

def test_the_server_stays_while_a_second_window_pings_it(rig):
    backup.WINDOW_PINGS.clear()
    assert not backup.other_windows_open()
    assert rig.get("/api/auth/status?window=abc").status_code == 200
    assert backup.other_windows_open()
    backup.WINDOW_PINGS["abc"] -= 60                                 # it stopped pinging: it was closed
    assert not backup.other_windows_open()
    backup.WINDOW_PINGS.clear()


# ---------------------------------------------------------------- quick picks (Settings > Folders to scan)

def test_quick_picks_list_places_used_folders_and_files(rig, monkeypatch):
    rig.write("Docs/report.docx", "a" * 3000)
    rig.write("Docs/notes.txt", "b" * 3000)
    backup.scan_job()
    monkeypatch.setitem(backup.SETTINGS, "sources", [str(rig.src)])
    monkeypatch.setitem(backup.SETTINGS, "whole_pc", False)
    r = rig.get("/api/quick-picks")
    assert r.status_code == 200
    out = r.json
    assert set(out) == {"suggest", "used_folders", "used_files"}
    assert any(x["path"].endswith("Docs") and x["files"] == 2 for x in out["used_folders"])
    assert {x["name"] for x in out["used_files"]} == {"report.docx", "notes.txt"}
    assert all(os.path.isdir(x["path"]) for x in out["suggest"])
    fid = out["used_files"][0]["id"]
    assert rig.post("/api/files/select", {"ids": [fid], "selected": True}).json["changed"] == 1
    assert next(x for x in rig.get("/api/quick-picks").json["used_files"] if x["id"] == fid)["selected"] == 1


def test_quick_picks_work_before_any_scan(rig, monkeypatch):
    monkeypatch.setattr(backup, "INDEX", {})
    r = rig.get("/api/quick-picks")
    assert r.status_code == 200 and r.json["used_files"] == [] and r.json["used_folders"] == []
