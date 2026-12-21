# -*- coding: utf-8 -*-
"""合并 scan_chunk.py --compact 产出的 gzip 边文件，统计每个地址的全局对手数。

用法:
  python merge_chunks.py --glob 'chunk_*.gz' --out hotwallet.csv
  python merge_chunks.py --glob '_sim_chunk_*.csv' --out hotwallet.csv  # 兼容 CSV
"""
import argparse
import collections
import glob
import gzip
import os
import struct


def iter_edges(fn):
    if fn.endswith(".gz"):
        with gzip.open(fn, "rb") as f:
            while True:
                buf = f.read(44)
                if len(buf) < 44:
                    break
                yield buf[:20].hex(), buf[20:40].hex(), struct.unpack("<I", buf[40:44])[0]
    else:
        import csv
        with open(fn, encoding="utf-8") as f:
            for r in csv.DictReader(f):
                yield r["from_hex"], r["to_hex"], int(r["block_number"])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--glob", default="chunk_*.gz")
    ap.add_argument("--out", default="hotwallet.csv")
    ap.add_argument("--min-cp", type=int, default=1000)
    args = ap.parse_args()

    cp = collections.defaultdict(set)
    edge_cnt = 0
    files = glob.glob(args.glob)
    for fn in files:
        for a, b, _blk in iter_edges(fn):
            cp[a].add(b)
            cp[b].add(a)
            edge_cnt += 1

    hot = [(a, len(s)) for a, s in cp.items() if len(s) >= args.min_cp]
    hot.sort(key=lambda x: -x[1])
    with open(args.out, "w", encoding="utf-8", newline="") as f:
        import csv
        w = csv.writer(f)
        w.writerow(["address_hex", "counterparties"])
        w.writerows(hot)

    print(f"chunks={len(files)} edges={edge_cnt:,} addresses={len(cp):,} "
          f"hot(>={args.min_cp})={len(hot):,}")
    print(f"Top10: {hot[:10]}")


if __name__ == "__main__":
    main()
