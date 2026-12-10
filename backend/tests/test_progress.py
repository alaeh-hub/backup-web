"""The progress a running job reports to the app: percent, files, the current file, the steps, and the time left."""


from alaeh_backup import state
from alaeh_backup.services import backup as backup_service, jobs, scan
def test_time_left_waits_for_enough_to_go_on():
    assert jobs.time_left(0, 100, 10, 5) is None          # nothing done yet
    assert jobs.time_left(10, 100, 1, 5) is None          # too early to tell
    assert jobs.time_left(10, 0, 10, 5) is None           # no total known
    assert jobs.time_left(100, 100, 10, 5) == 0


def test_time_left_blends_recent_speed_with_the_average():
    # 50 of 100 in 10 s is 5 a second on average; the recent speed is 15, so the blend is 10: 50 left take 5 s
    assert jobs.time_left(50, 100, 10, 15) == 5
    assert jobs.time_left(50, 100, 10, 0) == 10           # no recent speed yet: the average alone


def test_a_new_phase_starts_its_progress_from_zero(rig):
    jobs.job_phase("Copying", total=10, unit="bytes", files_total=3, step=2, steps=2)
    jobs.job_progress(4, current="a.txt", files_done=1)
    j = state.JOB
    assert (j["phase"], j["unit"], j["done"], j["total"], j["files_done"], j["files_total"]) == ("Copying", "bytes", 4, 10, 1, 3)
    assert (j["current"], j["step"], j["steps"]) == ("a.txt", 2, 2)
    jobs.job_phase("Checking copies", total=5)
    assert (j["done"], j["files_done"], j["current"], j["eta"], j["step"]) == (0, 0, "", None, 2)


def test_a_backup_reports_files_bytes_and_a_summary(rig):
    rig.write("a.txt", "aaaa")
    rig.write("b.txt", "bb")
    scan.scan_job()
    rig.choose_all()
    backup_service.backup_job()
    j = state.JOB
    assert j["phase"] == "Copying" and j["unit"] == "bytes"
    assert j["files_done"] == j["files_total"] == 2
    assert j["done"] == j["total"] == 6
    assert j["summary"]["copied"] == 2 and j["summary"]["failed"] == 0 and j["summary"]["bytes"] == 6


def test_a_backup_that_scans_first_is_two_steps(rig):
    rig.write("a.txt")
    scan.scan_job()
    rig.choose_all()
    backup_service.backup_job(scan_first=True)
    assert (state.JOB["step"], state.JOB["steps"]) == (2, 2)


def test_nothing_to_copy_still_gives_a_summary(rig):
    rig.write("a.txt")
    scan.scan_job()
    rig.choose_all()
    backup_service.backup_job()
    backup_service.backup_job()
    assert state.JOB["summary"]["copied"] == 0


def test_a_big_file_shows_progress_while_it_is_copied(rig):
    rig.write("big.bin", "x" * (3 << 20))                    # three 1 MB reads to hash, three to copy
    scan.scan_job()
    rig.choose_all()
    seen = []
    real = jobs.job_progress
    jobs.job_progress = lambda done, **kw: (seen.append(done), real(done, **kw))
    try:
        backup_service.backup_job()
    finally:
        jobs.job_progress = real
    size = 3 << 20
    inside = [d for d in seen if 0 < d < size]
    assert len(inside) >= 4, seen                          # it moved during the file, not only at its end
    assert inside == sorted(inside) and seen[-1] == size
    assert state._FEED.fn is None                         # nothing is left listening after the backup


def test_the_job_endpoint_includes_the_progress_fields(rig):
    j = rig.get("/api/job").get_json()
    for k in ("phase", "unit", "files_done", "files_total", "current", "eta", "step", "steps", "summary"):
        assert k in j


def test_the_title_bar_is_black_in_dark_mode_and_off_white_in_light():
    import titlebar
    assert titlebar.colorref("#102030") == 0x302010
    dark = dict(titlebar.attributes("dark"))
    assert dark[titlebar.DWMWA_CAPTION_COLOR] == 0 and dark[titlebar.DWMWA_USE_IMMERSIVE_DARK_MODE] == 1
    light = dict(titlebar.attributes("light"))
    assert light[titlebar.DWMWA_USE_IMMERSIVE_DARK_MODE] == 0 and light[titlebar.DWMWA_CAPTION_COLOR] == titlebar.colorref("#fbfaf5")
    assert titlebar.attributes("anything") == titlebar.attributes("dark")
    assert titlebar.apply(None, "dark") is False


def test_a_small_scan_moves_the_bar_before_it_ends(rig, monkeypatch):
    """A scan reported its count only every 2000 files, so a scan of 190 files showed 0% until it was over."""
    for i in range(40):
        rig.write(f"f{i}.txt")
    monkeypatch.setattr(scan, "SCAN_TICK", 0)
    state.META["last_scan_count"] = 40
    seen = []
    real = jobs.job_progress
    monkeypatch.setattr(jobs, "job_progress", lambda done, **kw: (seen.append((done, kw.get("total"))), real(done, **kw)))
    scan.scan_job()
    during = [d for d, t in seen if t == 40 and 0 < d < 40]
    assert during, seen                                     # it moved while scanning, not only at the end
    assert during == sorted(during)
