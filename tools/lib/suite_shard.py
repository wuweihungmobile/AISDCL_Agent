"""tools/lib/suite_shard.py — `tools/run_root_unittests.py` 的跨機分片（DEF-200-593）。

WHY：windows-compat-ci 的 tools/tests 步驟在 4 核 runner 上要 45 分鐘以上（總工作量約
10,294 s、多 CPU 已吃滿），整支 workflow 逼近 `timeout-minutes: 60`。單機再怎麼平行都吃不到
多台 runner 的核數，故把「派工單位」切成 N 片、各片跑在各自的 runner 上。**不減任何測試、
不放寬任何門檻**：全集級的守門（`MIN_TESTS`、收集面盤存／缺口、discovery 佔位測試）每片都
對全集做；全集級的 skip 判準（天花板、M6 id 集合、豁免表 stale）在分片下無法成立，改由
`tools/shard_census.py` 對各片留下的紀錄**合併後**判（CI 的彙總 job；本機未分片時仍照舊在
runner 內判）。

介面（環境變數，不加旗標：`run_root_unittests.py` 的 CLI 契約是零旗標）：
  AUTOSDD_TEST_SHARD=i/N      只跑第 i 片（1 起算、共 N 片）；未設＝現行行為逐字不變。
  AUTOSDD_TEST_SHARD_OUT=dir  分片模式下，該片跑完把紀錄寫成 `shard-<i>-of-<N>.json`。

切分必須**確定性**（各片在不同機器上各自算、結果必須完全一致，否則聯集≠全集）：
  ① 只對**靜態派工單位**切（`dispatch_granularity.suite_dispatch_units`：人工白名單，
     與計時快取、worker 數無關）；片內再各自做自動細分（只會把單位拆成子單位，不跨片）。
  ② 權重只用 git 追蹤的種子檔，**不讀本機活體快取**（各機活體快取不同 ⇒ 切分不一致）。
  ③ LPT（權重遞減、同權重以單位鍵字典序破平手），貪婪塞進目前總量最小的片（同量取編號小者）；
     單位權重在單位內（子鍵加總、按比例分攤、平均值）以浮點算完後立刻取整數毫秒，跨單位的
     負載加總一律用整數，避免跨單位浮點加總順序造成跨平台差異。
  ④ 種子沒有的單位：先看子鍵（類別級鍵）加總、再看母模組鍵按測試數比例分攤、最後用種子
     自己的「秒／測試」平均乘測試數（種子全空則 1.0）——全部由（單位集合、種子檔）決定。

量測（實測分鐘）：種子推估的秒數只有上限、沒有人看**實際**跑了幾分鐘，等到真的超過
GitHub 的 job 上限時那次 run 已被取消（事後才知道就來不及加片）。故每片跑完把實測秒數寫進
紀錄（`seconds`），彙總時與該平台 job 的 `timeout-minutes` 比，到 `WARN_PCT`（75%）就印
警告——**只警告、不讓 CI 變紅**（逼近上限不是壞掉，是「該加一片」的訊號）。
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import sys
import time
import unittest
from pathlib import Path

import dispatch_granularity
import parallel_timing_cache

ENV = "AUTOSDD_TEST_SHARD"
ENV_OUT = "AUTOSDD_TEST_SHARD_OUT"
_SPEC_RE = re.compile(r"([1-9][0-9]*)/([1-9][0-9]*)")
#: 「缺片」類 problems 的開頭字樣（`merge_records` 以此組字、`ciwait.capacity` 以此比對）。
#: WHY：某片因 GitHub 雲端容量沒拿到 runner 而取消時，彙總 job 只會看到這三類（紀錄不完整／
#: 聯集≠全集／沒有任何紀錄），那是**容量取消的衍生失敗**而非程式紅；兩端若各寫一份字面，
#: 一邊改字另一邊就靜默把衍生失敗當真紅（或反過來把真紅吸收成容量）。真 log 凍結夾具＝
#: tools/tests/fixtures/ciwait/run48110959155_attempt1_aggregate_logfailed.txt
#: （TCS-Autopilot §9.7 U-3）。
MISSING_SHARD_PREFIXES: tuple[str, ...] = (
    "分片紀錄不完整或 N 不一致", "各片聯集 ≠ 全集", "沒有任何分片紀錄")
#: `shard_census` 印問題清單的標頭與逐行前綴（`ciwait.capacity` 由此剖析彙總 job 的 log）。
SELFCHECK_HEADER_PREFIX = "❌ 分片機制自檢失敗"
PROBLEM_LINE_PREFIX = "   - "
#: 本次 `restrict()` 的結果（供 `record()` 寫紀錄）；`None`＝未分片或不是真實樹。
_LAST: dict | None = None
#: 分片**實測**分鐘數的提早警告線（占該平台 job 上限的百分比）。
#: WHY 這條線是「提早提醒」而不是門檻：只有種子推估秒數有上限，沒有人看**實際**跑了幾分鐘，
#: 等到真的超過 GitHub 的 job 上限時，那次 run 已被取消——事後才知道就來不及加片了。這裡在
#: 75% 就出聲，讓人還能加一片（`matrix.shard` 加一項即可）；**只警告、不讓 CI 變紅**：
#: 逼近上限不是壞掉，是「該加片了」的訊號。
WARN_PCT = 75
#: 分片平台（`sys.platform` 值）→ 該平台的分片 workflow 檔（`timeout-minutes` 的來源）。
SHARD_WORKFLOWS: dict[str, str] = {
    "win32": "windows-compat-ci.yml",
    "darwin": "macos-compat-ci.yml",
    "linux": "root-infra-ci.yml",
}
#: workflow 裡的 job 開頭行：縮排兩格、key 以冒號結尾。`on:` 底下的事件名也是這個形狀，
#: 但事件名底下不會有 `AUTOSDD_TEST_SHARD`，故不會誤判（兩者都不影響取到的那一段）。
_JOB_HEAD_RE = re.compile(r"^  [\w-]+:\s*$")
#: 帶分片變數的那一行（縮排過、key 是 `AUTOSDD_TEST_SHARD`）；註解行不會命中（`#` 在 key 前）。
_SHARD_ENV_RE = re.compile(r"^\s+AUTOSDD_TEST_SHARD:")
#: job 層的 `timeout-minutes`（縮排四格；行尾可能有註解）。
_TIMEOUT_RE = re.compile(r"^    timeout-minutes:\s*(\d+)")


def parse(raw: str | None) -> tuple[int, int] | None:
    """`"i/N"` → `(i, N)`；未設或空字串 → `None`（＝不分片）；其餘格式／越界一律
    `ValueError`（fail-loud：寫錯的分片參數若靜默退回「全跑」，三片各跑全集只是浪費，
    但若退回「不跑」就是假綠，故兩個方向都不准默默處理）。"""
    if raw is None or raw == "":
        return None
    m = _SPEC_RE.fullmatch(raw)
    if m is None or int(m.group(1)) > int(m.group(2)):
        raise ValueError(
            f"{ENV}={raw!r} 格式錯誤：須為 i/N（1 <= i <= N，例如 2/3）")
    return int(m.group(1)), int(m.group(2))


def is_sharded() -> bool:
    """本行程目前是否處於「真實樹且分片中」（`restrict()` 已落 `_LAST`）。"""
    return _LAST is not None


def spec_problem() -> bool:
    """`main()` 的早退判準：分片參數格式錯誤 → 印 ❌ 並回 True（呼叫端 `_bail`）。"""
    try:
        parse(os.environ.get(ENV))
    except ValueError as exc:
        import sys
        print(f"❌ {exc}", file=sys.stderr)
        return True
    return False


def _weights(units: dict[str, int], hints: dict[str, float]) -> dict[str, int]:
    """單位 → 權重（整數毫秒）；見檔頭 ④。"""
    known = [k for k in units if k in hints]
    n_known = sum(units[k] for k in known)
    mean = (sum(hints[k] for k in known) / n_known) if n_known else 1.0
    module_total: dict[str, int] = {}
    for k, n in units.items():
        module_total[k.split(".", 1)[0]] = module_total.get(k.split(".", 1)[0], 0) + n
    out: dict[str, int] = {}
    for k, n in units.items():
        if k in hints:
            sec = hints[k]
        else:
            kids = [h for h in hints if h.startswith(k + ".")]
            minimal = [h for h in kids if not any(h.startswith(o + ".") for o in kids)]
            mod = k.split(".", 1)[0]
            if minimal:
                sec = sum(hints[h] for h in minimal)
            elif mod in hints and mod != k:
                sec = hints[mod] * n / module_total[mod]
            else:
                sec = mean * n
        out[k] = max(1, round(sec * 1000))
    return out


def plan(units: dict[str, int], n: int, hints: dict[str, float] | None = None) -> dict[str, int]:
    """單位 → 片號（1 起算）；純函式，輸入相同則輸出相同。`hints=None`＝讀種子檔。"""
    if hints is None:
        hints = parallel_timing_cache.read_json(parallel_timing_cache.SEED_PATH)
    weight = _weights(units, hints)
    load = [0] * n
    out: dict[str, int] = {}
    for key in sorted(units, key=lambda k: (-weight[k], k)):
        idx = min(range(n), key=lambda s: (load[s], s))
        load[idx] += weight[key]
        out[key] = idx + 1
    return out


def plan_digest(assignment: dict[str, int]) -> str:
    blob = "\n".join(f"{k}\t{v}" for k, v in sorted(assignment.items()))
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()[:12]


def _flatten(suite: unittest.TestSuite) -> list[unittest.TestCase]:
    out: list[unittest.TestCase] = []
    for item in suite:
        out.extend(_flatten(item) if isinstance(item, unittest.TestSuite) else [item])
    return out


def restrict(
    suite: unittest.TestSuite, start_dir: Path, real_dir: Path,
) -> tuple[unittest.TestSuite, int]:
    """`run_with_floor` 的接線點：回 `(本片的 suite, 本片應跑測試數)`。

    未設 `AUTOSDD_TEST_SHARD` 或 `start_dir` 不是真實 `tools/tests`（單元測試餵的合成樹）
    ⇒ 原 suite 與其全數測試數，行為與修前逐字相同。分片模式下回的 suite 只含本片的測試，
    之後的自動細分、`known_ids` 以外的所有執行端邏輯都只看到本片（全集級守門須在呼叫本函式
    **之前**做完，`run_with_floor` 的順序即如此）。"""
    global _LAST
    _LAST = None
    tests = _flatten(suite)
    spec = parse(os.environ.get(ENV))
    if spec is None or start_dir.resolve() != real_dir.resolve():
        return suite, len(tests)
    idx, total = spec
    units = dispatch_granularity.suite_dispatch_units(tests)
    assignment = plan(units, total)
    mine = [t for t in tests if assignment[dispatch_granularity.dispatch_key(t)] == idx]
    if not mine:
        raise ValueError(f"{ENV}={idx}/{total}：本片沒有任何測試（分片數超過派工單位數？）")
    _LAST = {"shard": [idx, total], "plan_sha": plan_digest(assignment),
             "planned_ids": sorted(t.id() for t in mine),
             # 實測用：這一片真正開始跑的時刻（單調時鐘，不受系統時間調整影響）。
             "started": time.monotonic()}
    print(f"[suite_shard] 本片 {idx}/{total}：{len(mine)}／{len(tests)} 支測試、"
          f"{sum(1 for v in assignment.values() if v == idx)}／{len(units)} 個派工單位"
          f"（plan_sha={_LAST['plan_sha']}）")
    return unittest.TestSuite(mine), len(mine)


def record(ran: int, result: unittest.TestResult) -> int:
    """跑完後呼叫；分片模式且設了 `AUTOSDD_TEST_SHARD_OUT` 時落該片紀錄（供彙總判準）。
    原樣回傳 `ran`，讓呼叫端可直接嵌在 `report_execution_gap(...)` 的參數位。"""
    out = os.environ.get(ENV_OUT)
    if _LAST is not None and out:
        import skip_runtime_report
        # platform＝本片實際跑的 OS：彙總 job 可在別的 OS 跑，剖面鍵須取自紀錄（OI-20261217-029）
        body = dict(_LAST, tests_run=result.testsRun, platform=sys.platform,
                    skipped=[list(s) for s in skip_runtime_report.all_skips(result)])
        # `started` 只是量測用的起點，不進 JSON（紀錄檔是跨機傳遞的產物，只留可解讀的欄位）；
        # 換成「這一片實際跑了幾秒」——彙總時拿它跟平台上限比，逼近就提早警告。
        started = body.pop("started", None)
        body["seconds"] = (round(time.monotonic() - started, 1)
                           if isinstance(started, (int, float)) and not isinstance(started, bool)
                           else None)
        path = Path(out) / f"shard-{_LAST['shard'][0]}-of-{_LAST['shard'][1]}.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(body, ensure_ascii=False), encoding="utf-8")
        print(f"[suite_shard] 分片紀錄已落檔：{path}")
    return ran


def _shard_no(rec: dict) -> int:
    """紀錄裡的片號（1 起算）；缺欄位時點名錯誤（要能點名「是哪一片」）。"""
    shard = rec.get("shard")
    if isinstance(shard, (list, tuple)) and shard:
        return int(shard[0])
    if isinstance(shard, int) and not isinstance(shard, bool):
        return shard
    raise ValueError(f"分片紀錄缺 shard 欄位（無法點名是哪一片）：{rec!r}")


def budget(records: list[dict], limit_min: float) -> dict:
    """各片**實測**秒數 vs 該平台 job 上限（分鐘）→ 最重片與占比。純函式。

    `records` ＝各片落下的紀錄（每筆含 `shard` 與 `seconds`）。回
    `{"heaviest": 片號, "minutes": 最重片分鐘, "limit": limit_min, "pct": 百分比,
    "warn": pct >= WARN_PCT}`。任一片缺 `seconds` 或不是數字 ⇒ `ValueError`（點名片號）：
    缺實測值**不能**當 0——那會把「量不到」說成「跑得很快」，正好掩掉要提醒的情況。
    """
    if not records:
        raise ValueError("沒有任何分片紀錄")
    if isinstance(limit_min, bool) or not isinstance(limit_min, (int, float)) or limit_min <= 0:
        raise ValueError(f"時間上限必須是正數：{limit_min!r}")
    best_sec: float | None = None
    heaviest = 0
    for rec in records:
        no = _shard_no(rec)
        secs = rec.get("seconds")
        if isinstance(secs, bool) or not isinstance(secs, (int, float)):
            raise ValueError(f"片 {no} 的紀錄缺 seconds 欄位或不是數字：{secs!r}")
        if best_sec is None or secs > best_sec or (secs == best_sec and no < heaviest):
            best_sec, heaviest = secs, no
    minutes = round(best_sec / 60.0, 1)
    pct = int(best_sec / 60.0 / limit_min * 100.0 + 0.5)  # 四捨五入到整數百分比
    return {"heaviest": heaviest, "minutes": minutes, "limit": limit_min,
            "pct": pct, "warn": pct >= WARN_PCT}


def job_limit_minutes(workflow_text: str) -> int:
    r"""從 workflow 文字取出「帶 `AUTOSDD_TEST_SHARD` 的那個 job」的 `timeout-minutes`。

    不准用 PyYAML（彙總那台機器要能零相依跑這段判準），故以縮排解析：job 是縮排兩格、
    以冒號結尾的行（`^  [\w-]+:\s*$`）；切成一段一段，找出含 `AUTOSDD_TEST_SHARD:` 的
    那一段，再取段內縮排四格的 `timeout-minutes: <數字>`（行尾可能有註解）。找不到、
    或找到不只一段 ⇒ `ValueError`（說明原因）：不只一段＝分片變數被設在不只一個 job
    （某步於是悄悄只跑一片），上限也就無從判斷。
    """
    lines = workflow_text.splitlines()
    heads = [i for i, ln in enumerate(lines) if _JOB_HEAD_RE.match(ln)]
    segments: list[list[str]] = []
    for idx, start in enumerate(heads):
        end = heads[idx + 1] if idx + 1 < len(heads) else len(lines)
        seg = lines[start:end]
        if any(_SHARD_ENV_RE.match(ln) for ln in seg):
            segments.append(seg)
    if not segments:
        raise ValueError("workflow 內找不到帶 AUTOSDD_TEST_SHARD 的 job（時間上限無從得知）")
    if len(segments) > 1:
        raise ValueError(f"workflow 內有 {len(segments)} 段帶 AUTOSDD_TEST_SHARD"
                         "（分片變數應只在分片 job 設定）")
    for ln in segments[0]:
        m = _TIMEOUT_RE.match(ln)
        if m:
            return int(m.group(1))
    raise ValueError("帶 AUTOSDD_TEST_SHARD 的 job 沒有 timeout-minutes")


def judge(fn, empty, *args, **kwargs):
    """分片模式下**無法成立**的全集級判準（skip 天花板、M6 id 集合、豁免表 stale）：
    不分片 ⇒ 照舊呼叫 `fn`；分片 ⇒ 只印一行說明並回 `empty`（判準改由彙總 job 對合併後
    的紀錄判，見 `tools/shard_census.py`）。只有「真實樹且分片中」才延後，合成樹照判。"""
    if _LAST is None:
        return fn(*args, **kwargs)
    print(f"[suite_shard] {getattr(fn, '__name__', fn)}：全集級判準，分片模式下延後到彙總步驟"
          "（tools/shard_census.py）")
    return empty


def merge_records(directory: Path, tests: list[unittest.TestCase]):
    """彙總 job 用：讀 `directory` 下全部分片紀錄 → `(合併 result, problems)`。

    problems 非空 ⇒ 呼叫端必須 rc=1：缺片、片數不一致、切分摘要與本機重算不符、各片計畫
    測試集合有交集、或聯集≠全集（＝分片機制本身壞了，這是它存在的**前提**，不是附帶檢查）。

    前提（F4）：呼叫端的 discovery 必須與各片**同條件**（同一份 checkout 深度、同一組第三方
    相依）；`tests` 若因環境而異，重算的摘要與全集 id 就與各片不同 ⇒ 假紅（不是假綠）。CI 彙總
    job 的對齊由 test_suite_shard.py::CensusJobMatchesShardCollectionConditionsTest 機械鎖住。"""
    import parallel_shard
    recs = [json.loads(p.read_text(encoding="utf-8"))
            for p in sorted(Path(directory).glob("shard-*-of-*.json"))]
    problems: list[str] = []
    if not recs:
        return None, [f"{MISSING_SHARD_PREFIXES[2]}：{directory}（shard-*-of-*.json）"]
    total = recs[0]["shard"][1]
    got = sorted(r["shard"][0] for r in recs)
    if any(r["shard"][1] != total for r in recs) or got != list(range(1, total + 1)):
        problems.append(f"{MISSING_SHARD_PREFIXES[0]}：預期 1..{total}，實得 {got}")
    units = dispatch_granularity.suite_dispatch_units(tests)
    sha = plan_digest(plan(units, total))
    for r in recs:
        if r["plan_sha"] != sha:
            problems.append(f"片 {r['shard']} 的切分摘要 {r['plan_sha']} ≠ 本機重算 {sha}"
                            "（兩邊看到的測試集合或種子檔不同）")
    seen: dict[str, int] = {}
    for r in recs:
        for tid in r["planned_ids"]:
            if tid in seen:
                problems.append(f"{tid} 同時屬於片 {seen[tid]} 與片 {r['shard'][0]}")
            seen[tid] = r["shard"][0]
    full = {t.id() for t in tests}
    if set(seen) != full:
        missing, extra = full - set(seen), set(seen) - full
        problems.append(f"{MISSING_SHARD_PREFIXES[1]}：缺 {len(missing)} 支、多 {len(extra)} 支"
                        f"（例：{sorted(missing)[:3]}）")
    for r in recs:
        # 每片「計畫跑的」與「實際跑的」必須對上（DEF-200-593 P2-2）：分片 runner 自己的
        # `report_execution_gap` 已判一次，這裡是不依賴它的第二道——拿掉那個呼叫，census 仍紅。
        # 與 runner 同一條規則：差額必須能由 class／module 層 fixture 條目（`setUpClass (…)`／
        # `setUpModule (…)`，`_ErrorHolder.id()` 的描述字串）歸因，否則整類測試靜默沒跑。
        gap = len(r["planned_ids"]) - r["tests_run"]
        fixture_lvl = any(str(i).startswith(("setUpClass (", "setUpModule ("))
                          for i, _why in r["skipped"])
        if gap < 0 or (gap > 0 and not fixture_lvl):
            problems.append(f"片 {r['shard']} 計畫 {len(r['planned_ids'])} 支、實跑 "
                            f"{r['tests_run']} 支，差額 {gap} 無 fixture 層條目可歸因")
    # 剖面平台取自紀錄（OI-20261217-029）：彙總 job 跑在哪個 OS 與分片無關（macOS 分片＋ubuntu
    # 彙總，run 50012001015 以 linux 鍵比 macOS skip 集合而假紅）；缺欄位或各片不一致 ⇒ 紅。
    plats = sorted({str(r.get("platform") or "") for r in recs})
    if len(plats) != 1 or not plats[0]:
        problems.append(f"分片紀錄的 platform 缺欄位或各片不一致：{plats}（剖面鍵須取自分片平台）")
    merged = parallel_shard._MergedResult()
    merged.platform = plats[0] if len(plats) == 1 and plats[0] else None
    for r in recs:
        merged.testsRun += r["tests_run"]
        merged.skipped += [(parallel_shard._FixtureStub(i), why) for i, why in r["skipped"]]
    return merged, problems
