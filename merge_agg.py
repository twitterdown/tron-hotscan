# -*- coding: utf-8 -*-
"""合并 scan_agg.py 产出的 .agg 文件，统计全局对手数，输出热钱包。

用法:
  python merge_agg.py --glob 'chunks/*.agg' --out hot.csv --threshold 1000

.agg 格式: <20s addr><I n><20s cp>*n
"""
import argparse
import collections
import glob
import os
import struct


def iter_agg(fn):
    with open(fn, "rb") as f:
        while True:
            head = f.read(24)
            if len(head) < 24:
                break
            addr = head[:20].hex()
            n = struct.unpack("<I", head[20:24])[0]
            cps = []
            for _ in range(n):
                buf = f.read(20)
                if len(buf) < 20:
                    raise ValueError(f"truncated agg: {fn}")
                cps.append(buf.hex())
            yield addr, cps


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--glob", default="chunks/*.agg")
    ap.add_argument("--out", default="hot.csv")
    ap.add_argument("--threshold", type=int, default=1000)
    ap.add_argument("--list-file", default=None, help="可选：待验证地址白名单(hex/txt)，只输出白名单内的地址")
    args = ap.parse_args()

    whitelist = None
    if args.list_file and os.path.exists(args.list_file):
        with open(args.list_file, encoding="utf-8") as f:
            whitelist = set(l.strip().lower().replace("0x", "") for l in f if l.strip())
        print(f"whitelist={len(whitelist):,}")

    cp = collections.defaultdict(set)
    files = sorted(glob.glob(args.glob))
    for fn in files:
        for addr, cps in iter_agg(fn):
            if whitelist is not None and addr not in whitelist:
                continue
            cp[addr].update(cps)

    hot = [(a, len(s)) for a, s in cp.items() if len(s) >= args.threshold]
    hot.sort(key=lambda x: -x[1])
    with open(args.out, "w", encoding="utf-8", newline="") as f:
        import csv
        w = csv.writer(f)
        w.writerow(["address_hex", "counterparties"])
        w.writerows(hot)

    print(f"chunks={len(files)} addresses={len(cp):,} hot(>={args.threshold})={len(hot):,}")
    print(f"Top10: {hot[:10]}")


if __name__ == "__main__":
    main()
