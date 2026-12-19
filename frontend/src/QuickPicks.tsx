import { useEffect, useState } from "react";
import { api, fmt } from "./api";
import { PreviewButton } from "./Preview";
import { FolderName, Icon } from "./ui";

interface Picks {
  suggest: { path: string; reason: string }[];
  used_folders: { path: string; files: number; reason: string }[];
  used_files: { id: string; path: string; name: string; bytes: number; reason: string; selected: number }[];
}

const key = (p: string) =>
  p
    .replace(/[\\/]+$/, "")
    .replace(/\//g, "\\")
    .toLowerCase();

/** Shortcuts next to "Folders to scan": places worth adding, and the folders and files used most lately. */
export function QuickPicks({ sources, onAdd, onChanged, showAdd }: { sources: string[]; onAdd: (p: string) => void; onChanged: () => void; showAdd: boolean }) {
  const [p, setP] = useState<Picks | null>(null);
  const [err, setErr] = useState("");
  const [done, setDone] = useState<Record<string, boolean>>({});
  const load = () =>
    api<Picks>("/api/quick-picks")
      .then((x) => {
        setP(x);
        setErr("");
      })
      .catch((e) => setErr((e as Error).message));
  useEffect(() => {
    void load();
  }, [sources.length]);
  const covered = (path: string) => sources.some((s) => key(path) === key(s) || key(path).startsWith(key(s) + "\\"));
  const pick = async (id: string, body: object) => {
    try {
      await api("/api/files/select", "POST", { ...body, selected: true });
      setDone((d) => ({ ...d, [id]: true }));
      onChanged();
    } catch (e) {
      setErr((e as Error).message);
    }
  };
  if (err) return <p className="err">{err}</p>;
  if (!p) return null;
  const add = showAdd ? p.suggest.filter((x) => !covered(x.path)) : [];
  if (!add.length && !p.used_folders.length && !p.used_files.length) return null;
  return (
    <div className="quick" aria-label="Quick picks">
      {!!add.length && (
        <section>
          <h3>Quick add</h3>
          <ul className="rows">
            {add.map((x) => (
              <li key={x.path} className="line folder-row">
                <FolderName path={x.path} />
                <span className="sub fr-why">{x.reason}</span>
                <button type="button" className="add-btn" onClick={() => onAdd(x.path)}>
                  <Icon name="plus" />
                  Add
                </button>
              </li>
            ))}
          </ul>
        </section>
      )}
      {!!p.used_folders.length && (
        <section>
          <h3>Folders you use most</h3>
          <ul className="rows">
            {p.used_folders.map((x) => (
              <li key={x.path} className="line folder-row">
                <FolderName path={x.path} />
                <span className="sub fr-why">{x.reason}</span>
                <button type="button" disabled={done[x.path]} onClick={() => pick(x.path, { dir: x.path })}>
                  {done[x.path] ? "Chosen" : "Back up its files"}
                </button>
              </li>
            ))}
          </ul>
        </section>
      )}
      {!!p.used_files.length && (
        <section>
          <h3>Files you used lately</h3>
          <ul className="rows">
            {p.used_files.map((x) => (
              <li key={x.id} className="line">
                <span className="path" title={x.path}>
                  <bdi>{x.name}</bdi>
                </span>
                <span className="sub fr-why">
                  {fmt(x.bytes)}, {x.reason}
                </span>
                <PreviewButton id={x.id} ids={p.used_files.map((y) => y.id)} name={x.path} />
                <button type="button" disabled={!!x.selected || done[x.id]} onClick={() => pick(x.id, { ids: [x.id] })}>
                  {x.selected || done[x.id] ? "Chosen" : "Back up"}
                </button>
              </li>
            ))}
          </ul>
        </section>
      )}
    </div>
  );
}
