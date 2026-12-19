import { MotionConfig } from "motion/react";
import { createRoot } from "react-dom/client";
import App from "./App";
import { Download } from "./Download";
import { SHOW_DOWNLOAD } from "./hosted";
import "@fontsource-variable/bricolage-grotesque";   // the fonts are part of the app: no request leaves this PC to draw the page
import "@fontsource-variable/hanken-grotesk";
import "./styles/index.css";
import { installRipple } from "./ripple";
installRipple();
createRoot(document.getElementById("root")!).render(<MotionConfig reducedMotion="user">{SHOW_DOWNLOAD ? <Download /> : <App />}</MotionConfig>);
