# compare_trees.py
from __future__ import annotations
import os
import argparse
import csv
import hashlib
from datetime import datetime
from typing import Iterator, Tuple

def iter_files(root: str) -> Iterator[Tuple[str, str]]:
    """Yield (rel_path, abs_path) for all files under root."""
    root = os.path.abspath(root)
    for dirpath, _, files in os.walk(root):
        for f in files:
            ap = os.path.join(dirpath, f)
            rp = os.path.relpath(ap, root)
            yield (rp.replace("\\", "/"), ap)

def file_hash(path: str, algo: str = "md5", chunk: int = 2**20) -> str:
    h = hashlib.new(algo)
    with open(path, "rb") as fh:
        while True:
            b = fh.read(chunk)
            if not b:
                break
            h.update(b)
    return h.hexdigest()

def compare(
    src_root: str,
    dst_root: str,
    mode: str = "size",
    hash_algo: str = "md5",
) -> dict:
    """
    mode:
      - 'size'  : differ if sizes differ
      - 'mtime' : differ if size OR modified time differ (rounded to seconds)
      - 'hash'  : differ if hashes differ (slowest, most accurate)
    """
    src_root, dst_root = map(os.path.abspath, (src_root, dst_root))

    src_index = dict(iter_files(src_root))
    dst_index = dict(iter_files(dst_root))

    only_src = sorted(set(src_index) - set(dst_index))
    only_dst = sorted(set(dst_index) - set(src_index))
    both = sorted(set(src_index) & set(dst_index))

    diffs = []

    for rel in both:
        sp = src_index[rel]
        dp = dst_index[rel]

        try:
            ss = os.path.getsize(sp)
            ds = os.path.getsize(dp)
            sm = int(os.path.getmtime(sp))
            dm = int(os.path.getmtime(dp))
        except OSError as e:
            diffs.append({
                "rel_path": rel, "src_path": sp, "dst_path": dp,
                "reason": f"stat_error: {e}", "src_size": "", "dst_size": "",
                "src_mtime": "", "dst_mtime": "", "src_hash": "", "dst_hash": ""
            })
            continue

        differ = False
        src_hash = dst_hash = ""

        if mode == "size":
            differ = (ss != ds)
        elif mode == "mtime":
            differ = (ss != ds) or (sm != dm)
        elif mode == "hash":
            if ss != ds:
                differ = True
            else:
                try:
                    src_hash = file_hash(sp, hash_algo)
                    dst_hash = file_hash(dp, hash_algo)
                    differ = (src_hash != dst_hash)
                except Exception as e:
                    diffs.append({
                        "rel_path": rel, "src_path": sp, "dst_path": dp,
                        "reason": f"hash_error: {e}", "src_size": ss, "dst_size": ds,
                        "src_mtime": sm, "dst_mtime": dm, "src_hash": "", "dst_hash": ""
                    })
                    continue
        else:
            raise ValueError("mode must be one of: size, mtime, hash")

        if differ:
            diffs.append({
                "rel_path": rel, "src_path": sp, "dst_path": dp,
                "reason": f"differ_{mode}", "src_size": ss, "dst_size": ds,
                "src_mtime": sm, "dst_mtime": dm, "src_hash": src_hash, "dst_hash": dst_hash
            })

    return {
        "only_src": only_src,
        "only_dst": only_dst,
        "diffs": diffs,
        "summary": {
            "only_src": len(only_src),
            "only_dst": len(only_dst),
            "diffs": len(diffs),
            "both": len(both),
            "src_total": len(src_index),
            "dst_total": len(dst_index),
        }
    }

def write_csv(report_path: str, result: dict) -> None:
    os.makedirs(os.path.dirname(os.path.abspath(report_path)), exist_ok=True)
    now = datetime.now().isoformat(timespec="seconds")

    with open(report_path, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["report_generated_at", now])

        # Summary
        w.writerow([])
        w.writerow(["SECTION", "COUNT"])
        for k, v in result["summary"].items():
            w.writerow([k, v])

        # Only in source
        w.writerow([])
        w.writerow(["ONLY_IN_SOURCE"])
        w.writerow(["rel_path"])
        for rel in result["only_src"]:
            w.writerow([rel])

        # Only in destination
        w.writerow([])
        w.writerow(["ONLY_IN_DESTINATION"])
        w.writerow(["rel_path"])
        for rel in result["only_dst"]:
            w.writerow([rel])

        # Diffs
        w.writerow([])
        w.writerow(["DIFFS"])
        w.writerow([
            "rel_path","reason",
            "src_size","dst_size","src_mtime","dst_mtime",
            "src_hash","dst_hash","src_path","dst_path"
        ])
        for d in result["diffs"]:
            w.writerow([
                d["rel_path"], d["reason"],
                d["src_size"], d["dst_size"], d["src_mtime"], d["dst_mtime"],
                d["src_hash"], d["dst_hash"], d["src_path"], d["dst_path"]
            ])

def main():
    parser = argparse.ArgumentParser(description="Compare two directory trees and highlight differences.")
    parser.add_argument("--src", default=r"G:/.shortcut-targets-by-id/152rAPg1JUpDSgFGEq1uAgFpLSlIjKAgU/JMMS Raceteam/Current Video",
                        help="Source root (Google Drive Video)")
    parser.add_argument("--dst", default=r"D:/JMMS Raceteam/Video",
                        help="Destination root (Hard Drive Video)")
    parser.add_argument("--mode", choices=["size", "mtime", "hash"], default="mtime",
                        help="Comparison mode: size (fast), mtime (balanced), hash (slow/accurate)")
    parser.add_argument("--hash", default="md5", help="Hash algorithm for --mode hash (md5/sha1/sha256...)")
    parser.add_argument("--report", default="compare_report.csv", help="Where to save the CSV report")
    args = parser.parse_args()

    res = compare(args.src, args.dst, mode=args.mode, hash_algo=args.hash)

    s = res["summary"]
    print("Comparison summary:")
    print(f"  Files only in source:      {s['only_src']}")
    print(f"  Files only in destination: {s['only_dst']}")
    print(f"  Files in both:             {s['both']}")
    print(f"  Files differing ({args.mode}): {s['diffs']}")
    print(f"  Source total files:        {s['src_total']}")
    print(f"  Destination total files:   {s['dst_total']}")

    write_csv(args.report, res)
    print(f"\nCSV report written to: {os.path.abspath(args.report)}")

if __name__ == "__main__":
    main()
