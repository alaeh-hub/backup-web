import { ReactNode, useEffect, useId } from "react";
import { motion } from "motion/react";
import { modalOpen, typingIn } from "./keys";
import { AddedMark } from "./ui";

/** One entry of a panel's section index: its name, and a short live fact about it (how many, on or off). */
export interface PanelItem {
  key: string;
  label: string;
  hint?: string;
}

/** A screen split into sections: an index on the left (a strip across the top on a narrow screen) and one section at a time. */
export function Panel({ items, current, onChange, label, children }: { items: PanelItem[]; current: string; onChange: (key: string) => void; label: string; children: ReactNode }) {
  useEffect(() => {
    // [ and ] step through the sections
    const key = (e: KeyboardEvent) => {
      if ((e.key !== "[" && e.key !== "]") || e.ctrlKey || e.metaKey || e.altKey || typingIn(e.target) || modalOpen()) return;
      const at = items.findIndex((i) => i.key === current),
        next = items[at + (e.key === "]" ? 1 : -1)];
      if (next) {
        e.preventDefault();
        onChange(next.key);
      }
    };
    window.addEventListener("keydown", key);
    return () => window.removeEventListener("keydown", key);
  }, [items, current, onChange]);
  return (
    <div className="panel">
      <nav className="panel-nav" aria-label={label}>
        {items.map((i) => (
          <button key={i.key} type="button" aria-current={current === i.key ? "true" : undefined} onClick={() => onChange(i.key)}>
            {current === i.key && <motion.span layoutId={"pn-" + label} className="pn-ink" transition={{ type: "spring", stiffness: 520, damping: 42 }} />}
            <b>{i.label}</b>
            {i.hint && <span className="hint">{i.hint}</span>}
          </button>
        ))}
      </nav>
      <motion.div key={current} className="panel-body" initial={{ opacity: 0, y: 8 }} animate={{ opacity: 1, y: 0 }} transition={{ duration: 0.26, ease: [0.16, 1, 0.3, 1] }}>
        {children}
      </motion.div>
    </div>
  );
}

/** One section: its name, one sentence about it, and (on the right) a status such as "Saved automatically". */
export function Group({ title, lead, aside, hideTitle, children }: { title: string; lead?: string; aside?: ReactNode; hideTitle?: boolean; children: ReactNode }) {
  const id = useId();
  return (
    <section className={"group" + (hideTitle ? " untitled" : "")} aria-labelledby={id}>
      {hideTitle && !lead && !aside ? (
        <h2 id={id} className="sr">
          {title}
        </h2>
      ) : (
        <header className="group-head">
          <div>
            <h2 id={id} className={hideTitle ? "sr" : undefined}>
              {title}
            </h2>
            {lead && <p className="sub group-lead">{lead}</p>}
          </div>
          {aside}
        </header>
      )}
      {children}
    </section>
  );
}

/** A cluster of related rows inside a section, under its own small heading. */
export function Cluster({ title, sub, children }: { title?: string; sub?: ReactNode; children: ReactNode }) {
  return (
    <div className="cluster">
      {title && <h3>{title}</h3>}
      {sub && <p className="sub cluster-sub">{sub}</p>}
      {children}
    </div>
  );
}

/** One setting: what it is and what it does on the left, the control on the right (or underneath, for a wide one). */
export function Row({ title, desc, wide, off, on, children }: { title: string; desc?: ReactNode; wide?: boolean; off?: boolean; on?: boolean; children?: ReactNode }) {
  return (
    <div className={"srow" + (wide ? " wide" : "") + (off ? " off" : "") + (on ? " on" : "")}>
      <div className="srow-text">
        <b>
          {on && <AddedMark />}
          {title}
        </b>
        {desc && <span className="sub">{desc}</span>}
      </div>
      {children && <div className="srow-ctl">{children}</div>}
    </div>
  );
}

/** The on/off switch the rest of the app uses, with the name a screen reader needs. */
export function Switch({ checked, onChange, label }: { checked: boolean; onChange: (on: boolean) => void; label: string }) {
  return (
    <label className="switch">
      <input type="checkbox" checked={checked} onChange={(e) => onChange(e.target.checked)} aria-label={label} />
      <span />
    </label>
  );
}
