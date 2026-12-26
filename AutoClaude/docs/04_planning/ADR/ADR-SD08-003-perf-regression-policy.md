# ADR-SD08-003：Perf Regression Policy — p95 增量 < 15% + 雙軌採集 + annotation/PR comment 雙通道

| 項目 | 內容 |
|------|------|
| 狀態 | **APPROVED（PM 形式核准 / 場景 A 個人開發 dev 自核 2026-05-18；SD_09 W1 修訂 §2.3 / §2.6 升 samples ≥ 20 — 2026-05-21）** |
| 建立日期 | 2026-05-18 |
| 對應 PM 拍板 | SD_08 PM #6（雙軌：CI nightly + perf machine 季度校準）|
| 提案人 | SD（實作可行性主導）|
| 核准日期 | 2026-05-18（SD_08 W0 T0-ADR3）|
| 修訂歷史 | v1.4（2026-12-26，OI-20261225-008：本機夜間成敗改由同機 A/B 閘決定 → §2.10）；v1.0（2026-05-18，初版）；v1.1（2026-05-21，SD_09 W0 二次/三次 audit S-2 結構性問題 → samples=7 統計噪音必然，升 baseline samples ≥ 20）；v1.3（2026-12-24，OI-20261224-011：CI 阻塞判準改為同機 A/B → §2.8；跨環境未判定不再回 rc=0）；v1.2（2026-09-14，DEF-200-298：baseline 全數由 Windows 本機 nightly 鎖定卻與 ubuntu CI runner 比對，15% 相對門檻在 ~ms 場景對 runner 抖動零鑑別力 → 新增 §2.7 環境 provenance + advisory 分流；同日四方審查 T1 blocking 修復：advisory 分流訂正為「等級照算＋通知強度依等級分流」（原誤把 level 蓋成 advisory 字面、annotation 一律 `::warning::`）；`perf_environment()` CI 判準收窄為只認 `GITHUB_ACTIONS`；DEF-200-300 衛生修補（`.perf_baseline.toml` 寫出強制 LF）同批完成）|

---

## 1. 背景

- AutoClaude 既無 e2e 執行時間 baseline；無回歸告警機制
- **SD 量測警示**：GitHub Actions Ubuntu runner CPU 共享，IO 密集場景（pgvector recall）p95 變異可達 ±50% → 誤報率壓垮開發流程

## 2. 決議

### 2.1 採集環境（雙軌）

| 軌道 | 環境 | 頻率 | 量測場景 | 用途 |
|------|------|------|----------|------|
| **(b) CI nightly** | GitHub Actions ubuntu-latest | 每週一 **02:07 UTC**（與 pg-e2e-nightly 同步；**R14 修訂**：CI-2 額度裁決 2026-07-20 由每日降週頻，每日訊號改由 Windows 本地 nightly perf-baseline stage 承擔；**R16 修訂**：cron 自整點 `0 2 * * 1` 錯開至 `7 2 * * 1`——全倉 8 條 cron 排程原全落在整點/半點且與其他排程精準相撞，DEF-101-226 修復統一錯開避開 GitHub 官方建議的整點/半點延遲風險，相對先後順序不變）| **CPU-bound only**：dry_run 全步驟 / TokenHalt 往返 / decide_correction 單次 | 趨勢監控 + 相對閾值 |
| **(c) perf machine** | 專用機（SD_09 採購評估）| 季度（每 3 個月）| **IO/IO-bound**：pgvector recall@10 + p95 / multi-run resume | 絕對基準 + production SLA |

**禁止**：(a) 本地 dev（無法重現 + 無歷史趨勢）

> **R14 降頻後鎖定權責實況（v1.2 補註）**：CI nightly 降為週頻後，`.perf_baseline.toml` 三場景
> 75 筆歷史事實上全數由 **Windows 本機 nightly**（`run_local_nightly.ps1`）呼叫
> `tools/perf_baseline_lock.py` 鎖定，(b) 表列的 CI nightly 目前只跑量測與比對、未曾實際
> 鎖過 baseline——見 §2.7 environment provenance 分流的背景。

### 2.2 量測場景（4 個核心）

| # | 場景 | 量測檔 | 採集環境 | SLA 目標 |
|---|------|--------|---------|---------|
| 1 | **dry_run 全步驟 e2e**（5 step playbook）| `tests/perf/test_dry_run_e2e.py` | CI nightly | p95 < baseline × 1.15 |
| 2 | **TokenHalt 往返**（halt → /compact → resume）| `tests/perf/test_token_halt_roundtrip.py` | CI nightly | p95 < baseline × 1.15 |
| 3 | **decide_correction 單次**（Minimax → ON_EVENT phase）| `tests/perf/test_decide_correction.py` | CI nightly | p95 < baseline × 1.15 |
| 4 | **pgvector recall@10 + p95**（100 query × 1000 vector）| `tests/perf/test_pgvector_recall_perf.py` | perf machine 季度 | recall ≥ 0.95 + p95 < 50ms |

### 2.3 採集策略（連跑 ≥ 20 次取分位數）

> **v1.1 修訂（2026-05-21 / SD_09 W0 audit S-2）**：
> samples=7 在 Windows + Docker Desktop 環境下 p95 抖動可達 ±80%（c964328 同 commit 不同 run 觀測），
> 統計噪音必然。**升至 samples ≥ 20** 才能寫 baseline / 才能升級判定。
> 採集寬鬆 + 升級嚴格雙軌（W0 P1-G 已落地）：
>   - 採集時 `runs=20`（pytest-benchmark `--benchmark-min-rounds=20`）
>   - `tools/perf_regression_check.py::MIN_BASELINE_SAMPLES=20` 對 < 20 印 warning（不阻塞）
>   - 升級至 baseline lock 必須 `samples ≥ 20` 才可寫入 `.perf_baseline.toml`

```python
# autoclaude/utils/perf_baseline.py
MIN_RUNS = 20  # ADR-SD08-003 v1.1 升級門檻（原 7 → 20）

def measure(scenario: str, runs: int = MIN_RUNS) -> PerfBaseline:
    """連跑 N≥20 次取 p50 / p95 / p99，避免單次抖動。"""
    if runs < MIN_RUNS:
        sys.stderr.write(
            f"::warning::samples={runs} < {MIN_RUNS}; statistical noise high. "
            f"baseline lock 將被拒絕。\n"
        )
    samples = []
    for i in range(runs):
        start = time.perf_counter()
        run_scenario(scenario)
        samples.append((time.perf_counter() - start) * 1000)  # ms
    return PerfBaseline(
        scenario=scenario,
        p50_ms=median(samples),
        p95_ms=percentile(samples, 95),
        p99_ms=percentile(samples, 99),
        samples=runs,
        git_sha=current_sha(),
        captured_at=datetime.now(UTC),
    )
```

### 2.4 告警閾值（p95 增量 < 15%）

| 增量範圍 | 告警等級 | CI 行為 |
|---------|---------|---------|
| **p95 增量 < 10%** | 🟢 通過 | 無動作 |
| **10% ≤ p95 增量 < 15%** | 🟡 警告 | `::warning::` annotation（不阻塞）|
| **p95 增量 ≥ 15%** | 🔴 阻塞 | `::error::` annotation + PR comment + block merge |

> 比題目 (a) 20% 收緊 5% — 為雜訊預留 buffer
>
> **v1.3 適用範圍**：本表的「增量」指同一台機器上 HEAD 相對基準提交的比值（§2.8），不是
> 相對 `.perf_baseline.toml` 固定毫秒。固定毫秒比對在 CI 上做不到本表的 15%，只留給本機
> nightly（`win32-local` 對 `win32-local`）作趨勢提示。

### 2.5 雙通道告警設計

`tools/perf_regression_check.py`（W5 新建）：

```python
# 採 GitHub Actions annotation + PR comment 雙通道
# (1) annotation：CI failure 強制 review（::error::）
# (2) PR comment：詳細 diff 表格 + 歷史趨勢圖連結（gh pr comment）
```

PR comment 範本：

```markdown
## ⚠️ Perf Regression Alert（ADR-SD08-003）

| 場景 | Baseline p95 | Current p95 | 增量 | 狀態 |
|------|--------------|-------------|------|------|
| dry_run_e2e | 1,234 ms | 1,420 ms | +15.1% | 🔴 阻塞 |
| token_halt_roundtrip | 567 ms | 590 ms | +4.1% | 🟢 通過 |
| decide_correction | 123 ms | 145 ms | +17.9% | 🔴 阻塞 |

**Action required**：請檢查 commit `abc1234` 是否引入效能退化；查看 [Trend Chart](link)
```

### 2.6 Baseline 鎖定與更新

> **v1.1 修訂（2026-05-21 / SD_09 W0 S-2）**：每筆 baseline 寫入時必須附 `samples ≥ 20`；
> < 20 由 `tools/perf_baseline_lock.py` 拒絕寫入並印 warning（不阻塞 nightly 流程）。

```toml
# .perf_baseline.toml（W5 末鎖定）
[dry_run_e2e]
p50_ms = 1100.0
p95_ms = 1234.5
p99_ms = 1500.0
samples = 20            # v1.1：必須 ≥ 20
captured_at = "2026-06-15T02:00:00Z"
locked_by = "SD_08 W5 G5"

# 更新規則：
# 1. samples ≥ 20 才可寫入 baseline（W3/W5 採集腳本驗證；< 20 印 ::warning::）
# 2. PR merge 後 main branch nightly 連續 7 次達標即更新
# 3. 重大重構（如 SD_09）後由 W6 收尾任務手動 unlock + recapture
```

### 2.7 環境 provenance 與跨環境比對（advisory，v1.2 / DEF-200-298；分流語意經四方審查 T1 訂正）

- 每筆量測（`measure()`）與每個 baseline section 皆帶 `environment`
  （`f"{sys.platform}-{'ci' if CI env else 'local'}"`，如 `win32-local`／`linux-ci`）。
  `perf_environment()` 的 CI 判準**只認 `GITHUB_ACTIONS`**（本 repo 唯一 CI 是 GitHub
  Actions；通用 `CI` 環境變數在本機 shell 偶然被設上時會把 Windows 本機 nightly 誤標為
  `-ci`，將 lock 歷史一分為二、靜默延誤 re-lock）。
- `perf_regression_check.py`：baseline 與 current **兩者皆有且不同** → 該場景進 advisory
  模式——等級（green/warn/block）**照算不覆蓋**，只是**不計入 block/warn count**；沒有
  判定就不是通過，故有任何未判定場景時 rc=2 而非 0（v1.3，OI-20261224-011；無基線段的
  場景同樣算未判定）。通知強度依「照算等級」分流，而非一律降級：
    - 照算 green → `::notice::scenario=... cross-environment advisory (...) level=PASS`
    - 照算 warn／block → `::warning::title=Perf Advisory::scenario=... delta=... cross-environment advisory (...) level=WARN|BLOCK`
  （兩者皆非 `::error::`）。人類可讀輸出標 `[ADVISORY:PASS|WARN|BLOCK]`；PR comment 該列
  狀態欄寫 `🔵 建議（跨環境，照算=PASS|WARN|BLOCK）`。任一方缺欄位（舊資料）→ 維持既有
  嚴格路徑並印 `::notice::` 說明缺席，不改變既有 rc 語意。
- `perf_baseline_lock.py`：連續達標判定與容忍計算只採計與當次同 environment 的 history
  紀錄（缺欄位舊紀錄視同同環境，不打斷既有觀察期進度）。
- 目的：避免「baseline 由 Windows 本機鎖定、CI 在 ubuntu runner 上比對」這種跨硬體/跨 OS
  比較被誤判為真實 regression（見上方 §2.1 補註）。

### 2.8 CI 阻塞判準：同一台機器的 A/B（v1.3 / OI-20261224-011）

**WHY**：§2.4 的 15% 在 CI 從未成立過。基線是 `win32-local`、CI 是 `linux-ci`，一律走
§2.7 的 advisory——實例：run 50762888570 某場景變慢 206.7% 仍是綠的。改鎖 `linux-ci`
固定基線也不行：13 次週排程（2026-09-28～12-21）的 p95 中位／最大為 decide_correction
2.99／4.26 ms、token_halt 0.75／1.00 ms、dry_run_e2e 6.5／250 ms，以中位數當基線套
15%，13 次中前兩者各誤擋 5 次、dry_run_e2e 誤擋 6 次。

**做法**（`tools/perf_ab_gate.py`，CI job `perf-baseline-nightly`，push／PR／週排程／手動）：

1. 基準提交：PR＝與目標分支的 merge-base；非 main 分支＝與 `origin/main` 的 merge-base；
   main＝**前一個本 job 成功**的提交（紅的提交不會變成基準，退化不會被下一次推送吸收）。
2. 兩側各以 `git archive` 取出，量尺（`tests/perf`、`perf_baseline.py`）一律用 HEAD 版。
3. 交錯多輪（奇偶輪換先後），每輪每側一個新行程；暖身後取樣。
4. 統計量＝每輪各側**最小值**之比，再取各輪**中位數**。
5. 比值 > 1.15 時另量一組確認組，兩組都超過才擋；> 1.10 只警告。
6. 取不到基準、基準跑不起來＝退出碼 3（紅），**不是通過**；HEAD 跑不起來＝退出碼 1。
7. 基準到 HEAD 的受量路徑（`MEASURED_PATHS`）無差異＝兩側同碼：明寫「未量測」並通過，不冒
   誤擋風險（近 85 組相鄰推送只有 4 組動到這些路徑）；週排程不適用，照常量測。

**dry_run_e2e 離群成因**（剖析實測）：首次呼叫的延遲 import（約常態 60 倍）與 checkpoint
的 `fsync`／`replace` 磁碟 I/O。處置：暖身不計、CI 暫存放 tmpfs（`/dev/shm`），三場景
全部納入阻擋。代價：本閘**看不到純磁碟延遲**造成的退化（`fsync` 次數增加只剩系統呼叫
成本），該面仍歸 (c) perf machine。

**門檻來源**（Linux 容器，限 4 核；A/A＝兩側同一份碼；注入＝把一側樣本等比放大）：

每輪每側 15 個樣本、21 輪、兩組確認；下表每格依序為 decide_correction／dry_run_e2e／
token_halt 的「被擋」比率（2026-12-24 實測）：

| 情境 | A/A（誤擋） | +20% | +25% | +30% | +50% |
|---|---|---|---|---|---|
| 安靜（330 輪、289 個滑動窗） | 0／0／0 | 92／81／88% | 100／88／95% | 100／100／100% | 100% |
| 同 4 核另跑 3 個忙迴圈（246 輪、205 窗） | 0／0／0 | 91／61／47% | 100／78／72% | 99／99／96% | 100% |

A/A 單組比值的最大值：安靜 1.079、爭用 1.130（擋線 1.15）。

**誠實的可偵測幅度與邊界**：

- 能主張的最小退化是 **+30%**（≥96%）。+20%～+25% 多半抓得到但不保證；+15% 剛好壓在
  擋線上、抓到不到一半——§2.4 的「≥15% 阻塞」是判定線，不是偵測保證。
- A/A 誤擋：獨立 QA 以真 CLI 逐次獨立執行 330 次（變動背景負載，中度 210、重度 120）誤擋
  0 次，單次閘的 95% 單側上界 0.90%。
- 以上是本機容器的量測，**不是** GitHub hosted runner 的量測；上線後每次執行的原始樣本
  都在 `perf-baseline-<run>` artifact 的 `perf_ab_report.json`，累積後應重算本表。
- 緩慢累積：每次都比「前一個通過」，連續多次 < 15% 的退化不會擋（仍由 §5 季度比對承擔）。
- 刻意接受的效能變化：在 `AutoClaude/.perf_accept.toml` 登記
  `[[accept]]`（`sha`＝已知較慢的提交、`reason`＝理由），之後以它為基準。沒有環境變數
  或旗標可以把本閘關掉。
- main 連紅太久、近期執行中已無可當基準的提交時，同一份登記也是解套途徑（須為 HEAD 祖先）。
- 兩側共用同一套已安裝的依賴：依賴升級造成的退化本閘看不到，歸 §5 季度比對。
- 新增場景或量尺改用基準側沒有的 API 時，基準側跑不起來＝紅；以同一份登記指向引入它的
  提交。

### 2.9 滿載時的超標＝無法比較（OI-20261225-003）

本機固定基線（nightly 的 `perf_regression_check`）在機器被別的工作占住時量到的數字沒有鑑別力。
`tests/perf/conftest.py` 在每支 perf 測試跑前、跑後各量一段 0.5 秒的整機 CPU 占用（本行程睡著，
占用即別人的負載），較大者寫進 `perf_results.json` 的 `host_busy`。占用 ≥ 25% 且照算為 WARN／BLOCK
⇒ 該場景列 advisory（rc=2，不是通過、也不是紅）；占用低於 25% 或量不到 ⇒ 判準不變，真的變慢照紅。
占用 ≥ 25% 的量測不寫入 `.perf_history.jsonl`。判準與量法只住 `tools/perf_host_load.py`；
門檻 15% 與 CI 的 A/B 閘（§2.8）不變。

一直量不到等於沒有守門：nightly 帶 `--streak-file .perf_unmeasured_streak.json`，同一場景連續 3 晚
都是「無法比較」（滿載或跨環境；同一天重跑只算一晚）⇒ 第 3 晚起 rc=1 並印「守門已連續 N 晚量不到」，
量到一次就歸零。解法是找閒置時段重量，或依該環境重建基線。

### 2.10 本機夜間（v1.4 / OI-20261225-008）

**WHY**：Windows 本機夜間（`tools/run_local_nightly.ps1` Stage 3，22:30）原本拿 p95 毫秒數比
`.perf_baseline.toml` 的舊值。`decide_correction` 是 2 ms 量級、只取 20 個樣本，同一提交
`98510d3a` 連三晚量到 3.5／2.4／3.4 ms，常常假紅。

**做法**：同 §2.8 的閘，加旗標 `--local-state .perf_ab_local_base.json`（不進版控，每台機器各記）。

1. stage 成敗只看本閘：0 通過；1 退化、3 無法比較都紅。`perf_results.json` 缺檔照舊紅。
2. pytest 採樣與 `perf_baseline_lock` 照跑（季度趨勢）。`perf_regression_check` 的絕對毫秒比對
   只印不判（rc 寫進 log）——**§2.9 的「連續 3 晚量不到就 rc=1」在本機夜間因此也只印不擋**。
3. 基準＝**上一次本機對打通過的提交**；只有 rc=0 才更新。沒通過的提交記在狀態檔的 `red`
   清單，之後不會從歷史紀錄被撿回來當基準。
4. 狀態檔缺席／指到不存在或非 HEAD 祖先的提交：改取 `.perf_history.jsonl` 最近一筆
   「非 HEAD、是 HEAD 祖先、不在 `red`」的提交，並印明原因。連一筆都沒有＝印明「第一次」、
   記下 HEAD 當下次基準並通過；有祖先提交但全在 `red`＝rc 3。**檔案在卻讀不懂＝rc 3，壞檔原樣留著**：
   `red` 也在裡面，走退路會撿到紅過的提交當基準。出口＝把它改寫成
   `{"commit": "<最近一次確認通過的 40 碼提交>", "red": []}`；直接刪掉等於走退路。
5. 解套與 §2.8 相同：`AutoClaude/.perf_accept.toml` 登記。
6. 上次通過後受量路徑沒變＝「未量測」並通過。量的是**已提交的 HEAD**，不含工作樹未提交的改動
   （舊的絕對值比對量的是工作樹）。

**邊界**：緩慢累積（每晚 < 15%）擋不到，與 §2.8 相同。§2.8 的門檻與偵測率是 Linux 容器量的，
不是 Windows 本機的量測。狀態檔被刪掉時 `red` 清單一併遺失，且本節上線前的歷史紀錄沒有經過任何
閘——兩者都只影響「沒有狀態檔」的那一次選基準。

**macOS**：`run_local_nightly.sh` 沒有效能階段，維持現狀。

## 3. CI Job 草稿（W5 落地；歷史紀錄，現行接線見 §2.8）

`.github/workflows/autoclaude-ci.yml` 新增 `perf-baseline-nightly` job：

```yaml
perf-baseline-nightly:
  name: Perf Baseline (CPU-bound scenarios) - nightly
  runs-on: ubuntu-latest
  timeout-minutes: 30
  if: github.event_name == 'schedule' || github.event_name == 'workflow_dispatch'
  continue-on-error: true  # nightly 警示，不阻塞 main

  steps:
    - name: Checkout
      uses: actions/checkout@v4
      with:
        fetch-depth: 1

    - name: Set up Python 3.11
      uses: actions/setup-python@v5

    - name: Install dependencies
      run: pip install -e ".[dev]"

    - name: Run perf baseline (4 scenarios × 20 runs) — v1.1
      run: |
        python -m pytest tests/perf/ -v --tb=short \
          --benchmark-only \
          --benchmark-min-rounds=20 \
          --benchmark-json=perf_results.json

    - name: Check regression vs baseline
      run: python tools/perf_regression_check.py perf_results.json .perf_baseline.toml

    - name: Upload perf reports
      if: always()
      uses: actions/upload-artifact@v4
      with:
        name: perf-baseline-${{ github.run_id }}
        path: |
          perf_results.json
          perf_*.log
        retention-days: 90  # 季度趨勢分析
```

## 4. 落地 Checklist（W5 task breakdown）

```
[  ] T5-G1 新建 autoclaude/utils/perf_baseline.py（PerfBaseline dataclass + measure() helper）
[  ] T5-G2 新建 tests/perf/test_dry_run_e2e.py（≥ 1 case + pytest-benchmark）
[  ] T5-G3 新建 tests/perf/test_token_halt_roundtrip.py（≥ 1 case）
[  ] T5-G4 新建 tests/perf/test_decide_correction.py（≥ 1 case）
[  ] T5-G5 新建 tests/perf/test_pgvector_recall_perf.py（≥ 1 case，pg_real marker，僅 perf machine 跑）
[  ] T5-G6 新建 tools/perf_regression_check.py（雙通道告警）
[  ] T5-G7 .github/workflows/autoclaude-ci.yml 新增 perf-baseline-nightly job
[  ] T5-G8 首次跑 7 次連續，鎖定 .perf_baseline.toml
[  ] T5-G9 補 tests/contract/test_perf_regression_check.py（≥ 4 case：通過 / 警告 / 阻塞 / 缺 baseline）
[  ] T5-G10 產 docs/06_quality/SD08_Perf_Baseline_Report.md（W5 末，含 4 場景 baseline 數字）
```

## 5. 退化風險緩解（連動 R-SD08-G-1）

| 風險 | 緩解 |
|------|------|
| pgvector p95 在 CI runner 變異 ±50% | pgvector 場景**強制**跑 perf machine（季度校準），CI 僅跑 CPU-bound（dry_run / TokenHalt / decide_correction）|
| 連續多次小幅退化堆積（< 15% 但累計）| 季度 perf machine 校準時與 3 個月前對比，若累計 > 25% 觸發 P1 |
| Perf machine SD_09 才採購，SD_08 無絕對基準 | SD_08 僅做相對閾值；絕對基準等 SD_09 |

## 6. 簽核

| 角色 | 狀態 | 日期 |
|------|------|------|
| SD | ✅ 實作可行性主導 | 2026-05-18 |
| Architect | ✅ 共識（雙軌策略一致）| 2026-05-18 |
| PM | ✅ 形式核准（場景 A 個人開發 dev 自核）| 2026-05-18 |
| QA | ✅ v1.1 修訂（samples ≥ 20）核准 | 2026-05-21 |
| PM | ✅ v1.1 修訂（採集寬鬆 + 升級嚴格雙軌）核准 | 2026-05-21 |

---

**相關文件**：
- [SD_Improving_08.md](../SD_Improving_08.md) v1.0 §6 PM 拍板 #6
