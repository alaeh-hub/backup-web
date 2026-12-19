import { describe, expect, it, vi } from "vitest";
import { aboutTime, api, fmt } from "./api";
import { matches, parse, smartFilter } from "./smart";

describe("fmt", () => {
  it("formats sizes", () => {
    expect(fmt(null)).toBe("0 B");
    expect(fmt(999)).toBe("999 B");
    expect(fmt(1500)).toBe("1.5 KB");
    expect(fmt(2_500_000)).toBe("2.5 MB");
    expect(fmt(3e9)).toBe("3.00 GB");
  });
});

describe("aboutTime", () => {
  it("words the time left", () => {
    expect(aboutTime(3)).toBe("a few seconds");
    expect(aboutTime(42)).toBe("about 40 seconds");
    expect(aboutTime(60)).toBe("about 1 minute");
    expect(aboutTime(7260)).toBe("about 2 h 1 min");
  });
});

describe("api", () => {
  it("raises an unauth event on 401 and throws the server's message", async () => {
    const events: string[] = [];
    vi.stubGlobal("window", { dispatchEvent: (e: Event) => events.push(e.type) });
    vi.stubGlobal("fetch", async () => new Response(JSON.stringify({ error: "Login required" }), { status: 401 }));
    await expect(api("/api/x")).rejects.toThrow("Login required");
    expect(events).toEqual(["unauth"]);
    vi.unstubAllGlobals();
  });
  it("returns undefined for 204", async () => {
    vi.stubGlobal("fetch", async () => new Response(null, { status: 204 }));
    expect(await api("/api/x", "POST", { a: 1 })).toBeUndefined();
    vi.unstubAllGlobals();
  });
});

describe("smart search", () => {
  const files = [
    { n: "Tax report 2024.pdf", s: 5e6 },
    { n: "holiday.jpg", s: 2e3 },
    { n: "notes.txt", s: 10 },
  ];
  const run = (q: string) =>
    smartFilter(
      files,
      q,
      (f) => f.n,
      (f) => ({ size: f.s, ext: f.n.split(".").pop() }),
    ).map((f) => f.n);
  it("matches words in any order and phrases", () => {
    expect(run("report tax")).toEqual(["Tax report 2024.pdf"]);
    expect(run('"tax report"')).toEqual(["Tax report 2024.pdf"]);
  });
  it("excludes words and filters by size", () => {
    expect(run("-holiday .jpg")).toEqual([]);
    expect(run(">1mb")).toEqual(["Tax report 2024.pdf"]);
  });
  it("an empty query matches everything", () => {
    expect(parse("").empty).toBe(true);
    expect(matches(parse(""), "anything")).toBe(true);
  });
});

describe("jobDoneOpts", () => {
  it("builds the finished dialog from a job summary", async () => {
    const { jobDoneOpts } = await import("./JobDialog");
    const job = {
      state: "done",
      type: "backup",
      message: "Backup (manual): 3 copied",
      started: 100,
      finished: 142,
      summary: { copied: 3, failed: 1, unchanged: 0, bytes: 2_500_000, seconds: 40 },
    } as never;
    const o = jobDoneOpts(job);
    expect(o.title).toBe("Backup finished");
    expect(o.facts?.map((f) => f.label)).toEqual(["Copied", "Written", "Failed", "Took"]);
    expect(o.facts?.find((f) => f.label === "Took")?.value).toBe("42 seconds");
  });
});
