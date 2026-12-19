export async function api<T = unknown>(url: string, method = "GET", body?: unknown): Promise<T> {
  const r = await fetch(url, { method, headers: { "Content-Type": "application/json" }, body: body ? JSON.stringify(body) : undefined });
  if (r.status === 401) window.dispatchEvent(new Event("unauth"));
  if (!r.ok) throw new Error((await r.json().catch(() => ({}))).error ?? r.statusText);
  return r.status === 204 ? (undefined as T) : r.json();
}
export const fmt = (n: number | null | undefined) => {
  const v = n ?? 0;
  return v >= 1e9 ? (v / 1e9).toFixed(2) + " GB" : v >= 1e6 ? (v / 1e6).toFixed(1) + " MB" : v >= 1e3 ? (v / 1e3).toFixed(1) + " KB" : v + " B";
};

export type Status = "new" | "modified" | "backed_up";
export const label: Record<Status, string> = { new: "New", modified: "Modified", backed_up: "Backed up" };
export interface FileRow {
  id: string;
  path: string;
  size: number;
  mtime: number;
  selected: number;
  review: boolean;
  status: Status;
}
export interface Device {
  folder: string;
  name: string;
  user: string;
  first_backup: string | null;
  last_backup: string | null;
  backed_up_by?: string[];
  this_pc: boolean;
}
export interface DeviceDrive {
  dest: string;
  reachable: boolean;
  label: string;
  devices: Device[];
}
export interface Dest {
  path: string;
  label?: string;
  new_drive?: { name: string } | null;
  pc_folder?: string;
  free: number | null;
  total: number | null;
}
export interface Stats {
  files: number;
  total_bytes: number;
  selected_files: number;
  selected_bytes: number;
  pending_files: number;
  pending_bytes: number;
  backed_files: number;
  backed_bytes: number;
  new_files: number;
  review_files: number;
  review_bytes: number;
  skipped_files: number;
  skipped_bytes: number;
  pc_name: string;
  pc_named?: boolean;
  last_backup: string | null;
  next_run: string | null;
  alerts?: Alert[];
  last_verify?: { at: string; ok: number; bad: number } | null;
  sharing?: boolean;
  sharing_connected?: number;
  offline_pcs?: { id: string; name: string; state: string; text: string; files: number; bytes: number }[];
  history: { day: string; bytes: number }[];
  largest_files: { id: string; path: string; size: number }[];
  largest_folders: { name: string; size: number }[];
  destinations: Dest[];
}
/** Something that needs the owner's attention: a missing or full drive, no recent backup, a failed run. */
export interface Alert {
  key: string;
  level: "error" | "warn";
  title: string;
  text: string;
  go: string;
}
export interface Suggestion {
  id: string;
  path: string;
  name: string;
  parent: string;
  bytes: number;
  score: number;
  reason: string;
  pc?: string;
}
/** One PC in a list grouped by PC: this one first, then every paired PC. */
export interface PcGroup {
  key: string;
  name: string;
  this: boolean;
  state: string;
  text: string;
  count: number;
  files: number;
  bytes: number;
  listed: number;
}
export interface JobSummary {
  copied: number;
  failed: number;
  unchanged: number;
  bytes: number;
  seconds: number;
}
/** The running (or last) task as the backend reports it. */
export interface Job {
  state: "idle" | "running" | "done" | "error" | "cancelled";
  type: string;
  message: string;
  done: number;
  total: number;
  started?: number;
  finished?: number | null;
  phase?: string;
  unit?: "bytes" | "files" | "";
  files_done?: number;
  files_total?: number;
  current?: string;
  rate?: number;
  eta?: number | null;
  estimate?: boolean;
  step?: number;
  steps?: number;
  summary?: JobSummary | null;
}
/** "about 3 minutes", "about 1 h 20 min": a duration in seconds, said the way a person would. */
export function aboutTime(s: number): string {
  if (s < 10) return "a few seconds";
  if (s < 60) return `about ${Math.round(s / 5) * 5} seconds`;
  const m = Math.round(s / 60);
  if (s < 3600) return `about ${m} ${m === 1 ? "minute" : "minutes"}`;
  const h = Math.floor(s / 3600),
    r = Math.round((s % 3600) / 60);
  return `about ${h} h${r ? ` ${r} min` : ""}`;
}
/** Seconds left: the server's estimate, or one worked out here from the average speed (an older backend sends none). */
export function secondsLeft(job: Job): number | null {
  if ("eta" in job) return job.eta ?? null; // an older backend sends no eta at all: only then guess here
  if (!job.started || job.total <= 0 || job.done <= 0) return null;
  const elapsed = Date.now() / 1000 - job.started,
    frac = job.done / job.total;
  if (elapsed < 3 || frac < 0.02) return null;
  return Math.max(0, Math.round((elapsed * (1 - frac)) / frac));
}
/** Time left, worked out from how fast the job has gone so far. */
export function eta(job: Job): string {
  if (!job.started || job.total <= 0 || job.done <= 0) return "";
  const frac = job.done / job.total;
  if (frac >= 1) return "Almost done";
  const s = secondsLeft(job);
  if (s === null) return "Estimating time left...";
  return `${Math.round(frac * 100)}% done, ${aboutTime(s)} left`;
}
export interface Settings {
  sources: string[];
  destinations: string[];
  excludes: string[];
  max_size_mb: number;
  versions: number;
  compress: boolean;
  schedule: { enabled: boolean; time: string; days: number[] };
  auto_scan_minutes: number;
  webhook: string;
  whole_pc: boolean;
  scan_roots: string[];
  skip_junk: boolean;
  new_files: "review" | "include";
  junk_list: string[];
  rule_presets: { key: string; label: string; desc: string; rules: string[] }[];
  pc_name: string;
  new_drives?: { path: string; name: string }[];
  data_dir: string;
  auth_required: boolean;
  update_check: boolean;
  deep_check: boolean;
  reuse_drive_copies: boolean;
  keep_versions: number;
  alert_low_space_pct: number;
  alert_stale_days: number;
}
export interface UpdateInfo {
  enabled: boolean;
  current: string;
  latest: string;
  available: boolean;
  can_install: boolean;
  page: string;
  notes: string;
  error: string;
}
export interface LogRow {
  at: string;
  level: "info" | "warn" | "error";
  action: string;
  message: string;
}
export interface FolderRow {
  name: string;
  path: string;
  files: number;
  bytes: number;
  selected: number;
  review: number;
}
export interface Explore {
  path: string;
  parent: string | null;
  total_files: number;
  folders: FolderRow[];
  files: FileRow[];
}
export interface TypeRow {
  key: string;
  name: string;
  files: number;
  bytes: number;
  selected: number;
  review: number;
}
export interface BigDir {
  dir: string;
  files: number;
  bytes: number;
  selected: number;
  review: number;
}
export interface Preset {
  key: string;
  label: string;
  desc: string;
}

import { useEffect, useState } from "react";
/** useState that survives switching tabs and reloading the page (kept in this browser). */
export function useStored<T>(key: string, init: T) {
  const [v, setV] = useState<T>(() => {
    try {
      const s = localStorage.getItem("ae:" + key);
      return s === null ? init : (JSON.parse(s) as T);
    } catch {
      return init;
    }
  });
  useEffect(() => {
    try {
      localStorage.setItem("ae:" + key, JSON.stringify(v));
    } catch {
      /* storage unavailable */
    }
  }, [key, v]);
  return [v, setV] as const;
}
export interface PreviewInfo {
  id: string;
  name: string;
  path: string;
  size: number;
  mtime: number;
  gone: boolean;
  status: Status;
  backed: { dest: string; at: string }[];
  from_pc: string | null;
  source?: string;
  mode: "image" | "pdf" | "video" | "audio" | "text" | "table" | "pages" | "doc" | "archive" | "hex" | "none";
  blocks?: DocBlock[];
  images?: number;
  selected?: number;
  reviewed?: boolean;
  raw?: string;
  reason?: string;
  note?: string;
  approximate?: boolean;
  tags?: { title?: string; artist?: string; album?: string; year?: string; track?: string; genre?: string; cover?: string };
  text?: string;
  truncated?: boolean;
  lines?: number;
  sheets?: { name: string; rows: string[][]; truncated: boolean }[];
  pages?: { title: string; lines: string[] }[];
  entries?: { name: string; size: number }[];
  total?: number;
  hex?: string;
  shown?: number;
}

/** A Word document as the server describes it: paragraphs of styled runs, lists, tables, pictures. */
export interface DocRun {
  x?: string;
  b?: number;
  i?: number;
  u?: number;
  s?: number;
  c?: string;
  sz?: number;
  hl?: string;
  va?: string;
  f?: string;
  caps?: number;
  img?: string;
  w?: number;
  h?: number;
  alt?: string;
  br?: string;
}
export type DocBlock =
  | { t: "p"; runs: DocRun[]; h?: string; al?: string; left?: number; hang?: number; first?: number; before?: number; after?: number; label?: string; lvl?: number; box?: number }
  | { t: "pagebreak" }
  | { t: "table"; rows: { blocks: DocBlock[]; span: number; fill: string | null; cont: number }[][]; grid: number };
