import { useCallback, useEffect, useRef, useState } from "react";
import { AnimatePresence, motion } from "motion/react";
import { FileIcon, Icon, Skeleton } from "./ui";
import { PreviewButton } from "./Preview";
import { SearchBox } from "./SearchBox";
import { ask } from "./Dialog";
import { api, fmt, label, useStored, Explore, FolderRow, PcGroup, Suggestion } from "./api";
import { Select } from "./Select";

interface Item {
  kind: "folder" | "file";
  path: string;
  name: string;
  id?: string;
  files: number;
  bytes: number;
  parent?: string;
  pc?: string;
}
interface Data {
  items: Item[];
  count: number;
  files: number;
  bytes: number;
  pcs?: PcGroup[];
}

const crumbsOf = (cwd: string) => {
  const sep = cwd.includes("\\") ? "\\" : "/";
  const parts = cwd.split(/[\\/]/).filter(Boolean);
  return parts.map((n, i) => ({ n, p: (cwd.startsWith("/") ? "/" : "") + parts.slice(0, i + 1).join(sep) + (i === 0 && /^[A-Za-z]:$/.test(n) ? sep : "") }));
};

/** Browse inside one new folder and choose by folder or file. */
function Inside({ cwd, setCwd, onChange }: { cwd: string; setCwd: (p: string) => void; onChange: () => void }) {
  const [ex, setEx] = useState<Explore | null>(null);
  const [err, setErr] = useState("");
  const seq = useRef(0);
  const load = useCallback(async () => {
    const my = ++seq.current;
    try {
      setErr("");
      const r = await api<Explore>(`/api/explore?path=${encodeURIComponent(cwd)}`);
      if (my === seq.current) setEx(r);
    } catch (e) {
      if (my === seq.current) setErr((e as Error).message);
    }
  }, [cwd]);
  useEffect(() => {
    load();
  }, [load]);
  // Update the screen first, then tell the server.
  const patch = (fn: (e: Explore) => Explore) => setEx((e) => (e ? fn(e) : e));
  const sel = async (body: object, local: (e: Explore) => Explore) => {
    patch(local);
    try {
      await api("/api/files/select", "POST", body);
      onChange();
    } catch {
      await load();
    }
  };
  const mark = (e: Explore, on: boolean): Explore => ({
    ...e,
    folders: e.folders.map((x) => ({ ...x, selected: on ? x.files : 0, review: 0 })),
    files: e.files.map((x) => ({ ...x, selected: on ? 1 : 0, review: false })),
  });
  const folder = (f: FolderRow) => {
    const on = f.selected < f.files;
    return sel({ selected: on, prefix: f.path }, (e) => ({ ...e, folders: e.folders.map((x) => (x.path === f.path ? { ...x, selected: on ? x.files : 0, review: 0 } : x)) }));
  };
  return (
    <>
      <div className="toolbar">
        <button onClick={() => setCwd("")}>Back to the list</button>
        {crumbsOf(cwd).map((c) => (
          <button key={c.p} onClick={() => setCwd(c.p)} disabled={c.p === cwd}>
            {c.n}
          </button>
        ))}
        {ex?.parent && <button onClick={() => setCwd(ex.parent!)}>Up</button>}
        <span className="grow" />
        <button className="primary" onClick={() => sel({ selected: true, prefix: cwd }, (e) => mark(e, true))}>
          Back up this whole folder
        </button>
        <button title="Files added to this folder later stay skipped too" onClick={() => sel({ selected: false, prefix: cwd }, (e) => mark(e, false))}>
          Skip this whole folder
        </button>
      </div>
      {err && (
        <p className="err" role="alert">
          Could not open this folder: {err} <button onClick={load}>Try again</button>
        </p>
      )}
      {!ex && !err && <Skeleton rows={5} label="Opening the folder" />}
      <ul className="rows">
        {ex?.folders.map((f) => (
          <li key={f.path} className="line">
            <label className="switch">
              <input type="checkbox" checked={f.selected === f.files} onChange={() => folder(f)} aria-label={"Back up " + f.name} />
              <span />
            </label>
            <button className="linkish grow" title={f.path} onClick={() => setCwd(f.path)}>
              <Icon name="folder" />
              <span className="path">
                <bdi>{f.name}</bdi>
              </span>
            </button>
            <span className="sub">{f.files.toLocaleString()} files</span>
            <strong>{fmt(f.bytes)}</strong>
          </li>
        ))}
        {ex?.files.map((f) => (
          <li key={f.id} className="line">
            <label className="switch">
              <input
                type="checkbox"
                checked={!!f.selected}
                onChange={() => sel({ selected: !f.selected, ids: [f.id] }, (e) => ({ ...e, files: e.files.map((x) => (x.id === f.id ? { ...x, selected: f.selected ? 0 : 1, review: false } : x)) }))}
                aria-label={"Back up " + f.path}
              />
              <span />
            </label>
            <span className="path" title={f.path}>
              <bdi>{f.path.split(/[\\/]/).pop()}</bdi>
            </span>
            <span className="sub">{f.review ? "To review" : f.selected ? label[f.status] : "Skipped"}</span>
            <strong>{fmt(f.size)}</strong>
            <PreviewButton id={f.id} ids={ex.files.map((x) => x.id)} name={f.path.split(/[\\/]/).pop() ?? f.path} />
          </li>
        ))}
      </ul>
    </>
  );
}

const THIS = "this";
const pcOf = (x: { pc?: string }) => x.pc ?? THIS;
/** A path inside another PC's folder, without the "Other PCs\Name (id)" it is filed under here: the group already says which PC. */
const shortPath = (p: string, pc: string) => (pc === THIS ? p : p.split(/[\\/]/).slice(2).join("\\") || p);
const nFiles = (n: number) => `${n.toLocaleString()} ${n === 1 ? "file" : "files"}`;
/** Where a PC stands, said in a few words under its name. */
function pcState(g: PcGroup): { text: string; bad: boolean } {
  if (g.this) return { text: "This PC", bad: false };
  if (g.state === "online") return { text: "Another PC, connected", bad: false };
  if (g.state === "unknown") return { text: "Another PC", bad: false };
  return { text: (g.text || "Cannot be reached right now.").replace(/\.$/, ""), bad: true };
}

export function Review({ onChange, mode = "review", tick = 0 }: { onChange: () => void; mode?: "review" | "selected"; tick?: number }) {
  const chosen = mode === "selected",
    url = chosen ? "/api/selected" : "/api/review";
  const [cwd, setCwd] = useStored(mode + ".cwd", "");
  const [d, setD] = useState<Data | null>(null);
  const [err, setErr] = useState("");
  const [q, setQ] = useState("");
  const [only, setOnly] = useStored(mode + ".pc", "all"); // which PC the list shows: "all" or one PC's key
  const [closed, setClosed] = useStored<string[]>(mode + ".closed", []); // PC groups folded shut
  const [sug, setSug] = useState<{ total: number; items: Suggestion[] } | null>(null);
  // The list and its suggestions arrive together: suggestions landing later would push the list down under the pointer.
  const seq = useRef(0);
  const load = useCallback(async () => {
    const my = ++seq.current,
      term = q.trim();
    const s = chosen || term ? Promise.resolve(null) : api<{ total: number; items: Suggestion[] }>("/api/suggested").catch(() => null);
    try {
      setErr("");
      const [x, y] = await Promise.all([api<Data>(url + (term ? "?q=" + encodeURIComponent(term) : "")), s]);
      if (my !== seq.current) return;
      setD(x);
      if (!term) setSug(y);
    } catch (e) {
      if (my === seq.current) setErr((e as Error).message);
    }
  }, [url, chosen, q]);
  useEffect(() => {
    if (cwd) return;
    const t = setTimeout(load, q.trim() ? 250 : 0);
    return () => clearTimeout(t);
  }, [cwd, load, tick]);
  if (cwd) return <Inside cwd={cwd} setCwd={setCwd} onChange={onChange} />;
  if (err)
    return (
      <p className="err" role="alert">
        Could not load the list: {err} <button onClick={load}>Try again</button>
      </p>
    );
  if (!d) return <Skeleton rows={7} label={chosen ? "Loading the chosen files" : "Loading the new files"} />;

  const groups = d.pcs ?? [];
  const multi = groups.length > 1;
  const pick = multi && groups.some((g) => g.key === only) ? only : "all";
  const visible = pick === "all" ? groups : groups.filter((g) => g.key === pick);
  const scope = pick === "all" ? null : visible[0];
  const less = (x: Data, pc: string, files: number, bytes: number, items: number): Data => ({
    ...x,
    count: x.count - items,
    files: x.files - files,
    bytes: x.bytes - bytes,
    pcs: x.pcs?.map((g) => (g.key === pc ? { ...g, count: g.count - items, files: g.files - files, bytes: g.bytes - bytes, listed: g.listed - items } : g)).filter((g) => g.count > 0),
  });
  // The item disappears at once
  const decide = async (it: Item, selected: boolean) => {
    const left = d.items.filter((i) => pcOf(i) === pcOf(it)).length - 1;
    setD((x) => x && { ...less(x, pcOf(it), it.files, it.bytes, 1), items: x.items.filter((i) => !(i.kind === it.kind && i.path === it.path)) });
    try {
      await api("/api/files/select", "POST", it.kind === "folder" ? { selected, prefix: it.path } : { selected, ids: [it.id] });
      onChange();
      const g = groups.find((x) => x.key === pcOf(it));
      if (!left && g && g.count > 1) await load(); // this PC's shown items are done, but it has more
    } catch {
      await load();
    }
  };
  // Suggested files: the new files most likely to matter.
  const decideSug = async (ids: string[], selected: boolean) => {
    setSug((x) => x && { ...x, items: x.items.filter((i) => !ids.includes(i.id)) });
    try {
      await api("/api/files/select", "POST", { selected, ids });
      onChange();
      await load();
    } catch {
      await load();
    }
  };
  /** Back up, skip or remove everything: on every PC, or on one PC (`g`). */
  const all = async (selected: boolean, g: PcGroup | null = scope ?? null) => {
    const whom = g ? (g.this ? " on this PC" : ` on ${g.name}`) : multi ? " on every PC" : "";
    if (chosen && !(await ask(`Remove every file${whom} from the backup list?`, "Remove all"))) return;
    const scope0 = g ?? null,
      n0 = scope0 ? scope0.files : d.files;
    if (!chosen && !selected && !(await ask(`Skip every new file${whom}? ${nFiles(n0)} will not be backed up, and they stop showing as new.`, "Skip all"))) return;
    setD((x) => x && (g ? { ...less(x, g.key, g.files, g.bytes, g.count), items: x.items.filter((i) => pcOf(i) !== g.key) } : { ...x, items: [], count: 0, files: 0, bytes: 0, pcs: [] }));
    if (g) setSug((x) => x && { ...x, items: x.items.filter((i) => pcOf(i) !== g.key) });
    const base = chosen ? { status: "all", sel: 1 } : { status: "review" };
    try {
      await api("/api/files/select", "POST", { selected, filter: g ? { ...base, pc: g.key } : base });
      onChange();
      await load();
    } catch {
      await load();
    }
  };
  const shown = d.items; // already searched on the server
  const searching = q.trim() !== "";
  const toggle = (k: string) => setClosed((c) => (c.includes(k) ? c.filter((x) => x !== k) : [...c, k]));
  const total = scope ?? d;
  const what = chosen ? "chosen for backup" : "new";
  const where = scope ? ` on ${scope.this ? "this PC" : scope.name}` : multi ? ` on ${groups.length} PCs` : "";

  const suggestions = (items: Suggestion[], nested: boolean) =>
    !chosen &&
    !searching &&
    !!items.length && (
      <section className={"suggest" + (nested ? " nested" : "")} aria-label="Suggested new files">
        <div className="suggest-head">
          <div>
            {nested ? <h3>Start with these</h3> : <h2>Start with these</h2>}
            <p className="sub">The {items.length} new files you most likely use: recently opened or edited, of the kinds people keep, in the places people keep them.</p>
          </div>
          <button
            className="primary"
            onClick={() =>
              decideSug(
                items.map((i) => i.id),
                true,
              )
            }
          >
            Back up these {items.length}
          </button>
        </div>
        <ul className="rows">
          {items.map((i) => (
            <li key={i.id} className="line">
              <FileIcon name={i.name} />
              <span className="sg-text" title={i.path}>
                <span className="sg-head">
                  <b className="sg-name">{i.name}</b>
                  <span className="sub sg-where">
                    <bdi>in {shortPath(i.parent, pcOf(i))}</bdi>
                  </span>
                </span>
                <span className="sub">{i.reason}</span>
              </span>
              <strong>{fmt(i.bytes)}</strong>
              <PreviewButton id={i.id} ids={items.map((x) => x.id)} name={i.name} />
              <button className="primary" onClick={() => decideSug([i.id], true)}>
                Back up
              </button>
              <button onClick={() => decideSug([i.id], false)}>Skip</button>
            </li>
          ))}
        </ul>
        {nested ? <h3 className="suggest-rest">Everything else that is new</h3> : <h2 className="suggest-rest">Everything else that is new</h2>}
      </section>
    );

  const rows = (list: Item[]) => (
    <AnimatePresence initial={false} mode="popLayout">
      {list.map((it, i) => (
        <motion.li
          key={it.kind + it.path}
          className="line"
          layout
          initial={{ opacity: 0, y: 10 }}
          animate={{ opacity: 1, y: 0 }}
          exit={{ opacity: 0, x: 48 }}
          transition={{
            type: "spring",
            stiffness: 500,
            damping: 40,
            opacity: { duration: 0.24, delay: Math.min(i, 14) * 0.025 },
            y: { type: "spring", stiffness: 500, damping: 40, delay: Math.min(i, 14) * 0.025 },
          }}
        >
          {it.kind === "folder" ? (
            <button className="linkish grow" title={it.path} onClick={() => setCwd(it.path)}>
              <Icon name="folder" />
              <span className="path">
                <bdi>{multi && pcOf(it) !== THIS ? shortPath(it.path, pcOf(it)) : it.name}</bdi>
              </span>
            </button>
          ) : (
            <>
              <FileIcon name={it.name} />
              <span className="path" title={it.path}>
                <bdi>
                  {it.name} <span className="sub">in {shortPath(it.parent ?? "", pcOf(it))}</span>
                </bdi>
              </span>
            </>
          )}
          <span className="sub">{it.kind === "folder" ? nFiles(it.files) : "file"}</span>
          <strong>{fmt(it.bytes)}</strong>
          {it.kind === "file" && it.id && <PreviewButton id={it.id} ids={list.filter((x) => x.kind === "file" && x.id).map((x) => x.id!)} name={it.name} />}
          {!chosen && (
            <button className="primary" onClick={() => decide(it, true)}>
              Back up
            </button>
          )}
          <button onClick={() => decide(it, false)}>{chosen ? "Remove" : "Skip"}</button>
        </motion.li>
      ))}
    </AnimatePresence>
  );

  return (
    <div className="stack loose">
      <div className="list-head">
        <div className="toolbar">
          <SearchBox
            saveKey={mode}
            label={chosen ? "Search chosen files" : "Search new files"}
            placeholder={chosen ? "Search chosen files and folders" : "Search new files and folders: name, .pdf, >10mb"}
            value={q}
            onChange={setQ}
          />
          {multi && (
            <div className="pc-pick">
              <span className="k">Show</span>
              <Select
                label="Show the files of"
                value={pick}
                onChange={setOnly}
                options={[{ value: "all", label: `All PCs (${nFiles(d.files)})` }, ...groups.map((g) => ({ value: g.key, label: `${g.name}${g.this ? ", this PC" : ""} (${nFiles(g.files)})` }))]}
              />
            </div>
          )}
        </div>
        <div className="toolbar">
          <span className="sub grow">
            {total.files.toLocaleString()} {what} {total.files === 1 ? "file" : "files"}, {fmt(total.bytes)}
            {where}. {chosen ? "A folder where everything is chosen is one item; open it to look inside." : "A new folder is shown as one item; open it to look inside."}
          </span>
          {!chosen && (
            <button className="primary" onClick={() => all(true)} disabled={!total.count || searching} title={searching ? "Clear the search to act on everything" : undefined}>
              {scope ? `Back up all from ${scope.this ? "this PC" : scope.name}` : multi ? "Back up all from every PC" : "Back up all"}
            </button>
          )}
          <button onClick={() => all(false)} disabled={!total.count || searching} title={searching ? "Clear the search to act on everything" : undefined}>
            {chosen ? "Remove all" : "Skip all"}
          </button>
        </div>
      </div>

      {!multi && (
        <>
          {suggestions(sug?.items ?? [], false)}
          <ul className="rows">
            {rows(shown)}
            {searching && !!d.count && !shown.length && <li className="sub">Nothing matches “{q}”. Try fewer words.</li>}
            {!d.count && (
              <li className="sub">
                {chosen ? "Nothing is chosen for backup yet. Pick files in New files or use a Quick pick in Files." : "Nothing new to review. New files will appear here after you scan."}
              </li>
            )}
            {d.count > d.items.length && (
              <li className="sub">
                Showing the {d.items.length} biggest of {d.count.toLocaleString()} items. Decide these and the rest will appear.
              </li>
            )}
          </ul>
        </>
      )}

      {multi && (
        <div className="pc-groups">
          {visible.map((g) => {
            const open = pick !== "all" || !closed.includes(g.key);
            const mine = shown.filter((i) => pcOf(i) === g.key),
              listed = d.items.filter((i) => pcOf(i) === g.key).length;
            const st = pcState(g),
              body = `pcg-${g.key}`;
            return (
              <section key={g.key} className={"pcg" + (open ? " open" : "") + (g.this ? " this" : "") + (st.bad ? " away" : "")} aria-label={g.name}>
                <div className="pcg-head">
                  <button
                    type="button"
                    className="pcg-toggle"
                    aria-expanded={open}
                    aria-controls={body}
                    onClick={() => (pick === "all" ? toggle(g.key) : setOnly("all"))}
                    title={pick === "all" ? (open ? "Fold this PC away" : "Show this PC's files") : "Show every PC"}
                  >
                    <Icon name="chevron" className="ico pcg-chev" />
                    <span className="pcg-ico" aria-hidden="true">
                      <Icon name="pc" />
                    </span>
                    <span className="pcg-text">
                      <b className="pcg-name">{g.name}</b>
                      <span className={st.bad ? "warn" : "sub"}>{st.text}</span>
                    </span>
                    <span className="pcg-sum">
                      <strong>{fmt(g.bytes)}</strong>
                      <span className="sub">{nFiles(g.files)}</span>
                    </span>
                  </button>
                  <div className="pcg-actions">
                    {!chosen && (
                      <button className="primary" onClick={() => all(true, g)} disabled={searching} title={st.bad ? "Its files are copied when it can be reached again" : undefined}>
                        Back up all
                      </button>
                    )}
                    <button onClick={() => all(false, g)} disabled={searching}>
                      {chosen ? "Remove all" : "Skip all"}
                    </button>
                  </div>
                </div>
                <AnimatePresence initial={false}>
                  {open && (
                    <motion.div id={body} className="pcg-body" initial={{ opacity: 0, y: -6 }} animate={{ opacity: 1, y: 0 }} exit={{ opacity: 0, y: -6 }} transition={{ duration: 0.18 }}>
                      {st.bad && <p className="warn pcg-note">{g.name} cannot be reached now. What you choose here is remembered and copied once it is back.</p>}
                      {suggestions(
                        (sug?.items ?? []).filter((i) => pcOf(i) === g.key),
                        true,
                      )}
                      <ul className="rows">
                        {rows(mine)}
                        {searching && !mine.length && (
                          <li className="sub">
                            Nothing on {g.name} matches “{q}”.
                          </li>
                        )}
                        {g.count > listed && (
                          <li className="sub">
                            Showing the {listed} biggest of {g.count.toLocaleString()} items on {g.name}. Decide these and the rest will appear.
                          </li>
                        )}
                      </ul>
                    </motion.div>
                  )}
                </AnimatePresence>
              </section>
            );
          })}
        </div>
      )}
      {multi && !d.count && <p className="sub">{chosen ? "Nothing is chosen for backup yet." : "Nothing new to review on any PC."}</p>}
    </div>
  );
}
