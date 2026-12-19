import { useEffect, useRef, useState } from "react";
import { AnimatePresence, motion, useReducedMotion } from "motion/react";
import { leaving } from "./keys";

export interface DoneFact {
  label: string;
  value: string;
}
export interface DoneOpts {
  title: string;
  message?: string;
  facts?: DoneFact[];
  ok?: string;
}
interface Req extends DoneOpts {
  resolve: () => void;
}

let push: ((r: Req) => void) | null = null;
const TICKS = Array.from({ length: 10 }, (_, i) => i * 36);

/** Shows a finished-result dialog and resolves when it is closed. */
export function done(o: DoneOpts): Promise<void> {
  return new Promise((resolve) => (push ? push({ ...o, resolve }) : resolve()));
}

const EASE = [0.16, 1, 0.3, 1] as const;

/** The check badge: the tile pops in, the check is drawn, and short ticks fly outward once. */
function Badge({ calm }: { calm: boolean }) {
  return (
    <div className="done-badge" aria-hidden="true">
      {!calm &&
        TICKS.map((deg) => (
          <motion.i
            key={deg}
            className="done-tick"
            style={{ rotate: deg }}
            initial={{ opacity: 0, y: -26, scaleY: 0.3 }}
            animate={{ opacity: [0, 1, 0], y: [-26, -54, -64], scaleY: [0.3, 1, 0.6] }}
            transition={{ duration: 0.7, delay: 0.32, ease: "easeOut", times: [0, 0.4, 1] }}
          />
        ))}
      <motion.span
        className="done-tile"
        initial={calm ? false : { scale: 0.4, rotate: -18, opacity: 0 }}
        animate={{ scale: 1, rotate: 0, opacity: 1 }}
        transition={{ type: "spring", stiffness: 420, damping: 20 }}
      >
        <svg className="ico" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.6" strokeLinecap="round" strokeLinejoin="round">
          <motion.path d="M5 12.5l4.5 4.5L19 7.5" initial={calm ? false : { pathLength: 0 }} animate={{ pathLength: 1 }} transition={{ duration: 0.4, delay: 0.18, ease: "easeOut" }} />
        </svg>
      </motion.span>
    </div>
  );
}

export function DoneHost() {
  const calm = !!useReducedMotion();
  const [queue, setQueue] = useState<Req[]>([]);
  const req = queue[0] ?? null;
  const from = useRef<HTMLElement | null>(null);
  const box = useRef<HTMLDivElement>(null);
  const okBtn = useRef<HTMLButtonElement>(null);

  useEffect(() => {
    push = (r) => {
      from.current ??= document.activeElement as HTMLElement | null;
      setQueue((q) => [...q, r]);
    };
    return () => {
      push = null;
    };
  }, []);

  const close = () => {
    if (!req) return;
    leaving(".done-back");
    req.resolve();
    setQueue((q) => {
      const rest = q.slice(1);
      if (!rest.length) from.current?.focus?.();
      if (!rest.length) from.current = null;
      return rest;
    });
  };

  useEffect(() => {
    if (!req) return;
    okBtn.current?.focus();
    const key = (e: KeyboardEvent) => {
      if (e.key === "Escape" || e.key === "Enter") {
        e.preventDefault();
        e.stopPropagation();
        close();
      } else if (e.key === "Tab") {
        e.preventDefault(); // one button: the focus stays on it
        okBtn.current?.focus();
      }
    };
    window.addEventListener("keydown", key, true);
    return () => window.removeEventListener("keydown", key, true);
  }, [req]); // eslint-disable-line react-hooks/exhaustive-deps

  const rise = (i: number) => (calm ? {} : { initial: { opacity: 0, y: 10 }, animate: { opacity: 1, y: 0 }, transition: { duration: 0.4, delay: 0.3 + i * 0.07, ease: EASE } });

  return (
    <AnimatePresence mode="wait">
      {req && (
        <motion.div
          className="done-back"
          key={queue.length + req.title}
          initial={{ opacity: 0 }}
          animate={{ opacity: 1 }}
          exit={{ opacity: 0 }}
          transition={{ duration: 0.18 }}
          onPointerDown={(e) => {
            if (e.target === e.currentTarget) close();
          }}
        >
          <motion.div
            ref={box}
            className="done-win"
            role="alertdialog"
            aria-modal="true"
            aria-labelledby="done-title"
            aria-describedby={req.message ? "done-text" : undefined}
            initial={calm ? false : { opacity: 0, y: 20, scale: 0.97 }}
            animate={{ opacity: 1, y: 0, scale: 1 }}
            exit={{ opacity: 0, y: 8, scale: 0.985 }}
            transition={{ type: "spring", stiffness: 420, damping: 34 }}
          >
            <Badge calm={calm} />
            <motion.h2 id="done-title" {...rise(0)}>
              {req.title}
            </motion.h2>
            {req.message && (
              <motion.p id="done-text" {...rise(1)}>
                {req.message}
              </motion.p>
            )}
            {!!req.facts?.length && (
              <motion.dl className="done-facts" {...rise(2)}>
                {req.facts.map((f) => (
                  <div key={f.label}>
                    <dt>{f.label}</dt>
                    <dd>{f.value}</dd>
                  </div>
                ))}
              </motion.dl>
            )}
            <motion.div className="done-actions" {...rise(req.facts?.length ? 3 : 2)}>
              <button type="button" ref={okBtn} className="primary" onClick={close}>
                {req.ok ?? "Done"}
              </button>
            </motion.div>
          </motion.div>
        </motion.div>
      )}
    </AnimatePresence>
  );
}
