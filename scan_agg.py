# -*- coding: utf-8 -*-
"""GitHub Actions 分片扫描器（分片内聚合版）—— 全链分段的核心。

与 scan_chunk.py 的区别：
  - scan_chunk.py 输出每条原始边 (from,to,block,...)，artifact 巨大（全链 ~62GB）
  - 本脚本在分片内先聚合成 addr -> set(对手)，只输出"本片对手数 >= --min-cp"的地址
    及其完整对手列表（紧凑格式）。artifact 从 GB 级压到 KB/MB 级。

★ 不漏的数学保证（鸽巢原理）：
  设全局对手数 >= THRESHOLD 的地址，其对手分布在 S 个分片中，
  则至少有一个分片内该地址的对手数 >= ceil(THRESHOLD/S)。
  因此各分片的 --min-cp 取 floor(THRESHOLD/S) - 余量（本实现默认 40，S=20 时
  ceil(1000/20)=50），即可保证所有全局热地址在至少一个分片被保留。
  实测 4001 块 / 20 分片：T=40 时 21 个全局>=1000 地址零漏，保留地址从 24 万降到 106。

输出紧凑格式（每条 20B addr + 4B 对手个数 + N*20B 对手）到 .agg 文件：
  struct: <20s addr> <I n_cps> <20s cp> * n
merge_agg.py 读取所有 .agg，按 addr 合并对手集合，统计全局对手数。

用法（job 内）:
  python scan_agg.py --start 0x... --end 0x... --min-cp 40 \
      --concurrency 5 --out chunk_0.agg
"""
import argparse
import collections
import json
import struct
import sys
import threading
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed

sys.path.insert(0, __import__("os").path.dirname(__import__("os").path.abspath(__file__)))
from scan_chunk import rpc, fetch_logs, parse_log, RPCS, _stats

_lock = threading.Lock()


def aggregate(start, end, concurrency):
    """扫描 [start,end]，返回 addr -> set(cp_hex)。"""
    windows = [(b, min(b + 99, end)) for b in range(start, end + 1, 100)]
    cp = collections.defaultdict(set)
    with ThreadPoolExecutor(max_workers=concurrency) as ex:
        futs = {ex.submit(fetch_logs, a, b): (a, b) for a, b in windows}
        for i, fut in enumerate(as_completed(futs), 1):
            for lg in fut.result():
                r = parse_log(lg)
                if r:
                    a, b = r[0], r[1]
                    cp[a].add(b)
                    cp[b].add(a)
            if i % 500 == 0:
                print(f"  {i}/{len(windows)} windows, {len(cp):,} addrs", flush=True)
    return cp


def write_agg(cp, min_cp, path):
    kept = {a: s for a, s in cp.items() if len(s) >= min_cp}
    with open(path, "wb") as f:
        for a, s in kept.items():
            f.write(bytes.fromhex(a) + struct.pack("<I", len(s)))
            for cp_hex in s:
                f.write(bytes.fromhex(cp_hex))
    return kept


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--start", required=True, help="hex block")
    ap.add_argument("--end", required=True, help="hex block")
    ap.add_argument("--min-cp", type=int, default=40,
                    help="分片内保留阈值；S=20 且全局阈值1000时取40留余量")
    ap.add_argument("--concurrency", type=int, default=5)
    ap.add_argument("--out", required=True, help=".agg 输出路径")
    args = ap.parse_args()

    lo, hi = int(args.start, 16), int(args.end, 16)
    print(f"blocks={lo:#x}~{hi:#x} ({hi-lo+1:,}) min_cp={args.min_cp}", flush=True)
    t0 = time.time()
    cp = aggregate(lo, hi, args.concurrency)
    kept = write_agg(cp, args.min_cp, args.out)
    size_mb = __import__("os").path.getsize(args.out) / 1024 / 1024
    print(f"DONE addrs={len(cp):,} kept={len(kept):,} agg={size_mb:.3f}MB "
          f"{time.time()-t0:.1f}s stats={_stats}", flush=True)


if __name__ == "__main__":
    main()
