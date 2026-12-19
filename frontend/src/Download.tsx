import { useEffect, useRef, useState } from "react";
import { motion } from "motion/react";
import { animate } from "motion";
import { INSTALLER_URL, RELEASES_API, RELEASES_PAGE } from "./hosted";
import { Icon, reduced } from "./ui";

/** The only page a deployed site shows: the app cannot see your files from a server, so it is downloaded and run on the PC. */
export function Download() {
  const [version, setVersion] = useState("");
  useEffect(() => {
    fetch(RELEASES_API)
      .then((r) => (r.ok ? r.json() : null))
      .then((d) => d?.tag_name && setVersion(String(d.tag_name)))
      .catch(() => {
        /* the button works without it */
      });
  }, []);
  const v = version.replace(/^v/i, "");
  const logo = useRef<HTMLImageElement>(null);
  useEffect(() => {
    // the logo turns in once, like the app's own
    if (!logo.current || reduced()) return;
    const a = animate(logo.current, { rotate: [-120, 0], scale: [0.7, 1], opacity: [0, 1] }, { type: "spring", duration: 1.3, bounce: 0.4, delay: 0.2 });
    return () => a.cancel();
  }, []);
  const reveal = (i: number) => ({
    initial: { opacity: 0, y: 18 },
    whileInView: { opacity: 1, y: 0 },
    viewport: { once: true, margin: "-40px" },
    transition: { duration: 0.5, delay: i * 0.08, ease: [0.16, 1, 0.3, 1] as const },
  });
  return (
    <div className="dlp">
      <header className="dlp-nav container">
        <span className="dlp-mark">
          <img src="/static/ala-eh-logo.png" alt="" width={36} height={36} />
          <b>File Backup</b>
        </span>
        <a className="dlp-link" href={RELEASES_PAGE}>
          All versions
        </a>
      </header>

      <main>
        <section className="dlp-hero container" aria-labelledby="dlp-title">
          <div className="dlp-copy rise-group">
            <h1 id="dlp-title">Your files, copied to your own drive.</h1>
            <p className="lead">Pick the folders once. It copies them and checks every copy.</p>
            <a className="btn primary dlp-btn" href={INSTALLER_URL} download>
              <Icon name="download" />
              <span className="dlp-btn-text">
                <b>Download for Windows</b>
                <span>{v ? `Version ${v}, ` : ""}Windows 10 and 11</span>
              </span>
            </a>
            <p className="dlp-req">No administrator rights needed.</p>
          </div>
          <figure className="dlp-logo">
            <img ref={logo} src="/static/ala-eh-logo.png" alt="Ala Eh! Food Products" width={420} height={420} />
          </figure>
        </section>

        <section className="dlp-shot container" aria-label="The overview screen">
          <motion.figure {...reveal(0)}>
            <div className="dlp-shot-scroll" role="region" aria-label="Screenshot, scrolls sideways on a narrow screen" tabIndex={0}>
              <img
                src="/static/app-overview.png"
                alt="The Overview screen after a backup: 23 files, 6.2 MB, everything backed up, with Scan files and Back up now at the top."
                width={1440}
                height={780}
                loading="lazy"
                decoding="async"
              />
            </div>
            <figcaption>The overview after a backup, with sample files.</figcaption>
          </motion.figure>
        </section>

        <section className="dlp-steps container" aria-labelledby="dlp-how">
          <h2 id="dlp-how">Installing takes a minute</h2>
          <ol>
            <motion.li {...reveal(0)}>
              <b>Download</b>
              <p>The button above gets AlaEhBackup-Setup.exe.</p>
            </motion.li>
            <motion.li {...reveal(1)}>
              <b>Run it</b>
              <p>
                If Windows shows a warning, choose <b>More info</b>, then <b>Run anyway</b>.
              </p>
            </motion.li>
            <motion.li {...reveal(2)}>
              <b>Choose a drive</b>
              <p>Name this PC, pick the backup drive, then click Back up now.</p>
            </motion.li>
          </ol>
        </section>

        <section className="dlp-facts container" aria-labelledby="dlp-what">
          <h2 id="dlp-what">What it does on your PC</h2>
          <ul>
            <motion.li {...reveal(0)}>Every copy is checked with SHA-256 while it is written.</motion.li>
            <motion.li {...reveal(1)}>A drive is known by its serial number, whatever letter Windows gives it.</motion.li>
            <motion.li {...reveal(2)}>It updates itself from the latest release.</motion.li>
            <motion.li {...reveal(3)}>Another PC on your network can be backed up too, read only.</motion.li>
          </ul>
        </section>
      </main>

      <footer className="dlp-foot container">
        <span>File Backup for Ala Eh! Food Products</span>
        <a className="dlp-link" href={RELEASES_PAGE}>
          Release notes
        </a>
      </footer>
    </div>
  );
}
