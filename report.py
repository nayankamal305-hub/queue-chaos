#!/usr/bin/env python3
"""Aggregate queue-chaos result files into a table with 95% confidence intervals.

Usage: python3 report.py [--csv PATH] [results_dir ...]     (default: every results*/ directory)

--csv PATH also writes the table to PATH as CSV: same columns and order as the
Markdown table, with each confidence interval as two columns (<class>_low,
<class>_high) holding plain numbers instead of the formatted "pct [lo-hi]" string.

Rows are grouped by (queue, backend, mode, fault). Each failure class is reported as
jobs_affected / jobs_total over all runs in the group, with a Wilson score interval.
Treat it as descriptive: jobs within one run are not independent, so the
interval is narrower than a per-run analysis would give.
"""
import argparse, csv, glob, json, math, os, re, sys
from collections import defaultdict

CHECKER_VERSION = os.environ.get("CHECKER_VERSION", "0.3")  # e.g. CHECKER_VERSION=0.2 for the v0.2 table
CLASSES = ["lost", "concurrent", "dup_complete", "dup_unexplained", "lease_overlap", "redelivered"]


def wilson(k, n, z=1.96):
    if n == 0:
        return (0.0, 0.0)
    p = k / n
    d = 1 + z * z / n
    c = (p + z * z / (2 * n)) / d
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return (max(0.0, c - h), min(1.0, c + h))


def queue_name(cfg):
    m = re.search(r"adapters/([^/]+)/", cfg.get("adapter", ""))
    return m.group(1) if m else "?"


def main():
    ap = argparse.ArgumentParser(description="Aggregate queue-chaos result files into a table.")
    ap.add_argument("dirs", nargs="*", help="result directories (default: every results*/ directory)")
    ap.add_argument("--csv", metavar="PATH", help="also write the table to PATH as CSV")
    args = ap.parse_args()
    dirs = args.dirs or sorted(d for d in glob.glob("results*") if "archive" not in d)
    groups = defaultdict(lambda: {"runs": 0, "jobs": 0, "exits": 0, "faults": 0, **{c: 0 for c in CLASSES}})
    for d in dirs:
        for f in glob.glob(os.path.join(d, "*.json")):
            r = json.load(open(f))
            if r.get("checker_version") != CHECKER_VERSION:
                continue  # never pool runs from different checker versions
            cfg, res = r["config"], r["result"]
            mode = r.get("mode", "")
            fault = cfg["fault"] + (f" {cfg['partition_s']:g}s" if cfg["fault"] == "partition" else "")
            key = (queue_name(cfg), cfg["backend"], mode or "-", fault,
                   "supervised" if cfg.get("supervise") else "")
            g = groups[key]
            g["runs"] += 1
            g["jobs"] += res["jobs"]
            g["exits"] += len(r.get("worker_exits", []))
            g["faults"] += r.get("faults_injected", 0)
            for c in CLASSES:
                g[c] += len(res.get(c, []))
    hdr = ["queue", "backend", "mode", "fault", "runs", "faults/run", "jobs"] + CLASSES + ["worker_exits"]
    md_rows, csv_rows = [], []
    for key in sorted(groups):
        g = groups[key]
        md_cells, csv_cells = [], []
        for c in CLASSES:
            k, n = g[c], g["jobs"]
            lo, hi = wilson(k, n)
            md_cells.append(f"{100*k/n:.1f}% [{100*lo:.1f}–{100*hi:.1f}]" if k else "0")
            pct = 100 * k / n if n else 0.0
            csv_cells += [f"{pct:.1f}", f"{100*lo:.1f}", f"{100*hi:.1f}"]
        q, b, m, f, sup = key
        fault = f + (" (" + sup + ")" if sup else "")
        fpr = f"{g['faults']/g['runs']:.1f}" if CHECKER_VERSION >= "0.3" else "n/a"
        fixed = [q, b, m, fault, str(g["runs"]), fpr, str(g["jobs"])]
        md_rows.append(fixed + md_cells + [str(g["exits"])])
        csv_rows.append(fixed + csv_cells + [str(g["exits"])])
    if args.csv:
        csv_hdr = hdr[:7] + [h for c in CLASSES for h in (c, f"{c}_low", f"{c}_high")] + hdr[-1:]
        with open(args.csv, "w", newline="") as fh:
            w = csv.writer(fh)
            w.writerow(csv_hdr)
            w.writerows(csv_rows)
    print("| " + " | ".join(hdr) + " |")
    print("|" + "---|" * len(hdr))
    for row in md_rows:
        print("| " + " | ".join(row) + " |")


if __name__ == "__main__":
    main()
