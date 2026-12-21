# -*- coding: utf-8 -*-
"""本地模拟 GitHub Actions 分片流程：20 分片扫描 -> 合并 -> 与全范围扫描对比。

验证三件事：
  1. 分片边界无缝无重叠
  2. 分片合并后的边集合 == 单次全范围扫描的边集合
  3. 对手数统计正确

用法（本地需代理）：
  HTTPS_PROXY=http://127.0.0.1:10809 python local_verify.py
"""
import collections
import csv
import os
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import scan_chunk

START = 0x54E0000
END = 0x54E0127          # 296 块，切成 20 片
SHARDS = 20
WORKERS = 5


def shard_bounds(start, latest, shards):
    """分片算法：以 start 为基准均分（与 scan_chunk.py 全链版同构，只是基准不同）。"""
    span = ((latest - start + 1) // shards) + 1
    return [
        (start + i * span, min(start + (i + 1) * span - 1, latest))
        for i in range(shards)
    ]


def scan_range(start, end, workers):
    """把这个块范围切成 100 块窗口并发扫描，返回边 tuple 集合。"""
    windows = [(b, min(b + scan_chunk.WINDOW - 1, end))
               for b in range(start, end + 1, scan_chunk.WINDOW)]
    edges = set()
    with ThreadPoolExecutor(max_workers=workers) as ex:
        futs = [ex.submit(scan_chunk.fetch_logs, a, b) for a, b in windows]
        for fut in as_completed(futs):
            for lg in fut.result():
                r = scan_chunk.parse_log(lg)
                if r:
                    edges.add((r[0], r[1], r[2]))
    return edges


def count_counterparties(edges):
    cp = collections.defaultdict(set)
    for f, t, _ in edges:
        cp[f].add(t)
        cp[t].add(f)
    return cp


def main():
    t0 = time.time()
    bounds = shard_bounds(START, END, SHARDS)

    # 检查分片无缝无重叠
    assert bounds[0][0] == START, f"首片起点错: {bounds[0][0]:#x} != {START:#x}"
    assert bounds[-1][1] == END, f"末片终点错: {bounds[-1][1]:#x} != {END:#x}"
    for i in range(1, len(bounds)):
        assert bounds[i][0] == bounds[i - 1][1] + 1, \
            f"分片 {i} 与 {i-1} 之间有缝: {bounds[i-1][1]:#x} -> {bounds[i][0]:#x}"
    print(f"[OK] 分片边界无缝无重叠: {len(bounds)} 片, {START:#x}~{END:#x}", flush=True)

    # 模拟 workflow: 20 分片各自扫描
    shard_edges = {}
    with ThreadPoolExecutor(max_workers=WORKERS) as ex:
        futs = {ex.submit(scan_range, s, e, 2): i for i, (s, e) in enumerate(bounds)}
        for fut in as_completed(futs):
            i = futs[fut]
            shard_edges[i] = fut.result()
            print(f"  shard {i:2d} {bounds[i][0]:#x}~{bounds[i][1]:#x} edges={len(shard_edges[i]):,}", flush=True)

    merged = set().union(*shard_edges.values())
    print(f"[INFO] 分片合并边数 {len(merged):,} | 耗时 {time.time()-t0:.1f}s", flush=True)

    # 模拟 merge job: 统计对手数
    cp = count_counterparties(merged)
    top = sorted(cp.items(), key=lambda x: -len(x[1]))[:5]
    print(f"[OK] 对手统计: 地址 {len(cp):,} | Top5: "
          + ", ".join(f"{a[:10]}..={len(s)}" for a, s in top), flush=True)

    # 基准: 不分片全范围扫描
    baseline = scan_range(START, END, WORKERS)
    print(f"[INFO] 全范围基准边数 {len(baseline):,}", flush=True)

    only_merge = merged - baseline
    only_base = baseline - merged
    print(f"[VERDICT] 集合一致={merged == baseline} | 分片独有={len(only_merge)} | 基准独有={len(only_base)}")
    if only_merge:
        print("  分片独有样例:", list(only_merge)[:3])
    if only_base:
        print("  基准独有样例:", list(only_base)[:3])
    print(f"总耗时 {time.time()-t0:.1f}s | RPC stats={scan_chunk._stats}")


if __name__ == "__main__":
    main()
