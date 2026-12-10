"""Bugs found in a full pass over the app's screens, each with the case that showed it."""
import os

import agent as agent_mod


from alaeh_backup import state
from alaeh_backup.services import backup as backup_service, jobs, rules, scan
def test_a_first_scan_does_not_claim_to_be_almost_done(rig, monkeypatch):
    """With no last scan to compare with, the total was set to the count found so far: the bar said 99%, "almost done",
    for the whole first scan."""
    for i in range(40):
        rig.write(f"f{i}.txt")
    monkeypatch.setattr(scan, "SCAN_TICK", 0)
    state.META.pop("last_scan_count", None)
    state.INDEX.clear()
    seen = []
    real = jobs.job_progress
    monkeypatch.setattr(jobs, "job_progress", lambda done, **kw: (seen.append((done, kw.get("total"))), real(done, **kw)))
    scan.scan_job()
    assert seen and all(t == 0 for d, t in seen if d)      # no total: the bar sweeps and the count is shown


def test_a_scan_that_outgrows_the_last_one_keeps_room_ahead():
    assert scan.scan_total(100, 50) == 100
    assert scan.scan_total(100, 100) > 100                # found as many as last time: not "100%" while still going
    assert scan.scan_total(100, 500) > 500
    assert scan.scan_total(0, 500) == 0


def test_the_same_folder_typed_twice_is_kept_once(rig):
    a = str(rig.src)
    body = rig.get("/api/settings").json
    body["sources"] = [a, a.upper(), a.replace("\\", "/") + "/", a]
    body["whole_pc"] = False
    saved = rig.post("/api/settings", body).get_json()
    assert saved["sources"] == [os.path.normpath(a)] if os.name == "nt" else len(saved["sources"]) <= 2


def test_new_files_search_finds_a_file_inside_a_folder_shown_as_one_item(rig):
    """The list shows a new folder as one item; searching only the listed items said "Nothing matches" for a file in it."""
    rig.write("Reports/2026/q1.txt")
    rig.write("Reports/2026/q2-report.txt")
    rig.write("other.txt")
    scan.scan_job()
    whole = rig.get("/api/review").get_json()
    assert not any("q2-report" in i["path"] for i in whole["items"])    # hidden inside the folder item
    found = rig.get("/api/review?q=q2-report").get_json()
    assert [os.path.basename(i["path"]) for i in found["items"]] == ["q2-report.txt"]
    assert found["files"] == 1


def test_selected_search_is_on_the_server_too(rig):
    rig.write("a/budget.xlsx")
    rig.write("a/notes.txt")
    scan.scan_job()
    rig.choose_all()
    got = rig.get("/api/selected?q=budget").get_json()
    assert got["files"] == 1 and got["items"][0]["path"].endswith("budget.xlsx")


def test_a_backup_never_counts_past_its_total_when_a_file_grew(rig, monkeypatch):
    f = rig.write("grow.log", "x" * 100)
    scan.scan_job()
    rig.choose_all()
    f.write_text("x" * 5000)                               # it grew after the scan
    seen = []
    real = jobs.job_progress
    monkeypatch.setattr(jobs, "job_progress", lambda done, **kw: (seen.append((done, state.JOB["total"])), real(done, **kw)))
    backup_service.backup_job()
    assert all(d <= t for d, t in seen if t), seen


def test_removing_a_shared_folder_keeps_the_others_labels(tmp_path):
    """Labels were rebuilt from scratch, so removing the first "Documents" turned "Documents_2" into "Documents": the other
    PC, which chose folders by label, then read a different folder."""
    one, two = tmp_path / "c" / "Documents", tmp_path / "d" / "Documents"
    one.mkdir(parents=True)
    two.mkdir(parents=True)
    ag = agent_mod.Agent(lambda: tmp_path / "data" / "agent", lambda: "PC", lambda: "id", rules.compile_rules)
    first = {r["path"]: r["label"] for r in ag.set_roots([str(one), str(two)])}
    assert first[str(two)] == "Documents_2"
    after = ag.set_roots([str(two)])
    assert after == [{"label": "Documents_2", "path": str(two)}]
    again = {r["path"]: r["label"] for r in ag.set_roots([str(two), str(one)])}
    assert again[str(two)] == "Documents_2" and again[str(one)] == "Documents"
