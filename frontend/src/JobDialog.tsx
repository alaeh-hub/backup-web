import { useEffect, useId, useRef, useState } from "react";
import { AnimatePresence, motion } from "motion/react";
import { aboutTime, fmt, Job, secondsLeft } from "./api";
import { CountUp, Icon } from "./ui";
import { leaving } from "./keys";
import type { DoneFact, DoneOpts } from "./Done";

const RUNNING: Record<string, string> = { backup: "Backing up", scan: "Scanning", verify: "Checking the copies", restore: "Restoring", organize: "Organizing" };
const FINISHED: Record<string, string> = { backup: "Backup finished", scan: "Scan finished", verify: "Check finished", restore: "Restore finished", organize: "Organizing finished" };
const ICON: Record<string, string> = { backup: "backup", scan: "scan", verify: "check", restore: "restore", organize: "organize" };

const SCAN_LINES = [
  "Looking through your folders...",
  "Counting every file, one by one...",
  "Peeking into the corners of your PC...",
  "Sorting the new from the old...",
  "Almost everything gets noticed. Hang tight.",
];
const BACKUP_LINES = [
  "Copying your files to a safe place...",
  "Your memories are getting a second home...",
  "Sit back, this is a good time for a stretch.",
  "Big files take a little longer. Worth it!",
  "Checking every copy while it is written...",
  "Future you will say thanks.",
  "Still going. Nothing is lost along the way.",
];

/** A light line that changes every few seconds while a scan or backup runs. */
function Chatter({ type }: { type: string }) {
  const lines = type === "scan" ? SCAN_LINES : BACKUP_LINES;
  const [i, setI] = useState(() => Math.floor(Math.random() * lines.length));
  useEffect(() => {
    const t = setInterval(() => setI((n) => (n + 1) % lines.length), 4500);
    return () => clearInterval(t);
  }, [lines]);
  return (
    <p className="chatter" aria-live="off">
      <span key={i}>{lines[i % lines.length]}</span>
    </p>
  );
}

const title = (j: Job) =>
  j.state === "running" ? (RUNNING[j.type] ?? "Working") : j.state === "done" ? (FINISHED[j.type] ?? "Finished") : j.state === "cancelled" ? "Stopped" : "Something went wrong";
const fileCount = (n: number) => `${n.toLocaleString()} ${n === 1 ? "file" : "files"}`;

/** The finished-result dialog for a job that ended well: its title, message and what it did. */
export function jobDoneOpts(j: Job): DoneOpts {
  const s = j.summary,
    took = j.started && j.finished ? Math.max(1, Math.round(j.finished - j.started)) : null;
  const facts: DoneFact[] = [];
  if (s) {
    facts.push({ label: "Copied", value: fileCount(s.copied) }, { label: "Written", value: fmt(s.bytes) });
    if (s.unchanged) facts.push({ label: "Already safe", value: fileCount(s.unchanged) });
    if (s.failed) facts.push({ label: "Failed", value: fileCount(s.failed) });
  }
  if (took) facts.push({ label: "Took", value: took < 60 ? `${took} seconds` : aboutTime(took).replace(/^about /, "") });
  return { title: FINISHED[j.type] ?? "Finished", message: j.message, facts };
}

/** The share of the job done, 0 to 100, or null when nobody can know yet (a first scan, a step with no size). */
export function jobPercent(j: Job): number | null {
  if (j.state === "done") return 100;
  if (j.total <= 0) return null;
  return Math.min(99, Math.floor((j.done / j.total) * 100));
}

/** The short line the header shows while the dialog is hidden: "Backing up, 42%". */
export function jobLine(j: Job): string {
  const p = jobPercent(j),
    s = secondsLeft(j);
  const step = (j.steps ?? 0) > 1 ? `, step ${j.step} of ${j.steps}` : ""; // a backup that scans first starts again at 0% in step 2
  return `${RUNNING[j.type] ?? "Working"}${step}${p === null ? "" : `, ${p}%`}${s ? `, ${aboutTime(s)} left` : ""}`;
}

/** Progress of a scan, backup, check, restore or organize, in its own window: the percent, the time left, what is being copied now. */
export function JobDialog({ job, open, onHide: hide, onCancel }: { job: Job; open: boolean; onHide: () => void; onCancel: () => Promise<unknown> }) {
  const onHide = () => {
    leaving(".job-back");
    hide();
  };
  const id = useId();
  const box = useRef<HTMLDivElement>(null);
  const first = useRef<HTMLButtonElement>(null);
  const from = useRef<HTMLElement | null>(null);
  const [stopping, setStopping] = useState(false);
  const [cancelErr, setCancelErr] = useState("");
  const running = job.state === "running";
  useEffect(() => {
    if (running) {
      setStopping(false);
      setCancelErr("");
    }
  }, [running, job.started]);
  const cancel = () => {
    setStopping(true);
    setCancelErr("");
    onCancel().catch((e) => {
      setStopping(false);
      setCancelErr("Could not stop it: " + (e as Error).message);
    });
  };
  // When the job ends while the window is open, its buttons change: give the focus to the new one, or it is lost.
  useEffect(() => {
    if (!open) return;
    const r = requestAnimationFrame(() => {
      if (!box.current?.contains(document.activeElement)) first.current?.focus();
    });
    return () => cancelAnimationFrame(r);
  }, [open, job.state]);

  useEffect(() => {
    if (!open) return;
    from.current = document.activeElement as HTMLElement | null;
    requestAnimationFrame(() => first.current?.focus());
    const key = (e: KeyboardEvent) => {
      if (e.defaultPrevented) return; // a confirm or the preview on top already took this key
      if (e.key === "Escape") {
        e.preventDefault();
        onHide();
      } else if (e.key === "Tab") {
        // the focus stays inside the window
        const items = Array.from(box.current?.querySelectorAll<HTMLElement>("button:not(:disabled)") ?? []);
        if (!items.length) return;
        const a = items[0]!,
          z = items[items.length - 1]!;
        if (e.shiftKey && document.activeElement === a) {
          e.preventDefault();
          z.focus();
        } else if (!e.shiftKey && document.activeElement === z) {
          e.preventDefault();
          a.focus();
        }
      }
    };
    window.addEventListener("keydown", key);
    return () => {
      window.removeEventListener("keydown", key);
      from.current?.focus?.();
    };
  }, [open]); // eslint-disable-line react-hooks/exhaustive-deps

  const pct = jobPercent(job);
  const left = running ? secondsLeft(job) : null;
  const bytes = job.unit === "bytes";
  const filesTotal = job.files_total ?? 0,
    filesDone = job.files_done ?? 0;
  const sum = job.state === "done" ? job.summary : null;
  const took = job.started && job.finished ? Math.max(1, Math.round(job.finished - job.started)) : null;
  const step = running && (job.steps ?? 0) > 1 ? `Step ${job.step} of ${job.steps}` : "";
  const phase = running && job.phase && job.phase !== RUNNING[job.type] ? job.phase : "";

  return (
    <AnimatePresence>
      {open && (
        <motion.div
          className="job-back"
          key="job"
          initial={{ opacity: 0 }}
          animate={{ opacity: 1 }}
          exit={{ opacity: 0 }}
          transition={{ duration: 0.18 }}
          onPointerDown={(e) => {
            if (e.target === e.currentTarget) onHide();
          }}
        >
          <motion.div
            ref={box}
            className={"job-win " + job.state}
            role="dialog"
            aria-modal="true"
            aria-labelledby={id}
            initial={{ opacity: 0, y: 18, scale: 0.98 }}
            animate={{ opacity: 1, y: 0, scale: 1 }}
            exit={{ opacity: 0, y: 10, scale: 0.985 }}
            transition={{ type: "spring", stiffness: 420, damping: 36 }}
          >
            <header className="job-head">
              <motion.span
                key={job.state}
                className="job-ico"
                aria-hidden="true"
                initial={{ scale: 0.4, rotate: -30, opacity: 0 }}
                animate={{ scale: 1, rotate: 0, opacity: 1 }}
                transition={{ type: "spring", stiffness: 420, damping: 18 }}
              >
                {job.state === "done" ? (
                  <svg className="ico" aria-hidden="true" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.4" strokeLinecap="round" strokeLinejoin="round">
                    <motion.path d="M5 12.5l4.5 4.5L19 7.5" initial={{ pathLength: 0 }} animate={{ pathLength: 1 }} transition={{ duration: 0.45, delay: 0.12, ease: "easeOut" }} />
                  </svg>
                ) : (
                  <Icon name={job.state === "running" ? (ICON[job.type] ?? "scan") : "cancel"} />
                )}
              </motion.span>
              <div className="job-name">
                <h2 id={id}>{title(job)}</h2>
                {(step || phase) && (
                  <p className="job-step">
                    {step}
                    {step && phase ? ": " : ""}
                    {phase && (step ? phase.toLowerCase() : phase)}
                  </p>
                )}
              </div>
            </header>

            {running && (
              <div className="job-live" role="status" aria-live="polite" aria-atomic="true">
                <div className="job-figure">
                  {pct !== null ? (
                    <strong className="job-pct">
                      {job.estimate ? <span className="job-about">about </span> : null}
                      <CountUp value={pct} format={(n) => String(Math.round(n))} className="job-num" />
                      <span className="job-unit">%</span>
                    </strong>
                  ) : (
                    <strong className="job-pct small">
                      {filesDone ? fileCount(filesDone) : "Starting"}
                      <span className="job-unit">{filesDone ? " found" : ""}</span>
                    </strong>
                  )}
                  <span className="job-left">
                    {left === null ? (pct === null ? "Working out how long this takes" : "Working out the time left") : left === 0 ? "Almost done" : `${aboutTime(left)} left`}
                  </span>
                </div>
              </div>
            )}

            {running && (
              <div className={"job-meter" + (pct === null ? " sweep" : "")} role="progressbar" aria-label={title(job)} aria-valuemin={0} aria-valuemax={100} aria-valuenow={pct ?? undefined}>
                <i style={pct === null ? undefined : { transform: `scaleX(${pct / 100})` }} />
              </div>
            )}

            {running && (
              <dl className="job-facts">
                {job.total > 0 && (
                  <div>
                    <dt>{bytes ? "Copied" : "Done"}</dt>
                    <dd>{bytes ? `${fmt(job.done)} of ${fmt(job.total)}` : `${job.done.toLocaleString()} of ${job.total.toLocaleString()}`}</dd>
                  </div>
                )}
                {bytes && filesTotal > 0 && (
                  <div>
                    <dt>Files</dt>
                    <dd>
                      {filesDone.toLocaleString()} of {filesTotal.toLocaleString()}
                    </dd>
                  </div>
                )}
                {!!job.rate && job.rate > 0 && (
                  <div>
                    <dt>Speed</dt>
                    <dd>{bytes ? `${fmt(job.rate)}/s` : `${Math.round(job.rate).toLocaleString()} files/s`}</dd>
                  </div>
                )}
              </dl>
            )}

            {running && job.current && (
              <p className="job-now">
                <span className="sub">Now</span>
                <span className="path" title={job.current}>
                  <bdi>{job.current}</bdi>
                </span>
              </p>
            )}
            {running && (job.type === "scan" || job.type === "backup") && <Chatter type={job.type} />}
            {cancelErr && (
              <p className="err" role="alert">
                {cancelErr}
              </p>
            )}

            {!running && (
              <div className="job-result" role="status">
                {job.state === "done" && (
                  <div className="job-meter full" aria-hidden="true">
                    <i />
                  </div>
                )}
                <p className={job.state === "error" ? "err" : undefined}>{job.message}</p>
                {sum && (
                  <dl className="job-facts">
                    <div>
                      <dt>Copied</dt>
                      <dd>{fileCount(sum.copied)}</dd>
                    </div>
                    <div>
                      <dt>Written</dt>
                      <dd>{fmt(sum.bytes)}</dd>
                    </div>
                    {!!sum.unchanged && (
                      <div>
                        <dt>Already safe</dt>
                        <dd>{fileCount(sum.unchanged)}</dd>
                      </div>
                    )}
                    {!!sum.failed && (
                      <div className="bad">
                        <dt>Failed</dt>
                        <dd>{fileCount(sum.failed)}</dd>
                      </div>
                    )}
                    {took && (
                      <div>
                        <dt>Took</dt>
                        <dd>{took < 60 ? `${took} seconds` : aboutTime(took).replace(/^about /, "")}</dd>
                      </div>
                    )}
                  </dl>
                )}
              </div>
            )}

            <div className="job-actions">
              {running ? (
                <>
                  <button type="button" className="quiet" disabled={stopping} onClick={cancel}>
                    <Icon name="cancel" />
                    {stopping ? "Stopping..." : "Cancel"}
                  </button>
                  <button type="button" ref={first} className="primary" onClick={onHide}>
                    Run in the background
                  </button>
                </>
              ) : (
                <button type="button" ref={first} className="primary" onClick={onHide}>
                  Close
                </button>
              )}
            </div>
          </motion.div>
        </motion.div>
      )}
    </AnimatePresence>
  );
}
