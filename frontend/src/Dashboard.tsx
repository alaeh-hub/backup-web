import { useState } from "react";
import { motion } from "motion/react";
import { api, fmt, Stats } from "./api";
import { CountUp, FileIcon, Icon, Skeleton, useGrow } from "./ui";
import { PreviewButton } from "./Preview";
import { tell } from "./Dialog";
import { UseDrive } from "./UseDrive";

type Go = (t: "settings" | "files" | "review" | "selected") => void;
const LEG: Record<string, string> = { done: "var(--color-ink-2)", pend: "var(--color-accent)", review: "var(--color-review)", skip: "var(--color-skip)" };

const RUNNING: Record<string, string> = { backup: "A backup", scan: "A scan", verify: "A check of the copies", restore: "A restore", organize: "Organizing" };

function useHot() {
  return useState<string | null>(null);
}

export function Dashboard({ stats, busy, jobType = "backup", go, onJob }: { stats: Stats | null; busy: boolean; jobType?: string; go: Go; onJob: () => void }) {
  const peak = stats ? Math.max(...stats.history.map((h) => h.bytes), 1) : 1;
  const bar = useGrow(".ledger-bar i", "x", [!!stats]); // once, when it first has figures: every 10 s refresh during a backup used to collapse it
  const chart = useGrow(".bar-col i", "y", [stats?.history.length, peak]);
  const [hot, setHot] = useHot();

  if (!stats) return <Skeleton kind="overview" rows={4} label="Loading the overview" />;
  if (!stats.files)
    return (
      <section className="block empty-state">
        <h2>Nothing scanned yet</h2>
        <p className="sub">Pick the drive to back up to in Settings, then click Scan files. The whole PC is scanned by default.</p>
        <button className="primary" onClick={() => go("settings")}>
          Open Settings
        </button>
      </section>
    );
  // Not while a job runs: files are marked backed up one by one, so "waiting" can reach 0 before the job has finished.
  const allDone = !busy && stats.backed_files > 0 && stats.pending_files === 0 && stats.review_files === 0;
  const verify = async () => {
    try {
      await api("/api/verify", "POST");
      onJob();
    } catch (e) {
      await tell("Could not start the check: " + (e as Error).message);
    }
  };
  const parts = [
    { key: "done", label: "Backed up", bytes: stats.backed_bytes, files: stats.backed_files, cls: "seg-done", go: "selected" as const },
    { key: "pend", label: "Waiting to back up", bytes: stats.pending_bytes, files: stats.pending_files, cls: "seg-pend", go: "selected" as const },
    { key: "review", label: "To review", bytes: stats.review_bytes, files: stats.review_files, cls: "seg-review", go: "review" as const },
    { key: "skip", label: "Skipped", bytes: stats.skipped_bytes, files: stats.skipped_files, cls: "seg-skip", go: "files" as const },
  ];
  const head = allDone
    ? "Everything is backed up."
    : stats.pending_files > 0
      ? `${fmt(stats.pending_bytes)} is waiting to back up.`
      : stats.review_files > 0
        ? `${stats.review_files.toLocaleString()} new ${stats.review_files === 1 ? "file needs" : "files need"} a decision.`
        : "Nothing is chosen for backup yet.";
  const why = allDone
    ? "Nothing new or changed since the last scan."
    : stats.pending_files > 0
      ? `${stats.pending_files.toLocaleString()} ${stats.pending_files === 1 ? "file is" : "files are"} chosen and not yet on the backup drive.`
      : stats.review_files > 0
        ? "Back them up or skip them, then they stop showing as new."
        : "Choose files in New files or Files, then back them up.";
  return (
    <>
      <section className={"status" + (allDone ? " ok" : "")} aria-label="Backup status">
        <div className="status-copy">
          <motion.h2
            key={head}
            className="status-head"
            role={allDone ? "status" : undefined}
            initial={{ opacity: 0, y: 10 }}
            animate={{ opacity: 1, y: 0 }}
            transition={{ duration: 0.4, ease: [0.16, 1, 0.3, 1] }}
          >
            {allDone && (
              <svg className="ico" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.4" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
                <motion.path d="M5 12.5l4.5 4.5L19 7.5" initial={{ pathLength: 0 }} animate={{ pathLength: 1 }} transition={{ duration: 0.6, delay: 0.15, ease: "easeOut" }} />
              </svg>
            )}
            {head}
          </motion.h2>
          <motion.p key={why} className="status-sub" initial={{ opacity: 0 }} animate={{ opacity: 1 }} transition={{ duration: 0.4, delay: 0.08 }}>
            {why}
          </motion.p>
          {busy && (
            <p className="busy-line" role="status">
              {RUNNING[jobType] ?? "A task"} is running.{" "}
              <button type="button" className="linkish" onClick={() => window.dispatchEvent(new Event("show-job"))}>
                Show the progress
              </button>
            </p>
          )}
        </div>
        {!busy && stats.pending_files > 0 && (
          <button className="primary go-big" onClick={() => window.dispatchEvent(new Event("start-backup"))}>
            <Icon name="backup" />
            <span>
              <b>Back up now</b>
              <span>
                {stats.pending_files.toLocaleString()} files, {fmt(stats.pending_bytes)}
              </span>
            </span>
          </button>
        )}
        {!busy && !stats.pending_files && stats.review_files > 0 && (
          <button className="go-big outline" onClick={() => go("review")}>
            <Icon name="inbox" />
            <span>
              <b>Review new files</b>
              <span>
                {stats.review_files.toLocaleString()} files, {fmt(stats.review_bytes)}
              </span>
            </span>
          </button>
        )}
      </section>

      <section className="block ledger" aria-label="Where every scanned file stands">
        <div className="ledger-top">
          <div>
            <span className="k">Scanned on {stats.pc_name}</span>
            <CountUp className="big" value={stats.total_bytes} format={fmt} />
            {!!stats.offline_pcs?.length && (
              <span className="sub">
                Includes {fmt(stats.offline_pcs.reduce((n, o) => n + o.bytes, 0))} from the last scan of {stats.offline_pcs.map((o) => o.name).join(", ")}, which cannot be reached now.
              </span>
            )}
          </div>
          <div className="ledger-meta">
            <span>
              <b>{stats.files.toLocaleString()}</b> files
            </span>
            <span>Last backup: {stats.last_backup ?? "never"}</span>
            <span>{stats.next_run ? "Next: " + stats.next_run : "No schedule set"}</span>
          </div>
        </div>
        <div className="ledger-bar" ref={bar} role="img" aria-label={parts.map((p) => `${p.label} ${fmt(p.bytes)}`).join(", ")}>
          {parts.map((p) => (
            <i key={p.key} className={p.cls + (p.bytes ? " has" : "") + (hot && hot !== p.key ? " dim" : "")} style={{ flexGrow: p.bytes }} />
          ))}
        </div>
        <div className="ledger-legend">
          {parts.map((p) => (
            <button
              key={p.key}
              className={"leg" + (hot === p.key ? " hot" : "")}
              style={{ ["--leg" as string]: LEG[p.key] }}
              onClick={() => go(p.go)}
              onPointerEnter={() => setHot(p.key)}
              onPointerLeave={() => setHot(null)}
              onFocus={() => setHot(p.key)}
              onBlur={() => setHot(null)}
            >
              <span className="k">{p.label}</span>
              <CountUp value={p.bytes} format={fmt} />
              <span className="sub">{p.files.toLocaleString()} files</span>
            </button>
          ))}
        </div>
      </section>

      <div className="two">
        <section className="block">
          <h2>Backup drives</h2>
          <ul className="rows">
            {stats.destinations.map((d) => {
              const used = d.total ? 1 - (d.free ?? 0) / d.total : 0;
              const low = d.free !== null && stats.pending_bytes > d.free;
              return (
                <li key={d.path} className="gauge">
                  <div className="line">
                    <Icon name="drive" />
                    <span className="path" title={d.path}>
                      <bdi>{d.path}</bdi>
                    </span>
                    {d.label && <span className="sub">{d.label}</span>}
                  </div>
                  <span className={low ? "warn" : "sub"}>
                    {d.total ? `${fmt(d.free)} free of ${fmt(d.total)}` : "Not reachable"}
                    {low ? ". Not enough room for what is waiting." : ""}
                  </span>
                  {d.total ? (
                    <div className="meter" aria-hidden="true">
                      <i style={{ transform: `scaleX(${used})` }} />
                    </div>
                  ) : null}
                  {d.new_drive && <UseDrive compact path={d.path} name={d.new_drive.name} onDone={() => window.dispatchEvent(new Event("files-changed"))} />}
                </li>
              );
            })}
            {!stats.destinations.length && <li className="sub">No backup drive yet. Add one in Settings.</li>}
          </ul>
          <div className="health">
            <span className={stats.last_verify?.bad ? "warn" : "sub"}>
              {stats.last_verify
                ? `Last check ${stats.last_verify.at}: ${stats.last_verify.ok.toLocaleString()} copies fine${stats.last_verify.bad ? `, ${stats.last_verify.bad.toLocaleString()} missing or damaged` : ""}.`
                : "The copies on the drive have not been checked yet."}
            </span>
            <button onClick={verify} disabled={busy}>
              Check backed up copies
            </button>
          </div>
        </section>
        <section className="block">
          <h2>Backed up per day</h2>
          <div className="chart" ref={chart} role="img" aria-label="Data backed up in the last 14 days">
            {stats.history.map((h) => (
              <div key={h.day} className="bar-col" title={`${h.day}: ${fmt(h.bytes)}`}>
                <div className="bar-wrap">
                  <i className={h.bytes ? "" : "zero"} style={{ height: h.bytes ? `${Math.max((h.bytes / peak) * 100, 4)}%` : undefined }} />
                </div>
                <span>{h.day.slice(3)}</span>
              </div>
            ))}
          </div>
        </section>
      </div>

      <div className="two">
        <section className="block">
          <h2>Largest folders</h2>
          <ul className="rows">
            {stats.largest_folders.map((f) => (
              <li key={f.name} className="line">
                <Icon name="folder" />
                <span className="path" title={f.name}>
                  <bdi>{f.name}</bdi>
                </span>
                <strong>{fmt(f.size)}</strong>
              </li>
            ))}
          </ul>
        </section>
        <section className="block">
          <h2>Largest files</h2>
          <ul className="rows">
            {stats.largest_files.map((f) => (
              <li key={f.path} className="line">
                <FileIcon name={f.path} />
                <span className="path" title={f.path}>
                  <bdi>{f.path}</bdi>
                </span>
                <strong>{fmt(f.size)}</strong>
                <PreviewButton id={f.id} ids={stats.largest_files.map((x) => x.id)} name={f.path} />
              </li>
            ))}
          </ul>
        </section>
      </div>
    </>
  );
}
