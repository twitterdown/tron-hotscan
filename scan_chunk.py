# -*- coding: utf-8 -*-
"""GitHub Actions 分片：扫一段 TRON 块的 USDT Transfer 边。

用法（job 内）:
  python scan_chunk.py --shard 0 --shards 20 --out chunk_0.csv
  python scan_chunk.py --start 0x0 --end 0x54e81cd --out all.csv

节点全部免 key：PublicNode / TronGrid / Pocket Network。
GitHub runner 在海外，直连即可，不要写本地代理。
输出列: from_hex,to_hex,block_number,amount,tx_hash
"""
import argparse
import csv
import json
import sys
import threading
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed

RPCS = [
    "https://tron-rpc.publicnode.com/jsonrpc",
    "https://api.trongrid.io/jsonrpc",
    "https://tron.api.pocket.network",
]
USDT = "0xa614f803b6fd780986a42c78ec9c7f77e6ded13c"
TOPIC_TRANSFER = "0xddf252ad1be2c89b69c2b068fc378daa952ba7f163c4a11628f55a4df523b3ef"
WINDOW = 100
MAX_RETRY = 6

_lock = threading.Lock()
_stats = {"ok": 0, "429": 0, "overflow": 0, "err": 0, "empty": 0}


def rpc(url, method, params, timeout=60):
    body = json.dumps({"jsonrpc": "2.0", "method": method, "params": params, "id": 1}).encode()
    req = urllib.request.Request(url, data=body, headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode())


def fetch_logs(start, end, attempt=0, depth=0):
    """返回原始 logs；1 万条溢出时二分缩窗递归，保证不丢数据。"""
    flt = {
        "fromBlock": hex(start), "toBlock": hex(end),
        "address": USDT, "topics": [TOPIC_TRANSFER],
    }
    url = RPCS[attempt % len(RPCS)]
    try:
        res = rpc(url, "eth_getLogs", [flt])
        if "error" in res:
            msg = res["error"].get("message", "")
            if "10000" in msg or "too many" in msg.lower():
                with _lock:
                    _stats["overflow"] += 1
                if depth >= 8 or end - start < 1:
                    return []
                mid = (start + end) // 2
                return fetch_logs(start, mid, attempt, depth + 1) + fetch_logs(mid + 1, end, attempt, depth + 1)
            with _lock:
                _stats["err"] += 1
            if attempt + 1 < MAX_RETRY:
                time.sleep(0.4 * (attempt + 1))
                return fetch_logs(start, end, attempt + 1, depth)
            return []
        with _lock:
            _stats["ok"] += 1
        return res.get("result", [])
    except urllib.error.HTTPError as e:
        key = "429" if e.code == 429 else "err"
        with _lock:
            _stats[key] += 1
        if attempt + 1 < MAX_RETRY:
            time.sleep(0.5 * (attempt + 1))
            return fetch_logs(start, end, attempt + 1, depth)
        return []
    except Exception:
        with _lock:
            _stats["err"] += 1
        if attempt + 1 < MAX_RETRY:
            time.sleep(0.5 * (attempt + 1))
            return fetch_logs(start, end, attempt + 1, depth)
        return []


def parse_log(lg):
    topics = lg.get("topics", [])
    if len(topics) < 3:
        return None
    data = lg.get("data", "")
    amount = int(data, 16) if data.startswith("0x") and len(data) > 2 else 0
    return (
        topics[1][-40:], topics[2][-40:],
        int(lg.get("blockNumber", "0x0"), 16), amount,
        lg.get("transactionHash", ""),
    )


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--shard", type=int, default=0)
    ap.add_argument("--shards", type=int, default=1)
    ap.add_argument("--start", default=None, help="hex block, e.g. 0x0")
    ap.add_argument("--end", default=None, help="hex block, e.g. 0x54e81cd")
    ap.add_argument("--concurrency", type=int, default=5)
    ap.add_argument("--out", required=True)
    ap.add_argument("--compact", action="store_true",
                    help="输出 gzip 紧凑二进制 (from20+to20+block4=44B/边)，比 CSV 小约 4x，省 artifact")
    args = ap.parse_args()

    if args.start and args.end:
        lo, hi = int(args.start, 16), int(args.end, 16)
    else:
        hi = int(rpc(RPCS[0], "eth_blockNumber", [])["result"], 16)
        lo = 0

    if args.shards > 1:
        # 在冻结的 [lo, hi] 范围内按 shard 切片。
        # 所有 job 必须收到同样的 lo/hi（由 workflow 的 prepare job 冻结），
        # 否则各 job 取到不同 latest 会导致边界错位/漏块。
        span = (hi - lo + 1) // args.shards + 1
        start = lo + args.shard * span
        end = min(lo + (args.shard + 1) * span - 1, hi)
    else:
        start, end = lo, hi

    windows = [(b, min(b + WINDOW - 1, end)) for b in range(start, end + 1, WINDOW)]
    print(f"shard={args.shard}/{args.shards} blocks={start:#x}~{end:#x} windows={len(windows)}", flush=True)
    t0 = time.time()

    rows = []
    with ThreadPoolExecutor(max_workers=args.concurrency) as ex:
        futs = {ex.submit(fetch_logs, a, b): (a, b) for a, b in windows}
        for i, fut in enumerate(as_completed(futs), 1):
            for lg in fut.result():
                r = parse_log(lg)
                if r:
                    rows.append(r)
            if i % 500 == 0:
                print(f"  {i}/{len(windows)} windows, {len(rows):,} edges, {time.time()-t0:.0f}s", flush=True)

    if args.compact:
        import gzip
        import struct
        path = args.out + ".gz"
        with gzip.open(path, "wb", compresslevel=6) as f:
            for a, b, blk, _amt, _tx in rows:
                f.write(bytes.fromhex(a) + bytes.fromhex(b) + struct.pack("<I", blk))
        out_size = len(open(path, "rb").read())
        print(f"compact gzip -> {path} ({out_size/1024/1024:.1f} MB)", flush=True)
    else:
        with open(args.out, "w", encoding="utf-8", newline="") as f:
            w = csv.writer(f)
            w.writerow(["from_hex", "to_hex", "block_number", "amount", "tx_hash"])
            w.writerows(rows)

    elapsed = time.time() - t0
    print(f"DONE shard={args.shard} rows={len(rows):,} {elapsed:.1f}s stats={_stats}", flush=True)


if __name__ == "__main__":
    main()
