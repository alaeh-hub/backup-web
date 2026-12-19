import { useEffect, useState } from "react";
import { ask } from "./Dialog";
import { api, fmt, useStored, FileRow, Settings } from "./api";
import { Cluster, Group, Row, Switch } from "./Panel";
import { PathPicker } from "./PathList";
import { PreviewButton } from "./Preview";
import { SearchBox } from "./SearchBox";
import { Select } from "./Select";
import { FileIcon, Skeleton } from "./ui";

interface Version {
  dest: string;
  version: string;
  size: number;
  at: string;
}

export function Restore({ onJob, tick = 0 }: { onJob: () => void; tick?: number }) {
  const [dests, setDests] = useState<string[]>([]);
  const [dest0, setDest] = useStored("restore.dest", "");
  const dest = dests.includes(dest0) ? dest0 : (dests[0] ?? "");
  const [q, setQ] = useState("");
  const [rows, setRows] = useState<FileRow[]>([]);
  const [total, setTotal] = useState(0);
  const [more, setMore] = useState(false);
  const [pick, setPick] = useState<Set<string>>(new Set());
  const [target, setTarget] = useStored("restore.target", "");
  const [overwrite, setOverwrite] = useState(false);
  const [asOf, setAsOf] = useState("");
  const [err, setErr] = useState("");
  const [loading, setLoading] = useState(true);
  const [openV, setOpenV] = useState<string | null>(null);
  const [vers, setVers] = useState<Record<string, Version[] | "busy">>({});
  useEffect(() => {
    api<Settings>("/api/settings")
      .then((s) => {
        setDests(s.destinations);
        if (!s.destinations.length) setLoading(false);
      })
      .catch((e) => {
        setErr((e as Error).message);
        setLoading(false);
      });
  }, []);
  useEffect(() => {
    setPick(new Set());
    setOpenV(null);
  }, [dest]); // a file ticked for another drive may not be on this one
  const page = (offset: number) => api<{ rows: FileRow[]; total: number }>(`/api/files?status=has_backup&dest=${encodeURIComponent(dest)}&q=${encodeURIComponent(q)}&limit=200&offset=${offset}`);
  useEffect(() => {
    if (!dest) return;
    let stale = false;
    setLoading(true); // searching keeps the ticked files: they are restored even when not listed
    const t = setTimeout(async () => {
      try {
        const p = await page(0);
        if (!stale) {
          setRows(p.rows);
          setTotal(p.total);
          setErr("");
        }
      } catch (e) {
        if (!stale) setErr((e as Error).message);
      }
      if (!stale) setLoading(false);
    }, 250);
    return () => {
      stale = true;
      clearTimeout(t);
    };
  }, [q, dest, tick]);
  const showMore = async () => {
    setMore(true);
    try {
      const p = await page(rows.length);
      setRows((r) => [...r, ...p.rows.filter((x) => !r.some((y) => y.id === x.id))]);
      setTotal(p.total);
    } catch (e) {
      setErr((e as Error).message);
    }
    setMore(false);
  };
  const [keepsVersions, setKeeps] = useState(false);
  useEffect(() => {
    api<Settings>("/api/settings")
      .then((s) => setKeeps(s.keep_versions > 0))
      .catch(() => undefined);
  }, []);
  const flip = (id: string) =>
    setPick((s) => {
      const n = new Set(s);
      if (n.has(id)) n.delete(id);
      else n.add(id);
      return n;
    });
  const go = async (items: { id: string; dest: string; version?: string }[]) => {
    if (
      overwrite &&
      !items.some((i) => i.version) &&
      !(await ask(`Replace the files already on this PC${target ? ` in ${target}` : ""} with the backup copies? This cannot be undone.`, "Replace them"))
    )
      return;
    try {
      setErr("");
      await api("/api/restore", "POST", { items, target, overwrite, ...(asOf ? { as_of: asOf } : {}) });
      onJob();
    } catch (e) {
      setErr((e as Error).message);
    }
  };
  const showVersions = async (id: string) => {
    if (openV === id) return setOpenV(null);
    setOpenV(id);
    const key = dest + "|" + id; // a drive has its own list: never show another drive's versions
    if (vers[key] && vers[key] !== "busy") return;
    setVers((v) => ({ ...v, [key]: "busy" }));
    try {
      const r = await api<Version[]>(`/api/files/${id}/versions`);
      setVers((v) => ({ ...v, [key]: r.filter((x) => x.dest === dest) }));
    } catch (e) {
      setErr((e as Error).message);
      setVers((v) => ({ ...v, [key]: [] }));
    }
  };
  return (
    <Group hideTitle title="Restore files" lead="Pick the files, choose where to put them, then restore. Existing files are kept unless you turn on overwrite.">
      <Cluster title="Where from and where to">
        <Row title="Restore from drive" desc="Only files with a backup on this drive are listed.">
          <Select label="Restore from drive" value={dest} onChange={setDest} options={dests.map((d) => ({ value: d, label: d }))} />
        </Row>
        <Row wide title="Restore to folder" desc="Leave empty to put files back where they came from.">
          <PathPicker value={target} onChange={setTarget} />
        </Row>
        {keepsVersions && (
          <Row
            title="Restore as it was on"
            desc="Optional. Each picked file comes back as the copy that was current at the end of that day. An older copy is put next to the file, never over it. A file with no copy that old is reported as failed. Only changes backed up while Keep older versions was on can be found."
          >
            <input type="date" aria-label="Restore as it was on" value={asOf} max={new Date().toLocaleDateString("sv")} onChange={(e) => setAsOf(e.target.value)} />
            {asOf && (
              <button type="button" onClick={() => setAsOf("")}>
                Clear
              </button>
            )}
          </Row>
        )}
        <Row title="Overwrite files that already exist" desc="Off keeps the file that is on this PC now.">
          <Switch checked={overwrite} onChange={setOverwrite} label="Overwrite files that already exist" />
        </Row>
      </Cluster>
      <Cluster title="Choose files">
        <div className="toolbar">
          <SearchBox saveKey="restore" label="Search backed up files" placeholder="Search backed up files: name, folder, .pdf, >10mb" value={q} onChange={setQ} />
          <span className="sub">{total.toLocaleString()} files with a backup on this drive</span>
        </div>
        {!rows.length && !loading && !err && (
          <div className="blank">
            <b>{q.trim() ? `No backed up file matches “${q}”.` : "No backed up files found."}</b>
          </div>
        )}
        {loading && !rows.length && <Skeleton rows={4} label="Looking for backed up files" />}
        <ul className="rows">
          {rows.map((f) => (
            <li key={f.id}>
              <div className="line">
                <label className="check">
                  <input type="checkbox" checked={pick.has(f.id)} onChange={() => flip(f.id)} aria-label={"Select " + f.path} />
                </label>
                <FileIcon name={f.path} />
                <span className="fr-text" title={f.path}>
                  <b className="fr-name">{f.path.split(/[\\/]/).pop()}</b>
                  <span className="fr-where">
                    <bdi>{f.path.slice(0, Math.max(0, f.path.length - (f.path.split(/[\\/]/).pop() ?? "").length))}</bdi>
                  </span>
                </span>
                <strong className="nowrap">{fmt(f.size)}</strong>
                <PreviewButton id={f.id} ids={rows.map((x) => x.id)} name={f.path} />
                {keepsVersions && (
                  <button onClick={() => showVersions(f.id)} aria-expanded={openV === f.id}>
                    Older versions
                  </button>
                )}
              </div>
              {openV === f.id && (
                <div className="peer-roots">
                  {vers[dest + "|" + f.id] === "busy" && <p className="sub">Looking on the drive…</p>}
                  {Array.isArray(vers[dest + "|" + f.id]) && !(vers[dest + "|" + f.id] as Version[]).length && <p className="sub">No older version of this file is kept on this drive.</p>}
                  {Array.isArray(vers[dest + "|" + f.id]) &&
                    (vers[dest + "|" + f.id] as Version[]).map((v) => (
                      <Row key={v.version} title={`Version from ${v.at}`} desc={`${fmt(v.size)}. It is put next to where you restore, named “… (version date)”, so nothing is overwritten.`}>
                        <button onClick={() => go([{ id: f.id, dest, version: v.version }])}>Restore this version</button>
                      </Row>
                    ))}
                </div>
              )}
            </li>
          ))}
        </ul>
        {rows.length < total && (
          <div>
            <button onClick={showMore} disabled={more}>
              {more ? "Loading..." : `Show more (${(total - rows.length).toLocaleString()} more)`}
            </button>
          </div>
        )}
      </Cluster>
      {err && <p className="err">{err}</p>}
      <div className="form-actions">
        <button className="primary" disabled={!pick.size || !dest} onClick={() => go([...pick].map((id) => ({ id, dest })))}>
          Restore {pick.size} selected{asOf ? ` as of ${asOf}` : ""}
        </button>
        {pick.size > 0 && (
          <button className="quiet" onClick={() => setPick(new Set())}>
            Clear the ticks
          </button>
        )}
      </div>
    </Group>
  );
}
