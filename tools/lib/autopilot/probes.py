"""快檢在受測樹直譯器內執行的兩段探針原始碼（`precheck.py` 以 `-c` 呼叫）。"""

# 在受測樹的直譯器內把模組清單展開成派工單位（沿用全套的細分判準，不寫第二套）
PROBE = r"""
import json, sys, unittest
tests, lib = sys.argv[1], sys.argv[2]
sys.path[:0] = [tests, lib]
import dispatch_granularity, parallel_shard, parallel_timing_cache as cache
suite = unittest.TestLoader().loadTestsFromNames(sys.argv[3:])
units = dispatch_granularity.auto_suite_dispatch_units(
    parallel_shard._flatten(suite), parallel_shard.worker_count())
seed = cache.read_json(cache.SEED_PATH)
# 最久的先派（沒量過的當最久）：排到最後會單獨拖長整體牆鐘
print("UNITS=" + json.dumps(sorted(units, key=lambda u: (-seed.get(u, float("inf")), u))))
"""


# 在受測樹的直譯器內呼叫全套 runner 自己的函式。`main()` 多一道開跑前判定而這裡沒接，
# 由測試比對 `main()` 抓出來。
PREFLIGHT = r"""
import os, sys
sys.path.insert(0, sys.argv[1])
import run_root_unittests as R
bad = []
if R.report_min_tests_note_stale_tokens():
    bad.append("MIN_TESTS 取證敘述保鮮自檢")
if R.report_missing_third_party_prereqs() or R.suite_shard.spec_problem():
    bad.append("第三方相依齊備性／分片參數檢查")
bad += R.report_untagged_windows_skip_decorators(R._TESTS_DIR, R._PATTERN)
lib, estimate = os.path.join(sys.argv[1], "lib"), None
if os.path.isfile(os.path.join(lib, "autopilot", "platform_skips.py")):
    # 別平台的略過數要在探索時記下標籤才估得出；匯入失敗照炸，不得悄悄不估
    sys.path.append(lib)
    import parallel_shard
    from lib.autopilot import platform_skips as estimate
    estimate.install()
suite = R.discover_suite(R._TESTS_DIR)
if estimate:
    estimate.uninstall()
count = suite.countTestCases()
if count < R.MIN_TESTS:
    R.report_floor_failure(R._TESTS_DIR, count, R.MIN_TESTS, R.discovery_placeholders(suite),
                           R.missing_third_party_prereqs())
    bad.append(f"MIN_TESTS 下限：{count} < {R.MIN_TESTS}")
gaps = R.collection_gaps(suite, R._TESTS_DIR)
if gaps:
    R.report_collection_gaps(gaps, R._TESTS_DIR)
    bad += [f"收集面缺口：{g}" for g in gaps]
bad += [f"佔位測試：{mid}" for mid, _ in R.report_discovery_placeholders(suite)]
if estimate:
    for name, detail in estimate.problems(parallel_shard._flatten(suite)):
        print(detail)
        bad.append(name)
for line in bad:
    print("PREFLIGHT=" + line)
print("PREFLIGHT_DONE")
"""
