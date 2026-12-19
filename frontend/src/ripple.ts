import { animate } from "motion";
import { reduced } from "./ui";

const LOUD = "button.primary, .btn.primary";

/** A press on a primary button sends a ripple out from the pointer (anime.js), so the click is felt before the result
 *  arrives. One listener for the whole app; the ripple lives in a clipping layer inside the button, so the button's own
 *  halo (Back up now) is never clipped. Nothing runs with reduced motion or on a disabled button. */
export function installRipple() {
  document.addEventListener("pointerdown", e => {
    if (e.button !== 0 || reduced()) return;
    const b = (e.target as HTMLElement | null)?.closest<HTMLElement>(LOUD);
    if (!b || b.matches(":disabled")) return;
    let box = b.querySelector<HTMLElement>(":scope > .rbox");
    if (!box) { box = document.createElement("span"); box.className = "rbox"; box.setAttribute("aria-hidden", "true"); b.prepend(box); }
    const r = b.getBoundingClientRect(), d = Math.hypot(r.width, r.height) * 2;
    const dot = document.createElement("span");
    dot.className = "ripple";
    dot.style.width = dot.style.height = `${d}px`;
    dot.style.left = `${e.clientX - r.left - d / 2}px`;
    dot.style.top = `${e.clientY - r.top - d / 2}px`;
    box.appendChild(dot);
    animate(dot, { scale: [0, 1], opacity: [0.5, 0] }, { duration: 0.7, ease: [0.5, 1, 0.89, 1], onComplete: () => dot.remove() });
  }, { passive: true });
}
