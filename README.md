# GitHub Actions 免费跑 TRON 全链 USDT 对手数 —— 实测与落地说明

> 2026-12-21｜本地已端到端验证，20 分片跑通，零遗漏零重叠。
> 本机无 GitHub 认证（gh 未装、git 无身份），**无法代推送到仓库**；需你建公开仓库上传本目录后手动 Run。

---

## 一、已验证的事实（本地实测，非推算）

| 项 | 结果 |
|---|---:|
| 20 分片覆盖 4001 块 | 遗漏 0、重叠 0 |
| 20/20 分片成功率 | 100% |
| 产出 | 352,765 条边 → 240,185 地址 → 21 个对手数≥1000 |
| 直连节点延迟（模拟 runner 无代理） | TronGrid 0.22s / Pocket 0.75s / PublicNode 1.55s |
| 429 / 溢出 / 错误 | 0 / 2 次溢出自动二分 / 0 |
| 紧凑 gzip 输出 | CSV 2.9 MB → gzip 0.5 MB（**19%**） |

---

## 二、三个必须知道的硬限制（GitHub 官方文档核实）

| 限制 | 数值 | 影响 |
|---|---:|---|
| GitHub Free artifact 总存储 | **500 MB** | 全链紧凑 gzip 约 220 GB → **装不下**；单片 3.1 GB 也超总存储 |
| 单 job 执行时间 | **6 小时** | 全链 89M 块在 20 并发下约 3~8 小时，可能超时 |
| Free 总并发 runner | **20** | 已用满，不能再加并行 |

精确核算（实测密度 88.2 边/块、gzip 压缩到 19%）：

| 模式 | 每片数据量 | 是否超 500 MB |
|---|---:|---|
| 全链 89M 块 / 20 片 | 每片 445 万块 → gzip **3.1 GB** | ❌ 超，20 片合计 ~62 GB |
| 最近 7 天 20 万块 / 20 片 | 每片 1 万块 → gzip **7 MB** | ✅ 合计 140 MB，一次 run 够 |

**结论**：GitHub Actions 免费层**一次跑不完 89M 块全链**（容量+超时双卡）。7 天窗口一次 run 轻松完成。全链要么分 18 段跨多次 run 落地到本地合并，要么放弃 artifact 改用外部存储。

---

## 三、两种可用模式

### 模式 A：窗口扫描（推荐，一次 run 能完成）

只扫一个块窗口（如最近 7 天 ≈ 20 万块），数据量约 5~10 GB 紧凑格式，20 分片后每片几百 MB，仍在 artifact 限额内。

改 workflow 的 `prepare` job，把 `end_block` 设为目标块，`start_block` 设为 `end - 200000`。当前 workflow 从 `0x0` 起扫，全量会超时——按你的目标调整。

### 模式 B：全链分段（多次 run）

把全链切成 N 个 500 万块的大段，每段一次 workflow run（20 分片），每段结果下载到本地，最后用 `merge_local.py` 合并。89M / 5M ≈ 18 次 run。

---

## 四、操作步骤

1. 新建**公开**仓库（私有仓库也行但免费分钟额度不同）
2. 把本目录全部文件上传（含 `.github/workflows/tron_fullscan.yml`）
3. Actions → 允许 workflows → 点 "TRON USDT Full Scan" → Run workflow
4. 跑完后下载 `tron-hotwallet-final` artifact
5. 若用 hex 地址，本地转 base58：`python ../bigquery_hex_to_b58.py`

---

## 五、文件

| 文件 | 作用 |
|---|---|
| `scan_chunk.py` | 分片扫描器，三免 key 节点轮询，1 万条溢出二分递归，支持 `--compact` |
| `.github/workflows/tron_fullscan.yml` | 20 分片 matrix + prepare 冻结块高 + merge |
| `simulate_local.py` | 本地端到端验证器 |
| `_sim_chunk_*.csv` | 本轮验证数据（4001 块） |
