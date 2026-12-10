"""New files and chosen files are grouped per PC: this PC first, then every paired PC on its own."""
import os


from alaeh_backup import state
from alaeh_backup.services import filesystem, network, persistence, queries, scan
PEER = {"id": "abcdef123456", "name": "Sales"}


def add_remote(monkeypatch, files):
    """Files of a paired PC, as a scan of its shared folder 'docs' would have put them in the list."""
    network.PEERS.add(dict(PEER))
    monkeypatch.setitem(state.SETTINGS, "remote_sources", [{"pc": PEER["id"], "root": "docs"}])
    key = filesystem.remote_key(PEER, "docs")
    with state.LOCK:
        for rel, size in files:
            p = os.path.join(key, rel)
            i = filesystem.fid_of(p)
            state.INDEX[i] = {"id": i, "path": p, "src": key, "label": "docs", "rel": rel, "size": size, "mtime": 1.0,
                               "selected": 0, "reviewed": False, "backed": {},
                               "remote": {"pc": PEER["id"], "root": "docs", "rel": rel.replace(os.sep, "/"), "name": "Sales"}}
        persistence.mark()


def test_new_files_are_grouped_per_pc_this_pc_first(rig, monkeypatch):
    rig.write("a.txt", "aaaa")
    scan.scan_job()
    add_remote(monkeypatch, [("report.docx", 50), ("sheet.xlsx", 70)])
    d = rig.get("/api/review").get_json()
    assert [g["key"] for g in d["pcs"]] == ["this", PEER["id"]]
    this, sales = d["pcs"]
    assert this["this"] and this["name"] == state.PC["name"] and this["files"] == 1
    assert sales["name"] == "Sales" and not sales["this"] and (sales["files"], sales["bytes"]) == (2, 120)
    assert {i["pc"] for i in d["items"]} == {"this", PEER["id"]}
    assert d["files"] == 3


def test_one_pc_can_be_asked_for_on_its_own(rig, monkeypatch):
    rig.write("a.txt")
    scan.scan_job()
    add_remote(monkeypatch, [("report.docx", 50)])
    d = rig.get("/api/review?pc=" + PEER["id"]).get_json()
    assert [g["key"] for g in d["pcs"]] == [PEER["id"]] and all(i["pc"] == PEER["id"] for i in d["items"])
    d = rig.get("/api/review?pc=this").get_json()
    assert [g["key"] for g in d["pcs"]] == ["this"]


def test_back_up_all_can_be_limited_to_one_pc(rig, monkeypatch):
    rig.write("a.txt")
    scan.scan_job()
    add_remote(monkeypatch, [("report.docx", 50), ("sheet.xlsx", 70)])
    r = rig.post("/api/files/select", {"selected": True, "filter": {"status": "review", "pc": PEER["id"]}})
    assert r.get_json()["changed"] == 2
    left = rig.get("/api/review").get_json()
    assert [g["key"] for g in left["pcs"]] == ["this"]                 # only this PC still has new files
    chosen = rig.get("/api/selected").get_json()
    assert [g["key"] for g in chosen["pcs"]] == [PEER["id"]]


def test_a_big_pc_does_not_push_another_pc_off_the_list(rig, monkeypatch):
    rig.write("small.txt", "x")
    scan.scan_job()
    monkeypatch.setattr(queries, "GROUP_LIMIT", 3)
    add_remote(monkeypatch, [(f"big{i}.bin", 1000 + i) for i in range(10)])
    d = rig.get("/api/review").get_json()
    assert sum(1 for i in d["items"] if i["pc"] == "this") == 1       # still listed, though every file of Sales is bigger
    assert sum(1 for i in d["items"] if i["pc"] == PEER["id"]) == 3
    assert next(g for g in d["pcs"] if g["key"] == PEER["id"])["count"] == 10


def test_a_pc_that_went_away_says_so_without_a_rescan(rig, monkeypatch):
    rig.write("a.txt")
    scan.scan_job()
    add_remote(monkeypatch, [("report.docx", 50)])
    rig.get("/api/review")                                              # cached now
    network.set_peer_state(PEER["id"], "offline")
    sales = next(g for g in rig.get("/api/review").get_json()["pcs"] if g["key"] == PEER["id"])
    assert sales["state"] == "offline" and sales["text"]


def test_suggestions_say_which_pc_they_are_on(rig):
    rig.write("Documents/budget.xlsx", "x" * 100)
    scan.scan_job()
    assert all(i["pc"] == "this" for i in rig.get("/api/suggested").get_json()["items"])
