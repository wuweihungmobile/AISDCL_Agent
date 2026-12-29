#!/usr/bin/env python3
"""`.claude/hooks/context_budget_guard.py` ＋ `tools/session_resume_planner.py` 的回歸鎖。

WHY 這支鎖必須有鑑別力（而不只是「有測試」）
--------------------------------------------
本 repo 最大宗的缺陷形態是**鎖存在但沒有鑑別力**（R77 重跑分群：約四成，遠高於
「選錯載具」那一桶）。所以本檔每一條都成對寫：一個控制組（現況應為某值）＋一個
注入組（把被守的性質弄壞 ⇒ 必須紅）。只斷言「現況是對的」會在判準被改壞時照樣綠。

被守的四類性質
--------------
1. **算式**：當前佔用＝`input + cache_creation + cache_read`，`output_tokens`
   **不計**（它是這一則吐出來的量，下一回合才以 input 形式回到 context，重複計會高估）。
2. **window 判定的誠實性**：指定值／推斷值必須分得開，且推斷的保守方向不得被翻過來。
   猜小只是早喊（成本＝一次多餘的 compact），猜大則到 90% 時真實水位已 450%＝根本
   喊不到。方向錯的代價不對稱，所以它是被鎖的性質而不是實作細節。
3. **exit code 契約**（R92 掌舵者裁決 84/94）：<84 靜默 0／≥84 出聲 0／≥94 出聲 2；退化輸入一律 0（fail-open，
   `.claude/settings.json` 記載過的 P0：hook 誤觸會把所有工具硬鎖死）。
4. **去重**：同一門檻同一 session 只喊一次。少了它，≥94% 之後每次工具呼叫都 exit 2，
   而被關掉的守衛比沒有守衛更糟。

為何新增一支檔案而不是併進既有鎖檔：沿革已搬至 CrossPlatform_R127_Guard_Prose_Migration.md。
"""
from __future__ import annotations

import ast
import contextlib
import email.message
import functools
import inspect
import io
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import unittest
import unittest.mock
import urllib.error
import urllib.request
from _temp_scope import tempfile
from dataclasses import replace
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path, PurePosixPath, PureWindowsPath

_REPO_ROOT = Path(__file__).resolve().parents[2]
_HOOK = _REPO_ROOT / ".claude" / "hooks" / "context_budget_guard.py"
_PLANNER = _REPO_ROOT / "tools" / "session_resume_planner.py"
_QUOTA_GATE = _REPO_ROOT / "tools" / "lib" / "quota_gate.py"

sys.path.insert(0, str(_HOOK.parent))
import context_budget_guard as guard  # noqa: E402

# R82／Q2-02：額度水位那把尺整條搬進 `tools/lib/quota_gate.py`（見該檔檔頭）。本檔
# 對它的引用刻意用**裸名 import**——`from lib import quota_gate` 會讓同一份原始碼在
# 同一行程裡有兩個模組物件，於是 monkeypatch 打在其中一個上、受測碼讀的是另一個
# （`ModuleIdentityIsSingleTest` 在守這一條）。
sys.path.insert(0, str(_REPO_ROOT / "tools" / "lib"))
import endurance_env  # noqa: E402  # R96／B-4：持久痕跡居所的 SSOT（不複寫路徑字面）
import harness_feed  # noqa: E402  # R158：`check_lines()` 的空窗出聲測試 round-label-ok
import quota_criteria  # noqa: E402  # R86：判準本體的家（本檔只做斷言）
import quota_gate as qg  # noqa: E402
import quota_messages as qm  # noqa: E402  # R88／LOC-01：人話面與載具參照的家
import quota_meter  # noqa: E402  # R82／HELM-02：`NO_WINDOW` 相等鎖的另一端
import quota_policy  # noqa: E402  # R82：門檻／階梯的唯一的家，本檔不再持有任何數字
import schedule_backend as sb  # noqa: E402  # R83：取證指引的家（見 halt 訊息接線鎖）
import sdd_latest  # noqa: E402  # DEF-200-275 第七輪 D28：現查 AISDLC_SDD LATEST，不寫死版號
import sentinel_lifecycle  # noqa: E402  # R82／HELM-02：哨兵生命週期判準
from _bounded_wait import (  # noqa: E402
    communicate_bounded,
    run_audited,
    run_bounded,
    wait_for_exit,
    wait_until,
)
from _ps_engine import production_engine  # noqa: E402  # R60 E-A-03：5.1 優先（DEF-101-509 判準）

from lib.sessionctl import handoff as HANDOFF  # noqa: E402  # FLK2：FRESH 路交接包的模組圍籬
from lib.sessionctl import ruling_io as RIO  # noqa: E402  # QVD §9：pace_report 搬出 hub


def setUpModule() -> None:  # noqa: N802 — unittest 的固定名稱
    """🔴 整個測試模組**一律不准碰真的排程器**（in-process 這一半；子行程半邊由
    `_isolated_env(real_scheduler=False)` 負責）：`_gate()` 同行程呼叫會走真的
    `quota_halt_actions` → `spawn_sentinel`，在開發機留下一支沒人收的排程。還原動作不掛
    `addModuleCleanup`（巢狀 runner 會提前 flush 而 pin 消失），捕捉原值只做一次；pin 罩住
    `quota_policy.ENV_SPEC` 每一個鍵（理由見 `_pin_sentinel_off`）。R84／DEF-200-350 立案敘事搬至
    Guard_Line_History_2.md〈R186 淨減法搬遷〉§11。  round-label-ok
    """
    global _SENTINEL_PIN_ORIGINAL, _SENTINEL_PIN_CAPTURED, _ENV_SPEC_PIN_ORIGINALS
    if not _SENTINEL_PIN_CAPTURED:
        _SENTINEL_PIN_ORIGINAL = os.environ.get(guard.SENTINEL_OFF_ENV)
        _ENV_SPEC_PIN_ORIGINALS = {s.name: os.environ.get(s.name) for s in quota_policy.ENV_SPEC
                                   if s.name != guard.SENTINEL_OFF_ENV}
        _SENTINEL_PIN_CAPTURED = True
    _pin_sentinel_off()
    unittest.addModuleCleanup(_unpin_sentinel_off)
    _MODULE_FENCES.append(sentinel_lifecycle.fence_enter())  # DEF-200-446：直跑也不碰真實 TEMP


#: DEF-200-446 模組級圍籬的 handle 堆疊：後進先出，因為巢狀 runner 會對本模組的 fixture 再跑
#: 一輪。單一變數會被內層覆寫、外層 handle 失去最後一個參照，`TemporaryDirectory` 的 finalizer
#: 便在模組中途把仍在使用的外層隔離根刪掉（實測 29 支測試的 `mkdtemp` 報 FileNotFoundError）。
_MODULE_FENCES: list[dict] = []

#: `setUpModule` 進來之前 `AUTOSDD_SENTINEL_OFF` 與 `ENV_SPEC` 其餘鍵的值（F-QA-01，只捕捉一次）。
_SENTINEL_PIN_ORIGINAL: str | None = None
_SENTINEL_PIN_CAPTURED = False
_ENV_SPEC_PIN_ORIGINALS: dict[str, str | None] = {}


def _factory_policy_env() -> dict[str, str]:
    """出廠額度政策的 env 表達：`.env.example` 生成物裡有 `attr` 且出廠非空的政策鍵（不手抄）。
    旗標寫空字串≠缺席（`RESUME_OFF_ENV` 以 `is None` 判），故不在此釘。同族：DEF-200-517。"""
    factory = quota_policy.parse_env_text(quota_policy.render_env_example())
    return {s.name: factory[s.name] for s in quota_policy.ENV_SPEC if s.attr and factory[s.name]}


def _pin_sentinel_off() -> None:
    """釘上「不准武裝真排程器」，並拔掉洩漏的**全部** `ENV_SPEC` 鍵——任一政策鍵洩漏
    都會讓本模組 in-process 呼叫（`_gate()`／`pace_report()`）拿到被覆寫的值（F-QA-01）；
    再把出廠政策明寫回去：env 勝 `.env`，開發機上人調過的停機線 98 才動不了門檻斷言。

    冪等 ⇒ 補釘幾次都不會改變語意。
    """
    os.environ[guard.SENTINEL_OFF_ENV] = "1"
    for name in {spec.name for spec in quota_policy.ENV_SPEC} - {guard.SENTINEL_OFF_ENV}:
        os.environ.pop(name, None)
    os.environ.update(_factory_policy_env())
    _pin_handoff_hermetic()


#: FLK2（DEF-200-654）：`handoff.ensure_mechanical` 進模組前的原值（只捕捉一次，巢狀補釘不疊層）。
_HANDOFF_PIN_ORIGINAL = None


def _hermetic_handoff_runner(argv, **kwargs):
    """交接包機械層在本模組只准跑 git（唯讀、與 relay 快照同一面）；其餘一律 rc 127、不起行程。"""
    if isinstance(argv, list) and argv[:1] == ["git"]:
        return HANDOFF.build.default_runner(argv, **kwargs)
    return 127, "FLK2 測試圍籬：本模組不查真排程器", None


def _pin_handoff_hermetic() -> None:
    """FLK2（DEF-200-654）：planner FRESH 選路與 hook 出聲都會呼叫 `handoff.ensure_mechanical`，
    其預設縫會真的跑 `Get-ScheduledTask` 並經 `ruling_io.gather` 用真憑證打額度端點，再把**真讀數**
    寫進本模組共用的圍籬快取；之後 180 秒內每支讀快取的測試都吃到開發機的真週軸。這裡把兩個縫
    換成零副作用版本（排程列舉 rc 127、額度欄只讀快取），交接包其餘欄位照真函式產生。冪等。"""
    global _HANDOFF_PIN_ORIGINAL
    if _HANDOFF_PIN_ORIGINAL is None:
        _HANDOFF_PIN_ORIGINAL = HANDOFF.ensure_mechanical
    HANDOFF.ensure_mechanical = functools.partial(
        _HANDOFF_PIN_ORIGINAL, runner=_hermetic_handoff_runner,
        quota_fn=lambda now: qg.read_quota(now))


def _unpin_handoff_hermetic() -> None:
    """還原 `_pin_handoff_hermetic`；冪等（理由同 `_unpin_sentinel_off`）。"""
    if _HANDOFF_PIN_ORIGINAL is not None:
        HANDOFF.ensure_mechanical = _HANDOFF_PIN_ORIGINAL


def _unpin_sentinel_off() -> None:
    """還原成 `setUpModule` 進來前的值。**冪等**：被 flush 兩次也不會留下錯的值。

    冪等是必要條件不是客氣——`_run_nested_suite` 會在巢狀 runner 沖掉堆疊之後把本函式
    重新掛回去，於是它有可能被登記兩次；讀 `_SENTINEL_PIN_ORIGINAL`／
    `_ENV_SPEC_PIN_ORIGINALS`（而不是閉包裡的某個當下值）讓第二次執行與第一次結果完全相同。
    """
    for name, original in {guard.SENTINEL_OFF_ENV: _SENTINEL_PIN_ORIGINAL,
                           **_ENV_SPEC_PIN_ORIGINALS}.items():
        os.environ.pop(name, None)
        if original is not None:
            os.environ[name] = original
    _unpin_handoff_hermetic()


def _run_nested_suite(suite: unittest.TestSuite) -> unittest.TestResult:
    """跑一個**本模組自己的**巢狀 suite，收尾把 pin 補回去。唯一准起巢狀 runner 的地方。

    機制：巢狀 suite 收尾會走 `_handleModuleTearDown` → `unittest.case.doModuleCleanups()`
    把 `setUpModule` 註冊的還原動作提前執行掉——所以 finally 要補 pin、並把
    `addModuleCleanup` 補掛回去。R84／SA84-01 立案敘事原文＝Resume 證據檔 §L-3.1。
    """
    try:
        return unittest.TextTestRunner(stream=io.StringIO(), verbosity=0).run(suite)
    finally:
        _pin_sentinel_off()
        unittest.addModuleCleanup(_unpin_sentinel_off)


def _gate(payload: dict, event: str = "PreToolUse", active_model: str | None = None) -> int:
    """跑額度閘，且**注入的是 hook 端真正會傳的那五個能力**。

    🔴 R82／Q2-02：閘搬出 hook 之後，「hook 有沒有把正確的東西接上去」變成一個可以
    獨立壞掉的面。所有測試一律走本函式、不自己捏假依賴——捏假的會讓「接線接錯」
    在整套測試裡完全看不見（分母 0 的鎖恆綠，本 repo 判過四成的那一桶）。
    """
    return qg.quota_gate(payload, blocking=guard.BLOCKING_TOOLS,
                         latch_read=guard.announced_latches,
                         latch_write=guard.remember_latch,
                         plan_writer=guard.write_resume_plan,
                         waker=guard.arm_quota_wakeup, event=event, active_model=active_model)


def _usage(inp: int, creation: int, read: int, out: int = 999_999) -> dict:
    """一筆 usage。`output_tokens` 預設給一個很大的值——若有人把它加進算式，
    每一條數字斷言都會當場爆掉（這是刻意的注入設計，不是隨手填的常數）。"""
    return {"input_tokens": inp, "cache_creation_input_tokens": creation,
            "cache_read_input_tokens": read, "output_tokens": out}


def _write_jsonl(path: Path, useds: list[int], *, junk: bool = False,
                 model: str = "claude-test-double-3") -> Path:
    """把每一筆 `used` 寫成一列 assistant 記錄（拆成 2 + 3 + 其餘三個欄位）。
    史料搬至 CrossPlatform_R189_SessionGate_Family_Lock_Audit_Evidence.md〈九-F〉§15。"""
    lines: list[str] = ['{"type":"user","message":{"role":"user"}}']
    for used in useds:
        rec = {"type": "assistant",
               "message": {"model": model, "usage": _usage(2, 3, used - 5)}}
        lines.append(json.dumps(rec, ensure_ascii=False))
    if junk:
        # 逐字稿常有半截尾行（正在寫入時被讀到）＋ 帶 usage 但型別全錯的行。
        lines.insert(1, '{"type":"assistant","message":{"usage":')
        lines.append('{"type":"assistant","message":{"usage":"not-a-dict"}}')
        lines.append('{"type":"assistant","message":{"usage":{"input_tokens":"x"}}}')
    path.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    return path


def _hook_invocations(event: str) -> list[tuple[str, str]]:
    """根 `.claude/settings.json` 內某事件的 `(matcher, 這個 hook 的完整呼叫字串)`。
    史料搬至 CrossPlatform_R189_SessionGate_Family_Lock_Audit_Evidence.md〈九-F〉§16。"""
    return [(str(entry.get("matcher", "")), " ".join(_wiring().hook_entry_argv(hook)))
            for entry in _root_settings().get("hooks", {}).get(event, []) or []
            for hook in entry.get("hooks") or []]


def _root_settings() -> dict:
    return json.loads( (_REPO_ROOT / ".claude" / "settings.json").read_text(encoding="utf-8-sig"))


def _tmpdir(case: unittest.TestCase, prefix: str = "ctxguard-") -> Path:
    """`mkdtemp` ＋ `addCleanup(rmtree)`（DEF-200-260）：暫存目錄在測試結束即回收，不留給 OS。
    `ignore_errors=True`——Windows 上被子行程握住的檔不得讓本體已過的測試轉紅。"""
    path = Path(tempfile.mkdtemp(prefix=prefix))
    case.addCleanup(shutil.rmtree, path, True)
    return path


@contextlib.contextmanager
def _sentinel_off_lifted():
    """暫時解除 `setUpModule` 釘上的 `AUTOSDD_SENTINEL_OFF` pin，供「武裝路徑」測試在**假**
    排程後端上驗證真正的漂移／自癒邏輯——真排程器仍由各測試自己注入的假後端擋住。收尾
    無論如何還原（開發機 shell 常年帶 `AUTOSDD_SENTINEL_OFF=1`，`_unpin_sentinel_off` 還原
    到的原值可能就是 "1"，故本 helper 不能借用它，必須捕捉當下值再還原）。DEF-200-239
    mac 孿生：`quota_escalation._heal_armed_drift` 現在尊重這個 pin（§4-2 第二接縫護欄），
    不解 pin 的話武裝路徑會被 pin 短路而測不到自癒本身。"""
    saved = os.environ.get(guard.SENTINEL_OFF_ENV)
    os.environ.pop(guard.SENTINEL_OFF_ENV, None)
    try:
        yield
    finally:
        if saved is None:
            os.environ.pop(guard.SENTINEL_OFF_ENV, None)
        else:
            os.environ[guard.SENTINEL_OFF_ENV] = saved


def _isolate_trace_dir(case: unittest.TestCase, stack: contextlib.ExitStack) -> None:
    """把 `AUTOSDD_TRACE_DIR` 導到本 case 專屬 tmpdir（除非呼叫端已顯式指定），塞進 `stack`。

    DEF-200-239 測試污染止血：未隔離時 `_resume_tick` 停止次態會經 `settle_window` →
    `record_unattended_outcome` 往開發者真實 `~/.autosdd/traces` 寫一行假結局；實測數字
    已搬至 R86 護欄重釘證據檔 §E。顯式設了 `TRACE_DIR_ENV` 的呼叫端維持不變。"""
    if not os.environ.get(endurance_env.TRACE_DIR_ENV):
        stack.enter_context(unittest.mock.patch.dict(
            os.environ, {endurance_env.TRACE_DIR_ENV: str(_tmpdir(case, "trace-iso-"))}))


#: OI-20261229-003：本類驗無人續跑那條路（預設拒絕另有專測），顯式打開關。
_HEADLESS_ON = unittest.mock.patch.dict(os.environ, {"AUTOSDD_HEADLESS_AUTOSTART": "1"})


class TmpdirHygieneTest(unittest.TestCase):
    """DEF-200-260：本檔的 `tempfile.mkdtemp` 只准出現在 `_tmpdir` 內（AST，非字串搜尋）。

    立案＝R96 實測本檔 `mkdtemp` 61 處、`rmtree` 7 處，其餘全靠 OS 回收；改走 helper 後
    「新站點忘了收」在結構上不可能。
    """

    def test_every_mkdtemp_in_this_module_goes_through_the_helper(self) -> None:
        tree = ast.parse(Path(__file__).read_text(encoding="utf-8"))
        sites = [n.lineno for n in ast.walk(tree)
                 if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
                 and n.func.attr == "mkdtemp"]
        helper = next(n for n in ast.walk(tree)
                      if isinstance(n, ast.FunctionDef) and n.name == "_tmpdir")
        stray = [ln for ln in sites if not helper.lineno <= ln <= helper.end_lineno]
        self.assertEqual(stray, [], f"裸 mkdtemp 站點（不會被 addCleanup 回收）：{stray}")
        self.assertEqual(len(sites), 1, "helper 自己那一處不見了 ⇒ 掃描器空轉")

    def test_the_helper_registers_cleanup(self) -> None:
        """行為驗：掛在另一個 TestCase 上，跑完它的 cleanups 目錄就該不在了。"""
        case = unittest.TestCase()
        path = _tmpdir(case, "hygiene-")
        self.assertTrue(path.is_dir())
        case.doCleanups()
        self.assertFalse(path.exists(), "helper 沒把 rmtree 掛進 addCleanup")


class SchedulerHygieneTest(unittest.TestCase):
    """DEF-200-239 mac 孿生（ADR-XPLAT-015 §4-3(b)）：本檔任一測試函式若**直呼**
    `_sentinel_tick`／`_resume_tick`／`patrol_housekeeping`，必須在同一函式體內隔離排程接縫
    ——否則走到真排程器種 `T-f4b`（今日 5 筆 `bootout_T-f4b.log`＝5 次全套各真種一次）。

    比照 `TmpdirHygieneTest` 走 AST（非字串搜尋）。射程＝兩支 tick 對稱（引用 SSOT
    `SentinelArmingCriterionTest._TICK_FUNCS`，不另寫第二份清單）＋ `patrol_housekeeping`。
    史料搬至 CrossPlatform_R189_SessionGate_Family_Lock_Audit_Evidence.md〈九-F〉§17。"""

    _HEAL_SEAM_TICKS = ("_sentinel_tick", "patrol_housekeeping")
    _HEAL_ISOLATORS = frozenset({"patrol_housekeeping", "_heal_armed_drift"})

    @staticmethod
    def _patched_seams(fn: ast.FunctionDef) -> tuple[bool, set[str]]:
        """`(有沒有 patch sb.select, 被 patch 的 attr 名集合)`——認 `patch.object(obj,'attr')`
        與 `patch('a.b.attr')` 兩形態。"""
        sb_select = False
        attrs: set[str] = set()
        for call in ast.walk(fn):
            if not isinstance(call, ast.Call):
                continue
            func = call.func
            if (isinstance(func, ast.Attribute) and func.attr == "object"
                    and len(call.args) >= 2):
                obj, second = call.args[0], call.args[1]
                objname = (obj.id if isinstance(obj, ast.Name)
                           else obj.attr if isinstance(obj, ast.Attribute) else "")
                if isinstance(second, ast.Constant) and isinstance(second.value, str):
                    attrs.add(second.value)
                    if objname == "sb" and second.value == "select":
                        sb_select = True
            elif ((isinstance(func, ast.Name) and func.id == "patch")
                  or (isinstance(func, ast.Attribute) and func.attr == "patch")):
                if call.args and isinstance(call.args[0], ast.Constant) and isinstance(
                        call.args[0].value, str):
                    dotted = call.args[0].value
                    attrs.add(dotted.rsplit(".", 1)[-1])
                    if dotted.endswith("sb.select") or dotted.endswith(".select"):
                        sb_select = True
        return sb_select, attrs

    @classmethod
    def _violations(cls, tree: ast.AST) -> tuple[int, list[tuple[int, str, str]]]:
        """回 `(掃到的 tick 直呼站點數, 違規清單 [(行號, tick, 所在函式名)])`。"""
        tick_funcs = SentinelArmingCriterionTest._TICK_FUNCS
        hygiene_ticks = set(tick_funcs) | {"patrol_housekeeping"}
        sched_seams = (set(SentinelArmingCriterionTest._TICK_DISPOSALS)
                       | {"register_endurance", "_arm_sentinel"})
        funcs = [n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef)]

        def enclosing(lineno: int) -> ast.FunctionDef | None:
            best = None
            for fn in funcs:
                if fn.lineno <= lineno <= fn.end_lineno and (
                        best is None or fn.lineno > best.lineno):
                    best = fn
            return best

        checked = 0
        violations: list[tuple[int, str, str]] = []
        for node in ast.walk(tree):
            if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                    and node.func.attr in hygiene_ticks):
                continue
            fn = enclosing(node.lineno)
            if fn is None:
                continue
            checked += 1
            sb_select, attrs = cls._patched_seams(fn)
            if node.func.attr in cls._HEAL_SEAM_TICKS:
                ok = sb_select or bool(cls._HEAL_ISOLATORS & attrs)
            else:  # _resume_tick：第一接縫，任一排程接縫被 patch 即隔離
                ok = sb_select or bool(sched_seams & attrs)
            if not ok:
                violations.append((node.lineno, node.func.attr, fn.name))
        return checked, violations

    def test_every_direct_tick_call_isolates_the_scheduler(self) -> None:
        tree = ast.parse(Path(__file__).read_text(encoding="utf-8"))
        checked, violations = self._violations(tree)
        self.assertGreaterEqual(checked, 10, f"只掃到 {checked} 個 tick 直呼站點 ⇒ 分母塌了")
        self.assertEqual(
            violations, [],
            "有測試直呼 tick 卻沒隔離排程接縫（會種真 job）："
            + "; ".join(f"L{ln} {tick} in {name}" for ln, tick, name in violations))

    def test_a_resume_tick_call_that_patches_no_scheduler_seam_is_red(self) -> None:
        """紅綠自證①：`_resume_tick` 站點只 patch 非排程接縫（`probe_quota`）⇒ 必判紅。"""
        src = ("import unittest\n"
               "class T(unittest.TestCase):\n"
               "    def test_x(self):\n"
               "        with unittest.mock.patch.object("
               "planner, 'probe_quota', lambda *_a, **_k: {}):\n"
               "            planner._resume_tick(args)\n")
        checked, violations = self._violations(ast.parse(src))
        self.assertEqual(checked, 1)
        self.assertEqual([v[1] for v in violations], ["_resume_tick"],
                         "只 patch probe、不 patch 任何排程接縫的 _resume_tick 站點沒被判紅")

    def test_a_sentinel_tick_that_only_patches_the_arm_entry_is_red(self) -> None:
        """紅綠自證②（不對稱判準的核心）：`_sentinel_tick` 只 patch `register_endurance`
        （第一接縫的 arm 進入點）**不夠**——第二接縫 `_heal_armed_drift` 直呼 `select().arm`
        繞過它 ⇒ 必判紅（這正是 :4854 修前的形態，`:4816` 同形卻因走 `_resume_tick` 而合規）。"""
        arm_only = ("import unittest\n"
                    "class T(unittest.TestCase):\n"
                    "    def test_x(self):\n"
                    "        with unittest.mock.patch.object(planner, 'register_endurance',\n"
                    "                                        lambda *a, **k: (0, 'c')):\n"
                    "            planner._sentinel_tick(args)\n")
        _c, violations = self._violations(ast.parse(arm_only))
        self.assertEqual([v[1] for v in violations], ["_sentinel_tick"],
                         "_sentinel_tick 只 patch arm 進入點（第二接縫仍裸奔）卻沒被判紅")
        sel = arm_only.replace("register_endurance", "SEL_PLACEHOLDER").replace(
            "planner, 'SEL_PLACEHOLDER'", "sb, 'select'")
        _c2, ok_violations = self._violations(ast.parse(sel))
        self.assertEqual(ok_violations, [],
                         "同一 _sentinel_tick 站點 patch 了 sb.select 仍被判紅（假紅）")


def _wiring():
    """hook 佈線解析的唯一真相源（延後 import，不進本檔 import 期路徑）。"""
    sys.path.insert(0, str(_REPO_ROOT / "tools" / "lib"))
    import hook_wiring  # noqa: PLC0415

    return hook_wiring


def _isolated_env(tmp: Path, *, real_scheduler: bool = False) -> dict[str, str]:
    """乾淨的子行程環境：暫存、settings 鏈、旗標全部由本測試決定。
    史料搬至 CrossPlatform_R189_SessionGate_Family_Lock_Audit_Evidence.md〈九-F〉§18。"""
    env = dict(os.environ)
    env.update({
        "TMPDIR": str(tmp), "TEMP": str(tmp), "TMP": str(tmp),
        "USERPROFILE": str(tmp), "HOME": str(tmp), "HOMEPATH": str(tmp),
        "AUTOSDD_PLAN_DIR": str(tmp),  # DEF-200-566：hook 把任務書寫進 `plan_dir()`；沙箱＝tmp 本身
        "CLAUDE_PROJECT_DIR": str(_REPO_ROOT),
        # APPDATA／LOCALAPPDATA 為何要一起隔離（R96／B-5）：沿革已搬至
        # CrossPlatform_R127_Guard_Prose_Migration.md〈_isolated_env〉。
        "APPDATA": str(tmp / "AppData" / "Roaming"),
        "LOCALAPPDATA": str(tmp / "AppData" / "Local"),
        # POSIX 側的同一件事：開發者若把 `XDG_*` 顯式匯出成絕對路徑，它們同樣不隨 `HOME`
        # 走（沒匯出時 XDG 預設本來就由 `HOME` 導出 ⇒ 已被上面那一格蓋住）。
        "XDG_CONFIG_HOME": str(tmp / ".config"), "XDG_CACHE_HOME": str(tmp / ".cache"),
        "XDG_DATA_HOME": str(tmp / ".local" / "share"),
        "XDG_STATE_HOME": str(tmp / ".local" / "state"),
    })
    # 沿革已搬至 CrossPlatform_R122_Guard_Prose_Migration.md
    # 〈沙箱要清哪幾個旗標（R81／R91／R96）〉。
    for flag in ("AUTOSDD_CONTEXT_WINDOW", "SDD_ACTIVE_VERSION",
                 "CLAUDE_CODE_AUTO_COMPACT_WINDOW", "AUTOSDD_CONTEXT_GUARD_OFF",
                 "AUTOSDD_CONTEXT_SIGNAL_OFF", "AUTOSDD_TRACE_DIR",
                 "AUTOSDD_SENTINEL_OFF", "AUTOSDD_QUOTA_GUARD_OFF", "AUTOSDD_HANDOFF_PKG",
                 "AUTOSDD_QUOTA_FANOUT_CAP", "AUTOSDD_HANDBACK_DIR", "AUTOSDD_QUOTA_CACHE_DIR",
                 # D32：status line feed 目錄——不清掉的話，開發機上若真的裝了 status
                 # line，子行程會讀到真實 feed 檔而讓 window 判定的測試變得不確定。
                 "AUTOSDD_CONTEXT_FEED_DIR", "CLAUDE_CODE_SESSION_ID"):  # 後者：DEF-200-431
        env.pop(flag, None)
    # OI-20261208-014：交接包目錄也是輸入。整檔直跑時前面的 FRESH 選路測試會在行程級圍籬的
    # 交接包目錄留下真交接包，環境變數一路繼承進 SessionStart hook ⇒ `handoff.announce`
    # 讀到它、在簡報的 stderr 吞噬區之外觸發 OIR 閘警告，「恆靜默」斷言（rc,stderr）才紅。
    # 清掉後 hook 退回 `HOME`（＝本測試 tmp）下的空目錄；需要交接包的測試自己 `env.update`。
    env.pop("AUTOSDD_HANDOFF_DIR", None)
    # 🔴 R84／C3-P4c：**預設不准碰真的排程器**，要碰得自己具名（`real_scheduler=True`）。
    # 立案實測（launchctl 孤兒哨兵）原文＝Resume 證據檔 §L-3.3；TMPDIR 隔離為何擋不住
    # bootstrap、為何沿用 `AUTOSDD_SENTINEL_OFF` 且先 pop 再設＝Resume 證據檔 §L-4.10。
    if not real_scheduler:
        env["AUTOSDD_SENTINEL_OFF"] = "1"
    return env


def _run_hook3(payload: object, tmp: Path) -> tuple[int, str, str]:
    """以子行程真跑 hook，回 `(rc, stderr, stdout)`。
    史料搬至 CrossPlatform_R189_SessionGate_Family_Lock_Audit_Evidence.md〈九-F〉§19。"""
    env = _isolated_env(tmp)
    text = payload if isinstance(payload, str) else json.dumps(payload, ensure_ascii=False)
    proc = subprocess.run(
        [sys.executable, str(_HOOK)], input=text, env=env, capture_output=True,
        encoding="utf-8", errors="replace", timeout=180, check=False,
    )
    return proc.returncode, proc.stderr, proc.stdout


#: 「完全靜默」的定義（R91 補上 stdout 那一欄，見 `_run_hook3` 的 WHY）。
_SILENT = (0, "", "")


def _run_hook(payload: object, tmp: Path) -> tuple[int, str]:
    """`_run_hook3()` 的 `(rc, stderr)` 投影——不看 stdout 的那些呼叫點沿用，不必改。"""
    return _run_hook3(payload, tmp)[:2]


class UsageArithmeticTest(unittest.TestCase):
    """性質 1：算式。控制組 ＋ 「把 output_tokens 算進去」的注入組。"""

    def test_sums_the_three_context_fields_only(self) -> None:
        self.assertEqual(guard.used_of(_usage(2, 817, 118_333)), 119_152)

    def test_output_tokens_is_excluded(self) -> None:
        """注入：同一筆只改 `output_tokens` ⇒ 結果**不得**變。改壞即紅。"""
        base = guard.used_of(_usage(2, 817, 118_333, out=0))
        self.assertEqual(base, guard.used_of(_usage(2, 817, 118_333, out=500_000)))

    def test_missing_fields_count_as_zero_but_empty_means_unmeasurable(self) -> None:
        """「量到零」與「量不到」必須分得開——混同是本 repo 反覆踩到的 fail-open。"""
        self.assertEqual(guard.used_of({"input_tokens": 7}), 7)
        self.assertIsNone(guard.used_of({}))
        self.assertIsNone(guard.used_of({"output_tokens": 5}))
        self.assertIsNone(guard.used_of("nope"))

    def test_bool_is_not_counted_as_int(self) -> None:
        """`True` 是 `int` 子類；不排除的話它會被算成 1 而讓整筆從「量不到」變成 0。"""
        self.assertIsNone(guard.used_of({"input_tokens": True}))


class WindowResolutionTest(unittest.TestCase):
    """性質 2：window 判定的誠實性與方向。"""

    def test_env_override_wins_and_is_labelled_pinned(self) -> None:
        window, source = guard.resolve_window(999_999, "123456")
        self.assertEqual(window, 123_456)
        self.assertIn("指定", source)

    def test_env_garbage_or_nonpositive_falls_through(self) -> None:
        """注入：壞值不得被當成 window（0 會讓 `tier_of` 永遠沉默＝靜默失效）。"""
        for dud in ("abc", "0", "-1", "", "1.5"):
            window, source = guard.resolve_window(0, dud)
            self.assertEqual(window, guard.CONSERVATIVE_WINDOW, f"{dud!r} 不該被採用")
            self.assertIn("推斷", source)

    def test_peak_above_200k_proves_a_wider_window(self) -> None:
        window, source = guard.resolve_window(guard.CONSERVATIVE_WINDOW + 1)
        self.assertEqual(window, guard.WIDE_WINDOW)
        self.assertIn("推斷", source)

    def test_boundary_is_strictly_greater_not_greater_equal(self) -> None:
        """恰好等於 200,000 **不**構成「大於 200K」的證據 ⇒ 仍取保守值。"""
        self.assertEqual(
            guard.resolve_window(guard.CONSERVATIVE_WINDOW)[0], guard.CONSERVATIVE_WINDOW)

    def test_default_direction_is_conservative(self) -> None:
        """注入：把預設改成 WIDE_WINDOW（猜大）即紅。方向錯的代價不對稱，見檔頭。"""
        self.assertEqual(guard.resolve_window(0)[0], guard.CONSERVATIVE_WINDOW)
        self.assertLess(guard.CONSERVATIVE_WINDOW, guard.WIDE_WINDOW)

    def test_inferred_sources_never_claim_to_be_pinned(self) -> None:
        """把推斷寫成已知，就是本 repo 判過的「假事實」——標籤必須互斥。"""
        for source in (guard.SOURCE_INFERRED_WIDE, guard.SOURCE_INFERRED_FLOOR):
            self.assertIn("推斷", source)
            self.assertNotIn("指定", source)
        self.assertNotIn("推斷", guard.SOURCE_PINNED)

    def test_message_always_carries_the_window_source(self) -> None:
        """使用者看到的那一行必須說得出分母是哪來的，否則誠實劃界只活在原始碼裡。

        同時驗 `MEASURE_LABEL`：SDD `context_ledger` 也有一條 90% 線但分子分母都不同，
        不標示的話讀者拿到兩個不同的百分比會以為其中一個壞了。
        """
        warn = guard.warn_message(80, 100, guard.SOURCE_INFERRED_FLOOR)
        hard = guard.hard_message(95, 100, guard.SOURCE_PINNED, "")
        self.assertIn(guard.SOURCE_INFERRED_FLOOR, warn)
        self.assertIn(guard.SOURCE_PINNED, hard)
        for text in (warn, hard):
            self.assertIn(guard.MEASURE_LABEL, text)


class TierBoundaryTest(unittest.TestCase):
    """性質 3 的判定面（exit code 由 e2e 那一組守）。"""

    def test_three_bands(self) -> None:
        self.assertIsNone(guard.tier_of(83_999, 100_000))
        self.assertEqual(guard.tier_of(84_000, 100_000), guard.TIER_WARN)
        self.assertEqual(guard.tier_of(93_999, 100_000), guard.TIER_WARN)
        self.assertEqual(guard.tier_of(94_000, 100_000), guard.TIER_HARD)

    def test_nonpositive_window_never_divides_by_zero(self) -> None:
        for window in (0, -1):
            self.assertIsNone(guard.tier_of(1, window))

    def test_hard_message_only_mentions_stage_compaction_in_sdd_context(self) -> None:
        """SDD 的 Stage Summary 手法綁 FSM 閉環，無條件推薦＝給純 AutoClaude session
        一條它執行不了的指引。控制組／注入組成對。"""
        self.assertNotIn("stage-compaction", guard.hard_message(95, 100, "s", ""))
        self.assertIn("stage-compaction",
                      guard.hard_message(95, 100, "s", "", sdd_active=True))


class ScanUsageTest(unittest.TestCase):
    """逐行掃描：最後一筆 ＋ 歷來最大，且壞行不得讓整支守衛崩潰。"""

    def setUp(self) -> None:
        self.tmp = _tmpdir(self, "ctxguard-scan-")

    def test_last_wins_and_peak_is_the_max(self) -> None:
        path = _write_jsonl(self.tmp / "a.jsonl", [100, 900, 300])
        self.assertEqual(guard.scan_transcript(path)[:2], (300, 900))

    def test_peak_is_not_just_the_tail(self) -> None:
        """注入：若實作改成只讀尾巴，peak 會塌成 300 ⇒ window 下界推論失去輸入。"""
        path = _write_jsonl(self.tmp / "b.jsonl", [250_001, 300])
        self.assertEqual(guard.scan_transcript(path)[1], 250_001)
        self.assertEqual(guard.resolve_window(guard.scan_transcript(path)[1])[0],
                         guard.WIDE_WINDOW)

    def test_broken_lines_are_skipped_not_fatal(self) -> None:
        path = _write_jsonl(self.tmp / "c.jsonl", [100, 200], junk=True)
        self.assertEqual(guard.scan_transcript(path)[:2], (200, 200))

    def test_no_usage_at_all_is_unmeasurable(self) -> None:
        path = self.tmp / "d.jsonl"
        path.write_text('{"type":"user"}\n', encoding="utf-8", newline="\n")
        self.assertEqual(guard.scan_transcript(path)[:2], (None, 0))

    def test_missing_file_is_unmeasurable_not_zero(self) -> None:
        self.assertEqual(guard.scan_transcript(self.tmp / "nope.jsonl")[:2], (None, 0))


class HookExitContractTest(unittest.TestCase):
    """端到端：真子行程 × 真 stdin × 真 exit code。"""

    def setUp(self) -> None:
        self.tmp = _tmpdir(self, "ctxguard-e2e-")
        # 🔴 種 free 帶健康快取＝把額度軸收斂回「量得到且寬鬆」，否則沙箱裡「量不到」
        # 的出聲會打紅三條「必須完全靜默」而紅因與被測性質無關；斷言一個字都沒放寬
        # （`err == ""` 仍逐字成立）。完整 WHY 見證據檔 §I-8（R92 搬出）。
        _quota_cache(self.tmp, 20.0)

    def _payload(self, used: int, name: str) -> dict:
        return {"hook_event_name": "PostToolUse", "tool_name": "Read",
                "transcript_path": str(_write_jsonl(self.tmp / name, [used]))}

    def test_below_warn_is_silent_and_zero(self) -> None:
        """🔴 R91：`_SILENT` 含 stdout 那一欄——低水位誤發一份 `hookSpecificOutput`
        （＝把一則「已越過 84%」的假話送進模型 context）此前沒有任何東西會紅。"""
        self.assertEqual(_run_hook3(self._payload(100_000, "low.jsonl"), self.tmp),
                         _SILENT, "低水位必須完全靜默——常亮的燈等於沒有燈")

    def test_warn_band_speaks_but_does_not_block(self) -> None:
        rc, err = _run_hook(self._payload(170_000, "warn.jsonl"), self.tmp)
        self.assertEqual(rc, 0)
        self.assertIn("85.0%", err)
        self.assertIn("/compact", err)  # posix-abs-ok: 這是 Claude Code 的 slash 指令，不是路徑

    def test_hard_band_exits_two_with_numbers_and_plan(self) -> None:
        rc, err = _run_hook(self._payload(190_000, "hard.jsonl"), self.tmp)
        self.assertEqual(rc, 2, f"≥94% 必須 exit 2 才會回饋給模型。stderr={err[:400]}")
        self.assertIn("95.0%", err)
        self.assertIn("190,000", err)
        self.assertIn("200,000", err)
        self.assertIn("claude -r", err)
        plans = list(self.tmp.glob(f"{guard.PLAN_PREFIX}*.md"))
        self.assertEqual(len(plans), 1, f"任務書骨架沒被產出：{sorted(self.tmp.iterdir())}")
        body = plans[0].read_text(encoding="utf-8")
        for section in ("已驗證什麼", "還沒做什麼", "下一步的確切指令", "禁止事項"):
            self.assertIn(section, body, "根 CLAUDE.md 要求的四項缺一不可")
        self.assertIn("TODO:", body, "無法自動得知的欄位必須留佔位，不得代填")

    def test_same_tier_fires_once_per_session(self) -> None:
        """控制組（不同 session ⇒ 各自都喊）／注入組（同 session 第二次 ⇒ 不喊）。"""
        first = self._payload(190_000, "dedup.jsonl")
        rc1, err1 = _run_hook(first, self.tmp)
        rc2, err2 = _run_hook(first, self.tmp)
        self.assertEqual((rc1, rc2), (2, 0), f"去重失效或過度：{err1[:200]}|{err2[:200]}")
        self.assertEqual(err2, "")
        rc3, _ = _run_hook(self._payload(190_000, "other.jsonl"), self.tmp)
        self.assertEqual(rc3, 2, "換一個 session 仍不喊 ⇒ 去重把整個機制關掉了")

    def test_warn_then_hard_both_fire(self) -> None:
        """去重是**逐門檻**的：先喊過 84% 不得吃掉後來的 94%。"""
        path = self.tmp / "grow.jsonl"
        base = {"hook_event_name": "PostToolUse", "transcript_path": str(path)}
        _write_jsonl(path, [170_000])
        self.assertEqual(_run_hook(base, self.tmp)[0], 0)
        _write_jsonl(path, [190_000])
        self.assertEqual(_run_hook(base, self.tmp)[0], 2)

    def test_unreadable_payload_is_loud_but_never_blocking(self) -> None:
        """「輸入壞掉」不得靜默：rc=1（出聲但不阻斷），**不得**是 0，也不得是 2。
        史料搬至 CrossPlatform_R189_SessionGate_Family_Lock_Audit_Evidence.md〈九-F〉§20。"""
        for label, text in {"壞 JSON": "{not json", "空 stdin": ""}.items():
            with self.subTest(label):
                rc, err = _run_hook(text, self.tmp)
                self.assertEqual(rc, 1, f"{label} 的 rc 應為 1（出聲但不阻斷），實得 {rc}")
                self.assertNotEqual(err.strip(), "", f"{label} 靜默失效了")

    def test_unmeasurable_state_stays_silent_and_zero(self) -> None:
        """「量測暫時不可得」是正常狀態（session 剛開場必經），一律 rc=0 且靜默。"""
        cases = {
            "缺 transcript_path": json.dumps({"tool_name": "Read"}),
            "transcript_path 指向不存在的檔": json.dumps(
                {"transcript_path": str(self.tmp / "ghost.jsonl")}),
        }
        for label, text in cases.items():
            with self.subTest(label):
                self.assertEqual(_run_hook3(text, self.tmp), _SILENT)

    def test_env_override_reaches_the_running_hook(self) -> None:
        """指定值必須真的傳得到 production 路徑（不是只有純函式吃得到）。"""
        env = _isolated_env(self.tmp)
        env["AUTOSDD_CONTEXT_WINDOW"] = "1000000"
        payload = json.dumps(self._payload(190_000, "pinned.jsonl"))
        proc = subprocess.run(
            [sys.executable, str(_HOOK)], input=payload, env=env, capture_output=True,
            encoding="utf-8", errors="replace", timeout=180, check=False,
        )
        self.assertEqual((proc.returncode, proc.stderr), (0, ""),
                         "window 被指定為 1M 後 190K 只有 19%，不該有任何輸出")


#: WHY 全文搬至 CrossPlatform_Guard_Line_History.md〈R115 round-label-ok
#: cbg _HOME_ARTIFACT_DIRS WHY〉節。
_HOME_ARTIFACT_DIRS = frozenset({"AppData"})


def _tree(root: Path) -> list[str]:
    """`root` 底下**整棵樹**的相對路徑清單（扣掉具名的第三方副作用）。
    史料搬至 CrossPlatform_R189_SessionGate_Family_Lock_Audit_Evidence.md〈九-F〉§21。"""
    return sorted(rel for rel in (p.relative_to(root).as_posix() for p in root.rglob("*"))
                  if not set(rel.split("/")) & _HOME_ARTIFACT_DIRS)


# 顯式觸發時刻（DEF-200-231①：省略 --at ＝取實測 reset、解不出即拒絕）
_AT_EXPLICIT = "(Get-Date).AddHours(1)"


class PlannerCliTest(unittest.TestCase):
    """交付物 B 的 CLI 契約：`--check` 不寫檔、排程指令只印不執行。"""

    def setUp(self) -> None:
        self.tmp = _tmpdir(self, "ctxguard-cli-")
        self.transcript = _write_jsonl(self.tmp / "s.jsonl", [123_456])
        # 觀測面是整棵 `self.tmp`（HOME 搬進 `self.tmp/home` 後仍全樹快照，例外只准登記在
        # `_HOME_ARTIFACT_DIRS`）。
        self.home = self.tmp / "home"
        self.home.mkdir()

    def _run(self, *args: str) -> subprocess.CompletedProcess[str]:
        env = _isolated_env(self.tmp)
        env.update({"USERPROFILE": str(self.home), "HOME": str(self.home),
                    "HOMEPATH": str(self.home)})
        return subprocess.run(
            [sys.executable, str(_PLANNER), "--transcript", str(self.transcript), *args],
            env=env, capture_output=True,
            encoding="utf-8", errors="replace", timeout=180, check=False,
        )

    def test_check_prints_usage_and_writes_nothing(self) -> None:
        before = _tree(self.tmp)
        proc = self._run("--check")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("123,456", proc.stdout)
        self.assertIn("61.7%", proc.stdout)
        self.assertEqual(_tree(self.tmp), before)

    def test_the_write_check_can_actually_see_under_the_home(self) -> None:
        """判準自證：HOME 底下長出一個痕跡檔**必須**被抓到。
        史料搬至 CrossPlatform_R189_SessionGate_Family_Lock_Audit_Evidence.md〈九-F〉§23。"""
        before = _tree(self.tmp)
        trace = self.home.joinpath(*endurance_env.TRACE_HOME_PARTS)
        trace.mkdir(parents=True)
        (trace / qg.BURN_LEDGER_NAME).write_text("{}\n", encoding="utf-8", newline="\n")
        self.assertNotEqual(_tree(self.tmp), before,
                            "HOME 底下多了一份落款卻沒被看見 ⇒ 這道「不寫檔」判準是恆綠的")

    def test_the_named_exception_does_not_swallow_the_whole_home(self) -> None:
        """具名例外的邊界：只有 `AppData` 那一個目錄名被讓過，隔壁一個字母之差就要被抓。"""
        before = _tree(self.tmp)
        (self.home / "AppData" / "Roaming").mkdir(parents=True)
        self.assertEqual(_tree(self.tmp), before, "具名例外沒生效 ⇒ 本組會在 Windows 假紅")
        (self.home / "AppDataX").mkdir()
        self.assertNotEqual(_tree(self.tmp), before, "例外擴散到了沒被具名的目錄")

    def test_every_home_shaped_env_key_points_inside_the_sandbox(self) -> None:
        """R96／B-5 的沙箱化本身要有回歸鎖——落地當回合它一支都沒有。

        沿革已搬至 CrossPlatform_R122_Guard_Prose_Migration.md
        〈test_every_home_shaped_env_key_points_inside_the_sandbox SD 二審注射實測〉。
        """
        env = _isolated_env(self.tmp)
        for key in ("USERPROFILE", "HOME", "HOMEPATH", "TMPDIR", "TEMP", "TMP",
                    "APPDATA", "LOCALAPPDATA", "XDG_CONFIG_HOME", "XDG_CACHE_HOME",
                    "XDG_DATA_HOME", "XDG_STATE_HOME"):
            with self.subTest(key=key):
                value = env.get(key)
                self.assertIsNotNone(
                    value, f"{key} 沒有被沙箱化 ⇒ 子行程看到的是開發者真的那一份")
                self.assertTrue(
                    value.startswith(str(self.tmp)),
                    f"{key}={value} 指到沙箱之外（沙箱＝{self.tmp}）⇒ 走這個變數的第三方"
                    "會寫進真的家目錄，而那棵樹不在任何斷言的射程內")

    def test_plan_is_written_and_prints_the_restart_command(self) -> None:
        out = self.tmp / "plan.md"
        proc = self._run("--out", str(out))
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("claude -r s", proc.stdout)
        self.assertTrue(out.is_file())

    def test_unknown_flag_is_rejected_not_silently_ignored(self) -> None:
        """`--check-typo` 靜默掉進預設路徑並 rc=0 正是 R67-D20 的假綠原型。"""
        self.assertEqual(self._run("--chec").returncode, 2)

    def test_schtasks_command_is_printed_never_executed(self) -> None:
        out = self.tmp / "p2.md"
        proc = self._run("--out", str(out), "--print-schtasks-command", "--at", _AT_EXPLICIT)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("Register-ScheduledTask", proc.stdout)
        self.assertIn("NextRunTime", proc.stdout, "沒有取證指令＝在教人做事後諸葛")
        for flag in ("-WakeToRun", "-StartWhenAvailable",
                     "-AllowStartIfOnBatteries", "-DontStopIfGoingOnBatteries"):
            self.assertIn(flag, proc.stdout, "四項補跑保護缺一即漏跑（DEF-101-249）")

    def test_the_printed_task_name_is_per_session_not_the_fixed_default(self) -> None:
        """🔴 R97：未帶 `--task-name` 時，印出來的排程指令必須帶 per-session 工作名 round-label-ok

        `Register-ScheduledTask ... -Force` 對同名工作是覆蓋語意，共用固定名字
        `AutoSDD_SessionResume` 會讓兩個 session 平行武裝時後者靜默覆蓋前者。
        """
        out = self.tmp / "p4.md"
        proc = self._run("--out", str(out), "--print-schtasks-command", "--at", _AT_EXPLICIT)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn(planner.resume_task_name("s"), proc.stdout,
                      "印出來的指令沒有帶 per-session 工作名")
        self.assertNotIn("TaskName='AutoSDD_SessionResume'", proc.stdout,
                         "印出來的指令仍是固定名字 ⇒ 平行武裝會靜默互踩")

    def test_it_never_claims_a_schedule_was_created(self) -> None:
        """反「事後諸葛」：輸出裡不得有「排程已成立」這類完成式宣稱。

        判準邊界（裸子字串分不出「宣稱」與「禁止宣稱」⇒ 列舉完成式片語；同義改寫
        仍是人審責任）——第一版踩坑的逐字敘事見證據檔 §I-2（R92 搬出）。
        """
        claims = ("會自動繼續", "已建立排程", "排程已建立", "已為你排程", "已排入")
        text = self._run("--out", str(self.tmp / "p3.md"),
                         "--print-schtasks-command", "--at", _AT_EXPLICIT).stdout
        self.assertEqual([c for c in claims if c in text], [])
        self.assertIn("沒有執行", text)
        self.assertIn("沒有建立任何排程", text)
        # 判準自證：合成一則真宣稱必須被抓到（否則上面那條恆綠）。
        self.assertTrue([c for c in claims if c in "✅ 已建立排程，會自動繼續"])


class AutocompactPostureTest(unittest.TestCase):
    """D-02／D2（R92 複審）：`--check-autocompact` 改壞不會有東西轉紅——rc 由
    `effective`（first-wins 走 `settings_chain()`）判斷，`layer_off`／`configured`
    降級為稽核資訊。SD 親驗立案見證據檔 §I-13。
    """

    def setUp(self) -> None:
        self.tmp = _tmpdir(self, "r92-posture-")

    def _run(self, extra: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
        env = _isolated_env(self.tmp)
        env["CLAUDE_PROJECT_DIR"] = str(self.tmp)  # project 層 settings 也隔進沙箱
        for name in ("CLAUDE_AUTOCOMPACT_PCT_OVERRIDE", *planner._AUTOCOMPACT_KILL_ENVS):
            env.pop(name, None)  # 開發機殘留任一支都會翻轉 rc，方向是假紅／假綠各一半
        env.update(extra or {})
        return subprocess.run([sys.executable, str(_PLANNER), "--check-autocompact"],
                              env=env, capture_output=True, encoding="utf-8",
                              errors="replace", timeout=180, check=False)

    def test_clean_posture_is_enabled_and_rc_zero(self) -> None:
        proc = self._run()
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertIn("無任何一層設 false", proc.stdout)

    def test_a_layer_false_with_no_override_makes_effective_false(self) -> None:
        """唯一一層就是 false、無人蓋過 ⇒ first-wins 的結果本來就是 False，可以定論。"""
        cfg = self.tmp / ".claude"
        cfg.mkdir(parents=True, exist_ok=True)
        (cfg / "settings.json").write_text('{"autoCompactEnabled": false}', encoding="utf-8")
        proc = self._run()
        self.assertEqual(proc.returncode, 1, proc.stdout)
        self.assertIn(str(cfg / "settings.json"), proc.stdout, "沒點名是哪一層設了 false")
        self.assertIn("撞到 context 上限時會直接失去對話", proc.stdout,
                      "只有這一層定義了鍵、無人蓋過 ⇒ effective 確定為 False，不必再打模糊仗")

    def test_a_higher_priority_layer_overrides_a_lower_false_and_rc_stays_zero(self) -> None:
        """D2 核心迴歸：某層 false，但更高優先層蓋回 true ⇒ effective 必須是 True、rc=0
        （修復前 `layer_off` 非空就讓 rc=1，即使 first-wins 早就把它蓋掉）。"""
        cfg = self.tmp / ".claude"
        cfg.mkdir(parents=True, exist_ok=True)
        (cfg / "settings.json").write_text('{"autoCompactEnabled": false}', encoding="utf-8")
        (cfg / "settings.local.json").write_text('{"autoCompactEnabled": true}', encoding="utf-8")
        proc = self._run()
        self.assertEqual(proc.returncode, 0, proc.stdout)
        self.assertIn(str(cfg / "settings.json"), proc.stdout, "project 層仍要點名（僅供稽核）")
        self.assertNotIn("撞到 context 上限時會直接失去對話", proc.stdout,
                         "effective 已是 True，不得斷言關著")

    def test_the_pct_override_current_value_is_reported(self) -> None:
        proc = self._run({"CLAUDE_AUTOCOMPACT_PCT_OVERRIDE": "90"})
        self.assertIn("CLAUDE_AUTOCOMPACT_PCT_OVERRIDE='90'", proc.stdout)

    def test_pct_override_at_or_above_the_hard_line_gets_flagged(self) -> None:
        """D4（SD 複審 P3）：PCT_OVERRIDE ≥ 94 時額外出聲，避免誤判成壓縮失效。"""
        below = self._run({"CLAUDE_AUTOCOMPACT_PCT_OVERRIDE": "93"})
        self.assertNotIn("硬線", below.stdout)
        at = self._run({"CLAUDE_AUTOCOMPACT_PCT_OVERRIDE": "94"})
        self.assertIn("≥ 硬線 94%", at.stdout)


class WindowSourceOrderTest(unittest.TestCase):
    """R79：window 判定的五階優先序與交叉否決（純函式，紅綠由注入自證）。

    立案實測（分母錯五倍＝守衛在唯一要防的那一刻失聲）逐字見證據檔 §A-3／§I-4。
    """

    def test_the_five_sources_are_ordered_high_to_low(self) -> None:
        every = {"cc_window_raw": "300000", "settings_window": 400_000,
                 "model_hint": "opus[1m]", "observed_model": "claude-opus-5"}
        self.assertEqual(guard.resolve_window(999_999, "123456", **every)[0], 123_456)
        self.assertEqual(guard.resolve_window(999_999, None, **every)[0], 300_000)
        self.assertEqual(
            guard.resolve_window(999_999, None, **{**every, "cc_window_raw": None})[0],
            400_000)
        window, source = guard.resolve_window(
            0, None, **{**every, "cc_window_raw": None, "settings_window": None})
        self.assertEqual(window, guard.WIDE_WINDOW)
        self.assertEqual(source, guard.SOURCE_MODEL_MARKER)

    def test_the_harness_knobs_are_labelled_pinned_not_inferred(self) -> None:
        """分母若來自 harness 自己的旋鈕，訊息不得說它是推斷的（假事實同型）。"""
        for source in (guard.SOURCE_PINNED_CC_ENV, guard.SOURCE_PINNED_CC_SETTING):
            self.assertIn("指定", source)
            self.assertNotIn("推斷", source)
        self.assertIn("推斷", guard.SOURCE_MODEL_MARKER)

    def test_wide_marker_is_narrow_on_purpose(self) -> None:
        """注入：放寬成模糊比對 ⇒ `claude-opus-4-1` 會被讀成 1M＝往危險方向錯。"""
        for yes in ("opus[1m]", "claude-opus-5[1m]", "OPUS[1M]", "some-model-1m"):
            self.assertTrue(guard.carries_wide_marker(yes), yes)
        for no in ("opus", "claude-opus-4-1", "sonnet", "", None, "1m-ish-name"):
            self.assertFalse(guard.carries_wide_marker(no), repr(no))

    def test_a_different_model_actually_ran_vetoes_the_settings_hint(self) -> None:
        """`--model sonnet` 覆寫時，設定寫的 opus[1m] 不得把分母撐大五倍。"""
        self.assertIsNone(guard.window_from_model("opus[1m]", "claude-sonnet-4-5"))
        self.assertEqual(guard.window_from_model("opus[1m]", "claude-opus-5"),
                         guard.WIDE_WINDOW)

    def test_an_unrecognisable_observed_model_never_vetoes(self) -> None:
        """認不出家族就不敢否決——`<synthetic>` 這類佔位值實測會出現在逐字稿裡。"""
        for observed in (None, "", "<synthetic>", "unknown-model"):
            self.assertEqual(guard.window_from_model("opus[1m]", observed),
                             guard.WIDE_WINDOW, repr(observed))

    def test_the_r79_defect_state_is_reproduced_and_fixed(self) -> None:
        """本輪那筆缺陷的狀態逐字重建：1M session、used 190,000。

        修之前：window 判定拿不到 model 標記 ⇒ 200,000 ⇒ tier=hard（真實 19% 誤喊）。
        修之後：window=1,000,000 ⇒ tier=None（不喊）。兩側都斷言，缺一就沒有鑑別力。
        """
        blind, _ = guard.resolve_window(190_000)  # R78 版拿得到的全部證據
        self.assertEqual(guard.tier_of(190_000, blind), guard.TIER_HARD)
        fixed, source = guard.resolve_window(
            190_000, None, model_hint="opus[1m]", observed_model="claude-opus-5")
        self.assertEqual(fixed, guard.WIDE_WINDOW)
        self.assertIsNone(guard.tier_of(190_000, fixed), f"仍在誤喊；來源＝{source}")

    def test_garbage_knob_values_fall_through_instead_of_zeroing_the_window(self) -> None:
        """注入：壞值被採用 ⇒ window=0 ⇒ `tier_of` 永遠 None＝整支守衛靜默失效。"""
        for dud in ("abc", "0", "-1", "", "1.5", {}, []):
            window, source = guard.resolve_window(0, None, cc_window_raw=dud)
            self.assertEqual(window, guard.CONSERVATIVE_WINDOW, repr(dud))
            self.assertIn("推斷", source)

    def test_may_block_refuses_a_guessed_denominator(self) -> None:
        """只有保守下界不夠格硬擋——拿猜的分母鎖工具＝把本輪缺陷換方向再犯一次。"""
        self.assertFalse(guard.may_block(guard.SOURCE_INFERRED_FLOOR))
        for ok in (guard.SOURCE_PINNED, guard.SOURCE_PINNED_CC_ENV,
                   guard.SOURCE_PINNED_CC_SETTING, guard.SOURCE_MODEL_MARKER,
                   guard.SOURCE_INFERRED_WIDE):
            self.assertTrue(guard.may_block(ok), ok)


class SettingsChainTest(unittest.TestCase):
    """settings 鏈的讀取順序，以及本檔 e2e 隔離所依賴的那個前提。"""

    def setUp(self) -> None:
        self.tmp = _tmpdir(self, "ctxguard-settings-")

    def _write(self, name: str, body: dict) -> Path:
        path = self.tmp / name
        path.write_text(json.dumps(body, ensure_ascii=False), encoding="utf-8",
                        newline="\n")
        return path

    def test_first_file_carrying_the_key_wins(self) -> None:
        high = self._write("high.json", {"model": "opus[1m]"})
        low = self._write("low.json", {"model": "sonnet"})
        self.assertEqual(guard.settings_value("model", [high, low]), "opus[1m]")
        self.assertEqual(guard.settings_value("model", [low, high]), "sonnet")

    def test_the_user_layer_follows_claude_config_dir(self) -> None:
        """DEF-200-427：user 層 settings 走 `claude_home()`——`CLAUDE_CONFIG_DIR` 設了，整個設定
        目錄（含 window／model 釘值所在的 settings.json）都跟著搬；空白視同未設（預設家目錄）。"""
        root = self.tmp / "repo"
        for raw, want in ((str(self.tmp), self.tmp / "settings.json"),
                          ("  ", Path.home() / ".claude" / "settings.json")):
            with self.subTest(raw=raw), unittest.mock.patch.dict(
                    os.environ, {"CLAUDE_CONFIG_DIR": raw}):
                self.assertEqual(guard.settings_chain(root)[-1], want)

    def test_missing_or_broken_files_are_skipped_not_fatal(self) -> None:
        broken = self.tmp / "broken.json"
        broken.write_text("{not json", encoding="utf-8", newline="\n")
        good = self._write("good.json", {"model": "opus[1m]"})
        self.assertEqual(
            guard.settings_value("model", [self.tmp / "ghost.json", broken, good]),
            "opus[1m]")
        self.assertIsNone(guard.settings_value("nope", [good]))

    def test_the_repo_settings_carries_neither_window_key(self) -> None:
        """本檔 e2e 的隔離前提：repo 層 settings 不帶 `model`／`autoCompactWindow`。

        這不是可有可無的斷言。上面每一條 e2e 都靠「隔離掉 user 層之後 window 落回
        200,000」才成立；哪天有人把這兩個鍵之一寫進 repo settings，那些 e2e 會整批
        變成在量另一個東西——而那種漂移不會有任何訊息告訴你。此處讓它當場說話。
        """
        repo_settings = _REPO_ROOT / ".claude" / "settings.json"
        data = json.loads(repo_settings.read_text(encoding="utf-8-sig"))
        for key in (guard.CC_MODEL_KEY, guard.CC_WINDOW_KEY):
            self.assertNotIn(
                key, data,
                f"{repo_settings} 出現了 `{key}` ⇒ 本檔的 e2e 隔離前提破了。"
                "要嘛把它拿掉，要嘛同時改掉 _isolated_env 並在該處寫明新的前提",
            )

    def test_root_and_sdd_latest_settings_require_hook_identity_for_telemetry_writeback(
        self,
    ) -> None:
        """DEF-200-275 第七輪 D28（SA-R7-01）：根層與 AISDLC_SDD LATEST 兩份 settings.json 的
        `env` 都必須釘 `SDD_TELEMETRY_WRITEBACK_REQUIRES_HOOK="1"`——fsm_runtime 判「session 是否
        要求 hook 身分」的唯一開關，模型碰不到；少釘任一份，該 session 對 ad-hoc FSM 驅動污染
        governance/rules 就零守衛。LATEST 版本號現查 `tools.lib.sdd_latest`；原文存查 R86 §E E-6。
        """
        root_settings = _REPO_ROOT / ".claude" / "settings.json"
        root_data = json.loads(root_settings.read_text(encoding="utf-8-sig"))
        self.assertEqual(
            root_data.get("env", {}).get("SDD_TELEMETRY_WRITEBACK_REQUIRES_HOOK"),
            "1",
            f"{root_settings} 的 env.SDD_TELEMETRY_WRITEBACK_REQUIRES_HOOK 必須是字串 \"1\"",
        )

        sdd_root = _REPO_ROOT / "AISDLC_SDD"
        latest_root = sdd_latest.resolve_latest_root(sdd_root)
        latest_settings = latest_root / ".claude" / "settings.json"
        latest_data = json.loads(latest_settings.read_text(encoding="utf-8-sig"))
        self.assertEqual(
            latest_data.get("env", {}).get("SDD_TELEMETRY_WRITEBACK_REQUIRES_HOOK"),
            "1",
            f"{latest_settings} 的 env.SDD_TELEMETRY_WRITEBACK_REQUIRES_HOOK 必須是字串 \"1\"",
        )


class LatchRearmTest(unittest.TestCase):
    """R79：分母被修正之後，硬線必須重新武裝。"""

    def setUp(self) -> None:
        self.tmp = _tmpdir(self, "ctxguard-latch-")

    def test_a_corrected_window_re_arms_the_hard_tier(self) -> None:
        """R79 缺陷的另一半逐字重建：閂鎖鍵漏了分母，分母修正後硬線再也不喊。

        把 `latch_key` 改回只含 tier（`return tier`）即可讓本條轉紅；
        完整立案敘事（誤報吃掉唯一該出聲的那次）見證據檔 §I-3（R92 搬出）。
        """
        path = self.tmp / "grow.jsonl"
        base = {"hook_event_name": "PostToolUse", "transcript_path": str(path)}
        _write_jsonl(path, [190_000])          # window 200,000（下界）⇒ 95%
        self.assertEqual(_run_hook(base, self.tmp)[0], 2, "第一次硬線沒喊")
        _write_jsonl(path, [950_001])          # peak > 200,000 ⇒ window 1,000,000 ⇒ 95%
        rc, err = _run_hook(base, self.tmp)
        self.assertEqual(rc, 2, "分母修正後的真 95% 被前一次誤報的閂鎖吃掉了")
        self.assertIn("950,001", err)
        self.assertIn("1,000,000", err)

    def test_the_same_tier_and_window_still_only_fires_once(self) -> None:
        """控制組：重新武裝**不得**退化成「每次都喊」——那種守衛會被整個關掉。"""
        path = self.tmp / "same.jsonl"
        base = {"hook_event_name": "PostToolUse", "transcript_path": str(path)}
        _write_jsonl(path, [190_000])
        self.assertEqual(_run_hook(base, self.tmp)[0], 2)
        self.assertEqual(_run_hook3(base, self.tmp), _SILENT)
        _write_jsonl(path, [195_000])  # 同一個 window、同一個 tier ⇒ 仍不得再喊
        # 🔴 R91：閂鎖住的那幾次連 **stdout** 都不准說話——`emit_to_model` 是一條新的
        # 出聲管道，閂鎖若只管住 stderr，「每次工具呼叫都吵」就會從另一邊長回來。
        self.assertEqual(_run_hook3(base, self.tmp), _SILENT)


class CompactBoundaryLatchTest(unittest.TestCase):
    """R92／D3（SD 複審 P1，阻塞）：同一 (tier, window) 內「compact 成功 → 真的再次
    越線」必須各自重新武裝——SD 三步驟 probe 親證修復前 STEP3 靜默，本組逐字重現。
    """

    def setUp(self) -> None:
        self.tmp = _tmpdir(self, "ctxguard-compact-")
        _quota_cache(self.tmp, 20.0)

    def _run(self, path: Path) -> tuple[int, str]:
        env = _isolated_env(self.tmp)
        env["AUTOSDD_CONTEXT_WINDOW"] = "200000"
        payload = json.dumps({"hook_event_name": "PostToolUse", "tool_name": "Read",
                              "transcript_path": str(path)})
        proc = subprocess.run([sys.executable, str(_HOOK)], input=payload, env=env,
                              capture_output=True, encoding="utf-8", errors="replace",
                              timeout=180, check=False)
        return proc.returncode, proc.stderr

    def test_a_second_real_breach_after_a_real_compact_still_fires(self) -> None:
        path = self.tmp / "cycle.jsonl"
        _write_jsonl(path, [190_000])                                  # STEP1：爬 HARD（95%）
        self.assertEqual(self._run(path)[0], 2, "STEP1 硬線沒喊")
        with path.open("a", encoding="utf-8", newline="\n") as handle:  # STEP2：真 compact
            handle.write(json.dumps({"type": "system", "subtype": "compact_boundary",
                "compactMetadata": {"preTokens": 190_000, "postTokens": 20_000}}) + "\n")
            handle.write(json.dumps({"type": "assistant", "message": {
                "model": "claude-opus-5", "usage": _usage(2, 3, 20_000 - 5)}}) + "\n")
        rc2, err2 = self._run(path)
        self.assertEqual((rc2, err2), (0, ""), "compact 後水位真的降回 WARN 以下必須靜默")
        with path.open("a", encoding="utf-8", newline="\n") as handle:  # STEP3：同 window 再爬 HARD
            handle.write(json.dumps({"type": "assistant", "message": {
                "model": "claude-opus-5", "usage": _usage(2, 3, 190_000 - 5)}}) + "\n")
        rc3, err3 = self._run(path)
        self.assertEqual(rc3, 2, f"同一 window 內第二次真失效必須重新武裝。stderr={err3[:200]}")
        self.assertNotEqual(err3.strip(), "", "STEP3 不得靜默——這正是 D3 的核心缺陷")

    def test_the_epoch_free_key_would_have_missed_this(self) -> None:
        """純函式注入自證：epoch 不進鍵時 STEP1／STEP3 是同一把鑰匙 ⇒ 第二次必被吃掉。"""
        tier, window = guard.TIER_HARD, 200_000
        self.assertNotEqual(guard.latch_key(tier, window, 0), guard.latch_key(tier, window, 1),
                            "epoch 不同必須產生不同鍵，否則本輪沒真的修 D3")
        self.assertEqual(guard.latch_key(tier, window, 0), guard.latch_key(tier, window, 0),
                         "epoch 相同必須是同一把鑰匙——既有 one-shot 語意零改變")

    def test_compact_boundary_count_reads_the_real_record_shape(self) -> None:
        """本機真實逐字稿實測過的欄位形狀，非該形狀的鄰近雜訊不得被誤數。"""
        path = self.tmp / "shape.jsonl"
        path.write_text("\n".join(json.dumps(r) for r in (
            {"type": "system", "subtype": "compact_boundary",
             "compactMetadata": {"preTokens": 1, "postTokens": 1}},
            {"type": "system", "subtype": "other"},           # 同 type 不同 subtype，不算
            {"type": "assistant", "subtype": "compact_boundary"},  # 字面命中但 type 不對，不算
        )) + "\n", encoding="utf-8", newline="\n")
        self.assertEqual(guard.compact_boundary_count(path), 1)


class AtomicLatchStorageTest(unittest.TestCase):
    """D22（SD-05）：`remember_latch` 從整讀→union→整寫改為每 key 一個 `O_CREAT|O_EXCL`
    標記檔，新 key 結構上不可能覆蓋既有 key。詳見 docs/06_quality/
    CrossPlatform_DEF200275_Context_Metering_Evidence.md〈第六輪〉。"""

    def setUp(self) -> None:
        self.tmp = _tmpdir(self, "ctxguard-atomiclatch-")
        self.state = self.tmp / "state.json"

    def test_two_different_keys_land_in_two_separate_marker_files(self) -> None:
        guard.remember_latch(self.state, "keyA")
        guard.remember_latch(self.state, "keyB")
        marker_dir = self.state.parent / f"{self.state.stem}.latches.d"
        self.assertTrue(marker_dir.is_dir(), "新版必須把標記檔放進獨立目錄，不是單一 JSON 檔")
        self.assertEqual(len(list(marker_dir.iterdir())), 2,
                         "兩個不同 key 必須各自佔一個檔——單一共用檔案無法個別原子化")
        self.assertEqual(guard.announced_latches(self.state), {"keyA", "keyB"})

    def test_writing_a_second_key_never_touches_the_first_keys_file(self) -> None:
        """紅端：舊版整寫必改動第一個 key 的檔案；新版各自獨立檔案，位元組不變。"""
        guard.remember_latch(self.state, "keyA")
        marker_dir = self.state.parent / f"{self.state.stem}.latches.d"
        (first_file,) = list(marker_dir.iterdir())
        before_bytes = first_file.read_bytes()
        before_mtime = first_file.stat().st_mtime_ns

        guard.remember_latch(self.state, "keyB")

        self.assertEqual(first_file.read_bytes(), before_bytes,
                         "第二個 key 的寫入動到了第一個 key 的檔案 ⇒ 不是真正原子化")
        self.assertEqual(first_file.stat().st_mtime_ns, before_mtime,
                         "mtime 改變＝檔案被重寫過，違反「新增 key 不觸碰既有 key」的性質")

    def test_remembering_the_same_key_twice_is_idempotent(self) -> None:
        """O_EXCL 建檔在 key 已存在時失敗——必須安靜吞掉，不得升級成守衛失敗。"""
        guard.remember_latch(self.state, "keyA")
        guard.remember_latch(self.state, "keyA")  # 不應拋例外
        self.assertEqual(guard.announced_latches(self.state), {"keyA"})

    def test_unreadable_state_returns_empty_set_not_a_crash(self) -> None:
        """目錄不存在（從未 remember 過任何 key）：寧可多喊一次，不要崩潰或誤報已喊過。"""
        never_written = self.tmp / "never-written.json"
        self.assertEqual(guard.announced_latches(never_written), set())


class PreToolUseBlockTest(unittest.TestCase):
    """R79 交付物 A：≥90% 時**真的擋下來**，而不是印一段話請模型自己記得。

    立案理由是本 repo 的實證：「純文件約束對當下的模型零攔阻力」。
    每一條放行條件都成對寫（會擋 ／ 不會擋），否則這支守衛可能只是恆綠。
    """

    def setUp(self) -> None:
        self.tmp = _tmpdir(self, "ctxguard-block-")
        # 🔴 R81 收斂：種健康快取＝額度**量得到而且很寬鬆**，不是把守衛關掉（關掉會讓
        # `stderr == ""` 那幾條失去對額度誤擋的鑑別力）。完整 WHY 見證據檔 §I-8。
        _quota_cache(self.tmp, 10.0)

    def _payload(self, used: int, name: str, tool: str) -> dict:
        return {"hook_event_name": "PreToolUse", "tool_name": tool,
                "transcript_path": str(_write_jsonl(self.tmp / name, [used]))}

    def test_expanding_tool_above_the_hard_line_is_blocked(self) -> None:
        rc, err = _run_hook(self._payload(950_001, "b1.jsonl", "Task"), self.tmp)
        self.assertEqual(rc, 2, f"展開型工具沒被擋下。stderr={err[:300]}")
        self.assertIn("Task", err)
        self.assertIn("/compact", err)  # posix-abs-ok: Claude Code 的 slash 指令，不是路徑

    def test_the_block_message_names_the_converging_tools_from_the_single_source(self) -> None:
        """防手寫清單句改回去（本輪即因此漂移出缺 Write）：收斂工具清單只能來自單一導出。"""
        msg = guard.block_message(950_000, 1_000_000, "feed", "Agent")
        self.assertIn(qm.convergent_tools_clause(), msg)
        self.assertNotIn("仍然放行", msg)

    def test_converging_tools_stay_allowed(self) -> None:
        """收斂還得做得完（寫任務書、跑 git）——擋到無法收斂的守衛會被整個關掉。"""
        for tool in ("Read", "Edit", "Write", "PowerShell", "Bash", "Grep"):
            with self.subTest(tool=tool):
                self.assertEqual(
                    _run_hook(self._payload(950_001, f"c-{tool}.jsonl", tool), self.tmp),
                    (0, ""))

    def test_a_guessed_denominator_never_blocks(self) -> None:
        """🔴 最重要的一條：分母是保守下界時**不得**硬擋（1M session 的真實 18% 會被
        鎖死＝原缺陷換方向再犯，敘事見證據檔 §A-3）。控制組（分母可證）在上面那條。
        """
        rc, err = _run_hook(self._payload(190_000, "floor.jsonl", "Task"), self.tmp)
        self.assertEqual((rc, err), (0, ""), "拿猜出來的分母去硬擋工具了")

    def test_below_the_hard_line_is_allowed(self) -> None:
        self.assertEqual(
            _run_hook(self._payload(700_000, "warn.jsonl", "Task"), self.tmp), (0, ""))

    def test_the_human_escape_hatch_releases_everything(self) -> None:
        env = _isolated_env(self.tmp)
        env["AUTOSDD_CONTEXT_GUARD_OFF"] = "1"
        proc = subprocess.run(
            [sys.executable, str(_HOOK)],
            input=json.dumps(self._payload(950_001, "off.jsonl", "Task")),
            env=env, capture_output=True, encoding="utf-8", errors="replace",
            timeout=180, check=False,
        )
        self.assertEqual((proc.returncode, proc.stderr), (0, ""))

    def test_blocking_does_not_latch(self) -> None:
        """擋一次就放行的東西不是阻斷。它必須一直擋到水位掉下來為止。"""
        payload = self._payload(950_001, "again.jsonl", "WebFetch")
        self.assertEqual(_run_hook(payload, self.tmp)[0], 2)
        self.assertEqual(_run_hook(payload, self.tmp)[0], 2, "第二次就放行＝閂鎖把阻斷吃掉了")

    def test_the_registered_matcher_matches_the_scripts_own_scope(self) -> None:
        """註冊面的 matcher 必須恰好是 `BLOCKING_TOOLS`（寬了白付啟動成本、窄了靜默失效）。
        史料搬至 CrossPlatform_R189_SessionGate_Family_Lock_Audit_Evidence.md〈九-F〉§24。"""
        entries = _wiring().entries_launching(
            _root_settings(), "context_budget_guard", event="PreToolUse")
        matchers = [str(e.get("matcher", "")) for e in entries]
        self.assertEqual(len(matchers), 1, f"PreToolUse 註冊 block 數不是 1：{matchers}")
        self.assertEqual(
            set(matchers[0].split("|")), set(guard.BLOCKING_TOOLS),
            f"註冊 matcher {matchers[0]!r} 與腳本射程 {guard.BLOCKING_TOOLS} 不一致",
        )

    # 🔴 SA-R80-02：matcher＝射程只保證「一起寫錯也一致」；下三條補有效性（永不出現的名字必紅）。
    # 史料搬至 CrossPlatform_R189_SessionGate_Family_Lock_Audit_Evidence.md〈九-F〉§25。
    def test_the_expanding_tools_this_harness_actually_uses_are_blocked(self) -> None:
        """本 harness 真正在用的兩個展開型工具名必須真的被擋（端到端，不是看常數）。"""
        for tool in ("Agent", "Workflow"):
            with self.subTest(tool=tool):
                rc, err = _run_hook(
                    self._payload(950_001, f"reach-{tool}.jsonl", tool), self.tmp)
                self.assertEqual(rc, 2, f"`{tool}` 沒被擋下。stderr={err[:200]}")

    def test_a_blocking_set_that_never_occurs_is_caught(self) -> None:
        """注入自證（純函式，不依賴這台機器有沒有逐字稿）：圈一組不存在的名字必須紅，
        圈得到的必須綠，而**量不到**（空集合）時不得判紅——「量不到 ≠ 量到零」。"""
        observed = {"Read", "Edit", "Agent", "Workflow", "PowerShell"}
        self.assertTrue(guard.blocking_reach_problems(
            ("Task", "WebFetch", "WebSearch"), observed),
            "命中面為 0 的阻斷組沒有被抓出來（這就是 SA-R80-02 的本體）")
        self.assertEqual(guard.blocking_reach_problems(guard.BLOCKING_TOOLS, observed), [])
        self.assertEqual(guard.blocking_reach_problems(("Nope",), set()), [],
                         "量不到就判紅 ⇒ 這條鎖在沒有逐字稿的機器上是恆紅的噪音")

    def test_the_shipped_blocking_set_reaches_this_machines_real_traffic(self) -> None:
        """接到真語料：本機逐字稿裡出現過的工具名，必須與 `BLOCKING_TOOLS` 有交集。

        沒有逐字稿的環境（CI／fresh clone）量不到 ⇒ 依上一條的契約不判紅，但**分母會
        被印出來**，讓「這次其實沒量到」與「量到而且有交集」在輸出上分得開。
        """
        names: set[str] = set()
        base = planner.project_transcript_dir(_REPO_ROOT)
        paths = sorted((p for p in base.glob("*.jsonl") if p.is_file()),
                       key=lambda p: p.stat().st_mtime, reverse=True)[:6] \
            if base.is_dir() else []
        for path in paths:
            with path.open(encoding="utf-8", errors="replace") as handle:
                for line in handle:
                    if '"tool_use"' not in line:
                        continue
                    try:
                        rec = json.loads(line)
                    except ValueError:
                        continue
                    message = rec.get("message")
                    for block in (message or {}).get("content") or []:
                        if isinstance(block, dict) and block.get("type") == "tool_use":
                            names.add(str(block.get("name") or ""))
        self.assertEqual(
            guard.blocking_reach_problems(guard.BLOCKING_TOOLS, names), [],
            f"實測 {len(paths)} 支逐字稿共 {len(names)} 種工具名：{sorted(names)}")


# ═══════════════════════════════════════ R79 續航協定（ADR-XPLAT-004）的回歸鎖
# 這一段守的性質與上面四類**不同**：上面守 context 水位，這裡守**額度**。兩者是兩個
# 分母（window vs 計費週期），混為一談是本題最常見的錯誤——額度耗盡當下水位可能只有
# 20%，阻斷模式的四道放行條件會全數放行。鎖也照這條界線分開寫。

sys.path.insert(0, str(_REPO_ROOT / "tools"))
# R81 缺口 A／B 的落地處；R84／ARCH-10 把它改成裸名 import（原行超出 line-length，折開）。
import quota_escalation as escalation  # noqa: E402
import relay_machine  # noqa: E402  # v2.1.13 G3+G4：接力狀態機＋哨兵自癒的家
import resume_route  # noqa: E402  # v2.1.13 G1：喚醒 argv 權限姿態＋A-PRE 預檢的家
import sentinel_lifecycle_arm  # noqa: E402  # armed stamp 存取的家
import transcript_activity as ta  # noqa: E402  # DEF-200-562：寬限提示／切斷通知的辨識
import unattended_authz  # noqa: E402  # DEF-200-575：無人回合時間邊界常數的家

import session_resume_planner as planner  # noqa: E402

#: 全庫逐字稿實測到的**真實字面**（1,180 支檔掃出：session limit 151 筆／
#: monthly spend limit 71 筆）。語料是鎖的地基：判準改壞時要靠它轉紅。
_REAL_SESSION_LIMIT = "You've hit your session limit \u00b7 resets 9am (Asia/Taipei)"
_REAL_SESSION_LIMIT_MM = "You've hit your session limit \u00b7 resets 12:20pm (Asia/Taipei)"
_REAL_SPEND_LIMIT = ("You've hit your monthly spend limit \u00b7 "
                     "raise it at claude.ai/settings/billing")

#: \u4efb\u610f\u4e00\u500b\u4efb\u52d9\u66f8\u8def\u5f91\uff08\u8173\u672c\u7522\u751f\u5668\u662f\u7d14\u5b57\u4e32\u62fc\u63a5\uff0c\u4e0d\u78b0\u78c1\u789f\uff09\u3002\u523b\u610f\u7531 `tempfile` \u63a8\u5c0e\u800c\u4e0d\u662f
#: \u5beb `C:\tmp\...` \u5b57\u9762\u2014\u2014`test_platform_neutral_paths` \u6709\u4e00\u9053\u300c\u4e0d\u5f97\u51fa\u73fe\u5047\u7684 Windows
#: \u78c1\u789f\u6a5f\u8def\u5f91\u300d\u5224\u6e96\uff0c\u800c\u5b83\u662f\u5c0d\u7684\uff1a\u5beb\u6b7b\u78c1\u789f\u6a5f\u7684\u6e2c\u8a66\u5728 mac/Linux \u4e0a\u8b80\u8d77\u4f86\u662f\u5047\u4e8b\u5be6\u3002
_A_PLAN = str(Path(tempfile.gettempdir()) / "a_plan.md")


def _quota_transcript(path: Path, text: str, *, real_usage: int = 178_604) -> Path:
    """一支「撞線當下」的逐字稿：正常記錄 ＋ harness 寫的合成錯誤記錄。

    合成記錄的 usage **三欄都在、都是 0**（全庫 135 筆皆然），這正是水位盲區的成因。
    """
    rows = [
        {"type": "assistant", "timestamp": "2026-08-07T00:44:00.000Z",
         "message": {"model": "claude-opus-5[1m]",
                     "usage": _usage(12, 40_000, real_usage - 40_012)}},
        {"type": "assistant", "timestamp": "2026-08-07T00:44:01.000Z",
         "isApiErrorMessage": True,
         "message": {"model": guard.SYNTHETIC_MODEL,
                     "content": [{"type": "text", "text": text}],
                     "usage": {"input_tokens": 0, "cache_creation_input_tokens": 0,
                               "cache_read_input_tokens": 0, "output_tokens": 0}}},
    ]
    path.write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
    return path


class SyntheticUsageBlindnessTest(unittest.TestCase):
    """WHY 全文搬至 CrossPlatform_Guard_Line_History.md〈R115 round-label-ok
    cbg SyntheticUsageBlindnessTest WHY〉節。"""

    def setUp(self) -> None:
        self.tmp = _tmpdir(self)

    def test_the_synthetic_record_must_not_zero_the_water_line(self) -> None:
        path = _quota_transcript(self.tmp / "hit.jsonl", _REAL_SESSION_LIMIT)
        used, peak, model = guard.scan_transcript(path)
        self.assertEqual(used, 178_604,
                         "最後一筆是合成記錄 ⇒ 修復前 used 會被它覆寫成 0，"
                         "水位掉成 0.0%、tier 變 None、守衛靜默")
        self.assertEqual(peak, 178_604)
        self.assertEqual(model, "claude-opus-5[1m]",
                         "合成記錄不得污染 model（window 交叉否決的輸入）")

    def test_a_transcript_of_only_synthetic_records_is_unmeasurable_not_zero(self) -> None:
        """全是合成記錄時要回「量不到」（None），不是「量到零」。

        這兩者混同就是本缺陷的形狀本身；修法若寫成「合成記錄算 0」而不是「整筆跳過」，
        這一條會紅。
        """
        rows = [{"type": "assistant", "message": {
            "model": guard.SYNTHETIC_MODEL,
            "content": [{"type": "text", "text": _REAL_SESSION_LIMIT}],
            "usage": {"input_tokens": 0, "cache_creation_input_tokens": 0,
                      "cache_read_input_tokens": 0, "output_tokens": 0}}}]
        path = self.tmp / "only.jsonl"
        path.write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
        self.assertIsNone(guard.scan_transcript(path)[0])


class QuotaClassifierTest(unittest.TestCase):
    """S1（可等）與 S2（等再久都沒用）必須分得開——本協定最貴的一種誤判。"""

    def test_the_four_real_literals_land_in_the_right_bucket(self) -> None:
        self.assertEqual(guard.classify_limit(_REAL_SESSION_LIMIT), guard.LIMIT_SESSION)
        self.assertEqual(guard.classify_limit(_REAL_SPEND_LIMIT), guard.LIMIT_SPEND)
        self.assertEqual(guard.classify_limit("API Error: 529 Overloaded"),
                         guard.LIMIT_TRANSIENT)
        self.assertEqual(guard.classify_limit("something nobody has seen"),
                         guard.LIMIT_NONE)

    def test_a_drifted_limit_wording_stays_fail_closed(self) -> None:
        """🔴 止血 B 的另一半：措辭漂移（具名 mark 全失手）**不得**變成 `LIMIT_NONE`。

        `_LIMIT_MARKS` 三族字樣全部是實測來的 ⇒ 那是一個會漂移的量測面。漂移後具名
        mark 認不出來，但泛型字樣（舊式裸子字串比對）幾乎不可能一個都不剩 ⇒ 漂移的淨
        效果從「假裝額度已開」變成「多等一輪」，方向與本檔的 fail-closed 契約一致。
        """
        for drifted in ("You've hit your weekly cap for this model",
                        "Request throttled: too many requests",
                        "your quota for the current period is used up"):
            with self.subTest(drifted=drifted):
                self.assertEqual(guard.classify_limit(drifted), guard.LIMIT_UNKNOWN)

    def test_a_prefix_only_classifier_would_be_caught(self) -> None:
        """兩句話的前綴都是 `You've hit your `。只比對前綴的分類器會把 71 筆
        「等待無效」判成可等待 ⇒ 排一支永遠不會成功的工作、每次觸發燒一次探測，
        而真正該做的事（叫人提額）一直沒發生。"""
        self.assertTrue(_REAL_SESSION_LIMIT.startswith("You've hit your "))
        self.assertTrue(_REAL_SPEND_LIMIT.startswith("You've hit your "))
        self.assertNotEqual(guard.classify_limit(_REAL_SESSION_LIMIT),
                            guard.classify_limit(_REAL_SPEND_LIMIT),
                            "兩者被判成同一類＝分類器只看了共同前綴")

    def test_spend_wins_over_session_when_both_words_appear(self) -> None:
        """優先序不是任意的：`monthly spend limit` 必須先判，否則含 `limit` 的
        共同字樣會讓它落進可等待那一桶（fail-open 方向）。"""
        self.assertEqual(
            guard.classify_limit("session ended. " + _REAL_SPEND_LIMIT),
            guard.LIMIT_SPEND)

    def test_unknown_is_fail_closed_by_contract(self) -> None:
        """認不出來時走 `LIMIT_UNKNOWN`，而 `tick_plan` 對它**不重排**。
        寧可叫人，也不要排一支永遠不成的工作。

        🔴 R100：輸入從 `"???"` 換成一句**真的認不出來的撞線訊息**。舊輸入沒有任何撞線
        訊號 ⇒ 新分類下它是 `LIMIT_NONE`，那支鎖會變成在測另一件事（而且是恆綠的那件）。
        """
        verdict = {"open": False, "kind": guard.classify_limit("weekly cap reached"),
                   "rc": 1, "text": "weekly cap reached"}
        decision = planner.tick_plan(
            {"attempts": 0, "max_attempts": 5}, verdict, _NOON)
        # 🔴 R100：本鎖真正要的是「**不重排**」（不要排一支永遠不成的付費工作），而
        # `action == "stop"` 是它順手多鎖的一個結論。PRD §4.5.10 之後那個結論不再成立
        # （終止的代價是永眠），而「不重排」原封不動：掛回巡邏零 token、`at is None`。
        self.assertNotEqual(decision["action"], "rearm", "認不出來卻排了一支付費重排")
        self.assertIsNone(decision["at"])


_TAIPEI = timezone(timedelta(hours=8))  # 釘死時區：CI runner 是 UTC、本機 +8 ⇒ 差 8 小時
_NOON = datetime(2026, 8, 7, 8, 44, 0, tzinfo=UTC).astimezone(_TAIPEI)


class ResetArithmeticTest(unittest.TestCase):
    """WHY 全文搬至 CrossPlatform_Guard_Line_History.md〈R115 round-label-ok
    cbg ResetArithmeticTest WHY〉節。"""

    def _at(self, hour: int, minute: int = 0) -> datetime:
        return datetime(2026, 8, 7, hour, minute, tzinfo=UTC).astimezone(_TAIPEI)

    def test_the_real_incident_is_sixteen_minutes_not_five_hours(self) -> None:
        """實測那次：08:44 撞線、訊息說 9am ⇒ 只要等 16 分鐘。
        而假設「固定 +5 小時」會排到 13:44——晚 4 小時 44 分。"""
        now = self._at(0, 44)  # UTC 00:44 == Asia/Taipei 08:44
        reset = guard.parse_reset_at(_REAL_SESSION_LIMIT, now)
        self.assertIsNotNone(reset)
        self.assertEqual((reset - now).total_seconds() / 60, 16.0)

    def test_an_already_passed_hour_rolls_to_tomorrow(self) -> None:
        now = self._at(7, 0)  # 15:00 台北
        reset = guard.parse_reset_at(_REAL_SESSION_LIMIT, now)
        self.assertGreater(reset, now, "解成今天的 9am ⇒ 觸發時刻在過去 ⇒ 立刻再撞")
        self.assertEqual(reset.hour, 9)

    def test_across_midnight(self) -> None:
        now = self._at(15, 5)  # 23:05 台北
        reset = guard.parse_reset_at("resets 1am (Asia/Taipei)", now)
        self.assertEqual((reset.hour, reset.minute), (1, 0))
        self.assertGreater(reset, now)

    def test_both_observed_formats_parse(self) -> None:
        """全庫實測到的 7 個值含 `4am` 與 `12:20pm` 兩種格式，都要吃得下。"""
        self.assertEqual(guard.parse_reset_at(_REAL_SESSION_LIMIT_MM, _NOON).minute, 20)
        self.assertEqual(guard.parse_reset_at("resets 4am", _NOON).hour, 4)

    def test_noon_and_midnight_are_not_off_by_twelve(self) -> None:
        self.assertEqual(guard.parse_reset_at("resets 12am", _NOON).hour, 0)
        self.assertEqual(guard.parse_reset_at("resets 12pm", _NOON).hour, 12)

    def test_unparseable_returns_none_so_callers_cannot_guess(self) -> None:
        """`None` 是「我不知道」，呼叫端必須據此拒絕武裝——**不准**退回固定 5 小時。
        猜出來的時刻會讓排程成立、NextRunTime 也拿得到，取證規則照樣綠，但它醒在
        錯的時間：「憑證存在、但憑證不回答那個問題」是最難看見的假綠。"""
        self.assertIsNone(guard.parse_reset_at(_REAL_SPEND_LIMIT, _NOON))
        self.assertIsNone(guard.parse_reset_at("resets 25am", _NOON))
        self.assertIsNone(guard.parse_reset_at("", _NOON))

    def test_five_hours_is_not_a_valid_substitute(self) -> None:
        """觀測到的 7 個 reset 值（3:50am／4am／9am／11pm／12:20pm／12:30pm／6pm）
        **沒有一個**落在 5 小時的固定格點上 ⇒ reset 是滾動視窗，只能觀測不能算。
        這一條就是「`--at` 缺席就固定加 5 小時」是缺陷的證據。"""
        observed = ("3:50am", "4am", "9am", "11pm", "12:20pm", "12:30pm", "6pm")
        minutes = {guard.parse_reset_at(f"resets {v}", _NOON).minute for v in observed}
        self.assertNotEqual(minutes, {0},
                            "全部整點才有可能是固定間隔；實測含 :20/:30/:50")


class LimitEventScanTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = _tmpdir(self)

    def test_the_authoritative_record_is_found(self) -> None:
        path = _quota_transcript(self.tmp / "a.jsonl", _REAL_SESSION_LIMIT)
        event = guard.latest_limit_event(path)
        self.assertEqual(event["kind"], guard.LIMIT_SESSION)
        self.assertIn("resets 9am", event["text"])
        self.assertEqual(event["timestamp"], "2026-08-07T00:44:01.000Z")

    def test_echoes_in_other_record_types_are_ignored(self) -> None:
        """同一句話會被 `queue-operation`／`user`／`attachment` 各複述一份（實測
        同一次撞線在 4 種記錄型別各留一份）。只有 assistant 合成記錄是權威版本；
        把回音也算進來會讓計數與時間戳都失真。"""
        path = self.tmp / "echo.jsonl"
        rows = [
            {"type": "queue-operation", "timestamp": "2026-08-07T00:00:00.000Z",
             "message": {"model": guard.SYNTHETIC_MODEL,
                         "content": [{"type": "text", "text": _REAL_SPEND_LIMIT}]}},
            {"type": "user", "timestamp": "2026-08-07T00:00:01.000Z",
             "content": _REAL_SPEND_LIMIT},
        ]
        path.write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
        self.assertIsNone(guard.latest_limit_event(path))

    def test_no_event_is_none_not_a_fabricated_default(self) -> None:
        path = self.tmp / "clean.jsonl"
        path.write_text(json.dumps(
            {"type": "assistant",
             "message": {"model": "claude-opus-5", "usage": _usage(1, 2, 3)}}) + "\n",
            encoding="utf-8")
        self.assertIsNone(guard.latest_limit_event(path))


class RelayStateTest(unittest.TestCase):
    """狀態塊是整條續航鏈的**地板**：它壞掉時必須大聲，不得靜默補預設。"""

    GOOD = {
        "schema": planner.RELAY_SCHEMA, "session_id": "s", "plan_path": "p",
        "state": "armed", "kind": guard.LIMIT_SESSION, "reset_at": "2026-08-07T09:00:00",
        "reset_source": "transcript-verbatim", "attempts": 0, "max_attempts": 5,
        "allow_resume": False, "task_name": "T", "next_run_time": "2026/8/7 09:02:00",
    }

    def test_round_trip_through_a_human_readable_plan(self) -> None:
        """一份檔、兩個面：人讀六節、機器讀這一塊，沒有第二個家。"""
        doc = "# 可重啟點任務書\n\n## 3. 下一步\n\n內文\n\n" + planner.render_relay(self.GOOD)
        self.assertEqual(planner.parse_relay(doc), self.GOOD)

    def test_broken_block_and_absent_block_are_distinguishable(self) -> None:
        """「沒有武裝過」與「武裝過但狀態壞了」是兩件事，後者要大聲。
        兩者都回 `None` 時必須靠 `has_relay()` 分辨——這是「量不到 ≠ 量到零」
        在狀態檔這一層的形態。"""
        broken = planner.RELAY_BEGIN + "\n{ not json\n" + planner.RELAY_END
        self.assertIsNone(planner.parse_relay(broken))
        self.assertTrue(planner.has_relay(broken))
        self.assertIsNone(planner.parse_relay("沒有任何區塊"))
        self.assertFalse(planner.has_relay("沒有任何區塊"))

    def test_a_healthy_state_has_no_problems(self) -> None:
        self.assertEqual(planner.relay_problems(self.GOOD), [])

    def test_every_required_key_is_actually_required(self) -> None:
        for key in planner.RELAY_REQUIRED:
            with self.subTest(key=key):
                self.assertTrue(
                    planner.relay_problems({k: v for k, v in self.GOOD.items()
                                            if k != key}),
                    f"少了 `{key}` 卻仍判健康 ⇒ 缺鍵會被靜默補預設")

    def test_claiming_armed_without_evidence_is_a_problem(self) -> None:
        """🔴 反事後諸葛在狀態檔這一層：`NextRunTime` 這個**值**才是憑證，
        rc 不是（`Get-ScheduledTask` 對不存在的工作回 rc=0 ⇒ 只讀 rc 是假綠）。"""
        self.assertTrue(planner.relay_problems({**self.GOOD, "next_run_time": ""}))
        self.assertTrue(planner.relay_problems({**self.GOOD, "next_run_time": "   "}))

    def test_a_guessed_reset_may_not_arm(self) -> None:
        """白名單＝7 個字面，逐字釘死（ADR-XPLAT-014 約束 2：不得新造第三個字面；第 7 格
        `harness-cutoff-notice` 是 harness 自報的續接時刻，DEF-200-562，ADR-XPLAT-004 §2.10）。"""
        for guess in ("assumed-5h", "quota-cache", "meter-observed"):
            with self.subTest(guess=guess):
                self.assertTrue(planner.relay_problems({**self.GOOD, "reset_source": guess}))
        pinned = ("transcript-verbatim", "probe-verbatim", "operator", "halt-marker",
                  "operator-asserted", "endpoint-authoritative", "harness-cutoff-notice")
        self.assertEqual(set(relay_machine.RESET_SOURCES), set(pinned))
        for source in pinned:
            with self.subTest(source=source):
                self.assertEqual(
                    planner.relay_problems({**self.GOOD, "reset_source": source}), [])

    def test_terminal_states_need_no_evidence(self) -> None:
        """已放棄／已續跑的狀態不再宣稱有排程，故不受憑證條款約束。"""
        self.assertEqual(
            planner.relay_problems({**self.GOOD, "state": "resumed",
                                    "next_run_time": ""}), [])


@_HEADLESS_ON
class PatrolHandbackIsItsOwnOutcomeTest(unittest.TestCase):
    """PRD §4.5.10 E2／E4／E5：**掛回巡邏 ≠ 終止 ≠ 叫人**，三者在痕跡上必須一眼可辨。"""

    _PLANNER = _REPO_ROOT / "tools" / "session_resume_planner.py"

    def _sentinel_actions(self) -> set:
        """AST 現查 `sentinel_decide()` 的 `action` 字面集合。

        🔴 **不得手抄清單**：手抄就是把同一份清單放進第二個家，而本項立案的成因正是
        一份手抄清單漏了 `probe`（五個分支裡唯一會花錢的那一個）。
        """
        tree = ast.parse(self._PLANNER.read_text(encoding="utf-8"))
        fn = next(n for n in ast.walk(tree)
                  if isinstance(n, ast.FunctionDef) and n.name == "sentinel_decide")
        return {v.value for d in ast.walk(fn) if isinstance(d, ast.Dict)
                for k, v in zip(d.keys, d.values)
                if isinstance(k, ast.Constant) and k.value == "action"
                and isinstance(v, ast.Constant) and isinstance(v.value, str)}

    def test_e5_the_new_event_name_collides_with_nothing(self) -> None:
        """新事件名 ＋ 五個既有 action ＝ **6** 個相異字串。"""
        existing = self._sentinel_actions()
        self.assertEqual(len(existing), 5, f"既有分支不是 5 個：{sorted(existing)}")
        self.assertIn("probe", existing, "分母裡沒有 probe ⇒ 這次又漏了會花錢的那一個")
        self.assertNotIn(planner.PATROL_HANDBACK, existing,
                         "新事件名與既有分支撞名 ⇒ 痕跡上一眼可辨這件事被摧毀")
        self.assertEqual(len(existing | {planner.PATROL_HANDBACK}), 6)

    def test_e2_the_unparseable_reset_no_longer_terminates(self) -> None:
        """E2：解不出 ⇒ 掛回巡邏而非終止。**紅綠自證**＝改回 disarm／escalate 必紅。"""
        for name in ("stop", "disarm", "escalate"):
            self.assertNotEqual(planner.PATROL_HANDBACK, name)
        decision = planner.tick_plan(
            {"attempts": 0, "max_attempts": 5},
            {"open": False, "kind": guard.LIMIT_SESSION, "rc": 1,
             "text": "session limit, no time given"}, _NOON)
        self.assertEqual(decision["action"], planner.PATROL_HANDBACK)

    def test_e3_and_e4_the_control_locks_are_still_present(self) -> None:
        """E3／E4 後設斷言：本節新增了一條依賴那三支既有鎖的路徑 ⇒ 它們被刪時要有人知道。"""
        body = Path(__file__).read_text(encoding="utf-8")
        for name in ("test_a_spend_limit_escalates_instead_of_waiting",
                     "test_the_patrol_interval_bounds_the_post_reset_dead_time",
                     "test_the_idle_threshold_outlives_a_whole_quota_window",
                     "test_transient_retries_without_spending_an_attempt"):
            self.assertIn(f"def {name}(", body, f"`{name}` 不見了 ⇒ 本節的前提沒人守")

    def test_the_rearmed_sentinel_carries_the_sentinel_prefix(self) -> None:
        """🔴 掛回去的那一支必須用**哨兵自己的**工作名，否則它對活性檢查隱形。
        史料搬至 CrossPlatform_R189_SessionGate_Family_Lock_Audit_Evidence.md〈九-F〉§26。"""
        tmp = _tmpdir(self, "handback-")
        plan = tmp / f"{planner.PLAN_PREFIX}sid-lock.md"
        (tmp / "sid-lock.jsonl").write_text("", encoding="utf-8")
        state = {**RelayStateTest.GOOD, "session_id": "sid-lock", "state": "waiting",
                 "kind": "resume", "plan_path": str(plan), "attempts": 0,
                 "max_attempts": 5, "task_name": "AutoSDD_Resume_sid-lock",
                 "log_path": str(tmp / "log.jsonl"),
                 "transcript": str(tmp / "sid-lock.jsonl")}
        plan.write_text("# 任務書\n\n" + planner.render_relay(state),
                        encoding="utf-8", newline="\n")
        args = planner.build_parser().parse_args(
            ["--resume-tick", "--plan", str(plan), "--task-name", state["task_name"]])
        seen: dict = {}
        with contextlib.ExitStack() as stack:
            stack.enter_context(unittest.mock.patch.object(
                planner, "probe_quota", lambda *a, **k: {
                    "open": False, "kind": guard.LIMIT_SESSION, "rc": 1,
                    "text": "You've hit your session limit"}))
            stack.enter_context(unittest.mock.patch.object(
                planner, "_schtasks_remove", lambda *a, **k: 0))
            stack.enter_context(unittest.mock.patch.object(
                planner, "_register_and_record",
                lambda pl, st, at, tick: (seen.update(task=st["task_name"], tick=tick),
                                          (0, "已回讀（測試）"))[1]))
            with contextlib.redirect_stdout(io.StringIO()):
                rc = planner._resume_tick(args)
        self.assertEqual(rc, 0)
        self.assertTrue(seen["task"].startswith(sentinel_lifecycle.TASK_PREFIX),
                        f"重新武裝的工作名 {seen['task']!r} 沒有哨兵前綴 ⇒ 對活性檢查隱形")
        self.assertEqual(seen["tick"], planner.SENTINEL_TICK, "掛回去的是續航 tick，不是巡邏")

    def _handback_tick(self, task_name: str, probe: dict) -> dict:
        """跑一次 `_resume_tick()` 走到 PATROL_HANDBACK；回 `{rc, events, removed, alerts}`。

        `_schtasks_remove`／`append_log`／`escalation.alert` 都換成 spy（不碰真排程器、
        不寫真痕跡）；`_register_and_record` 回假憑證。
        """
        tmp = _tmpdir(self, "handback-self-")
        plan = tmp / f"{planner.PLAN_PREFIX}sid-lock.md"
        (tmp / "sid-lock.jsonl").write_text("", encoding="utf-8")
        state = {**RelayStateTest.GOOD, "session_id": "sid-lock", "state": "waiting",
                 "kind": "sentinel", "plan_path": str(plan), "attempts": 0,
                 "max_attempts": 5, "task_name": task_name,
                 "log_path": str(tmp / "log.jsonl"),
                 "transcript": str(tmp / "sid-lock.jsonl")}
        plan.write_text("# 任務書\n\n" + planner.render_relay(state),
                        encoding="utf-8", newline="\n")
        args = planner.build_parser().parse_args(
            ["--resume-tick", "--plan", str(plan), "--task-name", task_name])
        out = {"events": [], "removed": [], "alerts": []}
        with contextlib.ExitStack() as stack:
            stack.enter_context(unittest.mock.patch.object(
                planner, "probe_quota", lambda *a, **k: dict(probe)))
            stack.enter_context(unittest.mock.patch.object(
                planner, "_schtasks_remove",
                side_effect=lambda t: (out["removed"].append(t), 0)[1]))
            stack.enter_context(unittest.mock.patch.object(
                planner, "append_log",
                side_effect=lambda _l, ev, **f: out["events"].append({"event": ev, **f})))
            stack.enter_context(unittest.mock.patch.object(
                planner.escalation, "alert",
                side_effect=lambda r, s, *, loud=True, **_:
                    (out["alerts"].append({"reason": r, "loud": loud}), {})[1]))
            stack.enter_context(unittest.mock.patch.object(
                planner, "_register_and_record", lambda pl, st, at, tick: (0, "已回讀（測試）")))
            stack.enter_context(contextlib.redirect_stdout(io.StringIO()))
            stack.enter_context(contextlib.redirect_stderr(io.StringIO()))
            out["rc"] = planner._resume_tick(args)
        return out

    def test_patrol_handback_from_inside_the_sentinel_never_removes_its_own_job(self) -> None:
        """DEF-200-267 F2-①：`_sentinel_tick` 的 probe 分支直接 `return _resume_tick(args)`
        ⇒ 這條路的 `state["task_name"]` 就是**哨兵自己**。「先拆再武裝」對同名 job 在
        launchd 上＝延後 bootout 拆掉剛被冪等路徑認證 `state = running` 的接班者（2026-09-05
        18:12 實跡：bootout log 只有一行、無 bootstrap）。同名時**不拆只重掛**：
        `_schtasks_remove` 呼叫數必須是 0，且痕跡要說得出「原地重掛」。"""
        own = planner.sentinel_task_name("sid-lock")
        out = self._handback_tick(own, {"open": False, "kind": guard.LIMIT_SESSION, "rc": 1,
                                        "text": "You've hit your session limit"})
        self.assertEqual(out["rc"], 0)
        self.assertEqual(out["removed"], [], "掛回巡邏時拆掉了自己（launchd 上＝哨兵自殺）")
        handback = [e for e in out["events"] if e["event"] == planner.PATROL_HANDBACK]
        self.assertTrue(handback and handback[-1].get("rearmed_inplace") is True,
                        f"痕跡沒說出『原地重掛』：{handback}")

    def test_patrol_handback_from_a_once_resume_task_still_removes_it(self) -> None:
        """控制組：`-Once` 續航排程（名字不是哨兵）已觸發、不會再響 ⇒ 照舊拆掉再掛哨兵。"""
        out = self._handback_tick("AutoSDD_Resume_sid-lock",
                                  {"open": False, "kind": guard.LIMIT_SESSION, "rc": 1,
                                   "text": "You've hit your session limit"})
        self.assertEqual(out["removed"], ["AutoSDD_Resume_sid-lock"])
        handback = [e for e in out["events"] if e["event"] == planner.PATROL_HANDBACK]
        self.assertIs(handback[-1].get("rearmed_inplace"), False)

    def test_the_probe_text_is_persisted_in_the_probed_event(self) -> None:
        """DEF-200-266 L4：`probed` 事件此前只記 rc/kind/open ⇒ 假陰性那次「哪個子字串命中」
        **量不到**（§5-1）。`verdict["text"]` 早就算好只是沒寫 ⇒ 必記進痕跡。"""
        out = self._handback_tick(planner.sentinel_task_name("sid-lock"),
                                  {"open": False, "kind": guard.LIMIT_UNKNOWN, "rc": 0,
                                   "text": "some drifted output", "source": "claude-p/text"})
        probed = [e for e in out["events"] if e["event"] == "probed"]
        self.assertTrue(probed)
        self.assertEqual(probed[-1].get("text"), "some drifted output")
        self.assertEqual(probed[-1].get("source"), "claude-p/text")

    def test_rc_zero_but_unclassified_alerts_loudly_instead_of_silently_patrolling(self) -> None:
        """L4：三層憑證都給不出正向、rc 卻是 0 ⇒ 仍掛回巡邏（不猜），但必須 **loud alert**
        附輸出——這一格是「機制蓋好了但輸出漂移」唯一可偵測點。修前：靜默掛回巡邏 25 分鐘。"""
        out = self._handback_tick(planner.sentinel_task_name("sid-lock"),
                                  {"open": False, "kind": guard.LIMIT_UNKNOWN, "rc": 0,
                                   "text": "???", "source": "claude-p/text"})
        loud = [a for a in out["alerts"] if a["loud"] and "???" in a["reason"]]
        self.assertTrue(loud, f"rc=0 ∧ unknown 沒有附輸出的 loud alert：{out['alerts']}")
        # 控制組：rc≠0 的正常撞線（認得出來）不得因此多叫一次人。
        quiet = self._handback_tick(planner.sentinel_task_name("sid-lock"),
                                    {"open": False, "kind": guard.LIMIT_SESSION, "rc": 1,
                                     "text": "You've hit your session limit"})
        self.assertEqual([a for a in quiet["alerts"] if a["loud"]], [])

    def test_the_spend_exception_still_escalates_not_patrols(self) -> None:
        """兩個例外之一：月度支出上限等到天荒地老都不會回來 ⇒ 必須叫人，不得掛回巡邏。"""
        decision = planner.tick_plan(
            {"attempts": 0, "max_attempts": 5},
            {"open": False, "kind": guard.LIMIT_SPEND, "rc": 1,
             "text": _REAL_SPEND_LIMIT}, _NOON)
        self.assertEqual(decision["action"], "stop")
        self.assertNotEqual(decision["action"], planner.PATROL_HANDBACK)


class ProbeOpennessIsAPositiveVerdictTest(unittest.TestCase):
    """WHY 全文搬至 CrossPlatform_Guard_Line_History.md〈R115 round-label-ok
    cbg ProbeOpennessIsAPositiveVerdictTest WHY〉節。"""

    def setUp(self) -> None:
        # DEF-200-574：本類量的是**有人姿態**的計算面。無人視窗跑全套時行程環境帶
        # `AUTOSDD_UNATTENDED=1`，`probe_quota()` 走 INV1 不付費分支 ⇒ 修前六支直接紅
        # （含兩支自己 patch `subprocess.run` 的）；在這裡釘一次，`_probe()` 再釘一次是給
        # 「測試自己刻意設值」的那條路用的。
        self.enterContext(unittest.mock.patch.dict(os.environ))
        os.environ.pop(planner.UNATTENDED_ENV, None)

    def _probe(self, rc: int, text: str, stderr: str = "") -> dict:
        """打真的 `probe_quota()`，只把它的 `subprocess.run` 換掉（＝計算面全程真跑）。

        DEF-200-266 F1 起 L0（零成本端點）排在付費探針之前 ⇒ 本 helper 同時把 L0 釘成
        「給不出正向結論」（`create=True`：L0 落地前也要能跑，紅綠才對得上）——否則開發機上
        一份新鮮的額度快取會讓「措辭漂移 ⇒ 不得 open」這條鎖被機器狀態翻綠。
        """
        class _Done:
            returncode, stdout = rc, text

        _Done.stderr = stderr

        with unittest.mock.patch.dict(os.environ), \
             unittest.mock.patch.object(planner.quota_gate, "endpoint_probe_verdict",
                                        create=True, return_value=None), \
             unittest.mock.patch.object(planner.subprocess, "run", return_value=_Done()):
            os.environ.pop(planner.UNATTENDED_ENV, None)  # DEF-200-574：量有人姿態的計算面
            return planner.probe_quota()

    def test_the_probe_helper_is_hermetic_to_an_inherited_unattended_posture(self) -> None:
        """DEF-200-574：無人視窗跑全套時行程環境帶 `AUTOSDD_UNATTENDED=1`，修前本類六支直接紅
        （`probe_quota()` 走 INV1 不付費分支、`run` 根本沒被叫）——helper 自己釘環境，
        外面怎麼設都量同一個計算面。"""
        with unittest.mock.patch.dict(os.environ, {planner.UNATTENDED_ENV: "1"}):
            verdict = self._probe(0, self._REAL_ENVELOPE)
        self.assertTrue(verdict["open"], f"繼承到無人姿態就翻紅：{verdict}")

    #: 2.1.x `claude -p --output-format json` 的 **result 信封**（欄位形狀取自 2026-09-05
    #: 探針自身逐字稿：真 model、真 usage）。`duration_ms=3429` 刻意讓裸子字串 `"429"` 命中
    #: ——那正是 DEF-200-266 假陰性的機制（舊式裸子字串掃整段 stdout，無字邊界）。
    _REAL_ENVELOPE = json.dumps({
        "type": "result", "subtype": "success", "is_error": False, "duration_ms": 3429,
        "duration_api_ms": 3101, "num_turns": 1,
        "result": "Hi! I'm ready to help. What would you like to work on?",
        "session_id": "670412b7-8459-4e73-b9bc-24d9134fa49f", "total_cost_usd": 0.01429,
        "usage": {"input_tokens": 10, "cache_creation_input_tokens": 6829,
                  "cache_read_input_tokens": 13979, "output_tokens": 133},
        "modelUsage": {"claude-haiku-4-5-20251001": {"inputTokens": 10, "outputTokens": 133}},
        "permission_denials": [], "uuid": "8c4d2f1e-0000-4000-8000-000000000429"})

    def test_a_real_result_envelope_with_429_inside_a_number_is_open(self) -> None:
        """DEF-200-266 F1／L1：成功的 result 信封（`is_error=false`）＝那一次呼叫真的花到
        token，是「額度開著」最強的物理證據；數值欄裡的 `429`／鍵名裡的 `limit` 都不得
        推翻它。修前：`"429"` 命中裸子字串 hint ⇒ `unknown` ⇒ open=False（假陰性）。"""
        verdict = self._probe(0, self._REAL_ENVELOPE)
        self.assertTrue(verdict["open"], f"真成功信封被判成未恢復：{verdict}")
        self.assertEqual(verdict["kind"], guard.LIMIT_NONE)
        self.assertIn("envelope", verdict.get("source", ""),
                      "`source` 欄要說得出正向憑證來自信封（L1），不是字樣層")

    def test_an_error_envelope_with_drifted_limit_wording_is_still_closed(self) -> None:
        """控制組：`is_error=true` 的信封只對 result 文字跑字樣層；漂移措辭仍 fail-closed。"""
        verdict = self._probe(1, json.dumps({"type": "result", "is_error": True,
                                             "result": "You've hit your weekly cap"}))
        self.assertFalse(verdict["open"])
        self.assertEqual(verdict["kind"], guard.LIMIT_UNKNOWN)
        # 錯誤信封裡認得出來的字樣照舊分類（session 額度 ⇒ 可等）。
        self.assertEqual(self._probe(1, json.dumps({"type": "result", "is_error": True,
                                                    "result": _REAL_SESSION_LIMIT}))["kind"],
                         guard.LIMIT_SESSION)

    def test_non_json_output_uses_word_boundaries_not_bare_substrings(self) -> None:
        """L2：非 JSON 輸出才走字樣層，且 `429`／`limit` 要字邊界——`3429`／`unlimited`
        不算撞線訊號；真的 `HTTP 429`／`rate limit` 仍要抓到（fail-closed 方向保留）。"""
        self.assertTrue(self._probe(0, "ok (took 3429 ms, unlimited plan)")["open"])
        self.assertFalse(self._probe(0, "error: HTTP 429 from upstream")["open"])
        self.assertEqual(self._probe(0, "rate limit exceeded")["kind"], guard.LIMIT_SESSION)
        self.assertFalse(self._probe(0, "stdout fine", stderr="You've hit your cap")["open"],
                         "stderr 裡的撞線字樣被漏掉 ⇒ 假陽性方向")

    def test_endpoint_open_short_circuits_the_paid_probe(self) -> None:
        """L0（ADR-XPLAT-005 §3.3）：端點快取新鮮且每一軸 <100% ⇒ 不花一個 token 就判
        open；`subprocess.run` 呼叫數必須是 **0**。修前：planner 全檔零端點引用 ⇒ 1。"""
        calls: list = []
        fresh = quota_policy.QuotaState(
            (quota_policy.Axis("five_hour", 4.0, "2026-09-05T15:00:00+00:00"),
             quota_policy.Axis("seven_day", 31.0, "2026-09-08T00:00:00+00:00")),
            "2026-09-05T10:12:00+00:00", "cache")
        with unittest.mock.patch.object(planner.quota_gate, "read_quota",
                                        return_value=fresh), \
             unittest.mock.patch.object(planner.quota_gate, "refresh_quota_blocking",
                                        side_effect=lambda *a, **k: calls.append("refresh")
                                        or False), \
             unittest.mock.patch.object(planner.subprocess, "run",
                                        side_effect=lambda *a, **k: calls.append("claude")):
            verdict = planner.probe_quota()
        self.assertEqual(calls, [], f"端點已說開著卻仍付費探測／刷新：{calls}")
        self.assertTrue(verdict["open"])
        self.assertEqual(verdict.get("source"), "endpoint")

    def test_endpoint_at_100_percent_does_not_short_circuit(self) -> None:
        """控制組：端點任一軸 ≥100% ⇒ L0 **不下負向結論**（reset 字面要靠付費探針帶回），
        照舊走 `claude -p`；量不到（axes 空且刷新失敗）亦然。"""
        exhausted = quota_policy.QuotaState(
            (quota_policy.Axis("five_hour", 100.0, "2026-09-05T15:00:00+00:00"),),
            "2026-09-05T10:12:00+00:00", "cache")
        blank = quota_policy.QuotaState((), "", "no-cache", "no-cache")

        class _Done:
            returncode, stdout, stderr = 0, self._REAL_ENVELOPE, ""

        for state in (exhausted, blank):
            with self.subTest(state=state.source), \
                 unittest.mock.patch.object(planner.quota_gate, "read_quota",
                                            return_value=state), \
                 unittest.mock.patch.object(planner.quota_gate, "refresh_quota_blocking",
                                            return_value=False), \
                 unittest.mock.patch.object(planner.subprocess, "run",
                                            return_value=_Done()) as run:
                verdict = planner.probe_quota()
            self.assertEqual(run.call_count, 1, "端點給不出正向結論卻沒走付費探針")
            self.assertTrue(verdict["open"])
            self.assertNotEqual(verdict.get("source"), "endpoint")

    def test_the_paid_probe_wall_clock_is_the_prd_4_5_10_bound(self) -> None:
        """R-4.5.10-1：付費探針牆鐘 ≤90s；每次醒來只探測一次（rearm 是下一次醒來）。"""
        with unittest.mock.patch.object(planner.quota_gate, "endpoint_probe_verdict",
                                        return_value=None), \
             unittest.mock.patch.object(planner.subprocess, "run", side_effect=OSError) as run:
            planner.probe_quota()
        self.assertLessEqual(wall := run.call_args.kwargs["timeout"], 90, "行程內總時長上限")
        self.assertEqual(wall, resume_route.PROBE_WALL_SECONDS)
        kws = [k.value for n in ast.walk(ast.parse(inspect.getsource(planner.probe_quota)))
               if isinstance(n, ast.Call) for k in n.keywords if k.arg == "timeout"]
        self.assertEqual(list(map(ast.unparse, kws)), ["resume_route.PROBE_WALL_SECONDS"])

    def test_a_drifted_limit_wording_with_rc_zero_is_not_open(self) -> None:
        """**本項唯一的止血斷言**：rc=0 ＋ 分類器不認識的限流措辭 ⇒ 必須**不是** open。"""
        verdict = self._probe(0, "You've hit your weekly cap for this model")
        self.assertFalse(verdict["open"],
                         "措辭漂移 ＋ rc=0 被判成『額度已恢復』⇒ 喚醒會直接撞牆")
        self.assertEqual(verdict["kind"], guard.LIMIT_UNKNOWN)

    def test_red_the_old_condition_would_have_called_that_shape_open(self) -> None:
        """**紅綠自證**：把條件退回 `kind == LIMIT_UNKNOWN` 會讓同一個輸入判成 open。"""
        verdict = self._probe(0, "You've hit your weekly cap for this model")
        self.assertTrue(verdict["rc"] == 0 and verdict["kind"] == guard.LIMIT_UNKNOWN,
                        "舊條件的兩個合項都成立才證明退回去真的會翻成 open")

    def test_a_clean_probe_answer_is_still_open(self) -> None:
        """控制組：真的通過時仍必須是 open（fail-closed 不得變成 fail-never）。"""
        self.assertTrue(self._probe(0, '{"result":"ok"}')["open"])
        self.assertFalse(self._probe(1, '{"result":"ok"}')["open"],
                         "rc 非零仍是 open ⇒ 那一行的 rc 那一半掉了")


class TickDecisionTest(unittest.TestCase):
    """醒來之後**該做什麼**的唯一判定。這裡是整條鏈的大腦，五個分支逐一釘死。"""

    BASE = {"attempts": 0, "max_attempts": 5, "task_name": "T", "plan_path": "P"}

    def _tick(self, kind: str, text: str, *, is_open: bool = False, **over):
        return planner.tick_plan(
            {**self.BASE, **over},
            {"open": is_open, "kind": kind, "rc": 0 if is_open else 1, "text": text},
            _NOON)

    def test_quota_open_resumes(self) -> None:
        decision = self._tick(guard.LIMIT_NONE, "ok", is_open=True)
        self.assertEqual((decision["action"], decision["state"]), ("resume", "resumed"))

    def test_spend_limit_never_reschedules(self) -> None:
        """等再久都不會回來。重排等於每次觸發燒一次探測，而該做的事一直沒做。"""
        decision = self._tick(guard.LIMIT_SPEND, _REAL_SPEND_LIMIT)
        self.assertEqual(decision["action"], "stop")
        self.assertIn("提額", decision["reason"])

    def test_transient_retries_without_spending_an_attempt(self) -> None:
        """壞的是別的東西，不是額度。計入 attempts 的話幾次 502 就把重試預算吃光。"""
        decision = self._tick(guard.LIMIT_TRANSIENT, "API Error: 500 Internal server error")
        self.assertEqual(decision["action"], "rearm")
        self.assertEqual((decision["at"] - _NOON).total_seconds(),
                         planner.TRANSIENT_RETRY_SECONDS)

    def test_still_closed_rearms_from_the_newly_observed_reset(self) -> None:
        """自我校正：新的 reset 從**新訊息**讀，不是固定退避。"""
        decision = self._tick(guard.LIMIT_SESSION, "resets 10am (Asia/Taipei)")
        self.assertEqual(decision["action"], "rearm")
        self.assertEqual(decision["at"].hour, 10)
        self.assertEqual(decision["at"].minute, planner.RESET_SKEW_SECONDS // 60)

    def test_still_closed_without_a_parseable_reset_refuses_to_guess(self) -> None:
        """🔴 R100／PRD §4.5.10 登記改法：本鎖此前同時鎖住**兩件**事，只有一件是對的。
        史料搬至 CrossPlatform_R190_FixRound_Evidence.md〈九-F〉§51。"""
        decision = self._tick(guard.LIMIT_SESSION, "session limit, no time given")
        self.assertEqual(decision["action"], planner.PATROL_HANDBACK)
        self.assertNotEqual(decision["state"], "abandoned")
        self.assertIn("拒絕", decision["reason"])

    def test_the_attempt_cap_actually_stops(self) -> None:
        """沒有硬上限的重排會在額度最緊的時候持續燒。上界＝5 × 一次探測 ≈ 16 萬 tokens。

        🔴 R100：上限要保護的是**不要再燒**，不是**要死掉**。巡邏只讀逐字稿＋一次
        `stat`、零 token ⇒ 目的達成而永眠消失。新增的那格斷言（`action != "rearm"`
        且 `at is None`）是把「不再燒」變成可查的——否則改完之後沒有人守得住原本的目的。
        """
        decision = self._tick(guard.LIMIT_SESSION, _REAL_SESSION_LIMIT,
                              attempts=planner.MAX_PROBE_ATTEMPTS - 1)
        self.assertEqual(decision["action"], planner.PATROL_HANDBACK)
        self.assertNotEqual(decision["state"], "abandoned")
        self.assertIsNone(decision["at"], "還排了一個時刻 ⇒ 又會產生付費探測")

    def test_one_below_the_cap_still_rearms(self) -> None:
        """雙邊帶：上限要真的在那一格才生效，不能提前一格就放棄（那是另一種失效）。"""
        decision = self._tick(guard.LIMIT_SESSION, _REAL_SESSION_LIMIT,
                              attempts=planner.MAX_PROBE_ATTEMPTS - 2)
        self.assertEqual(decision["action"], "rearm")


def _outside_single_quoted(script: str) -> tuple[str, bool]:
    """把 PowerShell 單引號字串的內容剝掉，回傳（落在字串**外**的殘餘, 全部閉合與否）。

    文法很小且完整（`'` 進入；`''` 是字面單引號；落單 `'` 結束）。刻意不外呼
    `powershell.exe`（mac/Linux 也要跑）；與真 tokenizer 的一致性已由 R79 兩地對照
    證過——實測數字原文＝Resume 證據檔 §L-4.17。
    """
    out: list[str] = []
    i, n, in_str = 0, len(script), False
    while i < n:
        ch = script[i]
        if not in_str:
            if ch == "'":
                in_str = True
            else:
                out.append(ch)
            i += 1
        elif ch == "'" and i + 1 < n and script[i + 1] == "'":
            i += 2                      # 跳脫過的字面單引號，仍在字串內
        elif ch == "'":
            in_str = False
            i += 1
        else:
            i += 1
    return "".join(out), not in_str


class EnduranceWiringTest(unittest.TestCase):
    """武裝路徑的接線：schtasks Action 必須叫回 runner，不是內嵌一份任務書全文。"""

    #: 含撇號的**合法** Windows 路徑（`O'Brien` 是真實會出現的使用者名）。刻意由
    #: `tempfile` 推導而不寫死磁碟機字面——`test_platform_neutral_paths` 有一道
    #: 「不得出現假的 Windows 磁碟機路徑」判準，而它是對的。
    _NASTY_PLAN = str(Path(tempfile.gettempdir()) / "O'Brien" / "a_plan.md")
    #: 惡意 `--task-name`：閉合前一個單引號、插一段自己的指令、再開一個新字串。
    _NASTY_TASK = "AutoSDD'; Write-Output PWNED; '"

    def test_an_apostrophe_in_the_plan_path_stays_inside_the_string(self) -> None:
        """🔴 R79 複審修的缺陷：五個內插點未跳脫（`O'Brien` 即炸，失效在 powershell 端）。
        判準看**產出**不看「呼叫過某函式」：路徑不得落到單引號字串外、字串全閉合；
        `_ps_single_quote` 改恆等即紅。立案全文＝Resume 證據檔 §L-4.24。
        """
        script = planner.endurance_schtasks_script(self._NASTY_PLAN, "T", "'09:00'")
        outside, closed = _outside_single_quoted(script)
        self.assertTrue(closed, "含撇號的合法路徑讓某個單引號字串沒有閉合 ⇒ 整段腳本語法錯")
        self.assertNotIn("Brien", outside,
                         "路徑的一部分逃出單引號字串，會被 PowerShell 當成指令解析")

    def test_a_task_name_cannot_escape_the_string_and_become_a_command(self) -> None:
        """同一個缺陷的**注入**那一維，必須與上一題分開跑。

        🔴 兩者放同一份腳本會互相遮蔽：路徑那個撇號會開一個永不閉合的字串把 payload
        整段吞進去，於是注入這一維量到 0（HANDOFF 包第一版實測 A_TOKENS 由 70 崩到 22）。
        分兩題是判準的一部分，不是風格。
        """
        script = planner.endurance_schtasks_script(_A_PLAN, self._NASTY_TASK, "'09:00'")
        outside, closed = _outside_single_quoted(script)
        self.assertTrue(closed, "惡意 task-name 讓某個單引號字串沒有閉合")
        # 🔴 R84／C3-P1：判準由 `Write-Output` 換成 `PWNED`——不是放寬，是換成唯一標記
        # （前者是腳本自己也合法在用的動詞＝假紅）。全文＝Resume 證據檔 §L-4.5。
        self.assertNotIn("PWNED", outside,
                         "payload 逃出單引號字串、成為一段會被真的執行的獨立指令")

    def test_the_principal_fallback_leaves_a_trace(self) -> None:
        """🔴 R84／C3-P1：S4U → 預設 Principal 的回退分支**必須留痕跡**——修前「S4U
        生效」與「已回退」在憑證上同形，兩層一起失效即黑框且工具側查不到。
        立案全文＝Resume 證據檔 §L-4.25。
        """
        script = planner.endurance_schtasks_script(_A_PLAN, "T", "'09:00'")
        catch = next(line for line in script.splitlines()
                     if line.startswith("catch {"))
        self.assertIn("PRINCIPAL-FALLBACK", catch,
                      "回退分支又變回靜默 ⇒ 事後無從得知這台機器到底跑在哪個 Principal")
        self.assertIn("Format-List LogonType,RunLevel,UserId", script,
                      "憑證沒有印出實際生效的 Principal ⇒ 回退是不可觀測的")

    def test_the_new_evidence_lines_do_not_break_the_next_run_time_credential(self) -> None:
        """🔴 上一條加的輸出**絕不可**動到 `next_run_time()`——它是本 repo 反〈事後諸葛〉
        取證規則的機械形態（拿不到非空字串就不准宣稱已排程），弄壞它比彈窗嚴重得多。
        史料搬至 CrossPlatform_Guard_Line_History_2.md〈R190 收尾棒〉§5。 round-label-ok"""
        evidence = ("TaskName       : AutoSDD_Sentinel_x\n"
                    "LastRunTime    : 2026/8/11 10:00:00\n"
                    "LastTaskResult : 0\n"
                    "NextRunTime    : 2026/8/11 10:15:00\n")
        principal = "\nLogonType : InteractiveToken\nRunLevel  : Limited\nUserId    : W\\me\n"
        self.assertEqual(planner.next_run_time(evidence), "2026/8/11 10:15:00")
        self.assertEqual(planner.next_run_time(evidence + principal), "2026/8/11 10:15:00")
        self.assertEqual(
            planner.next_run_time("PRINCIPAL-FALLBACK=default-interactive\n"
                                  + evidence + principal), "2026/8/11 10:15:00")

    def test_the_escaper_doubles_every_apostrophe(self) -> None:
        """跳脫函式本身的直接判準——上面兩題是產出面，這一題讓「被改成恆等」當場點名。"""
        self.assertEqual(planner._ps_single_quote("a'b''c"), "a''b''''c")
        self.assertEqual(planner._ps_single_quote("no quotes"), "no quotes")

    def test_the_evidence_template_escapes_its_task_name_too(self) -> None:
        """取證指令與註冊腳本是**兩個**內插點：只修其中一個＝另一個仍可被注入。"""
        rendered = planner._EVIDENCE_TEMPLATE.format(
            task=planner._ps_single_quote(self._NASTY_TASK))
        outside, closed = _outside_single_quoted(rendered)
        self.assertTrue(closed)
        self.assertNotIn("Write-Output", outside)

    def test_the_action_calls_the_runner_not_a_model_turn(self) -> None:
        """🔴 R79 修的缺陷：舊 Action 把整份任務書內嵌進 `-Command` 當 prompt
        ⇒ 任務書一長就撞命令列長度上限，且骨架裡的 `TODO:` 佔位會被當成指令
        餵給無人看管的那一跑。改成叫回本檔後，醒來的第一段是確定性的 Python。"""
        argument = planner.runner_action_argument(_A_PLAN, "T")
        self.assertIn("--resume-tick", argument)
        self.assertIn("session_resume_planner.py", argument)
        self.assertNotIn("-p -r", argument, "Action 不該直接開一個模型回合")

    def test_the_script_refuses_to_register_without_the_plan(self) -> None:
        """「任務書不存在就中止」必須寫在 **Action 自己**裡——任務書不存在時，
        沒有人讀得到寫在它裡面的規則。"""
        script = planner.endurance_schtasks_script(_A_PLAN, "T", "'09:00'")
        self.assertIn("Test-Path", script)
        self.assertIn("throw", script)

    def test_registration_always_carries_its_own_evidence_step(self) -> None:
        script = planner.endurance_schtasks_script(_A_PLAN, "T", "'09:00'")
        self.assertIn("Get-ScheduledTaskInfo", script)
        self.assertIn("NextRunTime", script)

    def test_the_four_wake_settings_are_all_present(self) -> None:
        """四項缺一即漏跑（`schtasks-wake-to-run`）。建構 cmdlet 的參數名與物件屬性名
        極性相反，所以這裡比對的是**參數名**那一組。"""
        script = planner.endurance_schtasks_script(_A_PLAN, "T", "'09:00'")
        for flag in ("-StartWhenAvailable", "-WakeToRun",
                     "-AllowStartIfOnBatteries", "-DontStopIfGoingOnBatteries"):
            with self.subTest(flag=flag):
                self.assertIn(flag, script)

    def test_the_action_uses_a_no_console_interpreter(self) -> None:
        """🔴 R79／R80：Action 的載具必須是本 repo 唯一那支不配置 console 的解析器
        （`guard.quiet_python()`），不是某個平台字面（`pythonw.exe` 在 POSIX 上不存在，
        R80 訂正）。三格判準：①產生的腳本真的用了那個值；②planner 必須呼叫該唯一真相源
        而非自算一份；③Windows 上它必須真的解析到 `pythonw.exe`（僅③是平台條件斷言）。
        完整立案敘事見證據檔 §I-14。
        """
        script = planner.endurance_schtasks_script(_A_PLAN, "T", "'09:00'")
        self.assertIn(planner._ps_single_quote(guard.quiet_python()), script)
        self.assertIn("guard.quiet_python()", _PLANNER.read_text(encoding="utf-8"),
                      "載具解析必須委派給唯一真相源 guard.quiet_python()，不得自己算一份")
        if os.name == "nt":
            self.assertTrue(guard.quiet_python().lower().endswith("pythonw.exe"),
                            f"Windows 上的無 console 載具解析錯了：{guard.quiet_python()}")

    def test_the_principal_is_s4u_first_with_a_non_elevated_fallback(self) -> None:
        """雙向鎖：S4U 先試、非提權回退分支必須存在（對齊 install_windows_nightly.ps1）。
        沿革已搬至 CrossPlatform_R127_Guard_Prose_Migration.md。"""
        script = planner.endurance_schtasks_script(_A_PLAN, "T", "'09:00'")
        self.assertIn("-LogonType S4U", script)
        self.assertNotIn("-LogonType Interactive", script)
        self.assertLess(script.index("-Principal $principal"),
                        script.index("catch { Register-ScheduledTask"),
                        "S4U 必須是 try 的那一支，回退才有意義")

    def test_the_audit_trail_has_exactly_one_home(self) -> None:
        """🔴 端到端實測抓到的真缺陷：痕跡鍵用 session id 會分裂成兩個檔，而「早期
        失敗」那一行剛好落在沒人看的那個檔 ⇒ 鍵只能是任務書路徑。
        全文＝Resume 證據檔 §L-4.26。
        """
        plan = _tmpdir(self) / "some_plan.md"
        self.assertEqual(planner.endurance_log_path(plan),
                         planner.endurance_log_path(Path(str(plan))))
        self.assertIn("some_plan", planner.endurance_log_path(plan).name)
        source = _PLANNER.read_text(encoding="utf-8")
        tick = source[source.index("def _resume_tick"):]
        first = tick.index('append_log(log, "woken"')
        self.assertNotIn("parse_relay", tick[:first],
                         "開場留痕之前就去讀狀態塊 ⇒ 讀不出來時那一行永遠不會被寫")

    def test_the_time_gate_runs_after_the_first_trace_line_and_before_the_probe(self) -> None:
        """DEF-200-516：時間閘在開場留痕之後、探測之前，且只住在續航 tick（不入哨兵 tick）。"""
        source = _PLANNER.read_text(encoding="utf-8")
        funcs = {n.name: n for n in ast.walk(ast.parse(source)) if isinstance(n, ast.FunctionDef)}

        def first_call_line(fn: ast.FunctionDef, name: str, *, first_arg: str | None = None) -> int:
            hits = [c.lineno for c in ast.walk(fn) if isinstance(c, ast.Call)
                    and name in (getattr(c.func, "id", None), getattr(c.func, "attr", None))
                    and (first_arg is None or any(
                        isinstance(a, ast.Constant) and a.value == first_arg for a in c.args))]
            self.assertTrue(hits, f"{fn.name} 裡找不到對 {name}({first_arg or ''}…) 的呼叫")
            return min(hits)

        tick = funcs["_resume_tick"]
        woken = first_call_line(tick, "append_log", first_arg="woken")
        gate = first_call_line(tick, "reset_not_reached")
        probe = first_call_line(tick, "probe_quota")
        self.assertLess(woken, gate, "時間閘跑在開場留痕之前 ⇒ 早醒的那一跑沒有任何痕跡")
        self.assertLess(gate, probe, "時間閘跑在探測之後 ⇒ 早醒仍會探測（探測有網路補量的副作用）")
        sentinel_calls = {getattr(c.func, "attr", getattr(c.func, "id", None))
                          for c in ast.walk(funcs["_sentinel_tick"]) if isinstance(c, ast.Call)}
        self.assertNotIn("reset_not_reached", sentinel_calls,
                         "哨兵 tick 也呼叫了時間閘 ⇒ 時間判斷有了第二個家（sentinel_decide 已判）")

    def test_the_schtasks_script_has_a_single_once_trigger_and_no_repetition(self) -> None:
        """前提釘（修前後皆綠）：Windows 續航排程只有單一 `-Once` 觸發器；加 Repetition 要重審。"""
        script = planner.endurance_schtasks_script(_A_PLAN, "T", "'09:00'")
        self.assertIn("New-ScheduledTaskTrigger -Once -At", script)
        self.assertNotIn("Repetition", script, "Windows 續航排程有了重複觸發 ⇒ 請重審 DEF-200-516")

    def test_quota_is_not_wired_into_the_context_blocking_path(self) -> None:
        """🔴 額度 ≠ context 水位。額度耗盡時水位可能只有 ~18%（本輪實測），
        阻斷模式的四道放行條件會全數放行——把額度掛進那支守衛就是讓一個東西
        假裝能做兩件事。這一條釘住「沒有掛上去」。"""
        source = _HOOK.read_text(encoding="utf-8")
        body = source[source.index("def block_verdict"):]
        # 🔴 R81 擴一組：額度那條路徑**也**不得從 `block_verdict()` 內被觸發。
        # 史料搬至 CrossPlatform_R189_SessionGate_Family_Lock_Audit_Evidence.md〈九-F〉§27。
        for name in ("classify_limit", "parse_reset_at", "latest_limit_event",
                     "quota_gate", "read_quota", "quota_tier_of"):
            with self.subTest(name=name):
                self.assertNotIn(name, body, f"`{name}` 被接進阻斷路徑了")

    def test_the_quota_axis_is_a_separate_path_not_a_missing_one(self) -> None:
        """🔴 R81 補上這條鎖**反向的那一半**（SA-B1 抓到的形態）。

        分母 0 的鎖恆綠 ⇒ 這一條要求 quota 有一條**存在且獨立**的路徑（`quota_gate()`
        存在、被 `main()` 呼叫、不碰 context 三個早退符號）。R82 掃描面搬家與恆紅
        風險全文＝Resume 證據檔 §L-4.16。
        """
        source = _HOOK.read_text(encoding="utf-8")
        gate_src = _QUOTA_GATE.read_text(encoding="utf-8")
        self.assertIn("def quota_gate(", gate_src, "額度軸連一條路徑都沒有")
        gate = gate_src[gate_src.index("def quota_gate("):]
        # 剝註解 ＋ 用詞界比對：不剝時「解釋為什麼不用 may_block」的那行註解自己會命中；
        # 不用詞界時 `quota_tier_of(` 會被 `tier_of(` 掃到。兩個都是掃描器把文字當程式碼。
        gate = "\n".join(ln for ln in gate.splitlines() if not ln.lstrip().startswith("#"))
        for name in (r"\btier_of\(", r"\bmay_block\(", r"\bscan_transcript\("):
            with self.subTest(name=name):
                self.assertIsNone(re.search(name, gate),
                                  f"`{name}` 被接進額度路徑了 ⇒ 兩把尺又共用早退條件")
        body = source[source.index("def main("):source.index("def block_verdict")]
        self.assertIn("quota_gate.quota_gate(", body, "hook 沒有呼叫額度閘 ⇒ 蓋好沒接電")
        # 錨點理由同上一支測試：`transcript_path` 字面本身已被 DEF-200-202 的合法新讀取
        # （取 active_model 用）搬到 `quota_gate.quota_gate(` 之前，改用第一道早退字面。
        self.assertLess(body.index("quota_gate.quota_gate("), body.index("if transcript is None:"),
                        "額度那一呼叫落在 context 的五道早退之後 ⇒ 撞額度時 context 只有 "
                        "~18%，那一支一次都不會被執行（SA-B1 判過的死碼）")

    def test_the_quota_module_boundary_is_one_way_and_fail_open(self) -> None:
        """🔴 R82／Q2-02：①單向——quota_gate 不得 import 本 hook（runpy 起 hook 會二度載入）；
        ②fail-open——hook 對它的 import 走 try/except、缺席為 None。沿革＝R213 證據檔附錄 A-5。"""
        gate_src = _QUOTA_GATE.read_text(encoding="utf-8")
        code = "\n".join(ln for ln in gate_src.splitlines()
                         if not ln.lstrip().startswith("#"))
        self.assertIsNone(re.search(r"^\s*(import|from)\s+context_budget_guard", code,
                                    re.MULTILINE),
                          "額度閘反向 import 了 hook ⇒ hook 會被載入第二次")
        source = _HOOK.read_text(encoding="utf-8")
        head = source[:source.index("\ndef ")]
        self.assertRegex(head, r"try:\s*\n\s*import quota_gate.*\n\s*except Exception.*"
                               r"\n\s*quota_gate = None",
                         "hook 對額度閘是 hard import ⇒ 該模組缺席會連 context 阻斷一起帶走")
        self.assertIn("quota_gate is not None", source,
                      "import 是 fail-open 但呼叫端沒有守 None ⇒ 缺席時改成 AttributeError")


class ArmEnduranceUsesPerSessionTaskNameTest(unittest.TestCase):
    """🔴 R97：`_arm_endurance()`（`--arm-endurance` 實作）未帶顯式 `--task-name` 時 round-label-ok
    此前直接用 `args.task_name`（＝固定的 `DEFAULT_TASK_NAME`）——兩個 session 平行
    武裝會用 `-Force` 靜默互踩覆蓋。修法比照 `--arm-sentinel` 走 per-session 命名。
    """

    def _armed_task_name(self, session_id: str) -> str:
        tmp = _tmpdir(self, "arm-endurance-")
        hit = "You've hit your session limit · resets 3:50am (Asia/Taipei)"
        transcript = tmp / f"{session_id}.jsonl"
        transcript.write_text(json.dumps({
            "type": "assistant",
            "timestamp": datetime.now(UTC).isoformat().replace("+00:00", "Z"),
            "message": {"model": guard.SYNTHETIC_MODEL, "content": [{"text": hit}]}}) + "\n",
            encoding="utf-8", newline="\n")
        plan = tmp / "plan.md"
        plan.write_text("# 任務書\n", encoding="utf-8", newline="\n")
        args = planner.build_parser().parse_args(
            ["--transcript", str(transcript), "--out", str(plan), "--arm-endurance"])
        captured: dict = {}
        with unittest.mock.patch.object(
                planner, "_register_and_record",
                side_effect=lambda plan_, state, at, tick:
                    captured.update(task_name=state["task_name"]) or (0, "cred-stub")):
            with contextlib.redirect_stdout(io.StringIO()):
                rc = planner._arm_endurance(args, transcript, plan)
        self.assertEqual(rc, 0, "武裝失敗 ⇒ 沒有拿到 task_name，測試地板本身垮了")
        return captured["task_name"]

    def test_two_sessions_get_two_different_task_names(self) -> None:
        first = self._armed_task_name("sess-r97-a")
        second = self._armed_task_name("sess-r97-b")
        self.assertNotEqual(first, second,
                            "兩個 session 未帶 --task-name 卻拿到同一個工作名"
                            " ⇒ 平行武裝會用 -Force 靜默互踩")
        self.assertEqual(first, planner.resume_task_name("sess-r97-a"))
        self.assertEqual(second, planner.resume_task_name("sess-r97-b"))


# ══════════════════════════ R79 補洞包：預防性哨兵（ADR-XPLAT-004 §2.6）的回歸鎖
# 🔴 這一段守的是**觸發層**，與上面那一段（判定層）不同。上一段證明了「撞線之後怎麼
# 等」是對的，但整條鏈仍然要人手動去按 `--arm-endurance`——而撞線那一刻沒有人在。
# 本段的每一條都對著同一個問題：**沒有人按的時候，這個機制還會不會動**。


def _sentinel_event(kind: str, text: str, stamp: str = "2026-08-07T00:44:01.000Z") -> dict:
    return {"kind": kind, "timestamp": stamp, "text": text}


def _wait_for(path: Path) -> bool:
    """等一個檔案出現；回「有沒有等到」。detached 子行程沒有可 join 的 handle，
    只能靠副作用取證——所以這裡輪詢而不是 `proc.wait()`（那是刻意的非同步）。"""
    return bool(wait_until(path.is_file, f"出現 {path.name}", interval=0.1))


def _armings(spawned: list[str]) -> list[str]:
    """hook 起過的武裝指令。DEF-200-257 的正解：「不該武裝」直接看它有沒有起，不等一段時間
    猜——等太短會假綠、量延遲校正又會在忙的機器上假紅。"""
    return [line for line in spawned if "--arm-sentinel" in line]


class _StatefulFakeSchedulerBackend:
    """WHY 全文搬至 CrossPlatform_Guard_Line_History.md〈R115 round-label-ok
    cbg _StatefulFakeSchedulerBackend WHY〉節。"""

    def __init__(self) -> None:
        self._jobs: set[str] = set()
        self.arm_calls: list[tuple] = []
        self.name = "test-fake"
        # key 必須對齊**當平台** production 後端：posix 的讀方查 launchd 家的
        # credential 欄，硬編 schtasks 家會讓 posix 斷言讀到空字串（雲端首紅實證）。
        self.credential_key = sb.select().credential_key

    def seed(self, *tasks: str) -> _StatefulFakeSchedulerBackend:
        self._jobs.update(tasks)
        return self

    def arm(self, plan_path, task_name, at_expr, tick, at=None):
        self.arm_calls.append((plan_path, task_name, tick))
        self._jobs.add(task_name)
        return 0, "cred-test-fake"

    def disarm(self, task_name: str) -> int:
        self._jobs.discard(task_name)
        return 0

    def verify_cli(self, task_name: str) -> int:
        return 0 if task_name in self._jobs else 1

    def list_jobs(self, prefix: str) -> list[str]:
        return [j for j in sorted(self._jobs) if j.startswith(prefix)]

    def credential_line(self, moment: str) -> str:
        return f"✅（測試假後端）cred={moment}"

    def evidence_hint(self) -> str:
        return "test-fake-backend：現查 self._jobs（記憶體集合，非真排程器）"


class SentinelDecisionTest(unittest.TestCase):
    """哨兵四分支的唯一判定。每一支單獨可注入，且兩個閾值的**方向**各自被釘住。"""

    def _now(self, hour: int, minute: int = 0) -> datetime:
        return datetime(2026, 8, 7, hour, minute, tzinfo=UTC).astimezone(_TAIPEI)

    def test_a_pending_hit_with_a_future_reset_rearms_to_that_moment(self) -> None:
        """分支①：撞線了、reset 還沒到 ⇒ 重排到 reset+skew，**本次不花任何 token**。

        這一支是哨兵存在的理由：它把「撞線」與「排到正確時刻」之間那段本來需要人的
        空白補起來，而且補的過程完全不需要問伺服器。
        """
        now = self._now(0, 45)  # 08:45 台北；訊息說 9am ⇒ 還有 15 分鐘
        decision = planner.sentinel_decide(
            _sentinel_event(guard.LIMIT_SESSION, _REAL_SESSION_LIMIT), "", 10.0, now)
        self.assertEqual(decision["action"], "arm_reset")
        self.assertEqual(decision["reset_source"], "transcript-verbatim")
        self.assertEqual((decision["at"] - decision["reset_at"]).total_seconds(),
                         planner.RESET_SKEW_SECONDS)
        self.assertEqual((decision["reset_at"].hour, decision["reset_at"].minute), (9, 0))

    def test_a_pending_hit_whose_reset_already_passed_spends_one_probe(self) -> None:
        """分支②：撞線了、reset 已過 ⇒ 這是**唯一**會花額度的一支。

        為什麼不能直接宣告「額度回來了」：reset 是滾動視窗，過了那個時刻不蘊含額度
        真的通了（醒來只要一動就重新起算）。只有問伺服器才知道，所以這一支必須探測。
        """
        # 事件錨在 08:44（台北），訊息說 9am ⇒ reset=09:00；現在已是 15:00。
        decision = planner.sentinel_decide(
            _sentinel_event(guard.LIMIT_SESSION, _REAL_SESSION_LIMIT), "",
            10.0, self._now(7, 0))
        self.assertEqual(decision["action"], "probe")
        self.assertIsNone(decision["at"])

    def test_an_already_handled_hit_is_never_reacted_to_twice(self) -> None:
        """🔴 R80 訂正：這是一支「保留舊介面」的相容性測試，不是現行語意的判準——
        `handled_through` 已降為稽核欄位，`_sentinel_tick` 一律傳空字串。真正守現行
        語意的判準在 `UnhandledLimitDetectionTest`。完整訂正敘事見證據檔 §I-16。
        """
        event = _sentinel_event(guard.LIMIT_SESSION, _REAL_SESSION_LIMIT)
        decision = planner.sentinel_decide(event, event["timestamp"], 10.0, self._now(7))
        self.assertEqual(decision["action"], "patrol", "同一筆事件被重複反應")
        newer = _sentinel_event(guard.LIMIT_SESSION, _REAL_SESSION_LIMIT,
                                "2026-08-07T00:44:02.000Z")
        self.assertEqual(
            planner.sentinel_decide(newer, event["timestamp"], 10.0, self._now(7))["action"],
            "probe", "**新**的一筆撞線被 handled_through 一起吃掉了 ⇒ 哨兵永久失聰")

    def test_a_live_session_keeps_patrolling_for_free(self) -> None:
        """分支③：沒有未處理的撞線、session 還在動 ⇒ 續巡。零 token。"""
        now = self._now(7)
        decision = planner.sentinel_decide(None, "", 60.0, now)
        self.assertEqual(decision["action"], "patrol")
        self.assertEqual((decision["at"] - now).total_seconds(),
                         planner.SENTINEL_INTERVAL_SECONDS)

    def test_an_idle_session_disarms_itself(self) -> None:
        """分支④：工作結束了就下班。留著死哨兵會讓 `Get-ScheduledTask` 給出過期事實
        （本 repo 對「查詢載具給出過期事實」有判例）。"""
        decision = planner.sentinel_decide(
            None, "", planner.SENTINEL_IDLE_SECONDS + 1, self._now(7))
        self.assertEqual((decision["action"], decision["at"]), ("disarm", None))

    def test_the_idle_boundary_is_two_sided(self) -> None:
        """雙邊帶：門檻要真的在那一格才生效。提前一秒下班與永不下班是兩種不同的失效。"""
        self.assertEqual(planner.sentinel_decide(
            None, "", planner.SENTINEL_IDLE_SECONDS - 1, self._now(7))["action"], "patrol")

    def test_a_spend_limit_escalates_instead_of_waiting(self) -> None:
        """本協定最貴的誤判在哨兵這一層的形態：月度上限等到天荒地老都不會回來。"""
        decision = planner.sentinel_decide(
            _sentinel_event(guard.LIMIT_SPEND, _REAL_SPEND_LIMIT), "", 10.0, self._now(7))
        self.assertEqual(decision["action"], "escalate")
        self.assertIn("提額", decision["reason"])

    _STALE = {"sid": "peer-0001", "turns": 30, "span_seconds": 928.0,
              "last_at": "2026-11-14T00:00:00Z"}

    def test_at_sc_25_a_stale_session_disarms_before_the_limit_branch(self) -> None:
        """AT-SC-25（`switch.stale_verdict` 的優先序；WHY＝E2）：未處理撞線（非 SPEND）＋
        `stale` ⇒ `disarm`＋`state=superseded`＋`superseded_by`＋`clear_halt`。E2 那支
        waiting 哨兵醒來時撞線事件仍「未處理」，SUPERSEDED 若排在撞線分支之後（reset 已過
        ⇒ probe），舊 session 會被無人續跑。"""
        event = _sentinel_event(guard.LIMIT_SESSION, _REAL_SESSION_LIMIT)
        for hour in (0, 7):  # reset 未到（arm_reset）與已過（probe）兩側都要被攔
            with self.subTest(hour=hour):
                decision = planner.sentinel_decide(event, "", 10.0, self._now(hour, 45),
                                                   stale=self._STALE)
                self.assertEqual((decision["action"], decision["state"]), ("disarm", "superseded"))
                self.assertEqual(decision["superseded_by"], "peer-0001")
                self.assertTrue(decision["clear_halt"])
                self.assertIsNone(decision["at"])

    def test_at_sc_26_a_spend_limit_still_escalates_even_when_stale(self) -> None:
        """AT-SC-26：`LIMIT_SPEND`＋stale ⇒ 仍 escalate（錢的事只有人能解，不得被吞掉）。"""
        decision = planner.sentinel_decide(
            _sentinel_event(guard.LIMIT_SPEND, _REAL_SPEND_LIMIT), "", 10.0, self._now(7),
            stale=self._STALE)
        self.assertEqual(decision["action"], "escalate")

    def test_at_sc_27_a_week_with_nobody_else_is_byte_identical_to_before(self) -> None:
        """AT-SC-27（整週無人對照）：`stale=None`（沒有更新的 session）⇒ 撞線／idle 各分支
        與修前逐位元組相同——不得因為新增參數就把整週無人的續航也拆掉。"""
        event = _sentinel_event(guard.LIMIT_SESSION, _REAL_SESSION_LIMIT)
        idle = planner.SENTINEL_IDLE_SECONDS + 1
        for args in ((event, "", 10.0, self._now(0, 45)), (event, "", 10.0, self._now(7)),
                     (None, "", 60.0, self._now(7)), (None, "", idle, self._now(7))):
            before = planner.sentinel_decide(*args)
            self.assertEqual(before, planner.sentinel_decide(*args, stale=None))
            self.assertNotIn("state", before)
        self.assertEqual(planner.sentinel_decide(event, "", 10.0, self._now(0, 45))["action"],
                         "arm_reset")

    def test_an_unparseable_reset_refuses_to_guess(self) -> None:
        """解不出時刻就叫人，**不准**退回固定間隔——猜出來的排程會醒在錯的時間，
        而 `NextRunTime` 照樣拿得到＝取證規則全綠的假綠。"""
        decision = planner.sentinel_decide(
            _sentinel_event(guard.LIMIT_SESSION, "session limit, no time given"),
            "", 10.0, self._now(7))
        self.assertEqual(decision["action"], "escalate")
        self.assertIn("拒絕用猜的", decision["reason"])

    def test_the_patrol_interval_bounds_the_post_reset_dead_time(self) -> None:
        """🔴 R80 訂正：原名宣稱「間隔小於最短觀測窗」已被全庫重量證偽（最短窗 0.5 分鐘）。
        真正的性質：間隔決定「reset 之後最壞多久才會有人動作」，窗比間隔短時代價是一次
        探測不是失效。判準是**上界＋shrink-only**。取捨全文見 ADR-XPLAT-004 §2.7；
        訂正敘事見證據檔 §I-16。
        """
        self.assertLessEqual(
            planner.SENTINEL_INTERVAL_SECONDS, 900,
            "巡邏間隔被調大 ⇒ reset 之後的最壞死等時間跟著變長，而巡邏本身零 token、"
            "調大換不到任何東西。特別是**不得**改成 50 分鐘：那個數字是 ScheduleWakeup "
            "`delaySeconds` 上限外溢出來的，schtasks 沒有那個上限（ADR §2.7）")
        # 語料自檢保留：那一筆真實事件的算術仍必須成立，否則上面引的量測失去出處。
        hit = datetime(2026, 8, 7, 0, 44, tzinfo=UTC).astimezone(_TAIPEI)
        window = (guard.parse_reset_at(_REAL_SESSION_LIMIT, hit) - hit).total_seconds()
        self.assertEqual(window, 16 * 60, "語料變了 ⇒ 這個常數的立案量測要重做")

    def test_the_audit_timestamp_cannot_be_overwritten_by_a_caller(self) -> None:
        """`append_log` 的 `at`／`event` 不得被呼叫端覆寫（把兩者移回 `**fields` 之前即紅）。
        R79 實測沿革已搬至 CrossPlatform_R127_Guard_Prose_Migration.md。"""
        log = _tmpdir(self) / "trail.jsonl"
        before = datetime.now(UTC)
        planner.append_log(log, "rearmed", at="2099-01-01T00:00:00+08:00",
                           fire_at="2099-01-01T00:00:00+08:00")
        row = json.loads(log.read_text(encoding="utf-8").strip())
        self.assertEqual(row["event"], "rearmed", "呼叫端蓋掉了事件名")
        written = datetime.fromisoformat(row["at"])
        self.assertLessEqual(before - timedelta(seconds=2), written)
        self.assertLessEqual(written, datetime.now(UTC) + timedelta(seconds=2))
        self.assertEqual(row["fire_at"], "2099-01-01T00:00:00+08:00",
                         "非保留鍵仍須原樣寫進去（不得因為修這個缺陷而變成靜默丟棄）")

    def test_no_caller_passes_the_reserved_keys_any_more(self) -> None:
        """上一條擋住了後果，這一條擋住成因：呼叫端不得再寫 `at=`／`event=`。
        史料搬至 CrossPlatform_R189_SessionGate_Family_Lock_Audit_Evidence.md〈九-F〉§28。"""
        tree = ast.parse(_PLANNER.read_text(encoding="utf-8"))
        calls = [n for n in ast.walk(tree) if isinstance(n, ast.Call)
                 and getattr(n.func, "attr", getattr(n.func, "id", "")) == "append_log"]
        bad = [f"{n.lineno}:{kw.arg}=" for n in calls for kw in n.keywords
               if kw.arg in {"at", "event"}]
        self.assertEqual(bad, [], "呼叫端把保留鍵當 kwarg 傳給 append_log——那會被記錄"
                                  "自己的時間戳／事件名覆寫，讀起來像在設定、實際被靜默忽略")
        fire = sum(1 for n in calls for kw in n.keywords if kw.arg == "fire_at")
        self.assertEqual(fire, 2,
                         "兩個重排站點都要用 fire_at（是「下次何時響」，不是「現在幾點」）")

    def test_the_idle_threshold_outlives_a_whole_quota_window(self) -> None:
        """自我解除門檻必須大於一個完整額度視窗（5 小時）：等額度那段逐字稿本來就
        不會更新，門檻若短於視窗，哨兵會在最需要它的時候把自己拆掉。"""
        self.assertGreater(planner.SENTINEL_IDLE_SECONDS, 5 * 3600)

    # ── R95「哨兵存活四修」修1／修2（ADR §2.9；PRD §4.5.6 A1/A2/A4/A5；立案＝§L-4）──
    def _tick(self, plan: Path, live: Path, tmp: Path, task: str = "T-r95",
              scheduler: object = None) -> dict:
        """跑一次 `_sentinel_tick`：排程器／告警／逐字稿定位全部注入（不碰真排程器）。

        沿革已搬至 CrossPlatform_R122_Guard_Prose_Migration.md〈_tick 的 DEF-200-239 沿革〉。
        """
        args = planner.build_parser().parse_args(
            ["--sentinel-tick", "--plan", str(plan), "--task-name", task])
        calls: dict = {"alert": [], "remove": [], "register": []}
        backend = scheduler if scheduler is not None else _StatefulFakeSchedulerBackend()
        calls["scheduler"] = backend
        with contextlib.ExitStack() as stack:
            stack.enter_context(unittest.mock.patch.object(
                planner.escalation, "alert", side_effect=lambda reason, *a, **k:
                calls["alert"].append((reason, k.get("loud"))) or {}))
            stack.enter_context(unittest.mock.patch.object(
                planner, "_schtasks_remove",
                side_effect=lambda t: calls["remove"].append(t) or 0))
            stack.enter_context(unittest.mock.patch.object(
                planner, "register_endurance", side_effect=lambda s, at, tick:
                calls["register"].append(tick) or (0, "cred-stub")))
            stack.enter_context(unittest.mock.patch.object(
                planner, "resolve_transcript", return_value=live))
            stack.enter_context(unittest.mock.patch.object(
                sb, "select", return_value=backend))
            stack.enter_context(
                unittest.mock.patch("tempfile.gettempdir", return_value=str(tmp)))
            stack.enter_context(contextlib.redirect_stdout(io.StringIO()))
            calls["rc"] = planner._sentinel_tick(args)
        return calls

    def test_a_skeleton_rewrite_preserves_an_existing_relay_block(self) -> None:
        """修1／R-4.5.6-3（A1，紅綠自證：修前整檔覆寫必紅）：骨架重寫不得摧毀 RELAY。"""
        tmp = _tmpdir(self, "relay-keep-")
        transcript = _write_jsonl(tmp / "sess-keep.jsonl", [1000])
        plan = tmp / f"{guard.PLAN_PREFIX}sess-keep.md"
        plan.write_text("# 舊任務書\n\n" + planner.render_relay(RelayStateTest.GOOD),
                        encoding="utf-8", newline="\n")
        with contextlib.redirect_stdout(io.StringIO()):
            rc = planner.main(["--transcript", str(transcript), "--out", str(plan)])
        self.assertEqual(rc, 0)
        text = plan.read_text(encoding="utf-8")
        self.assertEqual(planner.parse_relay(text), RelayStateTest.GOOD,
                         "骨架重寫砸掉／改寫了狀態塊（單檔雙寫者禁令，逐格保留才算數）")
        self.assertIn("## 0. 量測", text, "骨架本身也要真的重寫（不是跳過寫檔）")

    def test_a_smashed_relay_self_heals_instead_of_unregistering(self) -> None:
        """修2／R-4.5.6-4（A2）：狀態塊缺席×逐字稿存在 ⇒ 自癒續巡，不得 unregister，
        且告警注入點必須被叫到（修前直接自我解除＝事故 00:55——哨兵是「主 session
        活著但帳號級撞線」那一格唯一的機械物，它下班＝整格失效）。"""
        tmp = _tmpdir(self, "selfheal-")
        live = _fresh_transcript(tmp, "sess-heal.jsonl")
        plan = tmp / f"{guard.PLAN_PREFIX}sess-heal.md"
        plan.write_text("# 骨架（halt 覆寫後：狀態塊沒了）\n", encoding="utf-8", newline="\n")
        calls = self._tick(plan, live, tmp)
        self.assertEqual(calls["remove"], [], "自癒得了卻仍 unregister（R-4.5.6-4a）")
        self.assertTrue(calls["alert"], "自癒沒經過告警注入點（R-4.5.6-4b）")
        state = planner.parse_relay(plan.read_text(encoding="utf-8"))
        self.assertEqual(state["transcript"], str(live), "最小狀態塊沒把逐字稿接回來")
        self.assertEqual((calls["rc"], calls["register"]), (0, [planner.SENTINEL_TICK]),
                         "自癒後必須續巡（重排哨兵、rc=0）")

    def test_the_three_read_failures_and_the_heal_leave_distinct_traces(self) -> None:
        """A5＋R-4.5.6-4c：三種讀不出與自癒／解除在痕跡檔各自可辨（事故當晚同形）。"""
        tmp = _tmpdir(self, "trace-forms-")
        live = _fresh_transcript(tmp, "sess-forms.jsonl")
        plan = tmp / f"{guard.PLAN_PREFIX}sess-forms.md"
        for content in (None, "# 只有骨架\n",
                        planner.RELAY_BEGIN + "\n{壞掉}\n" + planner.RELAY_END + "\n"):
            plan.unlink(missing_ok=True)
            if content is not None:
                plan.write_text(content, encoding="utf-8", newline="\n")
            self._tick(plan, live, tmp)
        rows = [json.loads(line) for line in
                (tmp / f"autosdd_resume_log_{guard.session_id_of(plan)}.jsonl")
                .read_text(encoding="utf-8").splitlines()]
        events = {row["event"] for row in rows}
        self.assertLessEqual({"sentinel_woken", "sentinel_heal_failed", "sentinel_aborted",
                              "sentinel_selfhealed", "sentinel_rearmed"}, events,
                             f"喚醒鏈各步的事件名沒有分形：{sorted(events)}")
        whys = {row["why"] for row in rows
                if row["event"] in ("sentinel_selfhealed", "sentinel_heal_failed")}
        self.assertEqual(len(whys), 3, f"三種讀不出的痕跡同形（驗屍只能靠推理）：{whys}")

    def test_a_torn_multibyte_plan_self_heals_as_the_fourth_fault(self) -> None:
        """M2：撕裂多位元組任務書＝第四分形（UnicodeDecodeError ⊂ ValueError；原文＝§L-4.29）。"""
        tmp = _tmpdir(self, "torn-")
        live = _fresh_transcript(tmp, "sess-torn.jsonl")
        plan = tmp / f"{guard.PLAN_PREFIX}sess-torn.md"
        plan.write_bytes("# 任務書\n中".encode()[:-1])  # 砍尾 byte＝撕裂多位元組
        calls = self._tick(plan, live, tmp)
        self.assertEqual(calls["remove"], [], "第四分形竟 unregister（M2 禁止）")
        self.assertEqual([loud for _, loud in calls["alert"]], [True],
                         "第四分形沒經 escalation.alert(loud=True) 注入點")
        log = tmp / f"autosdd_resume_log_{guard.session_id_of(plan)}.jsonl"
        rows = [json.loads(ln) for ln in log.read_text(encoding="utf-8").splitlines()]
        whys = {r.get("why", "") for r in rows if r["event"] == "sentinel_selfhealed"}
        self.assertTrue({w for w in whys if "任務書讀不動" in w}, f"痕跡缺第四分形：{whys}")
        self.assertEqual((calls["rc"], calls["register"]), (0, [planner.SENTINEL_TICK]),
                         "自癒後必須續巡")

    def test_the_incident_replay_arms_to_the_observed_reset_with_evidence(self) -> None:
        """A4／R-4.5.6-1/2/6：事故重演（撞線原文逐字）→ 下一巡 arm_reset＋憑證非空。"""
        tmp = _tmpdir(self, "replay-")
        hit = "You've hit your session limit · resets 3:50am (Asia/Taipei)"
        live = tmp / "sess-replay.jsonl"
        live.write_text(json.dumps({
            "type": "assistant",
            "timestamp": datetime.now(UTC).isoformat().replace("+00:00", "Z"),
            "message": {"model": guard.SYNTHETIC_MODEL, "content": [{"text": hit}]}}) + "\n",
            encoding="utf-8", newline="\n")
        plan = tmp / f"{guard.PLAN_PREFIX}sess-replay.md"
        plan.write_text("# 任務書\n", encoding="utf-8", newline="\n")
        planner.write_relay(plan, {**RelayStateTest.GOOD, "kind": "sentinel",
                                   "session_id": "sess-replay", "plan_path": str(plan),
                                   "reset_source": "operator", "reset_at": "",
                                   "task_name": "T-r95", "transcript": str(live),
                                   "log_path": str(tmp / "trail.jsonl")})
        calls = self._tick(plan, live, tmp)
        state = planner.parse_relay(plan.read_text(encoding="utf-8"))
        self.assertEqual((state["state"], state["reset_source"], calls["remove"]),
                         ("waiting", "transcript-verbatim", []),
                         f"撞線沒被下一巡接住（喚醒鏈斷）：{state}")
        self.assertIn("03:50", state["reset_at"], "reset 時刻必須來自逐字稿原文觀測")
        cred = str(state.get(planner.schedule_backend.select().credential_key) or "")
        self.assertTrue(cred.strip(), "武裝憑證是空的卻宣稱 waiting（R-4.5.6-6）")
        self.assertEqual(planner.relay_problems(state), [], "自癒後的狀態塊必須通過體檢")


class SentinelLivenessColumnTest(unittest.TestCase):
    """修3（ADR §2.9）：`--pace`／`--check` 的哨兵活性欄——armed stamp（宣稱）對
    排程器現查（實況）的機械對比；不一致即出聲、一致安靜。平台憑證各一條
    （Win＝NextRunTime 值、mac＝launchctl print rc）由 `schedule_backend` seam 保證。"""

    def test_a_stamp_with_no_live_job_is_loud(self) -> None:
        line = sentinel_lifecycle.liveness_problem("sid-a", True, ["AutoSDD_Sentinel_x"])
        self.assertIn("AutoSDD_Sentinel_sid-a", line)
        self.assertIn("--arm-sentinel", line, "警語必須附重新武裝的路")

    def test_a_consistent_or_unclaimed_state_is_quiet(self) -> None:
        self.assertEqual(sentinel_lifecycle.liveness_problem(
            "sid-a", True, ["AutoSDD_Sentinel_sid-a"]), "")
        self.assertEqual(sentinel_lifecycle.liveness_problem("sid-a", False, None), "",
                         "沒宣稱過武裝＝沒有可對比的東西，不得出聲")

    def test_an_unmeasurable_scheduler_is_not_read_as_dead(self) -> None:
        line = sentinel_lifecycle.liveness_problem("sid-a", True, None)
        self.assertIn("量不到", line, "列舉不到（None）≠ 沒有（[]）——既有判例，不得混同")
        self.assertNotIn("斷線", line)

    def test_both_cli_outlets_are_wired_to_the_column(self) -> None:
        """接線面：`--check` 行為驗證＋`--pace` 結構驗證（pace_report 會記帳，測試內不跑）。"""
        tmp = _tmpdir(self, "liveness-wire-")
        transcript = _write_jsonl(tmp / "sid-b.jsonl", [1000])
        err = io.StringIO()
        with unittest.mock.patch.object(sentinel_lifecycle, "liveness_line",
                                        return_value="🔴 哨兵活性：注入警語"), \
             contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(err):
            rc = planner.main(["--check", "--transcript", str(transcript)])
        self.assertEqual((rc, "哨兵活性：注入警語" in err.getvalue()), (0, True),
                         f"--check 沒接上活性欄：{err.getvalue()!r}")
        main_src = ast.unparse(next(
            n for n in ast.walk(ast.parse(_PLANNER.read_text(encoding="utf-8")))
            if isinstance(n, ast.FunctionDef) and n.name == "main"))
        pace_branch = main_src[main_src.index("args.pace"):
                               main_src.index("args.check_autocompact")]
        self.assertIn("ruling_io.pace_block(", pace_branch, "--pace 區塊沒接到 ruling_io（QVD §9）")
        self.assertIn("liveness_line", inspect.getsource(RIO.pace_block),
                      "--pace 沒接上活性欄（蓋好沒接電）")


class SentinelWiringTest(unittest.TestCase):
    """接線：Action 叫得回哨兵、工作名不互相覆蓋、SessionStart 真的會按下去。"""

    def setUp(self) -> None:
        self.tmp = _tmpdir(self, "sentinel-wire-")

    def test_the_action_calls_the_sentinel_tick_not_the_resume_tick(self) -> None:
        """兩支 tick 的差別只有一件事：要不要花額度。掛錯就是每 15 分鐘燒一次探測。"""
        argument = planner.runner_action_argument(_A_PLAN, "T", planner.SENTINEL_TICK)
        self.assertIn("--sentinel-tick", argument)
        self.assertNotIn("--resume-tick", argument)
        script = planner.endurance_schtasks_script(_A_PLAN, "T", "'09:00'",
                                                   planner.SENTINEL_TICK)
        self.assertIn("--sentinel-tick", script)

    def test_the_default_tick_is_unchanged_for_the_existing_path(self) -> None:
        """控制組：既有續航路徑的預設不得因為多了一個參數而漂掉。"""
        self.assertIn("--resume-tick", planner.runner_action_argument(_A_PLAN, "T"))

    def test_the_task_name_carries_the_session_id(self) -> None:
        """🔴 哨兵是 per-session 的。共用一個工作名時，開第二個 session 會用 `-Force`
        靜默覆蓋掉第一個 session 還在等的那一支——而覆蓋不會有任何訊息。"""
        self.assertNotEqual(planner.sentinel_task_name("aaa"),
                            planner.sentinel_task_name("bbb"))
        for sid in ("aaa", "bbb"):
            self.assertIn(sid, planner.sentinel_task_name(sid))
        self.assertEqual(planner.sentinel_task_name("aaa", "MyOwnName"), "MyOwnName")

    def test_the_resume_task_name_carries_the_session_id(self) -> None:
        """🔴 R97：`--arm-endurance`／`--register-schtasks` 同型——未帶 `--task-name` round-label-ok
        時此前共用固定名字，`Register-ScheduledTask -Force` 靜默覆蓋掉另一 session
        還在等的那一支。修法比照 `sentinel_task_name()`，但**不共用它的前綴**
        （`AutoSDD_Sentinel_` 是哨兵 GC／活性檢查專用的篩選鍵）。"""
        self.assertNotEqual(planner.resume_task_name("aaa"),
                            planner.resume_task_name("bbb"))
        for sid in ("aaa", "bbb"):
            self.assertIn(sid, planner.resume_task_name(sid))
        self.assertEqual(planner.resume_task_name("aaa", "MyOwnName"), "MyOwnName")
        # 兩個命名空間不得互相踩到：續航工作名不得落進哨兵 GC 篩選用的前綴。
        self.assertFalse(planner.resume_task_name("aaa").startswith("AutoSDD_Sentinel_"))
        self.assertNotEqual(planner.resume_task_name("aaa"), planner.sentinel_task_name("aaa"))

    def test_an_operator_interval_is_an_acceptable_reset_source(self) -> None:
        """哨兵的觸發時刻是**巡邏間隔**，不是任何 reset 時刻 ⇒ 它沒有在宣稱 reset，
        故不受「猜出來的 reset 不得武裝」那條禁令約束。但憑證那一條仍然管它。"""
        armed = {**RelayStateTest.GOOD, "kind": "sentinel", "reset_source": "operator",
                 "reset_at": ""}
        self.assertEqual(planner.relay_problems(armed), [])
        self.assertTrue(planner.relay_problems({**armed, "next_run_time": ""}),
                        "哨兵拿不到 NextRunTime 卻仍寫成 armed ⇒ 憑證閘對它失效")

    def test_the_guard_is_registered_on_both_events_that_the_sentinel_needs(self) -> None:
        """🔴 本包的重點不是工具、是**接電**。沒有這兩個註冊條目，哨兵就永遠只是一支
        「要人記得去按」的指令——而那正是 R77『機制蓋好沒接電』的第三次復發。
        史料搬至 CrossPlatform_Guard_Line_History_2.md〈R190 收尾棒〉§6。 round-label-ok"""
        for event in ("SessionStart", "PostToolUse"):
            commands = [argv for _, argv in _hook_invocations(event)]
            # 比對**完整路徑**而不是裸檔名：`tools/tests/test_context_budget_guard.py`
            # 也含後者，裸檔名判準會被一個不相干的字串滿足（本輪注入實測踩到這一格）。
            self.assertTrue(
                [c for c in commands if ".claude/hooks/context_budget_guard.py" in c],
                f"{event} 沒有掛上本守衛 ⇒ 哨兵那一段接線斷了：{commands}")

    def _sessionstart(self, root: Path, extra: dict[str, str] | None = None):
        # 🔴 R96：與 `_posttooluse` 同一個理由（見那支的 docstring）。這一支斷言的是
        # 「SessionStart **不**武裝」——若哨兵整條被 `AUTOSDD_SENTINEL_OFF` 關掉，這個
        # 斷言由「關掉了」而非「判定正確」滿足，是本 repo 判過最貴的假綠形態。
        env = _isolated_env(self.tmp, real_scheduler=True)
        env["CLAUDE_PROJECT_DIR"] = str(root)
        env.update(extra or {})
        payload = json.dumps({"hook_event_name": "SessionStart", "source": "startup",
                              "transcript_path": str(self.tmp / "live.jsonl")})
        proc, self.spawned, *_ = run_audited(
            _HOOK, log=self.tmp / "audit.jsonl", input=payload, env=env, capture_output=True,
            encoding="utf-8", errors="replace")
        return proc

    def _fake_repo(self, marker: Path) -> Path:
        """一個假 repo 根，`tools/session_resume_planner.py` 換成只寫 argv 的替身。

        用替身而不是真 planner 是刻意的：真的跑下去會在**開發者的機器上**註冊一支
        schtasks，而測試不該有那種副作用。要驗的是接線（有沒有真的被叫起來、參數對不對），
        不是註冊本身——註冊由端到端手工實證負責。
        """
        root = _tmpdir(self, "fake-repo-")
        (root / "tools").mkdir()
        (root / "tools" / "session_resume_planner.py").write_text(
            "import json,sys,pathlib\n"
            f"pathlib.Path(r'{marker}').write_text(json.dumps(sys.argv[1:]),"
            " encoding='utf-8')\n",
            encoding="utf-8", newline="\n")
        return root

    def _posttooluse(self, root: Path, transcript: Path,
                     extra: dict[str, str] | None = None):
        """跑一次 PostToolUse（＝R82／HELM-02 之後**真正**會武裝的那個事件）。
        史料搬至 CrossPlatform_R189_SessionGate_Family_Lock_Audit_Evidence.md〈九-F〉§29。"""
        env = _isolated_env(self.tmp, real_scheduler=True)
        env["CLAUDE_PROJECT_DIR"] = str(root)
        env.update(extra or {})
        payload = json.dumps({"hook_event_name": "PostToolUse", "tool_name": "Read",
                              "transcript_path": str(transcript)})
        proc, self.spawned, *_ = run_audited(
            _HOOK, log=self.tmp / "audit.jsonl", input=payload, env=env, capture_output=True,
            encoding="utf-8", errors="replace")
        return proc

    def test_sessionstart_no_longer_spawns_the_arming_run(self) -> None:
        """🔴 R82／HELM-02 的**成因面**：SessionStart 那一刻不得再註冊任何排程。
        史料搬至 CrossPlatform_R189_SessionGate_Family_Lock_Audit_Evidence.md〈九-F〉§30。"""
        if os.name != "nt":
            self.skipTest("[WINDOWS-NATIVE-ONLY] schtasks 武裝只在 Windows 成立（鐵律三：單平台判準不外推）")
        marker = self.tmp / "argv_ss.json"
        _transcript(self.tmp, "live.jsonl", 40, 900.0)
        proc = self._sessionstart(self._fake_repo(marker))
        self.assertEqual((proc.returncode, proc.stderr), (0, ""),
                         "SessionStart 這一支必須恆靜默、恆 exit 0")
        self.assertEqual(_armings(self.spawned), [],
                         "SessionStart 又在武裝了 ⇒ 每一支短命探針都會留一支排程")

    def test_sessionstart_stays_silent_with_a_leftover_handoff_in_the_ambient_env(self) -> None:
        """OI-20261208-014 的成因面：行程環境帶著指向「有真交接包」目錄的 `AUTOSDD_HANDOFF_DIR`
        （整檔直跑時前面的 FRESH 選路測試留下的），`_isolated_env` 必須把它隔離掉，否則
        SessionStart 公告交接包時會在 stderr 吐 OIR 閘警告。鑑別力：拿掉隔離即紅。"""
        leftover = _tmpdir(self, "leftover-handoff-")
        (leftover / "sidx_20261208T000000Z.md").write_text(
            "# 交接包\n## 主控層\n", encoding="utf-8", newline="\n")
        _transcript(self.tmp, "live.jsonl", 40, 900.0)
        with unittest.mock.patch.dict(
                os.environ, {endurance_env.HANDOFF_DIR_ENV: str(leftover)}):
            proc = self._sessionstart(self._fake_repo(self.tmp / "argv_lo.json"))
        self.assertEqual((proc.returncode, proc.stderr), (0, ""),
                         "環境殘留的交接包目錄漏進了 hook ⇒ 沙箱沒有隔離交接包輸入")

    def test_an_earned_session_actually_spawns_the_arming_run(self) -> None:
        """🔴 端到端的**接線**證明：夠格的 session 在 PostToolUse 上真的把 planner 叫起來。
        史料搬至 CrossPlatform_R189_SessionGate_Family_Lock_Audit_Evidence.md〈九-F〉§31。"""
        if os.name != "nt":
            self.skipTest("[WINDOWS-NATIVE-ONLY] 同上：本分支只在 Windows 有行為")
        marker = self.tmp / "argv_earned.json"
        live = _transcript(self.tmp, "earned.jsonl", 40, 900.0)
        proc = self._posttooluse(self._fake_repo(marker), live)
        self.assertEqual(proc.returncode, 0)
        # 三支負向斷言靠同一份紀錄：這裡釘住「真的武裝時它看得見」，否則那三支是假綠
        self.assertEqual(len(_armings(self.spawned)), 1, "夠格的 session 也沒被武裝 ⇒ 續航整條斷掉")
        self.assertTrue(_wait_for(marker), "起了武裝指令，替身卻沒跑到")
        argv = json.loads(marker.read_text(encoding="utf-8"))
        self.assertIn("--arm-sentinel", argv)
        self.assertIn("--transcript", argv)
        self.assertIn(str(live), argv)

    def test_a_short_lived_session_never_spawns(self) -> None:
        """本輪立案那六支的形狀（2 回合 / 12 秒）⇒ 端到端也不得留下任何排程。"""
        if os.name != "nt":
            self.skipTest("[WINDOWS-NATIVE-ONLY] 同上：本分支只在 Windows 有行為")
        marker = self.tmp / "argv_short.json"
        live = _transcript(self.tmp, "short.jsonl", 2, 12.0)
        self.assertEqual(self._posttooluse(self._fake_repo(marker), live).returncode, 0)
        self.assertEqual(_armings(self.spawned), [], "短命 session 仍然被武裝了")

    def test_the_off_switch_really_stops_it(self) -> None:
        """人的逃生口。與 context 阻斷那一個刻意分開：兩者關掉的是不同的東西。

        🔴 R82／HELM-02 把這一條從 SessionStart 移到 PostToolUse：留在原處的話它會被
        「反正這個事件已經不武裝了」白白滿足——鎖還在、鑑別力沒了，本 repo 最大宗的形態。
        """
        if os.name != "nt":
            self.skipTest("[WINDOWS-NATIVE-ONLY] 同上：本分支只在 Windows 有行為")
        marker = self.tmp / "argv_off.json"
        live = _transcript(self.tmp, "off.jsonl", 40, 900.0)
        proc = self._posttooluse(self._fake_repo(marker), live,
                                 {"AUTOSDD_SENTINEL_OFF": "1"})
        self.assertEqual(proc.returncode, 0)
        self.assertEqual(_armings(self.spawned), [], "逃生口沒有真的擋住武裝")

    def test_a_missing_planner_is_fail_open_not_a_crash(self) -> None:
        """`.claude/settings.json` 記載過的 P0：hook 誤觸會把所有工具硬鎖死。
        武裝失敗最多是少一層保護，絕不可反過來變成故障源。"""
        empty = _tmpdir(self, "no-planner-")
        self.assertEqual(self._sessionstart(empty).returncode, 0)

    def test_arming_accepts_a_transcript_that_does_not_exist_yet(self) -> None:
        """🔴 SessionStart 那一刻逐字稿檔案往往還沒被建立。既有入口一律 fail-loud
        （定位不到 session 的任務書會綁錯 id），而哨兵這一個入口必須放行——否則
        「開場自動武裝」在**每一個全新 session** 上都會失敗，剛好等於沒有接電。

        判準看的是**分岔**：同一條不存在的路徑，武裝入口收得下、預設入口仍拒絕。
        """
        ghost = self.tmp / "not-created-yet.jsonl"
        common = [sys.executable, str(_PLANNER), "--transcript", str(ghost),
                  "--out", str(self.tmp / "p.md")]
        env = _isolated_env(self.tmp)
        plain = subprocess.run(common, env=env, capture_output=True, encoding="utf-8",
                               errors="replace", timeout=180, check=False)
        self.assertEqual(plain.returncode, 1, "既有入口不該因為本包而變寬")
        self.assertIn("找不到逐字稿", plain.stderr)
        # 這一跑在 Windows 上會**真的**註冊一支排程（本測試唯一的機器副作用）。
        # 用一個不會與任何真哨兵撞名的工作名，並無條件收掉——測試不得留下移動零件。
        task = "AutoSDD_Sentinel_UNITTEST_GHOST"
        self.addCleanup(planner._schtasks_remove, task)
        armed = subprocess.run([*common, "--arm-sentinel", "--task-name", task],
                               env=env, capture_output=True, encoding="utf-8",
                               errors="replace", timeout=180, check=False)
        self.assertNotIn("找不到逐字稿", armed.stderr,
                         "武裝入口仍被『逐字稿還不存在』擋下 ⇒ 全新 session 一律武裝不了")
        self.assertTrue((self.tmp / "p.md").is_file(), "任務書骨架沒被寫出來")


# ══════════════════════════════════════════════════════════════════════════
# R79 Auto Pilot：`--allow-resume` 預設翻成開，以及它必須付的代價——掌舵者逐字裁決
# 與「下面兩個 class 是一組」的立案敘事原文＝Resume 證據檔 §L-4.1（R95 搬出，一字未刪）。
# ══════════════════════════════════════════════════════════════════════════
_UNATTENDED_ENV = "AUTOSDD_UNATTENDED"
_RESUME_OFF_ENV = "AUTOSDD_RESUME_OFF"


class AllowResumeDefaultTest(unittest.TestCase):
    """`--allow-resume` 的預設與它的兩個關閉出口。"""

    def _parse(self, argv: list[str], *, off: str | None) -> bool:
        # 預設是在 `build_parser()` 當下讀環境變數算出來的 ⇒ 必須先改環境再建 parser。
        before = os.environ.pop(_RESUME_OFF_ENV, None)
        if off is not None:
            os.environ[_RESUME_OFF_ENV] = off
        try:
            return bool(planner.build_parser().parse_args(argv).allow_resume)
        finally:
            os.environ.pop(_RESUME_OFF_ENV, None)
            if before is not None:
                os.environ[_RESUME_OFF_ENV] = before

    def test_default_is_on(self) -> None:
        self.assertTrue(
            self._parse([], off=None),
            "R79 拍板 Auto Pilot 預設開；關著的話哨兵等到額度回來也只會通知，"
            "而『通知了但沒人在』正是這條協定要消滅的狀態")

    def test_explicit_flag_still_turns_it_on(self) -> None:
        self.assertTrue(self._parse(["--allow-resume"], off=None),
                        "既有呼叫點（人手打的、文件抄的）不得因為改預設而失效")

    def test_the_negated_flag_turns_it_off(self) -> None:
        self.assertFalse(self._parse(["--no-allow-resume"], off=None),
                         "沒有關閉出口的預設＝不可逆的決定")

    def test_the_env_var_turns_it_off(self) -> None:
        """🔴 環境變數才是實務上有用的那個出口：哨兵由 SessionStart hook 武裝，
        沒有人會去改它的參數，但環境變數是模型改不到、人改得到的那一層。"""
        self.assertFalse(self._parse([], off="1"),
                         f"{_RESUME_OFF_ENV} 關不掉 ⇒ 排程／hook 路徑上沒有出口")

    def test_the_explicit_flag_beats_the_env_var(self) -> None:
        """顯式旗標壓過環境變數：那是 argparse 的既有語意，也是人當場的意圖。"""
        self.assertTrue(self._parse(["--allow-resume"], off="1"))


@_HEADLESS_ON
class ResumeSpawnCarriesTheUnattendedSignalTest(unittest.TestCase):
    """WHY 全文搬至 CrossPlatform_Guard_Line_History.md〈R115 round-label-ok
    cbg ResumeSpawnCarriesTheUnattendedSignalTest WHY〉節。"""

    def setUp(self) -> None:
        self.tmp = _tmpdir(self)
        # DEF-200-652 圍籬（WP-QV）：relay 判準②改讀單一判決（QVD C12），判決取數逾 TTL 會經既有
        # 單一站點補量；不圍憑證目錄就會拿真憑證線上量到真週軸 ⇒ 選路被真讀數帶去 FRESH。
        self.enterContext(unittest.mock.patch.dict(os.environ, {
            "AUTOSDD_QUOTA_CACHE_DIR": str(self.tmp / "qcache"),
            "CLAUDE_CONFIG_DIR": str(self.tmp / "claude"),
            "AUTOSDD_HANDBACK_DIR": str(self.tmp / "handback")}))
        # 🔴 R95：選路要求任務書與逐字稿**真的存在**（缺任一會走 REFUSE／FRESH 而不是
        # RESUME）。本類鎖的是 RESUME 那條路的 spawn 形狀，所以前置把兩者都建出來。
        (self.tmp / "p.md").write_text("# 任務書", encoding="utf-8")
        self.transcript = self.tmp / "sid-1.jsonl"
        self.transcript.write_text('{"type":"assistant"}\n', encoding="utf-8")
        self.calls: list[dict] = []

        class _Done:
            returncode, stdout, stderr = 0, "ok", ""

        real = planner.subprocess.run

        # 🔴 v2.1.13 G3：`_run_resume()` 另在 spawn 前後各跑一次 `git status --porcelain`；
        # git 呼叫須落回真實 `subprocess.run`（唯讀），`self.calls` 才只留續跑那一次。
        # 史料搬至 CrossPlatform_R189_SessionGate_Family_Lock_Audit_Evidence.md〈九-F〉§32。
        def _fake_run(argv, **kwargs):
            if isinstance(argv, list) and argv[:1] == ["git"]:
                return real(argv, **kwargs)
            if isinstance(argv, list) and argv[:1] == ["powershell.exe"]:
                return _Done()  # sessionctl：交接包機械層的排程查詢（唯讀），非續跑 spawn
            self.calls.append({"argv": argv, **kwargs})
            return _Done()

        planner.subprocess.run = _fake_run
        self.addCleanup(setattr, planner.subprocess, "run", real)

    def _run(self) -> dict:
        args = planner.build_parser().parse_args(["--probe-command", "claude"])
        state = {"plan_path": str(self.tmp / "p.md"), "session_id": "sid-1",
                 "transcript": str(self.transcript)}
        planner._run_resume(args, state, self.tmp / "log.jsonl")
        self.assertEqual(len(self.calls), 1, "續跑應該只 spawn 一次")
        return self.calls[0]

    def test_the_signal_is_injected(self) -> None:
        env = self._run().get("env") or {}
        self.assertEqual(
            env.get(_UNATTENDED_ENV), "1",
            "續跑那一跑沒有帶無人看管訊號 ⇒ PreToolUse 守衛在那一跑上整支靜默，"
            "而它靜默的樣子與『有在守』一模一樣")

    def test_the_rest_of_the_environment_survives(self) -> None:
        """只加一個鍵，不換掉整個環境：`PATH`／`APPDATA` 沒了那一跑根本起不來。"""
        env = self._run().get("env") or {}
        missing = [k for k in os.environ if k not in env]
        self.assertEqual(missing, [], f"spawn 環境掉了 {missing[:5]} 等鍵")

    def test_a_high_weekly_axis_makes_the_spawn_a_fresh_session(self) -> None:
        with unittest.mock.patch.object(resume_route, "weekly_why", return_value="週軸 x"):
            self.assertNotIn("-r", self._run()["argv"])

    def test_the_index_lock_check_runs_before_the_snapshot_and_is_logged(self) -> None:
        seen = {"path": "x/.git/index.lock", "action": "removed"}
        with unittest.mock.patch.object(relay_machine, "stale_index_lock", return_value=seen):
            self._run()
        rows = [json.loads(ln) for ln in (self.tmp / "log.jsonl").read_text("utf-8").splitlines()]
        before = next(r for r in rows if r["event"] == "relay_snapshot_before")
        self.assertEqual(before["index_lock"], seen)

    def test_it_still_resumes_the_right_session(self) -> None:
        argv = self._run()["argv"]
        self.assertEqual(argv[:4], ["claude", "-p", "-r", "sid-1"],
                         f"續跑指令的形狀被改掉了：{argv[:4]}")

    def test_the_resumed_run_lands_in_the_repo_not_system32(self) -> None:
        """🔴 R80 P0：續跑 cwd 繼承排程行程（system32）⇒ 那一跑結構上做不了任何事——
        這一條斷言的是**能不能做事**，不是「有沒有被叫起來」。
        實測逐字原文＝Resume 證據檔 §L-3.5。
        """
        self.assertEqual(
            self._run().get("cwd"), str(_REPO_ROOT),
            "續跑 spawn 沒有帶 cwd ⇒ 它會落在排程行程的 cwd（system32），"
            "而那一跑對 repo 的每一個檔都是「不在允許的工作目錄內」")

    def test_the_resumed_run_can_reach_the_plan_outside_the_repo(self) -> None:
        """任務書住 `%TEMP%`（刻意不進 repo），所以光有 cwo=repo 根還讀不到它。

        `--add-dir` 是實查 `claude --help` 得到的旗標（`Additional directories to allow
        tool access to`），不是憑印象。判準要求它指向**任務書所在的那個目錄**——傳別的
        目錄照樣讓那一跑讀不到自己該讀的東西，而失敗的樣子與「沒帶」一模一樣。
        """
        argv = self._run()["argv"]
        self.assertIn("--add-dir", argv, "續跑沒有把任務書所在目錄加進允許目錄")
        self.assertEqual(argv[argv.index("--add-dir") + 1], str(self.tmp),
                         f"--add-dir 指到了別的地方：{argv}")

    def test_the_variadic_add_dir_does_not_swallow_the_prompt(self) -> None:
        """🔴 R80 端到端實測踩到的真缺陷：`--add-dir <directories...>` 值是變長的，排在
        prompt 前面會把 prompt 吃進去當目錄 ⇒ 五段流程與稽核痕跡全綠、只有那一跑什麼都
        沒做。本條鎖的是 argv 的**順序**。實測逐字與現象見證據檔 §I-16。
        """
        argv = self._run()["argv"]
        idx = argv.index("--add-dir")
        prompt_at = [i for i, a in enumerate(argv) if "第 3 節" in a]
        self.assertTrue(prompt_at, f"argv 裡找不到 prompt：{argv}")
        self.assertLess(
            prompt_at[0], idx,
            "prompt 排在 --add-dir 後面 ⇒ 會被那個變長參數吃掉，那一跑會拿不到 prompt")
        # `--add-dir` 之後是三個目錄值（任務書目錄＋handback 目錄＋交接包目錄），尾端形狀不變。
        self.assertEqual(
            len(argv) - idx, 4,
            f"--add-dir 後面必須剛好三個目錄值（任務書＋handback＋交接包），否則多出來的東西"
            f"會被它吃掉，或 handback 目錄漏帶：{argv}")
        self.assertEqual(argv[idx + 2], str(resume_route.handback_dir()),
                         f"--add-dir 第二個值不是現解後的 handback 目錄：{argv}")

    def test_the_resumed_run_does_not_pop_a_console_window(self) -> None:
        """無人看管的那一跑不該在使用者桌面上開一個視窗（旗標語意見 guard.NO_WINDOW）。"""
        self.assertEqual(self._run().get("creationflags"), guard.NO_WINDOW)


class ResumeRouteDegradesOneWayTest(unittest.TestCase):
    """WHY 全文搬至 CrossPlatform_Guard_Line_History.md〈R115 round-label-ok
    cbg ResumeRouteDegradesOneWayTest WHY〉節。"""

    def setUp(self) -> None:
        self.tmp = _tmpdir(self)
        self.plan = self.tmp / "plan.md"
        self.plan.write_text("# 任務書", encoding="utf-8")
        self.transcript = self.tmp / "sid-9.jsonl"
        self.transcript.write_text('{"type":"assistant"}\n', encoding="utf-8")

    def _route(self, transcript: Path, plan: Path | None = None, **kw) -> dict:
        return planner.choose_resume_route(
            "claude", "sid-9", transcript, str(plan or self.plan), **kw)

    def test_a_usable_transcript_must_resume_not_degrade(self) -> None:
        """方向鎖的「不得反向」半邊：可用時降級＝丟掉可用的 session 資訊，判紅。"""
        route = self._route(self.transcript)
        self.assertEqual(route["strategy"], planner.STRATEGY_RESUME,
                         f"逐字稿可用卻不走 RESUME：{route}")
        self.assertEqual(route["argv"][:4], ["claude", "-p", "-r", "sid-9"],
                         f"RESUME 的指令形狀被改掉了：{route['argv'][:4]}")

    def test_a_high_weekly_axis_degrades_a_usable_transcript_to_fresh(self) -> None:
        """PRD §4.5.4：週軸達 converge 帶 ⇒ 一律 FRESH（省額度）；方向鎖不變，仍只准降級。"""
        route = self._route(self.transcript, weekly="週軸 weekly_all=72%")
        self.assertEqual(route["strategy"], planner.STRATEGY_FRESH)
        self.assertNotIn("-r", route["argv"], "週軸高卻續接長對話 ⇒ 喚醒第一請求全額重讀歷史")
        self.assertIn("週軸 weekly_all=72%", route["reason"])
        self.assertEqual(self._route(self.transcript, weekly="")["strategy"],
                         planner.STRATEGY_RESUME)
        self.assertIn("缺檔", self._route(self.tmp / "ghost.jsonl", weekly="x")["reason"])

    def test_a_missing_transcript_degrades_to_fresh_without_r(self) -> None:
        route = self._route(self.tmp / "ghost.jsonl")
        self.assertEqual(route["strategy"], planner.STRATEGY_FRESH)
        self.assertNotIn("-r", route["argv"],
                         "FRESH 還帶著 -r ⇒ 對一個不可用的 session 下注，喚醒照樣失敗"
                         "——這正是本包立案要補的那個洞")
        prompt = route["argv"][2]
        # sessionctl 第二段：FRESH 路一律產交接包機械層 ⇒ prompt 必須指向它（不是「兩者皆可」：
        # 退回「按磁碟任務書繼續」＝planner 接線壞了，新 session 拿不到機械層事實），任務書仍在。
        self.assertIn("按交接包繼續：讀 ", prompt)
        package = prompt.split("按交接包繼續：讀 ", 1)[1].split("（機械層", 1)[0]
        self.assertTrue(Path(package).is_file(), f"prompt 指的交接包不存在：{package}")
        self.assertEqual(Path(package).parent, endurance_env.handoff_dir())
        self.assertNotIn("按磁碟任務書繼續", prompt)
        self.assertIn(str(self.plan), prompt, "FRESH 的 prompt 沒有指向磁碟任務書 ⇒ "
                                              "全新 session 拿不到 state，交棒斷裂")

    def test_an_empty_transcript_degrades(self) -> None:
        empty = self.tmp / "empty.jsonl"
        empty.write_text("", encoding="utf-8")
        route = self._route(empty)
        self.assertEqual(route["strategy"], planner.STRATEGY_FRESH)
        self.assertIn("為空", route["reason"])

    def test_an_oversized_transcript_degrades(self) -> None:
        route = self._route(self.transcript, max_bytes=1)
        self.assertEqual(route["strategy"], planner.STRATEGY_FRESH)
        self.assertIn("超上限", route["reason"])

    def test_the_env_var_tunes_the_limit(self) -> None:
        """`AUTOSDD_RESUME_MAX_TRANSCRIPT_BYTES` 直讀 os.environ（不進 quota_policy 的
        ENV_SPEC——那是別包持有面，註冊留收尾窗口）。同一支檔，環境變數收緊即降級。"""
        old = os.environ.get(planner.RESUME_MAX_TRANSCRIPT_ENV)
        os.environ[planner.RESUME_MAX_TRANSCRIPT_ENV] = "1"
        self.addCleanup(lambda: os.environ.pop(planner.RESUME_MAX_TRANSCRIPT_ENV, None)
                        if old is None else os.environ.update(
                            {planner.RESUME_MAX_TRANSCRIPT_ENV: old}))
        self.assertEqual(self._route(self.transcript)["strategy"], planner.STRATEGY_FRESH)

    def test_a_pathological_env_limit_falls_back_loud_not_crash(self) -> None:
        """m5："32MB"／"0" 病態值 ⇒ 退回內建預設＋reason/stderr 出聲一次；""＝未設走預設
        **不**出聲（修前原文＝§L-4.30）。"""
        old = os.environ.get(planner.RESUME_MAX_TRANSCRIPT_ENV)
        self.addCleanup(lambda: os.environ.pop(planner.RESUME_MAX_TRANSCRIPT_ENV, None)
                        if old is None else os.environ.update(
                            {planner.RESUME_MAX_TRANSCRIPT_ENV: old}))
        for bad, loud in (("32MB", True), ("0", True), ("", False)):
            with self.subTest(bad=bad):
                os.environ[planner.RESUME_MAX_TRANSCRIPT_ENV] = bad
                err = io.StringIO()
                with contextlib.redirect_stderr(err):
                    route = self._route(self.transcript)
                self.assertEqual(route["strategy"], planner.STRATEGY_RESUME,
                                 "病態值不得把可用逐字稿降級——退回預設不是收成 0")
                spoke = "病態值" in route["reason"] and "病態值" in err.getvalue()
                self.assertEqual(spoke, loud, f"{bad!r} 出聲面錯誤：{route['reason']}")

    def test_a_missing_plan_refuses_to_arm(self) -> None:
        """任務書缺席＝拒絕武裝——**即使逐字稿完全可用**（fail-loud 優先於一切選路）。"""
        route = self._route(self.transcript, plan=self.tmp / "ghost.md")
        self.assertEqual(route["strategy"], planner.STRATEGY_REFUSE)
        self.assertIsNone(route["argv"], "REFUSE 還給得出 argv ⇒ 呼叫端可能照 spawn")

    def test_fresh_keeps_the_prompt_before_add_dir(self) -> None:
        """姊妹鎖的降級版：`--add-dir <directories...>` 是變長的，FRESH 的 prompt 排在
        它後面一樣會被吃掉（R80 實測的同一個缺陷，只是換了條路）。"""
        argv = self._route(self.tmp / "ghost.jsonl")["argv"]
        idx = argv.index("--add-dir")
        prompt_at = [i for i, a in enumerate(argv) if "第 3 節" in a]
        self.assertTrue(prompt_at and prompt_at[0] < idx)
        # v2.1.13 C5：同上（RESUME 路姊妹鎖）——現在是兩個目錄值。
        self.assertEqual(len(argv) - idx, 4,
                         f"--add-dir 後面必須剛好三個目錄值（任務書＋handback＋交接包）：{argv}")
        self.assertEqual(argv[idx + 2], str(resume_route.handback_dir()),
                         f"--add-dir 第二個值不是現解後的 handback 目錄：{argv}")

    def test_fresh_carries_the_same_guard_rules_as_resume(self) -> None:
        """降級不減損護欄：FRESH 那一跑的 prompt 必須帶同一份重驗＋禁 commit/push 句。"""
        fresh = self._route(self.tmp / "ghost.jsonl")["argv"][2]
        resume = self._route(self.transcript)["argv"][4]
        for rule in ("第一件事是重驗", "禁止 commit／push"):
            self.assertIn(rule, fresh)
            self.assertIn(rule, resume)


class WeeklyAxisForcesFreshTest(unittest.TestCase):
    """PRD §4.5.4：週窗軸（窗長由桶名文法解、不寫清單）pct ≥ converge ⇒ 理由字串，否則 None。"""

    @staticmethod
    def _hit(kind: str, pct: float, converge: float) -> str | None:
        axis = quota_policy.Axis(kind, pct, "2026-10-20T00:00:00+00:00")
        return resume_route.weekly_forces_fresh([axis], converge)

    def test_only_weekly_window_axes_at_or_above_converge_force_fresh(self) -> None:
        c = quota_policy.DEFAULT_POLICY.converge_pct
        for kind in ("weekly_all", "seven_day", "weekly_scoped", "seven_day_opus"):
            self.assertIn(kind, self._hit(kind, c, c), "邊界含等號")
            self.assertIsNone(self._hit(kind, c - 0.1, c))
        for kind in ("five_hour", "session", "spend", "seven_day_overage_included"):
            self.assertIsNone(self._hit(kind, 99.0, c), kind)
        self.assertTrue(self._hit("weekly_all", 55.0, 50.0))
        self.assertIsNone(self._hit("weekly_all", 55.0, 60.0), "門檻讀政策值，不寫死")

    def test_the_cache_glue_reads_a_fresh_cache_and_ignores_a_stale_or_low_one(self) -> None:
        tmp = _tmpdir(self)
        with unittest.mock.patch.dict(os.environ, {"AUTOSDD_QUOTA_CACHE_DIR": str(tmp)}):
            for pct, age, hit in ((99.0, 0.0, True), (99.0, 10_000.0, False), (1.0, 0.0, False)):
                _quota_cache(tmp, pct, "weekly_all", 5 * 86400.0, age=age)
                self.assertEqual(bool(resume_route.weekly_why()), hit, (pct, age))


@_HEADLESS_ON
class UnattendedPermissionPostureTest(unittest.TestCase):
    """WHY 全文搬至 CrossPlatform_Guard_Line_History.md〈R115 round-label-ok
    cbg UnattendedPermissionPostureTest WHY〉節。"""

    #: 施工圖 §3(a) L2 唯讀清單（V-a4 期望面）；雙平台孿生由測試展開，不在此複寫。
    _L2 = ("python tools/session_resume_planner.py --pace*",
           "python tools/session_resume_planner.py --check*",
           "python tools/check_defect_log_crossref.py*",
           "python -m unittest*", "python -m pytest*",
           "git status*", "git diff*", "git log*")
    #: 施工圖 §3(a) L3 永遠禁止清單的檔案面（V-a3 靜態半格期望面）。
    _L3_FILES = ("./tools/tests/test_adr_xplat001_c1c2_lock.py",
                 "./.claude/settings.json", "./.claude/settings.unattended.json")

    def setUp(self) -> None:
        self.tmp = _tmpdir(self)
        self.plan = self.tmp / "plan.md"
        self.plan.write_text("# 任務書", encoding="utf-8")
        self.transcript = self.tmp / "sid-9.jsonl"
        self.transcript.write_text('{"type":"assistant"}\n', encoding="utf-8")

    def _posture(self) -> dict:
        return json.loads(
            resume_route.UNATTENDED_SETTINGS.read_text(encoding="utf-8"))["permissions"]

    def test_va1_both_routes_carry_permission_mode_and_settings(self) -> None:
        """V-a1：RESUME 與 FRESH 兩路 argv 皆帶 `--permission-mode` 與 `--settings`。
        史料搬至 CrossPlatform_R189_SessionGate_Family_Lock_Audit_Evidence.md〈九-F〉§33。"""
        resume = planner.choose_resume_route(
            "claude", "sid-9", self.transcript, str(self.plan))
        fresh = planner.choose_resume_route(
            "claude", "sid-9", self.tmp / "ghost.jsonl", str(self.plan))
        self.assertEqual(resume["strategy"], planner.STRATEGY_RESUME)
        self.assertEqual(fresh["strategy"], planner.STRATEGY_FRESH)
        for argv in (resume["argv"], fresh["argv"]):
            for flag in ("--permission-mode", "--settings"):
                self.assertIn(flag, argv, f"argv 缺 {flag}：{argv}")
            self.assertEqual(argv[argv.index("--permission-mode") + 1], "acceptEdits")
            self.assertEqual(argv[argv.index("--settings") + 1],
                             str(resume_route.UNATTENDED_SETTINGS),
                             "兩路沒有指向唯一的 .claude/settings.unattended.json"
                             "（INV2/INV3 拆除後不該再有第二份姿態檔）")
            self.assertLess(argv.index("--settings") + 1, argv.index("--add-dir"),
                            f"姿態旗標必須在變長的 --add-dir 之前：{argv}")
        deny = set(self._posture()["deny"])
        for tool in ("Task", "Agent", "Workflow"):
            self.assertNotIn(tool, deny,
                             f"唯一姿態檔的 deny 仍擋著 {tool}——2026-09-07 裁決是「主 agent "
                             "活著就什麼都能做，含呼叫朋友」，fan-out 不得再被權限層擋")

    def test_va2_missing_settings_refuses_to_spawn(self) -> None:
        """V-a2 紅綠自證：本注入在 A-PRE 落地**前**必然全綠側——`_run_resume` 此前
        完全不讀姿態檔，settings 缺席照樣 spawn（calls==1、rc=0、零 preflight 痕跡），
        於是本條三個斷言（零 spawn／rc≠0／`resume_authz_preflight_failed` 落痕跡）
        全紅；A-PRE 接上後轉綠。缺席時 spawn 出去＝G1 原事故（燒額度、收不了尾）。
        """
        calls: list = []
        real = planner.subprocess.run
        planner.subprocess.run = lambda argv, **kw: calls.append(argv)
        self.addCleanup(setattr, planner.subprocess, "run", real)
        args = planner.build_parser().parse_args(["--probe-command", "claude"])
        state = {"plan_path": str(self.plan), "session_id": "sid-9",
                 "transcript": str(self.transcript)}
        log = self.tmp / "log.jsonl"
        err = io.StringIO()
        # 2026-09-07（INV2/INV3 拆除）：姿態檔只有一份 ⇒ preflight 驗的就是
        # `UNATTENDED_SETTINGS`，換成不存在的路徑即模擬「姿態檔缺席」。
        with unittest.mock.patch.object(
                resume_route, "UNATTENDED_SETTINGS", self.tmp / "ghost.json"):
            with contextlib.redirect_stderr(err):
                rc = planner._run_resume(args, state, log)
        self.assertEqual(calls, [], "settings 缺席仍 spawn 了——A-PRE 沒有擋在 spawn 之前")
        self.assertIsNotNone(rc, "rc=None 是 spawn 例外的保留語意，預檢拒絕不得借用")
        self.assertNotEqual(rc, 0, "預檢拒絕必須 rc≠0，否則排程側看起來像成功")
        self.assertIn("resume_authz_preflight_failed",
                      log.read_text(encoding="utf-8"),
                      "拒 spawn 沒落痕跡＝事後分不出「沒觸發」與「被預檢擋下」")
        self.assertIn("缺席", err.getvalue(), "拒 spawn 必須在 stderr 出聲（loud）")

    def test_va2_broken_json_also_refuses(self) -> None:
        """V-a2 補半格：檔在但 JSON 壞掉＝同樣拒——判準是「存在 ∧ 可解析」缺一不可。"""
        bad = self.tmp / "bad.json"
        bad.write_text("{oops", encoding="utf-8")
        problem = resume_route.preflight_problem(bad)
        self.assertIsNotNone(problem, "壞 JSON 放行＝spawn 出去的窗口拿到壞姿態檔")
        self.assertIn("解析", str(problem))

    def test_va2_green_side_passes_and_mkdirs_handback(self) -> None:
        """通過面活體檢：簽入的真姿態檔可解析 ⇒ 回 None，並確保 handback 目錄存在
        （施工圖批 (b) L1 ② 的前置；additionalDirectories 指向該目錄）。"""
        self.assertIsNone(resume_route.preflight_problem(),
                          "簽入的 .claude/settings.unattended.json 沒過自己的預檢")
        self.assertTrue(resume_route.handback_dir().is_dir())

    def test_va4_allow_set_is_exactly_l2_times_both_carriers(self) -> None:
        """V-a4：allow＝L2×{Bash} ∪ {PowerShell}（工具層），雙向對齊（缺一紅、多一紅）。
        DEF-200-563（真機 e2e sid 069c4ab4 五次 is_error）：`PowerShell(<pattern>)` allow 規則在
        `claude -p` 評估時 pwsh 解析器失敗「命令列太長。」⇒ PowerShell 改工具層放行、deny 全留
        （commit／push 仍由 UNATTENDED hook 擋）；Bash 孿生維持 L2 收窄的放行、多一條仍紅。
        """
        allow = self._posture()["allow"]
        expected = {f"Bash({p})" for p in self._L2} | {"PowerShell"}
        self.assertEqual(set(allow), expected,
                         "allow 集合與 L2×{Bash} ∪ {PowerShell} 不對齊（缺或多都不行）")
        self.assertEqual(len(allow), len(expected), f"allow 有重複條目：{allow}")

    def test_va3_static_deny_covers_l3_files_via_edit_rules(self) -> None:
        """V-a3 靜態半格：deny 須含三個 L3 檔的 `Edit(path)` 形態，且**不得**殘留
        Write/NotebookEdit 檔案形態——harness 的檔案權限只比對 `Edit(path)` 規則，
        且其涵蓋所有檔案編修工具（SA-4 實彈：無頭窗口以 Write 工具攻 L3 檔被 Edit
        規則拒、檔案零改動；死規則每次 spawn 噴 6 行 stderr 警告，正是先前吃掉
        err[:300] 取證通道的噪音源）。取證逐字＝CrossPlatform_R120_Debt_Closure.md。
        動態半格住 test_block_destructive_git_r83.py，本條不重複、只驗 deny 靜態面。
        """
        posture = self._posture()
        deny = set(posture["deny"])
        need = {f"Edit({f})" for f in self._L3_FILES}
        self.assertEqual(need - deny, set(),
                         f"deny 缺 L3 檔的 Edit 形態：{sorted(need - deny)}")
        dead = {d for d in deny if d.startswith(("Write(", "NotebookEdit("))}
        self.assertEqual(dead, set(),
                         "Write/NotebookEdit 檔案規則是死規則（harness 不比對），只會"
                         f"污染 stderr 取證通道：{sorted(dead)}")
        self.assertEqual(posture["defaultMode"], "acceptEdits")
        self.assertIn("~/.autosdd/handback", posture["additionalDirectories"],
                      "additionalDirectories 沒指向 handback 目錄＝L1 ② 斷")


class HandbackAddDirIsResolvedDynamicallyTest(unittest.TestCase):
    """WHY 全文搬至 CrossPlatform_Guard_Line_History.md〈R115 round-label-ok
    cbg HandbackAddDirIsResolvedDynamicallyTest WHY〉節。"""

    def test_resume_argv_carries_the_currently_resolved_handback_dir(self) -> None:
        argv = resume_route.resume_argv("claude", "sid-9", "prompt",
                                        Path(tempfile.gettempdir()) / "task-dir")
        idx = argv.index("--add-dir")
        self.assertEqual(argv[idx + 2], str(resume_route.handback_dir()),
                         f"RESUME 路 argv 沒有帶現解後的 handback 目錄：{argv}")

    def test_fresh_argv_carries_the_currently_resolved_handback_dir(self) -> None:
        argv = resume_route.fresh_argv("claude", "prompt",
                                       Path(tempfile.gettempdir()) / "task-dir")
        idx = argv.index("--add-dir")
        self.assertEqual(argv[idx + 2], str(resume_route.handback_dir()),
                         f"FRESH 路 argv 沒有帶現解後的 handback 目錄：{argv}")

    def test_the_env_override_changes_the_resolved_dir_at_spawn_time(self) -> None:
        """`AUTOSDD_HANDBACK_DIR` 覆寫（不 export 到 shell，`mock.patch.dict` 環境）
        時 argv 的 handback 值必須跟著動——每次 spawn 現解，不依賴 settings 檔字面
        是否被 harness 展開；settings 檔本身刻意不因此改動（repo 檔不寫死機器路徑）。
        """
        override = _tmpdir(self, "handback-override-")
        with unittest.mock.patch.dict(
                os.environ, {endurance_env.HANDBACK_DIR_ENV: str(override)}):
            resume = resume_route.resume_argv("claude", "sid-9", "prompt",
                                              Path(tempfile.gettempdir()) / "task-dir")
            fresh = resume_route.fresh_argv("claude", "prompt",
                                            Path(tempfile.gettempdir()) / "task-dir")
        for argv in (resume, fresh):
            idx = argv.index("--add-dir")
            self.assertEqual(argv[idx + 2], str(override),
                             f"AUTOSDD_HANDBACK_DIR 覆寫沒有反映到 spawn argv：{argv}")
        settings = json.loads(resume_route.UNATTENDED_SETTINGS.read_text(encoding="utf-8"))
        self.assertIn("~/.autosdd/handback",
                      settings["permissions"]["additionalDirectories"],
                      "settings 檔字面不該因為 ENV 覆寫而被動態改寫——repo 檔不可寫死"
                      "機器絕對路徑，動態半格只在 spawn argv 這一層")


@_HEADLESS_ON
class HandbackVisibilityTest(unittest.TestCase):
    """WHY 全文搬至 CrossPlatform_Guard_Line_History.md〈R115 round-label-ok
    cbg HandbackVisibilityTest WHY〉節。"""

    def setUp(self) -> None:
        self.tmp = _tmpdir(self)
        old = os.environ.get(endurance_env.HANDBACK_DIR_ENV)
        os.environ[endurance_env.HANDBACK_DIR_ENV] = str(self.tmp / "handback")
        self.addCleanup(lambda: os.environ.pop(endurance_env.HANDBACK_DIR_ENV, None)
                        if old is None else os.environ.update(
                            {endurance_env.HANDBACK_DIR_ENV: old}))
        self.plan = self.tmp / "plan.md"
        self.plan.write_text("# 任務書", encoding="utf-8")
        self.transcript = self.tmp / "sid-hb.jsonl"
        self.transcript.write_text('{"type":"assistant"}\n', encoding="utf-8")

    _COMPLIANT = ("## 做了什麼\n修好 X\n## 驗了什麼\nrc=0\n"
                  "## 卡在哪\n無\n## 下一步指令\npython -V\n")

    def _resume(self, writer) -> tuple[int | None, list[dict], str]:
        class _Done:
            returncode, stdout, stderr = 0, "", ""

        def _fake_run(argv, **kwargs):
            writer(argv)
            return _Done()

        real = planner.subprocess.run
        planner.subprocess.run = _fake_run
        self.addCleanup(setattr, planner.subprocess, "run", real)
        args = planner.build_parser().parse_args(["--probe-command", "claude"])
        state = {"plan_path": str(self.plan), "session_id": "sid-hb",
                 "transcript": str(self.transcript)}
        log = self.tmp / "log.jsonl"
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            rc = planner._run_resume(args, state, log)
        events = [json.loads(line) for line in
                  log.read_text(encoding="utf-8").splitlines() if line.strip()]
        return rc, events, err.getvalue()

    def test_vb1_a_compliant_handback_is_seen_and_recorded(self) -> None:
        report = resume_route.handback_report("sid-hb")
        rc, events, _err = self._resume(
            lambda _argv: report.write_text(self._COMPLIANT, encoding="utf-8"))
        self.assertEqual(rc, 0)
        self.assertTrue(report.is_file(), "交接檔不在——模擬 spawn 沒寫成，載體本身斷了")
        text = report.read_text(encoding="utf-8")
        for marker in resume_route.HANDBACK_MARKERS:
            self.assertIn(marker, text)
        resumed = next(e for e in events if e["event"] == "resumed")
        self.assertIs(resumed["handback_written"], True,
                      f"合規交接被記成沒寫：{resumed}")
        self.assertEqual(resumed["handback_path"], str(report),
                         "resumed 事件的 handback_path 與 prompt 注入的不是同一支檔")
        self.assertEqual([e for e in events if e["event"] == "handback_missing"], [],
                         "合規交接仍落 handback_missing＝假警報，會讓人把警告整條關掉")

    def test_vb2_a_silent_window_is_loudly_recorded(self) -> None:
        """V-b2 紅綠自證：後檢接線落地前，fake spawn 不寫檔照樣只有 `resumed`——本條
        三個斷言（handback_missing 逐字落痕跡／alert 憑證欄／resumed 記 False）全紅；
        接上後轉綠。"""
        rc, events, err = self._resume(lambda _argv: None)
        self.assertEqual(rc, 0, "後檢只出聲不改 rc（收窗次態判定歸 §3(c) 批次，非本批）")
        missing = [e for e in events if e["event"] == "handback_missing"]
        self.assertEqual(len(missing), 1, f"沒寫交接檔卻沒有 handback_missing：{events}")
        self.assertEqual(missing[0]["verdict"], "missing")
        self.assertTrue(missing[0].get("note_written"),
                        "alert 痕跡（note_written）不在——loud 出聲沒有留下可稽核憑證")
        self.assertIn("handback", err, "stderr 沒出聲（alert loud 的另一半）")
        resumed = next(e for e in events if e["event"] == "resumed")
        self.assertIs(resumed["handback_written"], False)

    def test_vb2_a_stale_leftover_is_not_mistaken_for_written(self) -> None:
        """三值鑑別的 stale 半格：上一窗留下的舊交接檔（mtime < spawn）不得記成 written
        ——事後單看「檔在不在」必把窗前殘留誤計成本窗交接（§3(c) files_changed 同型病）。"""
        report = resume_route.handback_report("sid-hb")
        report.write_text(self._COMPLIANT, encoding="utf-8")
        old = time.time() - 3600
        os.utime(report, (old, old))
        _rc, events, _err = self._resume(lambda _argv: None)
        missing = [e for e in events if e["event"] == "handback_missing"]
        self.assertEqual([e["verdict"] for e in missing], ["stale"],
                         "舊檔冒充本窗交接沒被抓到——mtime ≥ spawn 那一格沒接上")


class HandbackSessionStartAnnounceTest(unittest.TestCase):
    """WHY 全文搬至 CrossPlatform_Guard_Line_History.md〈R115 round-label-ok
    cbg HandbackSessionStartAnnounceTest WHY〉節。"""

    def setUp(self) -> None:
        self.tmp = _tmpdir(self)
        # sessionctl 第二段：SessionStart 另會公告「未接手的交接包」，而本模組別的測試（FRESH 選路）
        # 會在圍籬內的交接包目錄留下真交接包。這個類別測的是 handback 公告本身 ⇒ 交接包目錄給
        # 一個空的專屬目錄（隔離輸入，不放寬任何斷言；交接包公告另有 test_sessionctl_handoff 鎖）。
        patcher = unittest.mock.patch.dict(os.environ, {
            endurance_env.HANDOFF_DIR_ENV: str(_tmpdir(self, "vb3-handoff-"))})
        patcher.start()
        self.addCleanup(patcher.stop)
        (self.tmp / "sid-x.md").write_text(
            "## 做了什麼\n修好 Y\n細節第二行\n## 驗了什麼\nrc=0\n"
            "## 卡在哪\n無\n## 下一步指令\npython tools/run_root_unittests.py\n",
            encoding="utf-8")

    def test_vb3_unread_speaks_next_step_then_ack_silences(self) -> None:
        got: list[str] = []
        text = sentinel_lifecycle.announce_handbacks(
            lambda m: got.append(m) is None, base=self.tmp)
        self.assertEqual(len(got), 1, "有未讀交接檔卻沒出聲")
        self.assertIn("## 下一步指令", text)
        self.assertIn("python tools/run_root_unittests.py", text,
                      "「下一步指令」節內容沒進出聲文字——人看不到該做什麼")
        self.assertIn("sid-x", text, "出聲沒帶檔名＝人找不到原檔")
        self.assertIn("修好 Y", text, "「做了什麼」首行沒進出聲文字")
        self.assertTrue((self.tmp / "sid-x.ack").is_file(),
                        "出聲後沒落 .ack＝每次開場都重複吵")
        self.assertEqual(sentinel_lifecycle.announce_handbacks(
            lambda m: True, base=self.tmp), "", ".ack 落地後重跑仍出聲＝已讀憑證沒被讀")

    def test_vb3_a_suffixed_next_step_heading_still_speaks_its_section(self) -> None:
        """DEF-200-516（7-A 同型）：真 handback 標題帶後綴（本機 2／2 份），精確比對印節空白。"""
        (self.tmp / "sid-x.md").write_text(
            "## 做了什麼\n修好 Y\n## 驗了什麼（附實測 rc）\nrc=0\n## 卡在哪\n無\n"
            "## 下一步指令（互動視窗）\n先重驗第 3 步\n", encoding="utf-8")
        text = sentinel_lifecycle.announce_handbacks(lambda m: True, base=self.tmp)
        self.assertIn("先重驗第 3 步", text, "帶後綴的「下一步指令」被判成節空白")

    def test_vb3_a_rejected_emit_keeps_the_report_unread(self) -> None:
        text = sentinel_lifecycle.announce_handbacks(lambda m: False, base=self.tmp)
        self.assertEqual(text, "")
        self.assertFalse((self.tmp / "sid-x.ack").exists(),
                         "emit 沒收下仍落 .ack ⇒ 交接被靜默標成已讀，下個 session 不再說")

    def test_vb3_the_hook_wiring_reaches_the_lib(self) -> None:
        """SessionStart 臂實跑（`guard.main()`）：main 的接線斷掉時本條必紅——不只驗
        lib 純函式。武裝側副作用（spawn／boot log）以 `AUTOSDD_SENTINEL_OFF` 關閉，
        出聲面刻意**不**受該旗標管（交接可見性與哨兵是兩個特性，§3(b)5 未設此耦合）。"""
        old_env = os.environ.get(endurance_env.HANDBACK_DIR_ENV)
        os.environ[endurance_env.HANDBACK_DIR_ENV] = str(self.tmp)
        self.addCleanup(lambda: os.environ.pop(endurance_env.HANDBACK_DIR_ENV, None)
                        if old_env is None else os.environ.update(
                            {endurance_env.HANDBACK_DIR_ENV: old_env}))
        # 存舊值還原：setUpModule 已把本旗標設成 1，用 pop 清會污染後跑的排程器隔離鎖。
        off_was = os.environ.get(guard.SENTINEL_OFF_ENV)
        os.environ[guard.SENTINEL_OFF_ENV] = "1"
        self.addCleanup(lambda: os.environ.update({guard.SENTINEL_OFF_ENV: off_was})
                        if off_was is not None
                        else os.environ.pop(guard.SENTINEL_OFF_ENV, None))
        seen: list[tuple[str, str]] = []
        self.addCleanup(setattr, guard, "read_payload", guard.read_payload)
        guard.read_payload = lambda: {"hook_event_name": "SessionStart",
                                      "transcript_path": str(self.tmp / "t.jsonl")}
        self.addCleanup(setattr, guard, "emit_to_model", guard.emit_to_model)
        guard.emit_to_model = lambda event, msg, *_: seen.append((event, msg)) is None
        self.assertEqual(guard.main(), 0)
        # SessionStart 另送一行數字簡報，故判「handback 訊息在呼叫清單中」：佈線真的到達 lib。
        handback_seen = [(e, m) for e, m in seen if "## 下一步指令" in m]
        self.assertEqual(len(handback_seen), 1,
                         "SessionStart 分支沒把未讀 handback 送進 additionalContext")
        self.assertEqual(handback_seen[0][0], "SessionStart")
        self.assertIn("## 下一步指令", handback_seen[0][1])
        self.assertEqual(guard.main(), 0)
        handback_seen_again = [(e, m) for e, m in seen if "## 下一步指令" in m]
        self.assertEqual(len(handback_seen_again), 1,
                         ".ack 落地後重跑仍出聲＝已讀憑證沒被讀")

    def test_the_hook_hands_the_payload_session_id_down_to_the_announcement(self) -> None:
        """R216 複審 P3-b：`.claude/hooks/context_budget_guard.py` SessionStart 臂把 payload 的
        `session_id` 傳給 `sentinel_lifecycle.announce_handbacks(..., sid=…)`，交接包公告才認得
        「你就是原主人」。WHY：該行突變成 `sid=None` 時舊測試全綠（突變存活）；後果是原主人自續跑
        的 session 每次開場被叫去「接手自己的包」——正是 DEF-200-617 的誘因。判準住 lib
        （`tools/lib/sessionctl/handoff.py::announce`），這裡只釘 hook 接線：同一個包、同一個
        hook，原主人 sid 與別人的 sid 必須得到不同的公告（反向變體）。"""
        base = Path(os.environ[endurance_env.HANDOFF_DIR_ENV])
        (base / "owner-sid_20261119T000000Z.md").write_text(
            "# 交接包 sid=owner-sid\n## 機械層\nx\n", encoding="utf-8")
        off_was = os.environ.get(guard.SENTINEL_OFF_ENV)
        os.environ[guard.SENTINEL_OFF_ENV] = "1"
        self.addCleanup(lambda: os.environ.update({guard.SENTINEL_OFF_ENV: off_was})
                        if off_was is not None
                        else os.environ.pop(guard.SENTINEL_OFF_ENV, None))
        self.addCleanup(setattr, guard, "read_payload", guard.read_payload)
        self.addCleanup(setattr, guard, "emit_to_model", guard.emit_to_model)

        def announced(session_id: str) -> str:
            seen: list[str] = []
            guard.read_payload = lambda: {"hook_event_name": "SessionStart",
                                          "session_id": session_id}
            guard.emit_to_model = lambda _event, msg, *_: seen.append(msg) is None
            self.assertEqual(guard.main(), 0)
            return "\n".join(m for m in seen if "交接包" in m)

        mine = announced("owner-sid")
        self.assertIn("本 session 自己封存", mine, "hook 沒把 session_id 傳下去（sid=None）")
        other = announced("newcomer-sid")
        self.assertIn("未接手的交接包", other)
        self.assertNotIn("本 session 自己封存", other)

    def test_r158_sessionstart_emits_real_number_brief(self) -> None:
        """R158／P6（Q2 機制）：SessionStart 無條件多送一行真實數字簡報（額度＋ round-label-ok
        context＋兩條查證指令＋rc=2 誤讀澄清句），且與未讀 handback 是否存在的出聲各自獨立
        （§3(b)5 未設耦合，同上一條 vb3 的既有判詞）。"""
        old_env = os.environ.get(endurance_env.HANDBACK_DIR_ENV)
        os.environ[endurance_env.HANDBACK_DIR_ENV] = str(self.tmp)
        self.addCleanup(lambda: os.environ.pop(endurance_env.HANDBACK_DIR_ENV, None)
                        if old_env is None else os.environ.update(
                            {endurance_env.HANDBACK_DIR_ENV: old_env}))
        off_was = os.environ.get(guard.SENTINEL_OFF_ENV)
        os.environ[guard.SENTINEL_OFF_ENV] = "1"
        self.addCleanup(lambda: os.environ.update({guard.SENTINEL_OFF_ENV: off_was})
                        if off_was is not None
                        else os.environ.pop(guard.SENTINEL_OFF_ENV, None))
        transcript = _write_jsonl(self.tmp / "brief.jsonl", [12345])
        axis = quota_policy.Axis("session", 40.0, None, via="limits[].percent")
        state = quota_policy.QuotaState((axis,), "2026-09-20T00:00:00+08:00", "cache", "ok")
        self.addCleanup(setattr, guard.quota_gate, "read_quota", guard.quota_gate.read_quota)
        guard.quota_gate.read_quota = lambda now, path=None: state
        self.addCleanup(setattr, guard, "read_payload", guard.read_payload)
        guard.read_payload = lambda: {"hook_event_name": "SessionStart",
                                      "transcript_path": str(transcript)}
        seen: list[tuple[str, str]] = []
        self.addCleanup(setattr, guard, "emit_to_model", guard.emit_to_model)
        guard.emit_to_model = lambda event, msg, *_: seen.append((event, msg)) is None
        self.assertEqual(guard.main(), 0)
        briefs = [m for _, m in seen if "[SDD-CTX-GUARD]" in m]
        self.assertEqual(len(briefs), 1, "SessionStart 沒有送出真實數字簡報")
        brief = briefs[0]
        self.assertIn("used=12,345", brief, "context 那一行沒帶到真實 used 數字")
        self.assertIn("kind=session", brief, "額度那一行沒帶到假快取的判讀結果")
        self.assertIn("python tools/session_resume_planner.py --check", brief)
        self.assertIn("python tools/session_resume_planner.py --pace", brief)
        self.assertIn("rc=2", brief, "沒有 rc=2 誤讀澄清句")

    def test_r158_sessionstart_brief_falls_back_when_quota_cache_unavailable(self) -> None:
        """四象限之一（guard 接線面）：額度快取讀不到／判不出來時，簡報退化成
        「額度快取不可用」而不是整條崩潰或消失——照樣要含 `--pace`。"""
        old_env = os.environ.get(endurance_env.HANDBACK_DIR_ENV)
        os.environ[endurance_env.HANDBACK_DIR_ENV] = str(self.tmp)
        self.addCleanup(lambda: os.environ.pop(endurance_env.HANDBACK_DIR_ENV, None)
                        if old_env is None else os.environ.update(
                            {endurance_env.HANDBACK_DIR_ENV: old_env}))
        off_was = os.environ.get(guard.SENTINEL_OFF_ENV)
        os.environ[guard.SENTINEL_OFF_ENV] = "1"
        self.addCleanup(lambda: os.environ.update({guard.SENTINEL_OFF_ENV: off_was})
                        if off_was is not None
                        else os.environ.pop(guard.SENTINEL_OFF_ENV, None))

        def _boom(now, path=None):
            raise OSError("合成：快取讀不到")

        self.addCleanup(setattr, guard.quota_gate, "read_quota", guard.quota_gate.read_quota)
        guard.quota_gate.read_quota = _boom
        self.addCleanup(setattr, guard, "read_payload", guard.read_payload)
        guard.read_payload = lambda: {"hook_event_name": "SessionStart",
                                      "transcript_path": str(self.tmp / "nope.jsonl")}
        seen: list[tuple[str, str]] = []
        self.addCleanup(setattr, guard, "emit_to_model", guard.emit_to_model)
        guard.emit_to_model = lambda event, msg, *_: seen.append((event, msg)) is None
        self.assertEqual(guard.main(), 0)
        briefs = [m for _, m in seen if "[SDD-CTX-GUARD]" in m]
        self.assertEqual(len(briefs), 1, "額度讀不到時簡報整條消失了")
        self.assertIn("額度判決：取不到", briefs[0])  # QVD C10：讀不到判決照實說
        self.assertIn("python tools/session_resume_planner.py --pace", briefs[0])
        self.assertIn("本 session 尚無量測", briefs[0], "新視窗（無逐字稿）沒有回退成尚無量測")


@_HEADLESS_ON
class RunResumeConsumesTheRouteTest(unittest.TestCase):
    """R95／Pkg-D 消費端：`_run_resume` 只認選路結果——REFUSE 不 spawn、策略落痕跡。"""

    def setUp(self) -> None:
        self.tmp = _tmpdir(self)
        self.calls: list[dict] = []

        class _Done:
            returncode, stdout, stderr = 0, "ok", ""

        real = planner.subprocess.run

        # 🔴 v2.1.13 G3：見 `ResumeSpawnCarriesTheUnattendedSignalTest.setUp` 同一段 WHY
        # ——git 快照呼叫落回真實 `subprocess.run`，只記錄真的續跑那一次 spawn。
        def _fake_run(argv, **kwargs):
            if isinstance(argv, list) and argv[:1] == ["git"]:
                return real(argv, **kwargs)
            if isinstance(argv, list) and argv[:1] == ["powershell.exe"]:
                return _Done()  # sessionctl：同上（只放交接包機械層的排程查詢，不是續跑 spawn）
            self.calls.append({"argv": argv, **kwargs})
            return _Done()

        planner.subprocess.run = _fake_run
        self.addCleanup(setattr, planner.subprocess, "run", real)

    def _events(self, log: Path) -> list[dict]:
        return [json.loads(line) for line in
                log.read_text(encoding="utf-8").splitlines() if line.strip()]

    def _resume(self, state: dict) -> tuple[int, list[dict]]:
        args = planner.build_parser().parse_args(["--probe-command", "claude"])
        log = self.tmp / "log.jsonl"
        rc = planner._run_resume(args, state, log)
        return rc, self._events(log)

    def test_a_missing_plan_does_not_spawn_and_fails_loud(self) -> None:
        """任務書缺席時不得靜默派空 prompt：rc=1、零 spawn、痕跡記 REFUSE 與原因。"""
        stderr = io.StringIO()
        with contextlib.redirect_stderr(stderr):
            rc, events = self._resume({"plan_path": str(self.tmp / "ghost.md"),
                                       "session_id": "sid-1",
                                       "transcript": str(self.tmp / "ghost.jsonl")})
        self.assertEqual(rc, 1)
        self.assertEqual(self.calls, [], "REFUSE 之後還是 spawn 了 ⇒ 空承諾照樣派出去")
        chosen = [e for e in events if e["event"] == "route_chosen"]
        self.assertEqual([e["strategy"] for e in chosen], [planner.STRATEGY_REFUSE])
        self.assertIn("任務書不存在", stderr.getvalue(), "拒絕武裝沒有出聲＝靜默失效")

    def test_without_the_switch_no_resume_is_ever_spawned(self) -> None:
        """OI-20261229-003：開關未開（預設）⇒ rc 1、零 spawn、痕跡記拒絕原因。"""
        with unittest.mock.patch.dict(os.environ, {"AUTOSDD_HEADLESS_AUTOSTART": ""}), \
                contextlib.redirect_stderr(io.StringIO()):
            rc, events = self._resume({"plan_path": str(self.tmp / "p.md"), "session_id": "sid-1"})
        self.assertEqual((rc, self.calls), (1, []))
        self.assertIn("resume_refused_no_main_agent", [e["event"] for e in events])
    def test_the_degraded_route_is_spawned_and_logged(self) -> None:
        """逐字稿缺檔 ⇒ 真的以 FRESH 形態 spawn（無 `-r`），且策略＋原因寫進痕跡。"""
        plan = self.tmp / "p.md"
        plan.write_text("# 任務書", encoding="utf-8")
        rc, events = self._resume({"plan_path": str(plan), "session_id": "sid-1",
                                   "transcript": str(self.tmp / "ghost.jsonl")})
        self.assertEqual(rc, 0)
        self.assertEqual(len(self.calls), 1)
        self.assertNotIn("-r", self.calls[0]["argv"])
        by_event = {e["event"]: e for e in events}
        self.assertEqual(by_event["route_chosen"]["strategy"], planner.STRATEGY_FRESH)
        self.assertIn("缺檔", by_event["route_chosen"]["why"],
                      "痕跡沒記**為什麼**降級 ⇒ 事後無從稽核選路對不對")
        self.assertEqual(by_event["resumed"]["strategy"], planner.STRATEGY_FRESH)

    def test_a_legacy_state_without_transcript_key_still_works(self) -> None:
        """R95 之前武裝的狀態塊沒有 `transcript` 鍵：改由 session id 現查逐字稿目錄，
        查不到就降級——**不得**崩潰、也不得把 None 當路徑去 stat。"""
        plan = self.tmp / "p.md"
        plan.write_text("# 任務書", encoding="utf-8")
        rc, events = self._resume({"plan_path": str(plan),
                                   "session_id": "no-such-session-r95"})
        self.assertEqual(rc, 0)
        self.assertEqual(len(self.calls), 1)
        self.assertNotIn("-r", self.calls[0]["argv"])


@_HEADLESS_ON
class RunResumeSurvivesASpawnExceptionTest(unittest.TestCase):
    """WHY 全文搬至 CrossPlatform_Guard_Line_History.md〈R115 round-label-ok
    cbg RunResumeSurvivesASpawnExceptionTest WHY〉節。"""

    def setUp(self) -> None:
        self.tmp = _tmpdir(self)
        (self.tmp / "p.md").write_text("# 任務書", encoding="utf-8")
        self.transcript = self.tmp / "sid-1.jsonl"
        self.transcript.write_text('{"type":"assistant"}\n', encoding="utf-8")

    def _run_with(self, raiser) -> tuple[int | None, list[dict], str]:
        real = planner.subprocess.run
        planner.subprocess.run = raiser
        self.addCleanup(setattr, planner.subprocess, "run", real)
        args = planner.build_parser().parse_args(["--probe-command", "claude"])
        state = {"plan_path": str(self.tmp / "p.md"), "session_id": "sid-1",
                 "transcript": str(self.transcript)}
        log = self.tmp / "log.jsonl"
        stderr = io.StringIO()
        with contextlib.redirect_stderr(stderr):
            rc = planner._run_resume(args, state, log)
        events = [json.loads(line) for line in
                  log.read_text(encoding="utf-8").splitlines() if line.strip()]
        return rc, events, stderr.getvalue()

    def test_a_timeout_does_not_propagate_and_is_recorded(self) -> None:
        def _raiser(*_a, **_k):
            raise subprocess.TimeoutExpired(cmd="claude", timeout=3600)

        rc, events, err = self._run_with(_raiser)
        self.assertIsNone(rc, "沒有真的跑起來卻回一個看起來像 rc 的整數")
        self.assertTrue(any(e["event"] == "resume_spawn_failed" for e in events),
                        "例外被吞掉卻沒有留下任何稽核痕跡")
        self.assertTrue(err, "無人看管的那一跑沒有人在看 stderr，這是唯一的家")

    def test_a_missing_executable_does_not_propagate_and_is_recorded(self) -> None:
        def _raiser(*_a, **_k):
            raise FileNotFoundError("claude executable not found")

        rc, events, _err = self._run_with(_raiser)
        self.assertIsNone(rc)
        self.assertTrue(any(e["event"] == "resume_spawn_failed" for e in events))

    def test_a_real_run_is_unaffected_by_the_new_guard(self) -> None:
        """控制組：正常跑完仍回真的 rc，不被 try/except 誤傷。"""
        class _Done:
            returncode, stdout, stderr = 0, "ok", ""

        rc, events, _err = self._run_with(lambda *_a, **_k: _Done())
        self.assertEqual(rc, 0)
        self.assertTrue(any(e["event"] == "resumed" for e in events))


@_HEADLESS_ON
class ResumeTickWritesStateOnlyAfterConfirmingTest(unittest.TestCase):
    """🔴 R97：`_resume_tick()` 的 "resume" 分支必須等 `_run_resume()` 真的跑完（不論 round-label-ok
    成敗）才寫狀態塊——此前它在呼叫前就先寫 `"resumed"` 並拆排程，若 `_run_resume()`
    中途拋例外（此前沒有 try/except）就會謊稱成功，且排程已被刪掉、無法重試。
    """

    def _tick(self, *, run_resume_result, allow_resume: bool = True) -> tuple:
        tmp = _tmpdir(self, "resume-tick-")
        plan = tmp / "plan.md"
        state = {**RelayStateTest.GOOD, "plan_path": str(plan), "session_id": "sid-r97",
                 "allow_resume": allow_resume, "task_name": "T-r97"}
        plan.write_text("# 任務書\n\n" + planner.render_relay(state),
                        encoding="utf-8", newline="\n")
        args = planner.build_parser().parse_args(
            ["--resume-tick", "--plan", str(plan), "--task-name", "T-r97"])
        removed: list[str] = []
        with contextlib.ExitStack() as stack:
            _isolate_trace_dir(self, stack)  # DEF-200-239：no_progress 結局檔不落真 home
            stack.enter_context(unittest.mock.patch.object(
                planner, "probe_quota",
                side_effect=lambda *_a, **_k: {"open": True, "kind": guard.LIMIT_NONE,
                                               "rc": 0, "text": "ok"}))
            stack.enter_context(unittest.mock.patch.object(
                planner, "_run_resume", side_effect=lambda *_a, **_k: run_resume_result))
            stack.enter_context(unittest.mock.patch.object(
                planner, "_schtasks_remove",
                side_effect=lambda t: removed.append(t) or 0))
            stack.enter_context(contextlib.redirect_stdout(io.StringIO()))
            stack.enter_context(contextlib.redirect_stderr(io.StringIO()))
            rc = planner._resume_tick(args)
        written = planner.parse_relay(plan.read_text(encoding="utf-8"))
        return rc, written, removed

    def test_a_spawn_failure_is_recorded_as_resume_failed_not_resumed(self) -> None:
        """`_run_resume()` 回 `None`（例外已被它自己吞下）⇒ 狀態塊**不得**寫成 "resumed"。"""
        rc, written, removed = self._tick(run_resume_result=None)
        self.assertEqual(written["state"], "resume_failed",
                         "_run_resume() 沒有確認成功卻被寫成 resumed ⇒ 謊稱成功")
        self.assertEqual(rc, 1)
        self.assertTrue(removed, "終態必須處置掉自己的排程（見 dominator 鎖）")

    def test_a_confirmed_run_is_still_recorded_as_resumed(self) -> None:
        """控制組：`_run_resume()` 真的跑了（回一個 int，即便非零）⇒ 仍記 "resumed"
        ——既有語意不變："resumed" 代表『我們真的呼叫了』，不是『claude 自己成功』。"""
        rc, written, removed = self._tick(run_resume_result=3)
        self.assertEqual(written["state"], "resumed")
        self.assertEqual(rc, 3)
        self.assertTrue(removed)

    def test_allow_resume_false_never_calls_run_resume_and_still_terminates(self) -> None:
        """控制組：`allow_resume=False` 這條既有路徑不應被本輪改動——不呼叫
        `_run_resume()`，仍正確終結（狀態 "resumed"、排程被拆）。"""
        calls: list = []
        tmp = _tmpdir(self, "resume-tick-noop-")
        plan = tmp / "plan.md"
        state = {**RelayStateTest.GOOD, "plan_path": str(plan), "session_id": "sid-r97b",
                 "allow_resume": False, "task_name": "T-r97b"}
        plan.write_text("# 任務書\n\n" + planner.render_relay(state),
                        encoding="utf-8", newline="\n")
        args = planner.build_parser().parse_args(
            ["--resume-tick", "--plan", str(plan), "--task-name", "T-r97b"])
        removed: list[str] = []
        with contextlib.ExitStack() as stack:
            stack.enter_context(unittest.mock.patch.object(
                planner, "probe_quota",
                side_effect=lambda *_a, **_k: {"open": True, "kind": guard.LIMIT_NONE,
                                               "rc": 0, "text": "ok"}))
            stack.enter_context(unittest.mock.patch.object(
                planner, "_run_resume", side_effect=lambda *a, **k: calls.append((a, k))))
            stack.enter_context(unittest.mock.patch.object(
                planner, "_schtasks_remove",
                side_effect=lambda t: removed.append(t) or 0))
            stack.enter_context(contextlib.redirect_stdout(io.StringIO()))
            rc = planner._resume_tick(args)
        self.assertEqual(calls, [], "allow_resume=false 卻呼叫了 _run_resume()")
        self.assertEqual(rc, 0)
        written = planner.parse_relay(plan.read_text(encoding="utf-8"))
        self.assertEqual(written["state"], "resumed")
        self.assertTrue(removed)


# ═══════════════════════ v2.1.13 G3+G4：接力狀態機（§3(c)）＋哨兵 fire 後重掛（§3(d)）
# 施工圖＝docs/04_planning/PRD_Amendment_R113_WakeChain_LastMile.md；胖身體住
# `tools/lib/relay_machine.py`（`session_resume_planner.py` guardrail_cli 餘裕為 0，
# 見該檔頭 WHY）。本節分四類：純狀態機真值表（V-c1）／判準②③④取數（V-c2/V-c3）／
# `settle_window()` 端到端接線（RELAY_NEXT／四個停止次態）／失敗路徑（V-d3/V-d4）。


class RelayStateMachineTruthTableTest(unittest.TestCase):
    """V-c1：十六格真值表，判定序 ③→④→②→①（自上而下短路）。

    表格逐格**寫死**（不是呼叫production 邏輯再比對自己），才會在判定序被打亂或
    某一格的次態被改錯時真的轉紅——這正是 `next_state()` 的整份規格所在。
    """

    #: (has_remaining, streak_ok, band_is_ok, under_cap) → 期望次態。順序＝③→④→②→①：
    #: ③假 8 格全 DONE；③真④假 4 格全 NO_PROGRESS_STOP；③真④真②假 2 格全 QUOTA_STOP；
    #: ③真④真②真①假 1 格 RELAY_EXHAUSTED；全真 1 格 RELAY_NEXT。
    _TABLE = (
        ((True, True, True, True), relay_machine.STATE_RELAY_NEXT),
        ((True, True, True, False), relay_machine.STATE_RELAY_EXHAUSTED),
        ((True, True, False, True), relay_machine.STATE_QUOTA_STOP),
        ((True, True, False, False), relay_machine.STATE_QUOTA_STOP),
        ((True, False, True, True), relay_machine.STATE_NO_PROGRESS_STOP),
        ((True, False, True, False), relay_machine.STATE_NO_PROGRESS_STOP),
        ((True, False, False, True), relay_machine.STATE_NO_PROGRESS_STOP),
        ((True, False, False, False), relay_machine.STATE_NO_PROGRESS_STOP),
        ((False, True, True, True), relay_machine.STATE_DONE),
        ((False, True, True, False), relay_machine.STATE_DONE),
        ((False, True, False, True), relay_machine.STATE_DONE),
        ((False, True, False, False), relay_machine.STATE_DONE),
        ((False, False, True, True), relay_machine.STATE_DONE),
        ((False, False, True, False), relay_machine.STATE_DONE),
        ((False, False, False, True), relay_machine.STATE_DONE),
        ((False, False, False, False), relay_machine.STATE_DONE),
    )

    def test_every_cell_matches_its_written_down_expectation(self) -> None:
        self.assertEqual(len(self._TABLE), 16, "十六格真值表少了格子")
        seen = {row[0] for row in self._TABLE}
        self.assertEqual(len(seen), 16, "有重複的輸入組合 ⇒ 表格本身壞了")
        for (has_remaining, streak_ok, band_is_ok, under_cap), expected in self._TABLE:
            with self.subTest(has_remaining=has_remaining, streak_ok=streak_ok,
                              band_is_ok=band_is_ok, under_cap=under_cap):
                got = relay_machine.next_state(
                    has_remaining=has_remaining, streak_ok=streak_ok,
                    band_is_ok=band_is_ok, under_cap=under_cap)
                self.assertEqual(got, expected)

    def test_only_the_all_true_cell_yields_relay_next(self) -> None:
        """僅全真格產生 `RELAY_NEXT`——十六格裡有且只有一格。"""
        winners = [row for row in self._TABLE if row[1] == relay_machine.STATE_RELAY_NEXT]
        self.assertEqual(winners, [((True, True, True, True), relay_machine.STATE_RELAY_NEXT)])

    def test_mutating_the_judgment_order_would_be_caught(self) -> None:
        """紅綠自證：若判定序被打亂成 ①→②→③→④（cap 最先判），(True,True,False,False)
        這格會從 QUOTA_STOP 誤判成 RELAY_EXHAUSTED——本測試存在的意義就是接住這種改壞。
        """
        def _wrong_order(*, has_remaining, streak_ok, band_is_ok, under_cap):
            if not under_cap:
                return relay_machine.STATE_RELAY_EXHAUSTED
            if not band_is_ok:
                return relay_machine.STATE_QUOTA_STOP
            if not streak_ok:
                return relay_machine.STATE_NO_PROGRESS_STOP
            if not has_remaining:
                return relay_machine.STATE_DONE
            return relay_machine.STATE_RELAY_NEXT

        wrong = _wrong_order(has_remaining=True, streak_ok=True, band_is_ok=False, under_cap=False)
        correct = relay_machine.next_state(has_remaining=True, streak_ok=True,
                                          band_is_ok=False, under_cap=False)
        self.assertNotEqual(wrong, correct, "判定序打亂後應與正確實作分岔，鎖才有鑑別力")
        self.assertEqual(correct, relay_machine.STATE_QUOTA_STOP)

    def test_another_driver_overrides_every_one_of_the_sixteen_cells(self) -> None:
        """DEF-200-565：⓪ other_driver 優先 ⇒ 32 格：為假（省略即假）16 格不變，為真 16 格全停。"""
        cells = [(a, b, c, d) for a in (True, False) for b in (True, False)
                 for c in (True, False) for d in (True, False)]
        self.assertEqual(len(self._TABLE) + len(cells), 32, "真值表不是 32 格")
        for cell in cells:
            kwargs = dict(zip(("has_remaining", "streak_ok", "band_is_ok", "under_cap"), cell))
            with self.subTest(**kwargs):
                self.assertEqual(relay_machine.next_state(**kwargs, other_driver=True),
                                 relay_machine.STATE_OTHER_DRIVER_STOP)
                self.assertEqual(relay_machine.next_state(**kwargs, other_driver=False),
                                 relay_machine.next_state(**kwargs), "省略引數必須等於假")


class RelayProgressAndCapTest(unittest.TestCase):
    """判準②③④各自的取數面：band、files_changed 差集、handback 完工判定、streak。"""

    def test_files_changed_is_zero_when_pre_existing_dirt_is_unchanged(self) -> None:
        """V-c3：窗前既有髒污、窗內零改動 ⇒ 差集為 0（不得把舊髒污誤計成本窗進度）。"""
        before = frozenset({" M dirty_before.txt", "?? untracked_before.txt"})
        after = before  # 窗內完全沒有新動作
        self.assertEqual(relay_machine.files_changed(before, after), 0)

    def test_files_changed_counts_only_the_new_lines(self) -> None:
        before = frozenset({" M dirty_before.txt"})
        after = frozenset({" M dirty_before.txt", "?? new_file.txt"})
        self.assertEqual(relay_machine.files_changed(before, after), 1)

    def test_files_changed_is_zero_when_either_snapshot_is_unmeasurable(self) -> None:
        """量不到 ≠ 有進度：任一快照為 `None` 一律回 0（保守向收斂）。"""
        self.assertEqual(relay_machine.files_changed(None, frozenset({"x"})), 0)
        self.assertEqual(relay_machine.files_changed(frozenset({"x"}), None), 0)

    def test_git_status_snapshot_returns_a_frozenset_against_the_real_repo(self) -> None:
        """對真實 repo 跑一次快照（唯讀、零副作用）：量得到就必須是 `frozenset`。"""
        snap = relay_machine.git_status_snapshot(_REPO_ROOT)
        self.assertIsInstance(snap, frozenset)

    def test_a_stale_index_lock_is_renamed_aside_only_when_old_and_no_git_runs(self) -> None:
        """PRD §8-3：鎖齡 >600s 且無 git 行程 ⇒ 改名保留（可逆，不 unlink）；其餘不動。"""
        tmp, now = _tmpdir(self, "idx-lock-"), datetime.now(UTC).astimezone()
        lock = tmp / ".git" / "index.lock"
        lock.parent.mkdir()
        self.assertIsNone(relay_machine.stale_index_lock(tmp, now, pgrep=lambda: False), "無鎖")
        for age, running, action in ((60.0, False, None), (3600.0, True, "kept"),
                                     (3600.0, None, "kept"), (3600.0, False, "removed")):
            with self.subTest(age=age, running=running):
                lock.write_text("", encoding="utf-8")
                os.utime(lock, (now.timestamp() - age,) * 2)
                got = relay_machine.stale_index_lock(tmp, now, pgrep=lambda r=running: r)
                self.assertEqual(got and got["action"], action)
                self.assertEqual(lock.exists(), action != "removed")
        aside = [p for p in lock.parent.iterdir() if p.name.startswith("index.lock.stale-")]
        self.assertEqual([str(p) for p in aside], [got["moved_to"]], "改名而非刪除")
        self.assertEqual((got["path"], got["age_seconds"] > 600), (str(lock), True))
        self.assertEqual(relay_machine.snapshot_log_fields(frozenset(), got)["index_lock"], got)
        self.assertNotIn("index_lock", relay_machine.snapshot_log_fields(None))

    def test_git_running_maps_each_probe_outcome_to_true_false_or_none(self) -> None:
        """`_git_running()` 三格各自成立（`subprocess.run` 替身餵探測結果，不開真行程）：有＝
        True、無＝False、查不出（rc 非預期／spawn 失敗）＝None——後者若退成 False，
        `stale_index_lock` 就會在量不到時改名一把可能仍有主的鎖。"""
        nt = os.name == "nt"  # Windows 看 tasklist 輸出有無 git.exe；POSIX 看 pgrep 的 rc（0／1）
        for want, rc, out in ((True, 0, "git.exe"), (False, 0 if nt else 1, ""), (None, 5, "")):
            with self.subTest(want=want), unittest.mock.patch.object(
                    relay_machine.subprocess, "run",
                    return_value=unittest.mock.MagicMock(returncode=rc, stdout=out)):
                self.assertIs(relay_machine._git_running(), want)
        with unittest.mock.patch.object(relay_machine.subprocess, "run", side_effect=OSError):
            self.assertIsNone(relay_machine._git_running(), "spawn 失敗＝查不出，不是『無』")

    def test_made_progress_requires_both_written_and_nonzero_files(self) -> None:
        self.assertTrue(relay_machine.made_progress("written", 1))
        self.assertFalse(relay_machine.made_progress("written", 0))
        self.assertFalse(relay_machine.made_progress("missing", 1))
        self.assertFalse(relay_machine.made_progress("stale", 3))

    def test_streak_resets_on_progress_and_climbs_without_it(self) -> None:
        self.assertEqual(relay_machine.advance_no_progress_streak(3, progressed=True), 0)
        self.assertEqual(relay_machine.advance_no_progress_streak(0, progressed=False), 1)
        self.assertEqual(relay_machine.advance_no_progress_streak(2, progressed=False), 3)

    def test_missing_or_stale_handback_conservatively_means_still_open(self) -> None:
        """失敗態（missing／stale）沒有正面完工證據 ⇒ 保守判「仍有未完項」，
        不得因為 handback 讀不到就誤判 DONE。"""
        self.assertTrue(relay_machine.plan_has_remaining_work("missing", ""))
        self.assertTrue(relay_machine.plan_has_remaining_work("stale", "隨便寫什麼都不重要"))

    def test_written_handback_reads_the_next_step_section(self) -> None:
        has_next = "## 做了什麼\n寫了東西\n\n## 下一步指令\n繼續處理 X\n"
        cleared = "## 做了什麼\n全做完了\n\n## 下一步指令\n\n## 卡在哪\n無\n"
        self.assertTrue(relay_machine.plan_has_remaining_work("written", has_next))
        self.assertFalse(relay_machine.plan_has_remaining_work("written", cleared))

    def test_resolve_hits_relay_exhausted_when_seq_already_at_the_cap(self) -> None:
        """V-c2：合成第 `max_spawns+1` 窗（`relay_seq == max_spawns`）⇒ 必不排。

        handback 給非空「## 下一步指令」節，讓判準③（remaining=True）成立，
        才是真的在孤立測判準①（cap）——否則③先短路，測到的其實是別格。
        """
        tmp = _tmpdir(self, "relay-c2-")
        hb = tmp / "hb.md"
        hb.write_text("## 下一步指令\n還有事沒做\n", encoding="utf-8", newline="\n")
        state = {"handback_verdict": "written", "handback_path": str(hb), "files_changed": 3,
                 "relay_seq": 2, "relay_no_progress_streak": 0}
        outcome = relay_machine.resolve(state, quota_policy.BAND_FREE,
                                        max_spawns=2, no_progress_limit=5)
        self.assertEqual(outcome["next_state"], relay_machine.STATE_RELAY_EXHAUSTED)
        self.assertEqual(outcome["relay_seq"], 2, "被擋下時 seq 不得繼續累加")

    def test_files_changed_is_not_progress_when_another_driver_also_wrote(self) -> None:
        state = {"handback_verdict": "written", "files_changed": 5, "other_driver": True}
        out = relay_machine.resolve(state, quota_policy.BAND_FREE, max_spawns=2,
                                    no_progress_limit=5)
        self.assertEqual((out["next_state"], out["relay_no_progress_streak"]),
                         (relay_machine.STATE_OTHER_DRIVER_STOP, 1))


class HandbackHeadingIsOneRuleTest(unittest.TestCase):
    """DEF-200-516（7-A）：handback 標題比對只有一個家（`resume_route.heading_hit`）；真窗的
    「## 下一步指令（…）」曾被當成沒有這節 ⇒ `resolve()` 誤判 DONE（本機 2／2 份帶後綴）。"""

    #: 真 handback 的形狀：二、四節標題帶後綴；下一步節有未完項。
    _OPEN = ("# handback — session x（無人值守續航視窗）\n\n## 做了什麼\n- 讀任務書\n\n"
             "## 驗了什麼（附實測 rc）\n- rc=0\n\n## 卡在哪\n無\n\n"
             "## 下一步指令（互動視窗，`claude -r x`）\n1. 先重驗第 3 步\n")
    #: 同一個形狀，但下一步節被模型顯式清空（其後還接著別的 `## ` 節）。
    _CLEARED = _OPEN.replace("1. 先重驗第 3 步\n", "\n## 附註\n與下一步無關\n")

    def _handback(self, text: str) -> Path:
        path = _tmpdir(self, "hb-heading-") / "hb.md"
        path.write_text(text, encoding="utf-8", newline="\n")
        return path

    def _resolve(self, text: str) -> dict:
        hb = self._handback(text)
        self.assertEqual(resume_route.handback_verdict(str(hb), 0.0), "written", "前提：四節齊備")
        return relay_machine.resolve(
            {"handback_verdict": "written", "handback_path": str(hb), "files_changed": 1,
             "relay_seq": 0, "relay_no_progress_streak": 0},
            quota_policy.BAND_FREE, max_spawns=2, no_progress_limit=1)

    def test_a_suffixed_next_step_heading_is_read_as_the_next_step_section(self) -> None:
        self.assertEqual(self._resolve(self._OPEN)["next_state"], relay_machine.STATE_RELAY_NEXT,
                         "帶後綴的「## 下一步指令（…）」被判成沒有這節 ⇒ 有未完項卻判 DONE")
        self.assertNotEqual(self._CLEARED, self._OPEN, "fixture 的 replace 沒生效")
        self.assertEqual(self._resolve(self._CLEARED)["next_state"], relay_machine.STATE_DONE,
                         "對照：標題帶後綴、節內真的是空 ⇒ 仍是 DONE（不得變成「找不到就當未完」）")
        mention = self._OPEN.replace("## 卡在哪\n無\n", "## 卡在哪\n見「## 下一步指令」\n")
        self.assertNotEqual(mention, self._OPEN, "fixture 的 replace 沒生效")
        self.assertEqual(self._resolve(mention)["next_state"], relay_machine.STATE_RELAY_NEXT,
                         "前文某行只「提到」標題字樣 ⇒ 不得當取節起點（讀到空節＝誤判 DONE）")

    def test_the_verdict_and_the_section_extractor_share_one_heading_rule(self) -> None:
        """單一家的行為鎖：把唯一規則換成「整行相等」，兩個消費者必須**同時**改判——任何一邊
        自己內嵌一份規則，換掉共用規則時它不會跟著變（那就是 7-A 的病）。"""
        hb = self._handback(self._OPEN)
        with unittest.mock.patch.object(resume_route, "heading_hit",
                                        lambda line, marker: line.strip() == marker):
            self.assertEqual(resume_route.handback_verdict(str(hb), 0.0), "stale")
            self.assertFalse(relay_machine.plan_has_remaining_work("written", self._OPEN))
        self.assertEqual(resume_route.handback_verdict(str(hb), 0.0), "written")
        self.assertTrue(relay_machine.plan_has_remaining_work("written", self._OPEN))


# ═══════════════════════════════════════════════════════════════════════════
# 🔴 無人喚醒鏈零浪費重設計（掌舵者 2026-09-05 事故訂正）：INV1~INV5
# ═══════════════════════════════════════════════════════════════════════════
# 史料搬至 CrossPlatform_R189_SessionGate_Family_Lock_Audit_Evidence.md〈九-F〉§34。
def _both_backends():
    """雙平台載具對：Windows＝`SchtasksBackend`、macOS＝`LaunchdBackend`（注入手法同
    `test_mac_endurance_r83.SelectIsTheOnlyPlatformQuestionTest`）。INV1~INV4 是純判準、對
    載具中性，用注入證明其獨立性（`sb.select` 被覆寫成各後端亦不改結果）；只有 INV5 wiring
    真的消費 `list_jobs`。本機是 macOS，schtasks 路徑無法真跑——Windows 那一側一律介面/邏輯
    注入，真機行為（`Get-ScheduledTask` argv 解析、pythonw 載具輸出編碼）
    標『量不到、待 Windows 實測』。"""
    return (("schtasks", sb.select(os_name="nt")),
            ("launchd", sb.select(os_name="posix", platform_name="darwin")))


class Inv1UnattendedZeroPaidProbeTest(unittest.TestCase):
    """INV1：無人看管等額度＝零付費呼叫。
    史料搬至 CrossPlatform_R190_FixRound_Evidence.md〈九-F〉§52。"""

    def test_unattended_endpoint_unmeasured_makes_zero_paid_probes(self) -> None:
        for label, backend in _both_backends():
            with self.subTest(backend=label):
                spawned: list = []

                def _spy(argv, **kw):
                    spawned.append(argv)
                    return subprocess.CompletedProcess(argv, 0, stdout="{}", stderr="")

                with unittest.mock.patch.object(qg, "endpoint_probe_verdict",
                                                return_value=None), \
                        unittest.mock.patch.dict(os.environ,
                                                 {planner.UNATTENDED_ENV: "1"}), \
                        unittest.mock.patch.object(planner.schedule_backend, "select",
                                                   return_value=backend), \
                        unittest.mock.patch.object(planner.subprocess, "run",
                                                   side_effect=_spy):
                    verdict = planner.probe_quota("claude")
                self.assertEqual(spawned, [],
                                 f"[{label}] 無人模式端點量不到卻仍 spawn 付費探針：{spawned}")
                self.assertFalse(verdict["open"], f"[{label}] {verdict}")
                self.assertEqual(verdict["rc"], 0, f"[{label}] {verdict}")
                self.assertIn("unattended", verdict["source"], f"[{label}] {verdict}")

    def test_empty_string_unattended_env_is_still_treated_as_unattended(self) -> None:
        """邊界值：`AUTOSDD_UNATTENDED=""`（鍵存在、值為空）必須仍被視為無人模式——讀取端用鍵存在性
        判準，不被空字串誤判成「非無人模式」而讓 INV1 付費探測煞車失效（縱深防禦）。
        史料搬至 CrossPlatform_R212_WakeChain_EnvLayer_Evidence.md〈史料〉。
        """
        spawned: list = []

        def _spy(argv, **kw):
            spawned.append(argv)
            return subprocess.CompletedProcess(argv, 0, stdout="{}", stderr="")

        with unittest.mock.patch.object(qg, "endpoint_probe_verdict",
                                        return_value=None), \
                unittest.mock.patch.dict(os.environ,
                                         {planner.UNATTENDED_ENV: ""}), \
                unittest.mock.patch.object(planner.subprocess, "run",
                                           side_effect=_spy):
            verdict = planner.probe_quota("claude")
        self.assertEqual(
            spawned, [],
            f"空字串旗標（鍵存在但值為空）仍應視為無人模式，卻 spawn 了付費探針：{spawned}")
        self.assertFalse(verdict["open"], verdict)
        self.assertEqual(verdict["rc"], 0, verdict)
        self.assertIn("unattended", verdict["source"], verdict)

    def test_the_zero_cost_verdict_routes_to_patrol_not_a_guessed_rearm(self) -> None:
        """INV1 續：不含 reset 字面 ⇒ `tick_plan` 落 `PATROL_HANDBACK`（零成本巡邏兜底），
        **不**走 `rearm`（那會排一個猜出來的時刻）也不走 `stop`（永眠）。"""
        with unittest.mock.patch.object(qg, "endpoint_probe_verdict", return_value=None), \
                unittest.mock.patch.dict(os.environ, {planner.UNATTENDED_ENV: "1"}), \
                unittest.mock.patch.object(planner.subprocess, "run",
                                           side_effect=AssertionError("付費探針被 spawn")):
            verdict = planner.probe_quota("claude")
        decision = planner.tick_plan({"attempts": 0}, verdict,
                                     datetime.now().astimezone())
        self.assertEqual(decision["action"], planner.PATROL_HANDBACK, decision)

    def test_attended_mode_still_falls_through_to_the_paid_probe(self) -> None:
        """控制組（鑑別力）：**沒有** `AUTOSDD_UNATTENDED` 時，端點量不到仍照舊付費探測
        ——否則本 gate 會把互動 session 的 `--probe-quota` 一起靜音（射程過寬）。"""
        spawned: list = []

        def _spy(argv, **kw):
            spawned.append(argv)
            return subprocess.CompletedProcess(argv, 0, stdout='{"type":"result"}',
                                               stderr="")

        with unittest.mock.patch.object(qg, "endpoint_probe_verdict", return_value=None), \
                unittest.mock.patch.dict(os.environ, {}, clear=False), \
                unittest.mock.patch.object(planner.subprocess, "run", side_effect=_spy):
            os.environ.pop(planner.UNATTENDED_ENV, None)
            planner.probe_quota("claude")
        self.assertEqual(len(spawned), 1, "互動模式的付費探針被 INV1 gate 誤傷")
        self.assertEqual(spawned[0][:3], ["claude", "-p", "ok"])


class Inv1ScheduledTickMarksUnattendedTest(unittest.TestCase):
    """M-01（DEF-200-272）：排程器叫起的 tick 行程結構上沒有 `AUTOSDD_UNATTENDED` ⇒ INV1／INV4
    在**真喚醒路徑**上是死碼。修法＝`main()` 分派 tick 模式前 `setdefault` 補旗標。紅綠自證：
    修前 stub 看到 `None`（紅）；接上後看到 `"1"`（綠）。機制細節已搬至 R86 護欄重釘證據檔 §E。
    """

    def _env_seen_at_dispatch(self, argv, attr):
        seen = {}

        def _stub(_a):
            seen["v"] = os.environ.get(planner.UNATTENDED_ENV)
            return 0

        with unittest.mock.patch.dict(os.environ), \
                unittest.mock.patch.object(planner, attr, _stub):
            os.environ.pop(planner.UNATTENDED_ENV, None)
            rc = planner.main(argv)
        return seen.get("v"), rc

    def test_a_scheduled_sentinel_tick_marks_the_process_unattended(self) -> None:
        v, rc = self._env_seen_at_dispatch(
            ["--sentinel-tick", "--plan", "x.md", "--task-name", "AutoSDD_Sentinel_t"],
            "_sentinel_tick")
        self.assertEqual(
            v, "1", "launchd 叫起的 --sentinel-tick 未標成無人 ⇒ INV1/INV4 在真喚醒路死碼")
        self.assertEqual(rc, 0)

    def test_a_scheduled_resume_tick_marks_the_process_unattended(self) -> None:
        v, rc = self._env_seen_at_dispatch(
            ["--resume-tick", "--plan", "x.md", "--task-name", "AutoSDD_SessionResume_t"],
            "_resume_tick")
        self.assertEqual(v, "1", "schtasks 叫起的 --resume-tick 未標成無人")
        self.assertEqual(rc, 0)

    def test_a_pre_existing_empty_string_flag_is_forced_to_one_not_left_alone(
            self) -> None:
        """R11X：修復前 `main()` 用 `setdefault`（缺席才填）——鍵已存在就不覆寫，於是
        行程環境進來時若已帶著 `AUTOSDD_UNATTENDED=""`（殘留／上游誤寫），這道『排程叫起
        ＝無人模式』的宣告會被那個殘留值蓋過。修復後改成無條件強制設定：不管分派 tick
        之前那個鍵是什麼（含空字串），分派那一刻必須把它蓋成 `"1"`。"""
        seen = {}

        def _stub(_a):
            seen["v"] = os.environ.get(planner.UNATTENDED_ENV)
            return 0

        with unittest.mock.patch.dict(os.environ), \
                unittest.mock.patch.object(planner, "_sentinel_tick", _stub):
            os.environ[planner.UNATTENDED_ENV] = ""
            rc = planner.main(
                ["--sentinel-tick", "--plan", "x.md",
                 "--task-name", "AutoSDD_Sentinel_t"])
        self.assertEqual(
            seen.get("v"), "1",
            "殘留的空字串旗標未被 main() 強制覆寫成 '1'（setdefault 語意的破洞未修）")
        self.assertEqual(rc, 0)

    def test_an_interactive_probe_quota_is_not_forced_unattended(self) -> None:
        """控制組（鑑別力）：互動 `--probe-quota` 不得被強制成無人，否則會把互動 session 的
        付費探針一起靜音（射程過寬，正是 `probe_quota` 註解警告的那一面）。"""
        seen = {}

        def _stub(*_a, **_k):
            seen["v"] = os.environ.get(planner.UNATTENDED_ENV)
            return {"open": True, "kind": "ok", "rc": 0, "text": "", "source": "t"}

        with unittest.mock.patch.dict(os.environ), \
                unittest.mock.patch.object(planner, "probe_quota", _stub):
            os.environ.pop(planner.UNATTENDED_ENV, None)
            planner.main(["--probe-quota"])
        self.assertIsNone(seen.get("v"), "互動 --probe-quota 被強制標成無人（射程過寬）")


class Fix2ResumeCallScriptPathIsJsSafeTest(unittest.TestCase):
    """F3-FIX2（複審必修，真 Windows bug）：`workflow_resume_facts` 把 scriptPath 嵌進 JS
    字串 `Workflow({scriptPath: "..."})`。Windows 上 `str(WindowsPath)`＝反斜線，`\\U`／`\\n`
    在 JS 字串內是跳脫序列 ⇒ 路徑 mangle ⇒ `resumeFromRunId` 精確比對 cache-miss ⇒ 重跑整個
    Workflow（燒 token）。修法＝嵌入前 `PureWindowsPath(...).as_posix()` 收斂成正斜線。
    史料搬至 CrossPlatform_R189_SessionGate_Family_Lock_Audit_Evidence.md〈九-F〉§35。"""

    def _run_dir_with_unfinished(self, tmp: Path) -> Path:
        run = tmp / "wf_r-1"
        run.mkdir()
        (run / "journal.jsonl").write_text(
            json.dumps({"type": "started", "key": "k1"}) + "\n",
            encoding="utf-8", newline="\n")
        return run

    def test_backslash_script_path_is_normalised_to_forward_slashes(self) -> None:
        run = self._run_dir_with_unfinished(_tmpdir(self, "fix2-jssafe-"))
        backslash = "\\"  # 反斜線字面（避免把 X:\\ 樣本直接寫成裸字串觸發 drive-literal 掃描）
        drive = str(PureWindowsPath("C:\\Users\\x\\wf_r-1.js"))  # 跨平台造出反斜線 Windows 路徑
        hyphen = "a" + backslash + "nb-wf_r-1.js"  # 無磁碟機、含 \\n（JS 換行跳脫的證偽點）
        for sample in (drive, hyphen):
            with self.subTest(sample=sample):
                self.assertIn(backslash, sample, "樣本本身必須真的含反斜線，否則測不到 bug")
                facts = resume_route.workflow_resume_facts(run, sample)
                self.assertTrue(facts["resume_ready"], "journal 有未完成 key 卻不 ready")
                call = facts["resume_call"]
                self.assertNotIn(
                    backslash, call,
                    "scriptPath 帶反斜線嵌進 JS 字串 ⇒ 跳脫序列使路徑 mangle、"
                    "resumeFromRunId 精確比對 cache-miss ⇒ 重跑整個 Workflow（燒 token）")
                self.assertIn(sample.replace(backslash, "/"), call,
                              "反斜線未被逐段收斂成正斜線")

    def test_forward_slash_posix_script_path_passes_through_unchanged(self) -> None:
        """正斜線路徑原樣通過（用 as_posix()：str() 在 Windows 回反斜線，DEF-101-925）。"""
        run = self._run_dir_with_unfinished(_tmpdir(self, "fix2-posix-"))
        posix = (run / "scan-wf_r-1.js").as_posix()  # 跨平台皆保證正斜線
        call = resume_route.workflow_resume_facts(run, posix)["resume_call"]
        self.assertIn(posix, call, "正斜線 POSIX 路徑被 PureWindowsPath 動到了")


@_HEADLESS_ON
class Inv4UnattendedStopsOnFirstNoProgressTest(unittest.TestCase):
    """INV4：無人續跑一次沒進度（權限牆／沒起來／沒改檔）⇒ 同一 reset 視窗**不再** spawn
    下一窗。等價於無人模式 `no_progress_limit` 收成 1，且不得靠 `AUTOSDD_RELAY_NO_PROGRESS_LIMIT`
    env 放寬。雙後端各驗（純 env 判準，平台中性）。
    🔴 誠實劃界（複審低優項）：INV1~INV4 皆平台中性純函式、**不消費 `schedule_backend.select()`**，
    此處的雙後端注入是裝飾性的——單一套件即足以覆蓋判準；只有 INV5（`other_owner_for_session`
    的 list_jobs 形狀／`_arm_sentinel` wiring）才真正觸及排程載具。保留 subTest 只為與同族測試
    形態一致，不宣稱它增加了平台覆蓋。
    """

    def test_unattended_clamps_no_progress_limit_to_one_over_env(self) -> None:
        for label, backend in _both_backends():
            with self.subTest(backend=label), \
                    unittest.mock.patch.dict(
                        os.environ,
                        {planner.UNATTENDED_ENV: "1",
                         relay_machine.RELAY_NO_PROGRESS_LIMIT_ENV: "5"}), \
                    unittest.mock.patch.object(sb, "select", return_value=backend):
                self.assertEqual(relay_machine.no_progress_limit(), 1,
                                 f"[{label}] 無人模式沒有把 no_progress_limit 夾到 1")

    def test_empty_string_unattended_env_still_clamps_no_progress_limit_to_one(
            self) -> None:
        """空字串旗標同樣夾住 INV4（`AUTOSDD_RELAY_NO_PROGRESS_LIMIT=5` 仍夾到 1）。
        史料搬至 CrossPlatform_R212_WakeChain_EnvLayer_Evidence.md〈史料〉。"""
        with unittest.mock.patch.dict(
                os.environ,
                {planner.UNATTENDED_ENV: "",
                 relay_machine.RELAY_NO_PROGRESS_LIMIT_ENV: "5"}):
            self.assertEqual(
                relay_machine.no_progress_limit(), 1,
                "空字串旗標未被夾到 1，AUTOSDD_RELAY_NO_PROGRESS_LIMIT=5 繞過了安全煞車")

    def test_attended_mode_honours_the_env_override(self) -> None:
        """控制組：沒有無人旗標時 env 仍算數（射程只在無人回合）。"""
        with unittest.mock.patch.dict(
                os.environ, {relay_machine.RELAY_NO_PROGRESS_LIMIT_ENV: "5"},
                clear=False):
            os.environ.pop(planner.UNATTENDED_ENV, None)
            self.assertEqual(relay_machine.no_progress_limit(), 5)

    def test_a_single_no_progress_window_stops_even_when_cap_and_band_allow(self) -> None:
        """行為面：limit=1 時第一次無進度（handback missing、零改檔）即 NO_PROGRESS_STOP，
        即使 cap（seq<max）與 band（free）都還允許——證明 INV4『不再 spawn 下一窗』成立。"""
        outcome = relay_machine.resolve(
            {"handback_verdict": "missing", "handback_path": "", "files_changed": 0,
             "relay_seq": 0, "relay_no_progress_streak": 0},
            quota_policy.BAND_FREE, max_spawns=2, no_progress_limit=1)
        self.assertEqual(outcome["next_state"], relay_machine.STATE_NO_PROGRESS_STOP)
        self.assertEqual(outcome["relay_seq"], 0, "停止時不得推進 seq（不會再 spawn）")

    def _run(self, *, run_resume_result: dict, band: str,
             task_name: str = "T-relay-inv4", state_extra: dict | None = None,
             probe: dict | None = None) -> tuple:
        """跑一次 `_resume_tick()`（同 `RelaySettleWindowTest._run` 骨架，獨立一份因為要
        注入的環境變數不同，且刻意不與該類別建立跨測試類別的隱性依賴）。回
        `(written_state, events, registered)`——`registered` 空代表沒有真的又排下一窗。
        DEF-200-516 擴充：`state_extra`／`probe` 覆寫狀態塊／探針；另記探測與 spawn 的次數。"""
        tmp = _tmpdir(self, "inv4-tick-")
        plan = tmp / "plan.md"
        state = {**RelayStateTest.GOOD, "plan_path": str(plan), "session_id": "sid-inv4",
                 "allow_resume": True, "task_name": task_name,
                 "transcript": str(tmp / "sid-inv4.jsonl"), **(state_extra or {})}
        plan.write_text("# 任務書\n\n" + planner.render_relay(state),
                        encoding="utf-8", newline="\n")
        args = planner.build_parser().parse_args(
            ["--resume-tick", "--plan", str(plan), "--task-name", task_name])
        events: list[dict] = []
        registered: list = []
        self.probe_calls, self.resume_calls = [], []

        def _fake_run_resume(a, st, lg):
            self.resume_calls.append(lg)
            st.update(run_resume_result)
            return run_resume_result.get("_rc", 0)

        def _fake_register(pl, st, at, tick):
            registered.append((st.get("relay_seq"), tick))
            return 0, "已回讀（測試）"

        with contextlib.ExitStack() as stack:
            _isolate_trace_dir(self, stack)
            stack.enter_context(unittest.mock.patch.object(
                planner, "probe_quota", lambda *_a, **_k: (self.probe_calls.append(1), probe or {
                    "open": True, "kind": guard.LIMIT_NONE, "rc": 0, "text": "ok"})[1]))
            stack.enter_context(unittest.mock.patch.object(
                planner, "_run_resume", side_effect=_fake_run_resume))
            stack.enter_context(unittest.mock.patch.object(
                planner, "append_log",
                side_effect=lambda _l, e, **f: events.append({"event": e, **f})))
            stack.enter_context(unittest.mock.patch.object(
                planner.escalation, "alert",
                side_effect=lambda r, s, *, loud=True, plan=None, **_: {"note_written": loud}))
            stack.enter_context(unittest.mock.patch.object(
                planner, "_schtasks_remove", side_effect=lambda t: 0))
            stack.enter_context(unittest.mock.patch.object(
                planner, "_arm_sentinel", side_effect=lambda a, t, pl: 0))
            stack.enter_context(unittest.mock.patch.object(
                planner, "_register_and_record", side_effect=_fake_register))
            stack.enter_context(unittest.mock.patch.object(
                relay_machine, "current_band", lambda *_a, **_k: band))
            stack.enter_context(contextlib.redirect_stdout(io.StringIO()))
            stack.enter_context(contextlib.redirect_stderr(io.StringIO()))
            planner._resume_tick(args)
        written = planner.parse_relay(plan.read_text(encoding="utf-8"))
        return written, events, registered

    def test_resume_tick_under_unattended_stops_on_first_window_despite_env_limit_5(
            self) -> None:
        """真實串接（非純函式手餵）：`_resume_tick()` → `settle_window()` 內部自己呼叫
        `no_progress_limit()`；`AUTOSDD_UNATTENDED=1` 時就算 `AUTOSDD_RELAY_NO_PROGRESS_LIMIT=5`
        想放寬，仍必須夾到 1 ⇒ 第一窗沒進度就停，不得續燒到第 5 窗。此前只測過把
        `no_progress_limit=1` 這個數字手餵給 `resolve()`，從沒測過 env 串接本身。"""
        with unittest.mock.patch.dict(
                os.environ,
                {planner.UNATTENDED_ENV: "1",
                 relay_machine.RELAY_NO_PROGRESS_LIMIT_ENV: "5"}):
            written, events, registered = self._run(
                run_resume_result={"_rc": None}, band=quota_policy.BAND_FREE)
        self.assertEqual(written["state"], "resume_failed")
        self.assertTrue(any(e["event"] == "relay_stopped" and e.get("why") == "no_progress"
                            for e in events), events)
        self.assertEqual(registered, [], "無人模式被 env 放寬放行，真的又排了下一窗")

    def test_resume_tick_without_unattended_env_limit_5_survives_first_window(
            self) -> None:
        """控制組（鑑別力）：同一情境（rc=None、第一窗零進度）但不設 `AUTOSDD_UNATTENDED`
        ⇒ `AUTOSDD_RELAY_NO_PROGRESS_LIMIT=5` 照舊生效（streak 1 < 5）、不該在第一窗就停。
        證明上一支測試的紅不是恆真——不設旗標時本情境本就不該停。"""
        os.environ.pop(planner.UNATTENDED_ENV, None)
        with unittest.mock.patch.dict(
                os.environ, {relay_machine.RELAY_NO_PROGRESS_LIMIT_ENV: "5"}, clear=False):
            os.environ.pop(planner.UNATTENDED_ENV, None)
            written, events, registered = self._run(
                run_resume_result={"_rc": None}, band=quota_policy.BAND_FREE)
        self.assertFalse(
            any(e["event"] == "relay_stopped" and e.get("why") == "no_progress"
                for e in events), events)
        self.assertEqual(len(registered), 1, "streak 1 < limit 5 應繼續續排下一窗")

    def test_a_tick_before_reset_neither_spawns_nor_spends_the_no_progress_window(self) -> None:
        """DEF-200-516：interval 先於 calendar 叫醒 tick（實跡：距 reset 2h16m 即探測＋spawn）；
        早醒須不探測、不 spawn、不推進零進度窗，依 reset 重掛並留 `resume_tick_early`。"""
        reset_at = datetime.now().astimezone() + timedelta(hours=2, minutes=16)
        written, events, registered = self._run(
            run_resume_result={"_rc": None}, band=quota_policy.BAND_FREE,
            state_extra={"kind": "manual", "reset_at": reset_at.isoformat()})
        self.assertEqual([e["event"] for e in events], ["woken", "resume_tick_early"], events)
        self.assertEqual((self.probe_calls, self.resume_calls), ([], []),
                         "reset 之前的 tick 探測或 spawn 了")
        self.assertEqual(written["state"], "armed", "早醒不得改狀態塊的 state")
        self.assertNotIn("relay_no_progress_streak", written, "早醒推進了零進度窗")
        self.assertEqual(registered, [(None, planner.RESUME_TICK)],
                         "早醒必須恰一次依 reset 重掛續航 tick（不重掛＝吃掉唯一一次觸發）")
        due = reset_at + timedelta(seconds=planner.RESET_SKEW_SECONDS)
        self.assertEqual(datetime.fromisoformat(events[-1]["due_at"]), due,
                         "重掛的目標不是 reset＋skew")
        self.assertAlmostEqual(events[-1]["remaining_seconds"],
                               (due - datetime.now().astimezone()).total_seconds(), delta=5,
                               msg="痕跡上看不出還差多久")

    def test_the_first_tick_after_reset_still_spawns_and_the_boundary_is_the_skew(self) -> None:
        """控制組＋邊界：reset 後 skew 窗內仍早醒（伺服器可能未翻頁），窗外放行走原判準。"""
        now = datetime.now().astimezone()
        for label, age, early in (("skew 窗內（reset 後 60 s）", 60, True),
                                  ("skew 窗外（reset 後 121 s）", 121, False)):
            with self.subTest(label):
                _, events, _ = self._run(
                    run_resume_result={"_rc": 0}, band=quota_policy.BAND_FREE,
                    state_extra={"kind": "manual",
                                 "reset_at": (now - timedelta(seconds=age)).isoformat()})
                names = [e["event"] for e in events]
                self.assertEqual("resume_tick_early" in names, early, names)
                self.assertEqual((len(self.probe_calls), len(self.resume_calls)),
                                 (0, 0) if early else (1, 1), names)

    def test_not_yet_and_not_recovered_leave_different_traces(self) -> None:
        """「時間還沒到」與「探測說還沒恢復」在痕跡上分得開（R-4.5.10-4：不得同事件名加布林）。"""
        now = datetime.now().astimezone()
        _, not_yet, _ = self._run(
            run_resume_result={"_rc": 0}, band=quota_policy.BAND_FREE,
            state_extra={"kind": "manual", "reset_at": (now + timedelta(hours=2)).isoformat()})
        still_limited = {"open": False, "kind": guard.LIMIT_SESSION, "rc": 0,
                         "text": "You've hit your session limit · resets 3am (Asia/Taipei)"}
        _, not_back, _ = self._run(
            run_resume_result={"_rc": 0}, band=quota_policy.BAND_FREE, probe=still_limited,
            state_extra={"kind": "manual", "reset_at": (now - timedelta(hours=1)).isoformat()})
        names_early, names_late = ({e["event"] for e in rows} for rows in (not_yet, not_back))
        self.assertEqual(names_early, {"woken", "resume_tick_early"})
        self.assertLessEqual({"probed", "rearmed"}, names_late)
        self.assertNotIn("resume_tick_early", names_late)
        self.assertEqual(names_early & names_late, {"woken"}, "兩條路徑在痕跡上混在一起了")


class ResetNotReachedGateTest(unittest.TestCase):
    """DEF-200-516：時間述詞 `reset_not_reached`（只答「何時問」，不動 `quota_open`）。"""

    _SKEW = planner.RESET_SKEW_SECONDS

    def test_the_gate_is_inapplicable_for_empty_garbage_sentinel_and_past_inputs(self) -> None:
        now = datetime(2026, 10, 11, 12, 0, 0).astimezone()
        future = (now + timedelta(hours=2)).isoformat()
        inapplicable = {
            "缺鍵": {}, "空字串": {"reset_at": ""}, "None": {"reset_at": None},
            "垃圾字串": {"reset_at": "not-a-time"},
            "naive 過去值（GOOD 那個）": {"reset_at": RelayStateTest.GOOD["reset_at"]},
            "哨兵＋未來 reset（時間判斷已由 sentinel_decide 做過）":
                {"kind": "sentinel", "reset_at": future},
        }
        for label, state in inapplicable.items():
            with self.subTest(label):
                self.assertIsNone(relay_machine.reset_not_reached(state, now, self._SKEW))
        applicable = {"kind": "manual", "reset_at": future}
        self.assertIsNotNone(relay_machine.reset_not_reached(applicable, now, self._SKEW),
                             "控制組：同一個未來值、非哨兵 ⇒ 閘必須適用（否則上面的 None 是恆真）")

    def test_the_gate_compares_whole_seconds(self) -> None:
        """`strftime` 截掉小數秒，Windows `-Once` 可能早 1 秒內觸發——須整秒比較（本輪 .799）。"""
        reset_at = datetime(2026, 10, 11, 1, 59, 59, 799057, tzinfo=UTC)
        state = {"kind": "manual", "reset_at": reset_at.isoformat()}
        at_truncated_due = datetime(2026, 10, 11, 2, 1, 59, tzinfo=UTC)  # due＝02:01:59.799 截到秒
        self.assertIsNone(relay_machine.reset_not_reached(state, at_truncated_due, self._SKEW))
        early = relay_machine.reset_not_reached(
            state, at_truncated_due - timedelta(seconds=1), self._SKEW)
        self.assertIsNotNone(early, "整秒內早 1 秒必須算早醒")
        self.assertEqual(early["remaining_seconds"], 1)
        self.assertIsNotNone(early["due"].tzinfo, "due 必須帶 tzinfo（要交給排程後端重掛）")


class Inv5SingleOwnerTest(unittest.TestCase):
    """INV5：同一 session 不得同時有兩支排程各自探測/spawn（事故當日 20:00~22:54 逐字稿
    成對 woken/probed＝雙 job 重複做工）。`other_owner_for_session` 是純判準；wiring 面在
    `_arm_sentinel`：發現同 session 的另一支（跨族）即不武裝第二個 prober（擇一擁有）。
    誠實劃界：schtasks 的 `Register-ScheduledTask -Force`＝原子覆蓋、launchd 的
    bootout+bootstrap 亦冪等覆蓋，故**同名**不算衝突；判準只認**不同工作名 × 同 session**。
    """

    def test_job_session_recognises_both_planner_task_name_families(self) -> None:
        """M-07(b)：`job_session()` 的 `_JOB_PREFIXES` 是抄自 planner 兩支命名函式的字面
        （`sentinel_task_name`／`resume_task_name`），從沒有測過**真的餵那兩支函式的輸出**
        進去——此前只手寫 `"AutoSDD_Sentinel_sidA"` 這類字面，兩邊字面各自漂移也測不出來。
        """
        sid = "sidReal"
        sentinel_name = planner.sentinel_task_name(sid)
        resume_name = planner.resume_task_name(sid)
        self.assertEqual(relay_machine.job_session(sentinel_name), sid,
                         f"哨兵命名 {sentinel_name!r} 抽不回同一個 session_id")
        self.assertEqual(relay_machine.job_session(resume_name), sid,
                         f"續跑命名 {resume_name!r} 抽不回同一個 session_id")
        # 鑑別力：兩族名字必須真的不同（否則上面兩條斷言恆真，測不出任何一族漂移）。
        self.assertNotEqual(sentinel_name, resume_name)

    def test_cross_family_same_session_is_a_conflict_on_both_backends(self) -> None:
        jobs = ["AutoSDD_Sentinel_sidA", "AutoSDD_SessionResume_sidA"]
        for label, backend in _both_backends():
            with self.subTest(backend=label), \
                    unittest.mock.patch.object(sb, "select", return_value=backend):
                self.assertEqual(
                    relay_machine.other_owner_for_session(
                        "sidA", jobs, "AutoSDD_Sentinel_sidA"),
                    "AutoSDD_SessionResume_sidA", label)
                self.assertEqual(
                    relay_machine.other_owner_for_session(
                        "sidA", jobs, "AutoSDD_SessionResume_sidA"),
                    "AutoSDD_Sentinel_sidA", label)

    def test_same_name_rearm_is_idempotent_not_a_conflict(self) -> None:
        self.assertEqual(
            relay_machine.other_owner_for_session(
                "sidA", ["AutoSDD_Sentinel_sidA"], "AutoSDD_Sentinel_sidA"), "")

    def test_a_different_session_is_never_a_conflict(self) -> None:
        self.assertEqual(
            relay_machine.other_owner_for_session(
                "sidA", ["AutoSDD_Sentinel_sidB", "AutoSDD_SessionResume_sidB"],
                "AutoSDD_Sentinel_sidA"), "")

    def test_empty_and_unmeasured_job_lists_yield_no_conflict(self) -> None:
        self.assertEqual(relay_machine.other_owner_for_session("sidA", [], "x"), "")
        self.assertEqual(relay_machine.other_owner_for_session("sidA", None, "x"), "")
        self.assertEqual(
            relay_machine.other_owner_for_session("", ["AutoSDD_Sentinel_z"], "x"), "")

    def test_arm_sentinel_defers_when_another_owner_holds_the_session(self) -> None:
        """wiring 紅綠：`_arm_sentinel` 前置查 `list_jobs('AutoSDD_')`；同 session 已有
        另一支（注入一支續跑 job）⇒ 不呼叫 `_register_and_record`（不武裝第二個 prober）、
        落 `sentinel_single_owner_deferred` 痕跡、rc=0。wiring 落地前它照舊註冊（紅）。"""
        tmp = _tmpdir(self, "inv5-wiring-")
        plan = tmp / "plan.md"
        plan.write_text("# 任務書", encoding="utf-8")
        transcript = tmp / "sidZ.jsonl"
        transcript.write_text('{"type":"assistant"}\n', encoding="utf-8")
        sid = guard.session_id_of(transcript)
        registered: list = []
        events: list = []

        class _Fake:
            name = "fake"
            credential_key = "next_run_time"
            _jobs = ["AutoSDD_SessionResume_" + sid]

            def list_jobs(self, prefix):
                # M-07：真的尊重 `prefix`——若 `_arm_sentinel` 呼叫時的前綴字串被改壞（如誤縮成
                # `AutoSDD_Sentinel_`，看不到 `AutoSDD_SessionResume_` 族），本測試才會真的抓到。
                return [j for j in self._jobs if j.startswith(prefix)]

        args = planner.build_parser().parse_args(
            ["--arm-sentinel", "--plan", str(plan), "--transcript", str(transcript)])
        with unittest.mock.patch.object(planner.schedule_backend, "select",
                                        return_value=_Fake()), \
                unittest.mock.patch.object(
                    planner, "_register_and_record",
                    side_effect=lambda *a, **k: (registered.append(a), (0, "x"))[1]), \
                unittest.mock.patch.object(
                    planner, "append_log",
                    side_effect=lambda _l, e, **f: events.append(e)), \
                contextlib.redirect_stdout(io.StringIO()), \
                contextlib.redirect_stderr(io.StringIO()):
            rc = planner._arm_sentinel(args, transcript, plan)
        self.assertEqual(rc, 0)
        self.assertEqual(registered, [],
                         "同 session 已有 owner 卻仍武裝第二個 prober（雙 job 重複探測）")
        self.assertIn("sentinel_single_owner_deferred", events)

    def test_arm_sentinel_still_arms_when_only_its_own_name_is_present(self) -> None:
        """控制組（鑑別力）：既有工作只有**自己同名**（-Force/bootout 冪等覆蓋）⇒ 照常武裝
        ——否則哨兵的正常重掛會被自己擋死。"""
        tmp = _tmpdir(self, "inv5-self-")
        plan = tmp / "plan.md"
        plan.write_text("# 任務書", encoding="utf-8")
        transcript = tmp / "sidY.jsonl"
        transcript.write_text('{"type":"assistant"}\n', encoding="utf-8")
        sid = guard.session_id_of(transcript)
        registered: list = []

        class _Fake:
            name = "fake"
            credential_key = "next_run_time"
            _jobs = ["AutoSDD_Sentinel_" + sid]  # 只有自己同名

            def list_jobs(self, prefix):
                # M-07：同上一支 _Fake——真的尊重 prefix，不再對任何前綴一律回同一份清單。
                return [j for j in self._jobs if j.startswith(prefix)]

            def credential_line(self, moment):
                return "cred（測試）"

        args = planner.build_parser().parse_args(
            ["--arm-sentinel", "--plan", str(plan), "--transcript", str(transcript)])
        with unittest.mock.patch.object(planner.schedule_backend, "select",
                                        return_value=_Fake()), \
                unittest.mock.patch.object(
                    planner, "_register_and_record",
                    side_effect=lambda *a, **k: (registered.append(a), (0, "x"))[1]), \
                unittest.mock.patch.object(planner, "append_log",
                                           side_effect=lambda *a, **k: None), \
                contextlib.redirect_stdout(io.StringIO()), \
                contextlib.redirect_stderr(io.StringIO()):
            planner._arm_sentinel(args, transcript, plan)
        self.assertEqual(len(registered), 1, "同名冪等覆蓋被誤判成衝突 ⇒ 哨兵重掛被擋死")

    def test_arm_endurance_defers_when_a_sentinel_owns_the_session(self) -> None:
        """M-13：INV5 此前只在 `_arm_sentinel` 一站查——`_arm_endurance`（`--arm-endurance`
        手動路徑）完全不查，同一 session 兩支排程各自探測/spawn 的事故從這條手動路徑
        依然可以重現。修法把檢查下沉到 `_register_and_record`；假後端種一筆
        `AutoSDD_Sentinel_<sid>`（跨族），斷言 `_arm_endurance` 沒有真的又跑去註冊
        （底層 `register_endurance` 呼叫次數為 0），且留下 `sentinel_single_owner_deferred`
        痕跡（與 `_arm_sentinel` 既有痕跡同一個事件名）。"""
        tmp = _tmpdir(self, "inv5-endurance-")
        hit = "You've hit your session limit · resets 3:50am (Asia/Taipei)"
        transcript = tmp / "sidEndurance.jsonl"
        transcript.write_text(json.dumps({
            "type": "assistant",
            "timestamp": datetime.now(UTC).isoformat().replace("+00:00", "Z"),
            "message": {"model": guard.SYNTHETIC_MODEL, "content": [{"text": hit}]}}) + "\n",
            encoding="utf-8", newline="\n")
        plan = tmp / "plan.md"
        plan.write_text("# 任務書\n", encoding="utf-8", newline="\n")
        args = planner.build_parser().parse_args(
            ["--transcript", str(transcript), "--out", str(plan), "--arm-endurance"])
        sid = guard.session_id_of(transcript)
        events: list = []
        register_calls: list = []

        class _Fake:
            name = "fake"
            credential_key = "next_run_time"

            def list_jobs(self, prefix):
                return [j for j in ("AutoSDD_Sentinel_" + sid,) if j.startswith(prefix)]

        with unittest.mock.patch.object(planner.schedule_backend, "select",
                                        return_value=_Fake()), \
                unittest.mock.patch.object(
                    planner, "register_endurance",
                    side_effect=lambda *a, **k: (register_calls.append(a), (0, "x"))[1]), \
                unittest.mock.patch.object(
                    planner, "append_log",
                    side_effect=lambda _l, e, **f: events.append(e)), \
                contextlib.redirect_stdout(io.StringIO()), \
                contextlib.redirect_stderr(io.StringIO()):
            rc = planner._arm_endurance(args, transcript, plan)
        self.assertEqual(rc, 0)
        self.assertEqual(register_calls, [],
                         "同 session 已有哨兵 owner 卻仍武裝第二個 prober"
                         "（--arm-endurance 手動路徑，M-13 修前的洞）")
        self.assertIn("sentinel_single_owner_deferred", events)

    def test_register_schtasks_cli_defers_when_a_sentinel_owns_the_session(self) -> None:
        """M-13：`--register-schtasks` 手動路徑的 INV5 站在 `main()` 內、先於時刻解析
        （手動路徑現已改走 `_register_and_record` 寫同一份續航狀態塊，但 INV5 的
        第一站仍是 `main()` 這一格，`_register_and_record` 內另有第二道同款檢查）。
        假後端種一筆同 session 的哨兵，斷言 CLI 沒有真的又跑去註冊
        （`_register_at_expr` 呼叫次數為 0），且留下 `sentinel_single_owner_deferred`
        痕跡。"""
        tmp = _tmpdir(self, "inv5-cli-")
        transcript = _write_jsonl(tmp / "sidCli.jsonl", [1000])
        plan = tmp / "plan.md"
        sid = guard.session_id_of(transcript)
        events: list = []
        registered: list = []

        class _Fake:
            name = "fake"
            credential_key = "next_run_time"

            def list_jobs(self, prefix):
                return [j for j in ("AutoSDD_Sentinel_" + sid,) if j.startswith(prefix)]

        with unittest.mock.patch.object(planner.schedule_backend, "select",
                                        return_value=_Fake()), \
                unittest.mock.patch.object(
                    planner, "_register_at_expr",
                    side_effect=lambda *a, **k: (registered.append(a), (0, "x"))[1]), \
                unittest.mock.patch.object(
                    planner, "append_log",
                    side_effect=lambda _l, e, **f: events.append(e)), \
                contextlib.redirect_stdout(io.StringIO()), \
                contextlib.redirect_stderr(io.StringIO()):
            rc = planner.main(["--transcript", str(transcript), "--out", str(plan),
                              "--register-schtasks"])
        self.assertEqual(rc, 0)
        self.assertEqual(registered, [],
                         "同 session 已有哨兵 owner 卻仍武裝第二個 prober"
                         "（--register-schtasks CLI，M-13 修前的洞）")
        self.assertIn("sentinel_single_owner_deferred", events)

    def test_real_get_scheduledtask_listing_feeds_other_owner_for_session(self) -> None:
        """[WINDOWS-NATIVE-ONLY]（M-19）：真 Windows `Get-ScheduledTask` 串接測試，
        背景敘事已搬至 R86 護欄重釘證據檔 §E。"""
        if sys.platform != "win32":
            self.skipTest(
                "[WINDOWS-NATIVE-ONLY] Get-ScheduledTask 只在 Windows 成立（M-19 立案平台）")
        probe = production_engine()  # R60 E-A-03：5.1 優先（DEF-101-509 判準）
        if probe is None:
            self.skipTest("這台機器找不到 powershell，無法現查排程器")
        sid = f"sess-r119-{os.getpid()}"  # F-QA-03：pid 尾綴避免雙行程互踩同名真 job
        my_task = f"AutoSDD_Sentinel_{sid}"
        other_task = f"AutoSDD_SessionResume_{sid}"
        backend = sb.SchtasksBackend()

        def _cleanup() -> None:
            backend.disarm(my_task)
            backend.disarm(other_task)

        _cleanup()  # 開跑前先清場：不得讓上一輪殘留冒充成本輪的證據。
        self.addCleanup(_cleanup)
        tmp = _tmpdir(self, "m19-real-win-")
        plan = tmp / "plan.md"
        plan.write_text("# 任務書\n", encoding="utf-8", newline="\n")
        rc, _moment = backend.arm(str(plan), other_task, "(Get-Date).AddHours(5)",
                                  planner.RESUME_TICK)
        if rc != 0:
            self.skipTest(f"這台機器上真註冊排程失敗（rc={rc}），無法現查列舉行為")
        real_jobs = backend.list_jobs("AutoSDD_")
        self.assertIsNotNone(real_jobs, "真 Get-ScheduledTask 列舉量不到，無法驗證本鎖")
        self.assertIn(other_task, real_jobs,
                     f"剛註冊的 {other_task} 沒有出現在真 Get-ScheduledTask 列舉結果")
        owner = relay_machine.other_owner_for_session(sid, real_jobs, my_task)
        self.assertEqual(owner, other_task,
                         "真機 Get-ScheduledTask 輸出餵進 other_owner_for_session"
                         " 沒有正確辨識同 session 的另一支排程")

    def test_real_launchd_listing_feeds_other_owner_for_session(self) -> None:
        """[MAC-NATIVE-ONLY]（規則 5／M-19 的 macOS 對照）：真 `launchd` 串接測試，
        背景敘事已搬至 R86 護欄重釘證據檔 §E。"""
        if sys.platform != "darwin":
            self.skipTest("[MAC-NATIVE-ONLY] launchd 只在 macOS 成立")
        sid = f"sess-inv5-mac-{os.getpid()}"  # F-QA-03：pid 尾綴避免雙行程互踩同名真 job
        my_task = f"AutoSDD_Sentinel_{sid}"
        other_task = f"AutoSDD_SessionResume_{sid}"
        backend = sb.LaunchdBackend()

        def _cleanup() -> None:
            backend.disarm(my_task)
            backend.disarm(other_task)

        _cleanup()  # 開跑前先清場：不得讓上一輪殘留冒充成本輪的證據。
        self.addCleanup(_cleanup)
        tmp = _tmpdir(self, "m19-real-mac-")
        plan = tmp / "plan.md"
        plan.write_text("# 任務書\n", encoding="utf-8", newline="\n")
        # `at_expr` 是 SchtasksBackend 專屬的 PowerShell 運算式，LaunchdBackend.arm() 的
        # 簽章雖同名保留該參數卻整支不使用（見 schedule_backend.py 檔頭與 arm() 本體：
        # 時刻改走結構化的 `at` datetime 參數，這裡不傳＝只要巡邏用的 StartInterval）。
        rc, _cred = backend.arm(str(plan), other_task, "", planner.RESUME_TICK)
        if rc != 0:
            self.skipTest(f"這台機器上真註冊 launchd job 失敗（rc={rc}），無法現查列舉行為")
        real_jobs = backend.list_jobs("AutoSDD_")
        self.assertIsNotNone(real_jobs, "真 launchctl list 列舉量不到，無法驗證本鎖")
        self.assertIn(other_task, real_jobs,
                     f"剛註冊的 {other_task} 沒有出現在真 launchctl list 列舉結果")
        owner = relay_machine.other_owner_for_session(sid, real_jobs, my_task)
        self.assertEqual(owner, other_task,
                         "真機 launchctl list 輸出餵進 other_owner_for_session"
                         " 沒有正確辨識同 session 的另一支排程")

    def _arm_and_capture(self, jobs_result: object) -> tuple[int, list]:
        """跑一次 `_arm_sentinel`（假後端），回 `(rc, 被交給 _register_and_record 的 state)`。
        `jobs_result` 是假後端 `list_jobs()` 要回的東西：`None`＝量不到（fail-open 情境）。
        """
        tmp = _tmpdir(self, "inv5-failopen-")
        plan = tmp / "plan.md"
        plan.write_text("# 任務書", encoding="utf-8")
        transcript = tmp / "sidFO.jsonl"
        transcript.write_text('{"type":"assistant"}\n', encoding="utf-8")
        captured: list = []

        class _Fake:
            name = "fake"
            credential_key = "next_run_time"

            def list_jobs(self, prefix):
                # M-07：仍尊重 prefix（`None` 這個「量不到」語意不因 prefix 而變）以與本類
                # 另兩支 _Fake 同一套紀律，不留一支例外。
                if jobs_result is None:
                    return None
                return [j for j in jobs_result if str(j).startswith(prefix)]

            def credential_line(self, moment):
                return "cred（測試）"

        args = planner.build_parser().parse_args(
            ["--arm-sentinel", "--plan", str(plan), "--transcript", str(transcript)])
        with unittest.mock.patch.object(planner.schedule_backend, "select",
                                        return_value=_Fake()), \
                unittest.mock.patch.object(
                    planner, "_register_and_record",
                    side_effect=lambda *a, **k: (captured.append(a[1]), (0, "x"))[1]), \
                unittest.mock.patch.object(planner, "append_log",
                                           side_effect=lambda *a, **k: None), \
                contextlib.redirect_stdout(io.StringIO()), \
                contextlib.redirect_stderr(io.StringIO()):
            rc = planner._arm_sentinel(args, transcript, plan)
        return rc, captured

    def test_arm_sentinel_arms_fail_open_when_job_list_is_unmeasured(self) -> None:
        """`list_jobs=None`（量不到）⇒ fail-open 仍武裝（寧可多一支也不要沒有哨兵），
        不誤判成衝突而 defer。控制組＝本類的 defer（異名同 session）與同名冪等覆蓋兩支。
        （2026-09-07 INV2/INV3 拆除前住 `Fix4FirstWindowCannotFanOutEndToEndTest`，該類
        另一支測的是已移除的第一窗 fan-out 禁令；本支與那條禁令無關，故遷入 INV5 本家。）
        """
        rc, captured = self._arm_and_capture(None)
        self.assertEqual(rc, 0)
        self.assertEqual(len(captured), 1,
                         "list_jobs 量不到（None）卻沒武裝——誤把 fail-open 當成有衝突 owner")


@_HEADLESS_ON
class RelaySettleWindowTest(unittest.TestCase):
    """WHY 全文搬至 CrossPlatform_Guard_Line_History.md〈R115 round-label-ok
    cbg RelaySettleWindowTest WHY〉節。"""

    def _handback(self, tmp: Path, *, next_step: str) -> Path:
        path = tmp / "handback.md"
        path.write_text(
            "## 做了什麼\n測試\n\n## 驗了什麼\nrc=0\n\n## 卡在哪\n無\n\n"
            f"## 下一步指令\n{next_step}\n",
            encoding="utf-8", newline="\n")
        return path

    def _run(self, *, run_resume_result: dict, band: str,
             task_name: str = "T-relay") -> tuple:
        """跑一次 `_resume_tick()`，回 `(rc, written_state, events, alert_calls, arm_calls)`。

        `task_name` 可注入（DEF-200-267 F2-①：同名哨兵那一格）；`_schtasks_remove` 的呼叫
        逐筆落在 `self.removed`（不動既有回傳形狀）。
        """
        tmp = _tmpdir(self, "relay-settle-")
        plan = tmp / "plan.md"
        state = {**RelayStateTest.GOOD, "plan_path": str(plan), "session_id": "sid-relay",
                 "allow_resume": True, "task_name": task_name,
                 "transcript": str(tmp / "sid-relay.jsonl")}
        plan.write_text("# 任務書\n\n" + planner.render_relay(state),
                        encoding="utf-8", newline="\n")
        args = planner.build_parser().parse_args(
            ["--resume-tick", "--plan", str(plan), "--task-name", task_name])
        events: list[dict] = []
        alert_calls: list[dict] = []
        arm_calls: list = []
        registered: list = []
        self.removed: list[str] = []

        def _fake_run_resume(a, st, lg):
            st.update(run_resume_result)
            return run_resume_result.get("_rc", 0)

        def _fake_alert(reason, st, *, loud=True, plan=None, **_):
            alert_calls.append({"reason": reason, "loud": loud})
            return {"note_written": loud}

        def _fake_append_log(_log, event, **fields):
            events.append({"event": event, **fields})

        with contextlib.ExitStack() as stack:
            _isolate_trace_dir(self, stack)  # DEF-200-239：no_progress 結局檔不落真 home
            stack.enter_context(unittest.mock.patch.object(
                planner, "probe_quota", lambda *_a, **_k: {
                    "open": True, "kind": guard.LIMIT_NONE, "rc": 0, "text": "ok"}))
            stack.enter_context(unittest.mock.patch.object(
                planner, "_run_resume", side_effect=_fake_run_resume))
            stack.enter_context(unittest.mock.patch.object(
                planner, "append_log", side_effect=_fake_append_log))
            stack.enter_context(unittest.mock.patch.object(
                planner.escalation, "alert", side_effect=_fake_alert))
            stack.enter_context(unittest.mock.patch.object(
                planner, "_schtasks_remove",
                side_effect=lambda t: (self.removed.append(t), 0)[1]))
            stack.enter_context(unittest.mock.patch.object(
                planner, "_arm_sentinel",
                side_effect=lambda a, transcript, pl: (arm_calls.append(transcript), 0)[1]))
            def _fake_register(pl, st, at, tick):
                registered.append((st.get("relay_seq"), tick))
                self.registered_state = dict(st)  # 排程當下的狀態塊（DEF-200-564 錨的落盤檢查）
                return 0, "已回讀（測試）"

            stack.enter_context(unittest.mock.patch.object(
                planner, "_register_and_record", side_effect=_fake_register))
            stack.enter_context(unittest.mock.patch.object(
                relay_machine, "current_band", lambda *_a, **_k: band))
            stack.enter_context(contextlib.redirect_stdout(io.StringIO()))
            stack.enter_context(contextlib.redirect_stderr(io.StringIO()))
            rc = planner._resume_tick(args)
        written = planner.parse_relay(plan.read_text(encoding="utf-8"))
        return rc, written, events, alert_calls, arm_calls, registered

    def test_settle_window_stop_state_does_not_remove_the_sentinel_it_is_about_to_rearm(
            self) -> None:
        """DEF-200-267 F2-①（`relay_machine.settle_window` 同型）：停止次態「拆 -Once 排程
        → `_rearm_after_stop`」對**同名哨兵**（mac：resume-tick 就跑在哨兵 job 內）＝先排
        延後 bootout 再冪等 no-op 武裝 ⇒ 父退場後接班者被拆。同名 ⇒ 不拆，只重掛。"""
        hb = self._handback(_tmpdir(self, "relay-hb-self-"), next_step="")
        own = planner.sentinel_task_name("sid-relay")
        rc, _written, events, _alerts, arm_calls, _reg = self._run(
            run_resume_result={"handback_verdict": "written", "handback_path": str(hb),
                               "files_changed": 1, "route_strategy": planner.STRATEGY_RESUME},
            band=quota_policy.BAND_FREE, task_name=own)
        self.assertEqual(rc, 0)
        self.assertTrue(any(e["event"] == "relay_done" for e in events), events)
        self.assertEqual(self.removed, [], "停止次態拆掉了同名哨兵（launchd 上＝拆接班者）")
        self.assertEqual(len(arm_calls), 1, "沒拆之後仍必須重掛（冪等／relaunch 由載具決定）")
        rearmed = [e for e in events if e["event"] == "relay_rearmed"]
        self.assertTrue(rearmed and rearmed[-1].get("rearmed_inplace") is True, rearmed)

    def test_settle_window_stop_state_still_removes_a_differently_named_once_task(
            self) -> None:
        """控制組：Windows 的 `-Once` 續航排程名字不是哨兵 ⇒ 照舊拆掉（不得反過來永不釋放）。"""
        hb = self._handback(_tmpdir(self, "relay-hb-once-"), next_step="")
        self._run(run_resume_result={"handback_verdict": "written", "handback_path": str(hb),
                                     "files_changed": 1,
                                     "route_strategy": planner.STRATEGY_RESUME},
                  band=quota_policy.BAND_FREE)
        self.assertEqual(self.removed, ["T-relay"])

    def test_relay_next_reschedules_instead_of_rearming_the_sentinel(self) -> None:
        hb = self._handback(_tmpdir(self, "relay-hb-"), next_step="還有第 4 步")
        rc, written, events, alert_calls, arm_calls, registered = self._run(
            run_resume_result={"handback_verdict": "written", "handback_path": str(hb),
                               "files_changed": 2, "route_strategy": planner.STRATEGY_RESUME},
            band=quota_policy.BAND_FREE)
        self.assertEqual(rc, 0)
        self.assertTrue(any(e["event"] == "relay_spawned" for e in events))
        self.assertEqual(registered, [(1, planner.RESUME_TICK)], "RELAY_NEXT 必須重排下一窗")
        self.assertEqual(arm_calls, [], "RELAY_NEXT 不該重掛哨兵——下一窗自己會接手")
        self.assertIsNotNone(ta._epoch(self.registered_state.get("relay_prev_end")),
                             "排下一窗前必須寫入 relay_prev_end（下一窗 D5 閘的錨）")

    def test_done_state_fires_relay_done_and_rearms_the_sentinel(self) -> None:
        hb = self._handback(_tmpdir(self, "relay-hb-"), next_step="")
        rc, written, events, alert_calls, arm_calls, registered = self._run(
            run_resume_result={"handback_verdict": "written", "handback_path": str(hb),
                               "files_changed": 1, "route_strategy": planner.STRATEGY_RESUME},
            band=quota_policy.BAND_FREE)
        self.assertTrue(any(e["event"] == "relay_done" for e in events))
        self.assertEqual(registered, [], "DONE 不得再排下一窗")
        self.assertEqual(len(arm_calls), 1, "DONE 仍必須重掛哨兵（G4 判準1）")
        self.assertEqual(rc, 0)

    def test_no_progress_stop_escalates_loudly_exactly_once(self) -> None:
        """④ 假格：連續零推進達門檻 ⇒ `escalate(loud)` 恰一次＋零續排＋仍重掛哨兵。"""
        rc, written, events, alert_calls, arm_calls, registered = self._run(
            run_resume_result={"_rc": None},  # rc=None：handback_verdict/files_changed 保持乾淨初值
            band=quota_policy.BAND_FREE)
        self.assertEqual(written["state"], "resume_failed")
        self.assertTrue(any(e["event"] == "relay_stopped" and e.get("why") == "no_progress"
                            for e in events))
        loud_calls = [c for c in alert_calls if c["loud"]]
        self.assertEqual(len(loud_calls), 1, "escalate(loud) 必須恰一次")
        self.assertEqual(registered, [])
        self.assertEqual(len(arm_calls), 1, "無新進度停止仍要重掛哨兵（G4 判準1）")

    def test_quota_stop_hands_back_to_the_sentinel_quietly(self) -> None:
        """② 假格：band 收緊（此處用 unmeasured 模擬「量不到 ≠ free」）⇒ 交回巡邏，不吵。"""
        hb = self._handback(_tmpdir(self, "relay-hb-"), next_step="還沒做完")
        rc, written, events, alert_calls, arm_calls, registered = self._run(
            run_resume_result={"handback_verdict": "written", "handback_path": str(hb),
                               "files_changed": 1, "route_strategy": planner.STRATEGY_RESUME},
            band=quota_policy.BAND_UNMEASURED)
        self.assertTrue(any(e["event"] == "relay_stopped" and e.get("why") == "band"
                            for e in events))
        self.assertFalse(any(c["loud"] for c in alert_calls), "QUOTA_STOP 不該吵人")
        self.assertEqual(len(arm_calls), 1, "交回哨兵巡邏＝仍要重掛（G4 判準1）")

    def test_no_progress_stop_records_a_persistent_unattended_outcome(self) -> None:
        """F3-FIX3(a)：no_progress 停下時，除了 loud alert，還要在 trace_dir() 落一行持久結局
        ——alert 在 dead_agents==0 時不敲桌面、AUTOSDD_ATTENTION.md 會蒸發 ⇒ 預設組態下使用者
        收不到「額度回來了但主 agent 起不來、已停」。這份持久結局是 --pace／--check 主動印警語
        （FIX3(b)）的資料源。"""
        trace = _tmpdir(self, "fix3a-trace-")
        with unittest.mock.patch.dict(os.environ, {endurance_env.TRACE_DIR_ENV: str(trace)}):
            _rc, _written, events, _alerts, _arm, _reg = self._run(
                run_resume_result={"_rc": None},  # rc=None ⇒ 乾淨初值 ⇒ 零進度 ⇒ NO_PROGRESS_STOP
                band=quota_policy.BAND_FREE)
        self.assertTrue(any(e["event"] == "relay_stopped" and e.get("why") == "no_progress"
                            for e in events), events)
        outcome = trace / endurance_env.UNATTENDED_OUTCOME_NAME
        self.assertTrue(outcome.is_file(), "no_progress 停下沒有落持久結局檔（使用者回來收不到）")
        recs = [json.loads(ln) for ln in outcome.read_text(encoding="utf-8").splitlines()
                if ln.strip()]
        self.assertEqual(len(recs), 1, recs)
        self.assertEqual(recs[0]["event"], "unattended_stop")
        self.assertEqual(recs[0]["reason"], "no_progress")
        self.assertEqual(recs[0]["session"], "sid-relay")

    def test_no_progress_stop_never_writes_to_the_real_trace_home(self) -> None:
        """DEF-200-239 測試污染止血（紅綠自證）：no_progress 停下經 `settle_window`→
        `record_unattended_outcome` 落結局檔；`_run` 若未把 `AUTOSDD_TRACE_DIR` 隔離到 tmpdir，
        `trace_dir()` 會解析到開發者真實 `~/.autosdd/traces` 並寫入假結局（2026-09-06 全模組
        實測 7 支洩漏、cursor 殘留值 45）。本測試**刻意不**設 `TRACE_DIR_ENV`，以**非寫入**
        spy 捕捉 `record` 當下的居所解析（紅態亦零污染真 home），斷言 `_run` 自身已把它導到
        tmpdir。修前（`_run` 無隔離）居所＝真 home ⇒ 紅；修後＝tmpdir ⇒ 綠。"""
        real_home = str(Path.home().joinpath(*endurance_env.TRACE_HOME_PARTS))
        seen: list[str] = []

        def _spy(*_a, **_k) -> bool:
            override = os.environ.get(endurance_env.TRACE_DIR_ENV)
            seen.append(override if override else real_home)
            return True  # 不真的寫，避免污染真 home（此即紅態零污染的關鍵）

        with contextlib.ExitStack() as stack:
            stack.enter_context(unittest.mock.patch.dict(os.environ, {}, clear=False))
            os.environ.pop(endurance_env.TRACE_DIR_ENV, None)  # 測 _run 的**自我**隔離
            stack.enter_context(unittest.mock.patch.object(
                endurance_env, "record_unattended_outcome", _spy))
            self._run(run_resume_result={"_rc": None}, band=quota_policy.BAND_FREE)
        self.assertTrue(seen, "no_progress 停下沒有觸發 record_unattended_outcome ⇒ 判準空轉")
        for home in seen:
            self.assertFalse(
                home == real_home or home.startswith(real_home + os.sep),
                f"_run 未把 TRACE_DIR 隔離到 tmpdir（居所={home!r}）⇒ 無人續跑結局檔會寫進"
                " 開發者真實 ~/.autosdd/traces（測試污染）")

    def test_quota_stop_records_a_quiet_outcome(self) -> None:
        """sessionctl 第二段（FR-SC-21，取代原「QUOTA_STOP 不落結局檔」）：每一窗收窗都記結局，
        QUOTA_STOP 記為 `quota_stop`（仍不 loud、不吵桌面；banner 游標制只出聲一次）。"""
        trace = _tmpdir(self, "fix3a-trace-q-")
        hb = self._handback(_tmpdir(self, "relay-hb-fix3q-"), next_step="還沒做完")
        with unittest.mock.patch.dict(os.environ, {endurance_env.TRACE_DIR_ENV: str(trace)}):
            self._run(run_resume_result={"handback_verdict": "written",
                                         "handback_path": str(hb), "files_changed": 1,
                                         "route_strategy": planner.STRATEGY_RESUME},
                      band=quota_policy.BAND_UNMEASURED)
        outcome = trace / endurance_env.UNATTENDED_OUTCOME_NAME
        recs = [json.loads(ln) for ln in outcome.read_text(encoding="utf-8").splitlines()
                if ln.strip()]
        self.assertEqual([r["reason"] for r in recs], ["quota_stop"], recs)

    def test_another_driver_stops_the_relay_loudly_and_hands_back_to_the_sentinel(self) -> None:
        """DEF-200-565：另有駕駛 ⇒ relay_stopped(other_driver)、不續棒、loud 一次、重掛哨兵。"""
        trace = _tmpdir(self, "od-trace-")
        hb = self._handback(_tmpdir(self, "relay-hb-od-"), next_step="還有第 4 步")
        with unittest.mock.patch.dict(os.environ, {endurance_env.TRACE_DIR_ENV: str(trace)}):
            _rc, _written, events, alert_calls, arm_calls, registered = self._run(
                run_resume_result={"handback_verdict": "written", "handback_path": str(hb),
                                   "files_changed": 3, "other_driver": True,
                                   "route_strategy": planner.STRATEGY_RESUME},
                band=quota_policy.BAND_FREE)
        stopped = [e for e in events if e["event"] == "relay_stopped"]
        self.assertEqual([e.get("why") for e in stopped], ["other_driver"], events)
        self.assertEqual((registered, len(arm_calls)), ([], 1), "不續棒、仍重掛哨兵（G4 判準1）")
        self.assertEqual(len([c for c in alert_calls if c["loud"]]), 1, "loud 必須恰一次")
        recs = [json.loads(ln) for ln in (trace / endurance_env.UNATTENDED_OUTCOME_NAME)
                .read_text(encoding="utf-8").splitlines() if ln.strip()]
        self.assertEqual([r["reason"] for r in recs], ["other_driver"])

    def test_relay_exhausted_stops_loudly_and_leaves_the_plan_for_a_human(self) -> None:
        """① 假格：`relay_seq` 已在上限 ⇒ 不再續排，loud 告警＋仍重掛哨兵。"""
        hb = self._handback(_tmpdir(self, "relay-hb-"), next_step="還沒做完")
        with unittest.mock.patch.object(relay_machine, "max_spawns", lambda: 1):
            tmp = _tmpdir(self, "relay-settle-cap-")
            plan = tmp / "plan.md"
            state = {**RelayStateTest.GOOD, "plan_path": str(plan), "session_id": "sid-cap",
                     "allow_resume": True, "task_name": "T-cap",
                     "transcript": str(tmp / "sid-cap.jsonl"), "relay_seq": 1}
            plan.write_text("# 任務書\n\n" + planner.render_relay(state),
                            encoding="utf-8", newline="\n")
            args = planner.build_parser().parse_args(
                ["--resume-tick", "--plan", str(plan), "--task-name", "T-cap"])
            events: list[dict] = []
            alert_calls: list[dict] = []
            arm_calls: list = []

            def _fake_run_resume(a, st, lg):
                st.update(handback_verdict="written", handback_path=str(hb),
                         files_changed=1, route_strategy=planner.STRATEGY_RESUME)
                return 0

            with contextlib.ExitStack() as stack:
                _isolate_trace_dir(self, stack)  # DEF-200-239：exhausted 結局檔不落真 home
                stack.enter_context(unittest.mock.patch.object(
                    planner, "probe_quota", lambda *_a, **_k: {
                        "open": True, "kind": guard.LIMIT_NONE, "rc": 0, "text": "ok"}))
                stack.enter_context(unittest.mock.patch.object(
                    planner, "_run_resume", side_effect=_fake_run_resume))
                stack.enter_context(unittest.mock.patch.object(
                    planner, "append_log",
                    side_effect=lambda _l, e, **f: events.append({"event": e, **f})))
                stack.enter_context(unittest.mock.patch.object(
                    planner.escalation, "alert",
                    side_effect=lambda r, s, *, loud=True, plan=None, **_:
                        (alert_calls.append({"reason": r, "loud": loud}), {})[1]))
                stack.enter_context(unittest.mock.patch.object(
                    planner, "_schtasks_remove", side_effect=lambda t: 0))
                stack.enter_context(unittest.mock.patch.object(
                    planner, "_arm_sentinel",
                    side_effect=lambda a, t, pl: (arm_calls.append(t), 0)[1]))
                stack.enter_context(unittest.mock.patch.object(
                    relay_machine, "current_band", lambda *_a, **_k: quota_policy.BAND_FREE))
                stack.enter_context(contextlib.redirect_stdout(io.StringIO()))
                stack.enter_context(contextlib.redirect_stderr(io.StringIO()))
                planner._resume_tick(args)
        self.assertTrue(any(e["event"] == "relay_stopped" and e.get("why") == "cap"
                            for e in events))
        self.assertTrue(any(c["loud"] for c in alert_calls), "達 spawn 上限必須 loud")
        self.assertEqual(len(arm_calls), 1)


class Fix3UnattendedOutcomeBannerTest(unittest.TestCase):
    """F3-FIX3(b)：無人續跑停下的持久結局，使用者一回來跑 --pace／--check 就在**輸出開頭**看到
    醒目警語；讀過即標記、不重複洗版。與 R82 桌面通知（opt-in）不衝突。"""

    def test_banner_surfaces_unread_outcome_then_reads_it_once(self) -> None:
        trace = _tmpdir(self, "fix3b-trace-")
        with unittest.mock.patch.dict(os.environ, {endurance_env.TRACE_DIR_ENV: str(trace)}):
            endurance_env.record_unattended_outcome(
                "sidB", "no_progress", reset_returned=True, handback_path="/h/b.md")
            first = endurance_env.unattended_outcome_banner()
            second = endurance_env.unattended_outcome_banner()
        self.assertIn("上次無人續跑", first)
        self.assertIn("no_progress", first)
        self.assertIn("/h/b.md", first)  # posix-abs-ok: 資料值原樣回顯
        self.assertTrue(first.endswith("\n"),
                        "banner 末尾要帶換行（planner 一行 print(..., end='') 接線）")
        self.assertEqual(second, "", "讀過的結局在下一次 --pace/--check 又洗了一次版")

    def test_empty_when_no_outcome_file_present(self) -> None:
        trace = _tmpdir(self, "fix3b-empty-")
        with unittest.mock.patch.dict(os.environ, {endurance_env.TRACE_DIR_ENV: str(trace)}):
            self.assertEqual(endurance_env.unattended_outcome_banner(), "")

    def test_pace_prints_the_banner_at_the_start_of_output(self) -> None:
        """接線鎖（不只純函式綠）：`--pace` 在輸出**開頭**印 banner，在 pace body 之前。"""
        trace = _tmpdir(self, "fix3b-pace-")
        transcript = trace / "sidP.jsonl"
        transcript.write_text('{"type":"assistant"}\n', encoding="utf-8", newline="\n")
        buf = io.StringIO()
        with unittest.mock.patch.dict(os.environ, {endurance_env.TRACE_DIR_ENV: str(trace),
                                                   guard.CONTEXT_FEED_DIR_ENV: str(trace)}):
            # feed 目錄一併隔離：無 model 的逐字稿會走 feed 退用分支（DEF-200-424），不碰真 home
            endurance_env.record_unattended_outcome(
                "sidP", "exhausted", reset_returned=False, handback_path="/h/p.md")
            with unittest.mock.patch.object(planner.ruling_io, "pace_report",
                                            lambda **_k: "PACE-BODY\n"), \
                    unittest.mock.patch.object(planner.sentinel_lifecycle, "liveness_line",
                                               lambda *_a, **_k: ""), \
                    contextlib.redirect_stdout(buf), \
                    contextlib.redirect_stderr(io.StringIO()):
                rc = planner.main(["--pace", "--transcript", str(transcript)])
        out = buf.getvalue()
        self.assertEqual(rc, 0)
        self.assertIn("上次無人續跑", out, "--pace 沒印無人續跑結局警語（蓋好沒接電）")
        self.assertLess(out.index("上次無人續跑"), out.index("PACE-BODY"),
                        "警語必須在輸出開頭（在 pace body 之前）")

    def test_check_prints_the_banner_at_the_start_of_output(self) -> None:
        """接線鎖（第二出口）：`--check` 也在輸出**開頭**印 banner，在 check_report body 之前。"""
        trace = _tmpdir(self, "fix3b-check-")
        transcript = _write_jsonl(trace / "sidC.jsonl", [1000])
        buf = io.StringIO()
        with unittest.mock.patch.dict(os.environ, {endurance_env.TRACE_DIR_ENV: str(trace)}):
            endurance_env.record_unattended_outcome(
                "sidC", "no_progress", reset_returned=True, handback_path="/h/c.md")
            with unittest.mock.patch.object(planner.sentinel_lifecycle, "liveness_line",
                                            lambda *_a, **_k: ""), \
                    contextlib.redirect_stdout(buf), \
                    contextlib.redirect_stderr(io.StringIO()):
                rc = planner.main(["--check", "--transcript", str(transcript)])
        out = buf.getvalue()
        self.assertEqual(rc, 0)
        self.assertIn("上次無人續跑", out, "--check 沒印無人續跑結局警語（蓋好沒接電）")
        self.assertLess(out.index("上次無人續跑"), out.index("session"),
                        "警語必須在輸出開頭（在 check_report body 之前）")

    def test_pace_cli_subprocess_prints_banner_first(self) -> None:
        """M-16：既有測試全都用 `patch.object` 在同一個 Python 行程裡呼叫
        `planner.main([...])`，從沒有真的另開一個獨立 CLI 行程驗證過 banner 真的會印
        出來——同行程呼叫測不到「獨立行程讀不讀得到同一份 trace_dir()」這一類只有真
        子行程才會踩到的坑（環境變數有沒有真的傳過去、cwd、sys.path）。本測試用
        `subprocess.run` 真開一支 `python tools/session_resume_planner.py --pace`，斷言
        banner 真的印在 stdout 第一行；第二次執行同樣指令不再印（游標已推進，看過一次
        就消化掉了）。"""
        tmp = _tmpdir(self, "fix3-subproc-")
        trace = tmp / "trace"
        trace.mkdir()
        transcript = tmp / "sidSub.jsonl"
        transcript.write_text('{"type":"assistant"}\n', encoding="utf-8", newline="\n")
        with unittest.mock.patch.dict(os.environ, {endurance_env.TRACE_DIR_ENV: str(trace)}):
            self.assertTrue(endurance_env.record_unattended_outcome(
                "sidSub", "no_progress", reset_returned=True,
                handback_path="/h/sub.md"),  # posix-abs-ok: 資料值原樣回顯，同型見 :4794
                "結局檔沒寫成 ⇒ 本測試對後面的斷言沒有鑑別力")
        env = _isolated_env(tmp)
        env[endurance_env.TRACE_DIR_ENV] = str(trace)

        def _run_pace() -> subprocess.CompletedProcess[str]:
            return subprocess.run(
                [sys.executable, str(_PLANNER), "--pace", "--transcript", str(transcript)],
                env=env, capture_output=True, encoding="utf-8", errors="replace",
                timeout=180, check=False)

        first = _run_pace()
        self.assertEqual(first.returncode, 0, first.stderr)
        first_lines = first.stdout.splitlines()
        self.assertTrue(first_lines, "子行程沒印任何東西 ⇒ banner 沒接到 --pace")
        self.assertIn("上次無人續跑", first_lines[0],
                     f"banner 沒有印在 stdout 第一行：{first.stdout[:200]!r}")
        self.assertIn("no_progress", first.stdout)

        second = _run_pace()
        self.assertEqual(second.returncode, 0, second.stderr)
        self.assertNotIn("上次無人續跑", second.stdout,
                         "游標沒有推進 ⇒ 第二次執行又把同一筆結局洗了一次版")


@_HEADLESS_ON
class RelayFailurePathsTest(unittest.TestCase):
    """V-d3／V-d4：失敗態一律進 WINDOW_DONE 判定並重掛哨兵；`state` 不得寫成 resumed。"""

    def _run(self, *, mock_run_resume=None, mock_choose_route=None) -> tuple:
        tmp = _tmpdir(self, "relay-fail-")
        plan = tmp / "plan.md"
        state = {**RelayStateTest.GOOD, "plan_path": str(plan), "session_id": "sid-fail",
                 "allow_resume": True, "task_name": "T-fail",
                 "transcript": str(tmp / "sid-fail.jsonl")}
        plan.write_text("# 任務書\n\n" + planner.render_relay(state),
                        encoding="utf-8", newline="\n")
        args = planner.build_parser().parse_args(
            ["--resume-tick", "--plan", str(plan), "--task-name", "T-fail"])
        arm_calls: list = []
        with contextlib.ExitStack() as stack:
            _isolate_trace_dir(self, stack)  # DEF-200-239：失敗態 no_progress 結局檔不落真 home
            stack.enter_context(unittest.mock.patch.object(
                planner, "probe_quota", lambda *_a, **_k: {
                    "open": True, "kind": guard.LIMIT_NONE, "rc": 0, "text": "ok"}))
            if mock_run_resume is not None:
                stack.enter_context(unittest.mock.patch.object(
                    planner, "_run_resume", side_effect=mock_run_resume))
            if mock_choose_route is not None:
                stack.enter_context(unittest.mock.patch.object(
                    planner, "choose_resume_route", side_effect=mock_choose_route))
            stack.enter_context(unittest.mock.patch.object(
                planner, "_schtasks_remove", side_effect=lambda t: 0))
            stack.enter_context(unittest.mock.patch.object(
                planner, "_arm_sentinel",
                side_effect=lambda a, t, pl: (arm_calls.append(t), 0)[1]))
            stack.enter_context(unittest.mock.patch.object(
                planner.escalation, "alert", side_effect=lambda *a, **k: {}))
            stack.enter_context(unittest.mock.patch.object(
                relay_machine, "current_band", lambda *_a, **_k: quota_policy.BAND_FREE))
            stack.enter_context(contextlib.redirect_stdout(io.StringIO()))
            stack.enter_context(contextlib.redirect_stderr(io.StringIO()))
            rc = planner._resume_tick(args)
        written = planner.parse_relay(plan.read_text(encoding="utf-8"))
        return rc, written, arm_calls

    def test_v_d3_a_spawn_exception_still_rearms_the_sentinel(self) -> None:
        """V-d3：`_run_resume()` 回 `None`（spawn 例外）⇒ 仍重掛哨兵。"""
        rc, written, arm_calls = self._run(mock_run_resume=lambda a, s, lg: None)
        self.assertEqual(written["state"], "resume_failed")
        self.assertEqual(written.get("relay_no_progress_streak"), 1,
                         "handback_verdict=missing、files_changed=0 ⇒ 本窗零進度")
        self.assertEqual(written.get("files_changed"), 0)
        self.assertEqual(len(arm_calls), 1, "rc=None 仍必須重掛哨兵（G4 判準1／失敗態歸屬）")
        self.assertEqual(rc, 1, "resume_rc=None ⇒ 既有契約回傳 1，重掛哨兵的 rc 不得覆蓋它")

    def test_v_d4_a_refuse_route_is_never_written_as_resumed(self) -> None:
        """V-d4：REFUSE（如 plan_path 缺席）⇒ `state` 不得為 `"resumed"`，仍重掛哨兵。"""
        rc, written, arm_calls = self._run(
            mock_choose_route=lambda *_a, **_k: {
                "strategy": planner.STRATEGY_REFUSE, "argv": None,
                "reason": "測試合成：任務書路徑缺席"})
        self.assertNotEqual(written["state"], "resumed",
                           "REFUSE 是拒絕動作，不是成功續跑，不得寫成 resumed")
        self.assertEqual(written["state"], "resume_failed")
        self.assertEqual(written.get("files_changed"), 0)
        self.assertEqual(len(arm_calls), 1, "REFUSE 仍必須重掛哨兵（G4 判準1／失敗態歸屬）")
        self.assertEqual(rc, 1, "REFUSE 的既有 rc（choose_resume_route 早退回的 1）必須沿用")


class RearmAfterStopFailureClearsTheArmedStampTest(unittest.TestCase):
    """WHY 全文搬至 CrossPlatform_Guard_Line_History.md〈R115 round-label-ok
    cbg RearmAfterStopFailureClearsTheArmedStampTest WHY〉節。"""

    def test_rc_nonzero_clears_the_latch_and_alerts_loudly(self) -> None:
        tmp = _tmpdir(self, "rearm-fail-")
        plan = tmp / "plan.md"
        hb = tmp / "handback.md"
        hb.write_text("## 下一步指令\n\n", encoding="utf-8", newline="\n")  # 完工 ⇒ 走 DONE
        state = {**RelayStateTest.GOOD, "plan_path": str(plan), "session_id": "sid-rearm-fail",
                 "allow_resume": True, "task_name": "T-rearm-fail",
                 "transcript": str(tmp / "sid-rearm-fail.jsonl"),
                 "handback_verdict": "written", "handback_path": str(hb), "files_changed": 1}
        plan.write_text("# 任務書\n\n" + planner.render_relay(state),
                        encoding="utf-8", newline="\n")
        args = planner.build_parser().parse_args(
            ["--resume-tick", "--plan", str(plan), "--task-name", "T-rearm-fail"])
        events: list[dict] = []
        alert_calls: list[dict] = []
        clear_calls: list[str] = []
        with contextlib.ExitStack() as stack:
            stack.enter_context(unittest.mock.patch.object(
                planner, "append_log",
                side_effect=lambda _l, e, **f: events.append({"event": e, **f})))
            stack.enter_context(unittest.mock.patch.object(
                planner.escalation, "alert",
                side_effect=lambda r, s, *, loud=True, plan=None, **_:
                    (alert_calls.append({"reason": r, "loud": loud}), {})[1]))
            stack.enter_context(unittest.mock.patch.object(
                planner, "_schtasks_remove", side_effect=lambda t: 0))
            stack.enter_context(unittest.mock.patch.object(
                planner, "_arm_sentinel", side_effect=lambda a, t, pl: 7))
            stack.enter_context(unittest.mock.patch.object(
                sentinel_lifecycle_arm, "clear_arm_latch",
                side_effect=lambda sid, *a, **k: clear_calls.append(sid) or True))
            stack.enter_context(unittest.mock.patch.object(
                relay_machine, "current_band", lambda *_a, **_k: quota_policy.BAND_FREE))
            rc = relay_machine.settle_window(args, state, plan, tmp / "log.jsonl", 0)
        self.assertEqual(len(clear_calls), 1,
                         "重掛失敗沒有清 arm latch——下一次 SessionStart 撿不到重新評估")
        self.assertEqual(clear_calls[0], "sid-rearm-fail")
        loud = [c for c in alert_calls if c["loud"] and "重掛哨兵失敗" in c["reason"]]
        self.assertTrue(loud, f"重掛失敗沒有 loud alert：{alert_calls}")
        failed = [e for e in events if e["event"] == "relay_rearm_failed"]
        self.assertTrue(failed, f"沒有落 relay_rearm_failed 痕跡：{events}")
        self.assertEqual(failed[-1]["rc"], 7)
        self.assertEqual(rc, 0, "resume_rc=0 的既有契約不得被重掛哨兵的 rc 覆蓋")


class RearmAfterStopSuccessLeavesAVerifiableArmedJobTest(unittest.TestCase):
    """WHY 全文搬至 CrossPlatform_Guard_Line_History.md〈R115 round-label-ok
    cbg RearmAfterStopSuccessLeavesAVerifiableArmedJobTest WHY〉節。"""

    def test_success_path_leaves_the_stamp_and_a_discoverable_job(self) -> None:
        tmp = _tmpdir(self, "rearm-success-")
        session_id = "sid-rearm-ok"
        live = tmp / f"{session_id}.jsonl"
        live.write_text('{"type":"assistant"}\n', encoding="utf-8")
        plan = tmp / "plan.md"
        plan.write_text("# 任務書\n", encoding="utf-8", newline="\n")
        state = {"session_id": session_id, "transcript": str(live), "plan_path": str(plan)}
        args = planner.build_parser().parse_args(
            ["--resume-tick", "--plan", str(plan), "--task-name", "T-whatever"])
        backend = _StatefulFakeSchedulerBackend()
        with unittest.mock.patch.object(sb, "select", return_value=backend), \
             unittest.mock.patch("tempfile.gettempdir", return_value=str(tmp)):
            marker = sentinel_lifecycle_arm.arm_marker_path(session_id)
            marker.write_text("{}", encoding="utf-8")
            rc = relay_machine._rearm_after_stop(planner, args, state, plan, tmp / "log.jsonl")
        self.assertEqual(rc, 0, "假後端的 arm() 回 0，重掛不該回非零")
        self.assertTrue(marker.is_file(),
                        "成功路徑不該動 armed stamp——它此前就存在，理當原樣留著")
        expected_task = f"AutoSDD_Sentinel_{session_id}"
        self.assertIn(expected_task, backend.list_jobs(sentinel_lifecycle.TASK_PREFIX),
                     "重掛成功後，排程器現查應含該工作，而不能只看警語是否出聲")


class RegisterAndRecordSurvivesAVanishedPlanFileTest(unittest.TestCase):
    """喚醒鏈規則6事故複本（2026-09-05 23:03）：`write_relay()` 只接 `ValueError`，
    任務書檔不存在時丟 `FileNotFoundError` 未被接住，炸穿整支無人巡邏行程。"""

    def test_a_plan_file_that_never_existed_short_circuits_without_registering(self) -> None:
        tmp = _tmpdir(self, "register-vanish-a-")
        plan = tmp / "autosdd_resume_plan_sid-vanish-a.md"  # 刻意不建立
        state = {**RelayStateTest.GOOD, "plan_path": str(plan), "session_id": "sid-vanish-a",
                 "task_name": "T-vanish-a"}
        at = datetime.now().astimezone() + timedelta(hours=1)
        register_calls: list = []
        with unittest.mock.patch.object(
                relay_machine, "single_owner_conflict", return_value=False), \
             unittest.mock.patch.object(
                planner, "register_endurance",
                side_effect=lambda *a, **k: (register_calls.append(1), (0, "x"))[1]):
            rc, cred = planner._register_and_record(plan, state, at, planner.RESUME_TICK)
        self.assertEqual((rc, cred), (1, ""), "應短路回報失敗，而不是崩潰或誤報成功")
        self.assertEqual(state.get("state"), "abandoned")
        self.assertFalse(register_calls, "不該繼續向 OS 排程器真的註冊")

    def test_the_plan_file_vanishing_between_the_two_writes_still_reports_failure(self) -> None:
        tmp = _tmpdir(self, "register-vanish-b-")
        plan = tmp / "autosdd_resume_plan_sid-vanish-b.md"
        state = {**RelayStateTest.GOOD, "plan_path": str(plan), "session_id": "sid-vanish-b",
                 "task_name": "T-vanish-b"}
        plan.write_text("# 任務書\n\n" + planner.render_relay(state),
                        encoding="utf-8", newline="\n")
        at = datetime.now().astimezone() + timedelta(hours=1)

        def _vanish_during_register(st, at_, tick):
            plan.unlink()  # 模擬 register_endurance() 執行期間檔案被系統清掉
            return 0, "已回讀（測試）"

        with unittest.mock.patch.object(
                relay_machine, "single_owner_conflict", return_value=False), \
             unittest.mock.patch.object(
                planner, "register_endurance", side_effect=_vanish_during_register), \
             unittest.mock.patch.object(
                sb, "select", return_value=_StatefulFakeSchedulerBackend()):
            rc, cred = planner._register_and_record(plan, state, at, planner.RESUME_TICK)
        self.assertEqual((rc, cred), (1, ""),
                         "第二次 write_relay 才是最終持久化，失敗必須讓整體回報失敗")


class RearmAfterStopAndSentinelEscalateSurviveAVanishedPlanFileTest(unittest.TestCase):
    """喚醒鏈規則6事故（2026-09-05 23:03）的兩個真實觸發路徑：`_rearm_after_stop`
    （事故本體）與 `_sentinel_tick` 的 `escalate` 分支（四個裸 `write_relay` 站點中
    優先度最高的一個，靠它才能大聲叫人）；兩者都經 `_write_relay_best_effort`／
    `_register_and_record` 保護，此前皆會未捕捉崩潰。"""

    def test_rearm_after_stop_does_not_crash_and_recovers_loudly(self) -> None:
        tmp = _tmpdir(self, "rearm-vanish-")
        plan = tmp / "plan.md"
        live = tmp / "sid-rearm-vanish.jsonl"
        live.write_text('{"type":"assistant"}\n', encoding="utf-8")
        state = {**RelayStateTest.GOOD, "plan_path": str(plan), "session_id": "sid-rearm-vanish",
                 "task_name": "T-rearm-vanish", "transcript": str(live)}
        plan.write_text("# 任務書\n\n" + planner.render_relay(state),
                        encoding="utf-8", newline="\n")
        args = planner.build_parser().parse_args(
            ["--resume-tick", "--plan", str(plan), "--task-name", "T-rearm-vanish"])
        alert_calls: list[dict] = []
        clear_calls: list[str] = []
        plan.unlink()  # 事故重現：等待期間任務書已被系統（易失暫存目錄）清掉
        with contextlib.ExitStack() as stack:
            stack.enter_context(unittest.mock.patch.object(
                sb, "select", return_value=_StatefulFakeSchedulerBackend()))
            stack.enter_context(unittest.mock.patch.object(
                planner.escalation, "alert",
                side_effect=lambda r, s, *, loud=True, plan=None, **_:
                    (alert_calls.append({"reason": r, "loud": loud}), {})[1]))
            stack.enter_context(unittest.mock.patch.object(
                sentinel_lifecycle_arm, "clear_arm_latch",
                side_effect=lambda sid, *a, **k: clear_calls.append(sid) or True))
            rc = relay_machine._rearm_after_stop(planner, args, state, plan, tmp / "log.jsonl")
        self.assertEqual(rc, 1, "應回報失敗，而不是崩潰或誤報成功")
        self.assertEqual(clear_calls, ["sid-rearm-vanish"], "既有『清 latch』復原邏輯要真的跑到")
        loud = [c for c in alert_calls if c["loud"] and "重掛哨兵失敗" in c["reason"]]
        self.assertTrue(loud, f"沒有 loud alert：{alert_calls}")

    def test_sentinel_escalate_still_alerts_and_removes_the_schtask(self) -> None:
        tmp = _tmpdir(self, "sentinel-escalate-vanish-")
        plan = tmp / "plan.md"
        live = tmp / "sid-escalate-vanish.jsonl"
        live.write_text('{"type":"assistant"}\n', encoding="utf-8")
        state = {**RelayStateTest.GOOD, "plan_path": str(plan),
                 "session_id": "sid-escalate-vanish", "task_name": "T-escalate-vanish",
                 "kind": "sentinel", "transcript": str(live),
                 "log_path": str(tmp / "log.jsonl")}
        plan.write_text("# 任務書\n\n" + planner.render_relay(state),
                        encoding="utf-8", newline="\n")
        args = planner.build_parser().parse_args(
            ["--sentinel-tick", "--plan", str(plan), "--task-name", "T-escalate-vanish"])
        alert_calls: list[dict] = []
        removed: list[str] = []
        plan.unlink()  # 事故重現：write_relay 在 escalate 分支當下找不到任務書檔
        with contextlib.ExitStack() as stack:
            stack.enter_context(unittest.mock.patch.object(
                sb, "select", return_value=_StatefulFakeSchedulerBackend()))
            stack.enter_context(unittest.mock.patch.object(
                planner, "sentinel_decide",
                lambda *_a, **_k: {"action": "escalate", "reason": "測試合成"}))
            stack.enter_context(unittest.mock.patch.object(
                planner, "_schtasks_remove",
                side_effect=lambda t: (removed.append(t), 0)[1]))
            stack.enter_context(unittest.mock.patch.object(
                planner.escalation, "alert",
                side_effect=lambda r, s, *, loud=True, plan=None, **_:
                    (alert_calls.append({"reason": r, "loud": loud}), {})[1]))
            stack.enter_context(contextlib.redirect_stdout(io.StringIO()))
            rc = planner._sentinel_tick(args)
        self.assertEqual(rc, 1, "escalate 分支的既有契約：loud 一定回 1")
        self.assertEqual(removed, ["T-escalate-vanish"], "write_relay 失敗不得連累收尾動作")
        loud = [c for c in alert_calls if c["loud"]]
        self.assertTrue(loud, f"write_relay 失敗導致連告警都發不出去：{alert_calls}")


@_HEADLESS_ON
class RearmAndSentinelRearmedBranchesAlsoAlertLoudOnFailureTest(unittest.TestCase):
    """對抗式複審發現（規則6修復收尾）：`_resume_tick` 的 `rearm` 分支與 `_sentinel_tick`
    的 `arm_reset`／尾段分支此前只把失敗寫進同名 log 事件（`"rearmed"`／
    `"sentinel_rearmed"`）就直接 return，不清 arm latch、不 loud alert——喚醒鏈在每一輪
    巡邏都可能悄悄斷線且無人知曉，是比崩潰更隱蔽的同型缺口（上面兩支測試守的
    `_rearm_after_stop`／escalate 分支不涵蓋這兩站）。"""

    def test_resume_tick_rearm_branch_alerts_loud_when_register_fails(self) -> None:
        tmp = _tmpdir(self, "rearm-branch-fail-")
        plan = tmp / "plan.md"
        state = {**RelayStateTest.GOOD, "plan_path": str(plan), "session_id": "sid-rearm-fail",
                 "task_name": "T-rearm-fail", "log_path": str(tmp / "log.jsonl")}
        plan.write_text("# 任務書\n\n" + planner.render_relay(state),
                        encoding="utf-8", newline="\n")
        args = planner.build_parser().parse_args(
            ["--resume-tick", "--plan", str(plan), "--task-name", "T-rearm-fail"])
        fresh_reset = datetime.now().astimezone() + timedelta(hours=5)
        alert_calls: list[dict] = []
        clear_calls: list[str] = []
        with contextlib.ExitStack() as stack:
            stack.enter_context(unittest.mock.patch.object(
                planner, "probe_quota", lambda *_a, **_k: {
                    "open": False, "kind": guard.LIMIT_SESSION, "rc": 1, "text": "hit"}))
            stack.enter_context(unittest.mock.patch.object(
                planner, "tick_plan", lambda *_a, **_k: {
                    "action": "rearm", "state": "waiting", "at": fresh_reset,
                    "reason": "測試合成"}))
            stack.enter_context(unittest.mock.patch.object(
                planner, "register_endurance", lambda st, at, tick: (1, "")))
            stack.enter_context(unittest.mock.patch.object(
                planner.escalation, "alert",
                side_effect=lambda r, s, *, loud=True, plan=None, **_:
                    (alert_calls.append({"reason": r, "loud": loud}), {})[1]))
            stack.enter_context(unittest.mock.patch.object(
                sentinel_lifecycle_arm, "clear_arm_latch",
                side_effect=lambda sid, *a, **k: clear_calls.append(sid) or True))
            stack.enter_context(contextlib.redirect_stdout(io.StringIO()))
            stack.enter_context(contextlib.redirect_stderr(io.StringIO()))
            rc = planner._resume_tick(args)
        self.assertEqual(rc, 1, "應回報失敗，而不是誤報成功")
        self.assertEqual(clear_calls, ["sid-rearm-fail"], "rearm 分支失敗也要清 arm latch")
        loud = [c for c in alert_calls if c["loud"] and "重掛哨兵失敗" in c["reason"]]
        self.assertTrue(loud, f"rearm 分支失敗卻沒有 loud alert：{alert_calls}")

    def test_sentinel_tick_arm_reset_branch_alerts_loud_when_register_fails(self) -> None:
        tmp = _tmpdir(self, "sentinel-rearm-fail-")
        plan = tmp / "plan.md"
        live = tmp / "sid-sentinel-rearm-fail.jsonl"
        live.write_text('{"type":"assistant"}\n', encoding="utf-8")
        state = {**RelayStateTest.GOOD, "plan_path": str(plan),
                 "session_id": "sid-sentinel-rearm-fail", "task_name": "T-sentinel-rearm-fail",
                 "kind": "sentinel", "transcript": str(live), "log_path": str(tmp / "log.jsonl")}
        plan.write_text("# 任務書\n\n" + planner.render_relay(state),
                        encoding="utf-8", newline="\n")
        args = planner.build_parser().parse_args(
            ["--sentinel-tick", "--plan", str(plan), "--task-name", "T-sentinel-rearm-fail"])
        alert_calls: list[dict] = []
        clear_calls: list[str] = []
        with contextlib.ExitStack() as stack:
            stack.enter_context(unittest.mock.patch.object(
                sb, "select", return_value=_StatefulFakeSchedulerBackend()))
            stack.enter_context(unittest.mock.patch.object(
                planner, "sentinel_decide",
                lambda *_a, **_k: {"action": "arm_reset",
                                    "reset_at": datetime.now().astimezone() + timedelta(hours=5),
                                    "reset_source": "測試合成", "at": datetime.now().astimezone(),
                                    "reason": "測試合成"}))
            stack.enter_context(unittest.mock.patch.object(
                planner, "register_endurance", lambda st, at, tick: (1, "")))
            stack.enter_context(unittest.mock.patch.object(
                planner.escalation, "alert",
                side_effect=lambda r, s, *, loud=True, plan=None, **_:
                    (alert_calls.append({"reason": r, "loud": loud}), {})[1]))
            stack.enter_context(unittest.mock.patch.object(
                sentinel_lifecycle_arm, "clear_arm_latch",
                side_effect=lambda sid, *a, **k: clear_calls.append(sid) or True))
            stack.enter_context(contextlib.redirect_stdout(io.StringIO()))
            rc = planner._sentinel_tick(args)
        self.assertEqual(rc, 1, "應回報失敗，而不是誤報成功")
        self.assertEqual(clear_calls, ["sid-sentinel-rearm-fail"], "尾段失敗也要清 arm latch")
        loud = [c for c in alert_calls if c["loud"] and "哨兵重掛失敗" in c["reason"]]
        self.assertTrue(loud, f"尾段失敗卻沒有 loud alert：{alert_calls}")

    def test_resume_tick_early_wake_branch_alerts_loud_when_the_rearm_fails(self) -> None:
        """DEF-200-516（A-1）：早醒重掛失敗＝唯一一次觸發被吃掉；同款要 rc=1、清 latch、loud。"""
        tmp = _tmpdir(self, "early-rearm-fail-")
        plan = tmp / "plan.md"
        reset_at = datetime.now().astimezone() + timedelta(hours=2)
        state = {**RelayStateTest.GOOD, "plan_path": str(plan), "session_id": "sid-early-fail",
                 "task_name": "T-early-fail", "kind": "manual", "reset_at": reset_at.isoformat(),
                 "log_path": str(tmp / "log.jsonl")}
        plan.write_text("# 任務書\n\n" + planner.render_relay(state), "utf-8", newline="\n")
        args = planner.build_parser().parse_args(
            ["--resume-tick", "--plan", str(plan), "--task-name", "T-early-fail"])
        alerts, clears, patch = [], [], unittest.mock.patch.object
        # 排程接縫要寫全名：`SchedulerHygieneTest` 以 AST 認 `unittest.mock.patch.object(` 這個形狀
        with patch(planner, "probe_quota", side_effect=AssertionError("早醒不得探測")), \
                unittest.mock.patch.object(planner, "_register_and_record", return_value=(1, "")), \
                patch(planner.escalation, "alert",
                      side_effect=lambda r, s, *, loud=True, **_: alerts.append((r, loud)) or {}), \
                patch(sentinel_lifecycle_arm, "clear_arm_latch",
                      side_effect=lambda sid, *a, **k: clears.append(sid) or True), \
                contextlib.redirect_stdout(io.StringIO()):
            rc = planner._resume_tick(args)
        self.assertEqual(rc, 1, "重掛失敗卻回報成功")
        self.assertEqual(clears, ["sid-early-fail"], "早醒分支重掛失敗也要清 arm latch")
        self.assertTrue([1 for r, loud in alerts if loud and "等待 reset 重掛失敗" in r],
                        f"早醒重掛失敗卻沒有 loud alert：{alerts}")


class DisarmClearsTheArmedStampTest(unittest.TestCase):
    """ADR-XPLAT-014 C5'／C10'（DEF-200-269 併修）：拆掉一支哨兵**必須同步清 armed stamp**。
    三條會拆哨兵的臂（`_sentinel_tick` disarm／escalate、`_abort_and_unregister`、
    `quota_back_no_resume`）全部經 `planner._schtasks_remove()` 這一個漏斗 ⇒ 清 stamp
    落在漏斗，一次證完。立案實跡已搬至 R86 護欄重釘證據檔 §E。
    """

    def test_removing_a_sentinel_task_clears_its_armed_stamp(self) -> None:
        tmp = _tmpdir(self, "disarm-stamp-")
        sid = "sid-disarm"
        task = f"{sentinel_lifecycle.TASK_PREFIX}{sid}"
        backend = _StatefulFakeSchedulerBackend().seed(task)
        with unittest.mock.patch.object(sb, "select", return_value=backend), \
             unittest.mock.patch("tempfile.gettempdir", return_value=str(tmp)):
            marker = sentinel_lifecycle_arm.arm_marker_path(sid)
            marker.write_text("{}", encoding="utf-8")
            rc = planner._schtasks_remove(task)
            survived = marker.is_file()
        self.assertEqual(rc, 0)
        self.assertNotIn(task, backend.list_jobs(sentinel_lifecycle.TASK_PREFIX))
        self.assertFalse(survived, "哨兵拆了、armed stamp 卻還在 ⇒ 互動 session 永遠 latched")

    def test_removing_a_non_sentinel_task_touches_no_stamp(self) -> None:
        """控制組：`-Once` 續航排程（非哨兵前綴）拆掉時不得誤刪任何 session 的 stamp。"""
        tmp = _tmpdir(self, "disarm-once-")
        backend = _StatefulFakeSchedulerBackend().seed("AutoSDD_SessionResume_sid-x")
        with unittest.mock.patch.object(sb, "select", return_value=backend), \
             unittest.mock.patch("tempfile.gettempdir", return_value=str(tmp)):
            marker = sentinel_lifecycle_arm.arm_marker_path("sid-x")
            marker.write_text("{}", encoding="utf-8")
            planner._schtasks_remove("AutoSDD_SessionResume_sid-x")
            self.assertTrue(marker.is_file())


class RelaySpawnFailureIsTreatedAsAStopStateTest(unittest.TestCase):
    """SD-4：`RELAY_NEXT` 排程失敗＝喚醒鏈斷線，必須視同停止次態。

    立案：舊版 `settle_window()` 的 RELAY_NEXT 分支在 `_register_and_record` 回
    rc≠0 時仍無條件記 `relay_spawned`（含憑證的成功痕跡）然後裸 `return rc`——
    不重掛哨兵、不清閂、不 loud：下一窗永遠不會來，痕跡上卻寫著「已排」。
    """

    def _settle(self, *, arm_rc: int) -> tuple:
        tmp = _tmpdir(self, "spawn-fail-")
        plan = tmp / "plan.md"
        hb = tmp / "handback.md"
        hb.write_text("## 下一步指令\n還有第 4 步\n", encoding="utf-8", newline="\n")
        state = {**RelayStateTest.GOOD, "plan_path": str(plan), "session_id": "sid-spawn-fail",
                 "allow_resume": True, "task_name": "T-spawn-fail",
                 "transcript": str(tmp / "sid-spawn-fail.jsonl"),
                 "handback_verdict": "written", "handback_path": str(hb),
                 "files_changed": 2, "relay_seq": 0}
        plan.write_text("# 任務書\n\n" + planner.render_relay(state),
                        encoding="utf-8", newline="\n")
        args = planner.build_parser().parse_args(
            ["--resume-tick", "--plan", str(plan), "--task-name", "T-spawn-fail"])
        events: list[dict] = []
        alert_calls: list[dict] = []
        arm_calls: list = []
        clear_calls: list[str] = []
        with contextlib.ExitStack() as stack:
            stack.enter_context(unittest.mock.patch.object(
                planner, "append_log",
                side_effect=lambda _l, e, **f: events.append({"event": e, **f})))
            stack.enter_context(unittest.mock.patch.object(
                planner.escalation, "alert",
                side_effect=lambda r, s, *, loud=True, plan=None, **_:
                    (alert_calls.append({"reason": r, "loud": loud}), {})[1]))
            stack.enter_context(unittest.mock.patch.object(
                planner, "_schtasks_remove", side_effect=lambda t: 0))
            stack.enter_context(unittest.mock.patch.object(
                planner, "_register_and_record",
                side_effect=lambda pl, st, at, tick: (1, "合成失敗")))
            stack.enter_context(unittest.mock.patch.object(
                planner, "_arm_sentinel",
                side_effect=lambda a, t, pl: (arm_calls.append(t), arm_rc)[1]))
            stack.enter_context(unittest.mock.patch.object(
                sentinel_lifecycle_arm, "clear_arm_latch",
                side_effect=lambda sid, *a, **k: clear_calls.append(sid) or True))
            stack.enter_context(unittest.mock.patch.object(
                relay_machine, "current_band", lambda *_a, **_k: quota_policy.BAND_FREE))
            rc = relay_machine.settle_window(args, state, plan, tmp / "log.jsonl", 0)
        return rc, state, events, alert_calls, arm_calls, clear_calls

    def test_spawn_failure_never_logs_a_success_trace_and_rearms(self) -> None:
        rc, state, events, alert_calls, arm_calls, _ = self._settle(arm_rc=0)
        self.assertFalse(any(e["event"] == "relay_spawned" for e in events),
                         f"排程失敗仍記 relay_spawned＝含憑證的假成功痕跡：{events}")
        failed = [e for e in events if e["event"] == "relay_spawn_failed"]
        self.assertTrue(failed, f"沒有落 relay_spawn_failed 痕跡：{events}")
        self.assertEqual(failed[-1]["rc"], 1)
        self.assertEqual(len(arm_calls), 1, "排程失敗＝停止次態，必須重掛哨兵恰一次")
        self.assertTrue([c for c in alert_calls if c["loud"]],
                        f"喚醒鏈斷線沒有 loud alert：{alert_calls}")
        self.assertEqual(rc, 1, "必須沿用排程 rc；回 rearm rc（此處為 0）＝假綠")
        self.assertEqual(state["relay_seq"], 1,
                         "seq 不回退（fail-safe：失敗窗燒掉一格，讓接力更早停）")

    def test_double_failure_still_clears_the_arm_latch(self) -> None:
        rc, _state, events, _alerts, arm_calls, clear_calls = self._settle(arm_rc=1)
        self.assertEqual(len(arm_calls), 1)
        self.assertEqual(clear_calls, ["sid-spawn-fail"],
                         "重掛也失敗時必須清 arm latch，供下次 SessionStart 重新評估")
        failed = [e for e in events if e["event"] == "relay_rearm_failed"]
        self.assertTrue(failed, f"沒有落 relay_rearm_failed 痕跡：{events}")
        self.assertEqual(failed[-1]["rc"], 1)


class SettleWindowCrashStillDisposesTest(unittest.TestCase):
    """SD-8：`settle_window()` 主體炸掉時不得靜默炸穿。

    立案：本函式由 pythonw 無 console 行程執行（stderr=None），未捕捉例外＝行程
    靜默消失：-Once 排程沒拆、哨兵沒重掛、arm latch 沒清、零痕跡。兜底 handler
    必須先做處置（拆排程＋重掛哨兵）再落痕跡，回傳沿用 `resume_rc` 既有契約。
    """

    def test_a_crash_inside_the_body_still_disposes_and_leaves_a_trace(self) -> None:
        tmp = _tmpdir(self, "settle-crash-")
        plan = tmp / "plan.md"
        state = {**RelayStateTest.GOOD, "plan_path": str(plan), "session_id": "sid-crash",
                 "allow_resume": True, "task_name": "T-crash",
                 "transcript": str(tmp / "sid-crash.jsonl")}
        plan.write_text("# 任務書\n\n" + planner.render_relay(state),
                        encoding="utf-8", newline="\n")
        args = planner.build_parser().parse_args(
            ["--resume-tick", "--plan", str(plan), "--task-name", "T-crash"])
        events: list[dict] = []
        alert_calls: list[dict] = []
        arm_calls: list = []
        remove_calls: list[str] = []
        with contextlib.ExitStack() as stack:
            stack.enter_context(unittest.mock.patch.object(
                planner, "append_log",
                side_effect=lambda _l, e, **f: events.append({"event": e, **f})))
            stack.enter_context(unittest.mock.patch.object(
                planner.escalation, "alert",
                side_effect=lambda r, s, *, loud=True, plan=None, **_:
                    (alert_calls.append({"reason": r, "loud": loud}), {})[1]))
            stack.enter_context(unittest.mock.patch.object(
                planner, "_schtasks_remove",
                side_effect=lambda t: (remove_calls.append(t), 0)[1]))
            stack.enter_context(unittest.mock.patch.object(
                planner, "_arm_sentinel",
                side_effect=lambda a, t, pl: (arm_calls.append(t), 0)[1]))
            stack.enter_context(unittest.mock.patch.object(
                relay_machine, "current_band",
                side_effect=RuntimeError("合成崩潰：band 現查炸掉")))
            rc = relay_machine.settle_window(args, state, plan, tmp / "log.jsonl", 0)
        self.assertEqual(rc, 0, "崩潰兜底的回傳必須沿用 resume_rc 既有契約")
        self.assertEqual(remove_calls, ["T-crash"], "崩潰時必須 best-effort 拆 -Once 排程")
        self.assertEqual(len(arm_calls), 1, "崩潰時必須重掛哨兵（喚醒鏈不得斷線）")
        self.assertTrue([c for c in alert_calls if c["loud"]],
                        f"崩潰沒有 loud alert：{alert_calls}")
        crashed = [e for e in events if e["event"] == "relay_settle_crashed"]
        self.assertTrue(crashed, f"沒有落 relay_settle_crashed 痕跡：{events}")
        self.assertIn("RuntimeError", crashed[-1].get("error", ""))


# ═══════════════════════ R115 修復波：G1~G4 實作批四方複審 blocking（F1~F4） round-label-ok
# 施工圖同上（PRD_Amendment_R113_WakeChain_LastMile.md）。四筆 blocking 各自的立案見
# 各測試類 docstring；F1~F3 的共同紀律＝**不 mock `_run_resume()`**（既有回歸鎖群體
# 全數 mock 掉它、直接把 handback_verdict/handback_path/files_changed/route_strategy
# 塞進 state，於是 `_run_resume()` 內部真正的接線缺口對整個既有鎖群體隱形）。


@_HEADLESS_ON
class RunResumeWritesHandbackPathIntoStateTest(unittest.TestCase):
    """WHY 全文搬至 CrossPlatform_Guard_Line_History.md〈R115 round-label-ok
    cbg RunResumeWritesHandbackPathIntoStateTest WHY〉節。"""

    def setUp(self) -> None:
        self.tmp = _tmpdir(self, "relay-f1-")
        old = os.environ.get(endurance_env.HANDBACK_DIR_ENV)
        os.environ[endurance_env.HANDBACK_DIR_ENV] = str(self.tmp / "handback")
        self.addCleanup(lambda: os.environ.pop(endurance_env.HANDBACK_DIR_ENV, None)
                        if old is None else os.environ.update(
                            {endurance_env.HANDBACK_DIR_ENV: old}))
        # FLK2（DEF-200-654）：選路吃額度快取的週軸（`resume_route.weekly_why`）；給專屬空快取
        # ⇒ 必走 RESUME，不隨模組共用快取裡別支測試留下的讀數改道 FRESH。
        self.enterContext(unittest.mock.patch.dict(
            os.environ, {quota_meter.CACHE_DIR_ENV: str(self.tmp / "qcache")}))
        self.plan = self.tmp / "plan.md"
        self.transcript = self.tmp / "sid-f1.jsonl"
        self.transcript.write_text('{"type":"assistant"}\n', encoding="utf-8")
        self.scratch = (_REPO_ROOT / "tools" / "tests"
                        / f".r115_f1_scratch_{os.getpid()}.tmp")
        self.addCleanup(lambda: self.scratch.unlink(missing_ok=True))

    def test_state_handback_path_is_populated_and_relay_next_is_reached(self) -> None:
        report = resume_route.handback_report("sid-f1")

        class _Done:
            returncode, stdout, stderr = 0, "", ""

        real = planner.subprocess.run

        def _fake_run(argv, **kwargs):
            if isinstance(argv, list) and argv[:1] == ["git"]:
                return real(argv, **kwargs)
            report.write_text(
                "## 做了什麼\n測試\n## 驗了什麼\nrc=0\n## 卡在哪\n無\n"
                "## 下一步指令\n還有第 4 步\n", encoding="utf-8")
            self.scratch.write_text("scratch", encoding="utf-8")  # 判準④：真實 files_changed>0
            return _Done()

        planner.subprocess.run = _fake_run
        self.addCleanup(setattr, planner.subprocess, "run", real)

        state = {**RelayStateTest.GOOD, "plan_path": str(self.plan), "session_id": "sid-f1",
                 "allow_resume": True, "task_name": "T-f1", "transcript": str(self.transcript),
                 "log_path": str(self.tmp / "log.jsonl")}
        self.plan.write_text("# 任務書\n\n" + planner.render_relay(state),
                             encoding="utf-8", newline="\n")
        args = planner.build_parser().parse_args(
            ["--resume-tick", "--plan", str(self.plan), "--task-name", "T-f1"])
        registered: list = []
        arm_calls: list = []

        # 🔴 mock 的是 `register_endurance`（真正的排程器呼叫），不是 `_register_and_record`
        # 史料搬至 CrossPlatform_R189_SessionGate_Family_Lock_Audit_Evidence.md〈九-F〉§36。
        def _fake_register_endurance(st, at, tick):
            registered.append((st.get("relay_seq"), tick))
            return 0, "已回讀（測試）"

        with contextlib.ExitStack() as stack:
            stack.enter_context(unittest.mock.patch.object(
                planner, "probe_quota", lambda *_a, **_k: {
                    "open": True, "kind": guard.LIMIT_NONE, "rc": 0, "text": "ok"}))
            stack.enter_context(unittest.mock.patch.object(
                planner, "register_endurance", side_effect=_fake_register_endurance))
            stack.enter_context(unittest.mock.patch.object(
                planner, "_schtasks_remove", side_effect=lambda t: 0))
            stack.enter_context(unittest.mock.patch.object(
                planner, "_arm_sentinel",
                side_effect=lambda a, t, pl: (arm_calls.append(t), 0)[1]))
            stack.enter_context(unittest.mock.patch.object(
                planner.escalation, "alert", side_effect=lambda *a, **k: {}))
            stack.enter_context(unittest.mock.patch.object(
                relay_machine, "current_band", lambda *_a, **_k: quota_policy.BAND_FREE))
            stack.enter_context(contextlib.redirect_stdout(io.StringIO()))
            stack.enter_context(contextlib.redirect_stderr(io.StringIO()))
            planner._resume_tick(args)
        written = planner.parse_relay(self.plan.read_text(encoding="utf-8"))
        self.assertTrue(written.get("handback_path"),
                        "state['handback_path'] 仍是空字串——生產路徑沒有把它寫回 state")
        self.assertEqual(written["handback_path"], str(report),
                         "state['handback_path'] 與 prompt 注入的不是同一支交接檔")
        self.assertEqual(registered, [(1, planner.RESUME_TICK)],
                         "判準①②③④合成全真卻沒有重排下一窗 ⇒ RELAY_NEXT 生產面不可達"
                         "（handback_path 恆空會讓判準③恆判無未完項而誤收斂到 DONE）")
        self.assertEqual(arm_calls, [], "RELAY_NEXT 不該重掛哨兵——下一窗自己會接手")


@_HEADLESS_ON
class APreFailureIsNeverWrittenAsResumedTest(unittest.TestCase):
    """WHY 全文搬至 CrossPlatform_Guard_Line_History.md〈R115 round-label-ok
    cbg APreFailureIsNeverWrittenAsResumedTest WHY〉節。"""

    def setUp(self) -> None:
        self.tmp = _tmpdir(self, "relay-f2-")
        self.plan = self.tmp / "plan.md"
        self.transcript = self.tmp / "sid-f2.jsonl"
        self.transcript.write_text('{"type":"assistant"}\n', encoding="utf-8")
        self.calls: list = []
        real = planner.subprocess.run

        def _fake_run(argv, **kwargs):
            if isinstance(argv, list) and argv[:1] == ["git"]:
                return real(argv, **kwargs)
            self.calls.append(argv)
            return unittest.mock.MagicMock(returncode=0, stdout="", stderr="")

        planner.subprocess.run = _fake_run
        self.addCleanup(setattr, planner.subprocess, "run", real)

    def test_a_pre_failure_is_recorded_as_resume_failed_not_resumed(self) -> None:
        state = {**RelayStateTest.GOOD, "plan_path": str(self.plan), "session_id": "sid-f2",
                 "allow_resume": True, "task_name": "T-f2", "transcript": str(self.transcript),
                 "log_path": str(self.tmp / "log.jsonl")}
        self.plan.write_text("# 任務書\n\n" + planner.render_relay(state),
                             encoding="utf-8", newline="\n")
        args = planner.build_parser().parse_args(
            ["--resume-tick", "--plan", str(self.plan), "--task-name", "T-f2"])
        arm_calls: list = []
        with contextlib.ExitStack() as stack:
            _isolate_trace_dir(self, stack)  # DEF-200-239：no_progress 結局檔不落真 home
            stack.enter_context(unittest.mock.patch.object(
                planner, "probe_quota", lambda *_a, **_k: {
                    "open": True, "kind": guard.LIMIT_NONE, "rc": 0, "text": "ok"}))
            # 2026-09-07（INV2/INV3 拆除）：姿態檔只有一份，preflight 驗的就是
            # `UNATTENDED_SETTINGS`；換成不存在的路徑即模擬 A-PRE 拒 spawn。
            stack.enter_context(unittest.mock.patch.object(
                resume_route, "UNATTENDED_SETTINGS",
                self.tmp / "ghost-settings.json"))
            stack.enter_context(unittest.mock.patch.object(
                planner, "_schtasks_remove", side_effect=lambda t: 0))
            stack.enter_context(unittest.mock.patch.object(
                planner, "_arm_sentinel",
                side_effect=lambda a, t, pl: (arm_calls.append(t), 0)[1]))
            stack.enter_context(unittest.mock.patch.object(
                planner.escalation, "alert", side_effect=lambda *a, **k: {}))
            stack.enter_context(unittest.mock.patch.object(
                relay_machine, "current_band", lambda *_a, **_k: quota_policy.BAND_FREE))
            stack.enter_context(contextlib.redirect_stdout(io.StringIO()))
            stack.enter_context(contextlib.redirect_stderr(io.StringIO()))
            rc = planner._resume_tick(args)
        written = planner.parse_relay(self.plan.read_text(encoding="utf-8"))
        self.assertEqual(self.calls, [], "A-PRE 拒絕卻仍 spawn 了——預檢沒有真的擋在 spawn 之前")
        self.assertNotEqual(written["state"], "resumed",
                            "A-PRE 拒 spawn 被寫成 resumed ⇒「拒絕≠跑過」的紀律又破了一次")
        self.assertEqual(written["state"], "resume_failed")
        self.assertEqual(len(arm_calls), 1, "A-PRE 拒絕仍屬失敗態，須重掛哨兵（G4 判準1）")
        self.assertEqual(rc, 1)


@_HEADLESS_ON
class RelaySnapshotBeforeIsLoggedTest(unittest.TestCase):
    """R115 修復 F3（V-c3 半格）：spawn 前的 porcelain 快照此前只活在 `_run_resume()` round-label-ok
    的行程記憶體——`relay_spawned.files_changed_prev` 只留下差集的**數字**，事後沒有
    任何痕跡可以稽核那個數字是不是算對了（窗前到底髒成什麼樣子沒有留底）。
    """

    def setUp(self) -> None:
        self.tmp = _tmpdir(self, "relay-f3-")
        (self.tmp / "p.md").write_text("# 任務書", encoding="utf-8")
        self.transcript = self.tmp / "sid-f3.jsonl"
        self.transcript.write_text('{"type":"assistant"}\n', encoding="utf-8")

        class _Done:
            returncode, stdout, stderr = 0, "", ""

        real = planner.subprocess.run

        def _fake_run(argv, **kwargs):
            if isinstance(argv, list) and argv[:1] == ["git"]:
                return real(argv, **kwargs)
            return _Done()

        planner.subprocess.run = _fake_run
        self.addCleanup(setattr, planner.subprocess, "run", real)

    def test_the_before_snapshot_lands_in_the_resume_log(self) -> None:
        args = planner.build_parser().parse_args(["--probe-command", "claude"])
        state = {"plan_path": str(self.tmp / "p.md"), "session_id": "sid-f3",
                 "transcript": str(self.transcript)}
        log = self.tmp / "log.jsonl"
        planner._run_resume(args, state, log)
        events = [json.loads(line) for line in
                  log.read_text(encoding="utf-8").splitlines() if line.strip()]
        before = next((e for e in events if e["event"] == "relay_snapshot_before"), None)
        self.assertIsNotNone(before, "spawn 前快照沒有落 resume log ⇒ 差集數字事後不可稽核")
        self.assertIn("lines", before)
        self.assertIn("digest", before)
        # 本 repo 是一個真的 git 工作樹，快照量得到 ⇒ 兩鍵不得是「量不到」的 None。
        self.assertIsNotNone(before["lines"])
        self.assertIsNotNone(before["digest"])
        idx_before = events.index(before)
        idx_resumed = next(i for i, e in enumerate(events) if e["event"] == "resumed")
        self.assertLess(idx_before, idx_resumed, "前快照事件必須先於 resumed 事件落地")


@_HEADLESS_ON
class RunResumeOtherDriverTest(unittest.TestCase):
    """DEF-200-564／565：`_run_resume()`（不 mock）的兩道新閘——spawn 前最後一道（有人在開車 ⇒
    不 spawn、REFUSE、other_driver 為真）與 spawn 後的事實（≥2 條鏈頭 ⇒ other_driver、停棒）。"""

    def setUp(self) -> None:
        self.tmp = _tmpdir(self, "od-run-")
        self.enterContext(unittest.mock.patch.dict(  # FLK2：專屬空快取，理由同 F1 類
            os.environ, {quota_meter.CACHE_DIR_ENV: str(self.tmp / "qcache")}))
        (self.tmp / "p.md").write_text("# 任務書", encoding="utf-8")
        self.transcript, self.spawned, self.during_leg = self.tmp / "sid-od.jsonl", [], lambda: None
        real = planner.subprocess.run

        def _fake_run(argv, **kwargs):
            if isinstance(argv, list) and argv[:1] == ["git"]:
                return real(argv, **kwargs)
            self.spawned.append(argv)
            self.during_leg()  # leg 執行期間逐字稿裡發生的事
            return unittest.mock.MagicMock(returncode=0, stdout="", stderr="")

        self.enterContext(unittest.mock.patch.object(planner.subprocess, "run", _fake_run))

    @staticmethod
    def _rec(ago: float = 0.0, **extra: object) -> dict:
        stamp = (datetime.now(UTC) - timedelta(seconds=ago)).isoformat().replace("+00:00", "Z")
        return {"type": "assistant", "timestamp": stamp, **extra}

    def _write(self, *records: dict, mode: str = "w") -> None:
        with self.transcript.open(mode, encoding="utf-8", newline="\n") as handle:
            handle.write("".join(json.dumps(r) + "\n" for r in records))

    def _run(self, **extra: object) -> tuple:
        args = planner.build_parser().parse_args(["--probe-command", "claude"])
        state = {"plan_path": str(self.tmp / "p.md"), "session_id": "sid-od",
                 "transcript": str(self.transcript), **extra}
        self.spawned.clear()  # 每次呼叫一份新帳（subTest 之間不累積）
        log = self.tmp / "log.jsonl"
        log.unlink(missing_ok=True)
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            rc = planner._run_resume(args, state, log)
        lines = log.read_text(encoding="utf-8").splitlines() if log.exists() else []
        return rc, state, [json.loads(ln)["event"] for ln in lines]

    def test_a_live_driver_refuses_the_spawn_but_a_stale_or_limit_only_one_does_not(self) -> None:
        human, stale = {"type": "user", "origin": {"kind": "human"}}, qm.HALT_QUIESCE_SECONDS + 600
        for label, records, refused in (
                ("近期有人打字", [self._rec(30, **human)], True),
                ("靜止的人類記錄", [self._rec(stale, **human)], False),
                ("僅限額記錄", [self._rec(30, message={"model": guard.SYNTHETIC_MODEL})], False)):
            with self.subTest(label):
                self._write(*records)
                rc, state, events = self._run()
                self.assertEqual((rc, len(self.spawned), state["other_driver"]),
                                 (1, 0, True) if refused else (0, 1, False))
                self.assertEqual("resume_refused_other_driver" in events, refused, events)
                self.assertEqual(state["route_strategy"] == planner.STRATEGY_REFUSE, refused)

    def test_the_anchor_keeps_the_relays_own_previous_leg_from_being_another_driver(self) -> None:
        """修復棒二（QA P2-1／P3-1）：錨＝relay_prev_end ＞ 未處理撞線事件。前一棒自己的記錄、撞線前
        緊貼限額記錄的最後一則真回應不算別人；錨之後有人打字才拒，痕跡帶錨的來源。"""
        real = {"message": {"model": "claude-opus-5", "usage": {"input_tokens": 1}}}
        limit = {"model": guard.SYNTHETIC_MODEL, "content": [{"text": _REAL_SESSION_LIMIT}]}
        hit, human = {"message": limit}, {"type": "user", "origin": {"kind": "human"}}
        prev = {"relay_prev_end": self._rec(125)["timestamp"]}
        for label, records, extra, src, refused in (
                ("relay 第二棒", [self._rec(126, **real)], prev, "relay_prev_end", False),
                ("relay 第二棒＋prev_end 後有人打字",
                 [self._rec(126, **real), self._rec(60, **human)], prev, "relay_prev_end", True),
                ("首棒：撞線前 5 秒的最後真回應",
                 [self._rec(605, **real), self._rec(600, **hit)], {}, "limit_event", False),
                ("首棒＋撞線後有人打字", [self._rec(605, **real), self._rec(600, **hit),
                                         self._rec(60, **human)], {}, "limit_event", True),
                ("過期 prev_end 不遮較新撞線（QA 複審 R2：兩錨取較晚者）",
                 [self._rec(605, **real), self._rec(600, **hit)],
                 {"relay_prev_end": self._rec(3000)["timestamp"]}, "limit_event", False)):
            with self.subTest(label):
                self._write(*records)
                rc, state, _events = self._run(**extra)
                self.assertEqual((rc, len(self.spawned), state["other_driver"]),
                                 (1, 0, True) if refused else (0, 1, False))
                rows = (self.tmp / "log.jsonl").read_text(encoding="utf-8").splitlines()
                self.assertEqual([r["anchor"]["source"] for r in map(json.loads, rows)
                                  if r["event"] == "resume_refused_other_driver"],
                                 [src] if refused else [])

    def test_two_chains_after_the_spawn_set_the_other_driver_fact(self) -> None:
        """leg 期間互動視窗也在寫（兩鏈從 spawn 前分岔）⇒ 為真；單鏈為假；時間戳在 leg 當下產生。"""
        pre = self._rec(3600, uuid="pre", parentUuid=None)

        def chain(prefix: str, count: int) -> list[dict]:
            ids = ["pre"] + [f"{prefix}{i}" for i in range(1, count + 1)]
            return [self._rec(uuid=cur, parentUuid=par) for par, cur in zip(ids, ids[1:])]

        for label, make, want in (("單駕駛", lambda: chain("L", 3), False),
                                  ("雙駕駛", lambda: chain("L", 3) + chain("H", 2), True)):
            with self.subTest(label):
                self._write(pre)
                self.during_leg = lambda make=make: self._write(*make(), mode="a")
                rc, state, _events = self._run()
                self.assertEqual((rc, len(self.spawned), state["other_driver"]), (0, 1, want))


class ArmedPlanStepThreeTest(unittest.TestCase):
    """DEF-200-567：武裝時同 sid 的 handback 有「## 下一步指令」就填進任務書 §3（標來源）。"""

    def setUp(self) -> None:
        self.tmp = _tmpdir(self, "step3-")
        self.enterContext(unittest.mock.patch.dict(
            os.environ, {endurance_env.HANDBACK_DIR_ENV: str(self.tmp / "hb")}))
        self.transcript = _write_jsonl(self.tmp / "sid-s3.jsonl", [1000])
        self.hb = resume_route.handback_report("sid-s3")

    def _main(self, *flags: str) -> tuple[str, str]:  # 回 (任務書 §3, stdout)；排程註冊以替身代之
        plan, buf = self.tmp / "plan.md", io.StringIO()
        with unittest.mock.patch.object(planner, "_arm_sentinel", lambda a, t, p: 0), \
                contextlib.redirect_stdout(buf):
            self.assertEqual(planner.main(["--transcript", str(self.transcript), "--out", str(plan),
                                           *flags]), 0)
        text = plan.read_text(encoding="utf-8").split("## 3. 下一步的確切指令", 1)[1]
        return text.split("## 4. 禁止事項", 1)[0], buf.getvalue()

    def test_section_three_is_filled_only_when_arming_with_a_non_empty_next_step(self) -> None:
        head = "## 做了什麼\n測試\n\n## 驗了什麼\nrc=0\n\n## 卡在哪\n無\n\n## 下一步指令（視窗）\n"
        steps = "1. 先重驗 DEF-200-564\n2. 再跑 root unittests"
        for label, nxt, arm in (("填入", steps, True), ("沒有 handback", None, True),
                                ("下一步節為空", "", True), ("不武裝（人填的欄位）", steps, False)):
            with self.subTest(label):
                self.hb.unlink(missing_ok=True)
                if nxt is not None:
                    self.hb.parent.mkdir(parents=True, exist_ok=True)
                    self.hb.write_text(f"{head}{nxt}\n", encoding="utf-8", newline="\n")
                sec, out = self._main(*(["--arm-sentinel"] if arm else []))
                filled = arm and bool(nxt)
                self.assertEqual("TODO: 重啟後要跑的第一組指令" in sec, not filled, sec)
                self.assertEqual("§3 仍是 TODO" in out, arm and not filled, out)
                for want in (("先重驗 DEF-200-564", "再跑 root unittests", str(self.hb), "mtime ",
                              "claude -r sid-s3") if filled else ()):
                    self.assertIn(want, sec)

    def test_the_resume_prompt_points_a_todo_section_three_at_the_handback_and_memory(self) -> None:
        """只加一句指引、不含指令內容；兩條路共用同一常數（2026-09-07：不注入 Workflow 續跑）。"""
        plan = self.tmp / "plan.md"
        plan.write_text("# 任務書", encoding="utf-8")
        self.assertIn("任務書 §3 為 TODO 時，先讀 handback 與記憶檔〈可重啟點〉再行動",
                      planner._RESUME_RULES)
        for cap, strategy in ((None, planner.STRATEGY_RESUME), (1, planner.STRATEGY_FRESH)):
            route = planner.choose_resume_route("claude", "sid-s3", self.transcript, str(plan),
                                                max_bytes=cap)
            argv = " ".join(route["argv"])
            self.assertEqual(route["strategy"], strategy)
            self.assertTrue(planner._RESUME_RULES in argv and "Workflow(" not in argv, argv)


@_HEADLESS_ON
class Flk2HermeticResumeRouteTest(unittest.TestCase):
    """FLK2（DEF-200-654）回歸鎖：受測碼＝`tools/session_resume_planner.py::choose_resume_route`
    的 FRESH 支線（`tools/lib/sessionctl/handoff.py::ensure_mechanical`）與兩支 `_run_resume`
    類別的選路輸入。立案：整檔直跑時 `ArmedPlanStepThreeTest` 經 FRESH 支線用真憑證打額度端點、
    把開發機真週軸 81% 寫進模組共用快取，後面兩類在 180 秒內讀到它改道 FRESH，多出一次真
    `Get-ScheduledTask` ⇒ spawn 計數 1≠0、判準④ files_changed 被提前寫髒。"""

    def setUp(self) -> None:
        self.tmp = _tmpdir(self, "flk2-")
        self.enterContext(unittest.mock.patch.dict(os.environ, {
            quota_meter.CACHE_DIR_ENV: str(self.tmp / "ambient"),
            endurance_env.HANDOFF_DIR_ENV: str(self.tmp / "handoff")}))
        (self.tmp / "ambient").mkdir()
        self.enterContext(unittest.mock.patch.object(  # 名額可搶：未圍住時必走補量
            qg, "refresh_stamp_path", lambda: self.tmp / "refresh.stamp"))
        self.endpoint: list = []
        self.enterContext(unittest.mock.patch.object(
            quota_meter, "measure_detail",
            lambda *a, **k: self.endpoint.append(a) or (None, "flk2-spy")))
        self.foreign: list = []
        real = subprocess.run

        def _spy(argv, **kwargs):
            if isinstance(argv, list) and argv[:1] == ["git"]:
                return real(argv, **kwargs)
            self.foreign.append(argv[:1] if isinstance(argv, list) else argv)
            return unittest.mock.MagicMock(returncode=0, stdout="", stderr="")

        self.enterContext(unittest.mock.patch.object(subprocess, "run", _spy))

    def _bare(self) -> None:
        """拔掉模組圍籬，收尾還原成**進來前**的值（不無條件補釘，免得遮住圍籬本身沒釘上）。"""
        self.addCleanup(setattr, HANDOFF, "ensure_mechanical", HANDOFF.ensure_mechanical)
        _unpin_handoff_hermetic()

    def _fresh(self, sid: str) -> dict:
        plan = self.tmp / "plan.md"
        plan.write_text("# 任務書", encoding="utf-8")
        transcript = _write_jsonl(self.tmp / f"{sid}.jsonl", [1000])
        return planner.choose_resume_route("claude", sid, transcript, str(plan), max_bytes=1)

    def test_the_fresh_branch_touches_neither_the_endpoint_nor_the_scheduler(self) -> None:
        route = self._fresh("sid-flk2-pinned")
        self.assertEqual(route["strategy"], planner.STRATEGY_FRESH)
        self.assertIn("按交接包繼續：讀 ", " ".join(route["argv"]), "交接包仍須照真函式產生")
        self.assertEqual((self.endpoint, self.foreign), ([], []),
                         "模組圍籬沒罩住 FRESH 支線：交接包機械層打了額度端點或起了非 git 行程")

    def test_red_without_the_pin_the_same_call_reaches_both(self) -> None:
        """注入組：拔掉模組圍籬，同一呼叫必打端點（全平台）且在 Windows 起排程查詢。"""
        self._bare()
        self.assertEqual(self._fresh("sid-flk2-bare")["strategy"], planner.STRATEGY_FRESH)
        self.assertGreaterEqual(len(self.endpoint), 1, "判準失去鑑別力：未圍住也沒打端點")
        if sys.platform == "win32":
            self.assertIn(["powershell.exe"], self.foreign)

    def test_the_two_resume_classes_ignore_an_ambient_converge_band_cache(self) -> None:
        """模組共用快取被種上週軸 95%（新鮮）時，兩類照樣綠：它們的選路輸入是自己宣告的。
        刻意拔掉模組圍籬，只驗類別層那一道（兩道各自有鑑別力，不靠彼此兜底）。"""
        self._bare()
        _quota_cache(self.tmp / "ambient", 95.0, "weekly_all", 5 * 86400.0)
        self.assertTrue(resume_route.weekly_why(), "前置失效：種下的快取沒有讓週軸命中")
        live = "test_a_live_driver_refuses_the_spawn_but_a_stale_or_limit_only_one_does_not"
        relay = "test_state_handback_path_is_populated_and_relay_next_is_reached"
        for case in (RunResumeOtherDriverTest(live),
                     RunResumeWritesHandbackPathIntoStateTest(relay)):
            with self.subTest(case.id()):
                result = unittest.TestResult()
                case.run(result)
                self.assertEqual(
                    (result.testsRun, len(result.failures), len(result.errors)), (1, 0, 0),
                    "".join(text for _case, text in result.failures + result.errors)[-1500:])


class PrintModeBgCeilingTest(unittest.TestCase):
    """DEF-200-575：無人窗口是 `claude -p`——harness 在主 agent 收尾回合後只等背景任務 10 分鐘
    就全部停掉（2026-10-31 11:32 真機 stderr，sid e4142f11：兩支 QA 鏡第 23 分鐘被殺、relay
    判 no_progress、五小時窗燒約 20pp 零落地）。五條鎖：spawn 環境注入上限、硬牆嚴格大於上限
    （延後 bootout 上界又大於硬牆）、planner 的 timeout 與 env 走同一份常數、stderr 標記判得
    出來、prompt 把預算講給醒來的主 agent、叫人理由點名成因。"""

    _REAL_STDERR = ('Background tasks still running 10m after the last turn (subagent "P0 帳本改 '
                    'DB SCG-4 QA 鏡", subagent "備份階一 SCG-4 二審 QA 鏡", shell "$r=…"); '
                    "stopping them. Set CLAUDE_CODE_PRINT_BG_WAIT_CEILING_MS=0 to wait "
                    "indefinitely.\n")

    def test_the_spawn_env_carries_the_ceiling_in_milliseconds_on_top_of_the_role_env(self) -> None:
        env = resume_route.spawn_env()
        self.assertEqual(env.get(unattended_authz.HARNESS_BG_WAIT_ENV),
                         str(unattended_authz.RESUME_BG_WAIT_CEILING_SECONDS * 1000))
        for key, value in resume_route.role_env().items():
            self.assertEqual(env.get(key), value, "spawn_env 吞掉了 role_env 的鍵")

    def test_the_ceiling_fits_a_qa_mirror_and_the_hard_wall_strictly_outlives_it(self) -> None:
        """方向鎖：上限 ≥ 3 小時（任務書給 QA 鏡 120～150 分鐘＋主 agent 前後各 15 分鐘）、
        ≤ 5 小時（一個額度窗；更長的等待由額度守衛管）；硬牆嚴格大於上限；macOS 延後 bootout
        的上界又嚴格大於硬牆（三者同源，`DEFER_WAIT_CAP_SECONDS` 不再是第二個數字）。"""
        ceiling = unattended_authz.RESUME_BG_WAIT_CEILING_SECONDS
        wall = unattended_authz.RESUME_HARD_WALL_SECONDS
        self.assertGreaterEqual(ceiling, 3 * 3600)
        self.assertLessEqual(ceiling, 5 * 3600)
        self.assertGreater(wall, ceiling)
        self.assertGreater(sb.DEFER_WAIT_CAP_SECONDS, wall)

    def test_run_resume_spawns_with_the_shared_wall_and_env_not_a_literal(self) -> None:
        """planner 的 `subprocess.run` 站點：`timeout=` 取同源常數（不是字面 3600）、`env` 走
        `spawn_env()`（不是只帶 role_env）——走 AST，字串比對對格式重排敏感。"""
        tree = ast.parse(_PLANNER.read_text(encoding="utf-8"))
        fn = next(n for n in ast.walk(tree)
                  if isinstance(n, ast.FunctionDef) and n.name == "_run_resume")
        runs = [c for c in ast.walk(fn)
                if isinstance(c, ast.Call) and getattr(c.func, "attr", None) == "run"]
        kws = {kw.arg: kw.value for c in runs for kw in c.keywords}
        self.assertEqual(getattr(kws.get("timeout"), "attr", None), "RESUME_HARD_WALL_SECONDS",
                         f"timeout 不是同源常數：{ast.dump(kws.get('timeout'))}")
        self.assertIn("spawn_env", ast.dump(kws["env"]), "spawn 環境沒走 spawn_env()")
        self.assertNotIn("role_env", ast.dump(kws["env"]), "spawn 環境退回只帶 role_env")

    def test_the_real_stderr_is_recognised_and_silence_is_not(self) -> None:
        self.assertTrue(resume_route.harness_bg_kill(self._REAL_STDERR))
        self.assertFalse(resume_route.harness_bg_kill(""))
        self.assertFalse(resume_route.harness_bg_kill(None))

    def test_the_resume_prompt_tells_the_main_agent_its_background_budget(self) -> None:
        """醒來的主 agent 只讀 prompt 與任務書；它不知道 print 模式會殺扇出 ⇒ 預算要講給它聽。"""
        minutes = unattended_authz.RESUME_BG_WAIT_CEILING_SECONDS // 60
        self.assertIn(f"{minutes} 分鐘", planner._RESUME_RULES)
        self.assertIn("背景任務", planner._RESUME_RULES)

    def test_the_stop_reason_names_the_harness_kill_only_when_the_state_says_so(self) -> None:
        plain = relay_machine.stop_reason(relay_machine.STATE_NO_PROGRESS_STOP, {})
        killed = relay_machine.stop_reason(relay_machine.STATE_NO_PROGRESS_STOP,
                                           {"harness_bg_kill": True})
        self.assertNotIn(unattended_authz.HARNESS_BG_KILL_MARK, plain)
        self.assertTrue(killed.startswith(plain))
        self.assertIn(unattended_authz.HARNESS_BG_KILL_MARK, killed)


@_HEADLESS_ON
class RelayCountsResetOnResetAtChangeTest(unittest.TestCase):
    """WHY 全文搬至 CrossPlatform_Guard_Line_History.md〈R115 round-label-ok
    cbg RelayCountsResetOnResetAtChangeTest WHY〉節。"""

    def test_pure_function_zeros_the_counts_when_reset_at_changes(self) -> None:
        state = {"reset_at": "2026-08-07T09:00:00", "relay_seq": 3,
                 "relay_no_progress_streak": 2}
        relay_machine.apply_reset_at(state, "2026-08-08T09:00:00")
        self.assertEqual(state["relay_seq"], 0, "reset_at 變更卻沒有歸零 relay_seq")
        self.assertEqual(state["relay_no_progress_streak"], 0,
                         "reset_at 變更卻沒有歸零 relay_no_progress_streak")
        self.assertEqual(state["reset_at"], "2026-08-08T09:00:00")

    def test_pure_function_preserves_the_counts_when_reset_at_is_unchanged(self) -> None:
        state = {"reset_at": "2026-08-07T09:00:00", "relay_seq": 3,
                 "relay_no_progress_streak": 2}
        relay_machine.apply_reset_at(state, "2026-08-07T09:00:00")
        self.assertEqual(state["relay_seq"], 3, "reset_at 沒變卻歸零了 relay_seq"
                         "——同一撞線事件的重複巡邏／transient 退避不該清空既有接力計數")
        self.assertEqual(state["relay_no_progress_streak"], 2)

    def test_base_state_skeleton_carries_no_relay_counters(self) -> None:
        """鎖：`_base_state` 骨架不得含 relay 計數鍵——停止次態靠 `_arm_sentinel` →
        `_base_state` 重建狀態塊隱式歸零（見 `relay_machine` 檔頭 WHY），未來若有人替
        這兩個鍵加了預設值，會在不知不覺間破壞這個隱式歸零。
        """
        tmp = _tmpdir(self, "relay-basestate-")
        try:
            plan = tmp / "plan.md"
            args = planner.build_parser().parse_args([])
            skeleton = planner._base_state("sid-base", plan, args, "sentinel", "T-base")
            self.assertNotIn("relay_seq", skeleton,
                             "_base_state 骨架混進了 relay_seq ⇒ 停止次態重建時不再隱式歸零")
            self.assertNotIn("relay_no_progress_streak", skeleton)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_the_resume_tick_rearm_branch_actually_wires_the_reset_boundary(self) -> None:
        """接線鎖：只驗純函式不夠——若 `_resume_tick` 忘了呼叫 `apply_reset_at`（例如
        改回直接 `state["reset_at"] = ...`），這支測試才會紅；純函式測試因為根本沒被
        呼叫到而察覺不了漏接線。"""
        tmp = _tmpdir(self, "relay-f4-wire-")
        plan = tmp / "plan.md"
        state = {**RelayStateTest.GOOD, "plan_path": str(plan), "session_id": "sid-f4",
                 "allow_resume": True, "task_name": "T-f4", "relay_seq": 3,
                 "relay_no_progress_streak": 2, "log_path": str(tmp / "log.jsonl")}
        plan.write_text("# 任務書\n\n" + planner.render_relay(state),
                        encoding="utf-8", newline="\n")
        args = planner.build_parser().parse_args(
            ["--resume-tick", "--plan", str(plan), "--task-name", "T-f4"])
        fresh_reset = datetime.now().astimezone() + timedelta(hours=5)
        with contextlib.ExitStack() as stack:
            stack.enter_context(unittest.mock.patch.object(
                planner, "probe_quota", lambda *_a, **_k: {
                    "open": False, "kind": guard.LIMIT_SESSION, "rc": 1, "text": "hit"}))
            stack.enter_context(unittest.mock.patch.object(
                planner, "tick_plan", lambda *_a, **_k: {
                    "action": "rearm", "state": "waiting", "at": fresh_reset,
                    "reason": "測試合成：新觀測 reset"}))
            stack.enter_context(unittest.mock.patch.object(
                planner, "register_endurance",
                lambda st, at, tick: (0, "已回讀（測試）")))
            stack.enter_context(contextlib.redirect_stdout(io.StringIO()))
            stack.enter_context(contextlib.redirect_stderr(io.StringIO()))
            planner._resume_tick(args)
        written = planner.parse_relay(plan.read_text(encoding="utf-8"))
        self.assertEqual(written.get("relay_seq"), 0,
                         "rearm 分支換了新 reset_at 卻沒有透過 apply_reset_at 歸零 relay_seq"
                         "——新視窗沿用了上一個視窗的接力計數")
        self.assertEqual(written.get("relay_no_progress_streak"), 0)
        self.assertNotEqual(written.get("reset_at"), "2026-08-07T09:00:00",
                           "reset_at 沒有被換成新觀測值")

    def test_the_sentinel_tick_arm_reset_branch_also_wires_the_reset_boundary(self) -> None:
        """接線鎖（第二站點）：`_sentinel_tick` 的 arm_reset 分支與 `_resume_tick` 的
        rearm 分支各自就地改寫 `reset_at`，是兩個各自獨立的接線站點——修一邊不蘊含
        另一邊也修好，必須各自有測試。"""
        tmp = _tmpdir(self, "relay-f4-wire2-")
        plan = tmp / "plan.md"
        live = tmp / "sid-f4b.jsonl"
        live.write_text('{"type":"assistant"}\n', encoding="utf-8")
        state = {**RelayStateTest.GOOD, "plan_path": str(plan), "session_id": "sid-f4b",
                 "task_name": "T-f4b", "kind": "sentinel", "relay_seq": 5,
                 "relay_no_progress_streak": 4, "transcript": str(live),
                 "log_path": str(tmp / "log.jsonl")}
        plan.write_text("# 任務書\n\n" + planner.render_relay(state),
                        encoding="utf-8", newline="\n")
        args = planner.build_parser().parse_args(
            ["--sentinel-tick", "--plan", str(plan), "--task-name", "T-f4b"])
        fresh_reset = datetime.now().astimezone() + timedelta(hours=5)
        with contextlib.ExitStack() as stack:
            stack.enter_context(unittest.mock.patch.object(
                planner, "sentinel_decide", lambda *_a, **_k: {
                    "action": "arm_reset",
                    "at": fresh_reset + timedelta(seconds=planner.RESET_SKEW_SECONDS),
                    "reset_at": fresh_reset, "reset_source": "transcript-verbatim",
                    "reason": "測試合成：新觀測 reset"}))
            stack.enter_context(unittest.mock.patch.object(
                planner, "register_endurance",
                lambda st, at, tick: (0, "已回讀（測試）")))
            # §5 步 2（DEF-200-239 mac 孿生）：`_sentinel_tick`→`patrol_housekeeping`→
            # `_heal_armed_drift` 的**第二接縫**直呼 `select().arm`（不經上面 patch 的
            # `register_endurance`）⇒ 沒有這行注入就會在真 launchd 種 `T-f4b`（每次全套一次）。
            stack.enter_context(unittest.mock.patch.object(
                sb, "select", return_value=_StatefulFakeSchedulerBackend()))
            stack.enter_context(contextlib.redirect_stdout(io.StringIO()))
            stack.enter_context(contextlib.redirect_stderr(io.StringIO()))
            planner._sentinel_tick(args)
        written = planner.parse_relay(plan.read_text(encoding="utf-8"))
        self.assertEqual(written.get("relay_seq"), 0,
                         "arm_reset 分支換了新 reset_at 卻沒有透過 apply_reset_at 歸零 relay_seq")
        self.assertEqual(written.get("relay_no_progress_streak"), 0)
        self.assertNotEqual(written.get("reset_at"), "2026-08-07T09:00:00")


# ────────────────── R80：無 console 父行程下的 spawn（類級機械物，不是逐站點補丁）
# 集合語意＝「這支檔可能在無 console 的父行程下被執行」（hooks 由 CC 起、planner 由
# schtasks 以 pythonw 起）；`_CONSOLE_FREE_FLOOR` 是只准升的覆蓋率棘輪。為何類級而非
# 逐站補丁、集合語意全文與 MIN_TESTS 腐化判例＝Resume 證據檔 §L-4.2（R95 搬出，一字未刪）。
_SPAWN_FUNCS = frozenset({"run", "Popen", "call", "check_call", "check_output"})

#: 掃描面檔數下限（R82／HELM-02 立案原文＝Resume 證據檔 §L-3.6）。
#: 現值＝本輪實測，只准上修（射程靜默縮小是本 repo 記載過的失效方式）。
#: 史料搬至 CrossPlatform_R189_SessionGate_Family_Lock_Audit_Evidence.md〈九-F〉§37。
_CONSOLE_FREE_FLOOR = 30

#: 🔴 合法例外的名字與上限：行尾 `# no-window-ok: <非空理由>`；理由留空無效；上限只准
#: 調小（今天實測用掉 0 個）。判例與用法全文＝Resume 證據檔 §L-4.6。
_NO_WINDOW_EXEMPTION_CAP = 2
_NO_WINDOW_EXEMPT_RE = re.compile(r"#\s*no-window-ok:\s*(\S.*)$")


def _spawn_calls(tree: ast.AST) -> list[ast.Call]:
    """`subprocess.<run|Popen|…>(...)` 的呼叫節點。"""
    found = []
    for node in ast.walk(tree):
        func = getattr(node, "func", None)
        if (isinstance(node, ast.Call) and isinstance(func, ast.Attribute)
                and func.attr in _SPAWN_FUNCS
                and isinstance(func.value, ast.Name) and func.value.id == "subprocess"):
            found.append(node)
    return found


def _creationflags_text(call: ast.Call) -> str | None:
    """該呼叫的 `creationflags=` 原始表達式（沒帶回 `None`）。"""
    for keyword in call.keywords:
        if keyword.arg == "creationflags":
            return ast.unparse(keyword.value)
    return None


def _exemption_of(lines: list[str], call: ast.Call) -> str | None:
    """該 spawn 呼叫有沒有掛具名豁免；回理由字串（沒有／理由空白皆回 `None`）。

    掃的是**呼叫的整個行範圍**而不是只有第一行：`subprocess.run(` 常被斷成多行，
    只認第一行會逼人把標記擠到一個難讀的位置，而難用的逃生口會被繞過（改成整段
    不呼叫 subprocess 之類），那比留一個看得見的標記更糟。
    """
    for idx in range(call.lineno - 1, min(call.end_lineno or call.lineno, len(lines))):
        found = _NO_WINDOW_EXEMPT_RE.search(lines[idx])
        if found:
            return found.group(1).strip()
    return None


def no_window_exemptions(sources: dict[str, str]) -> list[str]:
    """所有已使用的具名豁免（`檔:行 理由`）。上限判準的分子——它必須是**量出來的**。"""
    used: list[str] = []
    for name, src in sorted(sources.items()):
        try:
            tree = ast.parse(src)
        except SyntaxError:
            continue
        lines = src.splitlines()
        used += [f"{name}:{call.lineno} {why}" for call in _spawn_calls(tree)
                 if (why := _exemption_of(lines, call))]
    return used


def no_window_problems(sources: dict[str, str]) -> list[str]:
    """宣告集合內每一個 spawn 站點都必須顯式帶 no-window 旗標。純函式（紅綠可注入）。

    判準刻意只認**字面出現 `NO_WINDOW`**（涵蓋 `guard.NO_WINDOW` 與
    `getattr(subprocess, "CREATE_NO_WINDOW", 0)` 兩種寫法），不去解析數值：
    數值解析要跟著 Windows 常數表跑，而這裡要問的只是「作者有沒有顯式表態」。
    解析失敗一律計為違規——掃不到的檔靜默放行，正是本 repo 通篇在防的 fail-open。
    """
    problems: list[str] = []
    for name, src in sorted(sources.items()):
        try:
            tree = ast.parse(src)
        except SyntaxError as exc:
            problems.append(f"{name}：AST 解析失敗（{exc}）——掃不到的檔不得靜默放行")
            continue
        lines = src.splitlines()
        for call in _spawn_calls(tree):
            if _exemption_of(lines, call):
                continue  # 具名豁免（有上限，見 `_NO_WINDOW_EXEMPTION_CAP`）
            text = _creationflags_text(call)
            where = f"{name}:{call.lineno}"
            if text is None:
                problems.append(
                    f"{where}：subprocess spawn 沒有 `creationflags=`。本檔可能在無 console"
                    " 的父行程下執行 ⇒ console 子行程會替使用者開一個視窗。"
                    "修法：`creationflags=guard.NO_WINDOW`（受零相依契約的 hook 寫"
                    ' `getattr(subprocess, "CREATE_NO_WINDOW", 0)`）')
            elif "NO_WINDOW" not in text:
                problems.append(
                    f"{where}：`creationflags={text}` 不含任何 no-window 旗標")
    return problems


def detached_conflict_problems(sources: dict[str, str]) -> list[str]:
    """全庫規則：`DETACHED_PROCESS` 不得與 `CREATE_NO_WINDOW` 同時出現在一個 creationflags
    ——真正成立的理由是**載具效應**（uv 建的 venv `python.exe` 是 trampoline，不轉傳
    creationflags），不是旗標語意互斥（真直譯器那一列 `DET|CNW` 是 0）。詳細矩陣與
    R80 訂正見下方紅燈訊息本身（已含完整解釋）與證據檔 §I-15。
    """
    problems: list[str] = []
    for name, src in sorted(sources.items()):
        if "DETACHED_PROCESS" not in src:
            continue
        try:
            tree = ast.parse(src)
        except SyntaxError:
            continue
        for call in _spawn_calls(tree):
            text = _creationflags_text(call) or ""
            if "DETACHED_PROCESS" in text and "CREATE_NO_WINDOW" in text:
                problems.append(
                    f"{name}:{call.lineno}：`creationflags={text}` 同時帶 DETACHED_PROCESS"
                    " 與 CREATE_NO_WINDOW——在**本 repo 的載具上**實測會彈視窗（uv 建的"
                    " venv `python.exe` 是 trampoline，不轉傳 creationflags；這是載具效應，"
                    "不是旗標語意——真直譯器那一列 `DET|CNW` 是 0）。`CNW` 與 `NEWGRP|CNW`"
                    " 是唯二四載具全 0 的組合，要脫離父行程請改用 CREATE_NEW_PROCESS_GROUP")
    return problems


def _spec_from_file_location_calls(tree: ast.AST) -> list[ast.Call]:
    """`importlib.util.spec_from_file_location(...)` 的呼叫節點（含 `from importlib.util
    import spec_from_file_location` 之後的裸名呼叫）。"""
    found = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        if isinstance(func, ast.Attribute) and func.attr == "spec_from_file_location":
            found.append(node)
        elif isinstance(func, ast.Name) and func.id == "spec_from_file_location":
            found.append(node)
    return found


def _enclosing_function_of_call(tree: ast.AST, call: ast.Call) -> ast.AST:
    """含這個呼叫節點的最內層 `FunctionDef`／`AsyncFunctionDef`；找不到就回整棵樹
    （模組層級呼叫）。

    🔴 刻意不叫 `_enclosing_function`：本檔別處（約 L11066）已有一個同名但簽章不同
    （`(src, lineno) -> str`）的函式——模組層級重名會讓後定義的覆蓋前一個，兩邊各自
    的呼叫端會在執行期才炸型別錯誤（本函式命名前實測踩過）。
    """
    best = tree
    for node in ast.walk(tree):
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        if any(child is call for child in ast.walk(node)):
            best = node  # 允許巢狀函式覆寫成更內層的那一個
    return best


def spec_from_file_location_problems(sources: dict[str, str]) -> list[str]:
    """R84／console_qa 事故輪新規則：`spec_from_file_location` 動態載入的目標檔必須
    能在**本掃描面**裡找到同名檔——不然下一個動態載入（像本輪的 `sdd_latest.py` →
    `sdd_version.py`）又會對 `no_window_problems()` 隱形（靜態 import 掃描看不到這條邊）。

    判準刻意保守（不做完整符號執行）：在呼叫所在的最內層函式本體裡找**所有** `.py`
    結尾的字串常量，只要有一個的檔名（basename）與掃描面裡任何一個 key 的檔名相同，
    就算「有登記」。找不到任何 `.py` 字面、或找到但沒有一個命中掃描面，都算違規——
    「看不出動態載入目標是什麼」與「查得到但沒登記」同樣危險，都不得靜默放行。
    """
    registered_names = {Path(name).name for name in sources}
    problems: list[str] = []
    for name, src in sorted(sources.items()):
        if "spec_from_file_location" not in src:
            continue
        try:
            tree = ast.parse(src)
        except SyntaxError as exc:
            problems.append(f"{name}：AST 解析失敗（{exc}）——掃不到的檔不得靜默放行")
            continue
        for call in _spec_from_file_location_calls(tree):
            scope = _enclosing_function_of_call(tree, call)
            py_literals = {
                node.value for node in ast.walk(scope)
                if isinstance(node, ast.Constant) and isinstance(node.value, str)
                and node.value.endswith(".py")
            }
            hit_names = {Path(lit).name for lit in py_literals} & registered_names
            if not hit_names:
                where = f"{name}:{call.lineno}"
                problems.append(
                    f"{where}：`spec_from_file_location` 動態載入，但所在函式裡找不到"
                    f"任何已登記進掃描面的 `.py` 檔名（看到的字面：{sorted(py_literals) or '無'}）"
                    "——這條動態載入的邊對 `no_window_problems()` 隱形，目標檔若缺"
                    "`creationflags` 不會被抓到")
    return problems


class ConsoleFreeSpawnTest(unittest.TestCase):
    """宣告集合內每一個 spawn 都帶 no-window 旗標 ＋ 全庫禁 `DETACHED|CNW`。"""

    @staticmethod
    def _sources() -> dict[str, str]:
        """掃描面＝所有**可能被無 console 的父行程叫到**的檔。

        R82／HELM-02 把 `tools/lib/` 那一半由手寫清單換成 glob（清單的分母由記憶決定）；
        射程限定 `quota_*`／`sentinel_*` 兩族（全拉進來＝要逐一辯護的假紅）。
        立案全文（quota_meter 隱形站點）＝Resume 證據檔 §L-4.20。
        """
        # 具名納入的掃描站點：不叫 quota_*/sentinel_*（glob 罩不到）的 `schedule_backend.py`、動態
        # 載入目標（`sdd_version.py`／`sdd_latest.py`／`git_paths.py`／`platform_utils.py`／
        # `_stdio_utf8.py`）與 `tools/probe/` 具名四支（刻意不 glob 整個目錄，避免要逐一辯護的假
        # 紅）；逐項理由與事故沿革（R84／C3-A、console_qa 事故、DEF-200-418）搬至
        # Guard_Line_History_2.md〈R186 淨減法搬遷〉§12。  round-label-ok
        paths = {
            "tools/session_resume_planner.py": _PLANNER,
            "tools/lib/schedule_backend.py": _REPO_ROOT / "tools" / "lib" / "schedule_backend.py",
            "AISDLC_SDD/scripts/sdd_version.py":
                _REPO_ROOT / "AISDLC_SDD" / "scripts" / "sdd_version.py",
            "tools/lib/sdd_latest.py": _REPO_ROOT / "tools" / "lib" / "sdd_latest.py",
            "tools/lib/git_paths.py": _REPO_ROOT / "tools" / "lib" / "git_paths.py",
            "tools/lib/platform_utils.py": _REPO_ROOT / "tools" / "lib" / "platform_utils.py",
            "tools/_stdio_utf8.py": _REPO_ROOT / "tools" / "_stdio_utf8.py",
            "tools/probe/console_spawn_watch.py":
                _REPO_ROOT / "tools" / "probe" / "console_spawn_watch.py",
            "tools/probe/shell_command_corpus.py":
                _REPO_ROOT / "tools" / "probe" / "shell_command_corpus.py",
            "tools/probe/xplat_hazard_census.py":
                _REPO_ROOT / "tools" / "probe" / "xplat_hazard_census.py",
            "tools/probe/xplat_injection_matrix.py":
                _REPO_ROOT / "tools" / "probe" / "xplat_injection_matrix.py",
        }
        lib = _REPO_ROOT / "tools" / "lib"
        for pattern in ("quota_*.py", "sentinel_*.py"):
            for mod in sorted(lib.glob(pattern)):
                paths[f"tools/lib/{mod.name}"] = mod
        for hook in sorted((_REPO_ROOT / ".claude" / "hooks").glob("*.py")):
            paths[f".claude/hooks/{hook.name}"] = hook
        return {rel: path.read_text(encoding="utf-8") for rel, path in paths.items()}

    @staticmethod
    def _live_python_sources() -> dict[str, str]:
        """全庫規則的掃描面：活的 Python 樹（不含凍結版、快取、venv）。

        以**文字預篩**（`DETACHED_PROCESS` 不在檔內就跳過）換掉全樹 AST——那條規則要抓的
        東西必然帶這個字面，預篩不會漏，而全樹 parse 會讓這支鎖慢到有人想關掉它。
        """
        skip = {"__pycache__", ".venv", "venv", "node_modules", ".git",
                ".pytest_cache", ".ruff_cache", ".mypy_cache"}
        out: dict[str, str] = {}
        for tree in ("tools", ".claude", "AutoClaude/autoclaude", "AutoClaude/tools"):
            base = _REPO_ROOT / tree
            if not base.is_dir():
                continue
            for path in base.rglob("*.py"):
                if skip & set(path.relative_to(base).parts):
                    continue
                try:
                    text = path.read_text(encoding="utf-8", errors="replace")
                except OSError:
                    continue
                if "DETACHED_PROCESS" in text:
                    out[path.relative_to(_REPO_ROOT).as_posix()] = text
        return out

    def test_the_scan_surface_has_not_silently_shrunk(self) -> None:
        """分母棘輪。新增一支 hook 而沒進掃描面 ⇒ 它的 spawn 站點對本鎖隱形。"""
        sources = self._sources()
        self.assertGreaterEqual(
            len(sources), _CONSOLE_FREE_FLOOR,
            f"掃描面只有 {len(sources)} 支 < 下限 {_CONSOLE_FREE_FLOOR}（射程疑似縮小）："
            f"{sorted(sources)}")
        self.assertIn("tools/session_resume_planner.py", sources)
        self.assertIn(".claude/hooks/context_budget_guard.py", sources)
        # 🔴 R82／HELM-02：這一支是本輪實測漏掉的那一個。具名斷言而不是只靠 glob——
        # 有人把 glob 改窄時，「射程縮小」必須指名道姓地紅，而不是只讓總數少一。
        self.assertIn("tools/lib/quota_meter.py", sources)
        # 動態載入目標與其鄰居三支：具名斷言，理由同上——不靠 glob 記得，靠這裡指名道姓。
        self.assertIn("AISDLC_SDD/scripts/sdd_version.py", sources)
        self.assertIn("tools/lib/sdd_latest.py", sources)
        self.assertIn("tools/lib/git_paths.py", sources)
        # 🔴 DEF-200-418：`tools/probe/` 具名站點——射程不可靜默縮回而漏掉 `console_spawn_watch.py`。
        self.assertIn("tools/probe/console_spawn_watch.py", sources)
        self.assertIn("tools/probe/shell_command_corpus.py", sources)
        self.assertIn("tools/probe/xplat_hazard_census.py", sources)
        self.assertIn("tools/probe/xplat_injection_matrix.py", sources)

    def test_the_escape_hatch_budget_is_not_blown(self) -> None:
        """具名豁免有上限。沒有上限的逃生口會變成預設關法（本 repo 判例）。"""
        used = no_window_exemptions(self._sources())
        self.assertLessEqual(
            len(used), _NO_WINDOW_EXEMPTION_CAP,
            f"具名豁免用掉 {len(used)} 個 > 上限 {_NO_WINDOW_EXEMPTION_CAP}：{used}")

    def test_an_exemption_needs_an_actual_reason(self) -> None:
        """注入自證⑤：豁免標記**理由留空無效**（「有標記」≠「有理由」）。"""
        bare = "import subprocess\nsubprocess.run(['a'])  # no-window-ok:\n"
        self.assertTrue(no_window_problems({"x.py": bare}))
        good = "import subprocess\nsubprocess.run(['a'])  # no-window-ok: 要給人看的 TUI\n"
        self.assertEqual(no_window_problems({"x.py": good}), [])
        self.assertEqual(len(no_window_exemptions({"x.py": good})), 1)

    def test_the_duplicated_no_window_expression_still_equals_the_ssot(self) -> None:
        """`NO_WINDOW` 被複製了兩份（import 會成環，見各檔註解）⇒ 相等鎖守著不漂開。
        史料搬至 CrossPlatform_R189_SessionGate_Family_Lock_Audit_Evidence.md〈九-F〉§38。"""
        sys.path.insert(0, str(_REPO_ROOT / "tools" / "probe"))
        import console_spawn_watch  # noqa: PLC0415 — probe 不在 import 面，隨用隨載
        # 🔴 R84／C3-P2 新增第三份：`schedule_backend`（哨兵路徑上僅存的兩個裸 spawn，
        # 見該檔常數上方）。它同樣不得 import guard——依賴方向是 tools → .claude/hooks，
        # 而本檔正是被 hook 那一側 import 的一方，反向 import 會成環。
        for name, mod in (("quota_meter", quota_meter),
                          ("console_spawn_watch", console_spawn_watch),
                          ("schedule_backend", sb)):
            self.assertEqual(
                mod.NO_WINDOW, guard.NO_WINDOW,
                f"{name}.NO_WINDOW 與 guard.NO_WINDOW 漂開了——複製品的存在條件就是"
                "「有東西守著它們相等」，這一條紅就代表那個條件不再成立")
        # 🔴 同一族的第二個複製面：送進 powershell.exe(5.1) 的 UTF-8 前置行。它守的是
        # 「取證憑證不會降解成 `?`」——而降解過的憑證仍然非空，取證閘照樣判綠（假綠）。
        self.assertEqual(console_spawn_watch.PS_UTF8_PRELUDE, guard.PS_UTF8_PRELUDE,
                         "console_spawn_watch.PS_UTF8_PRELUDE 與 guard 漂開了")
        # 🔴 反向釘：死碼刪掉之後，**不准有人把它加回來而不進名冊**（那正是這道鎖的分母
        # 靜默縮小的方式——複本在、沒人守它相等）。加回來就必須連同名冊一起加。
        for gone in ("NO_WINDOW", "PS_UTF8_PRELUDE"):
            self.assertFalse(
                hasattr(sentinel_lifecycle, gone),
                f"sentinel_lifecycle.{gone} 又出現了，卻沒有進上面的名冊 ⇒ 一份無人守的複本")

    def test_the_planner_actually_prepends_the_utf8_prelude(self) -> None:
        """接線鎖：常數存在 ≠ 有人用它（本 repo 判過三次的「機制蓋好沒接電」）。

        判準綁在 `run_powershell` 這個**唯一**把腳本寫進磁碟的地方——繞過它另寫一個
        writer 才是真正該紅的事，而那正好也會讓這一條紅。
        """
        body = ast.unparse(next(
            n for n in ast.walk(ast.parse(_PLANNER.read_text(encoding="utf-8")))
            if isinstance(n, ast.FunctionDef) and n.name == "run_powershell"))
        self.assertIn("PS_UTF8_PRELUDE", body,
                      "planner 沒有把 UTF-8 前置行加進送給 powershell.exe 的腳本 ⇒ "
                      "`NextRunTime` 裡的『下午』會降解成 `?`，而降解過的憑證仍然非空 ⇒ "
                      "取證閘照樣判綠（假綠）")

    def test_the_prelude_really_stops_the_evidence_from_degrading(self) -> None:
        """🔴 行為鎖（非字面）：同一段會印中文的 PS 輸出，沒有前置行時必須降解、有時必須完整。

        兩個方向都驗是刻意的：只驗「有前置行時是好的」，在前置行變成 no-op 時照樣綠。
        立案是實測值——哨兵稽核 jsonl 逐字記著 `"next_run_time": "2026/8/9 ?? 07:14:19"`。
        """
        if os.name != "nt":
            self.skipTest("[WINDOWS-NATIVE-ONLY] powershell.exe 5.1 的主控台 codepage 行為"
                          "只在 Windows 成立（鐵律三：單平台判準不外推）")
        body = ("$d = Get-Date -Date '2026-08-09 19:14:19'\n"
                "[pscustomobject]@{ NextRunTime = $d } | Format-List NextRunTime\n")
        outs = {}
        for label, script in (("bare", body), ("fixed", guard.PS_UTF8_PRELUDE + body)):
            holder = _tmpdir(self, f"psenc-{label}-") / "run.ps1"
            holder.write_text(script, encoding="utf-8-sig", newline="\r\n")
            outs[label] = subprocess.run(
                ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass",
                 "-File", str(holder)],
                capture_output=True, encoding="utf-8", errors="replace", timeout=90,
                check=False, creationflags=guard.NO_WINDOW).stdout
        if "�" not in outs["bare"]:
            self.skipTest("[ENV-DISABLED] 本機 codepage 已是 UTF-8（或 PS 的算繪不含非 ASCII）⇒ "
                          "缺陷在這台機器上重現不了；不得把『重現不了』讀成『已修好』")
        self.assertNotIn("�", outs["fixed"],
                         "加了 UTF-8 前置行仍然降解 ⇒ 這個修法對本機無效")

    def test_autoclaude_shell_true_does_not_pop_a_cmd_window(self) -> None:
        """🔴 **實測歸因**出來的 repo 側 `cmd.exe` 來源（`shell=True` 在 Windows 上的形狀），
        釘成**行為**鎖而非字面鎖：直接載入 `platform_caps.py`、模擬兩平台各呼叫一次。
        立案量測（17 分鐘量測窗抓到 3 筆）見證據檔 §I-16。
        """
        import importlib.util  # noqa: PLC0415 — 只有這一條測試需要
        path = (_REPO_ROOT / "AutoClaude" / "autoclaude" / "utils" / "platform_caps.py")
        spec = importlib.util.spec_from_file_location("_probe_platform_caps", path)
        caps = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(caps)
        with unittest.mock.patch.object(caps.sys, "platform", "win32"):
            win = caps.new_session_kwargs()
        with unittest.mock.patch.object(caps.sys, "platform", "linux"):
            posix = caps.new_session_kwargs()
        self.assertIn("creationflags", win,
                      "Windows 分支沒有帶 creationflags ⇒ shell=True 的 cmd.exe 會在無"
                      " console 的父行程下彈視窗（本輪實測到 3 筆）")
        self.assertEqual(win["creationflags"],
                         getattr(subprocess, "CREATE_NO_WINDOW", 0) or win["creationflags"])
        # 🔴 反向：POSIX 那一格**不得**出現 creationflags（那個 kwarg 在 POSIX 的
        # Popen 上會 TypeError ⇒ 整個 evaluator 在 mac/Linux 上炸掉，鐵律三判例）。
        self.assertNotIn("creationflags", posix)
        self.assertIn("start_new_session", posix)

    def test_every_declared_spawn_site_carries_the_flag(self) -> None:
        """現況控制組。R80 修前這一條會列出三站：planner 的 probe_quota／續跑、
        以及 `sdd_hook_router` 的轉交（三者都由無 console 的父行程起）。"""
        self.assertEqual(no_window_problems(self._sources()), [])

    def test_a_missing_flag_is_actually_caught(self) -> None:
        """注入自證①：拿掉旗標必須紅。少了這一條，上一條在判準被改壞時照樣綠。"""
        self.assertTrue(no_window_problems(
            {"x.py": "import subprocess\nsubprocess.run(['a'], check=False)\n"}))

    def test_a_flag_that_is_not_a_no_window_flag_is_caught(self) -> None:
        """注入自證②：帶了 `creationflags=` 但內容無關 ⇒ 仍然紅（「有設」≠「設對」）。"""
        self.assertTrue(no_window_problems(
            {"x.py": "import subprocess\nsubprocess.run(['a'], "
                     "creationflags=subprocess.HIGH_PRIORITY_CLASS)\n"}))

    def test_an_unparsable_file_is_not_silently_skipped(self) -> None:
        """注入自證③：解析失敗算違規（fail-closed），不是「掃不到就算過」。"""
        self.assertTrue(no_window_problems({"x.py": "def broken(:\n"}))

    def test_a_correct_spawn_is_accepted(self) -> None:
        """反向控制組：本鎖要人改成的那個樣子必須綠，否則它會逼人繞過。"""
        self.assertEqual(no_window_problems(
            {"x.py": "import subprocess\nsubprocess.run(['a'], check=False,\n"
                     "               creationflags=guard.NO_WINDOW)\n"}), [])

    def test_no_live_file_cancels_no_window_with_detached(self) -> None:
        """全庫規則的現況控制組（R80 修前 `context_budget_guard.py` 會在這裡紅）。"""
        self.assertEqual(detached_conflict_problems(self._live_python_sources()), [])

    def test_the_detached_conflict_is_actually_caught(self) -> None:
        """注入自證④：把「在本 repo 載具上實測會彈視窗」的那個組合寫回去，必須紅。

        （措辭已隨 `detached_conflict_problems` 的理由一起訂正：被證偽的是「旗標語意
        互斥」那個說法，不是這個組合會彈視窗這件事——後者仍是實測值。）"""
        self.assertTrue(detached_conflict_problems(
            {"x.py": "import subprocess\nsubprocess.Popen(['a'], creationflags=("
                     'getattr(subprocess, "DETACHED_PROCESS", 0)\n'
                     '    | getattr(subprocess, "CREATE_NO_WINDOW", 0)))\n'}))

    def test_the_recommended_replacement_is_accepted(self) -> None:
        """`CREATE_NEW_PROCESS_GROUP | CREATE_NO_WINDOW` 必須放行（實測 hwnd=0）。"""
        self.assertEqual(detached_conflict_problems(
            {"x.py": "import subprocess\nsubprocess.Popen(['a'], creationflags=("
                     'getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)\n'
                     '    | getattr(subprocess, "CREATE_NO_WINDOW", 0)))\n'}), [])

    # ────── console_qa 事故輪：動態載入目標須登記進掃描面（見 `spec_from_file_location_problems`）

    def test_every_reachable_dynamic_load_target_is_registered(self) -> None:
        """現況控制組：本掃描面裡每一個 `spec_from_file_location` 呼叫，目標檔都找得到。

        本測試在本輪修復**之前**會紅（`sdd_latest.py` 動態載入 `sdd_version.py`，而後者
        當時不在 `_sources()` 裡；`platform_utils.py` 動態載入 `_stdio_utf8.py` 同理）。
        """
        self.assertEqual(spec_from_file_location_problems(self._sources()), [])

    def test_an_unregistered_dynamic_load_target_is_caught(self) -> None:
        """注入自證：動態載入一個不在掃描面裡的檔名 ⇒ 必須紅。"""
        src = ('import importlib.util\n'
               'def load(root):\n'
               '    target = root / "nowhere_registered.py"\n'
               '    return importlib.util.spec_from_file_location("m", target)\n')
        self.assertTrue(spec_from_file_location_problems({"x.py": src}))

    def test_a_dynamic_load_with_no_py_literal_at_all_is_caught(self) -> None:
        """注入自證：完全看不出目標檔名（路徑純變數運算，沒有 `.py` 字面）⇒ 一樣紅
        （「看不出來」與「查得到但沒登記」同樣危險，fail-closed，同 `no_window_problems`
        對不可解析檔案的立場）。"""
        src = ('import importlib.util\n'
               'def load(root, suffix):\n'
               '    target = root / suffix\n'
               '    return importlib.util.spec_from_file_location("m", target)\n')
        self.assertTrue(spec_from_file_location_problems({"x.py": src}))

    def test_a_registered_dynamic_load_target_is_accepted(self) -> None:
        """反向控制組：目標檔名的 `.py` 字面能在掃描面裡找到同名檔 ⇒ 放行。"""
        src = ('import importlib.util\n'
               'def load(root):\n'
               '    target = root / "scripts" / "known.py"\n'
               '    return importlib.util.spec_from_file_location("m", target)\n')
        self.assertEqual(
            spec_from_file_location_problems({"x.py": src, "AISDLC_SDD/scripts/known.py": ""}),
            [])


#: 行為鎖的內層腳本。由 `pythonw.exe` 執行 ⇒ 本行程**沒有 console**，這正是 production
#: 的條件（schtasks 的 Action 載具、以及 Claude Code 起 hook 的那一層）。
#: 子行程**自報** `GetConsoleWindow()`。
#: 🔴 刻意**不用 conhost 行程計數當判準**：那個判準在沒有桌面的環境（雲端／CI）上恆為
#: 「沒有視窗」＝假綠，而假綠的方向剛好是「看起來已經修好了」。
_BEHAVIOUR_PROBE = '''import ctypes, json, subprocess, sys
from pathlib import Path
CHILD = "import ctypes,sys;sys.stdout.write(str(ctypes.windll.kernel32.GetConsoleWindow()))"
out, combos = Path(sys.argv[1]), json.loads(sys.argv[2])
# argv[3]＝被測載具（省略時用 console 子系統的 python.exe——那是唯一「不帶旗標會真的
# 開視窗」的載具，也就是唯一驗得出旗標效果的被測對象）。
exe = sys.argv[3] if len(sys.argv) > 3 else str(Path(sys.executable).with_name("python.exe"))
res = {"parent_has_no_console": ctypes.windll.kernel32.GetConsoleWindow() == 0, "cases": {}}
# 🔴 STARTUPINFO(SW_HIDE) 不影響本探針量的 `GetConsoleWindow()`，但讓負對照 flags=0 不升級給
# Windows Terminal 承載。史料搬至 CrossPlatform_R212_WakeChain_EnvLayer_Evidence.md〈史料〉。
si = subprocess.STARTUPINFO()
si.dwFlags |= subprocess.STARTF_USESHOWWINDOW
si.wShowWindow = 0  # SW_HIDE
for name, flags in combos.items():
    p = subprocess.run([exe, "-c", CHILD], capture_output=True, encoding="utf-8",
                       errors="replace", timeout=120, check=False, creationflags=flags,
                       startupinfo=si)
    res["cases"][name] = {"hwnd": (p.stdout or "").strip(), "rc": p.returncode,
                          "stderr": (p.stderr or "")[:200]}
out.write_text(json.dumps(res), encoding="utf-8")
'''


@unittest.skipUnless(
    os.name == "nt",
    "[WINDOWS-NATIVE-ONLY] console 配置是 Windows 專屬概念（POSIX 上 creationflags 恆為 0，"
    "本鎖的判準在那裡沒有標的）——鐵律三：單平台判準不外推")
class NoWindowBehaviourTest(unittest.TestCase):
    """WHY 全文搬至 CrossPlatform_Guard_Line_History.md〈R115 round-label-ok
    cbg NoWindowBehaviourTest WHY〉節。"""

    def setUp(self) -> None:
        self.tmp = _tmpdir(self, "nowin-behaviour-")
        self.pythonw = Path(sys.executable).with_name("pythonw.exe")
        if not self.pythonw.is_file():
            self.skipTest(f"[TOOL-ABSENCE] 這個直譯器旁沒有 pythonw.exe（{self.pythonw}）"
                          "——無 console 父行程這個實驗條件建不起來，跳過比假綠正確")

    def _measure(self, combos: dict[str, int]) -> dict:
        out = self.tmp / "r.json"
        script = self.tmp / "probe.py"
        script.write_text(_BEHAVIOUR_PROBE, encoding="utf-8", newline="\n")
        proc = subprocess.run(
            [str(self.pythonw), str(script), str(out), json.dumps(combos)],
            capture_output=True, encoding="utf-8", errors="replace",
            timeout=300, check=False, creationflags=guard.NO_WINDOW)
        self.assertTrue(out.is_file(),
                        f"內層探針沒有產出結果（rc={proc.returncode}）：{proc.stderr[:300]}")
        data = json.loads(out.read_text(encoding="utf-8"))
        self.assertTrue(data["parent_has_no_console"],
                        "父行程竟然有 console ⇒ 整個實驗條件不成立，這一組數字沒有意義")
        return data["cases"]

    def test_the_shipped_flag_really_suppresses_the_console(self) -> None:
        """本體：`guard.NO_WINDOW` 之下子行程 `GetConsoleWindow()` 必須是 0。

        控制組（不帶旗標）必須**有** console（永遠回 0 的壞載具與修好同形）；子行程
        刻意用 `python.exe` 不用 `pythonw.exe`（後者六旗標全 0 ⇒ 整條恆綠）。
        全文＝Resume 證據檔 §L-4.19。
        史料搬至 CrossPlatform_R189_SessionGate_Family_Lock_Audit_Evidence.md〈九-F〉§39。"""
        watcher_script = self.tmp / "watch.ps1"
        watcher_script.write_text(_LIVE_CONSOLE_WATCH_PS1, encoding="utf-8", newline="\n")
        events_out, armed_out = self.tmp / "events.txt", self.tmp / "armed.txt"
        watch_proc = subprocess.Popen(
            ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass",
             "-File", str(watcher_script), str(events_out), str(armed_out), "60"],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            creationflags=guard.NO_WINDOW)
        try:
            # 監看器沒武裝＝偵測條件建不起來，下面的「0 筆事件」不能算數（DEF-200-419）
            wait_until(armed_out.is_file, "監看器武裝", producer=watch_proc, interval=0.1)
            cases = self._measure({"shipped": guard.NO_WINDOW, "none": 0})
            time.sleep(2)  # 讓監看器有時間把 WMI 事件寫進檔案（事件是非同步遞送的）
            self.assertIsNone(
                watch_proc.poll(),
                "監看器在量測結束前就已收工，0 筆事件不能算數（deadline 從腳本啟動就"
                "開始算，不是從量測開始算）")
        finally:
            try:
                watch_proc.terminate()
                wait_for_exit(watch_proc)
            except subprocess.TimeoutExpired:
                watch_proc.kill()
        events = (events_out.read_text(encoding="utf-8").splitlines()
                 if events_out.is_file() else [])
        self.assertEqual(
            cases["shipped"]["hwnd"], "0",
            f"帶了 guard.NO_WINDOW 的子行程仍有 console（{cases['shipped']}）⇒ 會彈視窗")
        self.assertNotEqual(
            cases["none"]["hwnd"], "0",
            f"控制組（不帶旗標）竟然也沒有 console：{cases['none']}——那表示本載具"
            "量不到這個缺陷，上一條斷言沒有鑑別力")
        self.assertFalse(
            events,
            f"負對照（不帶 NO_WINDOW）觸發了 {len(events)} 筆 OpenConsole.exe／"
            f"WindowsTerminal.exe 建立事件：{events}——STARTUPINFO(SW_HIDE) 對升級"
            "路徑的壓制失效了（此前只手動驗證過，DEF-200-396 補上自動化）。")

    def test_the_quiet_carrier_needs_no_flags_at_all(self) -> None:
        """第二層（載具）**獨立於**第一層（旗標）成立：`pythonw.exe` 不帶任何旗標也是 0。
        史料搬至 CrossPlatform_R189_SessionGate_Family_Lock_Audit_Evidence.md〈九-F〉§40。"""
        quiet = Path(guard.quiet_python())
        if quiet.name.lower() != "pythonw.exe":
            self.skipTest(f"[TOOL-ABSENCE] 這個直譯器旁沒有 pythonw.exe（解析到 {quiet}）")
        out = self.tmp / "q.json"
        script = self.tmp / "probe_q.py"
        script.write_text(_BEHAVIOUR_PROBE, encoding="utf-8", newline="\n")
        proc = subprocess.run(
            [str(self.pythonw), str(script), str(out), json.dumps({"bare": 0}),
             str(quiet)],
            capture_output=True, encoding="utf-8", errors="replace",
            timeout=300, check=False, creationflags=guard.NO_WINDOW)
        self.assertTrue(out.is_file(), f"探針沒有產出（rc={proc.returncode}）{proc.stderr[:200]}")
        data = json.loads(out.read_text(encoding="utf-8"))
        self.assertEqual(data["cases"]["bare"]["hwnd"], "0",
                         f"安靜載具在零旗標下仍有 console：{data['cases']['bare']}")

    def test_suppressing_the_window_does_not_cost_observability(self) -> None:
        """抑制視窗不得以「拿不到 rc／stderr」為代價——否則排程那一跑會變成黑箱。"""
        cases = self._measure({"shipped": guard.NO_WINDOW})
        self.assertEqual(cases["shipped"]["rc"], 0)


#: 行為鎖的即時監看器（PowerShell）。用 `Register-CimIndicationEvent` 訂閱行程建立事件，
#: 只認 OpenConsole.exe／WindowsTerminal.exe（收斂射程，避免把系統背景雜訊一起算進來）。
#: 史料搬至 CrossPlatform_R189_SessionGate_Family_Lock_Audit_Evidence.md〈九-F〉§41。
_LIVE_CONSOLE_WATCH_PS1 = r'''param([string]$EventsOut, [string]$ArmedOut, [double]$Seconds)
$ErrorActionPreference = 'Stop'
$keep = @('OpenConsole.exe','WindowsTerminal.exe')
$deadline = (Get-Date).AddSeconds($Seconds)
$q = "SELECT * FROM __InstanceCreationEvent WITHIN 0.2 WHERE TargetInstance ISA 'Win32_Process'"
Register-CimIndicationEvent -Query $q -SourceIdentifier PlannerConsoleWatch
Set-Content -Path $ArmedOut -Value 'armed' -Encoding UTF8
try {
  while ((Get-Date) -lt $deadline) {
    $ev = Wait-Event -SourceIdentifier PlannerConsoleWatch -Timeout 1
    if (-not $ev) { continue }
    try {
      $p = $ev.SourceEventArgs.NewEvent.TargetInstance
      Remove-Event -EventIdentifier $ev.EventIdentifier
      if ($keep -notcontains $p.Name) { continue }
      $line = "$($p.Name)|$($p.ProcessId)|$($p.CommandLine)"
      $written = $false
      for ($i = 1; $i -le 3 -and -not $written; $i++) {
        try {
          $stream = [System.IO.FileStream]::new($EventsOut, [System.IO.FileMode]::Append,
            [System.IO.FileAccess]::Write, [System.IO.FileShare]::ReadWrite)
          try {
            $bytes = [Text.Encoding]::UTF8.GetBytes($line + "`n")
            $stream.Write($bytes, 0, $bytes.Length)
            $written = $true
          } finally { $stream.Dispose() }
        } catch { Start-Sleep -Milliseconds 50 }
      }
    } catch {}
  }
} finally {
  Unregister-Event -SourceIdentifier PlannerConsoleWatch -EA SilentlyContinue
}
'''


@unittest.skipUnless(
    os.name == "nt",
    "[WINDOWS-NATIVE-ONLY] console 配置是 Windows 專屬概念——鐵律三：單平台判準不外推")
class PlannerCheckIsConsoleFreeTest(unittest.TestCase):
    """行為鎖（console_qa 事故輪）：`pythonw.exe` 起 `tools/session_resume_planner.py --check`
    （唯讀）不得讓 Windows 新開一個可見 terminal。事故呼叫鏈搬至
    CrossPlatform_R212_WakeChain_EnvLayer_Evidence.md〈史料〉。

    🔴 誠實劃界（歸因方式）：用即時 WMI 事件訂閱（見 `_LIVE_CONSOLE_WATCH_PS1`），不是
    嚴格的行程樹祖系比對——同一秒若剛好有人自己開一支新 Windows Terminal 分頁，會被
    誤記成本測試觸發。這個誤判方向是保守的（寧可誤紅也不要誤綠）；紅字裡完整印出
    建立事件的 `Name|PID|CommandLine` 供人工排除巧合。
    """

    def test_planner_check_does_not_spawn_a_visible_terminal(self) -> None:
        pyw = Path(guard.quiet_python())
        if pyw.name.lower() != "pythonw.exe":
            self.skipTest(f"[TOOL-ABSENCE] 這個直譯器旁沒有 pythonw.exe（解析到 {pyw}）"
                          "——無 console 父行程這個實驗條件建不起來，跳過比假綠正確")
        tmp = _tmpdir(self, "planner-console-watch-")
        # DEF-200-392 覆審：改用合成逐字稿＋顯式 `--transcript`，不依賴機台上有無真逐字稿
        # （否則乾淨 CI 整支 skip）。
        # 史料搬至 CrossPlatform_R189_SessionGate_Family_Lock_Audit_Evidence.md〈九-F〉§42。
        transcript = _write_jsonl(tmp / "grow.jsonl", [1_000])
        watcher_script = tmp / "watch.ps1"
        watcher_script.write_text(_LIVE_CONSOLE_WATCH_PS1, encoding="utf-8", newline="\n")
        events_out, armed_out = tmp / "events.txt", tmp / "armed.txt"
        # 🔴 審查訂正：`Seconds`（deadline）從腳本啟動就開始算，不是從 `proc = subprocess.run(...)`
        # 開始算——慢機器上量測還沒結束監看器已先收工，屆時「0 筆事件」是監看器沒在看，
        # 不是真的沒觸發（空洞通過）。給寬裕值，量測結束後改主動核對 `poll()` 仍是 `None`
        # 才採信 0 筆事件，再顯式 `terminate()`，測試總時間不因此變長。
        watch_proc = subprocess.Popen(
            ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass",
             "-File", str(watcher_script), str(events_out), str(armed_out), "60"],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            creationflags=guard.NO_WINDOW)
        try:
            wait_until(armed_out.is_file, "監看器武裝（偵測條件前提）",
                       producer=watch_proc, interval=0.1)
            proc = subprocess.run(
                [str(pyw), str(_PLANNER), "--check", "--transcript", str(transcript)],
                capture_output=True, encoding="utf-8", errors="replace", timeout=60,
                check=False, creationflags=guard.NO_WINDOW)
            time.sleep(2)  # 讓監看器有時間把 WMI 事件寫進檔案（事件是非同步遞送的）
            self.assertIsNone(
                watch_proc.poll(),
                "監看器在量測結束前就已收工，0 筆事件不能算數（deadline 從腳本啟動就"
                "開始算，不是從量測開始算）")
        finally:
            try:
                watch_proc.terminate()
                wait_for_exit(watch_proc)
            except subprocess.TimeoutExpired:
                watch_proc.kill()
        events = (events_out.read_text(encoding="utf-8").splitlines()
                 if events_out.is_file() else [])
        self.assertFalse(
            events,
            f"`pythonw session_resume_planner.py --check` 觸發了 {len(events)} 筆 "
            f"OpenConsole.exe／WindowsTerminal.exe 建立事件：{events}——某個可達的 "
            f"subprocess spawn 缺 creationflags（rc={proc.returncode}；"
            f"stderr[:300]={(proc.stderr or '')[:300]!r}）")


class UnhandledLimitDetectionTest(unittest.TestCase):
    """WHY 全文搬至 CrossPlatform_Guard_Line_History.md〈R115 round-label-ok
    cbg UnhandledLimitDetectionTest WHY〉節。"""

    def setUp(self) -> None:
        self.tmp = _tmpdir(self, "unhandled-")
        self.main = self.tmp / "sid.jsonl"

    @staticmethod
    def _limit(ts: str, text: str) -> str:
        return json.dumps({"type": "assistant", "timestamp": ts,
                           "message": {"model": guard.SYNTHETIC_MODEL,
                                       "content": [{"text": text}]}})

    @staticmethod
    def _ok(ts: str) -> str:
        """一則成功回應＝真 model ＋ 有 usage（伺服器真的計費回來的證據）。"""
        return json.dumps({"type": "assistant", "timestamp": ts,
                           "message": {"model": "claude-opus-5",
                                       "usage": {"input_tokens": 5}}})

    def _write(self, path: Path, lines: list[str]) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")

    def test_an_event_with_no_later_success_is_unhandled(self) -> None:
        """基本方向：撞線之後再也沒有成功回應 ⇒ 未處理。"""
        self._write(self.main, [self._ok("2026-08-07T18:00:00Z"),
                                self._limit("2026-08-07T18:36:53Z", _REAL_SESSION_LIMIT)])
        event = guard.unhandled_limit_event(self.main)
        self.assertIsNotNone(event, "撞線後零成功回應，卻判成已處理")
        self.assertEqual(event["kind"], guard.LIMIT_SESSION)

    def test_a_later_success_marks_it_handled(self) -> None:
        """反向：撞線之後有成功回應 ⇒ 已解決，不得再叫醒任何人。
        這一條就是 0% 假陽性的來源（歷史 257 筆事件全數落在這一格）。"""
        self._write(self.main, [self._limit("2026-08-07T18:36:53Z", _REAL_SESSION_LIMIT),
                                self._ok("2026-08-07T19:00:00Z")])
        self.assertIsNone(guard.unhandled_limit_event(self.main))

    def test_a_subagent_transcript_is_in_scope(self) -> None:
        """②：撞線只打在 subagent 身上時也要看得見。

        `latest_limit_event`（舊來源）只吃主逐字稿一支檔 ⇒ 這一條在它身上必然失敗。
        """
        self._write(self.main, [self._ok("2026-08-07T18:00:00Z")])
        self._write(self.main.with_suffix("") / "subagents" / "workflows" / "wf_1"
                    / "agent-x.jsonl",
                    [self._limit("2026-08-07T18:36:53Z", _REAL_SESSION_LIMIT)])
        event = guard.unhandled_limit_event(self.main)
        self.assertIsNotNone(event, "subagent 逐字稿裡的撞線沒被看見（扇出模式全盲）")
        self.assertEqual(event["source"], "agent-x.jsonl")
        self.assertIsNone(guard.latest_limit_event(self.main),
                          "控制組：舊來源理應看不到它——看得到就表示本測試沒有鑑別力")

    def test_a_spend_event_does_not_mask_an_earlier_session_event(self) -> None:
        """③：本次事故的逐字重建。主逐字稿最後一筆是月度上限，而更早那筆 session
        額度仍未解決；只看最後一筆會回 spend ⇒ 走 escalate，而真正該做的是等 6:50am。"""
        self._write(self.main, [
            self._ok("2026-08-07T18:30:00Z"),
            self._limit("2026-08-07T18:36:53Z", _REAL_SESSION_LIMIT),
            self._limit("2026-08-07T18:40:00Z", _REAL_SPEND_LIMIT)])
        event = guard.unhandled_limit_event(self.main)
        self.assertEqual(event["kind"], guard.LIMIT_SESSION,
                         "取到的是最後一筆（spend）而不是最早那筆未處理的 session 額度")
        self.assertEqual(guard.latest_limit_event(self.main)["kind"], guard.LIMIT_SPEND,
                         "控制組：舊來源確實會被 spend 蓋掉（這就是事故本體）")

    def test_success_evidence_requires_real_usage_not_just_a_record(self) -> None:
        """①的鑑別力：合成錯誤訊息本身**不算**成功回應，否則撞線會自己證明自己已解決。"""
        self._write(self.main, [
            self._limit("2026-08-07T18:36:53Z", _REAL_SESSION_LIMIT),
            self._limit("2026-08-07T18:40:00Z", _REAL_SESSION_LIMIT)])
        self.assertEqual(guard.latest_success_at([self.main]), "",
                         "把合成記錄當成功證據 ⇒ 每次撞線都會立刻自我標記為已解決")
        self.assertIsNotNone(guard.unhandled_limit_event(self.main))

    def test_liveness_looks_at_subagent_activity_too(self) -> None:
        """mtime 版掃描面（存活判準已改對話記錄，DEF-200-560）：扇出時主逐字稿可能很久沒被寫，
        只看它會把狂跑中的 session 誤判成閒置，而閒置到門檻就會**自我解除**（哨兵最忙時拆自己）。"""
        self._write(self.main, [self._ok("2026-08-07T18:00:00Z")])
        sub = self.main.with_suffix("") / "subagents" / "agent-y.jsonl"
        self._write(sub, [self._ok("2026-08-07T18:10:00Z")])
        old = time.time() - 5000
        os.utime(self.main, (old, old))
        paths = guard.session_transcripts(self.main)
        self.assertIn(sub, paths, "subagent 檔沒進掃描面")
        self.assertGreater(guard.newest_activity_at(paths), old + 1,
                           "存活判準只看主逐字稿 ⇒ 忙碌的 session 會被判成閒置")

    def test_the_age_gate_is_a_cost_gate_not_a_judgement(self) -> None:
        """成本閘的雙邊帶：預設窗（24h）遠大於一個額度視窗（實測最長 3.6h），所以它
        不會濾掉真的未處理事件；但把窗縮到 0 就該濾掉——證明那個參數真的在作用。"""
        self._write(self.main, [self._limit("2026-08-07T18:36:53Z", _REAL_SESSION_LIMIT)])
        self.assertIsNotNone(guard.unhandled_limit_event(self.main))
        far = time.time() + 10 * 86400
        self.assertEqual(guard.session_transcripts(self.main, 1.0, far), [self.main],
                         "成本閘對主逐字稿不生效（它一律納入，否則整條鏈沒有地板）")

    # 🔴 R80-SD-01：P0 修復自己引入的**反向**靜默自毀（敘事原文＝Resume 證據檔 §L-3.8）。
    def test_a_non_quota_synthetic_message_is_not_a_hit(self) -> None:
        """注入自證：整支逐字稿只有 API 錯誤／使用者中斷 ⇒ 必須回 `None`。

        把 `unhandled_limit_event` 裡的 kind 篩選拿掉，這一條當場紅（實測：拿掉後
        回傳 kind=`transient` 的候選，`_sentinel_tick` 隨即走 escalate 並刪掉哨兵）。
        """
        self._write(self.main, [
            self._ok("2026-08-07T18:00:00Z"),
            self._limit("2026-08-07T18:36:53Z", "API Error: Connection error."),
            self._limit("2026-08-07T18:40:00Z", "[Request interrupted by user]")])
        self.assertIsNone(
            guard.unhandled_limit_event(self.main),
            "非額度的合成訊息被當成撞線 ⇒ 哨兵會走 escalate 把自己刪掉（反向自毀）")

    def test_that_corpus_makes_the_sentinel_patrol_not_escalate(self) -> None:
        """把上一條接到**決策**那一層：同一份語料下哨兵必須續巡，而不是自我解除。

        只鎖偵測層不夠——SD-01 的傷害發生在 `sentinel_decide` 之後（`escalate` 會
        `_schtasks_remove`）。這一條釘住那條路徑整條不得被走到。
        """
        self._write(self.main, [
            self._ok("2026-08-07T18:00:00Z"),
            self._limit("2026-08-07T18:40:00Z", "[Request interrupted by user]")])
        decision = planner.sentinel_decide(
            guard.unhandled_limit_event(self.main), "", 10.0,
            datetime(2026, 8, 7, 19, 0, tzinfo=UTC).astimezone(_TAIPEI))
        self.assertEqual(decision["action"], "patrol",
                         f"一則中斷訊息就讓哨兵下班了：{decision['reason']}")

    def test_a_real_quota_hit_in_the_same_shape_still_fires(self) -> None:
        """鑑別力反證：篩選不是靠「一律回 None」拿到上面兩條的綠。

        同一個形狀、只把文字換成真實的 session limit 語料 ⇒ 必須抓得到。
        """
        self._write(self.main, [
            self._ok("2026-08-07T18:00:00Z"),
            self._limit("2026-08-07T18:36:53Z", "API Error: Connection error."),
            self._limit("2026-08-07T18:40:00Z", _REAL_SESSION_LIMIT)])
        event = guard.unhandled_limit_event(self.main)
        self.assertIsNotNone(event, "篩選把真的撞線一起濾掉了（過度修正）")
        self.assertEqual(event["kind"], guard.LIMIT_SESSION)
        self.assertEqual(event["timestamp"], "2026-08-07T18:40:00Z",
                         "取到的是被濾掉的那筆 transient，而不是真的撞線")

    def _resume(self, ts: str, **extra: object) -> str:  # DEF-200-564：harness 續接記錄（§2.11）
        return json.dumps({"type": "user", "timestamp": ts, "isMeta": True, **extra})

    def test_only_a_harness_resume_record_marks_the_event_handled(self) -> None:
        """事故：auto-continuation／release 已寫、首則回應未落檔仍判未處理 ⇒ 雙駕駛；五格負控。"""
        t0, t1, t2 = "2026-08-07T18:36:53Z", "2026-08-07T19:00:00Z", "2026-08-07T20:00:00Z"
        hit, again = self._limit(t0, _REAL_SESSION_LIMIT), self._limit(t2, _REAL_SESSION_LIMIT)
        auto, release = {"origin": {"kind": "auto-continuation"}}, {"usageLimitNote": "release"}
        result = {"message": {"content": [{"type": "tool_result"}]}}
        for label, lines, want in (
                ("auto-continuation", [hit, self._resume(t1, **auto)], None),
                ("release", [hit, self._resume(t1, **release)], None),
                ("tool_result", [hit, self._resume(t1, **result)], t0),
                ("人類打字", [hit, self._resume(t1, origin={"kind": "human"})], t0),
                ("寬限提示", [hit, self._resume(t1, usageLimitNote="wrap_up")], t0),
                ("續接早於事件", [self._resume("2026-08-07T18:00:00Z", **auto), hit], t0),
                ("續接後又撞線", [hit, self._resume(t1, **auto), again], t2)):
            with self.subTest(label):
                self._write(self.main, [self._ok("2026-08-07T18:00:00Z"), *lines])
                event = guard.unhandled_limit_event(self.main)
                self.assertEqual(event and event["timestamp"], want, label)


class HarnessUsageLimitSignalsTest(unittest.TestCase):
    """DEF-200-562：`tools/lib/transcript_activity.py` 辨識 harness 2.1.303 的三種限額記錄
    （寬限提示／切斷通知／續接記錄）；記錄形狀逐字取自真機逐字稿（sid ee6af537、d6dfce97）。
    `usageLimitNote` 兩值：`wrap_up`＝寬限提示、`release`＝續接訊號（F-1）。"""

    NOTE, CUT, RESET, AUTO = ("2026-10-19T15:56:40.850Z", "2026-10-19T15:58:11.134Z",
                              "2026-10-19T16:11:11.173Z", "2026-10-19T16:11:11.206Z")
    REL = "2026-10-19T16:11:11.215Z"  # release：auto-continuation 之後 9 ms
    LAST = "2026-10-19T16:18:11.215Z"  # 續跑 7 分鐘後的最後一筆 assistant
    TEXT = "Usage limit reached · continuing automatically at 12:10am · esc to cancel"

    def setUp(self) -> None:
        self.tmp = _tmpdir(self, "grace-")
        self.main = self.tmp / "sid.jsonl"
        self.now = datetime(2026, 10, 19, 23, 59, tzinfo=_TAIPEI)  # 切斷（23:58:11）後一分鐘

    def _write(self, *records: dict) -> None:
        self.main.write_text("\n".join(map(json.dumps, records)) + "\n", encoding="utf-8")

    @staticmethod
    def _rec(kind: str, stamp: str, **extra: object) -> dict:
        return {"type": kind, "timestamp": stamp, **extra}

    def _note(self, stamp: str) -> dict:
        return self._rec("user", stamp, isMeta=True, turnCompanion=True, usageLimitNote="wrap_up",
                         message={"role": "user", "content": "[Usage limit reached; grace]"})

    def _cut(self, stamp: str) -> dict:
        return self._rec("system", stamp, subtype="informational", level="notice",
                         content=self.TEXT)

    def _reset(self, stamp: str) -> dict:
        return self._rec("system", stamp, subtype="informational",
                         content="Usage limit reset · continuing automatically")

    def _auto(self, stamp: str) -> dict:
        return self._rec("user", stamp, isMeta=True, origin={"kind": "auto-continuation"},
                         message={"role": "user", "content": "Your usage limit has reset."})

    def _asst(self, stamp: str) -> dict:
        return self._rec("assistant", stamp, message={"model": "claude-opus-5", "usage": {"x": 1}})

    def _release(self, stamp: str) -> dict:
        return self._rec("user", stamp, isMeta=True, turnCompanion=True, usageLimitNote="release",
                         message={"role": "user", "content": "[Earlier usage-limit notes]"})

    def _after(self, seconds: float) -> str:
        base = datetime.fromisoformat(self.NOTE.replace("Z", "+00:00"))
        return (base + timedelta(seconds=seconds)).isoformat().replace("+00:00", "Z")

    def test_the_three_record_kinds_are_recognised_and_decoys_are_not(self) -> None:
        """誘餌＝tool_result 與 assistant 內文裡出現同樣的字面：結構不符一律不算。"""
        decoy = self._rec("user", self.AUTO, message={"role": "user", "content": [{
            "type": "tool_result", "content": f"usageLimitNote {self.TEXT} Usage limit reset"}]})
        talk = self._rec("assistant", self.AUTO, message={"content": [{"text": self.TEXT}]})
        self._write(self._note(self.NOTE), self._cut(self.CUT), self._reset(self.RESET), decoy,
                    talk)
        self.assertEqual(ta.usage_limit_signals(self.main), {
            "note_at": self.NOTE, "cutoff_text": self.TEXT, "cutoff_at": self.CUT,
            "reset_notice_at": self.RESET})
        self._write(self._note(self.NOTE), self._auto(self.AUTO), self._reset(self.RESET))
        self.assertEqual(ta.usage_limit_signals(self.main)["reset_notice_at"], self.AUTO,
                         "auto-continuation 記錄（isMeta、帶 origin）沒被當成續接記錄")

    def test_a_release_after_the_auto_continuation_is_not_a_new_note(self) -> None:
        """F-1：harness 於 auto-continuation 之後 9 ms 再附 `usageLimitNote:"release"`（真機
        ee6af537 L2614）＝續接訊號、不是寬限提示；續跑回合在寬限期內結束、靜止 3000 s 也不得
        判 probe。"""
        self._write(self._note(self.NOTE), self._cut(self.CUT), self._reset(self.RESET),
                    self._auto(self.AUTO), self._release(self.REL), self._asst(self.LAST))
        now = datetime.fromisoformat(self.LAST.replace("Z", "+00:00")) + timedelta(seconds=3000)
        self.assertIsNone(ta.unhandled_grace_note(self.main, [self.main], now))
        idle, grace = ta.conversation_view(self.main, now)
        self.assertEqual((round(idle), grace), (3000, None))
        got = planner.sentinel_decide(None, "", idle, now, grace=grace)
        self.assertEqual(got["action"], "patrol", got)
        signals = ta.usage_limit_signals(self.main)
        self.assertEqual((signals["note_at"], signals["reset_notice_at"]), (self.NOTE, self.REL))

    def test_a_release_alone_after_a_note_counts_as_handled(self) -> None:
        """wrap_up 之後只出現 release（沒有 reset／auto-continuation 記錄）＝harness 已解除提示；
        release 早於提示＝舊事件，不能把後來的提示取消。"""
        self._write(self._note(self.NOTE), self._release(self._after(120)))
        self.assertIsNone(ta.unhandled_grace_note(self.main, [self.main], self.now))
        self._write(self._release(self._after(-60)), self._note(self.NOTE))
        self.assertIsNotNone(ta.unhandled_grace_note(self.main, [self.main], self.now))

    def test_unknown_usage_limit_note_values_are_ignored(self) -> None:
        """未知值既不是提示也不是續接訊號（寧可不叫醒）：單獨出現＝四欄皆空；落在 wrap_up 之後
        ＝提示仍未處理。"""
        other = self._rec("user", self._after(60), isMeta=True, turnCompanion=True,
                          usageLimitNote="other")
        self._write(other)
        self.assertEqual(ta.usage_limit_signals(self.main), {
            "note_at": "", "cutoff_text": "", "cutoff_at": "", "reset_notice_at": ""})
        self._write(self._note(self.NOTE), other)
        signals = ta.usage_limit_signals(self.main)
        self.assertEqual((signals["note_at"], signals["reset_notice_at"]), (self.NOTE, ""))
        self.assertIsNotNone(ta.unhandled_grace_note(self.main, [self.main], self.now))

    def test_the_cutoff_notice_parses_like_a_reset_literal(self) -> None:
        """`_RESET_RE` 另認 `continuing automatically at`：解成「下一個尚未發生的」00:10。"""
        cut = datetime(2026, 10, 19, 23, 58, 11, tzinfo=_TAIPEI)
        self.assertEqual(guard.parse_reset_at(self.TEXT, cut),
                         datetime(2026, 10, 20, 0, 10, tzinfo=_TAIPEI))
        late = datetime(2026, 10, 20, 0, 20, tzinfo=_TAIPEI)
        self.assertEqual(guard.parse_reset_at(self.TEXT, late),
                         datetime(2026, 10, 21, 0, 10, tzinfo=_TAIPEI))
        self.assertIsNone(guard.parse_reset_at("Usage limit reset · continuing automatically",
                                               cut), "沒有時刻的續接通知不得被解出時刻")

    def test_an_unhandled_note_has_states_and_an_exact_boundary(self) -> None:
        grace = ta.GRACE_ALLOWANCE_SECONDS
        for label, records, want in (
                ("寬限期內只有收尾", [self._note(self.NOTE), self._asst(self._after(40))], True),
                ("恰在寬限期邊界仍未處理", [self._note(self.NOTE),
                                          self._asst(self._after(grace))], True),
                ("寬限期後仍有對話＝已續跑", [self._note(self.NOTE),
                                         self._asst(self._after(grace + 1))], False),
                ("harness 切斷後自行續接", [self._note(self.NOTE), self._cut(self.CUT),
                                       self._reset(self.RESET), self._auto(self.AUTO)], False),
                ("人在寬限期後回來", [self._note(self.NOTE), self._rec(
                    "user", self._after(grace + 60), origin={"kind": "human"})], False)):
            with self.subTest(label):
                self._write(*records)
                got = ta.unhandled_grace_note(self.main, [self.main], self.now)
                self.assertEqual(got is not None, want, got)
        self._write(self._note(self.NOTE), self._cut(self.CUT))
        got = ta.unhandled_grace_note(self.main, [self.main], self.now)
        self.assertEqual(got["continue_at"], datetime(2026, 10, 20, 0, 10, tzinfo=_TAIPEI))
        self._write(self._cut(self.CUT), self._note(self._after(5000)))  # 切斷早於提示＝舊事件
        self.assertIsNone(ta.unhandled_grace_note(self.main, [self.main], self.now)["continue_at"])

    def test_grace_verdict_has_three_branches_in_the_existing_shape(self) -> None:
        now, skew, quiesce = self.now, qm.HALT_RESET_SKEW_SECONDS, qm.HALT_QUIESCE_SECONDS
        note = {"timestamp": self.NOTE, "continue_at": None, "source": "x"}
        self.assertIsNone(ta.grace_verdict(None, 5000.0, now))
        soon = {**note, "continue_at": now + timedelta(seconds=600)}
        armed = ta.grace_verdict(soon, 5000.0, now)
        self.assertEqual((armed["action"], armed["reset_source"], armed["reset_at"], armed["at"]),
                         ("arm_reset", "harness-cutoff-notice", soon["continue_at"],
                          soon["continue_at"] + timedelta(seconds=skew)))
        past = now - timedelta(seconds=skew + 1)
        for label, idle, resume_at, want in (
                ("對話靜止未滿一個巡邏間隔", quiesce - 1, None, "patrol"),
                ("恰靜止一個巡邏間隔", quiesce, None, "probe"), ("量不到靜止", None, None, "probe"),
                ("續接時刻已過、對話仍在動", 60.0, past, "patrol"),
                ("續接時刻已過、對話靜止", 5000.0, past, "probe")):
            verdict = ta.grace_verdict({**note, "continue_at": resume_at}, idle, now)
            self.assertEqual(verdict["action"], want, label)
            self.assertEqual(set(verdict), {"action", "at", "reason"}, label)
        self.assertEqual(ta.grace_verdict(note, 1.0, now)["at"], now + timedelta(seconds=quiesce))

    def test_sentinel_decide_ranks_event_then_halt_then_grace_then_idle(self) -> None:
        now, grace = self.now, {"timestamp": self.NOTE, "continue_at": None, "source": "x"}
        event = _sentinel_event(guard.LIMIT_SESSION, _REAL_SESSION_LIMIT, "2026-10-19T15:44:00Z")
        marker = {"at": now.isoformat(), "reset_at": (now + timedelta(seconds=600)).isoformat()}
        got = planner.sentinel_decide(event, "", 5000.0, now, halt=marker, grace=grace)
        self.assertEqual(got["reset_source"], "transcript-verbatim")
        got = planner.sentinel_decide(None, "", 5000.0, now, halt=marker, grace=grace)
        self.assertEqual(got["reset_source"], "halt-marker")
        self.assertEqual(planner.sentinel_decide(None, "", 5000.0, now, grace=grace)["action"],
                         "probe", "寬限提示沒有被 idle 的 patrol 蓋掉？")
        quiet = planner.sentinel_decide(None, "", 100.0, now, grace=grace)
        self.assertEqual(quiet["action"], "patrol")
        self.assertIn("寬限提示", quiet["reason"])
        old = planner.sentinel_decide(None, "", 60.0, now, grace=None)
        self.assertEqual(old, {"action": "patrol", "at": now + timedelta(
            seconds=planner.SENTINEL_INTERVAL_SECONDS), "reason": "無未處理撞線；逐字稿 60s 前"
            "仍有更新 ⇒ 續巡（本次零 token）"}, "grace=None 時既有輸出必須逐字不變")
        self.assertEqual(planner.sentinel_decide(None, "", planner.SENTINEL_IDLE_SECONDS + 1, now,
                                                 grace=None)["action"], "disarm")

    def test_the_cutoff_reset_source_is_on_the_relay_whitelist(self) -> None:
        soon = {"timestamp": self.NOTE, "continue_at": self.now + timedelta(seconds=600)}
        source = ta.grace_verdict(soon, 5000.0, self.now)["reset_source"]
        self.assertIn(source, relay_machine.RESET_SOURCES)
        state = {**RelayStateTest.GOOD, "reset_source": source}
        self.assertEqual(planner.relay_problems(state), [])
        self.assertEqual(ta.RESET_SOURCE, relay_machine.SOURCE_HARNESS_CUTOFF)

    def test_conversation_view_is_the_planners_single_entry(self) -> None:
        def ago(seconds: float) -> str:
            return (self.now - timedelta(seconds=seconds)).astimezone(UTC).isoformat().replace(
                "+00:00", "Z")
        self._write(self._note(ago(1540)), self._asst(ago(1500)))
        idle, grace = ta.conversation_view(self.main, self.now)
        self.assertAlmostEqual(idle, 1500.0, delta=1)
        self.assertEqual(grace["timestamp"], ago(1540))
        self.assertEqual(ta.conversation_view(self.tmp / "nope.jsonl", self.now), (None, None))
        self._write({"type": "cost-state", "totalCostUSD": 1})  # 只有 housekeeping＝從沒有對話
        self.assertEqual(ta.conversation_view(self.main, self.now), (None, None))

    def test_the_grace_allowance_is_one_patrol_interval(self) -> None:
        self.assertEqual(ta.GRACE_ALLOWANCE_SECONDS, qm.HALT_QUIESCE_SECONDS)

    def _human(self, stamp: str) -> dict:  # DEF-200-564：driver_after／live_driver（§2.11）
        return self._rec("user", stamp, origin={"kind": "human"}, message={"content": "繼續"})

    def _hit(self, stamp: str) -> dict:  # 撞線的 `<synthetic>` 記錄不是任何人在動的證據
        return self._rec("assistant", stamp, message={"model": guard.SYNTHETIC_MODEL})

    def _ago(self, s: float) -> str:
        return (self.now - timedelta(seconds=s)).astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")

    def test_driver_after_is_the_first_non_synthetic_conversation_record(self) -> None:
        since = ta._epoch(self.NOTE)
        for label, records, want in (
                ("人類打字", [self._hit(self._after(5)), self._human(self._after(60)),
                             self._asst(self._after(90))],
                 {"timestamp": self._after(60), "kind": "human"}),
                ("harness 自動續接", [self._auto(self._after(60)), self._asst(self._after(90))],
                 {"timestamp": self._after(60), "kind": "auto-continuation"}),
                ("真 model 的 assistant", [self._hit(self._after(5)), self._asst(self._after(30))],
                 {"timestamp": self._after(30), "kind": "assistant"})):
            with self.subTest(label):
                self._write(*records)
                self.assertEqual(ta.driver_after(self.main, since, self.now), want)
        sub = self.main.with_suffix("") / "subagents" / "agent-a.jsonl"  # 忙碌的 subagent 也算
        sub.parent.mkdir(parents=True)
        sub.write_text(json.dumps(self._asst(self._after(60))) + "\n", encoding="utf-8")
        self._write(self._hit(self._after(5)))
        self.assertEqual(ta.driver_after(self.main, since, self.now)["kind"], "assistant")

    def test_what_is_not_a_driver_and_the_time_bounds(self) -> None:
        """負控：限額記錄、tool_result、peer、task-notification、system、attachment、窗外皆非。"""
        since, rec = ta._epoch(self.NOTE), self._rec
        result = rec("user", self._after(60), message={"content": [{"type": "tool_result"}]})
        for label, records in (
                ("只有限額記錄", [self._hit(self._after(60))]),
                ("tool_result 型 user", [result]),
                ("peer／task-notification", [rec("user", self._after(60), origin={"kind": "peer"}),
                                             rec("user", self._after(61),
                                                 origin={"kind": "task-notification"})]),
                ("system／attachment", [rec("system", self._after(60), subtype="away_summary"),
                                        rec("attachment", self._after(61))]),
                ("早於／恰等於 since", [self._human(self.NOTE), self._asst(self._after(-30))]),
                ("晚於 now", [self._human(self._after(3600))])):
            with self.subTest(label):
                self._write(*records)
                self.assertIsNone(ta.driver_after(self.main, since, self.now), label)
        self.assertIsNone(ta.driver_after(self.tmp / "nope.jsonl", since, self.now))
        self.assertIsNone(ta.driver_after(None, since, self.now))

    def test_live_driver_is_recent_and_after_the_event(self) -> None:
        """有人在開車＝一個巡邏間隔內且在撞線之後；戳了死視窗就走（靜止超過一個間隔）必須放行。"""
        quiesce, event = qm.HALT_QUIESCE_SECONDS, {"timestamp": self._ago(7200)}
        for label, records, ev, alive in (
                ("事件後 60s 前有人打字", [self._human(self._ago(60))], event, True),
                ("事件後打過字但已靜止", [self._human(self._ago(quiesce + 60))], event, False),
                ("近期記錄早於事件（撞線前的正常活動）", [self._asst(self._ago(300))],
                 {"timestamp": self._ago(60)}, False)):
            with self.subTest(label):
                self._write(*records)
                got = ta.live_driver(self.main, self.now, ev)
                self.assertEqual(got is not None, alive, f"{label}：{got}")

    def test_sentinel_decide_defers_to_another_driver_and_keeps_the_old_branches(self) -> None:
        stamp = "2026-10-19T15:44:00Z"  # 23:44 +08；訊息 resets 9am ⇒ reset 在隔天 09:00
        event = _sentinel_event(guard.LIMIT_SESSION, _REAL_SESSION_LIMIT, stamp)
        driver = {"timestamp": "2026-10-19T15:50:00Z", "kind": "human"}
        late = datetime(2026, 10, 20, 9, 30, tzinfo=_TAIPEI)  # reset 已過 ⇒ 原本是 probe
        got = planner.sentinel_decide(event, "", 24.0, late, driver=driver)
        self.assertEqual((got["action"], got["at"], set(got)), ("patrol", late + timedelta(
            seconds=qm.HALT_QUIESCE_SECONDS), {"action", "at", "reason"}))
        for needle in ("另一駕駛", "360s", "human"):
            self.assertIn(needle, got["reason"])
        for now, want in ((self.now, "arm_reset"), (late, "probe")):  # 沒有駕駛 ⇒ 逐位元組同舊行為
            self.assertEqual(planner.sentinel_decide(event, "", 24.0, now, driver=None),
                             planner.sentinel_decide(event, "", 24.0, now))
            self.assertEqual(planner.sentinel_decide(event, "", 24.0, now)["action"], want)
        self.assertEqual(planner.sentinel_decide(event, "", 24.0, self.now,
                                                 driver=driver)["action"], "patrol")
        spend = _sentinel_event(guard.LIMIT_SPEND, _REAL_SPEND_LIMIT, stamp)  # 錢的事人才能解
        self.assertEqual(planner.sentinel_decide(spend, "", 24.0, late,
                                                 driver=driver)["action"], "escalate")
        odd = _sentinel_event(guard.LIMIT_SESSION, "session limit, no time given", stamp)
        self.assertEqual(planner.sentinel_decide(odd, "", 24.0, late)["action"], "escalate")
        self.assertEqual(planner.sentinel_decide(odd, "", 24.0, late, driver=driver)["action"],
                         "patrol", "有人在動卻因解不出 reset 時刻而自拆哨兵")


class OtherDriverChainHeadsTest(unittest.TestCase):
    """DEF-200-565：spawn 後逐字稿出現 ≥2 條鏈頭＝另有駕駛也在寫（鏈頭＝parentUuid 不指向 spawn 後
    任何記錄者，compact 邊界取 logicalParentUuid）。真機 118 段單駕駛 leg 皆 1 條。"""

    T0 = datetime(2026, 10, 21, 6, 2, 0, tzinfo=UTC)  # spawn 時刻

    def _rec(self, uid: str, parent: str | None, offset: float, kind="assistant", **extra) -> dict:
        stamp = (self.T0 + timedelta(seconds=offset)).isoformat().replace("+00:00", "Z")
        return {"type": kind, "uuid": uid, "parentUuid": parent, "timestamp": stamp, **extra}

    def test_heads_count_one_per_driver_however_long_or_tangled(self) -> None:
        r, path = self._rec, _tmpdir(self, "heads-") / "sid.jsonl"
        compact = r("c1", None, 2, "system", subtype="compact_boundary", logicalParentUuid="a1")
        for label, want, records in (
                ("單鏈", 1, [r("a1", "pre", 1), r("a2", "a1", 2, "user"), r("a3", "a2", 3)]),
                ("同一 leg 的平行 tool 結果先分岔再收攏", 1, [
                    r("a1", "pre", 1), r("a2", "a1", 2), r("r1", "a1", 3, "user"),
                    r("r2", "a2", 3, "user"), r("a3", "r2", 4)]),
                ("compact 邊界（parentUuid 為空、logicalParentUuid 接回鏈內）", 1, [
                    r("a1", "pre", 1), compact, r("a2", "c1", 3)]),
                ("sidechain、無 uuid、spawn 之前的記錄不算", 1, [
                    r("old", None, -60), r("a1", "old", 1), r("s1", "ghost", 2, isSidechain=True),
                    {"type": "queue-operation", "timestamp": r("q", "", 2)["timestamp"]}]),
                ("兩條鏈從同一個 spawn 前記錄分岔", 2, [
                    r("L1", "pre", 1), r("H1", "pre", 14), r("L2", "L1", 20), r("H2", "H1", 30)]),
                ("互動視窗從更晚的 spawn 前記錄續寫", 2, [
                    r("L1", "pre-a", 1), r("H1", "pre-b", 14), r("L2", "L1", 20)]),
                ("另一條鏈無父（全新起頭）", 2, [r("L1", "pre", 1), r("H1", None, 14)])):
            with self.subTest(label):
                path.write_text("\n".join(map(json.dumps, records)) + "\n", encoding="utf-8")
                self.assertEqual(ta.chain_heads_after(path, self.T0.timestamp()), want, label)
                self.assertIs(relay_machine.other_driver(path, self.T0.timestamp()), want >= 2)
        self.assertIs(relay_machine.other_driver(None, 0.0), False)  # 量不到≠有人
        self.assertIs(relay_machine.other_driver(path.with_name("nope.jsonl"), 0.0), False)


# ═══════ R81：續航協定的兩個**設計缺口**（R80 四次真實撞線的驗屍，improving_104 §4.5）
# 缺口 A＝兩條額度線只有一種下游動作；缺口 B＝協定救 session 而死的是扇出。
# 驗屍全文與「鎖守規格涵蓋面、不守函式回傳」的界線＝Resume 證據檔 §L-4.8。


class SpendLimitReachesAHumanTest(unittest.TestCase):
    """缺口 A。🔴 注意：`escalate`／`stop` 這兩個判定**本來就不排程**，缺的不是那個——
    缺的是「通知」有沒有載體（stderr 在 pythonw 下沒有任何終端收得到）。
    R80 驗屍敘事原文＝Resume 證據檔 §L-3.30。
    """

    def setUp(self) -> None:
        self.tmp = _tmpdir(self, "r81-alert-")
        self.plan = self.tmp / "plan.md"
        self.plan.write_text("# 可重啟點任務書\n", encoding="utf-8", newline="\n")
        self.note = self.tmp / "AUTOSDD_ATTENTION.md"
        self.log = self.tmp / "trail.jsonl"
        self.removed: list[str] = []
        self.notified: list[tuple[str, str]] = []
        self.registered: list[str] = []
        self._swap(escalation, "note_path", lambda: self.note)
        self._swap(escalation, "fanout_path", lambda sid: self.tmp / f"fanout_{sid}.json")
        self._swap(escalation, "notify", self._notify)
        # 🔴 殘骸回收的掃描面導進沙箱：production 掃的是系統暫存，而一支會真的去刪開發者
        # `%TEMP%` 的單元測試，就是把驗證載具做成了副作用來源（本 repo 對此有判例）。
        real_gc = escalation.gc_plans
        self._swap(escalation, "gc_plans",
                   lambda current=None, age=escalation.PLAN_GC_AGE_SECONDS, root=None:
                   real_gc(current, age, self.tmp))
        self._swap(planner, "endurance_log_path", lambda plan: self.log)
        self._swap(planner, "_schtasks_remove", self._remove)
        # 🔴 排程註冊必須被攔下來：這一組測試若真的去建 schtasks，它就成了一支會在
        # 開發者機器上留下垃圾工作、且在 CI（Linux）上必紅的測試。攔下來同時也讓
        # 「有沒有排程」變成一個**可斷言的值**——這正是缺口 A 要分辨的那件事。
        self._swap(planner, "_register_and_record", self._register)

    def _swap(self, module: object, name: str, value: object) -> None:
        old = getattr(module, name)
        setattr(module, name, value)
        self.addCleanup(setattr, module, name, old)

    def _notify(self, title: str, body: str) -> int:
        self.notified.append((title, body))
        return 0

    def _remove(self, task: str) -> int:
        self.removed.append(task)
        return 0

    def _register(self, plan: Path, state: dict, at: object, tick: str) -> tuple[int, str]:
        self.registered.append(str(at))
        state["next_run_time"] = "FAKE-NEXT-RUN"
        return 0, "FAKE-NEXT-RUN"

    def _tick(self, transcript: Path) -> int:
        planner.write_relay(self.plan, {
            **RelayStateTest.GOOD, "kind": "sentinel", "reset_source": "operator",
            "reset_at": "", "plan_path": str(self.plan), "task_name": "T_R81",
            "session_id": transcript.stem, "transcript": str(transcript),
            "log_path": str(self.log)})
        # 注入確定性假後端（同 `SentinelDecisionTest._tick` 的藥方）；R115 立案沿革 round-label-ok
        # 已搬至 CrossPlatform_R127_Guard_Prose_Migration.md〈SpendLimitReachesAHumanTest._tick〉。
        with unittest.mock.patch.object(sb, "select",
                                        return_value=_StatefulFakeSchedulerBackend()):
            return planner._sentinel_tick(planner.build_parser().parse_args(
                ["--sentinel-tick", "--plan", str(self.plan)]))

    def _rows(self) -> list[dict]:
        return [json.loads(line) for line
                in self.log.read_text(encoding="utf-8").splitlines() if line.strip()]

    def _dead_agent(self, transcript: Path, run: str = "wf_zzz") -> None:
        """在該 session 底下種一個**被撞線打死的扇出 agent**（＝「有東西要救」）。"""
        agent = (transcript.with_suffix("") / "subagents" / "workflows" / run
                 / "agent-dead.jsonl")
        agent.parent.mkdir(parents=True, exist_ok=True)
        agent.write_text(UnhandledLimitDetectionTest._limit(
            "2026-08-07T00:44:01.000Z", _REAL_SESSION_LIMIT) + "\n",
            encoding="utf-8", newline="\n")

    def test_a_monthly_spend_limit_alerts_a_human_and_never_schedules(self) -> None:
        """等不到的那一條線：**不排程**（等到天亮它還是滿的）＋ 真的把人叫來。
        R82／HELM-01 收緊敲人門檻＝「有未處理撞線 且 有扇出待救」；零打擾那一半由
        `test_a_spend_limit_with_nothing_to_rescue_never_taps_a_human` 守。
        立案全文＝Resume 證據檔 §L-4.27。
        """
        transcript = _quota_transcript(self.tmp / "sid_spend.jsonl", _REAL_SPEND_LIMIT)
        self._dead_agent(transcript)
        rc = self._tick(transcript)
        self.assertEqual(rc, 1)
        self.assertEqual(self.registered, [],
                         "月度支出上限被排了一支永遠不會成功的工作 ⇒ 協定在一個永遠不會"
                         "變的狀態上空轉，而痕跡看起來一切正常")
        self.assertTrue(self.note.is_file(), "「叫人」沒有留下任何人看得到的載體")
        body = self.note.read_text(encoding="utf-8")
        self.assertIn(escalation.USAGE_URL, body, "紙上沒寫唯一能讓額度回來的那個動作")
        self.assertIn("排程等待對它無效", body, "紙上沒說清楚「等」對這一類是錯的動作")
        self.assertEqual(len(self.notified), 1, "只寫了紙、沒有敲人——人不在電腦前就永遠不知道")
        self.assertEqual(self.removed, ["T_R81"], "終態沒有把排程收掉（會留下過期事實）")

    def test_a_spend_limit_with_nothing_to_rescue_never_taps_a_human(self) -> None:
        """🔴 HELM-01 的合取項②：撞線是真的，但**沒有任何扇出在等人救** ⇒ 只寫紙、不敲。

        鑑別力全在這裡：把上一條的綠拿到手最省事的方法就是「一律敲」，而那正是使用者
        三度回報的那個行為。兩條合起來才釘得住「敲人＝有未處理撞線 **且** 有扇出待救」。
        """
        rc = self._tick(_quota_transcript(self.tmp / "sid_spend.jsonl", _REAL_SPEND_LIMIT))
        self.assertEqual(rc, 1, "終態語意不變：這一條仍然是「人不來就過不去」")
        self.assertTrue(self.note.is_file(), "沒有東西要救不等於不用留紙——紙是零打擾的")
        self.assertEqual(self.notified, [],
                         "沒有任何扇出在等人救，卻仍然主動敲了人 ⇒ 這正是 HELM-01 的形態")
        told = [row for row in self._rows() if "notify_rc" in row]
        self.assertEqual(told[-1]["notify_rc"], escalation.NOTIFY_NO_RESCUE_RC,
                         "痕跡裡讀不出「這一次刻意沒敲」與「敲了但失敗」的差別")

    def test_a_session_that_never_wrote_a_transcript_disarms_in_silence(self) -> None:
        """🔴 **HELM-01 本體**：session 沒留下逐字稿是常態，不是哨兵失明——舊實作把兩者
        混為一談，正常結束換來模態彈窗。本條釘住四件事：靜默／不留紙／排程仍要收掉／
        理由句子仍與「正常下班」分得開。立案敘事見證據檔 §I-16。
        """
        missing = self.tmp / "sid_never_started.jsonl"
        self.assertFalse(missing.exists(), "語料自檢：這支逐字稿必須真的不存在")
        rc = self._tick(missing)
        self.assertEqual(rc, 0, "正常結束的 session 讓哨兵回了非零 rc（＝被當成故障）")
        self.assertEqual(self.notified, [], "🔴 逐字稿不存在竟然敲了人 ⇒ HELM-01 復發")
        self.assertFalse(self.note.is_file(), "🔴 逐字稿不存在竟然留了一張「需要你動手」")
        self.assertEqual(self.removed, ["T_R81"], "沒收掉排程 ⇒ 這支哨兵會一直醒來重演")
        decided = [row for row in self._rows() if row.get("event") == "sentinel_decided"]
        self.assertEqual(decided[-1]["action"], "disarm")
        self.assertIn("從來沒有被建立出來", decided[-1]["reason"],
                      "與「工作已結束」共用同一句理由 ⇒ 瞎掉的哨兵與正常下班的哨兵同形")
        self.assertNotIn("叫人", decided[-1]["reason"].removesuffix("不叫人"))

    def test_the_silent_disarm_takes_its_own_plan_file_with_it(self) -> None:
        """殘骸：`%TEMP%` 開場實測 26 份 `autosdd_resume_plan_*.md`，沒有人負責收。

        每一份都對應一支已經下班（或從來沒開始）的哨兵 ⇒ 下一個人用 `Get-ChildItem`
        看 `%TEMP%` 時拿到的是一堆過期事實（本 repo 對「查詢載具給出過期事實」有判例）。
        """
        self._tick(self.tmp / "sid_never_started.jsonl")
        self.assertFalse(self.plan.is_file(), "終態沒有把自己的任務書收掉 ⇒ 殘骸繼續累積")
        gone = [row for row in self._rows() if "gc_plans" in row]
        self.assertTrue(gone and gone[-1]["gc_plans"] >= 1, "痕跡裡看不出收了幾份")

    def test_the_audit_trail_can_tell_alerted_from_never_alerted(self) -> None:
        """🔴 通知的失效是**靜默**的：沒有人會因為「沒收到通知」而去查。

        所以 rc 必須落在稽核痕跡上——這是本協定「觸發了但失敗 vs 根本沒觸發」那條
        既有紀律在通知這一層的形態。少了它，`notify` 回 127（這台機器上沒有那條管道）
        與「通知成功」在事後完全分不出來。
        """
        self._tick(_quota_transcript(self.tmp / "sid_spend.jsonl", _REAL_SPEND_LIMIT))
        told = [row for row in self._rows() if "notify_rc" in row]
        self.assertTrue(told, "痕跡裡看不出叫過人沒有")
        self.assertEqual(told[-1]["note"], str(self.note))
        self.assertTrue(told[-1]["note_written"], "紙沒寫成功卻沒有留下這個事實")

    def test_the_hit_path_really_records_the_fanout_casualties(self) -> None:
        """🔴 缺口 B 的**接線**（判定層綠不代表接上了電——R77『機制蓋好沒接電』第三次
        復發就是這個形態）。這一條走真的 `_sentinel_tick`，證明扇出清單是在**撞線的那
        一次醒來**被寫出來的，而不是只有直接呼叫函式庫時才會發生。
        """
        transcript = self.tmp / "sid_spend.jsonl"
        _quota_transcript(transcript, _REAL_SPEND_LIMIT)
        agent = (transcript.with_suffix("") / "subagents" / "workflows" / "wf_zzz"
                 / "agent-dead.jsonl")
        agent.parent.mkdir(parents=True, exist_ok=True)
        agent.write_text(UnhandledLimitDetectionTest._limit(
            "2026-08-07T00:44:01.000Z", _REAL_SESSION_LIMIT) + "\n",
            encoding="utf-8", newline="\n")
        self._tick(transcript)
        decided = [row for row in self._rows() if row.get("event") == "sentinel_decided"]
        self.assertEqual(decided[-1]["runs"], ["wf_zzz"],
                         "撞線那一次醒來沒有把扇出死者記下來 ⇒ 清單只存在於單元測試裡")
        self.assertEqual(decided[-1]["dead_agents"], 1)
        self.assertTrue(Path(decided[-1]["fanout"]).is_file())

    def test_a_session_limit_still_takes_the_scheduling_branch(self) -> None:
        """🔴 控制組（不得回歸）：等得到的那一條線必須**還是**排程，而且不打擾人
        （「兩類都叫人」會讓上面兩條全綠而護欄被關掉）。語料刻意不帶 `(Asia/Taipei)`
        後綴——時區框架跨平台分岔的 act 實跑判例全文＝Resume 證據檔 §L-4.22。
        """
        soon = datetime.now().astimezone() + timedelta(minutes=45)
        hour = soon.hour % 12 or 12
        text = (f"You've hit your session limit · resets "
                f"{hour}:{soon.minute:02d}{'pm' if soon.hour >= 12 else 'am'}")
        transcript = self.tmp / "sid_session.jsonl"
        transcript.write_text(
            UnhandledLimitDetectionTest._ok("2000-01-01T00:00:00Z") + "\n"
            + json.dumps({"type": "assistant",
                          "timestamp": datetime.now(UTC).isoformat(
                              timespec="milliseconds").replace("+00:00", "Z"),
                          "message": {"model": guard.SYNTHETIC_MODEL,
                                      "content": [{"text": text}]}}) + "\n",
            encoding="utf-8", newline="\n")
        self.assertEqual(self._tick(transcript), 0)
        self.assertEqual(len(self.registered), 1, "可等待的撞線沒有被排程 ⇒ 協定的主線壞了")
        self.assertFalse(self.note.is_file(), "普通的 session 撞線也去騷擾人")
        self.assertEqual(self.notified, [], "普通的 session 撞線也敲了桌面通知")


class FanoutCasualtyRecordTest(unittest.TestCase):
    """WHY 全文搬至 CrossPlatform_Guard_Line_History.md〈R115 round-label-ok
    cbg FanoutCasualtyRecordTest WHY〉節。"""

    def setUp(self) -> None:
        self.tmp = _tmpdir(self, "r81-fanout-")
        self.main = self.tmp / "sid.jsonl"
        self.main.write_text(UnhandledLimitDetectionTest._ok("2026-08-07T18:00:00Z") + "\n",
                             encoding="utf-8", newline="\n")
        self.out = self.tmp / "fanout.json"
        old = escalation.fanout_path
        escalation.fanout_path = lambda sid: self.out
        self.addCleanup(setattr, escalation, "fanout_path", old)

    def _agent(self, run: str, name: str, lines: list[str]) -> Path:
        path = self.main.with_suffix("") / "subagents" / "workflows" / run / f"{name}.jsonl"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
        return path

    def _script(self, run: str, workflow: str) -> None:
        folder = self.main.with_suffix("") / "workflows" / "scripts"
        folder.mkdir(parents=True, exist_ok=True)
        (folder / f"{workflow}-{run}.js").write_text("//", encoding="utf-8", newline="\n")

    @staticmethod
    def _hit() -> dict:
        return {"kind": guard.LIMIT_SESSION, "timestamp": "2026-08-07T18:36:53Z",
                "text": _REAL_SESSION_LIMIT}

    def test_a_dead_agent_is_attributed_to_its_run_and_workflow(self) -> None:
        """核心：撞線那一刻，`runId` 與未完成的 agent 集合真的被寫到磁碟上。"""
        self._agent("wf_abc", "agent-dead",
                    [UnhandledLimitDetectionTest._limit("2026-08-07T18:36:53Z",
                                                        _REAL_SESSION_LIMIT)])
        self._script("wf_abc", "r81-scan")
        audit = escalation.snapshot_fanout(self.main, self._hit())
        self.assertEqual(audit["runs"], ["wf_abc"])
        self.assertEqual(audit["dead_agents"], 1)
        record = json.loads(self.out.read_text(encoding="utf-8"))
        self.assertEqual(record["runs"][0]["workflow"], "r81-scan",
                         "只記了 runId 沒記 workflow 名 ⇒ 人拿到一串亂碼，重派不了")
        self.assertEqual(record["runs"][0]["dead"][0]["agent"], "agent-dead")

    def test_a_finished_agent_is_not_listed(self) -> None:
        """鑑別力：不是「把整個 run 都算成死者」拿到上面那條綠。

        撞線之後**自己這支檔裡**還有成功回應 ⇒ 它活過來了，不該進重派清單。
        """
        self._agent("wf_abc", "agent-alive",
                    [UnhandledLimitDetectionTest._limit("2026-08-07T18:36:53Z",
                                                        _REAL_SESSION_LIMIT),
                     UnhandledLimitDetectionTest._ok("2026-08-07T18:40:00Z")])
        self.assertEqual(escalation.snapshot_fanout(self.main, self._hit()), {})
        self.assertFalse(self.out.exists(), "沒有死者卻仍寫出一份空清單")

    def test_the_same_file_criterion_is_deliberate_not_a_copy_of_the_global_one(self) -> None:
        """🔴 這一條釘住的是「為什麼判準不一樣」，不是行為（Rule 9）。

        全域復原證據問「帳號通不通」、同檔證據問「這一個 agent 死了沒」——兩個問題
        各自要各自的判準（R80 假陽性 81.3% 的量測與反向論證全文＝Resume 證據檔
        §L-4.23）。改成沿用全域判準時本條會紅：死掉的 agent 不因別人活過來就復活。
        """
        self._agent("wf_abc", "agent-dead",
                    [UnhandledLimitDetectionTest._limit("2026-08-07T18:36:53Z",
                                                        _REAL_SESSION_LIMIT)])
        self.main.write_text(
            UnhandledLimitDetectionTest._ok("2026-08-07T18:00:00Z") + "\n"
            + UnhandledLimitDetectionTest._ok("2026-08-07T23:00:00Z") + "\n",
            encoding="utf-8", newline="\n")
        self.assertIsNone(guard.unhandled_limit_event(self.main),
                          "控制組：以全域證據看，這個 session 已經復原了")
        self.assertEqual(escalation.snapshot_fanout(self.main, self._hit())["dead_agents"], 1,
                         "session 復原就把死掉的扇出從清單上抹掉 ⇒ 沒有人會再去重派它們")

    def test_the_run_is_found_from_the_live_layout_not_the_end_of_run_summary(self) -> None:
        """🔴 R81 當回合實查：`<sid>/workflows/wf_<runId>.json`（run 的總結）**只有跑完
        才寫**——活體 run 的 `workflows/` 底下只有 `scripts/`。撞線發生在**跑到一半**，
        所以判準若走那支 json，在唯一需要它的時刻永遠是空的。本條釘住「沒有那支 json
        也找得到 run」。
        """
        self._agent("wf_live", "agent-dead",
                    [UnhandledLimitDetectionTest._limit("2026-08-07T18:36:53Z",
                                                        _REAL_SESSION_LIMIT)])
        self.assertFalse((self.main.with_suffix("") / "workflows" / "wf_live.json").exists())
        self.assertEqual(escalation.snapshot_fanout(self.main, self._hit())["runs"],
                         ["wf_live"])

    def test_the_patrol_path_touches_nothing(self) -> None:
        """成本閘：沒有撞線就零 I/O。哨兵 99% 的醒來走這一支，它必須比免費還便宜。"""
        self._agent("wf_abc", "agent-dead",
                    [UnhandledLimitDetectionTest._limit("2026-08-07T18:36:53Z",
                                                        _REAL_SESSION_LIMIT)])
        self.assertEqual(escalation.snapshot_fanout(self.main, None), {})
        self.assertFalse(self.out.exists())

    def test_the_record_states_when_resume_from_run_id_is_invalid(self) -> None:
        """🔴 誠實劃界寫進**產物本身**，不是只寫在註解裡——且措辭要是**現行**的。
        史料搬至 CrossPlatform_R189_SessionGate_Family_Lock_Audit_Evidence.md〈九-F〉§43。"""
        self._agent("wf_abc", "agent-dead",
                    [UnhandledLimitDetectionTest._limit("2026-08-07T18:36:53Z",
                                                        _REAL_SESSION_LIMIT)])
        escalation.snapshot_fanout(self.main, self._hit())
        hint = " ".join(json.loads(self.out.read_text(encoding="utf-8"))["how_to_resume"])
        self.assertIn("resumeFromRunId", hint)
        self.assertIn("-p -r", hint, "沒寫出「-p -r 續跑」這條路 ⇒ 讀的人以為只有人按得下")
        self.assertIn("待實測", hint, "前提未標「待實測」＝把未驗宣稱寫成事實")
        self.assertNotIn("同 session only", hint, "stale 措辭仍在產物裡（DEF-200-270 ⑤）")

    def test_workflow_runs_matches_script_to_run_dir_when_run_id_has_a_hyphen(self) -> None:
        """DEF-200-270 實作 bug：runId 自帶連字號（`wf_67d8d57c-076`，2026-09-05 實跡），
        `js.stem.rpartition("-")` 對 `resource-reclamation-design-wf_67d8d57c-076.js`
        切出 `run="076"` ⇒ 對不上目錄名 ⇒ `workflow`／scriptPath 結構上永遠帶不出去。"""
        self._agent("wf_67d8d57c-076", "agent-dead",
                    [UnhandledLimitDetectionTest._limit("2026-08-07T18:36:53Z",
                                                        _REAL_SESSION_LIMIT)])
        self._script("wf_67d8d57c-076", "resource-reclamation-design")
        escalation.snapshot_fanout(self.main, self._hit())
        run = json.loads(self.out.read_text(encoding="utf-8"))["runs"][0]
        self.assertEqual(run["workflow"], "resource-reclamation-design")
        self.assertTrue(run.get("script_path", "").endswith(
            "resource-reclamation-design-wf_67d8d57c-076.js"), run)

    def _journal(self, run: str, rows: list[tuple[str, str]]) -> None:
        folder = self.main.with_suffix("") / "subagents" / "workflows" / run
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "journal.jsonl").write_text(
            "".join(json.dumps({"type": t, "key": k, "agentId": "a" + k}) + "\n"
                    for t, k in rows), encoding="utf-8", newline="\n")

    def test_fanout_marks_a_run_with_started_minus_result_as_resume_ready(self) -> None:
        """DEF-200-270：完成判準＝journal.jsonl 以 key 去重後 `started ∖ result ≠ ∅`
        （本案 59/19/40）；`wf_<runId>.json` 的 `status` **不可**當判準（該檔實測
        `status="completed"` 而 40 個 agent 失敗）。每個 run 要帶 scriptPath／計數／
        `resume_ready`／可直接貼的 `resume_call`。"""
        self._agent("wf_r-1", "agent-dead",
                    [UnhandledLimitDetectionTest._limit("2026-08-07T18:36:53Z",
                                                        _REAL_SESSION_LIMIT)])
        self._script("wf_r-1", "scan")
        self._journal("wf_r-1", [("started", "k1"), ("started", "k2"), ("started", "k3"),
                                 ("started", "k1"), ("result", "k1"), ("failed", "k2"),
                                 ("failed", "k3"), ("failed", "k2")])
        (self.main.with_suffix("") / "workflows" / "wf_r-1.json").write_text(
            '{"status":"completed"}', encoding="utf-8")
        escalation.snapshot_fanout(self.main, self._hit())
        run = json.loads(self.out.read_text(encoding="utf-8"))["runs"][0]
        self.assertEqual(run["journal"], {"started": 3, "result": 1, "failed": 2,
                                          "unfinished": 2})
        self.assertIs(run["resume_ready"], True, "status=completed 的假完成蓋掉了 40 個失敗")
        self.assertIn("resumeFromRunId", run["resume_call"])
        self.assertIn("wf_r-1", run["resume_call"])
        self.assertIn("scan-wf_r-1.js", run["resume_call"])

    def test_a_run_whose_journal_is_complete_is_not_resume_ready(self) -> None:
        """控制組：started 全數有 result ⇒ 不重跑（cache 回放也不必發動）。"""
        self._agent("wf_done", "agent-dead",
                    [UnhandledLimitDetectionTest._limit("2026-08-07T18:36:53Z",
                                                        _REAL_SESSION_LIMIT)])
        self._script("wf_done", "scan")
        self._journal("wf_done", [("started", "k1"), ("result", "k1")])
        escalation.snapshot_fanout(self.main, self._hit())
        run = json.loads(self.out.read_text(encoding="utf-8"))["runs"][0]
        self.assertIs(run["resume_ready"], False)
        self.assertEqual(run["resume_call"], "")

    def test_the_resume_prompt_never_names_a_workflow_resume_call(self) -> None:
        """🔴 2026-09-07 掌舵者裁決：**續跑 prompt 完全不注入 Workflow 續跑提示**（連
        gated 注入也移除）。三段沿革（DEF-200-270③ 無條件注入 → 2026-09-05 gated →
        2026-09-07 連 gate 一起拆）全文搬至 CrossPlatform_R151_Guard_Prose_Migration.md
        〈test_the_resume_prompt_never_names_a_workflow_resume_call〉節。fanout 清單
        （`resume_call` 欄）仍然照寫，那是給人／給模型自己讀的磁碟事實，不是 prompt 注入。
        鑑別力：本條與 `test_the_resume_prompt_is_unchanged_without_a_fanout_record` 不同
        ——那支是「沒有清單」的控制組，本支是「清單**有** resume_ready 的 run」仍不注入，
        把注入邏輯加回來（無條件或 gated 皆然）當場紅。"""
        self.out.write_text(json.dumps({
            "schema": "autosdd.fanout.v1", "session_id": "sid",
            "runs": [{"run_id": "wf_r-1", "resume_ready": True,
                      "resume_call": 'Workflow({scriptPath: "/x/scan-wf_r-1.js", '
                                     'resumeFromRunId: "wf_r-1"})'},
                     {"run_id": "wf_done", "resume_ready": False, "resume_call": ""}]}),
            encoding="utf-8")
        argv = resume_route.resume_argv("claude", "sid", "讀 plan，照它第 3 節做.", self.tmp)
        self.assertEqual(argv[4], "讀 plan，照它第 3 節做.",
                         f"續跑 prompt 被塞了 fan-out 提示：{argv[4]!r}")
        self.assertNotIn("resumeFromRunId", argv[4])
        self.assertNotIn("Workflow(", argv[4])
        self.assertEqual(argv[5], "--permission-mode", "prompt 之後的 argv 形狀被動到了")
        # 注入函式本體也必須不存在——留著一支沒人呼叫的 `workflow_resume_hint()` 等於
        # 把禍首擺在手邊，下一個人接線回去時本檔上面那幾條斷言未必跑得到那條新路。
        self.assertFalse(hasattr(resume_route, "workflow_resume_hint"),
                         "resume_route.workflow_resume_hint() 還在——注入邏輯應整支移除")

    def test_the_resume_prompt_is_unchanged_without_a_fanout_record(self) -> None:
        """控制組：沒有 fanout 清單（99% 的續跑）⇒ prompt 一個字都不多。"""
        self.assertFalse(self.out.exists())
        argv = resume_route.resume_argv("claude", "sid", "讀 plan，照它第 3 節做。", self.tmp)
        self.assertEqual(argv[4], "讀 plan，照它第 3 節做。")


class ControllerIdlePrepareWatchTest(unittest.TestCase):
    """WHY 全文搬至 CrossPlatform_Guard_Line_History.md〈R115 round-label-ok
    cbg ControllerIdlePrepareWatchTest WHY〉節。"""

    def setUp(self) -> None:
        self.tmp = _tmpdir(self, "idle-prepare-")
        self.transcript = self.tmp / "sid.jsonl"
        self.notified: list[tuple[str, str]] = []

    def _write(self, records: list[dict]) -> None:
        self.transcript.write_text(
            "\n".join(json.dumps(r) for r in records) + "\n", encoding="utf-8", newline="\n")

    def _notify(self, title: str, body: str) -> int:
        self.notified.append((title, body))
        return 0

    def test_b1_idle_seconds_come_only_from_the_main_transcripts_last_event(self) -> None:
        """B1：閒置秒數只讀**主**逐字稿最後一筆 assistant／tool_use，不含 subagent。

        紅綠自證：subagent 塞一筆比主逐字稿新很多的事件；判準若誤讀了 subagent，
        算出來的閒置秒數會比預期小很多（甚至變負值），本條斷言會抓到。
        """
        base = datetime(2026, 8, 9, 10, 0, 0, tzinfo=UTC)
        self._write([
            {"type": "user", "timestamp": base.isoformat().replace("+00:00", "Z")},
            {"type": "assistant",
             "timestamp": (base + timedelta(seconds=100)).isoformat().replace("+00:00", "Z"),
             "message": {"model": "claude-opus-5"}},
        ])
        sub = self.transcript.with_suffix("") / "subagents" / "agent-x.jsonl"
        sub.parent.mkdir(parents=True, exist_ok=True)
        sub.write_text(json.dumps({
            "type": "assistant",
            "timestamp": (base + timedelta(seconds=5000)).isoformat().replace("+00:00", "Z"),
            "message": {"model": "claude-opus-5"}}) + "\n", encoding="utf-8", newline="\n")
        now = (base + timedelta(seconds=400)).timestamp()
        idle = escalation._main_transcript_idle_seconds(self.transcript, now)
        self.assertEqual(idle, 300.0, "混進了 subagent 較新的事件，或算錯了差")

    def test_b1_a_tool_use_record_also_counts_as_activity(self) -> None:
        """PRD 逐字寫『type=assistant／type=tool_use』——後者不得被判準漏掉。"""
        base = datetime(2026, 8, 9, 10, 0, 0, tzinfo=UTC)
        self._write([{"type": "tool_use", "timestamp": base.isoformat().replace("+00:00", "Z")}])
        now = (base + timedelta(seconds=42)).timestamp()
        self.assertEqual(escalation._main_transcript_idle_seconds(self.transcript, now), 42.0)

    def test_b1_no_recognisable_event_returns_none(self) -> None:
        """量不到必須回 `None`，不得偽裝成 0（量不到 ≠ 量到零，本 repo 通篇的紀律）。"""
        self._write([{"type": "system", "timestamp": "2026-08-09T10:00:00Z"}])
        self.assertIsNone(escalation._main_transcript_idle_seconds(self.transcript, time.time()))

    def test_b2_not_yet_idle_never_touches_the_quota_cache(self) -> None:
        """B2 紅綠自證的前半：閒置門檻沒到就不取判決、不通知——分支開關本身（QVD C15）。"""
        base = datetime(2026, 8, 9, 10, 0, 0, tzinfo=UTC)
        self._write([{"type": "assistant", "timestamp": base.isoformat().replace("+00:00", "Z"),
                      "message": {"model": "claude-opus-5"}}])
        now = base + timedelta(seconds=10)
        rule = unittest.mock.Mock()
        audit = escalation._idle_prepare_watch(self.transcript, now, idle_threshold=900, rule=rule)
        rule.assert_not_called()
        self.assertNotIn("prepare_notify_rc", audit)

    def _ruling(self, action: str):
        return __import__("types").SimpleNamespace(action=action, reason=f"判決 {action}",
                                     line=lambda: f"QUOTA_VERDICT={action} acct=none")

    def test_b2_idle_and_prepare_band_notifies_without_writing_a_plan_skeleton(self) -> None:
        """B2 紅綠自證的後半：閒置＋判決 WAIT_RESET／PARK（短窗進準備帶）⇒ 通知；且**不**寫任務書
        骨架（同 R-4.5.6-3 單檔雙寫者禁令的精神）。QVD C15：改讀注入的單一判決。"""
        base = datetime(2026, 8, 9, 10, 0, 0, tzinfo=UTC)
        self._write([{"type": "assistant", "timestamp": base.isoformat().replace("+00:00", "Z"),
                      "message": {"model": "claude-opus-5"}}])
        now = (base + timedelta(seconds=1000)).replace(tzinfo=UTC)
        for action in ("WAIT_RESET", "PARK"):
            with unittest.mock.patch.object(escalation, "notify", side_effect=self._notify):
                audit = escalation._idle_prepare_watch(
                    self.transcript, now, idle_threshold=900,
                    rule=lambda _n, a=action: self._ruling(a))
            self.assertEqual(audit["quota_action"], action)
        self.assertEqual(len(self.notified), 2, "判決進準備帶卻沒敲桌面通知")
        self.assertFalse(list(self.tmp.glob(f"{guard.PLAN_PREFIX}*.md")),
                         "R-4.5.7-2 明文不得寫任務書骨架，這裡卻寫出一份")

    def test_b2_halt_band_does_not_fire_the_prepare_notice(self) -> None:
        """分支開關的另一半：HALT_WEEKLY／CONTINUE／NODISPATCH 都不是『即將見底』的預防性通道
        （halt 由 §4.5.6 的重啟任務書骨架接手，兩個語意不得互相覆寫）。"""
        base = datetime(2026, 8, 9, 10, 0, 0, tzinfo=UTC)
        self._write([{"type": "assistant", "timestamp": base.isoformat().replace("+00:00", "Z"),
                      "message": {"model": "claude-opus-5"}}])
        now = (base + timedelta(seconds=1000)).replace(tzinfo=UTC)
        for action in ("HALT_WEEKLY", "CONTINUE", "NODISPATCH"):
            with unittest.mock.patch.object(escalation, "notify", side_effect=self._notify):
                escalation._idle_prepare_watch(self.transcript, now, idle_threshold=900,
                                               rule=lambda _n, a=action: self._ruling(a))
        self.assertEqual(self.notified, [], "非準備帶判決卻仍發了『即將見底』的預防性提醒")

def _fresh_transcript(tmp: Path, name: str, age: float = 5.0) -> Path:
    """一支剛剛才動過的逐字稿（最後一筆 assistant 事件＝現在往前 `age` 秒，預設 5 秒）。
    史料搬至 CrossPlatform_R189_SessionGate_Family_Lock_Audit_Evidence.md〈九-F〉§44。"""
    path = tmp / name
    path.write_text(json.dumps({
        "type": "assistant",
        "timestamp": (datetime.now(UTC) - timedelta(seconds=age)).isoformat().replace(
            "+00:00", "Z"),
        "message": {"model": "claude-opus-5", "usage": {"input_tokens": 1}}}) + "\n",
        encoding="utf-8", newline="\n")
    return path


@_HEADLESS_ON
class PatrolNoticeIsDesktopNotHookTest(unittest.TestCase):
    """B3（整合測試）：預防性提醒必須從**巡邏行程**（`_sentinel_tick`）本身觸發，
    不依賴任何 hook（Pre/PostToolUse）事件——本測試從頭到尾只呼叫 `_sentinel_tick`，
    一次 hook 都沒有叫到，`notify()` 卻仍被觸發，證明送達不靠『主控下一次工具呼叫』。
    """

    def test_the_prepare_notice_fires_from_the_patrol_tick_alone(self) -> None:
        tmp = _tmpdir(self, "b3-patrol-")
        live = _fresh_transcript(tmp, "sess-b3.jsonl", age=1000.0)  # 主控已閒置 >900s、仍未滿 6h
        task = "AutoSDD_Sentinel_sess-b3"
        plan = tmp / f"{guard.PLAN_PREFIX}sess-b3.md"
        plan.write_text("# 任務書\n", encoding="utf-8", newline="\n")
        planner.write_relay(plan, {**RelayStateTest.GOOD, "kind": "sentinel",
                                   "session_id": "sess-b3", "plan_path": str(plan),
                                   "reset_source": "operator", "reset_at": "",
                                   "task_name": task, "transcript": str(live)})
        notified: list[tuple[str, str]] = []
        # QVD C15（WP-QV）：提醒改依單一判決（WAIT_RESET｜PARK）；reset 量不到的短窗讀數判
        # NODISPATCH（F-07，不是「即將見底」通道）⇒ 夾具給真實形狀的 reset（2 小時後 ⇒ PARK）。
        state = quota_policy.QuotaState(
            (quota_policy.Axis("session", 90.0,
                               (datetime.now(UTC) + timedelta(hours=2)).isoformat()),),
            datetime.now(UTC).isoformat(), "test")
        with unittest.mock.patch.object(qg, "read_quota", return_value=state), \
             unittest.mock.patch.object(qg, "policy_env", return_value={}), \
             unittest.mock.patch.object(
                 escalation, "notify",
                 side_effect=lambda t, b: notified.append((t, b)) or 0), \
             unittest.mock.patch.object(sentinel_lifecycle, "sentinel_task_names",
                                        return_value=[task]):
            calls = SentinelDecisionTest()._tick(plan, live, tmp, task)
        self.assertEqual(calls["rc"], 0)
        self.assertEqual(len(notified), 1,
                         "巡邏 tick 讀到 prepare 帶卻沒有透過桌面通道發出提醒")
        self.assertEqual(calls["alert"], [],
                         "B3 走的是 notify() 桌面通道，不該同時觸發 escalation.alert"
                         "（那是撞線／解除族的通道）")


class ArmedDriftSelfHealTest(unittest.TestCase):
    """WHY 全文搬至 CrossPlatform_Guard_Line_History.md〈R115 round-label-ok
    cbg ArmedDriftSelfHealTest WHY〉節。"""

    def _plan_and_state(self, tmp: Path, live: Path, task: str) -> Path:
        plan = tmp / f"{guard.PLAN_PREFIX}{live.stem}.md"
        plan.write_text("# 任務書\n", encoding="utf-8", newline="\n")
        planner.write_relay(plan, {**RelayStateTest.GOOD, "kind": "sentinel",
                                   "session_id": live.stem, "plan_path": str(plan),
                                   "reset_source": "operator", "reset_at": "",
                                   "task_name": task, "transcript": str(live)})
        return plan

    def test_armed_stamp_present_but_scheduler_shows_missing_self_heals(self) -> None:
        """紅綠自證核心：`sentinel_task_names()` 回空清單（漂移）⇒ 自動重新武裝，
        且痕跡檔留下與『巡邏／武裝／自癒（RELAY 版）／解除』互異的事件名。
        """
        tmp = _tmpdir(self, "drift-heal-")
        live = _fresh_transcript(tmp, "sess-drift.jsonl")
        task = "AutoSDD_Sentinel_sess-drift"
        plan = self._plan_and_state(tmp, live, task)
        armed: list[tuple] = []

        class _StubBackend:
            name = "stub"
            credential_key = sb.CRED_KEY_SCHTASKS

            def arm(self, plan_path, t, at_expr, tick, at=None):
                armed.append((plan_path, t, tick))
                return 0, "cred-heal"

            def list_jobs(self, prefix):
                return []  # 排程器查無 ⇒ `_exact_listing(task)`＝[] ⇒ 真漂移

        # §4-1：漂移改由假後端的 `list_jobs`（`_exact_listing` 走它）驅動，不再靠 patch
        # `sentinel_task_names`（`_heal_armed_drift` 已不呼叫它）；§4-2：解 pin 讓自癒重掛
        # 可達（真排程器仍由 `_tick` 注入的假後端擋住）。
        with _sentinel_off_lifted():
            calls = SentinelDecisionTest()._tick(plan, live, tmp, task,
                                                 scheduler=_StubBackend())
        self.assertEqual(calls["rc"], 0)
        self.assertTrue(armed, "armed stamp 有、排程器查無此工作，卻沒有自動重新武裝")
        self.assertEqual(armed[0][1], task)
        log = tmp / f"autosdd_resume_log_{guard.session_id_of(plan)}.jsonl"
        rows = [json.loads(ln) for ln in log.read_text(encoding="utf-8").splitlines()]
        healed = [r for r in rows if r["event"] == "sentinel_armed_drift_healed"]
        self.assertTrue(healed, "沒有留下 sentinel_armed_drift_healed 這一筆互異事件名：" +
                        str([r["event"] for r in rows]))
        self.assertTrue(healed[-1]["armed_drift_healed"])
        self.assertEqual(healed[-1]["task"], task)
        existing_family = {"sentinel_woken", "sentinel_decided", "sentinel_selfhealed",
                           "sentinel_heal_failed", "sentinel_rearmed"}
        self.assertNotIn("sentinel_armed_drift_healed", existing_family,
                         "事件名與既有家族撞名 ⇒ 無法從痕跡分辨這次是不是漂移自癒")

    def test_when_the_scheduler_still_shows_the_task_nothing_is_re_armed(self) -> None:
        """控制組：task 確實還在排程器清單裡 ⇒ 不是漂移，不該多此一舉重新武裝。"""
        tmp = _tmpdir(self, "no-drift-")
        live = _fresh_transcript(tmp, "sess-nodrift.jsonl")
        task = "AutoSDD_Sentinel_sess-nodrift"
        plan = self._plan_and_state(tmp, live, task)
        armed: list[tuple] = []

        class _StubBackend:
            name = "stub"
            credential_key = sb.CRED_KEY_SCHTASKS

            def arm(self, plan_path, t, at_expr, tick, at=None):
                armed.append((plan_path, t, tick))
                return 0, "cred-should-not-happen"

            def list_jobs(self, prefix):
                return [j for j in (task,) if j.startswith(prefix)]  # 確實還在 ⇒ 非漂移

        with _sentinel_off_lifted():  # 解 pin ⇒「不重掛」唯一原因是精確查名判無漂移（非 pin）
            SentinelDecisionTest()._tick(plan, live, tmp, task, scheduler=_StubBackend())
        self.assertEqual(armed, [], "排程器現查確實還在，卻仍觸發了自癒重新武裝")

    def test_unmeasurable_scheduler_listing_is_not_mistaken_for_drift(self) -> None:
        """量不到（`None`）≠ 漂移——載具本身查不到清單時不該誤判成『排程器沒有這支
        工作』而胡亂重新武裝（同 `sentinel_lifecycle.sentinel_task_names()` 既有紀律）。
        """
        tmp = _tmpdir(self, "unmeasurable-")
        live = _fresh_transcript(tmp, "sess-unmeasurable.jsonl")
        task = "AutoSDD_Sentinel_sess-unmeasurable"
        plan = self._plan_and_state(tmp, live, task)
        armed: list[tuple] = []

        class _StubBackend:
            name = "stub"
            credential_key = sb.CRED_KEY_SCHTASKS

            def arm(self, plan_path, t, at_expr, tick, at=None):
                armed.append((plan_path, t, tick))
                return 0, "cred-should-not-happen"

            def list_jobs(self, prefix):
                return None  # 載具量不到（rc≠0）⇒ `_exact_listing`＝None ⇒ 不算漂移

        with _sentinel_off_lifted():  # 解 pin ⇒「不重掛」唯一原因是量不到（非 pin 短路）
            SentinelDecisionTest()._tick(plan, live, tmp, task, scheduler=_StubBackend())
        self.assertEqual(armed, [], "量不到（None）被誤判成漂移而重新武裝")

    def test_v_d2_second_half_a_failed_rearm_clears_the_stamp_and_alerts_loudly(
            self) -> None:
        """V-d2 後半：漂移自癒重掛失敗（rc≠0）此前只記 audit、不清 stamp 不 loud——
        現在補齊與 `relay_machine._rearm_after_stop()` 判準1同型的行為：清 armed
        stamp（供下次 SessionStart 重新評估）＋loud alert。直接呼叫
        `quota_escalation._heal_armed_drift()`（略過整條 `_sentinel_tick` 管線），
        聚焦在這個新分支本身。
        """
        tmp = _tmpdir(self, "drift-fail-")
        session_id = "sess-drift-fail"
        task = f"{sentinel_lifecycle.TASK_PREFIX}{session_id}"
        state = {"task_name": task, "session_id": session_id, "state": "armed",
                 "plan_path": str(tmp / "plan.md")}

        class _FailingArmBackend:
            name = "stub-failing"
            credential_key = sb.CRED_KEY_SCHTASKS

            def arm(self, *_a, **_k):
                return 9, ""

            def list_jobs(self, prefix):
                return []  # 排程器查無 ⇒ `_exact_listing`＝[] ⇒ 真漂移（走重掛失敗分支）

        alert_calls: list[dict] = []
        # §4-2：解 pin 讓重掛路徑可達（否則 pin 短路 ⇒ audit 無 armed_drift_* 欄）。
        with _sentinel_off_lifted(), \
             unittest.mock.patch("tempfile.gettempdir", return_value=str(tmp)), \
             unittest.mock.patch.object(sb, "select", return_value=_FailingArmBackend()), \
             unittest.mock.patch.object(
                 escalation, "alert",
                 side_effect=lambda r, s, *, loud=True, **_:
                     (alert_calls.append({"reason": r, "loud": loud}), {})[1]):
            marker = sentinel_lifecycle_arm.arm_marker_path(session_id)
            marker.write_text("{}", encoding="utf-8")
            audit = escalation._heal_armed_drift(
                state, datetime.now().astimezone(), 900.0, planner.SENTINEL_TICK,
                tmp / "trail.jsonl")
            marker_survived = marker.is_file()
        self.assertFalse(audit["armed_drift_healed"])
        self.assertEqual(audit["armed_drift_rc"], 9)
        self.assertFalse(marker_survived, "重掛失敗沒有清掉 armed stamp marker 檔")
        loud = [c for c in alert_calls if c["loud"]]
        self.assertTrue(loud, f"重掛失敗沒有 loud alert：{alert_calls}")

    def _heal_direct(self, tmp: Path, task: str, backend: object, *, session_id: str = "") -> Path:
        """直呼 `escalation._heal_armed_drift`（略過 `_sentinel_tick` 管線）；回稽核痕跡檔路徑。
        排程後端注入（不碰真排程器）、alert 靜音（不敲桌面）。"""
        log = tmp / "trail.jsonl"
        state = {"task_name": task, "session_id": session_id or task, "state": "armed",
                 "plan_path": str(tmp / "plan.md")}
        with unittest.mock.patch("tempfile.gettempdir", return_value=str(tmp)), \
                unittest.mock.patch.object(sb, "select", return_value=backend), \
                unittest.mock.patch.object(
                    escalation, "alert", side_effect=lambda *a, **k: {}):
            escalation._heal_armed_drift(
                state, datetime.now().astimezone(), 900.0, planner.SENTINEL_TICK, log)
        return log

    def test_a_non_prefixed_label_already_present_is_not_re_armed(self) -> None:
        """§4-1 精確查名（紅綠自證，DEF-200-239 mac 孿生核心）：非哨兵前綴的 label（`T-x`／
        `T-f4b`）真的在排程器裡時，**不得**每 tick 誤判漂移而重掛。修前 `_heal_armed_drift`
        以哨兵前綴 `sentinel_task_names()` 查名 ⇒ `T-x` 結構上永遠 missing ⇒ 每 tick 真 arm
        （＝T-f4b 每次全套重種的自我永續機制）；修後改對 `task` 自己精確查 ⇒ 查得到 ⇒ 不重掛。
        解 pin 以確保「不重掛」的唯一原因是精確查名判無漂移（非 §4-2 pin 短路）。"""
        tmp = _tmpdir(self, "heal-exact-")
        backend = _StatefulFakeSchedulerBackend().seed("T-x")
        with _sentinel_off_lifted():
            self._heal_direct(tmp, "T-x", backend)
        self.assertEqual(backend.arm_calls, [],
                         "非前綴 label 已在排程器裡，卻仍被前綴查名誤判漂移而重掛")

    def test_a_pinned_process_never_re_arms_and_leaves_a_skipped_trace(self) -> None:
        """§4-2 尊重 SENTINEL_OFF（紅綠自證）：真漂移（排程器查無此哨兵）但哨兵被 pin 關掉
        （`setUpModule` 的釘／使用者逃生口）⇒ `_heal_armed_drift` 這條第二接縫（直呼
        `select().arm`，不經 `register_endurance`）**不得**重掛，並落一筆與自癒族互異的
        `sentinel_armed_drift_skipped_pinned` 痕跡。此測試**保留** pin。修前無此護欄 ⇒ 真 arm
        且無 skip 痕跡（紅）；修後 ⇒ 零 arm ＋ skip 痕跡（綠）。"""
        tmp = _tmpdir(self, "heal-pinned-")
        task = f"{sentinel_lifecycle.TASK_PREFIX}sess-pin"
        backend = _StatefulFakeSchedulerBackend()  # 空 ⇒ 精確查名判「漂移」
        self.assertEqual(os.environ.get(guard.SENTINEL_OFF_ENV), "1",
                         "前提：setUpModule 的 SENTINEL_OFF pin 必須在位，否則本測試空轉")
        log = self._heal_direct(tmp, task, backend, session_id="sess-pin")
        self.assertEqual(backend.arm_calls, [],
                         "SENTINEL_OFF 有設，第二接縫卻仍重掛（pin 沒管到 _heal_armed_drift）")
        rows = [json.loads(ln) for ln in log.read_text(encoding="utf-8").splitlines()
                if ln.strip()]
        skipped = [r for r in rows if r["event"] == "sentinel_armed_drift_skipped_pinned"]
        self.assertTrue(skipped, "pin 擋下重掛卻沒留 sentinel_armed_drift_skipped_pinned 痕跡：" +
                        str([r.get("event") for r in rows]))
        self.assertEqual(skipped[-1]["task"], task)


# ═══ P1-2／DEF-200-234：巡邏 tick「主控死亡但背景 agent 有活體」分支（R116 round-label-ok）═══
# 施工圖＝ADR-XPLAT-014 §4（哨兵存活監測框架）＋PRD_Amendment_R112_WakeChain.md
# §3-1 A-4（ownerless_verdict 三值、零侵入心跳、claim_once 節流叫人）。
class OrphanModeWatchTest(unittest.TestCase):
    """紅綠自證：主控死亡＋背景 agent 仍有活體 ⇒ 轉紅（此前無任何機制標記）；
    落地後轉綠（`orphan_agents_detected` 痕跡＋條件解除即清標記）。
    """

    def setUp(self) -> None:
        self.tmp = _tmpdir(self, "orphan-watch-")
        self.transcript = self.tmp / "sid-orphan.jsonl"
        self.log = self.tmp / "trail.jsonl"
        # DEF-200-464：還原原值而非 pop（pop 會把圍籬釘的 TRACE_DIR 一併吃掉）
        trace_env = unittest.mock.patch.dict(
            os.environ, {endurance_env.TRACE_DIR_ENV: str(self.tmp / "traces")})
        trace_env.start()
        self.addCleanup(trace_env.stop)

    def _write_main(self) -> None:
        self.transcript.write_text(json.dumps({
            "type": "assistant", "timestamp": "2026-08-07T18:00:00Z",
            "message": {"model": "claude-opus-5"}}) + "\n", encoding="utf-8", newline="\n")

    def _agent(self, run: str = "wf_live", name: str = "agent-a") -> Path:
        path = (self.transcript.with_suffix("") / "subagents" / "workflows" / run
               / f"{name}.jsonl")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("{}\n", encoding="utf-8", newline="\n")
        return path

    @staticmethod
    def _hit() -> dict:
        return {"kind": guard.LIMIT_SESSION, "timestamp": "x", "text": _REAL_SESSION_LIMIT}

    def test_main_dead_with_a_live_agent_is_flagged_ownerless(self) -> None:
        """核心：主控死亡（撞線未解）且背景 agent mtime 新鮮 ⇒ ownerless，且留痕跡。"""
        self._write_main()
        self._agent()
        now = datetime.now().astimezone()
        state = {"session_id": "sid-orphan"}
        audit = escalation._orphan_watch(self.transcript, self._hit(), now, 900.0,
                                         state, self.log)
        self.assertEqual(audit["ownerless_verdict"], "ownerless")
        self.assertTrue(audit["orphan_agents_detected"])
        self.assertTrue(escalation.orphan_mark_path("sid-orphan").is_file(),
                        "偵測到無主卻沒有留下條件標記 ⇒ 下一巡無從判斷『條件還在不在』")
        rows = [json.loads(ln) for ln in self.log.read_text(encoding="utf-8").splitlines()]
        self.assertTrue(any(r["event"] == "orphan_agents_detected" for r in rows),
                        f"沒有留下 orphan_agents_detected 這一筆——事後無從歸因：{rows}")

    def test_main_alive_is_never_ownerless_even_with_active_agents(self) -> None:
        """控制組：主控沒事（`event=None`）⇒ 無論背景 agent 多活躍都不是無主。"""
        self._write_main()
        self._agent()
        now = datetime.now().astimezone()
        audit = escalation._orphan_watch(self.transcript, None, now, 900.0,
                                         {"session_id": "sid-orphan"}, self.log)
        self.assertNotIn("orphan_agents_detected", audit)

    def test_no_observable_agents_is_unmeasurable_not_owned(self) -> None:
        """量不到 ≠ 無主，但也 ≠ owned——PRD 逐字要求三值不得塌成二值。"""
        self._write_main()
        now = datetime.now().astimezone()
        state = {"session_id": "sid-orphan"}
        audit = escalation._orphan_watch(self.transcript, self._hit(), now, 900.0,
                                         state, self.log)
        self.assertEqual(audit, {}, "量不到活體時留下了斷言——不是 owned 也不是 ownerless")
        self.assertEqual(escalation.ownerless_verdict(True, "unmeasurable"), "unmeasurable")

    def test_condition_clearing_removes_the_mark_and_logs_ownerless_cleared(self) -> None:
        """條件解除 ⇒ 清標記＋`ownerless_cleared`（不留一個永遠不會被清的假閂鎖）。"""
        self._write_main()
        agent = self._agent()
        now = datetime.now().astimezone()
        state = {"session_id": "sid-orphan"}
        escalation._orphan_watch(self.transcript, self._hit(), now, 900.0, state, self.log)
        self.assertTrue(escalation.orphan_mark_path("sid-orphan").is_file())
        stale = time.time() - 1000
        os.utime(agent, (stale, stale))
        audit = escalation._orphan_watch(self.transcript, self._hit(), now, 900.0,
                                         state, self.log)
        self.assertTrue(audit.get("ownerless_cleared"))
        self.assertFalse(escalation.orphan_mark_path("sid-orphan").is_file(),
                         "條件已解除卻留著標記 ⇒ 下次巡邏誤判成仍在無主")
        rows = [json.loads(ln) for ln in self.log.read_text(encoding="utf-8").splitlines()]
        self.assertTrue(any(r["event"] == "ownerless_cleared" for r in rows))

    def test_notify_is_throttled_across_consecutive_patrol_ticks(self) -> None:
        """SD-1：以正式 tick 週期（900s）連跑四巡，節流窗（3600s）內只准敲一次——
        撤 `ORPHAN_NOTIFY_THROTTLE_SECONDS` 改回借用 idle_threshold 本測試當場紅
        （SD 鏡探針實測該形態連續多巡全部重敲）。"""
        self._write_main()
        agent = self._agent()
        state = {"session_id": "sid-orphan"}
        base = datetime.now().astimezone()
        fired = 0
        for i in range(4):
            now = base + timedelta(seconds=900 * i)
            os.utime(agent, (now.timestamp(), now.timestamp()))
            audit = escalation._orphan_watch(self.transcript, self._hit(), now, 900.0,
                                             state, self.log)
            fired += 1 if audit.get("orphan_agents_detected") else 0
        self.assertEqual(fired, 1, "四巡（跨 45 分鐘）內敲了不止一次＝節流失效（SD-1）")

    def test_unmeasurable_keeps_the_mark_and_is_not_cleared(self) -> None:
        """A-2（Architect 鏡承接）：ownerless→unmeasurable 標記必須原樣保留——量不到
        ≠ 條件解除；清標記只准由 owned 觸發（合成注入＝刪光 run 目錄使活體量不到）。"""
        self._write_main()
        self._agent()
        now = datetime.now().astimezone()
        state = {"session_id": "sid-orphan"}
        escalation._orphan_watch(self.transcript, self._hit(), now, 900.0, state, self.log)
        self.assertTrue(escalation.orphan_mark_path("sid-orphan").is_file())
        shutil.rmtree(self.transcript.with_suffix("") / "subagents", ignore_errors=True)
        audit = escalation._orphan_watch(self.transcript, self._hit(), now, 900.0,
                                         state, self.log)
        self.assertEqual(audit.get("ownerless_verdict"), "unmeasurable")
        self.assertNotIn("ownerless_cleared", audit)
        self.assertTrue(escalation.orphan_mark_path("sid-orphan").is_file(),
                        "量不到被當成條件解除清掉標記＝A-2 重現")
        rows = [json.loads(ln) for ln in self.log.read_text(encoding="utf-8").splitlines()]
        self.assertFalse(any(r["event"] == "ownerless_cleared" for r in rows))

    def test_a_failed_loud_notify_is_queued_for_the_next_patrol(self) -> None:
        """投遞失敗不終結條件：`notify()` 失敗時排進 §3-4 補投佇列，不是白白丟掉。

        `queue_notify()` 對 `NOTIFY_ENV` 未設一律短路（見該函式 WHY），本條測的是
        「使用者已開啟桌面通知、但這一次投遞失敗」那個情境，故需顯式開啟。
        """
        notify_env = unittest.mock.patch.dict(os.environ, {escalation.NOTIFY_ENV: "1"})
        notify_env.start()
        self.addCleanup(notify_env.stop)  # DEF-200-464：還原原值而非 pop
        self._write_main()
        self._agent()
        now = datetime.now().astimezone()
        state = {"session_id": "sid-orphan"}
        with unittest.mock.patch.object(escalation, "notify", return_value=127):
            escalation._orphan_watch(self.transcript, self._hit(), now, 900.0, state, self.log)
        items = json.loads(escalation.notify_queue_path().read_text(encoding="utf-8"))
        self.assertEqual(len(items), 1, "偵測到無主但通知失敗，卻沒有落進補投佇列")

    def test_patrol_tick_wiring_flags_ownerless_end_to_end(self) -> None:
        """整合：真的跑一次 `_sentinel_tick`，證明這個分支接上電——不是只有直接呼叫
        函式庫時才會發生（同 R77『機制蓋好沒接電』判例）。
        """
        _quota_transcript(self.transcript, _REAL_SPEND_LIMIT)
        self._agent()
        plan = self.tmp / f"{guard.PLAN_PREFIX}sid-orphan.md"
        plan.write_text("# 任務書\n", encoding="utf-8", newline="\n")
        planner.write_relay(plan, {**RelayStateTest.GOOD, "kind": "sentinel",
                                   "session_id": "sid-orphan", "plan_path": str(plan),
                                   "reset_source": "operator", "reset_at": "",
                                   "task_name": "T-orphan", "transcript": str(self.transcript)})
        SentinelDecisionTest()._tick(plan, self.transcript, self.tmp, "T-orphan")
        log = self.tmp / f"autosdd_resume_log_{guard.session_id_of(plan)}.jsonl"
        rows = [json.loads(ln) for ln in log.read_text(encoding="utf-8").splitlines()]
        decided = [r for r in rows if r.get("event") == "sentinel_decided"]
        self.assertTrue(decided, f"沒有 sentinel_decided 事件：{rows}")
        self.assertTrue(decided[-1].get("orphan_agents_detected"),
                        f"巡邏 tick 真的跑過一輪，卻沒有標記無主：{decided[-1]}")


# ═══ P1-3／DEF-200-236：halt 期通知投遞失敗補投佇列（R116 round-label-ok）═══
# 施工圖＝PRD_Amendment_R112_WakeChain.md §3-4。
# 重現形狀（relay_stopped 樣本）見 CrossPlatform_R115_Debt_Closure.md §4 開閥實彈演練。
class NotifyQueueRedeliveryTest(unittest.TestCase):
    """`alert()` 對『沒有東西要救』的 loud 情境刻意不呼叫 `notify()`，此前那個
    `NOTIFY_NO_RESCUE_RC` 因此永遠沒有第二次機會送達。本類別釘住：入列、下一次
    巡邏重投、送達即止（憑證落地）、逾期／逾次上限一律**出聲**丟棄（不靜默）。
    """

    def setUp(self) -> None:
        self.tmp = _tmpdir(self, "notify-queue-")
        self.log = self.tmp / "trail.jsonl"
        # DEF-200-464：還原原值而非 pop（pop 會把圍籬釘的 TRACE_DIR 一併吃掉）
        trace_env = unittest.mock.patch.dict(
            os.environ, {endurance_env.TRACE_DIR_ENV: str(self.tmp / "traces")})
        trace_env.start()
        self.addCleanup(trace_env.stop)
        # 佇列本身只在使用者**已開啟**桌面通知時才有意義（`queue_notify()` 對 `NOTIFY_ENV`
        # 未設一律短路，免得既有測試把記錄寫進真的 `endurance_env.trace_dir()`）。
        notify_env = unittest.mock.patch.dict(os.environ, {escalation.NOTIFY_ENV: "1"})
        notify_env.start()
        self.addCleanup(notify_env.stop)  # DEF-200-464：還原原值而非 pop

    def _queue_items(self) -> list[dict]:
        path = escalation.notify_queue_path()
        return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else []

    def test_a_deliberately_skipped_notify_is_queued_not_lost(self) -> None:
        """🔴 重現核心：`notify_rc=-2` 此前直接丟掉，現在必須落佇列——這正是實彈演練
        實測到、DEF-200-236 判定不可結案的那一格。
        """
        now = time.time()
        queued = escalation.queue_notify("t", "b", escalation.NOTIFY_NO_RESCUE_RC, now)
        self.assertTrue(queued, "notify_rc=-2 沒有被排進補投佇列 ⇒ R115 §4 的活體重現"
                                "會原樣重演")
        self.assertEqual(len(self._queue_items()), 1)

    def test_the_user_disabled_channel_is_not_queued(self) -> None:
        """控制組：`NOTIFY_OFF_RC` 是使用者**刻意**關掉的管道，不是失敗——排進去會讓
        『預設不敲』的直接指令變成『預設敲三次才放棄』。
        """
        queued = escalation.queue_notify("t", "b", escalation.NOTIFY_OFF_RC, time.time())
        self.assertFalse(queued)
        self.assertEqual(self._queue_items(), [])

    def test_a_delivered_notification_is_never_queued(self) -> None:
        self.assertFalse(escalation.queue_notify("t", "b", 0, time.time()))
        self.assertEqual(self._queue_items(), [])

    def test_the_next_patrol_tick_redelivers_and_leaves_a_credential(self) -> None:
        """巡邏 tick 重投：送達後**落憑證**（`delivered=True`）且**不再重投**（出隊）。"""
        now = time.time()
        escalation.queue_notify("t", "b", escalation.NOTIFY_NO_RESCUE_RC, now)
        with unittest.mock.patch.object(escalation, "notify", return_value=0):
            audit = escalation.redeliver_queued(now + 10, self.log)
        self.assertEqual(audit.get("notify_queue_pending", 0), 0, "送達了卻還留在佇列裡")
        self.assertEqual(self._queue_items(), [], "送達了卻沒有出隊")
        rows = [json.loads(ln) for ln in self.log.read_text(encoding="utf-8").splitlines()]
        redelivered = [r for r in rows if r["event"] == "notify_redelivered"]
        self.assertTrue(redelivered and redelivered[-1]["delivered"] is True,
                        "送達沒有落下 delivered=True 的憑證")
        with unittest.mock.patch.object(escalation, "notify") as spy:
            escalation.redeliver_queued(now + 20, self.log)
        spy.assert_not_called()

    def test_a_failure_stays_queued_for_the_next_patrol_within_ttl(self) -> None:
        """條件在＝每巡必再投：失敗且未逾 TTL／次數上限時原樣留著。"""
        now = time.time()
        escalation.queue_notify("t", "b", 127, now)
        with unittest.mock.patch.object(escalation, "notify", return_value=127):
            audit = escalation.redeliver_queued(now + 10, self.log)
        self.assertEqual(audit.get("notify_queue_pending"), 1, "還沒逾期／逾次卻被丟棄")
        self.assertEqual(len(self._queue_items()), 1)

    def test_ttl_expiry_drops_loudly_not_silently(self) -> None:
        now = time.time()
        escalation.queue_notify("t", "b", 127, now)
        buf = io.StringIO()
        with contextlib.redirect_stderr(buf):
            audit = escalation.redeliver_queued(
                now + escalation.NOTIFY_QUEUE_TTL_SECONDS + 1, self.log)
        self.assertEqual(audit.get("notify_queue_pending", 0), 0)
        self.assertEqual(self._queue_items(), [], "逾期卻沒有出隊")
        self.assertIn("已丟棄", buf.getvalue(), "逾期丟棄卻沒有出聲——與『靜默丟棄』分不開")
        rows = [json.loads(ln) for ln in self.log.read_text(encoding="utf-8").splitlines()]
        self.assertTrue(any(r["event"] == "notify_redelivered" and r.get("dropped") == "ttl"
                           for r in rows))

    def test_repeated_failures_are_dropped_after_the_attempt_cap(self) -> None:
        now = time.time()
        escalation.queue_notify("t", "b", 127, now)
        with unittest.mock.patch.object(escalation, "notify", return_value=127):
            for i in range(escalation.NOTIFY_QUEUE_MAX_ATTEMPTS - 1):
                audit = escalation.redeliver_queued(now + 1 + i, self.log)
                self.assertEqual(audit.get("notify_queue_pending"), 1)
            buf = io.StringIO()
            with contextlib.redirect_stderr(buf):
                final = escalation.redeliver_queued(
                    now + escalation.NOTIFY_QUEUE_MAX_ATTEMPTS, self.log)
        self.assertEqual(final.get("notify_queue_pending", 0), 0)
        self.assertIn("已丟棄", buf.getvalue())

    def test_alert_wires_a_failed_notify_into_the_queue(self) -> None:
        """整合：真的呼叫 `alert()`（不 mock 它自己），證明 §3-4 真的接上電——不是只有
        直接呼叫 `queue_notify()` 時才會發生。重現 §4 的 `relay_stopped` 那句原話。
        """
        state = {"session_id": "sid-alert", "plan_path": str(self.tmp / "plan.md"),
                 "log_path": str(self.log)}
        self.addCleanup(setattr, escalation, "note_path", escalation.note_path)
        escalation.note_path = lambda: self.tmp / "AUTOSDD_ATTENTION.md"
        self.addCleanup(setattr, escalation, "fanout_path", escalation.fanout_path)
        escalation.fanout_path = lambda sid: self.tmp / f"fanout_{sid}.json"
        told = escalation.alert("接力已連續無新進度達停止門檻，停止自動續跑", state, loud=True)
        self.assertEqual(told["notify_rc"], escalation.NOTIFY_NO_RESCUE_RC)
        self.assertTrue(told["notify_queued"], "alert() 的 -2 分支沒有把通知排進補投佇列")
        self.assertEqual(len(self._queue_items()), 1)


class SchedulerBackendNeverTouchesRealSchtasksTest(unittest.TestCase):
    """判準本體住 `tools/lib/schedule_backend.py`。WHY 全文搬至
    CrossPlatform_Guard_Line_History.md〈R115 round-label-ok
    cbg SchedulerBackendNeverTouchesRealSchtasksTest WHY〉節。
    """

    def _plan_and_state(self, tmp: Path, live: Path, task: str = "T-r95") -> Path:
        """重演立案最小條件：狀態塊非終態（`armed`）∧ 有 `task_name`——這兩個條件
        就足以讓 `_heal_armed_drift()` 往下摸到 `schedule_backend.select()`，不需要
        重跑那四支洩漏測試（2050/2066/2088/2105）的完整案例。
        """
        plan = tmp / f"{guard.PLAN_PREFIX}{live.stem}.md"
        plan.write_text("# 任務書\n", encoding="utf-8", newline="\n")
        planner.write_relay(plan, {**RelayStateTest.GOOD, "kind": "sentinel",
                                   "session_id": live.stem, "plan_path": str(plan),
                                   "reset_source": "operator", "reset_at": "",
                                   "task_name": task, "transcript": str(live)})
        return plan

    def test_the_concrete_backend_classes_are_never_invoked_without_explicit_injection(
            self) -> None:
        """CI 安全的核心回歸鎖：真後端具體類的 `arm`／`list_jobs` 一旦被呼叫即拋例外
        ——平台中性、零副作用，不依賴這台機器目前的排程器狀態。"""
        def _boom(*_a, **_k):
            raise AssertionError(
                "真排程器後端被摸到了——DEF-200-239 沒修好，_tick() 的預設路徑洩漏到"
                "具體實作類（SchtasksBackend／LaunchdBackend）")

        tmp = _tmpdir(self, "def200239-")
        live = _fresh_transcript(tmp, "sess-239.jsonl")
        plan = self._plan_and_state(tmp, live)
        # §4-2：解 pin 讓漂移自癒真的走到 `select().arm`（否則 pin 短路 ⇒ 假後端 arm_calls 空、
        # 本測試「真後端沒被摸到」失去鑑別力）；真後端仍由 `_tick` 注入的假後端＋上面四個
        # `_boom` 雙重擋住。
        with _sentinel_off_lifted(), \
             unittest.mock.patch.object(sb.SchtasksBackend, "arm", side_effect=_boom), \
             unittest.mock.patch.object(sb.SchtasksBackend, "list_jobs", side_effect=_boom), \
             unittest.mock.patch.object(sb.LaunchdBackend, "arm", side_effect=_boom), \
             unittest.mock.patch.object(sb.LaunchdBackend, "list_jobs", side_effect=_boom):
            calls = SentinelDecisionTest()._tick(plan, live, tmp, "T-r95")
        self.assertEqual(calls["rc"], 0)
        # 假後端確實被摸到（證明本測試真的重演了會觸發漂移檢查的路徑，不是空跑）。
        self.assertTrue(calls["scheduler"].arm_calls,
                        "假後端一次都沒被呼叫——本測試沒有重演到 DEF-200-239 的觸發條件，"
                        "上面『真後端沒被摸到』的斷言因此沒有鑑別力")

    def test_no_ghost_t_r95_task_survives_a_real_windows_scheduler_query(self) -> None:
        """正面現查（CLAUDE.md 反事後諸葛紀律）：真跑一次 `_tick()`（不注入 `scheduler`，
        重演立案最小條件）之後，`Get-ScheduledTask -TaskName T-r95` 必須查無——這是
        DEF-200-239 修好的直接證據，而不只是『沒有例外』。非 Windows 或 schtasks 不可達
        ⇒ 安全跳過。
        """
        if sys.platform != "win32":
            self.skipTest(
                "[WINDOWS-NATIVE-ONLY] 僅 Windows 有 schtasks 可現查（DEF-200-239 立案平台）")
        probe = production_engine()  # R60 E-A-03：5.1 優先（DEF-101-509 判準）
        if probe is None:
            self.skipTest("這台機器找不到 powershell，無法現查排程器")

        def _query() -> str:
            proc = run_bounded(
                [probe, "-NoProfile", "-NonInteractive", "-Command",
                 "(Get-ScheduledTask -TaskName 'T-r95' -ErrorAction SilentlyContinue "
                 "| Measure-Object).Count"],
                capture_output=True, text=True, check=False,
                encoding="utf-8", errors="replace")
            return (proc.stdout or "").strip()

        # 開跑前先清場：不得讓上一輪殘留（若有——正是本鎖要防的那個洩漏）冒充成本輪
        # 修好的證據。清不掉（例如這台機器沒有 schtasks 寫入權限）就整支跳過，不假綠。
        run_bounded(
            [probe, "-NoProfile", "-NonInteractive", "-Command",
             "Unregister-ScheduledTask -TaskName 'T-r95' -Confirm:$false "
             "-ErrorAction SilentlyContinue"],
            capture_output=True, text=True, check=False,
            encoding="utf-8", errors="replace")
        before = _query()
        if before != "0":
            self.skipTest(f"清場失敗（現查到 {before} 支殘留），這台機器上驗不了本鎖")
        tmp = _tmpdir(self, "def200239-live-")
        live = _fresh_transcript(tmp, "sess-239-live.jsonl")
        plan = self._plan_and_state(tmp, live)
        SentinelDecisionTest()._tick(plan, live, tmp, "T-r95")
        after = _query()
        self.assertEqual(after, "0",
                         f"T-r95 在真排程器現查到了（count={after!r}）——DEF-200-239 沒修好，"
                         "_tick() 的預設路徑仍在真機種下自續排程工作")


# ════════════════════ R80：時區框架（act 在 Linux 容器抓到、Windows 本機看不見的兩個紅）
class ResetFrameIsNotTheMachineClockTest(unittest.TestCase):
    """同一份語料 ＋ 同一個**絕對時刻** ⇒ 判定必須一致，不論它被表示成哪個時區。"""

    #: 三個框架（同一個瞬間的三種寫法）。production 傳的是
    #: `datetime.now().astimezone()`＝機器時區的那一種寫法，所以「換一台時區不同的機器」
    #: 在這一層就等於「換一個 tzinfo 來表示同一個瞬間」。
    _FRAMES = (UTC, timezone(timedelta(hours=8)), timezone(timedelta(hours=-4)))

    #: 語料固定：事件錨在 `2026-08-07T00:44:01Z`、訊息說 `resets 9am (Asia/Taipei)`。
    #: 觀測時刻刻意取得夠早（Aug 6 中午 UTC），讓三個框架**都**落在 `arm_reset` 那一支
    #: ——這樣 `reset_at` 在每一格都存在，判準才比得到「框架是誰」而不是撞上 KeyError。
    _INSTANT = datetime(2026, 8, 6, 12, 0, tzinfo=UTC)

    def _decisions(self) -> list[dict]:
        event = _sentinel_event(guard.LIMIT_SESSION, _REAL_SESSION_LIMIT)
        return [planner.sentinel_decide(event, "", 10.0, self._INSTANT.astimezone(frame))
                for frame in self._FRAMES]

    def test_the_frame_is_a_function_of_the_message_and_now_only(self) -> None:
        """🔴 核心判準（兩平台都有牙）：`reset_at` 的框架只能來自①訊息自報的時區，
        或②`now` 的時區——**絕不能**來自這台機器的時鐘。期望值照優先序算而非寫死
        （有 tz 資料庫 ⇒ `Asia/Taipei`；無 ⇒ 該格 `now` 的時區）。注入自證與 act
        UTC 容器立案見證據檔 §I-16。
        """
        declared = guard.declared_zone(_REAL_SESSION_LIMIT)
        for frame, decision in zip(self._FRAMES, self._decisions(), strict=True):
            with self.subTest(frame=str(frame)):
                self.assertEqual(decision["action"], "arm_reset")
                want = self._INSTANT.astimezone(declared or frame).utcoffset()
                self.assertEqual(
                    decision["reset_at"].utcoffset(), want,
                    "reset 的時區框架不是「訊息自報／now」而是機器時鐘——同一份語料"
                    "換一台機器就會得到不同的絕對時刻（act 逐字：'arm_reset' != 'probe'）")

    def test_the_declared_zone_makes_three_machines_agree(self) -> None:
        """訊息自報時區可解析時，三個框架必須給出**完全相同的絕對時刻**（機器無關）。
        史料搬至 CrossPlatform_R190_FixRound_Evidence.md〈九-F〉§53。"""
        moments = {d["reset_at"] for d in self._decisions()}
        if guard.declared_zone(_REAL_SESSION_LIMIT) is not None:
            self.assertEqual(len(moments), 1,
                             f"同一個瞬間換個時區寫法就得到不同的 reset：{moments}")
        else:
            self.assertEqual(len(moments), 3,
                             "無 tz 資料庫時三格本該各自落在自己的框架——若已一致，"
                             "代表框架其實來自別的地方（很可能又是機器時鐘）")

    def test_the_returned_moment_always_carries_an_offset(self) -> None:
        """「讓時刻一律帶 offset」：naive 進來也必須 aware 出去。

        naive 的牆上時刻一旦被 `isoformat()` 持久化就再也分不出它屬於哪個框架，讀回來
        相減會在 DST 跳點上整整差 3600 秒（掃描 S4-07）。這裡連 naive 入口一起堵住。
        """
        naive = datetime(2026, 8, 7, 8, 44)
        self.assertIsNotNone(guard.parse_reset_at(_REAL_SESSION_LIMIT, naive).tzinfo,
                             "naive 進 naive 出 ⇒ 持久化之後框架就永久遺失了")

    def test_the_schedule_string_is_converted_before_the_offset_is_dropped(self) -> None:
        """`strftime` 會無聲丟掉 offset，而 schtasks 一律以**機器本地**解讀那個字串。

        所以送出去之前必須先換算到本機框架。注入自證：拿掉 `at.astimezone()`，
        以非本機時區的 `at` 呼叫時註冊出去的牆上時刻會差掉時差（排程醒在錯的時刻，
        而 `NextRunTime` 照樣拿得到＝取證規則全綠的假綠）。
        """
        seen: list[str] = []
        original = planner._register_at_expr
        planner._register_at_expr = lambda *a: (seen.append(a[2]), (0, "x"))[1]
        try:
            at = datetime(2026, 8, 7, 1, 0, tzinfo=UTC)
            planner.register_endurance({"plan_path": "p", "task_name": "t"}, at)
        finally:
            planner._register_at_expr = original
        self.assertEqual(seen, [f"'{at.astimezone().strftime('%Y-%m-%d %H:%M:%S')}'"],
                         "註冊出去的牆上時刻不是本機框架的 ⇒ 排程會醒在錯的時刻")


# ════════════════════ R81 額度軸（訴求 a／b）：quota 是第二把尺，不是 context 的分支
# 本段七筆實測坐實的失效清單（SA-B1~B7／SD-B1）與「schema 複本已刪、契約字面只有
# meter 一個家」的處置原文＝Resume 證據檔 §L-4.3（R95 搬出，一字未刪）。


def _quota_axis(now: datetime, kind: str, pct: float, resets_in: float | None) -> dict:
    """一條計費線。`resets_in is None`＝這條線**沒有 reset 可以等**（實測 spend 就是）。"""
    return {"kind": kind, "pct": pct, "group": None, "via": "limits[].percent",
            "resets_at": None if resets_in is None
            else (now + timedelta(seconds=resets_in)).isoformat()}


def _quota_cache(tmp: Path, pct: float | None, kind: str = "session",
                 resets_in: float | None = 3600.0, age: float = 0.0,
                 extra: tuple[tuple[str, float, float | None], ...] = (),
                 account_key: str | None = None,
                 scope_models: dict[str, str] | None = None) -> Path:
    """種一份合成快取（`autosdd.quota/2` 的**逐軸**形狀）。

    `resets_in`＝距 reset 幾秒；`age`＝這份讀數幾秒前量的；`extra`＝再加幾條
    `(kind, pct, resets_in)` 軸；`account_key`＝R93 帳號身分欄（`None`＝不寫這一鍵）；
    `scope_models`＝DEF-200-202：`{kind: 顯示名}`，補上 `weekly_scoped` 等模型分軌軸
    的 `scope_model` 欄（伺服器實測值如 `"Fable"`），預設不寫（維持既有呼叫端行為）。
    schema 跟著 meter 走、不寫死字面（§L-3.10）；「多軸為何 R82 才表達得出來」的
    舊形狀對照全文＝Resume 證據檔 §L-4.18。
    """
    now = datetime.now(UTC).astimezone()
    axes = ([] if pct is None else [_quota_axis(now, kind, pct, resets_in)])
    axes += [_quota_axis(now, *e) for e in extra]
    for axis in axes:
        if scope_models and axis["kind"] in scope_models:
            axis["scope_model"] = scope_models[axis["kind"]]
    body = {"schema": _meter().SCHEMA, "axes": axes, "source": "endpoint",
            "measured_at": (now - timedelta(seconds=age)).isoformat(timespec="seconds")}
    if account_key is not None:
        body["account_key"] = account_key
    path = tmp / "autosdd_quota.json"
    path.write_text(json.dumps(body, ensure_ascii=False), encoding="utf-8", newline="\n")
    return path


def _decision(axes: tuple[tuple[str, float, float | None], ...],
              env: dict | None = None) -> quota_policy.Decision:
    """對合成軸跑**真的**判讀層，回 `Decision`＝訊息與 reset 分支的唯一輸入。

    每一格是 `(kind, pct, 距 reset 幾秒)`；秒數 `None`＝這條線沒有 reset 可以等。
    """
    now = datetime.now(UTC).astimezone()
    state = quota_policy.QuotaState(
        tuple(quota_policy.Axis(kind, pct, None if secs is None
                                else (now + timedelta(seconds=secs)).isoformat())
              for kind, pct, secs in axes), now.isoformat(), "test")
    return quota_policy.decide(state, now, quota_policy.load_policy(env or {})[0])


def _meter():
    """`tools/lib/quota_meter.py`（延後 import，與 `_wiring()` 同一形態）。"""
    sys.path.insert(0, str(_REPO_ROOT / "tools" / "lib"))
    import quota_meter  # noqa: PLC0415

    return quota_meter


def _ledger():
    """`tools/lib/quota_ledger.py`（跨行程原語的唯一的家）。"""
    sys.path.insert(0, str(_REPO_ROOT / "tools" / "lib"))
    import quota_ledger  # noqa: PLC0415

    return quota_ledger


def _capture_stderr(call, tmp: Path) -> str:
    """跑 `call()`，回它寫進 stderr 的東西；順便把降級閂鎖與痕跡導進 `tmp`。

    🔴 導進 tmp 不是裝飾：`note_degraded()` 的 per-source 閂鎖住在系統暫存、TTL 180 秒
    ⇒ 不隔離的話「上一次跑測試留下的 stamp」會讓這一次**靜默**，而靜默的方向正好是綠。
    """
    buf = io.StringIO()
    saved = (sys.stderr, qg.degraded_stamp_path, qg.quota_trace_path)
    sys.stderr = buf
    qg.degraded_stamp_path = lambda source: tmp / f"stamp-{source}"
    qg.quota_trace_path = lambda: tmp / "trace.jsonl"
    try:
        call()
    finally:
        sys.stderr, qg.degraded_stamp_path, qg.quota_trace_path = saved
    return buf.getvalue()


class QuotaUnitNormalizationTest(unittest.TestCase):
    """M1：四種寫法必須產出**同一個**內部值。這是唯一抓得到「差 100 倍」的東西。

    `0.3` 拿去比 `80` 永遠不觸發（閘門恆綠）、`30.0` 拿去比 `0.8` 永遠觸發（閘門恆紅），
    兩個方向都在 rc=0 的外觀下失效，沒有任何東西會轉紅——所以它必須被單獨釘住。
    """

    def test_four_channels_agree_on_one_internal_value(self) -> None:
        meter = _meter()
        for label, raw, scale in (
                ("REST utilization(float 0..100)", 56.0, meter.SCALE_PERCENT),
                ("limits[].percent(int 0..100)", 56, meter.SCALE_PERCENT),
                ("stream-json utilization(0..1)", 0.56, meter.SCALE_FRACTION),
                ("statusLine used_percentage(0..100)", 56, meter.SCALE_PERCENT)):
            with self.subTest(label):
                self.assertAlmostEqual(meter.normalize_pct(raw, scale), 56.0, places=6)

    def test_reading_a_fraction_channel_as_percent_is_caught(self) -> None:
        """反向自證：故意把 0..1 那條通道當 0..100 讀 ⇒ 值差 100 倍，且會落在最寬鬆的帶。"""
        meter, policy = _meter(), quota_policy.DEFAULT_POLICY
        wrong = meter.normalize_pct(0.96, meter.SCALE_PERCENT)
        self.assertAlmostEqual(wrong, 0.96, places=6)
        self.assertEqual(quota_policy.pct_band(wrong, policy), quota_policy.BAND_FREE,
                         "單位讀錯的後果就是：真實 96% 被判成 free 帶 ⇒ 閘門恆綠")
        self.assertEqual(quota_policy.pct_band(
            meter.normalize_pct(0.96, meter.SCALE_FRACTION), policy),
            quota_policy.BAND_HALT)

    def test_non_numbers_and_negatives_are_unmeasurable(self) -> None:
        meter = _meter()
        for raw in (None, "56", True, float("nan"), -1.0, {}):
            with self.subTest(raw=raw):
                self.assertIsNone(meter.normalize_pct(raw, meter.SCALE_PERCENT))


class StatuslineRateLimitsFallbackTest(unittest.TestCase):
    """PRD §4.1.1 T3：端點（T5）失效時的零 token 後備＝status line 回寫的 `rate_limits`。"""

    _SOON = (datetime.now(UTC) + timedelta(hours=3)).timestamp()  # 官方契約：resets_at＝epoch 秒

    def _settled(self, windows: dict, age: float = 0.0, cache_pct: float | None = None):
        """feed 與快取各住隔離目錄；`settled_quota(True)`＝補量那一步之後的重讀（後備的接點）。"""
        tmp = _tmpdir(self)
        feed, cache = tmp / "feed", tmp / "q"
        feed.mkdir()
        cache.mkdir()
        ts = (datetime.now(UTC).astimezone() - timedelta(seconds=age)).isoformat()
        (feed / "sid-1.json").write_text(json.dumps({"ts": ts, "rate_limits": windows}),
                                         encoding="utf-8")
        if cache_pct is not None:
            _quota_cache(cache, cache_pct, "five_hour", 600.0)
        env = {"AUTOSDD_CONTEXT_FEED_DIR": str(feed), "AUTOSDD_QUOTA_CACHE_DIR": str(cache)}
        with unittest.mock.patch.dict(os.environ, env):
            return qg.settled_quota(True)

    def test_a_fresh_feed_replaces_unmeasured_and_a_stale_one_does_not(self) -> None:
        win = {"five_hour": {"used_percentage": 56, "resets_at": self._SOON}}
        now, policy = datetime.now(UTC).astimezone(), quota_policy.DEFAULT_POLICY
        state, stale = self._settled(win), self._settled(win, age=qg.QUOTA_CACHE_TTL_SECONDS + 60)
        self.assertEqual((state.source, state.reason), ("statusline", "statusline-fallback"))
        self.assertNotEqual(quota_policy.decide(state, now, policy).band, "unmeasured")
        self.assertEqual(stale.axes, (), "過期的 feed 被採信")
        self.assertEqual(quota_policy.decide(stale, now, policy).band, "unmeasured")

    def test_a_fresh_endpoint_cache_is_never_overridden_by_the_feed(self) -> None:
        win = {"five_hour": {"used_percentage": 99, "resets_at": self._SOON}}
        state = self._settled(win, cache_pct=10.0)
        self.assertEqual((state.source, state.axes[0].pct), ("cache", 10.0), "T3 看不到 spend 軸")

    def test_units_kinds_and_reset_times_are_normalized_without_guessing_keys(self) -> None:
        now = datetime.now(UTC).astimezone()
        for key, raw in (("used_percentage", 56), ("utilization", 0.56)):
            doc = {"ts": now.isoformat(), "rate_limits": {
                "seven_day": {key: raw, "resets_at": self._SOON}, "brand_new": {key: raw}, "x": 5}}
            got = harness_feed.rate_limits_reading(doc, now, qg.QUOTA_CACHE_TTL_SECONDS)
            with self.subTest(key=key):
                self.assertEqual([a["kind"] for a in got["axes"]], ["seven_day", "brand_new"])
                self.assertAlmostEqual(got["axes"][0]["pct"], 56.0, places=6)
                self.assertEqual(got["axes"][0]["resets_at"],
                                 datetime.fromtimestamp(self._SOON, UTC).isoformat())

    def test_a_fallback_reading_is_not_recorded_nor_flagged_for_a_missing_account_key(self) -> None:
        axes = (quota_policy.Axis("five_hour", 5.0, None),)
        states = {src: quota_policy.QuotaState(axes, "2026-10-13T00:00:00+08:00", src)
                  for src in ("statusline", "cache")}
        for source, flagged in (("statusline", False), ("cache", True)):
            with unittest.mock.patch.object(qg, "note_degraded") as note:
                qg.core_signature(states[source])
            self.assertEqual(note.called, flagged, source)
        self.assertFalse(qg.record_burn(states["statusline"]), "後備讀數不落款")

    def test_the_feed_dir_follows_the_sandbox_and_matches_the_writer(self) -> None:
        import statusline_context_feed as writer  # noqa: PLC0415 — tools/ 已在 sys.path
        with unittest.mock.patch.dict(os.environ):
            for name in ("AUTOSDD_CONTEXT_FEED_DIR", "AUTOSDD_QUOTA_CACHE_DIR"):
                os.environ.pop(name, None)
            want = writer.context_feed_path("x").parent
            self.assertEqual(harness_feed.feed_dir(os.environ), want)
        tmp = _tmpdir(self)
        self.assertEqual(harness_feed.feed_dir({"AUTOSDD_CONTEXT_FEED_DIR": str(tmp)}), tmp)
        sandbox = harness_feed.feed_dir({"AUTOSDD_QUOTA_CACHE_DIR": str(tmp)})
        self.assertIsNone(sandbox, "快取目錄被改道（沙箱）⇒ 真實家目錄的 feed 不得漏進來")


class QuotaUnmeasurableTest(unittest.TestCase):
    """M2：**量不到 ≠ 量到零**。四種失敗輸入都必須是 `None`，且都不得節流。"""

    def test_measure_returns_none_on_every_failure_shape(self) -> None:
        meter = _meter()
        original = meter.fetch_usage
        # 🔴 R93：`fetch_usage` 回 3-tuple，第三格在失敗形狀下皆 `{}`；HTTP 429 曾一度移出
        # 本母體（當時被譯成 halt 地板），自 DEF-200-197 修法起回到本母體：429＝量不到，
        # Retry-After 另走旁檔，不再產生讀數。
        # 史料搬至 CrossPlatform_R189_SessionGate_Family_Lock_Audit_Evidence.md〈九-F〉§45。
        shapes = {"HTTP 401": (401, None, {}), "HTTP 429": (429, None, {}),
                  "連線層失敗": (0, None, {}), "200 但不是 dict": (200, "nope", {}),
                  "200 但沒有任何桶": (200, {"limits": [], "five_hour": {}}, {})}
        try:
            for label, result in shapes.items():
                meter.fetch_usage = lambda *a, _r=result, **k: _r
                with self.subTest(label):
                    reading = meter.measure()
                    self.assertIsNone(reading, f"{label} 竟然回了讀數：{reading!r}")
        finally:
            meter.fetch_usage = original

    def test_unmeasurable_is_its_own_band_and_is_capped_not_unlimited(self) -> None:
        """🔴 R82 具名改寫（裁決 D-8，駁回本條 R81 版的「量不到 ⇒ 不設限」）三層拆解
        沿革已搬至 CrossPlatform_R127_Guard_Prose_Migration.md
        〈test_a_dead_endpoint_with_no_evidence_falls_back_to_the_degraded_cap〉節
        （同批裁決；R81 版斷言原文與複審探針數字＝Resume 證據檔 §L-3.11）。狀態字仍必須
        與任何水位帶分得開。
        """
        now = datetime.now(UTC).astimezone()
        policy = quota_policy.DEFAULT_POLICY
        blind = quota_policy.decide(qg.read_quota(now, Path("nope-nowhere.json")),
                                    now, policy)
        self.assertEqual(blind.band, quota_policy.BAND_UNMEASURED)
        self.assertNotIn(blind.band, (quota_policy.BAND_FREE, quota_policy.BAND_HALT))
        self.assertIsNotNone(blind.cap, "量不到又回到「不設限」＝ R81 那個 42/42 缺口復活")
        self.assertTrue(0 < blind.cap <= policy.degraded_cap)

    def test_a_missing_or_corrupt_cache_reads_as_none_not_zero(self) -> None:
        now = datetime.now(UTC).astimezone()
        tmp = _tmpdir(self)
        self.assertFalse(qg.read_quota(now, tmp / "nope.json").usable())
        bad = tmp / "bad.json"
        for text in ("{", '{"schema":"other","axes":[{"kind":"s","pct":99}]}',
                     f'{{"schema":"{_meter().SCHEMA}"}}',
                     f'{{"schema":"{_meter().SCHEMA}","axes":[{{"pct":"99"}}]}}'):
            bad.write_text(text, encoding="utf-8", newline="\n")
            with self.subTest(text=text):
                self.assertFalse(qg.read_quota(now, bad).usable())


class FanoutCapLadderTest(unittest.TestCase):
    """M3：cap 的**方向**（不是數值）——隨 quota 單調不增，且 halt 帶必須恰為 0。

    🔴 R82：階梯本體已搬到 `quota_policy`，本類改由**閘實際會走的那條路**取 cap
    （`decide()`），而不是呼叫一支已刪除的純量函式。判準本身一個字都沒放寬。
    """

    def _cap(self, pct: float, resets_in: float = 3600.0,
             env: dict | None = None) -> float:
        now = datetime.now(UTC).astimezone()
        policy, problems = quota_policy.load_policy(env or {})
        self.assertEqual(problems, [], f"注入的 env 自己就不合法：{problems}")
        state = quota_policy.QuotaState(
            (quota_policy.Axis("session", pct,
                               (now + timedelta(seconds=resets_in)).isoformat()),),
            now.isoformat(), "test")
        cap = quota_policy.decide(state, now, policy).cap
        return float("inf") if cap is None else float(cap)  # None＝不設限

    def test_cap_never_rises_as_quota_rises(self) -> None:
        sweep = [self._cap(p / 2) for p in range(0, 201)]
        for lower, upper in zip(sweep, sweep[1:]):
            self.assertGreaterEqual(lower, upper, "cap 隨水位上升了 ⇒ 方向反了")

    def test_halt_band_is_exactly_zero_and_ignores_overrides(self) -> None:
        override = {"AUTOSDD_QUOTA_FANOUT_CAP": "99"}
        self.assertEqual(self._cap(95.0, env=override), 0)
        self.assertEqual(self._cap(100.0, env=override), 0)
        # 🔴 覆寫的方向鎖（R82 收緊）：`AUTOSDD_QUOTA_FANOUT_CAP` 是**上限**，只收緊不
        # 放寬。R81 版斷言它把 85% 的 cap 抬到 99——一個名字叫 CAP 的旋鈕給出比預設**更鬆**
        # 的值，那正是判讀層落地時被改掉的形狀（舊實作拿它當乘法的 base，`=8` 在 near 檔
        # 實得 16）。這裡改斷言「覆寫不會讓它變鬆」，方向與名字一致。
        self.assertLessEqual(self._cap(85.0, env=override), self._cap(85.0))
        self.assertEqual(self._cap(85.0, env={"AUTOSDD_QUOTA_FANOUT_CAP": "1"}), 1)

    def test_the_two_thresholds_are_tunable_because_the_helm_asked_for_that(self) -> None:
        """🔴 R82 具名改寫（掌舵者裁定：訴求 6c 是使用者原文，優先於本條的舊宣稱；
        R81 版沿革原文＝Resume 證據檔 §L-3.12）。

        改寫後守的性質換成兩條**仍然有鑑別力**的：① 出廠預設就是使用者原文的四個錨點；
        ② 設定真的會生效（忽略設定值即紅），而非法設定不得靜默採用。
        """
        default = quota_policy.DEFAULT_POLICY
        self.assertEqual((default.notice_pct, default.converge_pct,
                          default.prepare_pct, default.halt_pct), (50.0, 70.0, 85.0, 95.0))
        tuned, problems = quota_policy.load_policy({"AUTOSDD_QUOTA_HALT_PCT": "88"})
        self.assertEqual((problems, tuned.halt_pct), ([], 88.0), "設了沒生效＝6c 假交付")
        self.assertEqual(quota_policy.pct_band(89, tuned), quota_policy.BAND_HALT)
        self.assertEqual(quota_policy.pct_band(89, default), quota_policy.BAND_PREPARE)
        _, bad = quota_policy.load_policy({"AUTOSDD_QUOTA_HALT_PCT": "abc"})
        self.assertTrue(bad, "壞值被靜默吞掉了 ⇒ 「設了沒生效」而沒有人知道")

    def test_quota_thresholds_are_not_the_context_thresholds(self) -> None:
        """M10 的同構：同名不同義是本 repo 反覆判過的形態，**數字接近才更危險**。"""
        policy = quota_policy.DEFAULT_POLICY
        self.assertNotEqual(policy.prepare_pct / 100, guard.WARN_RATIO)
        self.assertNotEqual(policy.halt_pct / 100, guard.HARD_RATIO)


class QuotaBucketUnionTest(unittest.TestCase):
    """M7＋SA-B3：桶名一律動態列舉，且判定取**兩個來源的聯集**。"""

    def test_a_bucket_with_a_real_value_outside_limits_can_win(self) -> None:
        """本包實測：`nimbus_quill` 有 `utilization` 真值卻不在 `limits[]` 裡。

        只讀 `limits[]` 時這一條當場紅——那正是它存在的理由：哪天是代號桶先滿，
        取 `max(limits[].percent)` 會讀到一個低值而**永不節流**，且沒有東西轉紅。
        R82 改判準（現在問的是**取數層有沒有把它交出去**）沿革原文＝Resume 證據檔 §L-3.13。
        """
        meter = _meter()
        payload = {"limits": [{"kind": "session", "percent": 12},
                              {"kind": "weekly_all", "percent": 30}],
                   "five_hour": {"utilization": 12.0},
                   "nimbus_quill": {"utilization": 97.0},   # ← 不在 limits[] 裡
                   "seven_day": {"utilization": 30.0}}
        axes = meter.bucket_readings(payload)
        self.assertIn(("nimbus_quill", 97.0), [(a["kind"], a["pct"]) for a in axes])
        # 只讀 `limits[]` 的版本 max 只到 30 ⇒ 這一行是「它真的會影響判定」的憑證。
        self.assertEqual(max(a["pct"] for a in axes), 97.0)
        # 逐軸自帶自己的 `resets_at`：這一格就是 R82 的缺陷本體——舊形狀只留下被挑中那
        # 一桶的期程，其餘每一桶的「還有多久 reset」在投影那兩行被丟掉。
        for axis in axes:
            self.assertIn("resets_at", axis)

    def test_an_unknown_codename_bucket_does_not_raise(self) -> None:
        meter = _meter()
        payload = {"limits": [{"kind": "session", "percent": 5}],
                   "brand_new_bucket_2027": {"utilization": 42.0},
                   "member_dashboard_available": False, "seven_day_opus": None}
        kinds = {r["kind"] for r in meter.bucket_readings(payload)}
        self.assertIn("brand_new_bucket_2027", kinds)

    def test_the_source_carries_no_hardcoded_bucket_roster(self) -> None:
        """禁止寫死桶名清單：live payload 當回合 17 個頂層鍵，二進位內嵌名單只有 8 個。"""
        source = (_REPO_ROOT / "tools" / "lib" / "quota_meter.py").read_text(
            encoding="utf-8")
        code = "\n".join(ln for ln in source.splitlines() if not ln.lstrip().startswith("#"))
        for name in ("nimbus_quill", "amber_ladder", "seven_day_opus", "cinder_cove"):
            with self.subTest(name=name):
                self.assertNotIn(name, code, "桶名被寫死進**程式碼**了（註解裡舉例可以）")

    def test_spend_is_reachable_because_it_only_has_percent(self) -> None:
        """`spend` 沒有 `utilization` 只有 `percent` ⇒ 少了第三條規則它整條線失明。"""
        meter = _meter()
        readings = meter.bucket_readings({"limits": [], "spend": {"percent": 96}})
        self.assertEqual([(r["kind"], r["pct"]) for r in readings], [("spend", 96.0)])

    # 🔴 R89 觀測欄（史料＝`tools/lib/quota_meter.py` 的〈R89 觀測欄〉段，本節不複寫）。
    # 與 `test_quota_policy.TestR89…` 刻意分家：那邊守「判讀層拿到新欄位後決策不變」，
    # 這裡守「取數層列舉出來的**桶集合**不變」——R87 的形狀正是一個軸無聲消失。
    def test_the_new_fields_change_neither_enumeration_nor_key_presence(self) -> None:
        """①同一份 payload 拿掉／加回兩欄，桶集合逐字相同；②鍵恆在（缺鍵與 `None` 在
        快取 JSON 裡讀起來不同，而只有一種代表「伺服器沒給」）。"""
        meter = _meter()
        rich = {"limits": [{"kind": "session", "percent": 12, "severity": "critical",
                            "is_active": True}], "five_hour": {"utilization": 12.0},
                "spend": {"percent": 0, "severity": "normal", "enabled": False}}
        bare = {"limits": [{"kind": "session", "percent": 12}],
                "five_hour": {"utilization": 12.0}, "spend": {"percent": 0, "enabled": False}}
        key = [(r["kind"], r["pct"], r["via"]) for r in meter.bucket_readings(rich)]
        self.assertEqual(key, [(r["kind"], r["pct"], r["via"])
                               for r in meter.bucket_readings(bare)],
                         "新欄位影響到了桶的列舉＝取數層的責任邊界被越過")
        for row in meter.bucket_readings(bare):
            self.assertEqual((row["is_active"], row["severity"]), (None, None))

    def test_a_hostile_field_shape_is_carried_verbatim_not_coerced(self) -> None:
        """型別換掉時**原樣帶出**：這兩欄一格都不參與判讀，猜一個布林只會製造沒有出處的
        值；而拋例外會讓整條額度軸變成量不到，而量不到在本 repo 的語意是**不節流**。"""
        rows = _meter().bucket_readings({"limits": [
            {"kind": "session", "percent": 5, "is_active": "yes", "severity": {"l": 3}}]})
        self.assertEqual((rows[0]["is_active"], rows[0]["severity"]), ("yes", {"l": 3}))

class QuotaKindBranchTest(unittest.TestCase):
    """M6＋SA-B7：三條線走不同分支，而分支由**資料**（reset 有多遠）決定、不由桶名決定。"""

    def _now(self) -> datetime:
        return datetime(2026, 8, 8, 22, 0, tzinfo=UTC)

    def test_a_near_reset_may_be_armed(self) -> None:
        soon = (self._now() + timedelta(hours=4)).isoformat()
        self.assertEqual(qg.reset_branch(soon, self._now()), qg.QUOTA_BRANCH_ARM)

    def test_a_weekly_reset_must_not_be_armed(self) -> None:
        """七天後才響的排程＋全綠的痕跡＝R59 事故同形，所以這一條是硬斷言。"""
        far = (self._now() + timedelta(days=6)).isoformat()
        self.assertEqual(qg.reset_branch(far, self._now()), qg.QUOTA_BRANCH_NOTIFY)

    def test_no_reset_at_all_escalates(self) -> None:
        for raw in (None, "", "not-a-time", 12345):
            with self.subTest(raw=raw):
                self.assertEqual(qg.reset_branch(raw, self._now()),
                                 qg.QUOTA_BRANCH_ESCALATE)

    def test_a_naive_timestamp_is_refused(self) -> None:
        """不帶 offset 的字串不得被當成時刻（跨 DST 相減會靜默差 3600 秒）。"""
        self.assertEqual(qg.reset_branch("2026-08-08T23:00:00", self._now()),
                         qg.QUOTA_BRANCH_ESCALATE)

    def test_each_branch_says_something_different(self) -> None:
        """三支分支＋兩種「沒武裝」的訊息必須**互不相同**。

        SA-B7 的射程：mac/Linux 上武裝入口本身就有 `os.name != 'nt'` 早退 ⇒ 沿用
        weekly 那支靜默的「不排程」路徑時，「不排程」與「排不了」長得一模一樣，
        而合成注入的判準在 mac 上照樣全綠。
        """
        decision = _decision((("session", 96.0, 3600.0),))
        base = {"plan": "P", "kind": "session", "sentinel_off": False, "posix": False}
        texts = {
            "armed": qm.quota_halt_message(
                decision, {**base, "branch": qg.QUOTA_BRANCH_ARM, "armed": True}),
            "weekly": qm.quota_halt_message(
                decision, {**base, "branch": qg.QUOTA_BRANCH_NOTIFY, "armed": False}),
            "spend": qm.quota_halt_message(
                decision, {**base, "branch": qg.QUOTA_BRANCH_ESCALATE, "armed": False}),
            "posix": qm.quota_halt_message(
                decision, {**base, "branch": qg.QUOTA_BRANCH_ARM, "armed": False,
                           "posix": True}),
            "sentinel_off": qm.quota_halt_message(
                decision, {**base, "branch": qg.QUOTA_BRANCH_ARM, "armed": False,
                           "sentinel_off": True}),
        }
        self.assertEqual(len(set(texts.values())), len(texts),
                         "有兩支分支的訊息一樣 ⇒ 讀者分不出「沒排」與「排不了」")
        self.assertIn("沒有排程載具", texts["posix"])
        self.assertIn("提額", texts["spend"])


# ═══════════════════════════════════════════════════════════════════════════
# R83／F2-② 的**接線面**：使用者看到的那則 halt 訊息，指的是本機那個載具的指令。
# 判準必須讀訊息本身（後端層另有 BackendInterfaceIsSymmetricTest 守判定層）；
# 立案與「貼回 cmdlet 字面全庫零轉紅」的複驗實測原文＝Resume 證據檔 §L-4.4（R95 搬出）。
# ═══════════════════════════════════════════════════════════════════════════
def halt_hint_problems(text: str, must: str, forbidden: str) -> list[str]:
    """halt 訊息必須帶本機載具的取證指令，且不得帶別的平台的。純函式，紅綠由注入自證。"""
    problems = []
    if must not in text:
        problems.append(f"halt 訊息沒有本機載具的取證指令（缺 `{must}`）"
                        "⇒ 讀者拿不到憑證的查法")
    if forbidden in text:
        problems.append(f"halt 訊息印了本平台不存在的 `{forbidden}`"
                        "⇒ 武裝是真的、憑證是真的，**指路是假的**")
    return problems


class QuotaHaltMessagePointsAtThisPlatformTest(unittest.TestCase):
    """halt／armed 那一支的取證指令必須來自 `select()` 選中的那個後端。"""

    #: 兩欄都在**任何**主機上跑（注入 `select()`，不讀本機平台）——單平台判準不可外推，
    #: 而這個缺陷的方向正是「在另一個平台印了一句不存在的指令」。
    _COLUMNS = ((sb.SchtasksBackend, "Get-ScheduledTask", "launchctl"),
                (sb.LaunchdBackend, "launchctl", "Get-ScheduledTask"))

    def _armed_message(self, backend: type) -> str:
        stub = unittest.mock.Mock()
        stub.select.return_value = backend()
        # 🔴 R88／LOC-01：patch 位址隨結構移到 `quota_messages`（載具參照的**唯一**的家）。
        # 意圖一字未改：每個載具給出自己的取證指令、不得印另一個平台的。
        old = qm.schedule_backend
        qm.schedule_backend = stub
        self.addCleanup(setattr, qm, "schedule_backend", old)
        return qm.quota_halt_message(
            _decision((("session", 96.0, 600.0),)),
            {"plan": "P", "kind": "session", "branch": qg.QUOTA_BRANCH_ARM,
             "armed": True, "sentinel_off": False, "posix": False})

    def test_each_carrier_gets_its_own_evidence_command(self) -> None:
        for backend, must, forbidden in self._COLUMNS:
            with self.subTest(carrier=backend.name):
                self.assertEqual(
                    halt_hint_problems(self._armed_message(backend), must, forbidden), [])

    def test_red_the_hardcoded_windows_cmdlet_would_be_caught(self) -> None:
        """注入＝修前原形（mac 那條路印 Windows cmdlet）⇒ 兩個方向都必須紅。"""
        problems = halt_hint_problems(
            "   ✅ 已武裝喚醒。憑證是 `NextRunTime` 這個**值**：Get-ScheduledTask "
            "| Where-Object TaskName -like 'AutoSDD_Sentinel_*' | Get-ScheduledTaskInfo\n",
            "launchctl", "Get-ScheduledTask")
        self.assertEqual(len(problems), 2, problems)

    def test_a_correct_mac_message_is_not_flagged(self) -> None:
        """控制組：對的訊息不得被判紅（假紅的鎖活不過一輪）。"""
        self.assertEqual(halt_hint_problems(
            "   ✅ 已武裝喚醒。launchctl print gui/501/<label>\n",
            "launchctl", "Get-ScheduledTask"), [])

    def test_the_import_failure_fallback_never_invents_a_command(self) -> None:
        """`schedule_backend` 不可達時只能說「說不出取證指令」，不得印任何一個平台的指令。

        fail-open 的方向必須是「少說一句話」而不是「說一句本平台不存在的話」——後者
        與這個缺陷同型（憑證真、指路假），只是成因換成 import 失敗。
        """
        old = qm.schedule_backend
        qm.schedule_backend = None
        self.addCleanup(setattr, qm, "schedule_backend", old)
        hint = qg.evidence_hint()
        for command in ("Get-ScheduledTask", "launchctl", "schtasks"):
            self.assertNotIn(command, hint)
        self.assertIn("說不出", hint)


class QuotaStaleCacheTest(unittest.TestCase):
    """SA-B4：過期的舊值**不得**被直接採信為 normal。"""

    def test_a_stale_78_is_not_taken_at_face_value(self) -> None:
        """注入 SA 指名的那一組：快取值 78、stale 超 TTL ⇒ 不得被直接採信。

        方向刻意選「量不到」而不是「上調一個安全邊際」：這個量非單調（視窗翻頁時
        實測驟降 48pp）也非等速，任何邊際都是猜的。
        """
        tmp = _tmpdir(self)
        now = datetime.now(UTC).astimezone()
        path = _quota_cache(tmp, 78.0, age=qg.QUOTA_CACHE_TTL_SECONDS + 60)
        state = qg.read_quota(now, path)
        self.assertFalse(state.usable())
        self.assertEqual(state.source, "stale-cache")
        self.assertEqual(quota_policy.decide(state, now, quota_policy.DEFAULT_POLICY).band,
                         quota_policy.BAND_UNMEASURED)

    def test_a_fresh_78_is_used_as_measured(self) -> None:
        """控制組：只測「過期不採信」而不測「新鮮的照用」的鎖沒有鑑別力。"""
        tmp = _tmpdir(self)
        now = datetime.now(UTC).astimezone()
        state = qg.read_quota(now, _quota_cache(tmp, 78.0, age=1))
        self.assertEqual([a.pct for a in state.axes], [78.0])
        self.assertEqual(quota_policy.decide(state, now, quota_policy.DEFAULT_POLICY).band,
                         quota_policy.BAND_CONVERGE)

    def test_a_stale_high_value_also_stops_throttling(self) -> None:
        """誠實劃界的反面：過期就是量不到，**連 96% 都不例外**。
        史料搬至 CrossPlatform_R189_SessionGate_Family_Lock_Audit_Evidence.md〈九-F〉§46。"""
        tmp = _tmpdir(self)
        state = qg.read_quota(datetime.now(UTC).astimezone(),
                              _quota_cache(tmp, 96.0, age=99_999))
        self.assertFalse(state.usable())


class QuotaCacheContractHomeTest(unittest.TestCase):
    """WHY 全文搬至 CrossPlatform_Guard_Line_History.md〈R115 round-label-ok
    cbg QuotaCacheContractHomeTest WHY〉節。"""

    def test_the_hook_follows_the_meter_instead_of_copying_it(self) -> None:
        """紅綠自證：把 meter 的兩個常數改掉，hook 必須**跟著動**；持有複本者當場紅。"""
        meter = _meter()
        self.assertEqual(qg.quota_cache_path(), meter.cache_path())
        self.assertEqual(qg.quota_schema(), meter.SCHEMA)
        # 🔴 DEF-200-012：不同 `TMPDIR` 不得算出不同快取路徑（那正是互動 session 與
        # launchd 哨兵彼此看不見對方水位的根因）；逃生口環境變數仍可覆寫。
        with unittest.mock.patch.dict(os.environ, {"TMPDIR": str(_tmpdir(self))}):
            same_a = meter.cache_path()
        with unittest.mock.patch.dict(os.environ, {"TMPDIR": str(_tmpdir(self))}):
            same_b = meter.cache_path()
        self.assertEqual(same_a, same_b, "cache_path() 隨 TMPDIR 漂移（DEF-200-012 復發）")
        override = _tmpdir(self)
        with unittest.mock.patch.dict(os.environ, {meter.CACHE_DIR_ENV: str(override)}):
            self.assertEqual(meter.cache_path(), override / meter.CACHE_NAME)
        old_name, old_schema = meter.CACHE_NAME, meter.SCHEMA
        try:
            meter.CACHE_NAME, meter.SCHEMA = "autosdd_q_INJ.json", "autosdd.quota/INJ"
            self.assertEqual(qg.quota_cache_path().name, meter.CACHE_NAME,
                             "hook 持有一份檔名複本 ⇒ meter 改名後兩邊寫讀不同檔，"
                             "而 pct=None 的淨效果是永遠不節流（且全套測試照綠）")
            self.assertEqual(qg.quota_schema(), meter.SCHEMA)
            # 同一次注入下，hook 必須認得 meter **現在**會寫出來的 schema。
            tmp = _tmpdir(self)
            path = _quota_cache(tmp, 91.0)
            state = qg.read_quota(datetime.now(UTC).astimezone(), path)
            self.assertEqual([(a.kind, a.pct) for a in state.axes], [("session", 91.0)])
        finally:
            meter.CACHE_NAME, meter.SCHEMA = old_name, old_schema

    def test_the_hook_source_carries_no_second_copy(self) -> None:
        """靜態那一半：hook 的**程式碼**裡不得再出現契約字面（註解裡舉例可以）。"""
        code = "\n".join(ln for ln in _HOOK.read_text(encoding="utf-8").splitlines()
                         if not ln.lstrip().startswith("#"))
        for literal in (_meter().CACHE_NAME, _meter().SCHEMA):
            with self.subTest(literal=literal):
                self.assertNotIn(literal, code, "契約字面又長出第二個家")


# ═══════════════════════════════════════════════════════════════════════════
# R83／F2-①：跑測試不得寫進**生產的**降級觀測面
# ═══════════════════════════════════════════════════════════════════════════
def _TRACE_ISOLATION(test: unittest.TestCase) -> tuple:  # noqa: N802 — 與同檔 setUp 表對齊
    """要接在 `setUp` 那張 swap 表後面的兩格：把降級痕跡與閂鎖也關進沙箱。

    做成**共用的一格**而不是各類別自己抄一份：抄的那個形態正是這個缺陷的成因（兩個
    類別各抄了四格、各漏了同樣的兩格）。漏用它會被下面那道鎖抓到。
    """
    # WHY 全文搬至 CrossPlatform_Guard_Line_History.md〈R115 round-label-ok
    # cbg _TRACE_ISOLATION 共用格沿革 WHY〉節。
    # DEF-200-464：還原原值而非 pop（pop 會把圍籬釘的 TRACE_DIR 一併吃掉）
    trace_env = unittest.mock.patch.dict(
        os.environ, {endurance_env.TRACE_DIR_ENV: str(test.tmp / "traces")})
    trace_env.start()
    test.addCleanup(trace_env.stop)
    return (("quota_trace_path", lambda: test.tmp / "trace.jsonl"),
            ("degraded_stamp_path", lambda source: test.tmp / f"stamp-{source}"),
            ("refresh_stamp_path", lambda: test.tmp / "refresh.stamp"),
            ("burn_ledger_path", lambda: test.tmp / "burn.jsonl"))


def trace_isolation_problems(source: str) -> list[str]:
    """哪些 TestCase 把額度快取關進沙箱、卻把降級痕跡留在生產路徑上。純函式判準。

    判準取「同一個類別裡有沒有提到這幾個名字」而不是解析 swap 呼叫的形狀：後者會隨
    `setUp` 的寫法（for 迴圈／逐行 patch／`mock.patch.object`）漂移，而漂移的方向是
    **漏抓**。名字有出現就算數——`_TRACE_ISOLATION` 這個間接層也算（它的 body 裡有）。
    """
    needed = ("quota_trace_path", "degraded_stamp_path")
    helper = "_TRACE_ISOLATION"
    problems = []
    for cls in [n for n in ast.parse(source).body if isinstance(n, ast.ClassDef)]:
        seen = {c.value for c in ast.walk(cls)
                if isinstance(c, ast.Constant) and isinstance(c.value, str)}
        seen |= {c.id for c in ast.walk(cls) if isinstance(c, ast.Name)}
        if "quota_cache_path" not in seen or helper in seen:
            continue
        missing = sorted(n for n in needed if n not in seen)
        if missing:
            problems.append(
                f"{cls.name}（第 {cls.lineno} 行）把快取關進沙箱卻沒關 {missing}"
                " ⇒ 跑一次測試就往生產的 autosdd_quota_degraded.jsonl 寫一列假紀錄，"
                "並吃掉真的那個 180 秒閂鎖（此後真降級一聲不出）")
    return problems


def foreign_trace_growth_problems(before: bytes, after: bytes, own_pid: int) -> list[str]:
    """`after` 相對 `before` 新增的那幾行，逐行以 `pid` 欄位歸因；只有 `own_pid`
    自己寫的行才算「這場測試把紀錄寫進了生產痕跡」。
    史料搬至 CrossPlatform_R189_SessionGate_Family_Lock_Audit_Evidence.md〈九-F〉§47。"""
    if after == before:
        return []
    added = after[len(before):] if after.startswith(before) else after
    problems: list[str] = []
    for raw_line in added.decode("utf-8", errors="replace").splitlines():
        line = raw_line.strip()
        if not line:
            continue
        try:
            rec = json.loads(line)
        except ValueError:
            problems.append(f"無法解析的一行（無法歸因，fail-loud）：{line!r}")
            continue
        pid = rec.get("pid") if isinstance(rec, dict) else None
        if pid is None:
            problems.append(f"缺 `pid` 欄、無法歸因（fail-loud）：{line!r}")
            continue
        if pid == own_pid:
            problems.append(f"本測試行程（pid={own_pid}）把紀錄寫進了生產痕跡：{line!r}")
    return problems


class TraceIsolationTest(unittest.TestCase):
    """本檔自己的隔離不變量：**測試不得寫進生產的降級觀測面**（見上方 WHY）。"""

    def test_no_quota_test_leaks_into_the_production_trace(self) -> None:
        self.assertEqual(trace_isolation_problems(
            Path(__file__).read_text(encoding="utf-8")), [])

    def test_no_test_restores_the_environment_by_popping_a_key(self) -> None:
        """DEF-200-464：以 `addCleanup` 掛 `os.environ.pop` 不是還原——pop 把「原本就有值」的鍵
        （模組圍籬釘的 TRACE_DIR、使用者設的逃生口）清掉，後面的測試改跑在被動過的環境上；
        還原要用 `mock.patch.dict(os.environ)` 的整份快照。掃整個 `tools/tests/`：同形站點
        散在多個檔，逐點補修會漏（DEF-200-464 殘餘的 5 處就是這樣留下的）。"""
        pattern = re.compile(r"addCleanup\(\s*os\.environ\.pop")
        # 紅綠自證：單行與折行兩種壞形態都抓得到（樣本字串拆開寫，免得本檔自己命中）
        for bad in ("addCleanup(" "os.environ.pop", "addCleanup(\n    " "os.environ.pop"):
            self.assertTrue(pattern.search(bad), f"判準抓不到壞形態：{bad!r}")
        found: list[str] = []
        for path in sorted(Path(__file__).resolve().parent.glob("*.py")):
            text = path.read_text(encoding="utf-8")
            found += [path.name + ":" + str(text.count("\n", 0, m.start()) + 1)
                      for m in pattern.finditer(text)]
        self.assertEqual(found, [], f"以 pop 取代還原的 addCleanup 站點：{found}")

    def test_red_the_two_classes_this_round_fixed_would_be_caught(self) -> None:
        """注入＝修前的 `setUp` 原形（四格 swap、漏兩格）⇒ 必紅。"""
        injected = ("class Leaky(unittest.TestCase):\n"
                    "    def setUp(self):\n"
                    "        for name, value in (('quota_cache_path', None),\n"
                    "                            ('quota_latch_path', None)):\n"
                    "            self._swap(qg, name, value)\n")
        problems = trace_isolation_problems(injected)
        self.assertEqual(len(problems), 1, problems)
        self.assertIn("quota_trace_path", problems[0])

    def test_the_shared_helper_counts_as_isolation(self) -> None:
        """對照組：走 `_TRACE_ISOLATION` 的類別必須放行，否則沒有人會用那個共用格。"""
        self.assertEqual(trace_isolation_problems(
            "class Fine(unittest.TestCase):\n"
            "    def setUp(self):\n"
            "        for n, v in (('quota_cache_path', None), *_TRACE_ISOLATION(self)):\n"
            "            self._swap(qg, n, v)\n"), [])

    def test_a_class_that_never_touches_the_cache_is_out_of_scope(self) -> None:
        """射程控制組：沒有碰額度快取的類別不得被這道鎖波及（假紅會讓它被關掉）。"""
        self.assertEqual(trace_isolation_problems(
            "class Unrelated(unittest.TestCase):\n"
            "    def test_x(self):\n        pass\n"), [])

    def test_own_pid_line_is_reported(self) -> None:
        pid = os.getpid()
        after = (json.dumps({"pid": pid, "source": "x"}) + "\n").encode()
        problems = foreign_trace_growth_problems(b"", after, pid)
        self.assertEqual(len(problems), 1, problems)
        self.assertIn(str(pid), problems[0])

    def test_foreign_pid_line_is_tolerated(self) -> None:
        after = (json.dumps({"pid": 999999, "source": "no-account-key"}) + "\n").encode()
        self.assertEqual(foreign_trace_growth_problems(b"", after, os.getpid()), [])

    def test_a_line_that_cannot_be_attributed_is_a_problem(self) -> None:
        """無法解析的一行（非 JSON／JSON 但缺 `pid` 欄）都算歸因失敗，一律 fail-loud。"""
        for label, added in (
            ("非 JSON", b"not json at all\n"),
            ("缺 pid 欄", (json.dumps({"source": "x"}) + "\n").encode()),
        ):
            with self.subTest(label=label):
                problems = foreign_trace_growth_problems(b"", added, os.getpid())
                self.assertEqual(len(problems), 1, problems)

    def test_no_growth_is_clean(self) -> None:
        same = b'{"pid": 1}\n'
        self.assertEqual(foreign_trace_growth_problems(same, same, os.getpid()), [])

    def test_rotation_only_judges_lines_within_after(self) -> None:
        """`after` 不以 `before` 為前綴（檔案被輪替）時，只看 `after` 內的行。"""
        pid = os.getpid()
        before = (json.dumps({"pid": pid, "source": "old-file-before-rotation"}) + "\n").encode()
        after = (json.dumps({"pid": pid, "source": "new-file-after-rotation"}) + "\n").encode()
        self.assertFalse(after.startswith(before), "前提失效：after 必須不是 before 的延伸")
        problems = foreign_trace_growth_problems(before, after, pid)
        self.assertEqual(len(problems), 1, problems)
        self.assertIn("new-file-after-rotation", problems[0])
        self.assertNotIn("old-file-before-rotation", problems[0])

    def test_the_real_production_trace_is_untouched_by_this_module(self) -> None:
        """行為面（靜態判準之外的那一半）：現在跑一遍那兩個類別，真檔不准新增**本測試
        行程自己**寫的行。
        史料搬至 CrossPlatform_R189_SessionGate_Family_Lock_Audit_Evidence.md〈九-F〉§48。"""
        own_pid = os.getpid()
        real = qg.quota_trace_path()
        before = real.read_bytes() if real.exists() else b""
        suite = unittest.TestLoader().loadTestsFromNames(
            [f"{__name__}.QuotaUnmeasurableFanoutTest",
             f"{__name__}.QuotaDecisionEntryIsSingleTest"])
        _run_nested_suite(suite)
        after = real.read_bytes() if real.exists() else b""
        problems = foreign_trace_growth_problems(before, after, own_pid)
        self.assertEqual(problems, [], f"跑測試把紀錄寫進了生產痕跡 {real}：{problems}")
        self.assertEqual(os.environ.get(guard.SENTINEL_OFF_ENV), "1",
                         "巢狀 runner 把哨兵 pin 沖掉了 ⇒ 本模組**在這一支之後**就再也"
                         "擋不住「同行程測試註冊真 launchd job」（SA84-01 的本體）")


class ZSentinelPinOutlivesEveryNestedRunnerTest(unittest.TestCase):
    """R84／SA84-01：pin 順序不變式；類名/方法名排序取捨完整立案見證據檔 §I-19（R92 搬出）。"""

    def test_after_the_nested_runner_the_pin_is_still_up(self) -> None:
        self.assertEqual(os.environ.get(guard.SENTINEL_OFF_ENV), "1",
                         "巢狀 runner 之後 pin 不見了 ⇒ 本模組後半段的每一支測試都可能"
                         "在開發者機器上註冊一支永遠沒人收的 launchd job")

    def test_red_a_raw_nested_runner_really_does_flush_the_module_cleanups(self) -> None:
        """自證有牙 ＋ 根因的可執行證據：**不**經 `_run_nested_suite` 就真的會被沖掉。
        史料搬至 CrossPlatform_R189_SessionGate_Family_Lock_Audit_Evidence.md〈九-F〉§49。"""
        global _SENTINEL_PIN_ORIGINAL
        probe_original = "0-test-red-probe-not-a-real-env-value"
        saved_original = _SENTINEL_PIN_ORIGINAL
        _SENTINEL_PIN_ORIGINAL = probe_original
        suite = unittest.TestLoader().loadTestsFromNames(
            [f"{__name__}.{type(self).__name__}"
             ".test_after_the_nested_runner_the_pin_is_still_up"])
        try:
            unittest.TextTestRunner(stream=io.StringIO(), verbosity=0).run(suite)
            self.assertEqual(os.environ.get(guard.SENTINEL_OFF_ENV), probe_original,
                             "巢狀 runner 竟然沒有 flush module cleanup")
        finally:
            _SENTINEL_PIN_ORIGINAL = saved_original
            _pin_sentinel_off()
            unittest.addModuleCleanup(_unpin_sentinel_off)

    def test_every_nested_runner_in_this_module_goes_through_the_helper(self) -> None:
        """機械物而非自律：下一個人再開一個巢狀 runner 而沒走 helper 時，這一格會紅。

        只靠上面兩格是不夠的——它們量的是「今天這一支」，而缺陷的形狀正是「**任何人都
        可以再開一個**」（同 C3-B 把排程 Action 的射程由一份手寫路徑改成全庫掃描的判例）。
        """
        tree = ast.parse(Path(__file__).read_text(encoding="utf-8"))
        owners = [fn.name for fn in ast.walk(tree)
                  if isinstance(fn, ast.FunctionDef)
                  and any(isinstance(c, ast.Call)
                          and getattr(c.func, "attr", "") == "TextTestRunner"
                          for c in ast.walk(fn))]
        self.assertTrue(owners, "一個巢狀 runner 都掃不到 ⇒ 判準空轉（錨漂掉了）")
        allowed = {"_run_nested_suite",       # 唯一的正門
                   # 上面那支紅端自證：它的**主題**就是「不走正門會怎樣」。
                   "test_red_a_raw_nested_runner_really_does_flush_the_module_cleanups"}
        self.assertEqual(
            sorted(set(owners) - allowed), [],
            "有巢狀 runner 沒走 `_run_nested_suite` ⇒ 它會把整個模組的哨兵 pin 沖掉，"
            "而表徵是「某一支不相干的測試在 pytest 下紅、在 unittest 下綠」")


class QuotaUnmeasurableFanoutTest(unittest.TestCase):
    """WHY 全文搬至 CrossPlatform_Guard_Line_History.md〈R115 round-label-ok
    cbg QuotaUnmeasurableFanoutTest WHY〉節。"""

    def setUp(self) -> None:
        self.tmp = _tmpdir(self, "quota-gate-")
        self.calls: list[int] = []
        for name, value in (("quota_cache_path", lambda: self.tmp / "c.json"),
                            ("fanout_ledger_path", lambda: self.tmp / "l.jsonl"),
                            ("quota_latch_path", lambda: self.tmp / "latch.json"),
                            ("claim_refresh_slot", lambda: True),
                            *_TRACE_ISOLATION(self)):
            self._swap(qg, name, value)
        sink = open(os.devnull, "w", encoding="utf-8")
        self.addCleanup(sink.close)
        self._swap(sys, "stderr", sink)

    def _swap(self, obj: object, name: str, value: object) -> None:
        old = getattr(obj, name)
        setattr(obj, name, value)
        self.addCleanup(setattr, obj, name, old)

    def _endpoint(self, pct: float | None) -> None:
        """假端點：不碰網路，但把真取數器會做的事做完（寫進 `quota_cache_path()`）。"""
        # R83：簽章要跟著 production 走（多了 `event`）。假的比真的窄時，**受測碼會 TypeError
        # 而不是回答錯**，而那個紅的原因與被測性質無關（同 `_quota_cache` 的 schema 教訓）。
        def fake(timeout: int = qg.QUOTA_SYNC_TIMEOUT_SECONDS, *, event: str = "") -> bool:
            self.calls.append(timeout)
            if pct is None:
                return False
            _quota_cache(self.tmp, pct).replace(qg.quota_cache_path())
            return True
        self._swap(qg, "refresh_quota_blocking", fake)

    def _burst(self, n: int = 42, transcript: str = "") -> int:
        """回「被擋下幾次」。"""
        return sum(_gate({"hook_event_name": "PreToolUse", "tool_name": "Agent",
                          "transcript_path": transcript}) == 2 for _ in range(n))

    def test_a_stale_cache_is_not_a_blanket_allow(self) -> None:
        _quota_cache(self.tmp, 99.0, age=600).replace(qg.quota_cache_path())
        self._endpoint(99.0)
        self.assertEqual(self._burst(), 42, "快取過期 ⇒ 42 個扇出整批通過（缺口原形）")
        self.assertEqual(len(self.calls), 1,
                         "成本必須是「一次呼叫」不是「每次派發一次」——量測是有代價的，"
                         "而 42 次同步網路呼叫會讓這道閘自己被關掉")

    def test_a_missing_cache_is_not_a_blanket_allow(self) -> None:
        self._endpoint(99.0)
        self.assertEqual(self._burst(), 42, "沒有快取 ⇒ 42 個扇出整批通過（缺口原形）")

    def test_a_fresh_cache_never_reaches_for_the_network(self) -> None:
        """控制組：新鮮就直接判，一次都不准碰端點（否則 TTL 這個概念就沒有意義了）。"""
        _quota_cache(self.tmp, 99.0, age=1).replace(qg.quota_cache_path())
        self._endpoint(99.0)
        self.assertEqual((self._burst(), self.calls), (42, []))

    def test_a_dead_endpoint_falls_through_to_the_transcript_floor(self) -> None:
        """L3 地板：ADR §2.1 與 Quota_Review D03 都拿它替 L4 不節流辯護，而
        `quota_gate()` **一次都沒呼叫過** `unhandled_limit_event()` ⇒ 那層地板當時只
        存在於文件裡。這一條是它真的接上的憑證。"""
        main = self.tmp / "sid.jsonl"
        main.write_text("\n".join([
            json.dumps({"type": "assistant", "timestamp": "2026-08-07T18:00:00Z",
                        "message": {"model": "claude-opus-5", "usage": {"input_tokens": 5}}}),
            json.dumps({"type": "assistant", "timestamp": "2026-08-07T18:36:53Z",
                        "message": {"model": guard.SYNTHETIC_MODEL,
                                    "content": [{"text": _REAL_SESSION_LIMIT}]}}),
        ]) + "\n", encoding="utf-8", newline="\n")
        self._endpoint(None)
        self.assertEqual(self._burst(transcript=str(main)), 42)

    def test_a_dead_endpoint_with_no_evidence_falls_back_to_the_degraded_cap(self) -> None:
        """量不到時 cap 退回 `degraded_cap`、永不 halt、永不為 0（`decide` 保證 `>=1`）。
        R82 裁決 D-8 的三層拆解沿革已搬至 CrossPlatform_R127_Guard_Prose_Migration.md。"""
        self._endpoint(None)
        cap = quota_policy.DEFAULT_POLICY.degraded_cap
        blocked = self._burst()
        self.assertEqual(blocked, 42 - cap,
                         f"量不到時放行了 {42 - blocked} 次（cap 應為 {cap}）")
        self.assertGreater(42 - blocked, 0, "量不到不得變成靜默鎖死（cap 必須 >0）")


# ═══════════ R81 收斂：**多行程** barrier 回歸鎖（B1／B3）——為什麼不是 Pool.map／
# 執行緒（跨行程檔案語意，行程內結構上量不到）。量出來的判準差異（Pool.map CLAIM=1
# vs barrier CLAIM=16、單行程版零鑑別力）原文＝Resume 證據檔 §L-3.17。
_BARRIER_WORKER = '''\
import json, sys, time
from datetime import datetime
from pathlib import Path
sys.path.insert(0, sys.argv[1])
sys.path.insert(0, sys.argv[2])
import context_budget_guard as guard
import quota_gate as qg
def gate(payload):
    return qg.quota_gate(payload, blocking=guard.BLOCKING_TOOLS,
                         latch_read=guard.announced_latches,
                         latch_write=guard.remember_latch,
                         plan_writer=guard.write_resume_plan,
                         waker=guard.arm_quota_wakeup)
job, target, start, count = sys.argv[3], sys.argv[4], float(sys.argv[5]), int(sys.argv[6])
if job == "gate-slow":          # DEF-200-451：慢替身取數；target＝urlopen 計數檔
    import urllib.request
    import quota_meter
    quota_meter.token_detail = lambda *a, **k: ("tok-fake", quota_meter.REASON_OK)
    body = json.dumps({
        "five_hour": {"utilization": 19.0, "resets_at": "2099-01-01T05:00:00+00:00"},
        "seven_day": {"utilization": 31.0, "resets_at": "2099-01-03T18:00:00+00:00"}}).encode()
    class Resp:
        status, headers = 200, {}
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def read(self): return body
    def slow(req, timeout=None, **kw):
        with open(target, "a") as log:
            print("urlopen", file=log)
        time.sleep(0.4)
        return Resp()
    urllib.request.urlopen = slow
while time.time() < start:      # 壁鐘 barrier：所有行程在同一瞬間被放行
    pass
if job == "dispatch":
    now = datetime.now().astimezone()
    made = sum(qg.claim_dispatch(Path(target), now) is not None for _ in range(count))
    print(made)
elif job == "claim":
    print("CLAIM" if qg.claim_refresh_slot() else "SKIP")
elif job == "gate":
    print(gate({"hook_event_name": "PreToolUse", "tool_name": "Agent",
                "transcript_path": target}))
elif job == "gate-slow":
    print(gate({"hook_event_name": "PreToolUse", "tool_name": "Agent",
                "transcript_path": ""}))
'''


def _barrier_run(tmp: Path, job: str, target: str, procs: int, each: int = 1,
                 lead: float = 2.0) -> list[str]:
    """`procs` 個獨立行程、壁鐘對齊，回每一個的 stdout（已 strip）。"""
    worker = tmp / "_barrier_worker.py"
    worker.write_text(_BARRIER_WORKER, encoding="utf-8", newline="\n")
    env = _isolated_env(tmp)
    start = str(time.time() + lead)
    argv = [sys.executable, str(worker), str(_HOOK.parent),
            str(_REPO_ROOT / "tools" / "lib"), job, target, start, str(each)]
    running = [subprocess.Popen(argv, env=env, stdout=subprocess.PIPE,
                                stderr=subprocess.DEVNULL, encoding="utf-8",
                                errors="replace") for _ in range(procs)]
    return [communicate_bounded(proc)[0].strip() for proc in running]


class FanoutLedgerConcurrencyTest(unittest.TestCase):
    """🔴 SD-B1：派發帳在併發下掉行／撕行 ⇒ 節流器兩個方向都會錯。
    四組 barrier 實測數字原文＝Resume 證據檔 §L-3.18。"""

    def setUp(self) -> None:
        self.tmp = _tmpdir(self, "ledger-mp-")
        self.root = self.tmp / "dispatch.d"
        self.now = datetime.now(UTC).astimezone()

    def test_a_barrier_aligned_burst_loses_nothing(self) -> None:
        """本鎖的主牙：8 行程 × 40 筆同時寫，一筆都不准掉、一筆都不准撕。"""
        made = sum(int(line) for line in
                   _barrier_run(self.tmp, "dispatch", str(self.root), 8, 40))
        live, unreadable = _ledger().count_dispatches(self.root, 0.0)
        self.assertEqual((made, live, unreadable), (320, 320, 0),
                         f"併發下掉帳／撕帳（記了 {made}、讀回 {live}、讀不懂 {unreadable}）")

    def test_the_counter_is_actually_sensitive_to_a_lost_record(self) -> None:
        """注入組：證明上一條不是恆綠——真的掉了 K 筆時，計數必須跟著少 K。
        史料搬至 CrossPlatform_R189_SessionGate_Family_Lock_Audit_Evidence.md〈九-F〉§50。"""
        for _ in range(10):
            _ledger().claim_dispatch(self.root, self.now.timestamp())
        for entry in sorted(self.root.iterdir())[:3]:
            entry.unlink()
        self.assertEqual(_ledger().count_dispatches(self.root, 0.0)[0], 7)

    def test_an_unreadable_entry_is_counted_and_announced(self) -> None:
        """SD-B1 required_change ②：讀不懂的記錄不得被靜默跳過。

        舊版 `live_dispatches` 對解析失敗的行 `except ValueError: continue` ⇒ 撕行被
        丟掉、帳目變小，而變小的方向正好是「看起來還有預算」。
        """
        _ledger().claim_dispatch(self.root, self.now.timestamp())
        (self.root / "not-one-of-ours.txt").write_text("x", encoding="utf-8", newline="\n")
        self.assertEqual(_ledger().count_dispatches(self.root, 0.0), (1, 1))
        spoken = _capture_stderr(
            lambda: qg.live_dispatches(self.root, self.now), self.tmp)
        self.assertIn("讀不懂", spoken, "撕帳被靜默吞掉了")

    def test_a_denied_call_hands_its_budget_straight_back(self) -> None:
        """SA-B6 的新形態：撤銷是 `unlink` 自己那一個目錄項，不是第二次 append。"""
        kept = [_ledger().claim_dispatch(self.root, self.now.timestamp())
                for _ in range(2)]
        for _ in range(20):
            entry = _ledger().claim_dispatch(self.root, self.now.timestamp())
            self.assertTrue(_ledger().release_dispatch(entry))
        self.assertEqual(qg.live_dispatches(self.root, self.now), len(kept))

    def test_the_window_rolls_and_prunes(self) -> None:
        old = self.now.timestamp() - qg.FANOUT_WINDOW_SECONDS - 10
        for _ in range(9):
            _ledger().claim_dispatch(self.root, old)
        self.assertEqual(qg.live_dispatches(self.root, self.now), 0)
        self.assertEqual(list(self.root.iterdir()), [],
                         "滾出視窗的目錄項沒有被清掉 ⇒ append-only 會永遠長大")


class PhantomCountNoLongerBlocksTest(unittest.TestCase):
    """WHY 全文搬至 CrossPlatform_Guard_Line_History.md〈R115 round-label-ok
    cbg PhantomCountNoLongerBlocksTest WHY〉節。"""

    def setUp(self) -> None:
        self.tmp = _tmpdir(self, "phantom-")
        self.transcript = str(_write_jsonl(self.tmp / "s.jsonl", [36_000]))
        _quota_cache(self.tmp, 90.0)

    def test_the_ledger_matches_exactly_what_got_through(self) -> None:
        codes = [int(x) for x in
                 _barrier_run(self.tmp, "gate", self.transcript, 20)]
        allowed = codes.count(0)
        self.assertEqual(len(codes), 20)
        live = qg.live_dispatches(self.tmp / qg.FANOUT_LEDGER_NAME,
                                     datetime.now(UTC).astimezone())
        self.assertEqual(live, allowed,
                         f"帳上 {live} 筆、實際放行 {allowed} 次 ⇒ 幽靈計數／掉帳")
        lone = int(_barrier_run(self.tmp, "gate", self.transcript, 1)[0])
        cap = _decision((("session", 90.0, 3600.0),)).cap
        self.assertEqual(lone == 0, live + 1 <= cap,
                         "單獨派 1 個 Agent 的判定與帳上實數不一致 ⇒ 被幽靈計數擋下")


class RefreshSlotConcurrencyTest(unittest.TestCase):
    """WHY 全文搬至 CrossPlatform_Guard_Line_History.md〈R115 round-label-ok
    cbg RefreshSlotConcurrencyTest WHY〉節。"""

    def setUp(self) -> None:
        self.tmp = _tmpdir(self, "claim-mp-")

    def test_exactly_one_of_sixteen_wins_the_ttl_slot(self) -> None:
        out = _barrier_run(self.tmp, "claim", str(self.tmp / "unused"), 16)
        self.assertEqual((out.count("CLAIM"), out.count("SKIP")), (1, 15),
                         f"同一個 TTL 視窗內有 {out.count('CLAIM')} 個行程同時打端點")

    def test_the_slot_reopens_after_the_ttl(self) -> None:
        """反向對照：只鎖「搶不到」不鎖「到期換屆」，會做出一個永遠不再刷新的節流器。"""
        stamp = self.tmp / "s.stamp"
        self.assertTrue(_ledger().claim_once(stamp, 60.0, now=1000.0))
        self.assertFalse(_ledger().claim_once(stamp, 60.0, now=1000.0))
        self.assertTrue(_ledger().claim_once(stamp, 60.0, now=1e12),
                        "TTL 過了還搶不到 ⇒ 這個節流器會把刷新永久關掉")

    def test_a_losing_hook_never_reads_a_refresh_in_flight_as_unmeasurable(self) -> None:
        """DEF-200-451（行為鎖：只鎖「恰一人搶到」放過了輸家怎麼辦）。4 個並發 PreToolUse
        Agent、快取過期、取數 0.4 秒：名額一人贏，HTTP 在飛那 0.4 秒裡輸家此前把快取讀成「量不
        到」⇒ 套 `degraded_cap=2`，第 3 個輸家被擋（rc=2）並對模型印假的「取數失敗」——真實
        痕跡 57 筆這型零筆真失敗。輸家等贏家（有界）再判：零擋、零通知、零痕跡、端點恰打一次。"""
        _quota_cache(self.tmp, 40.0, age=qg.QUOTA_CACHE_TTL_SECONDS * 3)
        calls = self.tmp / "urlopen.log"
        out = _barrier_run(self.tmp, "gate-slow", str(calls), 4)
        self.assertEqual([o.splitlines()[0] for o in out], ["0"] * 4,
                         "名額輸家被擋（rc=2）⇒ 贏家補量還在飛時被當成量不到")
        self.assertEqual([o for o in out if "\n" in o], [],
                         "輸家對模型說了話（額度量不到的假警報）")
        self.assertFalse((self.tmp / qg.QUOTA_TRACE_NAME).exists(), "留下降級痕跡＝有人被判量不到")
        urlopens = len(calls.read_text(encoding="utf-8").split()) if calls.is_file() else 0
        self.assertEqual(urlopens, 1, "端點不是恰好被打一次 ⇒ 節流器失效、或贏家沒補成")

    def test_a_loser_waits_only_while_the_winner_is_in_flight(self) -> None:
        """DEF-200-451 的**條件與上界**：只在贏家還在飛（戳記年齡 < 預算）時輪詢；不在飛就立刻
        放手——否則每個「快取本來就壞了」的行程都白等一整輪，等待本身變成新的延遲來源。
        時鐘與睡眠皆注入，零真實等待。"""
        ledger, stamp, clock, polls = _ledger(), self.tmp / "w.stamp", [1000.0], []
        stamp.write_text("", encoding="utf-8")

        def run(age: float, lands_on: int) -> bool:
            polls.clear()
            os.utime(stamp, (clock[0] - age, clock[0] - age))

            def probe() -> bool:
                polls.append(clock[0])
                return len(polls) >= lands_on

            return ledger.await_winner(
                stamp, 4.0, probe, clock=lambda: clock[0], mono=lambda: clock[0],
                sleep=lambda step: clock.__setitem__(0, clock[0] + step))

        self.assertTrue(run(1.0, 3), "贏家在預算內落地卻沒等到")
        self.assertEqual(len(polls), 3, "輪詢次數不對（沒等夠或等過頭）")
        t0 = clock[0]
        self.assertFalse(run(1.0, 10 ** 6), "贏家永遠不落地卻回了真")
        self.assertLessEqual(clock[0] - t0, 4.0 - 1.0 + 0.05 + 1e-9, "等待超過剩餘預算 ⇒ 沒有上界")
        self.assertFalse(run(9.0, 1), "贏家早已不在飛（戳記 9 秒 > 預算）卻還在等")
        self.assertEqual(polls, [], "不在飛卻仍然輪詢了")
        stamp.unlink()
        self.assertFalse(ledger.await_winner(stamp, 4.0, lambda: True, clock=lambda: clock[0]),
                         "沒有戳記＝沒有贏家，不得回真")

    def test_a_wall_clock_step_back_cannot_unbound_the_wait(self) -> None:
        """DEF-200-451：等待上界是**時長**，不是牆鐘上的某一刻。戳記年齡必須讀牆鐘
        （mtime 在牆鐘域），但迴圈期限若也讀牆鐘，等待中途時鐘被往回撥（校時、VM 還原）
        就把期限推到一小時後——要撐到 hook 逾時（PreToolUse 10 秒）才收尾，而逾時＝
        fail-open。期限改用單調鐘。"""
        ledger, stamp, polls, stepped = _ledger(), self.tmp / "w.stamp", [], []
        stamp.write_text("", encoding="utf-8")

        def wall() -> float:
            return time.time() - (3600.0 if stepped else 0.0)

        def never_lands() -> bool:
            polls.append(1)
            stepped.append(True)   # 第一次輪詢之後，牆鐘整整被往回撥 1 小時
            # 拋出＝紅，不是卡死
            self.assertLess(len(polls), 400, "牆鐘倒退後迴圈不再有界")
            return False

        self.assertFalse(
            ledger.await_winner(stamp, 0.3, never_lands, step=0.01, clock=wall))
        self.assertLess(len(polls), 100, "等待沒有在單調鐘的預算內結束")

    def test_a_loser_inside_the_expiry_sliver_waits_the_turnover_out(self) -> None:
        """DEF-200-451 殘餘（次秒視窗）：快取 `measured_at` 截斷到秒、名額戳記是 ns，同
        一牆鐘秒內 claim＋寫快取時，快取比名額早 0～0.8 秒過期——這段視窗裡快取已 stale、
        名額仍被持有、**沒有人在飛**，`await_winner()` 無人可等，輸家直接說假的「量不
        到」。戳記將於 `grace` 秒內到期 ⇒ 等到換屆再搶一次；離到期還遠或剛佔（在飛）不是
        這條路的事。時鐘與睡眠皆注入，零真實等待。"""
        ledger, stamp, naps = _ledger(), self.tmp / "s.stamp", []
        clock = [time.time()]
        stamp.write_text("", encoding="utf-8")

        def nap(seconds: float) -> None:
            naps.append(seconds)
            clock[0] += seconds

        def within(age: float | None = None) -> bool:
            if age is not None:
                os.utime(stamp, (clock[0] - age, clock[0] - age))
            naps.clear()
            return ledger.claim_once_within(
                stamp, 180.0, 1.0, clock=lambda: clock[0], sleep=nap)

        self.assertTrue(within(179.6), "戳記 0.4 秒後到期，卻沒等換屆就放棄")
        self.assertEqual(len(naps), 1, naps)
        self.assertTrue(0.4 <= naps[0] <= 1.0, f"等的不是『到期為止』：{naps}")
        os.utime(stamp, (clock[0], clock[0]))          # 換屆後的新戳記
        self.assertFalse(within(), "同一個 TTL 又搶到一次")
        for age in (100.0, 178.9, 0.5):
            with self.subTest(age=age):
                self.assertFalse(within(age), "不在到期次秒視窗內卻搶到了")
                self.assertEqual(naps, [], "不在視窗內不該等")
        stamp.unlink()
        self.assertTrue(within(), "沒有戳記＝第一個到的就是贏家")
        self.assertEqual(naps, [], "沒有戳記不該等")

    def test_the_final_claim_after_the_wait_runs_under_the_short_lock(self) -> None:
        """換屆那一搶必須在短鎖內：`claim_once` 的 stat→unlink→create 之間可被插隊（6 個
        行程同時搶換屆，300 輪中 40 輪選出 2 個補量者），一群輸家在同一刻醒來正是這個形
        狀。驚群版的選舉測試（下一條）對「拿掉鎖」只有機率鑑別力，本條是確定性的牙：搶的
        當下鎖檔必須在。"""
        ledger, stamp, seen, clock = _ledger(), self.tmp / "l.stamp", [], [time.time()]
        stamp.write_text("", encoding="utf-8")
        os.utime(stamp, (clock[0] - 179.6, clock[0] - 179.6))
        real, lock = ledger.claim_once, stamp.with_name(stamp.name + ".lock")

        def spy(path: Path, ttl: float, now: float | None = None) -> bool:
            seen.append(lock.exists())
            return real(path, ttl, now)

        with unittest.mock.patch.object(ledger, "claim_once", spy):
            self.assertTrue(ledger.claim_once_within(
                stamp, 180.0, 1.0, clock=lambda: clock[0],
                sleep=lambda seconds: clock.__setitem__(0, clock[0] + seconds)))
        self.assertEqual(seen, [False, True], "首搶無鎖、等完換屆後的那一搶必須持鎖")
        self.assertFalse(lock.exists(), "鎖沒有釋放")

    def test_waiters_at_the_turnover_still_elect_exactly_one_refresher(self) -> None:
        """等換屆不得破壞「每個 TTL 只有一人補量」：6 個搶輸者同時落在到期次秒視窗、一起
        醒來搶，換屆只選出一個，其餘仍回 False 走在飛輸家的路。"""
        ledger, stamp, results = _ledger(), self.tmp / "t.stamp", []
        stamp.write_text("", encoding="utf-8")
        past = time.time() - 1.7                      # ttl 2.0 ⇒ 0.3 秒後到期
        os.utime(stamp, (past, past))
        start = threading.Barrier(6)

        def waiter() -> None:
            start.wait()
            results.append(ledger.claim_once_within(stamp, 2.0, 1.0))

        threads = [threading.Thread(target=waiter) for _ in range(6)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        won = results.count(True)
        self.assertEqual(won, 1, f"換屆選出 {won} 個補量者：{results}")


class RefreshSlotLoserWaitsTest(unittest.TestCase):
    """DEF-200-451：同行程版——贏家以執行緒模擬（名額戳記先佔、快取稍後落地），輸家走**真的**
    `claim_once`（不 swap `claim_refresh_slot`）。取數器換成「被呼叫即失敗」的替身：輸家若越權去
    補量，測試會紅而不是去打真端點。「有沒有等」一律量 sleep 呼叫（`_spy_on_sleeps`）、不量牆鐘：
    牆鐘量的是機器快慢不是被測行為（DEF-200-509，windows-compat-ci run 38028353084 量到 2.9s）。"""

    def setUp(self) -> None:
        self.tmp = _tmpdir(self, "loser-wait-")
        self.cache = self.tmp / "c.json"
        for name, value in (("quota_cache_path", lambda: self.cache),
                            ("fanout_ledger_path", lambda: self.tmp / "l.d"),
                            ("quota_latch_path", lambda: self.tmp / "latch.json"),
                            ("quota_meter", _FakeMeter("loser-must-not-fetch")),
                            *_TRACE_ISOLATION(self)):
            old = getattr(qg, name)
            setattr(qg, name, value)
            self.addCleanup(setattr, qg, name, old)
        old = qg.pace_contract.contract_path
        qg.pace_contract.contract_path = lambda: self.tmp / "autosdd_pace.json"
        self.addCleanup(setattr, qg.pace_contract, "contract_path", old)
        _quota_cache(self.tmp, 40.0, age=600).replace(self.cache)       # 過期
        qg.refresh_stamp_path().write_text("", encoding="utf-8")        # 贏家已佔名額

    def _winner_lands(self, after: float) -> None:
        def land() -> None:
            time.sleep(after)
            fresh = _quota_cache(self.tmp, 40.0)
            for _ in range(100):   # Windows：輸家正讀著目的檔時 replace 會 PermissionError ⇒ 重試
                try:
                    fresh.replace(self.cache)
                    return
                except OSError:
                    time.sleep(0.01)

        thread = threading.Thread(target=land)
        thread.start()
        self.addCleanup(thread.join)

    def _gate(self, event: str = "PreToolUse", tool: str = "Agent") -> tuple[int, str]:
        err = io.StringIO()
        with contextlib.redirect_stderr(err), contextlib.redirect_stdout(io.StringIO()):
            rc = _gate({"hook_event_name": event, "tool_name": tool, "transcript_path": ""},
                       event=event)
            qg.flush_to_model()   # 排空 emit_to_model 的累積，不留給 atexit／後面的測試
        return rc, err.getvalue()

    def _spy_on_sleeps(self) -> list[float]:
        """兩個等待原語（`claim_once_within`／`await_winner`）的 `sleep` 換成「記下秒數、照睡」，
        回記錄串列——行為不變。`sleep` 在兩者都是 keyword-only、`quota_gate` 也從不傳它，覆寫不吃
        呼叫端設定。"""
        naps: list[float] = []

        def nap(seconds: float) -> None:
            naps.append(seconds)
            time.sleep(seconds)

        def spying(real):
            @functools.wraps(real)   # `__wrapped__` ⇒ inspect.signature 仍讀得到原簽章
            def wrapper(*args, **kwargs):
                return real(*args, **{**kwargs, "sleep": nap})

            return wrapper

        for name in ("claim_once_within", "await_winner"):
            real = getattr(qg.quota_ledger, name)
            setattr(qg.quota_ledger, name, spying(real))
            self.addCleanup(setattr, qg.quota_ledger, name, real)
        return naps

    def test_a_loser_inside_the_winners_flight_judges_on_the_fresh_reading(self) -> None:
        """連打 4 次：修前全落在贏家落地之前 ⇒ 全當量不到，第 3、4 次 rc=2；修後第一次等到
        新讀數，之後都是新鮮快取。"""
        self._winner_lands(0.3)
        results = [self._gate() for _ in range(4)]
        self.assertEqual([rc for rc, _ in results], [0] * 4, "輸家把在飛的補量當量不到而擋人")
        self.assertEqual("".join(err for _, err in results), "", "輸家說了量不到")
        self.assertFalse(qg.quota_trace_path().exists(), "留下降級痕跡")

    def test_a_post_tool_use_loser_does_not_raise_the_false_alarm_either(self) -> None:
        """PostToolUse 對註冊面每個工具都判（不只扇出）⇒ 同一個缺口在這條路上以「假警報」出現
        （平行 Bash 其中一支印「取數失敗」，而那一刻贏家的補量正要成功）。"""
        self._winner_lands(0.3)
        results = [self._gate("PostToolUse", "Bash") for _ in range(3)]
        self.assertEqual("".join(err for _, err in results), "", "輸家對模型印了量不到的假警報")

    def test_a_loser_after_the_flight_window_is_not_kept_waiting(self) -> None:
        """對照：贏家早已不在飛（戳記 30 秒、仍在 TTL 內所以輸家照樣輸）⇒ 立刻判量不到，且仍
        要說出口——等待是有條件的，不是把量不到的通知一併吃掉。"""
        sleeps = self._spy_on_sleeps()
        os.utime(qg.refresh_stamp_path(), (time.time() - 30, time.time() - 30))
        _, err = self._gate()
        self.assertEqual(sleeps, [], "贏家不在飛卻等了（預算 4 秒）")
        self.assertIn("量不到", err, "真的量不到時不得靜默")

    def test_a_winner_whose_refresh_failed_is_never_kept_waiting(self) -> None:
        """贏家補量失敗後不得再等「贏家」——那就是它自己。等的話每個真失敗的 TTL 視窗都多燒一整個
        預算（4 秒；PreToolUse 的 hook 逾時只有 10 秒）。戳記是剛佔的（年齡≈0）、取數器立刻失敗。"""
        old = qg.claim_refresh_slot
        qg.claim_refresh_slot = lambda: True
        self.addCleanup(setattr, qg, "claim_refresh_slot", old)
        sleeps = self._spy_on_sleeps()
        _, err = self._gate()
        self.assertEqual(sleeps, [], "贏家補量失敗後還在等自己（預算 4 秒）")
        self.assertIn("取數失敗", err, "真失敗路徑必須說取數失敗")

    def test_the_wait_is_bounded_when_the_winner_never_lands(self) -> None:
        """贏家的取數逾時就是沒有讀數：輸家至多等到預算用完，然後老實說量不到。「有等」＝間諜記到
        sleep；「有界」＝sleep 總和 ≤ 預算＋兩格 step（先判期限、睡完才見過期＝一格；Windows 單調鐘
        約 15.6ms 粒度讓判斷再晚一拍＝一格）。總和只當上界：慢機讓它變小，當下界就是量機器快慢。"""
        old = qg.QUOTA_SYNC_TIMEOUT_SECONDS
        qg.QUOTA_SYNC_TIMEOUT_SECONDS = 1.5
        self.addCleanup(setattr, qg, "QUOTA_SYNC_TIMEOUT_SECONDS", old)
        sleeps = self._spy_on_sleeps()
        os.utime(qg.refresh_stamp_path(), None)       # 戳記重蓋成「剛佔」：剩餘預算≈1.5s
        _, err = self._gate()
        step = inspect.signature(qg.quota_ledger.await_winner).parameters["step"].default
        bound = qg.QUOTA_SYNC_TIMEOUT_SECONDS + 2 * step
        self.assertTrue(sleeps, "輸家沒有等（預算內一次 sleep 都沒有）")
        self.assertLessEqual(sum(sleeps), bound, f"等待總和 {sum(sleeps):.2f}s > 上界 {bound:.2f}s")
        self.assertIn("量不到", err)

    def test_pace_state_loser_also_waits_and_never_fetches(self) -> None:
        """`--pace` 同型缺口：輸家直接回過期快取 ⇒ 派工前問「現在可派幾個」得到退化值。"""
        self._winner_lands(0.3)
        state = qg.pace_state(datetime.now().astimezone())
        self.assertTrue(state.usable(), "pace_state 輸家沒等到贏家的讀數")

    def test_pace_for_an_unmeasured_state_says_unmeasured_not_no_reset(self) -> None:
        """DEF-200-452 的 `--pace` 出口（誤擋訊息之外另一個印出同句的地方）。"""
        os.utime(qg.refresh_stamp_path(), (time.time() - 30, time.time() - 30))
        text = RIO.pace_report(now=datetime.now().astimezone())
        self.assertIn("band=unmeasured", text, "前提：這份報告該是量不到")
        for phrase in ("提額", "不會自己解除", "沒有 reset 可以等"):
            self.assertNotIn(phrase, text, f"量不到被印成「{phrase}」")

    def _real_meter_counting_urlopen(self) -> list[str]:
        """換回**真的** `quota_meter`，只把憑證與網路關進替身；回 urlopen 呼叫紀錄（長度＝
        打端點的次數）。要驗的是「端點被打了幾次」，替掉整個取數器就量不到這件事。"""
        body = json.dumps({
            "five_hour": {"utilization": 19.0, "resets_at": "2099-01-01T05:00:00+00:00"},
            "seven_day": {"utilization": 31.0, "resets_at": "2099-01-03T18:00:00+00:00"}})
        resp = unittest.mock.MagicMock()
        resp.__enter__.return_value = resp
        resp.status, resp.read.return_value = 200, body.encode()
        resp.headers.items.return_value = []
        calls: list[str] = []

        def urlopen(req, timeout=None):  # noqa: ARG001
            calls.append(req.full_url)
            return resp

        def token(*_a, **_k):
            return "tok", quota_meter.REASON_OK

        for obj, name, value in ((qg, "quota_meter", quota_meter),
                                 (quota_meter, "token_detail", token),
                                 (urllib.request, "urlopen", urlopen)):
            old = getattr(obj, name)
            setattr(obj, name, value)
            self.addCleanup(setattr, obj, name, old)
        return calls

    def test_a_sliver_loser_waits_the_turnover_and_refreshes_itself(self) -> None:
        """DEF-200-451 殘餘（次秒視窗；單一 hook 即可觸發）：快取剛過 TTL（180.2 秒）、
        名額戳記還差 0.4 秒到期、沒有人在飛——此前輸家落「量不到」並印假警報（一次
        `--pace` 補量後約 180 秒，下一個 Bash 的 PostToolUse 印出「取數失敗」，而那一刻
        沒有任何取數發生）。現在等到換屆、自己補量一次：端點恰打一次、零痕跡、零通知、
        rc=0。"""
        urlopens = self._real_meter_counting_urlopen()
        _quota_cache(self.tmp, 40.0, age=180.2).replace(self.cache)
        os.utime(qg.refresh_stamp_path(), (time.time() - 179.6, time.time() - 179.6))
        rc, err = self._gate()
        self.assertEqual((rc, err), (0, ""), "次秒視窗內的輸家對模型說了話")
        self.assertEqual(len(urlopens), 1, "端點沒有恰被打一次（等換屆後由輸家補量）")
        self.assertFalse(qg.quota_trace_path().exists(), "留下降級痕跡＝有人被判量不到")

    def test_a_stamp_far_from_expiry_is_neither_waited_on_nor_refreshed(self) -> None:
        """對照：戳記離到期還遠（100 秒前的持有者早已不在飛）不是次秒視窗——不等、不補
        量，照舊老實說量不到。沒有這一格，上面那條可以靠「一律補量」或「一律等」通過。"""
        urlopens = self._real_meter_counting_urlopen()
        sleeps = self._spy_on_sleeps()
        os.utime(qg.refresh_stamp_path(), (time.time() - 100, time.time() - 100))
        _, err = self._gate()
        self.assertEqual(sleeps, [], "離到期還遠卻等了")
        self.assertEqual(urlopens, [], "離到期還遠卻補量了（每個 TTL 一次補量被破壞）")
        self.assertIn("量不到", err, "真的量不到時不得靜默")


class FanoutLedgerTest(unittest.TestCase):
    """SA-B6：帳是 per-account 的一份，且壞掉的帳不得被讀成「擋下來」。"""

    def setUp(self) -> None:
        self.tmp = _tmpdir(self)
        self.ledger = self.tmp / "ledger.jsonl"
        self.now = datetime.now(UTC).astimezone()

    def test_the_ledger_has_no_session_id_in_it(self) -> None:
        """額度是 per-account 的單一池；per-sid 的帳等於 N 個載體各拿一份 cap。"""
        self.assertEqual(qg.fanout_ledger_path().name, qg.FANOUT_LEDGER_NAME)
        self.assertNotIn("{", qg.FANOUT_LEDGER_NAME)
        # R82／Q2-02：掃描面跟著實作搬到 `tools/lib/quota_gate.py`——留在 hook 上會讓
        # `source.index(...)` 直接 ValueError，而那是**恆紅**，與恆綠一樣沒有鑑別力。
        source = _QUOTA_GATE.read_text(encoding="utf-8")
        body = source[source.index("def fanout_ledger_path"):]
        body = body[:body.index("\ndef ", 1)]
        self.assertNotIn("session_id", body, "帳檔名帶了 session id ⇒ 單位與額度不匹配")

    def test_a_corrupt_ledger_reads_as_zero_not_as_a_block(self) -> None:
        self.ledger.write_text("{\nnot json\n", encoding="utf-8", newline="\n")
        self.assertEqual(qg.live_dispatches(self.ledger, self.now), 0)


class QuotaGateIsIndependentOfContextTest(unittest.TestCase):
    """WHY 全文搬至 CrossPlatform_Guard_Line_History.md〈R115 round-label-ok
    cbg QuotaGateIsIndependentOfContextTest WHY〉節。"""

    def setUp(self) -> None:
        self.tmp = _tmpdir(self)
        # 18% context：遠低於 WARN_RATIO(0.84) ⇒ 走 context 那條路一定 `return 0`。
        self.transcript = _write_jsonl(self.tmp / "s.jsonl", [36_000])

    def _call(self, tool: str = "Agent") -> tuple[int, str]:
        return _run_hook({"hook_event_name": "PreToolUse", "tool_name": tool,
                          "transcript_path": str(self.transcript)}, self.tmp)

    def test_the_context_axis_alone_would_let_this_through(self) -> None:
        """控制組：先證明這份逐字稿在 context 那把尺下確實是「什麼都不做」。"""
        used, peak, _ = guard.scan_transcript(self.transcript)
        self.assertLess(used / guard.CONSERVATIVE_WINDOW, guard.WARN_RATIO)
        self.assertIsNone(guard.tier_of(used, guard.CONSERVATIVE_WINDOW))
        _quota_cache(self.tmp, 50.0)
        self.assertEqual(self._call()[0], 0)

    def test_quota_85_blocks_a_fanout_call_at_18_percent_context(self) -> None:
        _quota_cache(self.tmp, 75.0)
        for _ in range(_decision((("session", 75.0, 3600.0),)).cap):
            self.assertEqual(self._call()[0], 0, "節流帶的前幾次派發應該放行")
        rc, err = self._call()
        self.assertEqual(rc, 2, "quota=85 × 超出預算 ⇒ 那次工具呼叫必須不發生")
        self.assertIn("少派 agent", err)

    def test_quota_20_never_blocks_however_many_times(self) -> None:
        """反向對照：只測「擋得住」不測「不亂擋」的鎖沒有鑑別力。

        🔴 R82 把水位由 50 改成 20：50 現在**恰好是** notice 帶的下緣（使用者原文
        「50% 就要開始注意、少派」），拿邊界值當「絕不擋」的對照組會讓這一條同時在測
        兩件事。20 落在 free 帶正中央，cap 是 `None`＝真的不設限，鑑別力沒有變。
        """
        _quota_cache(self.tmp, 20.0)
        self.assertIsNone(_decision((("session", 20.0, 3600.0),)).cap)
        for i in range(8):
            self.assertEqual(self._call()[0], 0, f"第 {i + 1} 次被誤擋了")

    def test_quota_96_blocks_the_very_first_call(self) -> None:
        _quota_cache(self.tmp, 96.0, kind="weekly_all", resets_in=6 * 86400)
        rc, err = self._call()
        self.assertEqual(rc, 2)
        self.assertIn("停止派發", err)
        self.assertIn("刻意不排程", err, "週額度那一條被排程了 ⇒ 七天後才響")

    def test_halt_writes_a_resume_plan_to_disk(self) -> None:
        """95% 的動作要**真的發生**：任務書落磁碟，不是印一行字給模型看。"""
        _quota_cache(self.tmp, 97.0, kind="weekly_all", resets_in=6 * 86400)
        self.assertEqual(self._call()[0], 2)
        plans = list(self.tmp.glob(f"{guard.PLAN_PREFIX}*.md"))
        self.assertTrue(plans, "95% 閂鎖沒有把任務書寫到磁碟上")
        self.assertIn("可重啟點任務書", plans[0].read_text(encoding="utf-8"))

    def test_denied_calls_do_not_leak_into_the_real_ledger(self) -> None:
        """🔴 SA-B6 的**端到端**版（純函式版對這個缺陷零鑑別力，本包注入實測坐實）。
        史料搬至 CrossPlatform_R189_SessionGate_Family_Lock_Audit_Evidence.md〈九-F〉§51。"""
        _quota_cache(self.tmp, 75.0)
        cap = _decision((("session", 75.0, 3600.0),)).cap
        for _ in range(cap):
            self.assertEqual(self._call()[0], 0)
        denied = 5
        for _ in range(denied):
            self.assertEqual(self._call()[0], 2)
        live = qg.live_dispatches(self.tmp / qg.FANOUT_LEDGER_NAME,
                                     datetime.now(UTC).astimezone())
        self.assertEqual(live, cap,
                         f"被擋下的 {denied} 次留在帳上了（讀到 {live}）⇒ 永久過度節流")

    def test_non_fanout_tools_are_never_touched(self) -> None:
        """收斂（讀檔／寫檔／跑 git）必須還做得到——擋到讓人無法收斂的守衛會被整個關掉。"""
        _quota_cache(self.tmp, 99.0)
        for tool in ("Read", "Edit", "PowerShell", "Write"):
            with self.subTest(tool=tool):
                self.assertEqual(self._call(tool)[0], 0)

    def test_the_escape_hatch_is_its_own_switch(self) -> None:
        """三個逃生口關掉的是三件不同的事，共用一個會讓人順手關掉另外兩層。"""
        self.assertNotIn(qg.QUOTA_OFF_ENV, (guard.GUARD_OFF_ENV, guard.SENTINEL_OFF_ENV))
        _quota_cache(self.tmp, 99.0)
        env_payload = {"hook_event_name": "PreToolUse", "tool_name": "Agent",
                       "transcript_path": str(self.transcript)}
        env = _isolated_env(self.tmp)
        env[qg.QUOTA_OFF_ENV] = "1"
        proc = subprocess.run([sys.executable, str(_HOOK)],
                              input=json.dumps(env_payload), env=env, capture_output=True,
                              encoding="utf-8", errors="replace", timeout=180, check=False)
        self.assertEqual(proc.returncode, 0)

    def test_the_gate_is_evaluated_before_the_context_early_returns(self) -> None:
        """原始碼級的釘子：`quota_gate` 的呼叫必須排在那五道早退**之前**。

        沒有這一條時，未來有人把它往下搬一行就會讓整段變成死碼，而所有 e2e 仍然綠
        （因為合成逐字稿可以剛好走得到）——那正是 SA-B1 抓到的形態。
        """
        source = _HOOK.read_text(encoding="utf-8")
        body = source[source.index("def main()"):source.index("def block_verdict")]
        # 🔴 先剝掉註解行再找位置：掃描器不得把說明文字（例如註解裡的 `tier_of()`）當程式碼。
        body = "\n".join(ln for ln in body.splitlines() if not ln.lstrip().startswith("#"))
        # 🔴 DEF-200-202：`transcript_path` 這個字面此前只出現在五道早退那一段，改當
        # 錨點用；接電模型分軌軸之後，`quota_gate()` 呼叫**之前**多了一次合法的
        # `payload.get("transcript_path")`（取 model 用，不是早退），錨點改成第一道
        # 早退本身的字面（`if transcript is None:`），不再受這次合法新讀取影響。
        self.assertLess(body.index("quota_gate("), body.index("if transcript is None:"),
                        "quota_gate 被排到 context 早退之後了 ⇒ 低 context 時是死碼")
        # `may_block(` 刻意不在這一組：它住在 `block_verdict()` 裡、根本不在 `main()` 的
        # 射程內，硬塞進來只會讓判準因為「找不到子字串」而 ValueError（＝一條分母為 0 的鎖）。
        for marker in (r"\btier_of\(", r"\bused is None"):
            with self.subTest(marker=marker):
                hit = re.search(marker, body)
                self.assertIsNotNone(hit, f"main() 裡找不到 context 早退標記 {marker}")
                self.assertLess(body.index("quota_gate("), hit.start())


class QuotaDenominatorTest(unittest.TestCase):
    """SA-B2：口徑**從 payload 推導**，不得是一句對所有帳號都宣稱為真的散文。"""

    def test_the_denominator_is_read_out_of_the_payload(self) -> None:
        meter = _meter()
        disclosed = meter.denominator_of(
            {"five_hour": {"limit_dollars": 200.0, "used_dollars": 50.0,
                           "utilization": 25.0}})
        self.assertEqual(disclosed["kind"], "usd")
        self.assertIn("200.0", disclosed["text"])
        self.assertTrue(disclosed["cross_check"]["agrees"])

    def test_a_null_denominator_says_so_instead_of_claiming_none_exists(self) -> None:
        meter = _meter()
        undisclosed = meter.denominator_of(
            {"five_hour": {"limit_dollars": None, "used_dollars": None}})
        self.assertEqual(undisclosed["kind"], "undisclosed")
        self.assertIsNone(undisclosed["cross_check"])

    def test_a_disagreeing_utilization_is_detectable(self) -> None:
        """交叉核對存在的理由：讓 utilization 壞掉／過期變成**可偵測**而非靜默採信。"""
        meter = _meter()
        checked = meter.denominator_of(
            {"five_hour": {"limit_dollars": 100.0, "used_dollars": 90.0,
                           "utilization": 12.0}})
        self.assertFalse(checked["cross_check"]["agrees"])

    def test_schema_drift_is_recorded(self) -> None:
        """SA-N09：新桶滿了而我們看不到是靜默的 ⇒ 頂層鍵集合的變動必須被記下來。"""
        meter = _meter()
        self.assertEqual(
            meter.drift_against({"schema_keys": ["a", "b"]}, {"schema_keys": ["a", "b", "z"]}),
            ["z"])
        self.assertEqual(meter.drift_against(None, {"schema_keys": ["a"]}), [])


class WorkflowFanoutIsOutOfReachTest(unittest.TestCase):
    """🔴 SD-B1：把量到的失明面釘成政策，而不是留一句「擋得住」的假話。

    ⇒ 一次 `Workflow` 啟動是事後界不住的扇出，節流帶唯一誠實的處置是不讓它啟動。
    當回合三點量測原文＝Resume 證據檔 §L-3.19。
    """

    def setUp(self) -> None:
        self.tmp = _tmpdir(self)
        self.transcript = _write_jsonl(self.tmp / "s.jsonl", [36_000])

    def test_workflow_is_denied_in_the_throttle_band_even_on_the_first_call(self) -> None:
        _quota_cache(self.tmp, 75.0)
        rc, err = _run_hook({"hook_event_name": "PreToolUse", "tool_name": "Workflow",
                             "transcript_path": str(self.transcript)}, self.tmp)
        self.assertEqual(rc, 2)
        self.assertIn("數不到", err, "訊息必須說出理由是『界不住』而不是『太多』")

    def test_agent_is_still_allowed_up_to_the_cap(self) -> None:
        """對照組：政策只針對**界不住**的那一個，不是把節流帶變成全面停機。"""
        _quota_cache(self.tmp, 75.0)
        rc, _ = _run_hook({"hook_event_name": "PreToolUse", "tool_name": "Agent",
                           "transcript_path": str(self.transcript)}, self.tmp)
        self.assertEqual(rc, 0)

    def test_the_unbounded_set_is_a_subset_of_the_blocking_set(self) -> None:
        self.assertTrue(set(qg.UNBOUNDED_FANOUT_TOOLS) <= set(guard.BLOCKING_TOOLS))


class WebReadsAreNotDispatchesTest(unittest.TestCase):
    """DEF-200-590：查閱型子代理連讀網頁被「每 300s 最多 cap 次扇出」擋下（converge 帶 cap=2、
    WebFetch 第 3 次 rc=2）。網頁讀取不派人，不得進派發帳、不得吃派代理的名額；halt 仍擋。"""

    def setUp(self) -> None:
        self.tmp = _tmpdir(self)
        self.transcript = str(_write_jsonl(self.tmp / "s.jsonl", [36_000]))

    def _call(self, tool: str) -> int:
        return _run_hook({"hook_event_name": "PreToolUse", "tool_name": tool,
                          "transcript_path": self.transcript}, self.tmp)[0]

    def test_many_web_reads_in_the_throttle_band_are_never_denied_nor_booked(self) -> None:
        _quota_cache(self.tmp, 85.0)  # PARK 帶：C1 判決只擋派工，在飛代理讀網頁照放
        codes = [self._call(t) for t in ("WebFetch", "WebSearch") * 6]
        self.assertEqual(codes, [0] * 12, "網頁讀取被當成扇出擋下")
        live = qg.live_dispatches(self.tmp / qg.FANOUT_LEDGER_NAME,
                                  datetime.now(UTC).astimezone())
        self.assertEqual(live, 0, "網頁讀取不得進派發帳")

    def test_web_reads_do_not_eat_the_agent_dispatch_budget(self) -> None:
        _quota_cache(self.tmp, 75.0)
        for _ in range(8):
            self._call("WebFetch")
        self.assertEqual(self._call("Agent"), 0, "WebFetch 吃掉了 Agent 的名額")

    def test_exhausted_agent_budget_does_not_block_web_reads(self) -> None:
        _quota_cache(self.tmp, 85.0)  # Agent 被 C1 判決擋（rc 2）後，WebFetch 仍放行
        for _ in range(20):
            if self._call("Agent") == 2:
                break
        else:
            self.fail("對照組失效：Agent 從未被節流")
        self.assertEqual(self._call("WebFetch"), 0)

    def test_halt_band_still_denies_web_reads(self) -> None:
        """保護不變弱：停止帶的 PreToolUse 對網頁類照擋（走 halt 分支，在豁免之前）。"""
        _quota_cache(self.tmp, 99.0)
        self.assertEqual(self._call("WebFetch"), 2)
        self.assertEqual(self._call("WebSearch"), 2)

    def test_web_tools_stay_in_the_context_blocking_set(self) -> None:
        self.assertTrue(set(qg.WEB_READ_TOOLS) <= set(guard.BLOCKING_TOOLS),
                        "網頁類必須仍在 context 尺的阻斷名單（高水位照擋）")


# ══════════════════════ R82／HELM-04：判讀層接線（M1／M7／M10 ＋ 訴求 6c 的 .env）
class QuotaDecisionEntryIsSingleTest(unittest.TestCase):
    """🔴 M10：「函式對了但沒人叫它」＝本 repo 反覆記載的『機制蓋好沒接電』。

    判讀層（`quota_policy`）自己的 90 條測試對這個形態**零鑑別力**：把 `quota_gate()`
    改回一支自己推導 cap 的私有函式，那 90 條照樣全綠。所以接線那一半只能在這裡鎖。
    """

    def setUp(self) -> None:
        self.tmp = _tmpdir(self, "quota-entry-")
        self.transcript = str(_write_jsonl(self.tmp / "s.jsonl", [36_000]))
        for name, value in (("quota_cache_path", lambda: self.tmp / "c.json"),
                            ("fanout_ledger_path", lambda: self.tmp / "l.d"),
                            ("quota_latch_path", lambda: self.tmp / "latch.json"),
                            ("claim_refresh_slot", lambda: False),
                            *_TRACE_ISOLATION(self)):
            self._swap(qg, name, value)
        sink = open(os.devnull, "w", encoding="utf-8")
        self.addCleanup(sink.close)
        self._swap(sys, "stderr", sink)

    def _swap(self, obj: object, name: str, value: object) -> None:
        old = getattr(obj, name)
        setattr(obj, name, value)
        self.addCleanup(setattr, obj, name, old)

    def _payload(self, tool: str = "Agent") -> dict:
        return {"hook_event_name": "PreToolUse", "tool_name": tool,
                "transcript_path": self.transcript}

    def test_the_gate_calls_decide_exactly_once(self) -> None:
        """注入自證：把 `quota_gate` 改回 `fanout_cap(reading["pct"])` ⇒ spy 0 次即紅。

        「恰好一次」兩個方向都有意義：0 次＝判讀層根本沒接電；≥2 次＝同一次工具呼叫
        有兩條各自求值的路徑，而它們遲早會給出不同答案（本 repo 的「兩個家」頭號病）。
        """
        _quota_cache(self.tmp, 85.0).replace(qg.quota_cache_path())
        calls = []
        real = quota_policy.decide

        def spy(state, now, policy, *args, **kwargs):
            calls.append(state)
            return real(state, now, policy, *args, **kwargs)

        self._swap(quota_policy, "decide", spy)
        _gate(self._payload())
        self.assertEqual(len(calls), 1, f"decide 被呼叫 {len(calls)} 次")

    def test_reset_branch_is_fed_the_binding_axis_not_the_loudest_one(self) -> None:
        """🔴 M10 下半：`reset_branch` 吃錯軸 ⇒ 排程動作與訊息一起錯，而痕跡全綠。

        注入的是規格點名的那一組：`session 96%@+10min`（近在眼前、該 `arm`）＋
        `weekly_all 30%@+6d`。修前餵的是 `worst()` 挑的那一桶；若改餵 weekly 的
        `resets_at`，分支會翻成 `notify`（「等沒有意義」）而喚醒**不會被武裝**。
        """
        decision = _decision((("session", 96.0, 600.0), ("weekly_all", 30.0, 6 * 86400.0)))
        self.assertEqual(decision.binding.kind, "session")
        now = datetime.now(UTC).astimezone()
        self.assertEqual(qg.reset_branch(qg.binding_resets_at(decision), now),
                         qg.QUOTA_BRANCH_ARM)
        # 反證：餵另一軸就會翻面 ⇒ 上面那一行不是恆真。
        weekly = next(r.axis for r in decision.per_axis if r.axis.kind == "weekly_all")
        self.assertEqual(qg.reset_branch(weekly.resets_at, now), qg.QUOTA_BRANCH_NOTIFY)

    def test_two_opposite_shapes_reach_the_gate_with_different_caps(self) -> None:
        """🔴 M1 的**端到端**半：A/B 兩組必須在**穿過快取檔之後**仍然分得開。

        判讀層測得到 `cap(A) > cap(B)`，但那證明不了快取有把兩條軸都帶過來——舊形狀
        只寫得下一組頂層 `{pct, kind, resets_at}`，A 與 B 在磁碟上會長得一模一樣。
        """
        now = datetime.now(UTC).astimezone()
        caps = {}
        # 🔴 兩組刻意都用 90（prepare 帶）而不是 96：96 ≥ halt 門檻，兩組會**同時**拿到
        # cap 0，於是 `A > B` 恆假——那不是缺陷，是把注入點放到了「halt 一票否決」那一格
        # 上，判準對 horizon 就再也沒有鑑別力（第一版實測 `0 not greater than 0`）。
        for label, (main, other) in {
                "A": ((90.0, 34 * 60.0), (20.0, 6 * 86400.0)),
                "B": ((10.0, 34 * 60.0), (90.0, 6 * 86400.0))}.items():
            path = _quota_cache(self.tmp, main[0], kind="session", resets_in=main[1],
                                extra=(("weekly_all", other[0], other[1]),))
            state = qg.read_quota(now, path)
            self.assertEqual(len(state.axes), 2, "快取只留下一條軸 ⇒ 二元組又被壓成純量")
            caps[label] = quota_policy.decide(state, now, quota_policy.DEFAULT_POLICY)
        self.assertGreater(caps["A"].cap, caps["B"].cap,
                           "短期程高水位與長期程高水位拿到同一個 cap ⇒ 6b 沒有接上")
        self.assertEqual((caps["A"].binding.kind, caps["B"].binding.kind),
                         ("session", "weekly_all"))

    def test_a_notice_band_never_locks_workflow_out(self) -> None:
        """🔴 訴求 6b 的副作用鎖：`Workflow` 的判準不得退化成「不是 free 帶就擋」。

        舊判準是「tier != normal ⇒ 擋」。新階梯下 55% 已經不是 free 帶了，照舊判準會
        在一個**還很寬鬆**的水位把批次編排整個鎖死。判準改成「cap 已收斂到 converge
        檔以下才擋」，所以這一條與下一條必須方向相反。
        """
        _quota_cache(self.tmp, 55.0).replace(qg.quota_cache_path())
        self.assertEqual(_gate(self._payload("Workflow")), 0)

    def test_the_prepare_band_still_stops_workflow(self) -> None:
        """對照組：真的收斂到 prepare 帶時仍然擋——只鎖「不亂擋」會做出一道空轉的閘。"""
        _quota_cache(self.tmp, 88.0).replace(qg.quota_cache_path())
        self.assertEqual(_gate(self._payload("Workflow")), 2)

    def test_a_leaked_env_spec_key_is_popped_by_the_module_pin(self) -> None:
        """巢狀鎖（DEF-200-350／F-QA-01）：只認 `QUOTA_OFF_ENV` 不夠——數值型政策鍵洩漏時
        `_gate()`／`pace_report()` 仍會拿到被覆寫的值，兩種鍵型各注入一次逐格自證。
        """
        for name, leaked in ((qg.QUOTA_OFF_ENV, "1"), ("AUTOSDD_QUOTA_FANOUT_CAP", "1")):
            with self.subTest(name=name), unittest.mock.patch.dict(os.environ, {name: leaked}):
                _pin_sentinel_off()
                self.assertNotIn(name, os.environ, f"pin 沒有拔掉洩漏進來的 {name} ⇒ 假紅會重演")

    def test_the_unpin_restores_the_captured_env_spec_original(self) -> None:
        """同一支鎖的另一半：還原必須把捕捉到的原值原樣還給呼叫端 shell（兩種鍵型）。"""
        for name, original in ((qg.QUOTA_OFF_ENV, "1"), ("AUTOSDD_QUOTA_FANOUT_CAP", "3")):
            with self.subTest(name=name), unittest.mock.patch.dict(os.environ), \
                 unittest.mock.patch.dict(_ENV_SPEC_PIN_ORIGINALS, {name: original}):
                _unpin_sentinel_off()
                self.assertEqual(os.environ.get(name), original, f"還原沒有把 {name} 的原值寫回")

    def test_the_pin_list_is_derived_from_env_spec_not_copied(self) -> None:
        """pin 清單須從 `ENV_SPEC` 導出而非手抄——手抄清單在新增鍵時不會自動跟長。"""
        self.assertGreaterEqual(set(_ENV_SPEC_PIN_ORIGINALS) | {guard.SENTINEL_OFF_ENV},
                                {spec.name for spec in quota_policy.ENV_SPEC})


class QuotaMessagesNameTheAxisTest(unittest.TestCase):
    """🔴 M7：每一個印出去的百分比都必須指名桶名與剩餘分鐘。

    裸的「額度水位 54%」正是掌舵者當場誤讀的**那個**形狀——它之所以會被誤讀，就是因為
    那個數字沒有說自己是哪一桶、什麼時候 reset。本類掃訊息裡的每一個 `\\d+%`。
    """

    _PCT = re.compile(r"\d+(?:\.\d+)?\s*%")

    def _assert_every_pct_is_qualified(self, text: str) -> None:
        self.assertTrue(self._PCT.search(text), f"這則訊息一個百分比都沒有：{text[:120]}")
        for segment in re.split(r"[；\n]", text):
            if not self._PCT.search(segment):
                continue
            self.assertIn("kind=", segment, f"裸百分比（沒說是哪一桶）：{segment}")
            self.assertTrue("分鐘" in segment or "reset 距離不明" in segment,
                            f"裸百分比（沒說還有多久 reset）：{segment}")

    def test_the_halt_message_qualifies_every_percentage(self) -> None:
        decision = _decision((("session", 96.0, 600.0), ("weekly_all", 57.0, 6 * 86400.0)))
        text = qm.quota_halt_message(decision, {
            "plan": "P", "kind": "session", "branch": qg.QUOTA_BRANCH_ARM,
            "armed": True, "sentinel_off": False, "posix": False})
        self._assert_every_pct_is_qualified(text)

    def test_the_throttle_message_qualifies_every_percentage(self) -> None:
        decision = _decision((("session", 88.0, 3600.0), ("weekly_all", 57.0, 6 * 86400.0)))
        for tool in ("Agent", "Workflow"):
            with self.subTest(tool=tool):
                self._assert_every_pct_is_qualified(
                    qg.quota_throttle_message(decision, tool, 2,
                                              datetime.now(UTC).astimezone()))

    def test_every_axis_is_mentioned_not_only_the_binding_one(self) -> None:
        """加碼：兩軸同時 halt 時**兩軸都要說**（舊訊息只渲染 `worst()` 那一格）。"""
        decision = _decision((("session", 99.0, 600.0), ("weekly_all", 97.0, 6 * 86400.0)))
        text = qm.quota_halt_message(decision, {
            "plan": "P", "kind": "session", "branch": qg.QUOTA_BRANCH_ARM,
            "armed": True, "sentinel_off": False, "posix": False})
        for kind in ("session", "weekly_all"):
            self.assertIn(f"kind={kind}", text, "只說了最緊的那一軸 ⇒ 讀者看不到全貌")

    def test_every_halt_notice_form_qualifies_every_percentage(self) -> None:
        """DEF-200-435 新增的三種 halt 訊息（PreToolUse 首則／重複、PostToolUse 提醒）也走 M7。"""
        decision = _decision((("session", 96.0, 600.0), ("weekly_all", 57.0, 6 * 86400.0)))
        act = {"plan": "P", "kind": "session", "branch": qg.QUOTA_BRANCH_ARM,
               "armed": True, "sentinel_off": False, "posix": False}
        now = datetime.now(UTC).astimezone()
        for event, first in (("PreToolUse", act), ("PreToolUse", None), ("PostToolUse", act)):
            with self.subTest(event=event, first=bool(first)):
                self._assert_every_pct_is_qualified(
                    qm.halt_notice(decision, now, event, "Agent", first)[0])

    def test_the_target_scoped_block_message_qualifies_every_percentage(self) -> None:
        """DEF-200-436 新增的「只擋這一次派工」訊息也走 M7。"""
        text = qm.halt_notice(_halt_state("fable"), datetime.now(UTC).astimezone(), "PreToolUse",
                              "Agent", False, "fable", scoped=True)[0]
        self._assert_every_pct_is_qualified(text)

    def test_the_judge_catches_a_bare_percentage(self) -> None:
        """判準自證：貼回舊形狀的第一行 ⇒ 必紅（否則這一類只是在數 `%` 這個字）。"""
        with self.assertRaises(AssertionError):
            self._assert_every_pct_is_qualified("🔴 額度水位 54.0%（≥95%）⇒ 停止派發。")


class HaltConvergentClarificationPlatformTest(unittest.TestCase):
    """DEF-200-413：`tools/lib/quota_messages.py::halt_convergent_clarification()` 的平台分支。
    史料搬至 CrossPlatform_R190_FixRound_Evidence.md〈九-F〉§54。"""

    def test_windows_variant_mentions_powershell_and_hook_disablement(self) -> None:
        text = qm.halt_convergent_clarification(windows=True)
        self.assertIn("PowerShell", text)
        self.assertIn("鐵律一 hook 停用", text)
        self.assertNotIn("／Bash／", text)

    def test_posix_variant_equals_the_legacy_constant(self) -> None:
        self.assertEqual(qm.halt_convergent_clarification(windows=False),
                         qm.HALT_CONVERGENT_CLARIFICATION)

    def test_the_repeat_message_switches_to_powershell_when_patched_windows(self) -> None:
        decision = _decision((("session", 96.0, 600.0), ("weekly_all", 57.0, 6 * 86400.0)))
        now = datetime.now(UTC).astimezone()
        with unittest.mock.patch.object(qm.platform_utils, "is_windows", return_value=True):
            text = qm.quota_halt_repeat_message(decision, now)
        self.assertIn("PowerShell", text)
        self.assertNotIn("／Bash／", text)

    def test_the_repeat_message_keeps_bash_when_patched_posix(self) -> None:
        decision = _decision((("session", 96.0, 600.0), ("weekly_all", 57.0, 6 * 86400.0)))
        now = datetime.now(UTC).astimezone()
        with unittest.mock.patch.object(qm.platform_utils, "is_windows", return_value=False):
            text = qm.quota_halt_repeat_message(decision, now)
        self.assertIn("／Bash／", text)


def _halt_state(active_model: str | None, *, shared: bool = False) -> quota_policy.Decision:
    """Fable 分軌軸 99%（停止）＋一條寬鬆軸；`shared=True` 另加全模型共用的 `weekly_all` 99%。"""
    now = datetime.now(UTC).astimezone()
    at = lambda s: (now + timedelta(seconds=s)).isoformat()  # noqa: E731
    axes = [quota_policy.Axis("session", 5.0, at(3600)),
            quota_policy.Axis("weekly_scoped", 99.0, at(6 * 86400), scope_model="Fable")]
    if shared:
        axes.append(quota_policy.Axis("weekly_all", 99.0, at(6 * 86400)))
    return quota_policy.decide(quota_policy.QuotaState(tuple(axes), now.isoformat(), "test"),
                               now, quota_policy.DEFAULT_POLICY, active_model=active_model)


class HaltNoticeTest(unittest.TestCase):
    """DEF-200-435：`quota_messages.halt_notice()`——halt 帶這一次說什麼、用什麼 rc 說（純函式）。"""

    _ACT = {"plan": "P", "kind": "session", "branch": qg.QUOTA_BRANCH_ARM, "armed": True,
            "sentinel_off": False, "posix": False}

    def _notice(self, event: str, act: dict | None, tool: str = "Agent",
                model: str | None = None) -> tuple[str, int]:
        return qm.halt_notice(_decision((("session", 96.0, 600.0),)),
                              datetime.now(UTC).astimezone(), event, tool, act, model)

    def test_only_a_blocked_call_is_an_error_shaped_message(self) -> None:
        pre_first = self._notice("PreToolUse", self._ACT)
        pre_again = self._notice("PreToolUse", None)
        post_first = self._notice("PostToolUse", self._ACT, "Read")
        self.assertEqual((pre_first[1], pre_again[1], post_first[1]), (2, 2, 0),
                         "工具真被擋才是 rc=2；PostToolUse 只是提醒（rc=0）")
        self.assertEqual(self._notice("PostToolUse", None, "Read"), ("", 0), "說過一次就必須安靜")
        for text in (pre_first[0], pre_again[0]):
            self.assertIn("沒有執行", text)
            self.assertNotIn("已正常執行完成", text, "工具沒執行卻說已正常執行完成")
        self.assertIn("一次性提醒", post_first[0])
        self.assertNotIn("已被擋下", post_first[0], "提醒不得讀成「被擋」")

    def test_the_repeat_headline_names_halt_model_and_reset(self) -> None:
        first = self._notice("PreToolUse", None, model="fable")[0].splitlines()[0]
        for token in ("停止水位", "session", "模型=fable", "reset="):
            self.assertIn(token, first)
        self.assertNotIn("horizon=", first, "首行又是 describe() 軸傾印")

    def test_the_clarification_first_clause_follows_the_event(self) -> None:
        legacy = qm.halt_convergent_clarification(windows=False)
        blocked = qm.halt_convergent_clarification(windows=False, event="PreToolUse", tool="Agent")
        self.assertTrue(blocked.startswith("這次 Agent 呼叫已被擋下、沒有執行；"))
        self.assertEqual(blocked.split("；", 1)[1], legacy.split("；", 1)[1], "其餘必須同源")
        self.assertIn("這次 扇出型 呼叫", qm.halt_convergent_clarification(
            windows=False, event="PreToolUse"))

    def test_the_model_hint_says_when_switching_models_helps(self) -> None:
        scoped = qm.halt_model_hint(_halt_state("fable"))
        self.assertIn("換模型有用", scoped)
        self.assertIn("Fable", scoped)
        for label, decision in (("另有全模型共用軸也停止", _halt_state("fable", shared=True)),
                                ("分軌軸未命中、停的是別條軸", _halt_state("sonnet", shared=True))):
            with self.subTest(label):
                self.assertIn("換模型沒有用", qm.halt_model_hint(decision))
        self.assertIn("換模型沒有用", qm.halt_model_hint(_decision((("weekly_all", 99.0, 600.0),))))

    def test_a_target_scoped_block_names_the_target_and_claims_no_side_effects(self) -> None:
        """DEF-200-436：只針對這次派工指名模型的停止——rc=2、點名目標模型、不宣稱視窗級副作用。"""
        now = datetime.now(UTC).astimezone()
        text, rc = qm.halt_notice(_halt_state("fable"), now, "PreToolUse", "Agent", False,
                                  "fable", scoped=True)
        self.assertEqual(rc, 2)
        for phrase in ("fable", "沒有執行", "換模型有用", "只擋這一次"):
            self.assertIn(phrase, text)
        for phrase in ("任務書：", "已武裝", "已在磁碟上", "已正常執行完成"):
            self.assertNotIn(phrase, text, f"只擋派工卻宣稱了視窗級的事：{phrase}")
        self.assertIn(qm.halt_convergent_clarification(event="PreToolUse", tool="Agent"), text)

    def test_a_target_scoped_block_does_not_speak_for_the_window_model(self) -> None:
        """DEF-200-436：scoped 的主情境是視窗屬別家模型（Sonnet 視窗派 `model: fable`），閘門端看
        不到視窗家族，「本視窗自己的回合仍耗該模型額度」在那裡為假；視窗自己停止時才說。"""
        decision, now = _halt_state("fable"), datetime.now(UTC).astimezone()
        own = "本視窗自己的回合仍耗該模型額度"
        scoped = qm.halt_notice(decision, now, "PreToolUse", "Agent", None, "fable", scoped=True)[0]
        self.assertNotIn(own, scoped)
        for text in (qm.halt_model_hint(decision),  # 視窗自己停止時這句為真，不得連同 scoped 拿掉
                     qm.halt_notice(decision, now, "PostToolUse", "Read", self._ACT, "fable")[0]):
            self.assertIn(own, text)

    def test_the_scoped_predicate_needs_a_named_target_and_a_model_scoped_halt(self) -> None:
        scoped, shared = _halt_state("fable"), _halt_state("fable", shared=True)
        pre = {"tool_name": "Agent", "tool_input": {"model": "fable"}}
        fork = {**pre, "tool_input": {"model": "fable", "subagent_type": "fork"}}
        for label, payload, event, model, decision, want in (
                ("指名目標＋只停分軌軸", pre, "PreToolUse", "fable", scoped, True),
                ("Task 同理", {**pre, "tool_name": "Task"}, "PreToolUse", "fable", scoped, True),
                ("另有共用軸停止", pre, "PreToolUse", "fable", shared, False),
                ("PostToolUse", pre, "PostToolUse", "fable", scoped, False),
                ("hook 沒有採用目標（家族不符）", pre, "PreToolUse", "sonnet", scoped, False),
                ("沒有 active_model", pre, "PreToolUse", None, scoped, False),
                ("不指名", {"tool_name": "Agent", "tool_input": {}}, "PreToolUse", "fable",
                 scoped, False),
                ("fork 忽略 model", fork, "PreToolUse", "fable", scoped, False)):
            with self.subTest(label):
                self.assertEqual(qm.halt_dispatch_scoped(payload, event, model, decision), want)


class QuotaEnvFileIsActuallyLoadedTest(unittest.TestCase):
    """🔴 訴求 6c：`.env.example` 列出來的鍵必須**真的生效**。

    立案（複驗鏡實測）：全 repo 沒有任何 `.env` 載入器 ⇒ 使用者照著範例把值寫進 `.env`
    之後沒有東西會去讀它，而「設了沒生效」與「設了而且生效」在行為上完全相同。
    """

    def setUp(self) -> None:
        self.tmp = _tmpdir(self, "quota-env-")
        # 🔴 活體隔離（同檔判例：`EnvFileReachesEveryEscapeHatchTest.setUp`）：
        # 史料搬至 CrossPlatform_R189_SessionGate_Family_Lock_Audit_Evidence.md〈九-F〉§52。
        patcher = unittest.mock.patch.dict(os.environ, {}, clear=False)
        patcher.start()
        self.addCleanup(patcher.stop)
        for spec in quota_policy.ENV_SPEC:
            os.environ.pop(spec.name, None)

    def _with_dotenv(self, body: str) -> dict:
        """把 `policy_env()` 的 `.env`、`env.shared` 指到沙箱（共享層留空），回讀出的 mapping。"""
        env_file = self.tmp / ".env"
        env_file.write_text(body, encoding="utf-8", newline="\n")
        (self.tmp / "env.shared").touch()  # 共享層也導向沙箱空檔：不讀真的 env.shared 內容
        real_open = Path.read_text

        def fake(this: Path, *a, **kw):
            sandboxed = this.name in (".env", "env.shared")
            return real_open(self.tmp / this.name if sandboxed else this, *a, **kw)

        with unittest.mock.patch.object(Path, "read_text", fake):
            return qg.policy_env()

    def test_a_value_written_into_dotenv_reaches_the_policy(self) -> None:
        merged = self._with_dotenv("# 註解不算\nAUTOSDD_QUOTA_HALT_PCT=88\n\n")
        self.assertEqual(merged.get("AUTOSDD_QUOTA_HALT_PCT"), "88")
        policy, problems = quota_policy.load_policy(merged)
        self.assertEqual((problems, policy.halt_pct), ([], 88.0))
        self.assertEqual(quota_policy.pct_band(89, policy), quota_policy.BAND_HALT)

    def test_the_real_environment_wins_over_the_file(self) -> None:
        """優先序（env > 檔案）：否則一份忘了改的 `.env` 會靜默吃掉臨時覆寫。"""
        with unittest.mock.patch.dict(os.environ,
                                      {"AUTOSDD_QUOTA_HALT_PCT": "77"}, clear=False):
            merged = self._with_dotenv("AUTOSDD_QUOTA_HALT_PCT=88\n")
        self.assertEqual(merged.get("AUTOSDD_QUOTA_HALT_PCT"), "77")

    def test_a_missing_dotenv_is_not_a_failure(self) -> None:
        """額度守衛不得因為缺一個**選配**檔就變成故障源（fail-open 是 P0）。"""
        self.assertEqual(qg.policy_env().get("PATH"), os.environ.get("PATH"))

    def test_the_module_pins_hold_the_factory_policy_over_a_raised_dotenv(self) -> None:
        """CI 沒有 `.env`、只在有檔案的機器才紅的假設在 CI 結構上看不見：造一份把停機線抬到 98 的
        `.env`，兩個測試模組（本檔＋喚醒鏈）的模組級 pin 之後，行程內與子行程環境仍是出廠值。"""
        import test_wake_chain_halt_r278 as wake  # noqa: PLC0415 — 喚醒鏈沿用同一個出廠政策 pin
        for pin in (_pin_sentinel_off, wake._pin_env_spec_off):
            pin()
            seen = quota_policy.load_policy(self._with_dotenv("AUTOSDD_QUOTA_HALT_PCT=98\n"))
            child = _isolated_env(self.tmp).get("AUTOSDD_QUOTA_HALT_PCT")
            self.assertEqual(seen, (quota_policy.DEFAULT_POLICY, []), pin.__module__)
            self.assertEqual(child and float(child), quota_policy.DEFAULT_POLICY.halt_pct)

    def test_a_bad_value_is_loud_not_silent(self) -> None:
        """設錯必須出聲一次：`load_policy` 退回預設，而退回本身是完全看不見的。"""
        _, problems = quota_policy.load_policy(
            self._with_dotenv("AUTOSDD_QUOTA_HALT_PCT=abc\n"))
        self.assertTrue(problems, "壞值被靜默吞掉 ⇒ 使用者以為設定生效了")

    def test_the_shipped_example_is_the_generated_one(self) -> None:
        """`.env.example` 是**生成物**：手寫一份就是讓同一份知識住兩個家（R73 判例）。"""
        text = (_REPO_ROOT / ".env.example").read_text(encoding="utf-8")
        self.assertEqual(quota_policy.env_example_problems(text), [])

    def test_every_key_in_the_example_is_one_the_code_reads(self) -> None:
        """雙向鎖的另一半：範例檔的每個鍵都必須真的有讀取點（防幽靈鍵）。

        `AutoClaude/.env.example` 檔內自己記載過 improving_92 清掉一批「宣告了但程式
        從未讀取」的鍵——那正是這一條在防的形態。
        """
        declared = {spec.name for spec in quota_policy.ENV_SPEC}
        text = (_REPO_ROOT / ".env.example").read_text(encoding="utf-8")
        keys = {ln.split("=", 1)[0].strip() for ln in text.splitlines()
                if ln.strip() and not ln.strip().startswith("#") and "=" in ln}
        self.assertEqual(keys - declared, set(), "範例檔有 ENV_SPEC 沒有的幽靈鍵")
        # 🔴 判準刻意**不**掃 `quota_policy.py` 自己：ENV_SPEC 就住在那裡，拿它當「有人讀」
        # 的證據會讓這一條對每一個鍵恆真（分母 = 全集的鎖恆綠）。要的是**消費者**存在。
        consumers = "".join(p.read_text(encoding="utf-8") for p in (
            _QUOTA_GATE, _HOOK, _REPO_ROOT / "tools" / "session_resume_planner.py",
            # v2.1.13 G3：新逃生口二枚（AUTOSDD_RELAY_*）的消費端住這裡，不在上面三支裡。
            _REPO_ROOT / "tools" / "lib" / "relay_machine.py",
            *(_REPO_ROOT / "tools" / "lib" / n for n in (  # W1 模型角色鍵；OI-018 換手門檻鍵
                "model_roles.py", "switch_thresholds.py", "openitems/helm.py", "quota_reserve.py")),
            _REPO_ROOT / "tools" / "lib" / "quota_burndown.py",  # DEF-200-528：清倉 kill-switch
            # sessionctl WP0：喚醒選路本體（含 AUTOSDD_RESUME_MAX_TRANSCRIPT_BYTES 的讀取點）自
            # planner 搬到這裡；WP1 的成本門檻鍵也由它讀。讀取點搬家，判準（要有消費者）不放寬。
            *(_REPO_ROOT / "tools" / "lib" / "sessionctl" / n
              # R218 QuotaWall Q1：額度牆三鍵（AUTOSDD_QUOTAWALL_*）的讀取點在 quotawall_calc.py
              # （`calibrated_value`）；讀取點搬家／新增，判準（要有消費者）不放寬。
              for n in ("switch.py", "costmodel.py", "keepwarm.py", "quotawall_calc.py"))))
        fields = set(quota_policy.Policy.__dataclass_fields__)
        for spec in quota_policy.ENV_SPEC:
            with self.subTest(key=spec.name):
                if spec.attr is not None:
                    self.assertIn(spec.attr, fields,
                                  f"{spec.name} 對應的 Policy 欄位不存在 ⇒ 讀了也沒有用")
                else:
                    self.assertIn(spec.name, consumers,
                                  f"{spec.name} 是逃生口卻沒有任何讀取點（幽靈鍵）")


class _FakeMeter:
    """`quota_meter` 的替身：只回答 `measure_detail`，不碰網路。"""

    SCHEMA = _meter().SCHEMA   # 契約字面只有一個家（見 `_quota_cache` 的 WHY）

    def __init__(self, reason: str, reading: dict | None = None) -> None:
        self.reason, self.reading, self.cache = reason, reading, Path()

    def measure_detail(self, timeout: int = 4) -> tuple[dict | None, str]:
        return self.reading, self.reason

    def write_cache(self, reading: dict, path: Path) -> bool:
        path.write_text(json.dumps(reading), encoding="utf-8", newline="\n")
        return True

    def cache_path(self) -> Path:
        return self.cache

    def read_retry_hint(self, cache: Path | None = None) -> str | None:
        return None   # 假的量測器沒有 429 旁檔；簽章跟著 production 走（`_blank` 會呼叫它）


class QuotaDegradationIsAudibleTest(unittest.TestCase):
    """SD-B2：量不到必須出聲、量得到不准吵；四種失效注入矩陣見證據檔 §I-20（R92 搬出）。"""

    def setUp(self) -> None:
        self.tmp = _tmpdir(self, "degraded-")
        self.trace = self.tmp / "trace.jsonl"
        for name, value in (("quota_cache_path", lambda: self.tmp / "c.json"),
                            ("fanout_ledger_path", lambda: self.tmp / "l.d"),
                            ("quota_latch_path", lambda: self.tmp / "latch.json"),
                            ("claim_refresh_slot", lambda: True),
                            ("quota_trace_path", lambda: self.trace),
                            ("degraded_stamp_path",
                             lambda source: self.tmp / f"stamp-{source}")):
            self._swap(qg, name, value)
        # 活體隔離：兩台狀態機的持久檔住 `endurance_env.trace_dir()`，上面六個 swap 蓋不到
        # ⇒ 另 swap 兩面。沿革已搬至 CrossPlatform_R127_Guard_Prose_Migration.md。
        self._swap(endurance_env, "trace_dir", lambda: self.tmp)
        self._swap(endurance_env, "trace_dir_status", lambda: (self.tmp, False))

    def _swap(self, obj: object, name: str, value: object) -> None:
        old = getattr(obj, name)
        setattr(obj, name, value)
        self.addCleanup(setattr, obj, name, old)

    def _gate(self, reason: str = "meter-unreachable") -> tuple[int, str, list[dict]]:
        """跑真的 `quota_gate()`，回 `(rc, stderr, 這次新增的痕跡列)`。"""
        self._swap(qg, "quota_meter", _FakeMeter(reason))
        before = len(self._trace_lines())
        buf = io.StringIO()
        saved, sys.stderr = sys.stderr, buf
        try:
            rc = _gate({"hook_event_name": "PreToolUse",
                        "tool_name": "Agent", "transcript_path": ""})
        finally:
            sys.stderr = saved
        return rc, buf.getvalue(), self._trace_lines()[before:]

    def _trace_lines(self) -> list[dict]:
        if not self.trace.is_file():
            return []
        return [json.loads(ln) for ln in
                self.trace.read_text(encoding="utf-8").splitlines() if ln.strip()]

    def test_a_dead_meter_with_no_cache_says_so(self) -> None:
        rc, err, trace = self._gate()
        self.assertEqual(rc, 0, "L4 的方向沒有變：真的量不到仍然不節流")
        self.assertIn("量不到", err, "斷網與「額度很寬鬆」外觀相同 ⇒ B3/B4 不可偵測")
        self.assertTrue(trace, "沒有留下任何可稽核的痕跡")
        self.assertEqual({r["state"] for r in trace}, {quota_policy.BAND_UNMEASURED},
                         "狀態字沒有進到 production 的痕跡裡 ⇒ 它仍然是死碼")

    def test_each_failure_shape_names_itself(self) -> None:
        """四種失效必須**分得開**——混成一句話等於沒說（ADR §6.3 要求留 `source`）。"""
        cases = {
            "no-cache": (None, "meter-unreachable"),
            # schema 對、但一條軸都讀不出來（`pct` 是字串）⇒ `bad-cache`。刻意**不**用舊
            # 的 `/1` 字面當種子：那會走 `schema-mismatch`，於是這一格其實在測另一件事。
            "bad-cache": (f'{{"schema": "{_meter().SCHEMA}", "axes": [{{"pct": "x"}}]}}',
                          "http-401"),
            "stale-cache": ("stale", "http-500"),
        }
        for expect, (seed, reason) in cases.items():
            with self.subTest(source=expect):
                cache = self.tmp / "c.json"
                cache.unlink(missing_ok=True)
                if seed == "stale":
                    _quota_cache(self.tmp, 99.0, age=600).replace(cache)
                elif seed:
                    cache.write_text(seed, encoding="utf-8", newline="\n")
                _, err, trace = self._gate(reason)
                sources = {r["source"] for r in trace}
                self.assertIn(expect, sources, f"沒說出快取那一端的理由（{sources}）")
                self.assertIn(reason, sources, f"沒說出取數那一端的理由（{sources}）")
                self.assertIn(reason, err)

    def test_a_bumped_schema_is_not_mistaken_for_a_healthy_account(self) -> None:
        """schema 升版時舊快取整份作廢——那是對的，但它必須**說出來**。"""
        (self.tmp / "c.json").write_text(
            json.dumps({"schema": "autosdd.quota/999",
                        "axes": [{"kind": "session", "pct": 99.0, "resets_at": None}],
                        "measured_at": datetime.now(UTC).astimezone().isoformat()}),
            encoding="utf-8", newline="\n")
        rc, err, trace = self._gate("no-buckets")
        self.assertEqual(rc, 0)
        self.assertTrue(trace and err, "schema 升版與『額度很健康』外觀完全相同")

    def test_a_healthy_reading_never_speaks(self) -> None:
        """控制組①：量得到就一個字都不准吵，否則這道守衛會被整個關掉。"""
        _quota_cache(self.tmp, 40.0).replace(self.tmp / "c.json")
        rc, err, trace = self._gate()
        self.assertEqual((rc, err, trace), (0, "", []))

    def test_the_throttle_message_is_not_the_degraded_message(self) -> None:
        """控制組②：真的滿了要走節流那條路（有 pct 的訊息），不是降級那條。"""
        _quota_cache(self.tmp, 99.0, account_key="acct-fix").replace(self.tmp / "c.json")
        rc, err, trace = self._gate()
        self.assertEqual((rc, trace), (2, []))
        self.assertIn("停止派發", err)
        self.assertNotIn("量不到", err)

    def test_the_same_source_does_not_shout_on_every_call(self) -> None:
        """出聲要有閂鎖：每次工具呼叫都吵的守衛會被關掉（同 90% 那道的既有判例）。

        沿革已搬至 CrossPlatform_R122_Guard_Prose_Migration.md
        〈test_the_same_source_does_not_shout_on_every_call R100 觀測面訂正〉。
        """
        first_rc, _, first_trace = self._gate()
        later = [self._gate()[2] for _ in range(3)]
        self.assertEqual(first_rc, 0)
        # 刻意不斷言「恰好一行」：這條路上實測有**兩個**降級發言者各持自己的 source 閂鎖
        # （`refresh_quota_blocking()` 的取數失敗 ＋ `quota_gate()` 的無地板），兩者都該
        # 出聲一次。要釘的是「不會每次都吵」，不是「總共幾行」。
        self.assertTrue(first_trace, "第一次就沒留痕 ⇒ 這條鎖的分母是 0")
        self.assertEqual([t for t in later if t], [],
                         "同一個 source 每次都在留痕＝閂鎖沒生效（每次都吵的守衛會被關掉）")


class DegradedNoticeSaysWhatHappenedTest(unittest.TestCase):
    """DEF-200-453：量不到通知的 detail 此前**固定**寫「取數失敗」並丟掉 `QuotaState.reason`——
    真實痕跡 57 筆這句，零筆是真的取數失敗（快取只是過期，原句本來就寫「不是取數壞掉」）。
    detail 必須是「真的發生的那件事」：本行程補量失敗才說取數失敗，否則引快取自己的 reason。"""

    def setUp(self) -> None:
        self.tmp = _tmpdir(self, "degraded-says-")
        self.cache = self.tmp / "c.json"
        for name, value in (("quota_cache_path", lambda: self.cache),
                            ("fanout_ledger_path", lambda: self.tmp / "l.d"),
                            ("quota_latch_path", lambda: self.tmp / "latch.json"),
                            *_TRACE_ISOLATION(self)):
            old = getattr(qg, name)
            setattr(qg, name, value)
            self.addCleanup(setattr, qg, name, old)

    def _gate(self, *, claim: bool, reason: str = "meter-unreachable",
              event: str = "PreToolUse", tool: str = "Agent",
              reading: dict | None = None) -> str:
        """回 stderr 全文。`claim=False`＝名額被別人佔走（本行程不補量）；True＝本行程補量，
        取數器換替身回 `reason`（失敗；`reading` 給了就是補量**成功**並寫入該讀數）。
        `claim_refresh_slot` 兩種都 swap：這組要驗的是通知的**措辭**，不是搶名額（那是
        `RefreshSlotLoserWaitsTest`）。"""
        for name, value in (("claim_refresh_slot", lambda: claim),
                            ("quota_meter", _FakeMeter(reason, reading))):
            old = getattr(qg, name)
            setattr(qg, name, value)
            self.addCleanup(setattr, qg, name, old)
        err = io.StringIO()
        with contextlib.redirect_stderr(err), contextlib.redirect_stdout(io.StringIO()):
            _gate({"hook_event_name": event, "tool_name": tool, "transcript_path": ""},
                  event=event)
            qg.flush_to_model()   # 排空 emit_to_model 的累積，不留給 atexit／後面的測試
        return err.getvalue()

    def test_a_stale_cache_notice_quotes_the_caches_own_reason(self) -> None:
        _quota_cache(self.tmp, 40.0, age=600).replace(self.cache)
        err = self._gate(claim=False)
        self.assertIn("不是取數壞掉", err, "沒引快取自己的 reason 原句")
        self.assertNotIn("取數失敗", err, "快取只是過期卻說取數失敗")

    def test_an_expired_window_notice_quotes_its_own_reason_too(self) -> None:
        _quota_cache(self.tmp, 40.0, resets_in=-600.0).replace(self.cache)
        err = self._gate(claim=False)
        self.assertIn("expired-window", err)
        self.assertIn("死視窗", err, "沒引 expired-window 自己的 reason 原句")
        self.assertNotIn("取數失敗", err, "視窗翻頁卻說取數失敗")

    def test_a_refresh_that_really_failed_still_says_so(self) -> None:
        """控制組：真失敗路徑（本行程補量失敗）才說「取數失敗」，且不得同時說「不是取數壞掉」。"""
        _quota_cache(self.tmp, 40.0, age=600).replace(self.cache)
        err = self._gate(claim=True, reason="http-500")
        self.assertIn("取數失敗", err)
        self.assertNotIn("不是取數壞掉", err, "同一份輸出自相矛盾（取數剛失敗，卻說沒壞）")

    def test_a_landed_refresh_that_reads_expired_does_not_say_fetch_failed(self) -> None:
        """贏家補量**成功**、重讀卻仍不可用（5 小時視窗翻頁的邊界：讀數剛量到，描述的視
        窗卻已死）⇒ 「取數失敗」是假話——補量沒有失敗。`failed` 只取決於補量本身的成敗，
        不是「搶到了名額」；少了這一格，`failed ≡ won` 的突變在整個測試集裡存活。"""
        landed = json.loads(_quota_cache(
            self.tmp, 40.0, resets_in=-600.0).read_text(encoding="utf-8"))
        err = self._gate(claim=True, reason="ok", reading=landed)
        self.assertIn("死視窗", err, "前提：補量成功後重讀仍是 expired-window")
        self.assertNotIn("取數失敗", err, "補量成功卻說取數失敗")

    def test_the_clarification_follows_the_platform_and_never_borrows_the_halt_pause(self) -> None:
        """與 halt 版同源（平台分支只有一個家）：Windows 的 Bash 另由鐵律一 hook 停用，列 Bash
        對它是假話；且不得借用 halt 的「暫停」——量不到是收緊，不是停用。"""
        win, posix = (qm.degraded_convergent_clarification(w) for w in (True, False))
        self.assertIn("PowerShell", win)
        self.assertNotIn("／Bash／", win)
        self.assertIn("／Bash／", posix)
        for text in (win, posix):
            self.assertNotIn("暫停", text)

    def test_a_post_tool_use_notice_says_convergent_tools_are_unaffected(self) -> None:
        """PostToolUse 的通知是工具跑完**之後**才出現的紅字；沒有這句澄清，模型會把它讀成
        剛才那次 Read／Bash 被擋（halt 與 SessionStart 早就有，這一條通道漏了）。PreToolUse 不得
        借用它：那裡被評估的就是扇出呼叫本身，「已正常執行完成」是假話。"""
        _quota_cache(self.tmp, 40.0, age=600).replace(self.cache)
        post = self._gate(claim=False, event="PostToolUse", tool="Bash")
        self.assertIn("收斂型工具", post)
        self.assertIn("不受影響", post)
        self.assertNotIn("暫停", post, "量不到是收緊不是停用，不得借用 halt 的「暫停」")
        (self.tmp / "stamp-stale-cache").unlink(missing_ok=True)
        pre = self._gate(claim=False)
        self.assertIn("量不到", pre, "前提：PreToolUse 這次有出聲，下面的否定才不是空轉")
        self.assertNotIn("已正常執行完成", pre, "PreToolUse 的扇出呼叫還沒執行")


#: 憑證來源的**雙欄登記表**（R83）：每個平台各自的答案都登記、兩欄在任何主機上都跑
#: （`platform`＝`sys.platform` 字面）。為何不做平台跳過＝Resume 證據檔 §L-4.12。
_CRED_COLUMNS = ("win32", "darwin")

#: 形態像真 OAuth token（base64url、無空白、>=20 字元）⇒ 通過 `_keychain_token` 的
#: 裸 token 判準。刻意不是 `"t"`：那個長度連判準的門檻都到不了，會讓 Keychain 欄
#: 「讀得到」那一格其實在測「讀不到」。
_FAKE_TOKEN = "sk-ant-oat01-" + "R82fake" * 5


def _cred_kwargs(test: unittest.TestCase, meter: object, platform: str,
                 readable: bool) -> dict:
    """把 `platform` 那一欄的憑證鋪成「讀得到／讀不到」，回 `measure_detail` 的注入參數。
    史料搬至 CrossPlatform_R189_SessionGate_Family_Lock_Audit_Evidence.md〈九-F〉§53。"""
    old_creds = meter.CREDENTIALS
    test.addCleanup(setattr, meter, "CREDENTIALS", old_creds)
    missing = _tmpdir(test, "nocreds-") / "nope.json"

    def trap(argv: list) -> tuple:
        raise AssertionError(f"非 darwin 平台不得去問 Keychain：{argv}")

    if platform == "darwin":
        # 🔴 檔案一律指到不存在的路徑，這**不是佈景而是控制組**：哪天 darwin 分支被改
        # 成（或退回成）讀檔，這一欄的「讀得到」那一格會當場翻成 no-credentials-darwin。
        meter.CREDENTIALS = missing
        blob = json.dumps({"claudeAiOauth": {"accessToken": _FAKE_TOKEN}})
        return {"platform": "darwin",
                "runner": (lambda argv: (0, blob)) if readable
                else (lambda argv: (1, ""))}
    if readable:
        tmp = _tmpdir(test, "creds-") / "c.json"
        tmp.write_text(json.dumps({"claudeAiOauth": {"accessToken": _FAKE_TOKEN}}),
                       encoding="utf-8", newline="\n")
        meter.CREDENTIALS = tmp
    else:
        meter.CREDENTIALS = missing
    # runner 是**陷阱**：非 mac 那條路一個外部行程都不准起。踩到就是「每次取數多一次
    # subprocess」，而且在沒有 `security` 的機器上那會變成一個只在 CI 上出現的失效。
    return {"platform": "win32", "runner": trap}


def _expected_missing_reason(meter: object, platform: str) -> str:
    """該欄「憑證讀不到」時**應該**叫什麼名字。兩個字面刻意不同，見 `REASON_*` 的 WHY。"""
    return (meter.REASON_NO_CREDENTIALS_DARWIN if platform == "darwin"
            else meter.REASON_NO_CREDENTIALS)


class MeterFailureShapesTest(unittest.TestCase):
    """SD-B4：401 與斷網必須分得開；完整立案與 R83 署名訂正見證據檔 §I-18（R92 搬出）。"""

    def _with_fetch(self, status: int, payload: object,
                    platform: str = "win32", readable: bool = True,
                    headers: dict | None = None):
        """回 `(meter, kwargs)`；`kwargs` 直接展進 `measure_detail(4, **kwargs)`。

        🔴 R93：`fetch_usage` 回 3-tuple，第三格 `headers` 預設 `{}`——本類別驗的是
        401／斷網／schema 失效四種形狀，不驗帳號識別，故大多數呼叫端零意義。
        """
        meter = _meter()
        old = meter.fetch_usage
        hdrs = headers or {}
        meter.fetch_usage = lambda token, timeout=10: (status, payload, hdrs)
        self.addCleanup(setattr, meter, "fetch_usage", old)
        return meter, _cred_kwargs(self, meter, platform, readable)

    def test_unreadable_credentials_and_http_401_are_different_answers(self) -> None:
        """**兩欄都跑**：每個平台各自的憑證來源，兩條臂都要真的量到（見類 docstring）。"""
        for platform in _CRED_COLUMNS:
            with self.subTest(platform=platform):
                meter, creds = self._with_fetch(401, None, platform, readable=True)
                self.assertEqual(meter.measure_detail(4, **creds), (None, "http-401"),
                                 "憑證讀得到卻沒走到 HTTP ⇒ 這一欄的 401 臂量不到")
                _, gone = self._with_fetch(401, None, platform, readable=False)
                missing = _expected_missing_reason(meter, platform)
                self.assertEqual(meter.measure_detail(4, **gone), (None, missing))
                self.assertNotEqual(missing, "http-401")

    def test_a_connection_failure_is_not_an_http_code(self) -> None:
        """`fetch_usage` 用 status 0 表示「連線層就失敗」⇒ 不得被印成 `http-0`。"""
        for platform in _CRED_COLUMNS:
            with self.subTest(platform=platform):
                meter, creds = self._with_fetch(0, None, platform)
                self.assertEqual(meter.measure_detail(4, **creds),
                                 (None, meter.REASON_UNREACHABLE))

    def test_every_http_code_survives_into_the_reason(self) -> None:
        # 🔴 R100：429 已移出本母體（PRD §8 第 1 列），改由
        # `RateLimitIsAFloorNotAnUnknownTest` 承接。
        # 史料搬至 CrossPlatform_R189_SessionGate_Family_Lock_Audit_Evidence.md〈九-F〉§54。
        for platform in _CRED_COLUMNS:
            for status in (403, 500, 503):
                with self.subTest(platform=platform, status=status):
                    meter, creds = self._with_fetch(status, None, platform)
                    self.assertEqual(meter.measure_detail(4, **creds)[1],
                                     f"http-{status}")

    def test_a_200_with_no_readable_bucket_is_its_own_shape(self) -> None:
        """200 但一個桶都讀不到，與 401 是不同的病（一個是認證、一個是 schema）。"""
        for platform in _CRED_COLUMNS:
            with self.subTest(platform=platform):
                meter, creds = self._with_fetch(200, {"five_hour": {}}, platform)
                self.assertEqual(meter.measure_detail(4, **creds),
                                 (None, meter.REASON_NO_BUCKETS))

    def test_a_good_reading_carries_ok_and_the_narrow_measure_is_unchanged(self) -> None:
        """既有呼叫端的窄介面不得被改壞——`measure()` 仍然回 dict／None。

        沿革已搬至 CrossPlatform_R122_Guard_Prose_Migration.md
        〈test_a_good_reading_carries_ok_and_the_narrow_measure_is_unchanged R82／R96 訂正〉。
        """
        payload = {"five_hour": {"utilization": 61.0, "resets_at": None},
                   "limits": [{"kind": "session", "percent": 61,
                               "resets_at": "2026-08-09T04:59:59+00:00"}]}
        for platform in _CRED_COLUMNS:
            with self.subTest(platform=platform):
                meter, creds = self._with_fetch(200, payload, platform)
                reading, reason = meter.measure_detail(4, **creds)
                self.assertEqual(reason, "ok")
                self.assertEqual(
                    {(a["kind"], a["pct"], a["resets_at"]) for a in reading["axes"]},
                    {("session", 61.0, "2026-08-09T04:59:59+00:00"),
                     ("five_hour", 61.0, None)})
        old_token = meter.token_detail
        meter.token_detail = lambda *a, **k: (_FAKE_TOKEN, meter.REASON_OK)
        self.addCleanup(setattr, meter, "token_detail", old_token)
        self.assertEqual(len(meter.measure(4)["axes"]), 2)

    def test_the_two_platform_columns_are_not_the_same_column(self) -> None:
        """後設鎖：把矩陣退化成「兩欄其實走同一條路」時必紅。

        沒有這一條，上面那些 `for platform in _CRED_COLUMNS` 可以在**兩欄都走檔案**
        （例如有人把 `platform` 參數接掉、或 `_cred_kwargs` 兩欄回同一份 kwargs）
        的情況下全部照樣綠——迴圈跑了兩次、判準沒有鑑別力，這是本 repo 判過的假綠形態。
        """
        meter = _meter()
        mac = _cred_kwargs(self, meter, "darwin", readable=True)
        pc = _cred_kwargs(self, meter, "win32", readable=True)
        self.assertNotEqual(mac["platform"], pc["platform"])
        # Keychain 欄真的會呼叫 runner（拿得到 token）；檔案欄的 runner 是會炸的陷阱，
        # 所以「檔案欄沒有炸」本身就是「它一次都沒去問 Keychain」的證據。
        self.assertEqual(meter.access_token(**mac), _FAKE_TOKEN)
        self.assertEqual(meter.access_token(**pc), _FAKE_TOKEN)
        # 兩欄的「讀不到」必須叫不同的名字，否則 mac 上真正的原因永遠說不出口。
        self.assertNotEqual(_expected_missing_reason(meter, "darwin"),
                            _expected_missing_reason(meter, "win32"))


class RateLimitIsAFloorNotAnUnknownTest(unittest.TestCase):
    """`DEF-200-197`：429 是遙測端點（usage）的限流、不是模型額度——走「量不到」（band=unmeasured、
    cap=degraded_cap），不得被轉譯成「量到 100%」的 halt 地板；伺服器報的 `Retry-After` 走 meter
    自己的旁檔、不進額度快取，並在畫面上自帶尺名（遙測通道）。類名沿用舊稱（`parallel_timing_seed`
    以類名為鍵）；語意已反轉：舊稱描述的是被推翻的「地板」設計。"""

    def setUp(self) -> None:
        self.tmp = _tmpdir(self, "q429-")
        for name, value in (("quota_cache_path", lambda: self.tmp / quota_meter.CACHE_NAME),
                            ("fanout_ledger_path", lambda: self.tmp / "ledger.d"),
                            ("quota_latch_path", lambda: self.tmp / "latch.json"),
                            *_TRACE_ISOLATION(self)):
            old = getattr(qg, name)
            setattr(qg, name, value)
            self.addCleanup(setattr, qg, name, old)
        # 旁檔住 `cache_path()` 旁：指到本案專屬目錄，別讓 `Retry-After` 漏進模組圍籬共用的根。
        env = unittest.mock.patch.dict(os.environ, {quota_meter.CACHE_DIR_ENV: str(self.tmp)})
        env.start()
        self.addCleanup(env.stop)
        self.meter = _meter()
        self.creds = _cred_kwargs(self, self.meter, "darwin", readable=True)
        real = self.meter.measure_detail
        # `refresh_quota_blocking` 只傳 timeout：憑證注入縫由這層補上（同 production 呼叫形狀）。
        self.meter.measure_detail = lambda timeout=4, **kw: real(timeout, **self.creds)
        self.addCleanup(setattr, self.meter, "measure_detail", real)

    def _fake_429(self, meter: object, headers: dict) -> None:
        """注入一個**回 429 的假 opener**（不是替掉 `fetch_usage`）。
        史料搬至 CrossPlatform_R189_SessionGate_Family_Lock_Audit_Evidence.md〈九-F〉§55。"""
        msg = email.message.Message()
        for key, val in headers.items():
            msg[key] = val

        def boom(req, timeout=10):  # noqa: ARG001
            raise urllib.error.HTTPError(meter.USAGE_URL, 429, "Too Many Requests",
                                         msg, None)

        old = urllib.request.urlopen  # DEF-200-448：quota_meter 內延遲 import，替身下在全域模組
        urllib.request.urlopen = boom
        self.addCleanup(setattr, urllib.request, "urlopen", old)

    @staticmethod
    def _problems_of_429(decision: quota_policy.Decision) -> list[str]:
        """429 的決策必須是「量不到」：unmeasured、收緊但不鎖死、不憑空生出軸。"""
        cap_prepare = quota_policy.DEFAULT_POLICY.cap_prepare
        problems = []
        if decision.band != quota_policy.BAND_UNMEASURED:
            problems.append(f"band={decision.band}：429 被轉譯成量到的水位")
        if decision.cap is None or not 0 < decision.cap <= cap_prepare:
            problems.append(f"cap={decision.cap}：量不到要 1<=cap<=cap_prepare({cap_prepare})")
        if decision.per_axis:
            problems.append("429 憑空生出了軸")
        return problems

    def _decision_now(self) -> tuple[quota_policy.Decision, datetime]:
        now = datetime.now(UTC).astimezone()
        return quota_policy.decide(qg.read_quota(now), now,
                                   quota_policy.DEFAULT_POLICY), now

    def test_a_429_is_unmeasured_and_never_a_halt_or_a_wake_up(self) -> None:
        """本項的止血斷言：429 ⇒ `(None, 量不到字面)` ⇒ unmeasured；走真閘也不得停工、
        不得寫任務書、不得武裝喚醒（真實事故：兩個 agent 窗在真實額度三成時收到停止水位）。"""
        self._fake_429(self.meter, {"Retry-After": "120"})
        reading, reason = self.meter.measure_detail(4)
        self.assertIsNone(reading, f"429 回了讀數 ⇒ 又把「量不到」轉譯成「量到 100%」：{reading}")
        self.assertEqual(reason, self.meter.REASON_RATE_LIMITED_UNMEASURED)
        decision, _ = self._decision_now()
        self.assertEqual(self._problems_of_429(decision), [])
        acted: list = []
        buf = io.StringIO()
        with contextlib.redirect_stderr(buf):
            rc = qg.quota_gate(
                {"tool_name": "Agent", "hook_event_name": "PreToolUse"}, blocking=("Agent",),
                latch_read=lambda path: set(),
                latch_write=lambda *a: acted.append(("latch", a)),
                plan_writer=lambda *a, **k: acted.append(("plan", a)),
                waker=lambda *a, **k: acted.append(("waker", a)) or {})
        self.assertEqual(acted, [], "429 觸發了 halt 動作（閂鎖／任務書／喚醒）")
        self.assertNotIn("停止水位", buf.getvalue())
        self.assertIn("量不到", buf.getvalue(), "量不到卻沒有出聲")
        self.assertIn(rc, (0, 2))

    def test_red_the_old_floor_shape_is_caught_by_the_same_criterion(self) -> None:
        """**紅綠自證**：把舊形態（429 ⇒ pct=100 的單軸地板讀數寫進快取）貼回來，同一條判準必紅。"""
        now = datetime.now(UTC).astimezone()
        floor = {"schema": self.meter.SCHEMA, "source": "endpoint", "http_status": 429,
                 "measured_at": now.isoformat(timespec="seconds"), "account_key": None,
                 "axes": [{"kind": "rate_limited", "pct": 100.0, "resets_at": None,
                           "group": None, "is_active": True, "severity": "critical",
                           "scope_model": None, "via": "http-429-floor"}]}
        self.meter.write_cache(floor, qg.quota_cache_path())
        decision, _ = self._decision_now()
        self.assertEqual(decision.band, quota_policy.BAND_HALT, "前提不成立：舊形態應落 halt")
        self.assertTrue(self._problems_of_429(decision), "舊形態沒被判準抓到＝零鑑別力")

    def test_a_429_leaves_the_last_good_cache_and_the_burn_ledger_untouched(self) -> None:
        """好快取 ⇒ 429 ⇒ 快取一個位元組都不動、落款不長新列（舊形態把 `fp: []` 的合成列寫進去、
        還抹掉 account_key／posture）。快取先過期才會走到補量那一支。"""
        cache = _quota_cache(self.tmp, 30.0, age=600.0, account_key="acct-0123456789")
        before = cache.read_bytes()
        self._fake_429(self.meter, {"Retry-After": "120"})
        report = RIO.pace_report()
        self.assertEqual(cache.read_bytes(), before, "429 蓋掉了上一份好快取")
        ledger = qg.burn_ledger_path()
        rows = ledger.read_text(encoding="utf-8").splitlines() if ledger.exists() else []
        self.assertEqual(rows, [], "429 讓落款長出新列（合成讀數進了攤提樣本）")
        self.assertIn("量不到", report)
        self.assertIn("遙測通道", report, "`--pace` 沒把遙測限流的恢復時刻說出口")

    def test_the_server_reported_retry_after_reaches_the_screen_as_a_telemetry_sentence(
            self) -> None:
        """`Retry-After` ⇒ meter 旁檔 ⇒ `QuotaState.retry_after` ⇒ `Decision.retry_after` ⇒ 畫面
        一句「遙測通道……」。字面自帶尺名、不借用「節流」一詞（那是額度尺的詞）。"""
        self._fake_429(self.meter, {"Retry-After": "120"})
        self.meter.measure_detail(4)
        hint = self.meter.read_retry_hint()
        self.assertIsNotNone(hint, "429 的 Retry-After 沒有落旁檔")
        now = datetime.now(UTC).astimezone()
        state = qg.read_quota(now)
        self.assertEqual((state.axes, state.retry_after), ((), hint))
        decision = quota_policy.decide(state, now, quota_policy.DEFAULT_POLICY)
        self.assertEqual(decision.retry_after, hint)
        # 遙測退避不是額度 reset：reset 時刻的取用端都不得讀到它（否則 60 秒的退避會變成排程）。
        self.assertIsNone(qm.binding_resets_at(decision))
        self.assertIsNone(qm.halt_resets_at(decision))
        line = qm.throttle_horizon_line(decision, now)
        self.assertIn(qm.UNMEASURED_HORIZON_LINE, line, "量不到的主句不見了")
        self.assertIn("遙測通道", line)
        self.assertIn(hint, line)
        for phrase in ("提額", "不會自己解除", "沒有 reset 可以等", "節流"):
            self.assertNotIn(phrase, line, f"遙測限流被說成額度尺的話：{phrase}")

    def test_an_untrustworthy_or_expired_retry_after_prints_the_plain_unmeasured_line(
            self) -> None:
        """`Retry-After: 0`（DEF-200-196）全程沒有值；旁檔裡已過去的時刻不採信——兩者的句子都
        必須逐字等於沒有 Retry-After 時的量不到句（不得憑空說「可再量」）。"""
        for label, header in (("0 秒", "0"), ("已過去的 epoch", "1700000000")):
            with self.subTest(label):
                self._fake_429(self.meter, {"Retry-After": header})
                self.meter.measure_detail(4)
                if header == "0":
                    self.assertIsNone(self.meter.read_retry_hint(), "Retry-After:0 落了旁檔")
                decision, now = self._decision_now()
                self.assertEqual(qm.throttle_horizon_line(decision, now),
                                 qm.UNMEASURED_HORIZON_LINE)

    def test_a_later_good_measurement_clears_the_retry_hint(self) -> None:
        """限流解除（200）寫快取成功後旁檔必須消失：否則下一次量不到會印一句過時的「遙測限流」。"""
        self._fake_429(self.meter, {"Retry-After": "120"})
        self.meter.measure_detail(4)
        self.assertIsNotNone(self.meter.read_retry_hint(), "前提不成立：旁檔沒寫出來")
        good = {"schema": self.meter.SCHEMA, "source": "endpoint", "axes": [],
                "measured_at": datetime.now(UTC).astimezone().isoformat(timespec="seconds")}
        self.assertTrue(self.meter.write_cache(good, qg.quota_cache_path()))
        self.assertIsNone(self.meter.read_retry_hint(), "寫快取成功後旁檔還在")


class ThrottleBandSaysHowLongItLastsTest(unittest.TestCase):
    """WHY 全文搬至 CrossPlatform_Guard_Line_History.md〈R115 round-label-ok
    cbg ThrottleBandSaysHowLongItLastsTest WHY〉節。"""

    def _msg(self, resets_in: float | None) -> str:
        return qg.quota_throttle_message(
            _decision((("weekly_all", 85.0, resets_in),)), "Agent", 2,
            datetime.now(UTC).astimezone())

    def test_the_three_horizons_read_differently(self) -> None:
        near, far, none_at_all = self._msg(3600), self._msg(5 * 86400), self._msg(None)
        self.assertNotEqual({near, far, none_at_all}, {near},
                            "三種 reset 距離的訊息一模一樣 ⇒ 讀者分不出代價差一個數量級")
        self.assertIn("好幾天", far)
        self.assertIn("很快就會自己解除", near)
        self.assertIn("沒有 reset 可以等", none_at_all)

    def test_an_unmeasured_band_never_claims_there_is_no_reset(self) -> None:
        """DEF-200-452：「沒有 reset 可以等…只有人去提額…不會自己解除」是替**量到的軸沒有
        reset**（月度支出）寫的；`band=unmeasured`（`binding is None`：快取過期／搶輸補量名額）
        誤入同一句，與同則訊息「重量一次即可，不是取數壞掉」自相矛盾，還叫人去提額。"""
        now = datetime.now(UTC).astimezone()
        reason = "stale-cache（資料在，但已 602s > TTL 180s ⇒ 重量一次即可，不是取數壞掉）"
        decision = quota_policy.decide(quota_policy.QuotaState((), "", "stale-cache", reason),
                                       now, quota_policy.DEFAULT_POLICY)
        self.assertEqual(decision.band, quota_policy.BAND_UNMEASURED, "前提不成立")
        horizon = qm.throttle_horizon_line(decision, now)
        self.assertIn("量不到", horizon, "沒說出這道收緊是因為量不到")
        self.assertIn("--pace", horizon, "沒給量不到時的現查指令")
        throttle = qg.quota_throttle_message
        for label, text in {"horizon 句": horizon,
                            "Agent 節流": throttle(decision, "Agent", 2, now),
                            "Workflow 節流": throttle(decision, "Workflow", 0, now)}.items():
            for phrase in ("提額", "不會自己解除", "沒有 reset 可以等"):
                self.assertNotIn(phrase, text, f"{label}：量不到被說成「{phrase}」（spend 專用句）")

    def test_a_hysteresis_held_cap_does_not_claim_days_of_throttle(self) -> None:
        """DEF-200-435（SA 實證）：cap 被遲滯維持（放寬每個最小停留時間只 +1）而低於 binding 軸
        自己的 cap 時，「這道節流會連續套用好幾天」是假話——真因是分鐘尺度的遲滯，不是遠期 reset。"""
        own = _decision((("weekly_all", 75.0, 5 * 86400.0),))
        held = replace(own, cap=own.cap - 1,
                       recommended_fanout=min(own.recommended_fanout, own.cap - 1))
        now = datetime.now(UTC).astimezone()
        self.assertIn("好幾天", qg.quota_throttle_message(own, "Agent", 2, now),
                      "對照組：未被遲滯壓低時照舊")
        text = qg.quota_throttle_message(held, "Agent", 2, now)
        self.assertNotIn("好幾天", text, "遲滯維持的 cap 被說成要等好幾天")
        self.assertIn("遲滯", text)

    def test_the_far_reset_sentence_is_true_in_every_context_that_prints_it(self) -> None:
        """DEF-200-435：遠期 reset 那句由五個語境共用（Agent 節流、halt 重複阻斷、Workflow 節
        流、`--pace`、prepare），此前多帶的「等窗口清空就能再派」只對 Agent 節流為真，其餘叫人
        等一個不會來的事件＝無做工空轉同形。`--pace` 那一格在 WiredToTheBurnPath 類。"""
        now = datetime.now(UTC).astimezone()
        far, cases = 5 * 86400.0, {}
        shared = _decision((("weekly_all", 75.0, far),))
        cases["Agent 節流"] = qg.quota_throttle_message(shared, "Agent", 2, now)
        cases["Workflow 節流"] = qg.quota_throttle_message(shared, "Workflow", 0, now)
        cases["halt 重複阻斷"] = qm.quota_halt_repeat_message(
            _decision((("weekly_all", 99.0, far),)), now, "PreToolUse", "Agent", "opus")
        cases["prepare 訊息"] = qm.quota_prepare_message(
            _decision((("weekly_all", 90.0, far),)), "plan.md", now)
        for label, text in cases.items():
            with self.subTest(label):
                self.assertIn("好幾天", text, "對照組：cap 會持續到遠期 reset 這件事仍要說")
                for phrase in ("窗口清空", "被擋的這一次", "不是等一下就好"):
                    self.assertNotIn(phrase, text, f"{label}：這句話在此語境為假或自相矛盾")
        self.assertIn("等一下再派", cases["Agent 節流"], "Agent 節流（窗口會滾動）才有這句")

    def test_the_far_reset_sentence_never_claims_the_cap_will_not_loosen(self) -> None:
        """DEF-200-435：同為 75%，cap 隨 reset 逼近自己放寬（far→mid：2→4；near 起不再放寬），此
        句卻曾斷言不會放寬（每次 `--pace` 都印）；停止帶反過來：cap 恆為 0、到 reset 才解除，不得說
        會逐步放寬。前提與禁句同一格；唯一來源 `throttle_horizon_line()`，直接判它。"""
        caps = {m: _decision((("weekly_all", 75.0, m * 60.0),)).cap for m in (7200, 1440, 480)}
        self.assertTrue(caps[7200] < caps[1440] <= caps[480], f"前提不成立：{caps}")
        now = datetime.now(UTC).astimezone()
        text = qm.throttle_horizon_line(_decision((("weekly_all", 75.0, 5 * 86400.0),)), now)
        self.assertIn("好幾天", text, "對照組：遠期 reset 的句子有印出來")
        for phrase in ("不會自己放寬", "不會放寬", "不放寬", "才解除"):  # 後者是停止帶的措辭
            self.assertNotIn(phrase, text, "cap 會隨 reset 逼近放寬，這句是假話")
        halt = qm.throttle_horizon_line(_decision((("weekly_all", 99.0, 5 * 86400.0),)), now)
        self.assertNotIn("逐步放寬", halt, "停止帶 cap 恆為 0 直到 reset，不隨 reset 逼近放寬")

    def test_the_cap_ladder_now_moves_with_the_reset_distance(self) -> None:
        """R82/R86 訂正；cap 隨 reset 距離變動之完整立案見證據檔 §I-21（R92 搬出）。"""
        near = _decision((("weekly_all", 85.0, 600.0),))
        mid = _decision((("weekly_all", 85.0, 20 * 3600.0),))
        far = _decision((("weekly_all", 85.0, 5 * 86400.0),))
        self.assertEqual(near.cap, mid.cap, "cap 不吃加速乘數：近端與中段同 cap（加速只在 rec）")
        self.assertGreater(near.recommended_fanout, mid.recommended_fanout,
                           "reset 近在眼前卻沒有比較寬鬆 ⇒ 6b 沒有接上")
        self.assertGreater(mid.cap, far.cap, "reset 遠在五天後卻沒有比較緊 ⇒ 6b 沒有接上")
        self.assertEqual(_decision((("weekly_all", 96.0, 3600.0),)).cap, 0)
        self.assertEqual(_decision((("weekly_all", 96.0, 600.0),)).cap, 0,
                         "halt 帶吃了 horizon 乘數 ⇒ 「停止」變成可以被時間放寬")


# ════════════════════════════ R82：HELM-01 載具面／L4-02／L4-03／Q2-01
_ESCALATION_SRC = _REPO_ROOT / "tools" / "lib" / "quota_escalation.py"


def modal_channel_problems(source: str) -> list[str]:
    """通知載具的**形態**判準（空＝通過）。純函式，紅綠由注入自證。

    判的是「這份原始碼裡有沒有任何一條奪焦／要求點擊／會杵在螢幕上的管道」。
    `msg.exe` 是 Windows 上唯一一個會這樣做的內建 CLI 管道，而 R81 版正是用它——
    使用者三度收到的那個十分鐘模態對話框就是 `msg.exe * /TIME:600`。
    """
    problems: list[str] = []
    for lineno, line in enumerate(source.splitlines(), 1):
        code = line.split("#", 1)[0]
        for needle in ("msg.exe", "/TIME:", "MessageBox", "-Confirm:$true"):
            if needle in code:
                problems.append(f"{lineno}: 出現模態管道字面 `{needle}` ⇒ 會奪焦／要求點擊")
    return problems


class NotifyIsNeverModalTest(unittest.TestCase):
    """🔴 HELM-01 的**載具面**：使用者逐字要求「請確認並修正**無彈窗**執行」。

    三件事各自獨立成立，缺一都會讓彈窗以另一種形式回來：①模態管道整條不在原始碼裡；
    ②整條桌面通道**預設關閉**；③開啟時走的是非模態管道（托盤氣球，不奪焦、不要求點擊）。
    """

    def setUp(self) -> None:
        self.calls: list[list[str]] = []
        old = escalation.subprocess.run
        escalation.subprocess.run = self._run
        self.addCleanup(setattr, escalation.subprocess, "run", old)
        env = unittest.mock.patch.dict(os.environ)  # DEF-200-464：還原整份環境而非 pop
        env.start()
        self.addCleanup(env.stop)
        os.environ.pop(escalation.NOTIFY_ENV, None)

    def _run(self, argv, **kwargs):  # noqa: ANN001, ANN202
        self.calls.append(list(argv))
        return subprocess.CompletedProcess(argv, 0, b"", b"")

    def test_the_modal_channel_is_gone_from_the_source(self) -> None:
        self.assertEqual(
            modal_channel_problems(_ESCALATION_SRC.read_text(encoding="utf-8")), [],
            "模態管道又回到通知載具裡了 ⇒ HELM-01 復發")

    def test_the_scanner_would_actually_catch_it(self) -> None:
        """合成注入（紅）：把 R81 那一行原封不動注回去，判準必須指著它。

        少了這一支，上面那條綠只證明「今天沒有」，不證明「有的時候會被抓到」——
        本 repo 判過的「鎖在、但沒有鑑別力」正是這個形態。
        """
        injected = 'argv = ["msg.exe", "*", "/TIME:600", text]\n'
        problems = modal_channel_problems(injected)
        self.assertTrue(problems, "把模態管道注回去竟然放行 ⇒ 本判準沒有牙齒")
        self.assertIn("msg.exe", problems[0])
        self.assertEqual(modal_channel_problems('# 舊版走的是 msg.exe /TIME:600\n'), [],
                         "註解裡合法地提到它也被判紅 ⇒ 假紅會讓下一個人把判準關掉")

    def test_the_desktop_channel_is_off_by_default(self) -> None:
        """預設就不敲——這是使用者的直接指令，不是可調的偏好。"""
        rc = escalation.notify("t", "b")
        self.assertEqual(rc, escalation.NOTIFY_OFF_RC)
        self.assertEqual(self.calls, [], "開關關著卻仍然起了一支通知行程")

    def test_when_explicitly_enabled_the_channel_is_still_non_modal(self) -> None:
        """開關打開時也不得回到模態：Windows 走托盤氣球（`ShowBalloonTip`）。"""
        os.environ[escalation.NOTIFY_ENV] = "1"
        escalation.notify("AutoSDD 需要你", "月度支出上限")
        self.assertEqual(len(self.calls), 1)
        argv = " ".join(self.calls[0])
        if sys.platform == "win32":
            self.assertIn("ShowBalloonTip", argv)
            self.assertIn("-WindowStyle Hidden", argv)
        self.assertNotIn("msg.exe", argv)

    def test_the_three_silent_outcomes_stay_distinguishable(self) -> None:
        """「開關關著」「沒東西要救」「管道不存在」三者的 rc 必須互不相同。

        混成同一個值時，通知的失效就回到 R81 立案時那個「靜默且事後查不出來」的狀態。
        """
        self.assertEqual(len({escalation.NOTIFY_OFF_RC, escalation.NOTIFY_NO_RESCUE_RC,
                              127, 0}), 4)


class PlanGarbageCollectionTest(unittest.TestCase):
    """HELM-01 的殘骸面：終態收掉自己那一份，另加一個可重跑的年齡門檻。"""

    def setUp(self) -> None:
        self.tmp = _tmpdir(self, "r82-gc-")

    def _plan(self, name: str, age_days: float) -> Path:
        path = self.tmp / f"{guard.PLAN_PREFIX}{name}.md"
        path.write_text("# 任務書\n", encoding="utf-8", newline="\n")
        stamp = time.time() - age_days * 86400
        os.utime(path, (stamp, stamp))
        return path

    def test_only_the_stale_ones_and_the_current_one_go(self) -> None:
        fresh, stale = self._plan("fresh", 0.0), self._plan("stale", 30.0)
        current = self._plan("current", 0.0)
        audit = escalation.gc_plans(current, root=self.tmp)
        self.assertEqual(audit["gc_plans"], 2)
        self.assertFalse(current.is_file(), "終態沒有收掉自己那一份")
        self.assertFalse(stale.is_file(), "30 天前的殘骸還留著")
        self.assertTrue(fresh.is_file(),
                        "🔴 把還在等的哨兵的任務書一起刪了 ⇒ 續航鏈的地板被自己拆掉")

    def test_a_waiting_sentinel_outlives_a_whole_quota_window(self) -> None:
        """門檻的**方向**：一支還在等額度的哨兵，任務書可能整整 5 小時沒被寫過。

        門檻若短於一個額度視窗，回收器會在最需要那份檔的時候把它刪掉。
        """
        self.assertGreater(escalation.PLAN_GC_AGE_SECONDS, 5 * 3600)

    def test_an_unwritable_victim_never_becomes_a_failure(self) -> None:
        """刪不掉最多是留著：終態路徑上的清理不得反過來變成故障源。"""
        self.assertEqual(escalation.gc_plans(self.tmp / "nope.md", root=self.tmp),
                         {"gc_plans": 0})


class QuotaDegradationReachesTheModelTest(unittest.TestCase):
    """🔴 L4-02：降級**有出聲，但出在一個沒有讀者的通道上**（立案原文＝Resume 證據檔
    §L-3.21）。
    ⇒ 換通道不換 rc：`hookSpecificOutput.additionalContext` 是 exit 0 下唯一送得進
    模型上下文的管道。螢幕上「量不到」與「水位很低」從此分得開。
    """

    def setUp(self) -> None:
        self.tmp = _tmpdir(self, "r82-l4-02-")
        self.buf = io.StringIO()
        saved = (sys.stdout, qg.degraded_stamp_path, qg.quota_trace_path)
        sys.stdout = self.buf
        qg.degraded_stamp_path = lambda source: self.tmp / f"stamp-{source}"
        qg.quota_trace_path = lambda: self.tmp / "trace.jsonl"
        self.addCleanup(self._restore, saved)

    def _restore(self, saved) -> None:  # noqa: ANN001
        qg.flush_to_model()  # 別把待送訊息留給 atexit——那會印到真的 stdout 上
        sys.stdout, qg.degraded_stamp_path, qg.quota_trace_path = saved

    def test_the_degraded_message_goes_out_on_the_channel_the_model_reads(self) -> None:
        """🔴 R91：`note_degraded()` 改由共用發射口 `platform_utils.emit_to_model()` 送，
        而它**只累積、不輸出**（一個行程至多一份 JSON，見該檔的立案）⇒ 本組要觀測就得
        顯式 flush 一次。production 的唯一 flush 站點是 `atexit`，由
        `SingleEmitterHasOneFlushSiteTest` 釘住。"""
        qg.note_degraded("meter-unreachable", "同步取數失敗")
        qg.flush_to_model()
        payload = json.loads(self.buf.getvalue().strip())
        self.assertEqual(payload["hookSpecificOutput"]["hookEventName"], "PreToolUse")
        context = payload["hookSpecificOutput"]["additionalContext"]
        self.assertIn("量不到", context)
        self.assertIn("meter-unreachable", context,
                      "訊息裡沒有 source ⇒ 四種失效又塌回同一句話")

    def test_the_ttl_latch_still_governs_the_new_channel(self) -> None:
        """反向：閂鎖住的那幾次**不得**在新通道上再喊一次。

        少了這一條，「同一個 source 每 180 秒只說一次」這條節制只剩半邊；而每次工具
        呼叫都出聲的守衛會被整個關掉，那是本 repo 反覆判過的形態。
        """
        qg.note_degraded("meter-unreachable", "第一次")
        qg.flush_to_model()
        first = self.buf.getvalue()
        # 🔴 R91：`ensure_ascii=True`（見 `platform_utils.emit_to_model` 的約束②）⇒ CJK 在
        # 線上是 `\uXXXX`，子字串比對會假紅。要比對就得先像 CC 那樣把它 parse 回來。
        self.assertIn("第一次", json.loads(first)["hookSpecificOutput"]["additionalContext"],
                      "第一次就沒送出去 ⇒ 下面那個相等是假綠")
        qg.note_degraded("meter-unreachable", "第二次")
        qg.flush_to_model()
        self.assertEqual(self.buf.getvalue(), first, "閂鎖住了卻仍在 stdout 喊了第二次")

    def test_a_muted_call_returns_the_empty_string(self) -> None:
        """回傳值就是「這一次到底說了沒」——呼叫端要靠它才分得出來。"""
        self.assertTrue(qg.note_degraded("no-credentials", "憑證讀不到"))
        self.assertEqual(qg.note_degraded("no-credentials", "憑證讀不到"), "")

    def test_the_notice_declares_the_event_it_was_actually_called_from(self) -> None:
        """🔴 R83／D3：事件名此前**硬寫** `"PreToolUse"`，靠的是「本閘只由 PreToolUse 呼叫」
        那句射程宣稱；接上 PostToolUse 的那一刻它就是假的。失效外觀與「額度很健康」相同：
        `hookEventName` 不符時 CC 丟掉整個 `additionalContext` ⇒ 降級通報靜默失效。"""
        for event in ("PreToolUse", "PostToolUse"):
            with self.subTest(event=event):
                qg.note_degraded(f"src-{event}", "同步取數失敗", event=event)
                qg.flush_to_model()
                emitted = [json.loads(ln)["hookSpecificOutput"]["hookEventName"]
                           for ln in self.buf.getvalue().splitlines() if ln.startswith("{")]
                self.assertEqual(emitted[-1], event, "事件名又被寫死 ⇒ 通報進不了模型上下文")


class MacCredentialSourceTest(unittest.TestCase):
    """WHY 全文搬至 CrossPlatform_Guard_Line_History.md〈R115 round-label-ok
    cbg MacCredentialSourceTest WHY〉節。"""

    def setUp(self) -> None:
        self.meter = _meter()
        self.seen: list[list[str]] = []

    def _runner(self, rc: int, out: str):  # noqa: ANN202
        def call(argv: list[str]) -> tuple[int, str]:
            self.seen.append(argv)
            return rc, out
        return call

    def test_darwin_asks_the_keychain_not_the_filesystem(self) -> None:
        token = self.meter.access_token(
            "darwin", self._runner(0, '{"claudeAiOauth":{"accessToken":"T-OK"}}'))
        self.assertEqual(token, "T-OK")
        self.assertEqual(self.seen[0][:2], ["security", "find-generic-password"])
        self.assertIn(self.meter.KEYCHAIN_SERVICE, self.seen[0])

    def test_a_non_darwin_platform_never_shells_out(self) -> None:
        """控制組：Windows／Linux 那條路一個外部行程都不准起（它讀的是檔案）。"""
        self.meter.access_token("win32", self._runner(0, "should-not-be-used"))
        self.assertEqual(self.seen, [],
                         "非 mac 平台也去問 Keychain ⇒ 每次取數多一次 subprocess")

    def test_a_missing_keychain_entry_is_loud_not_silent(self) -> None:
        """取不到就必須有一個**mac 專屬**的理由字面。

        與 `no-credentials` 混成一個時，「這台 mac 的 Keychain 沒接上」與「憑證檔不在」
        讀起來一模一樣——而後者在 mac 上恆真，於是真正的原因永遠說不出口。
        """
        self.assertEqual(self.meter.access_token("darwin", self._runner(1, "")), "")
        self.assertNotEqual(self.meter.REASON_NO_CREDENTIALS_DARWIN,
                            self.meter.REASON_NO_CREDENTIALS)

    def test_the_darwin_reason_really_reaches_measure_detail(self) -> None:
        """接線層綠不代表接上電；R83 改寫載具與輪號署名訂正完整立案見證據檔 §I-22（R92 搬出）。"""
        self.assertEqual(
            self.meter.measure_detail(1, platform="darwin", runner=self._runner(1, ""))[1],
            self.meter.REASON_NO_CREDENTIALS_DARWIN)

    def test_a_keychain_prompt_nobody_answers_is_not_a_missing_entry(self) -> None:
        """🔴 R83／F2-③：**逾時與「沒有條目」必須是兩個字面。**

        兩者要做的事完全相反：沒有條目＝這台 mac 沒登入過（人要 `claude login`，等下去
        沒有意義）；逾時＝Keychain 跳了鎖定／授權提示而沒有人在螢幕前按（`security` 阻塞
        到 `KEYCHAIN_TIMEOUT_SECONDS`），憑證其實在、解鎖後下一次就量得到。修前兩者都回
        `no-credentials-darwin` ⇒ 痕跡讀起來一模一樣，而「量不到」在本 repo 的語意是
        **不節流** ⇒ 一個無人看管的排程會在「其實只要解鎖」的情況下永久不節流且完全靜默。
        """
        def blocked(argv: list[str]) -> tuple[int, str]:
            raise subprocess.TimeoutExpired(argv, self.meter.KEYCHAIN_TIMEOUT_SECONDS)

        timed_out = self.meter.measure_detail(1, platform="darwin", runner=blocked)[1]
        absent = self.meter.measure_detail(
            1, platform="darwin", runner=self._runner(1, ""))[1]
        self.assertEqual(timed_out, self.meter.REASON_KEYCHAIN_TIMEOUT)
        self.assertNotEqual(timed_out, absent)
        # 逾時**不得**被寬的那條 `except Exception` 吃掉（`TimeoutExpired` 是
        # `SubprocessError` 的子類，攔截順序寫反就會靜默退回修前的行為，且全套照綠）。
        self.assertEqual(self.meter.token_detail("darwin", blocked),
                         ("", self.meter.REASON_KEYCHAIN_TIMEOUT))
        # 控制組：其他例外仍然是「沒有條目」，不得被一起升級成逾時（那是反方向的假話）。
        def boom(argv: list[str]) -> tuple[int, str]:
            raise OSError("security 不在這台機器上")

        self.assertEqual(self.meter.token_detail("darwin", boom)[1], absent)

    def test_garbage_from_the_keychain_never_becomes_a_token(self) -> None:
        """`security` 可能吐錯誤訊息而不是 JSON ⇒ 不得把它當 token 送出去。

        送出去的話會變成一個**永遠 401** 的假綠：取數看起來有在跑，只是永遠失敗。
        R83 補第三種形態（輪號訂正、實測 `True`）沿革原文＝Resume 證據檔 §L-3.22。
        """
        self.assertEqual(self.meter.access_token(
            "darwin", self._runner(0, "security: SecKeychainSearchCopyNext: not found\n")),
            "")
        self.assertEqual(self.meter.access_token("darwin", self._runner(0, "  ")), "")
        self.assertEqual(self.meter.access_token(
            "darwin", self._runner(0, "�" * 40)), "",
            "降解成 U+FFFD 的位元組被當成 token ⇒ 每一次取數都是永遠 401 的假綠")
        self.assertEqual(self.meter.access_token(
            "darwin", self._runner(0, "abcdefghij\x00klmnopqrstuvwxyz")), "",
            "控制字元不算 isspace()，只靠空白判準擋不掉它")
        # 控制組：真 token 形態（base64url、純 ASCII 可列印）**必須**通得過，否則這道
        # 收緊會把整條 mac 取數路變成恆空——那是把假綠換成假紅，同樣是靜默失能。
        # 取 `_FAKE_TOKEN` 而不是在這裡再拼一份同樣的字面：那個常數上方寫著「為什麼必須
        # 長成這樣」（要通得過裸 token 判準的長度門檻），複寫一份就是第二個會漂開的家。
        self.assertEqual(
            self.meter.access_token("darwin", self._runner(0, _FAKE_TOKEN)), _FAKE_TOKEN)


def dual_identity_problems(modules: object) -> list[str]:
    """同一支 `tools/lib` 模組有沒有被載成兩個模組物件（空＝通過）。純函式。

    🔴 Q2-01：`tools/lib` 既可以裸名 import（hook 那一側唯一走得通的形態），也可以
    `from lib import X`（planner／測試那一側走得通）。兩種寫法在同一個行程裡會產生
    **兩個相異的模組物件**——後果不是效能而是假綠：測試 monkeypatch `lib.quota_limits.X`
    不會影響 hook 用的 `quota_limits.X`，而兩邊的常數從此可以無聲地分岔。
    """
    names = set(modules)
    return [f"`{n}` 與 `lib.{n}` 同時在 sys.modules 裡 ⇒ 同一份原始碼有兩個模組物件"
            for n in sorted(names) if f"lib.{n}" in names]


class ModuleIdentityIsSingleTest(unittest.TestCase):
    """Q2-01：`tools/lib/*` 在 production 的 import 圖裡只准有**一個**模組身分。"""

    _PROBE = (
        "import json, sys\n"
        "sys.path.insert(0, r'{tools}')\n"
        "sys.path.insert(0, r'{hooks}')\n"
        "import session_resume_planner\n"
        "{extra}"
        "print(json.dumps(sorted(m for m in sys.modules if 'quota' in m)))\n"
    )

    def _modules(self, extra: str = "") -> list[str]:
        code = self._PROBE.format(tools=_REPO_ROOT / "tools",
                                  hooks=_REPO_ROOT / ".claude" / "hooks", extra=extra)
        proc = subprocess.run([sys.executable, "-c", code], capture_output=True,
                              text=True, check=False, cwd=str(_REPO_ROOT),
                              encoding="utf-8", errors="replace",
                              env={**os.environ, "PYTHONUTF8": "1"})
        self.assertEqual(proc.returncode, 0, proc.stderr)
        return json.loads(proc.stdout)

    def test_the_production_import_graph_has_one_object_per_module(self) -> None:
        self.assertEqual(dual_identity_problems(self._modules()), [])

    def test_the_check_would_actually_catch_a_split(self) -> None:
        """合成注入（紅）：多寫一行 `from lib import quota_limits` 就該轉紅。

        沒有這一支，上面那條綠只說明「今天沒有人這樣寫」，而 Q2-01 的整個立案就是
        「這種寫法今天成立、而且 repo 裡到處都是」。
        """
        # 🔴 `F401` 與 `\n` 之間那個空白不是排版：`test_no_invalid_escape_sequences.py::
        # TestNoqaDirectivesAreWellFormed` 判「規則碼後緊接非空白字元」＝ruff 眼中的非法
        # 豁免指令（該行實際完全沒被豁免）。本行是注入用的合成模組原始碼，少那個空白就會
        # 被那道鎖抓到。另注意本段刻意不讓指令名落在井號後第一個 token——ruff 會讀成指令。
        split = self._modules("from lib import quota_limits  # noqa: F401 \n")
        problems = dual_identity_problems(split)
        self.assertTrue(problems, f"雙身分注入竟然放行：{split}")
        self.assertIn("quota_limits", problems[0])

    def test_the_planner_takes_the_reexport_route_not_a_second_import(self) -> None:
        """成因面：planner 不得自己 `from lib import quota_limits`（那就是注入那一行）。

        🔴 只掃**剝掉註解之後**的程式碼：該檔的 WHY 註解裡合法地寫出了這個字面（它正在
        解釋為什麼不准這樣寫）。掃整份原始碼會把那段解釋判成違規——本 repo 判過的假紅
        形態，而假紅會讓下一個人把判準整個關掉。
        """
        code = "\n".join(line.split("#", 1)[0]
                         for line in _PLANNER.read_text(encoding="utf-8").splitlines())
        self.assertNotIn("from lib import quota_limits", code)


# ─────────────────────────────── 哨兵生命週期（R82／HELM-02；立案＝掌舵者當場截圖的三支 JOB）
def _transcript(tmp: Path, name: str, turns: int, span_seconds: float) -> Path:
    """合成一份逐字稿：`turns` 個 assistant 回合，首尾相距 `span_seconds`。

    刻意用真的 jsonl 而不是 monkeypatch `session_evidence`：被守的性質是「**從逐字稿**
    量得出這兩個數」，把量測換成假的就只剩下 `a >= b` 這個沒有人會弄壞的比較。
    """
    base = datetime(2026, 8, 9, 10, 0, 0, tzinfo=UTC)
    lines = []
    for i in range(max(turns, 1)):
        at = base + timedelta(seconds=(span_seconds * i / max(turns - 1, 1)))
        lines.append(json.dumps({
            "type": "assistant" if i < turns else "user",
            "timestamp": at.isoformat().replace("+00:00", "Z"),
            "message": {"model": "claude-opus-5", "usage": {"input_tokens": 10}}}))
    path = tmp / name
    path.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    return path


@_HEADLESS_ON
class SentinelArmingCriterionTest(unittest.TestCase):
    """WHY 全文搬至 CrossPlatform_Guard_Line_History.md〈R115 round-label-ok
    cbg SentinelArmingCriterionTest WHY〉節。"""

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)
        self.addCleanup(self._tmp.cleanup)
        self.spawned: list[tuple[str, str]] = []

    def _spawn(self, transcript: str, plan: str) -> bool:
        self.spawned.append((transcript, plan))
        return True

    def test_the_six_offenders_measured_this_round_would_not_arm(self) -> None:
        """現況控制組：實測到的那六支（2 回合、4~12 秒）一支都不得武裝。"""
        for span in (4, 5, 7, 7, 11, 12):
            self.assertFalse(should_arm := sentinel_lifecycle.should_arm(2, float(span)),
                             f"2 回合 / {span}s 竟然夠格武裝（{should_arm}）")

    def test_a_real_working_session_does_arm(self) -> None:
        """反向控制組：最小的真實 session（38 回合 / 853 秒）必須武裝。

        少了這一條，把門檻設成無限大也會全綠——而那等於把續航整個關掉，
        且失效方向是「排程器很乾淨」＝看起來像修好了。
        """
        self.assertTrue(sentinel_lifecycle.should_arm(38, 853.0))

    def test_both_measures_are_load_bearing(self) -> None:
        """AND 不是 OR：任一軸單獨達標都不得武裝（注入自證）。"""
        self.assertFalse(sentinel_lifecycle.should_arm(200, 10.0))   # 回合多但只活 10 秒
        self.assertFalse(sentinel_lifecycle.should_arm(2, 99999.0))  # 開著沒動一整天

    def test_evidence_comes_out_of_a_real_transcript(self) -> None:
        """量測面：回合數與跨度真的是從 jsonl 掃出來的。"""
        turns, span = sentinel_lifecycle.session_evidence(
            _transcript(self.tmp, "s.jsonl", 30, 1200.0))
        self.assertEqual(turns, 30)
        self.assertAlmostEqual(span, 1200.0, delta=1.0)

    def test_a_synthetic_quota_record_is_not_a_turn(self) -> None:
        """額度耗盡時 harness 寫進逐字稿的那筆佔位**不是**一次模型呼叫。

        它與 `guard.scan_transcript` 對同一筆的處置必須一致，否則「撞線很多次」會被
        算成「做了很多事」——而那正好是最需要判斷準確的那一刻。
        """
        path = self.tmp / "syn.jsonl"
        path.write_text("\n".join(json.dumps({
            "type": "assistant", "timestamp": f"2026-08-09T10:00:0{i}Z",
            "message": {"model": guard.SYNTHETIC_MODEL, "usage": {}}}) for i in range(5))
            + "\n", encoding="utf-8", newline="\n")
        self.assertEqual(sentinel_lifecycle.session_evidence(path)[0], 0)

    def test_maybe_arm_does_not_spawn_for_a_short_session(self) -> None:
        """端到端（注入 spawn）：短命 session ⇒ 一次都不 spawn、不留閂鎖。"""
        path = _transcript(self.tmp, "short.jsonl", 2, 12.0)
        why = sentinel_lifecycle.maybe_arm(path, "short", plan_path="p.md",
                                           spawn=self._spawn, tmp_dir=str(self.tmp))
        self.assertEqual(self.spawned, [])
        self.assertIn("below-threshold", why)
        self.assertFalse(sentinel_lifecycle.arm_marker_path("short", str(self.tmp)).exists())

    def test_maybe_arm_spawns_once_and_then_latches(self) -> None:
        """真 session ⇒ 武裝一次，之後每次工具呼叫都只讀閂鎖（不得重複註冊）。"""
        path = _transcript(self.tmp, "long.jsonl", 40, 900.0)
        first = sentinel_lifecycle.maybe_arm(path, "long", plan_path="p.md",
                                             spawn=self._spawn, tmp_dir=str(self.tmp))
        second = sentinel_lifecycle.maybe_arm(path, "long", plan_path="p.md",
                                              spawn=self._spawn, tmp_dir=str(self.tmp))
        self.assertEqual((first, second), ("armed", "latched"))
        self.assertEqual(len(self.spawned), 1, "重複武裝＝每次工具呼叫都外呼 powershell")

    def _arm_long(self) -> Path:
        path = _transcript(self.tmp, "long.jsonl", 40, 900.0)
        self.assertEqual(sentinel_lifecycle.maybe_arm(
            path, "long", plan_path="p.md", spawn=self._spawn, tmp_dir=str(self.tmp)), "armed")
        return path

    def test_a_latched_session_whose_job_vanished_rearms_on_the_next_tool_call(self) -> None:
        """DEF-200-269 F4：stamp 說已武裝、排程器現查卻沒有 ⇒ **自動重武裝**，不只印紅字
        （`--pace` 紅字要有人跑；`_heal_armed_drift` 掛在已死的 tick 裡——「job 消失型」漂移
        正是 tick 死掉的那一種）。`relatch_interval=0` 略過節流以直擊判準。"""
        path = self._arm_long()
        why = sentinel_lifecycle.maybe_arm(path, "long", plan_path="p.md", spawn=self._spawn,
                                           tmp_dir=str(self.tmp), list_jobs=lambda: [],
                                           relatch_interval=0.0)
        self.assertEqual(why, "relatched")
        self.assertEqual(len(self.spawned), 2, "漂移沒有觸發重 spawn")
        marker = json.loads(sentinel_lifecycle.arm_marker_path(
            "long", str(self.tmp)).read_text(encoding="utf-8"))
        self.assertEqual(marker.get("event"), "sentinel_relatched",
                         "重武裝沒留下與首次武裝互異的事件名 ⇒ 事後分不出漂移發生過")

    def test_unmeasurable_scheduler_does_not_trigger_relatch(self) -> None:
        """量不到（`None`）≠ 沒有：載具列舉失敗時維持 latched、零 spawn（同
        `armed_but_missing` 既有紀律）；job 確實還在亦然。"""
        path = self._arm_long()
        for jobs in (None, ["AutoSDD_Sentinel_long"]):
            with self.subTest(jobs=jobs):
                why = sentinel_lifecycle.maybe_arm(
                    path, "long", plan_path="p.md", spawn=self._spawn, tmp_dir=str(self.tmp),
                    list_jobs=lambda jobs=jobs: jobs, relatch_interval=0.0)
                self.assertEqual(why, "latched")
        self.assertEqual(len(self.spawned), 1)

    def test_relatch_is_throttled_to_one_scheduler_query_per_interval(self) -> None:
        """排程器列舉是一次外呼（launchctl／Get-ScheduledTask）⇒ 每 interval 最多一次；
        武裝當下即佔位（detached spawn 尚未註冊完成時立刻現查會得到假漂移）。"""
        calls: list[int] = []

        def jobs() -> list[str]:
            calls.append(1)
            return ["AutoSDD_Sentinel_long"]

        path = self._arm_long()
        kw = {"plan_path": "p.md", "spawn": self._spawn, "tmp_dir": str(self.tmp),
              "list_jobs": jobs}
        sentinel_lifecycle.maybe_arm(path, "long", relatch_interval=900.0, **kw)
        self.assertEqual(calls, [], "武裝後 interval 內就去列舉 ⇒ spawn 未落地會被判成漂移")
        sentinel_lifecycle.maybe_arm(path, "long", relatch_interval=0.0, **kw)
        self.assertEqual(len(calls), 1)
        sentinel_lifecycle.maybe_arm(path, "long", relatch_interval=900.0, **kw)
        self.assertEqual(len(calls), 1, "同一 interval 內列舉了第二次 ⇒ 節流失效")

    def test_session_start_clears_the_latch_so_resume_can_rearm(self) -> None:
        """`claude -r` 續接已下班的 session：閂鎖必須清得掉，否則續航靜默弄丟。"""
        path = _transcript(self.tmp, "long.jsonl", 40, 900.0)
        sentinel_lifecycle.maybe_arm(path, "long", plan_path="p.md",
                                     spawn=self._spawn, tmp_dir=str(self.tmp))
        self.assertTrue(sentinel_lifecycle.clear_arm_latch("long", str(self.tmp)))
        sentinel_lifecycle.maybe_arm(path, "long", plan_path="p.md",
                                     spawn=self._spawn, tmp_dir=str(self.tmp))
        self.assertEqual(len(self.spawned), 2)

    def test_claim_once_ttl_le_zero_ignores_negative_age_from_clock_skew(self) -> None:
        """DEF-200-296 鑑別力補強（DEF-200-299）：修復前 `age < 0.0` 會被誤判為
        「還在視窗內」而擋下——既有兩支測試從未逼出此分支。用 `os.utime` 把 stamp
        mtime 撥到未來直接構造 age<0。"""
        ledger = _ledger()
        now, future = 1_000_000.0, 1_000_060.0  # age = now - future = -60 < 0
        stamp = self.tmp / "skew.stamp"
        stamp.write_text("", encoding="utf-8")
        os.utime(stamp, (future, future))
        self.assertTrue(ledger.claim_once(stamp, ttl=0.0, now=now),
                         "ttl<=0 明說不節流，age<0 不得誤判為仍在視窗內")
        stamp2 = self.tmp / "skew2.stamp"
        stamp2.write_text("", encoding="utf-8")
        os.utime(stamp2, (future, future))
        self.assertFalse(ledger.claim_once(stamp2, ttl=120.0, now=now),
                          "ttl>0 時仍依既有 age 判準，不得被本次修法連帶改變")

    # ── R84／C3-C：每一條「醒來之後」的路徑都必須處置掉自己的排程 ──────────────
    # 史料搬至 CrossPlatform_R189_SessionGate_Family_Lock_Audit_Evidence.md〈九-F〉§56。
    _TICK_DISPOSALS = ("_schtasks_remove", "_register_and_record", "_resume_tick",
                       "_abort_and_unregister", "settle_window", "settle_superseded",
                       "hold_probe_without_main")
    #: 受判準約束的 tick 函式。兩支都要判：`_sentinel_tick` 的 probe 分支會交棒給
    #: `_resume_tick`，只判前者等於把一半的路徑交給運氣。
    _TICK_FUNCS = ("_sentinel_tick", "_resume_tick")

    @staticmethod
    def _returns_with_dominators(fn: ast.FunctionDef) -> list[tuple[int, set[str]]]:
        """每一個 `return` 的**支配呼叫集合**（同一條直線路徑上先於它的呼叫名）。

        分支體內的呼叫不算其他分支的支配者（「支配」≠「函式體內出現過」，後者零鑑別
        力）；迴圈 `orelse`／`except` handler 只拿到迴圈前／`try` 前的集合——往判紅的
        保守方向站。SD-09 沿革（§L-3.23）與分支拆法全文＝Resume 證據檔 §L-4.14。
        """
        out: list[tuple[int, set[str]]] = []
        try_types = (ast.Try, getattr(ast, "TryStar", ast.Try))

        def names_in(node: ast.AST) -> set[str]:
            # 🔴 v2.1.13 G3：`relay_machine.settle_window(...)` 是 attribute call
            # （`func` 是 `ast.Attribute`），舊版只認裸名 `ast.Name` 對它結構上是隱形
            # 的——跨檔委派同樣要能被算成支配者，見 `_TICK_DISPOSALS` 上方的 WHY。
            names: set[str] = set()
            for c in ast.walk(node):
                if not isinstance(c, ast.Call):
                    continue
                if isinstance(c.func, ast.Name):
                    names.add(c.func.id)
                elif isinstance(c.func, ast.Attribute):
                    names.add(c.func.attr)
            return names

        def branches(stmt: ast.stmt):
            """`(在進分支前就跑掉的呼叫, 各條獨立子路徑)`；回 `None` ＝這不是容器。"""
            if isinstance(stmt, ast.If):
                return names_in(stmt.test), [stmt.body, stmt.orelse]
            if isinstance(stmt, (ast.For, ast.AsyncFor)):
                return names_in(stmt.iter), [stmt.body, stmt.orelse]
            if isinstance(stmt, ast.While):
                return names_in(stmt.test), [stmt.body, stmt.orelse]
            if isinstance(stmt, (ast.With, ast.AsyncWith)):
                return ({n for item in stmt.items for n in names_in(item.context_expr)},
                        [stmt.body])
            if isinstance(stmt, try_types):
                return set(), [stmt.body, stmt.orelse, stmt.finalbody,
                               *(h.body for h in stmt.handlers)]
            if isinstance(stmt, ast.Match):
                return names_in(stmt.subject), [case.body for case in stmt.cases]
            return None

        def walk(body: list[ast.stmt], seen: set[str]) -> None:
            seen = set(seen)
            for stmt in body:
                if isinstance(stmt, ast.Return):
                    out.append((stmt.lineno, set(seen) | names_in(stmt)))
                    continue
                found = branches(stmt)
                if found is not None:
                    pre, bodies = found
                    seen |= pre
                    for sub in bodies:
                        walk(sub, seen)        # 各分支各拿一份副本
                    continue
                seen |= names_in(stmt)         # 直線陳述式：真的支配後面所有 return

        walk(fn.body, set())
        return out

    def test_every_tick_return_disposes_of_its_own_schedule(self) -> None:
        tree = ast.parse(_PLANNER.read_text(encoding="utf-8"))
        checked = 0
        for name in self._TICK_FUNCS:
            fn = next(n for n in ast.walk(tree)
                      if isinstance(n, ast.FunctionDef) and n.name == name)
            rets = self._returns_with_dominators(fn)
            self.assertTrue(rets, f"{name} 一個 return 都掃不到 ⇒ 判準空轉")
            for lineno, dominators in rets:
                checked += 1
                self.assertTrue(
                    dominators & set(self._TICK_DISPOSALS),
                    f"{name} 第 {lineno} 行的 return 沒有先處置排程"
                    f"（支配集合={sorted(dominators)}）⇒ 這一跑醒來、做了事、"
                    "然後把排程原封不動留著，下一個間隔還會再來一次")
        self.assertGreaterEqual(checked, 8, f"只掃到 {checked} 條 return 路徑 ⇒ 分母塌了")

    def test_the_abort_delegate_really_disposes(self) -> None:
        """委派名進了 `_TICK_DISPOSALS` ⇒ 必須釘住它**真的**拆排程（否則那個名字是空頭）。

        判準取「函式體的直線路徑上支配全部 return」而不是「體內出現過」——與上面那條
        判準同一把尺；委派哪天被改成「只在某個分支拆」時，四條 abort 路徑會一起悄悄
        失效，而表徵與現在完全相同（訊息照印、rc 照 1、排程留著）。
        """
        tree = ast.parse(_PLANNER.read_text(encoding="utf-8"))
        fn = next(n for n in ast.walk(tree)
                  if isinstance(n, ast.FunctionDef) and n.name == "_abort_and_unregister")
        rets = self._returns_with_dominators(fn)
        self.assertTrue(rets, "_abort_and_unregister 一個 return 都掃不到 ⇒ 判準空轉")
        for lineno, dominators in rets:
            self.assertIn(
                "_schtasks_remove", dominators,
                f"_abort_and_unregister 第 {lineno} 行的 return 沒有先拆排程"
                f"（支配集合={sorted(dominators)}）⇒ `_TICK_DISPOSALS` 裡的這個名字"
                "只是好聽，四條 abort 路徑實際上一條都沒有處置自己的排程")

    def test_the_settle_window_delegate_really_disposes(self) -> None:
        """v2.1.13 G3：`settle_window` 是 `_TICK_DISPOSALS` 裡唯一住在別的檔案的委派
        （`tools/lib/relay_machine.py`）——同 `_abort_and_unregister` 判例：委派名進了
        清單就必須釘住它**自己**每一條 return 路徑真的處置排程（重排下一窗或拆掉＋重掛
        哨兵），不能只是好聽的名字。
        """
        relay_src = (_REPO_ROOT / "tools" / "lib" / "relay_machine.py").read_text(
            encoding="utf-8")
        fn = next(n for n in ast.walk(ast.parse(relay_src))
                  if isinstance(n, ast.FunctionDef) and n.name == "settle_window")
        rets = self._returns_with_dominators(fn)
        self.assertTrue(rets, "settle_window 一個 return 都掃不到 ⇒ 判準空轉")
        disposals = {"_register_and_record", "_schtasks_remove", "_rearm_after_stop"}
        for lineno, dominators in rets:
            self.assertTrue(
                dominators & disposals,
                f"settle_window 第 {lineno} 行的 return 沒有先處置排程"
                f"（支配集合={sorted(dominators)}）⇒ `_TICK_DISPOSALS` 裡的 settle_window "
                "只是好聽的名字，跨檔委派實際上沒有處置排程")

    def test_the_hold_probe_delegate_really_disposes(self) -> None:
        """OI-20261229-003：`hold_probe_without_main` 進了 `_TICK_DISPOSALS` ⇒ 釘住它每一條
        非 `return None`（門開著、照舊流程）的路徑都處置排程：回巡邏（重掛）或收場（拆排程）。"""
        src = (_REPO_ROOT / "tools" / "lib" / "sessionctl" / "no_main_window.py").read_text(
            encoding="utf-8")
        funcs = {n.name: n for n in ast.walk(ast.parse(src)) if isinstance(n, ast.FunctionDef)}
        wanted = {"hold_probe_without_main": {"_patrol_again", "retire"},
                  "_patrol_again": {"_arm_sentinel"}, "retire": {"_schtasks_remove"}}
        for name, disposals in wanted.items():
            fn = funcs[name]
            gate = {r.lineno for r in ast.walk(fn) if isinstance(r, ast.Return)
                    and isinstance(r.value, ast.Constant) and r.value.value is None}
            rets = [(ln, d) for ln, d in self._returns_with_dominators(fn) if ln not in gate]
            self.assertTrue(rets, f"{name} 一個 return 都掃不到 ⇒ 判準空轉")
            for lineno, dominators in rets:
                self.assertTrue(dominators & disposals,
                                f"{name} 第 {lineno} 行沒有處置排程（{sorted(dominators)}）")
    def test_the_settle_superseded_delegate_really_disposes(self) -> None:
        """sessionctl WP2：`settle_superseded`（`tools/lib/sessionctl/switch.py`）進了
        `_TICK_DISPOSALS` ⇒ 同 `settle_window` 判例，釘住它**自己**每一條 return 路徑真的先拆
        排程（planner 把 `_schtasks_remove` 當參數傳進去，函式內以 `remove_task` 呼叫）。
        否則過期 session 的兩處接線（哨兵、續航）只是好聽的名字，排程原封不動留著。"""
        src = (_REPO_ROOT / "tools" / "lib" / "sessionctl" / "switch.py").read_text(
            encoding="utf-8")
        fn = next(n for n in ast.walk(ast.parse(src))
                  if isinstance(n, ast.FunctionDef) and n.name == "settle_superseded")
        rets = self._returns_with_dominators(fn)
        self.assertTrue(rets, "settle_superseded 一個 return 都掃不到 ⇒ 判準空轉")
        for lineno, dominators in rets:
            self.assertIn("remove_task", dominators,
                          f"settle_superseded 第 {lineno} 行的 return 沒有先拆排程"
                          f"（支配集合={sorted(dominators)}）")

    def test_the_dominator_criterion_is_not_satisfied_by_a_sibling_branch(self) -> None:
        """🔴 注入自證：處置動作寫在**另一個分支**時必須紅（否則判準退化成「檔內出現過」）。"""
        src = ("def _sentinel_tick(args):\n"
               "    if a:\n"
               "        _schtasks_remove(x)\n"
               "        return 1\n"
               "    return 2\n")
        fn = ast.parse(src).body[0]
        rets = dict(self._returns_with_dominators(fn))
        good = next(d for ln, d in rets.items() if ln == 4)
        bad = next(d for ln, d in rets.items() if ln == 5)
        self.assertIn("_schtasks_remove", good)
        self.assertNotIn("_schtasks_remove", bad,
                         "兄弟分支的呼叫被算成支配者 ⇒ 判準沒有鑑別力")

    def test_a_return_inside_an_except_handler_is_not_invisible(self) -> None:
        """🔴 R84／SD-09 注入自證：`except:` 內不處置就 return ⇒ 必須抓得到。

        舊版 walk 以 `isinstance(sub, ast.stmt)` 決定要不要下探，而 `ast.ExceptHandler`
        不是 `stmt` ⇒ 這條 return 路徑**連分母都沒進**（不是判錯，是看不見）。
        """
        src = ("def _sentinel_tick(args):\n"
               "    try:\n"
               "        _schtasks_remove(x)\n"
               "        return 0\n"
               "    except OSError:\n"
               "        return 1\n")
        rets = dict(self._returns_with_dominators(ast.parse(src).body[0]))
        self.assertEqual(sorted(rets), [4, 6], f"except 內的 return 沒進分母：{rets}")
        self.assertIn("_schtasks_remove", rets[4])
        self.assertNotIn("_schtasks_remove", rets[6],
                         "handler 拿到了 try body 的呼叫當支配者 ⇒ 沒有鑑別力："
                         "body 可能在那一行之前就拋了，那次根本沒拆到排程")

    def test_the_other_containers_that_are_not_plain_statements(self) -> None:
        """同一個洞的其餘幾半：`match` 的 case、`async for`／`async with` 的 body。

        三者的共同形態都是「型別不在舊名單上 ⇒ 落進『直線陳述式』那一格」——return 被
        吞掉，而且體內的呼叫還會被記成後續 return 的支配者（往**放行**的方向錯）。
        """
        for label, src in (
            ("match", "def _sentinel_tick(a):\n"
                      "    match a:\n        case 1:\n            return 1\n"),
            ("async for", "async def _sentinel_tick(a):\n"
                          "    async for x in a:\n        return 2\n"),
            ("async with", "async def _sentinel_tick(a):\n"
                           "    async with a as x:\n        return 3\n"),
        ):
            with self.subTest(container=label):
                fn = ast.parse(src).body[0]
                self.assertTrue(self._returns_with_dominators(fn),
                                f"{label} 容器內的 return 對判準隱形")

    def test_this_module_never_reaches_the_real_scheduler(self) -> None:
        """🔴 R84／C3-P4c 的回歸鎖：兩條路都必須被關起來，而它們**結構上不相交**。
        本機實測證據原文＝Resume 證據檔 §L-3.24。
        兩條路：① 子行程走 `_isolated_env`（預設 `real_scheduler=False`）；
        ② 同行程走 `setUpModule` 設在**本行程**環境上的同一個旗標。
        """
        self.assertEqual(os.environ.get(guard.SENTINEL_OFF_ENV), "1",
                         "setUpModule 沒生效 ⇒ 同行程呼叫那一半又碰得到真排程器")
        self.assertEqual(_isolated_env(self.tmp).get(guard.SENTINEL_OFF_ENV), "1",
                         "_isolated_env 預設又放行真排程器 ⇒ 子行程那一半的洞回來了")
        self.assertIsNone(
            _isolated_env(self.tmp, real_scheduler=True).get(guard.SENTINEL_OFF_ENV),
            "具名開關失效 ⇒ 真的要驗武裝的測試沒有出口，逃生口會被改成預設關法")

    def test_session_start_arms_only_a_handover_window(self) -> None:
        """一般窗的 SessionStart 不得武裝（否則每支 5 秒探針都留一支排程）；只有交棒開出的
        互動窗（`AUTOSDD_HANDOFF_PKG` 在場且 entrypoint=cli）一開就武裝（REQ-CTL-62：否則新窗
        撞額度牆時舊哨兵已卸、新哨兵未掛，沒人續跑）。兩半一起釘。"""
        for pkg, entry, expected in (("", "cli", 0), ("p.json", "sdk-cli", 0),
                                     ("p.json", "cli", 1)):
            env = {"AUTOSDD_HANDOFF_PKG": pkg, "CLAUDE_CODE_ENTRYPOINT": entry,
                   guard.SENTINEL_OFF_ENV: ""}
            with unittest.mock.patch.dict(os.environ, env), \
                    unittest.mock.patch.object(guard, "_has_carrier", return_value=True), \
                    unittest.mock.patch.object(guard, "spawn_sentinel_gc", return_value=False), \
                    unittest.mock.patch.object(guard, "sentinel_lifecycle"), \
                    unittest.mock.patch("tempfile.gettempdir", return_value=str(self.tmp)), \
                    unittest.mock.patch.object(guard, "spawn_sentinel") as spawn:
                guard.arm_sentinel({"transcript_path": str(self.tmp / "sid.jsonl")})
            self.assertEqual(spawn.call_count, expected, (pkg, entry))


# 🔴 WMI `Win32_Process` 欄位的逐字語料：磁碟機字面值是被測資料本身，走 `platform-ok` 具名豁免。
# 史料搬至 CrossPlatform_R189_SessionGate_Family_Lock_Audit_Evidence.md〈九-F〉§57。
_WMI_REPO = r"D:\repo"  # platform-ok: WMI 語料
_WMI_PARENT = '"C:\\Users\\x\\python.exe" -m pytest tests/ -q'  # platform-ok: WMI 語料
_WMI_SCHTASKS = r'pythonw.exe "C:\T\autosdd_schtasks_ab\run.ps1"'  # platform-ok: WMI 語料
_WMI_CMD = ('C:\\WINDOWS\\system32\\cmd.exe'  # platform-ok: WMI 語料
            ' /c "pytest tests -k \\"AT_001\\" -q"')
_WMI_FOREIGN = (r'C:\WINDOWS\system32\cmd.exe'  # platform-ok: WMI 語料
                r' /c "D:\Other\run_backup.bat"')  # platform-ok: WMI 語料


class ConsoleSpawnAttributionTest(unittest.TestCase):
    """WHY 全文搬至 CrossPlatform_Guard_Line_History.md〈R115 round-label-ok
    cbg ConsoleSpawnAttributionTest WHY〉節。"""

    @staticmethod
    def _watch():
        sys.path.insert(0, str(_REPO_ROOT / "tools" / "probe"))
        import console_spawn_watch  # noqa: PLC0415 — probe 不在 import 面，隨用隨載
        return console_spawn_watch

    def test_a_process_with_no_command_line_is_not_guessed(self) -> None:
        """命令列與父命令列都空 ⇒ `unattributable`，不得倒向任何一邊。"""
        watch = self._watch()
        kind, why = watch.classify({"Name": "cmd.exe"}, _WMI_REPO)
        self.assertEqual(kind, "unattributable", why)

    def test_our_own_spawns_are_attributed_to_the_repo(self) -> None:
        watch = self._watch()
        for cmd in (r"powershell.exe -File D:\repo\tools\x.ps1",
                    _WMI_SCHTASKS,
                    r"bash.exe C:\T\tmpx\tools\git-hooks/pre-commit"):
            kind, why = watch.classify({"CommandLine": cmd}, _WMI_REPO)
            self.assertEqual(kind, "repo", why)

    def test_the_measured_shell_true_cmd_is_not_written_off_as_foreign(self) -> None:
        """🔴 回歸鎖：本輪實測抓到的那 3 筆 `cmd.exe`，逐字餵回判準。

        首版把它們判成「非本 repo」（命令列沒有 repo 路徑），而它們其實是 AutoClaude
        `shell=True` 的產物 ⇒ **低報我方命中**，報表會給出「本 repo 側乾淨」這個假結論。
        現在它們落在獨立的 `shell-hop` 格：不宣稱是我們的，也不宣稱不是。
        """
        watch = self._watch()
        kind, why = watch.classify({
            "Name": "cmd.exe", "CommandLine": _WMI_CMD,
            "ParentName": "python.exe", "ParentCommandLine": _WMI_PARENT,
        }, _WMI_REPO)
        self.assertEqual(kind, "shell-hop", why)
        self.assertIn("evaluator", why)
        # 🔴 那 3 筆裡最短命的一筆連自己的 `CommandLine` 都沒有（WMI 抓到時已經沒了）。
        # 判準若要求命令列裡出現 `/c`，最像黑框的那一個剛好會掉出這一格。
        kind2, why2 = watch.classify({
            "Name": "cmd.exe", "CommandLine": None, "ParentName": "python.exe",
            "ParentCommandLine": _WMI_PARENT,
        }, _WMI_REPO)
        self.assertEqual(kind2, "shell-hop", why2)

    def test_a_foreign_scheduled_task_is_not_claimed_as_ours(self) -> None:
        """🔴 反向控制組：不得為了交差把外人的黑框算到自己頭上（也不得反過來）。

        `run_backup.bat` 是本機**非本 repo** 的排程工作，掌舵者的黑框有一部分來自它。
        把它歸進 `repo` 會讓我們去修一個不存在的缺陷；歸進 `unattributable` 則會讓
        「有幾個是外人的」這個數字失真。
        """
        watch = self._watch()
        kind, why = watch.classify({"CommandLine": _WMI_FOREIGN}, _WMI_REPO)
        self.assertEqual(kind, "foreign", why)

    def test_the_probe_never_becomes_the_thing_it_measures(self) -> None:
        """量測器自己 spawn `powershell.exe` 時必須帶 no-window 旗標。

        少了這一條，它每量一次就自己彈一個框——量測器成為它要量的那個現象的來源，
        而報表會把那一筆算進命中數。這是本 repo「驗證載具本身要被驗證」的同一條紀律。
        """
        watch = self._watch()
        self.assertEqual(watch.NO_WINDOW, guard.NO_WINDOW)
        source = (_REPO_ROOT / "tools" / "probe" / "console_spawn_watch.py").read_text(
            encoding="utf-8")
        self.assertEqual(no_window_problems({"probe": source}), [])

    # ── DEF-200-417：黑框歸因量測器對「真正會被使用者看到的視窗」失明 ──────────
    # 立案全文見 `tools/probe/console_spawn_watch.py` CONSOLE_IMAGES 上方註解與
    # `classify()` docstring；本節只放回歸鎖。

    def test_console_images_includes_the_visible_win11_carriers(self) -> None:
        """🔴 真機實測（DEF-200-417）：Win11 上真正彈出來的是 `WindowsTerminal.exe`
        （class `CASCADIA_HOSTING_WINDOW_CLASS`）／`OpenConsole.exe`，不是傳統
        `conhost.exe`——`CONSOLE_IMAGES` 漏了它們就會對真正的黑框結構上失明。
        """
        watch = self._watch()
        self.assertIn("WindowsTerminal.exe", watch.CONSOLE_IMAGES)
        self.assertIn("OpenConsole.exe", watch.CONSOLE_IMAGES)

    def test_a_short_lived_parent_is_recovered_from_the_pid_index(self) -> None:
        """🔴 DEF-200-417 實例：`claude.exe → bash.exe -c "…pythonw.exe …"`（pid 9676）
        比 `Get-CimInstance` 查父行程的回呼還快，回呼查到時父行程已 `<gone>`——
        `ParentName`／`ParentCommandLine` 當場皆空。但 9676 自己的建立事件早先已經被
        記過一筆，`build_pid_index()` 查得到它的命令列 ⇒ 該歸『本 repo』，不得因為
        `ParentCommandLine` 空就倒向『無法歸因』（那是低報我方命中，同 shell-hop 那格
        的既有紀律）。
        """
        watch = self._watch()
        pid_index = watch.build_pid_index([
            {"ProcessId": 9676, "Name": "bash.exe",
             "CommandLine": _WMI_REPO + r"\.venv\Scripts\pythonw.exe statusline_context_feed.py"},
        ])
        kind, why = watch.classify(
            {"Name": "conhost.exe", "ParentProcessId": 9676, "ParentName": "<gone>"},
            _WMI_REPO, pid_index)
        self.assertEqual(kind, "repo", why)

    def test_a_short_lived_parent_absent_from_the_index_is_unattributable(self) -> None:
        """🔴 反向控制組：查表落空**不得**倒向 `foreign`——`foreign` 必須有正面證據
        （父命令列非空且不含任何 `_REPO_MARKERS`）。把這一格判準改回舊邏輯（haystack
        空字串直接往下走比對，比對不中就落在最後的 `foreign` return）就會在這裡紅：
        舊邏輯下空 haystack 不含任何 marker ⇒ 判成 foreign，而這一筆其實什麼證據都
        沒有。同時驗 `pid_index=None`（既有呼叫端逐字不變）與空表兩種情況。
        """
        watch = self._watch()
        kind, why = watch.classify(
            {"Name": "conhost.exe", "ParentProcessId": 9999, "ParentName": "<gone>"},
            _WMI_REPO, watch.build_pid_index([]))
        self.assertEqual(kind, "unattributable", why)
        kind2, why2 = watch.classify(
            {"Name": "conhost.exe", "ParentProcessId": 9999, "ParentName": "<gone>"}, _WMI_REPO)
        self.assertEqual(kind2, "unattributable", why2)

    def test_a_nonempty_unmarked_parent_command_line_is_still_foreign(self) -> None:
        """正面控制組：父命令列**真的有內容**、也真的不含任何 repo 標記時，仍然要落在
        `foreign`（`pid_index` 存在與否不改變這條既有路徑——haystack 本來就非空）。
        """
        watch = self._watch()
        kind, why = watch.classify({"ParentCommandLine": _WMI_FOREIGN}, _WMI_REPO,
                                   watch.build_pid_index([]))
        self.assertEqual(kind, "foreign", why)


class FlashWatchReportTest(unittest.TestCase):
    """`tools/probe/flash_watch.py` 的 `report()`（DEF-200-417）：純函式、不碰 ctypes，
    合成 jsonl 餵回去驗統計輸出——任何平台都能跑，不需要真的裝 `SetWinEventHook`。
    """

    @staticmethod
    def _flash():
        sys.path.insert(0, str(_REPO_ROOT / "tools" / "probe"))
        import flash_watch  # noqa: PLC0415 — probe 不在 import 面，隨用隨載
        return flash_watch

    def test_report_counts_only_visible_console_carrier_windows(self) -> None:
        """可見 ＋ class 在白名單內的那一筆才算命中；不可見或不在白名單的 class
        （工作列、一般應用程式視窗）不得混進命中數或命中列印。
        """
        flash = self._flash()
        with tempfile.TemporaryDirectory() as td:
            jsonl = Path(td) / "flash.jsonl"
            rows = (
                {"class": "CASCADIA_HOSTING_WINDOW_CLASS", "visible": True, "pid": 1,
                 "exe": "WindowsTerminal.exe", "ppid": 0, "pexe": "?",
                 "at": "2026-09-28T00:00:00", "event": "SHOW"},
                {"class": "Shell_TrayWnd", "visible": True, "pid": 2,
                 "exe": "explorer.exe", "ppid": 0, "pexe": "?",
                 "at": "2026-09-28T00:00:01", "event": "SHOW"},
                {"class": "ConsoleWindowClass", "visible": False, "pid": 3,
                 "exe": "conhost.exe", "ppid": 0, "pexe": "?",
                 "at": "2026-09-28T00:00:02", "event": "CREATE"},
            )
            jsonl.write_text("\n".join(json.dumps(r) for r in rows) + "\n", encoding="utf-8")
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                rc = flash.report(jsonl)
        self.assertEqual(rc, 0)
        out = buf.getvalue()
        self.assertIn("總視窗事件 3 筆", out)
        self.assertIn("可見 console 承載者視窗事件 1 筆", out)
        self.assertIn("WindowsTerminal.exe", out)
        self.assertNotIn("explorer.exe", out,
                          "不可見/非白名單 class 的視窗不得混進可見承載者命中列")

    def test_report_on_a_missing_file_says_not_measured_not_zero(self) -> None:
        """量不到與量到零不是同一件事（本 repo 反覆寫過的紀律）：檔案不存在時必須
        說清楚，不能安靜印出「0 筆」。
        """
        flash = self._flash()
        with tempfile.TemporaryDirectory() as td:
            missing = Path(td) / "does_not_exist_DEF_200_417.jsonl"
            buf = io.StringIO()
            with contextlib.redirect_stderr(buf):
                rc = flash.report(missing)
        self.assertEqual(rc, 1)
        self.assertIn("沒有量到 ≠ 沒有發生", buf.getvalue())

    def test_main_is_a_noop_success_on_non_windows(self) -> None:
        """🔴 非 Windows 上沒有 `SetWinEventHook`；`main()` 必須印一句話並回 0（沒有
        東西好量不是失敗），不得嘗試呼叫 Windows 專屬的 `watch()`（那會直接炸掉，
        因為非 Windows 上 `ctypes.WinDLL` 這個屬性根本不存在）。
        """
        flash = self._flash()
        buf = io.StringIO()
        with unittest.mock.patch("sys.platform", "linux"), contextlib.redirect_stderr(buf):
            rc = flash.main(["--seconds", "1"])
        self.assertEqual(rc, 0)
        self.assertIn("只在 Windows 成立", buf.getvalue())


class SentinelReapVerdictTest(unittest.TestCase):
    """GC 的判準。🔴 被守的第一性質是**不許誤收**：誤收一支活著的哨兵＝那個 session 的
    續航被靜默弄丟，而「弄丟了」在螢幕上與「一切正常」完全同形。"""

    def test_a_protected_session_is_never_reaped(self) -> None:
        """最保守的那一條擋在最前面——即使逐字稿不見了也不收。"""
        reap, why = sentinel_lifecycle.reap_verdict(
            transcript_exists=False, idle_seconds=None, state=None, protected=True)
        self.assertFalse(reap)
        self.assertIn("protected", why)

    def test_an_active_session_is_never_reaped(self) -> None:
        """逐字稿還在寫（閒置未達門檻）⇒ 不收。這是當前 session 的保護傘。"""
        reap, _ = sentinel_lifecycle.reap_verdict(
            transcript_exists=True, idle_seconds=60.0, state="sentinel", protected=False)
        self.assertFalse(reap)

    def test_a_session_waiting_for_quota_is_never_reaped(self) -> None:
        """🔴 最貴的誤收：等額度那段期間逐字稿本來就不會更新（額度視窗 5 小時）。

        只看閒置就會把「正在等」誤判成「已結束」，而那正好是哨兵唯一有價值的時刻。
        """
        reap, why = sentinel_lifecycle.reap_verdict(
            transcript_exists=True, idle_seconds=99 * 3600.0, state="waiting",
            protected=False)
        self.assertFalse(reap, why)

    def test_an_unknown_state_is_never_reaped(self) -> None:
        """未列舉的狀態一律不收（未知 ⇒ 不動）。少了它，可收清單會退化成
        「不是 waiting 就收」，而日後長出新的等待型狀態時會被靜默收掉。"""
        reap, why = sentinel_lifecycle.reap_verdict(
            transcript_exists=True, idle_seconds=99 * 3600.0, state="brand-new-state",
            protected=False)
        self.assertFalse(reap, why)

    def test_a_finished_session_is_reaped(self) -> None:
        """反向控制組：閒置夠久 ＋ 狀態在可收清單內 ⇒ 收。否則這支工具沒有用途。

        `armed` 一定要在裡面：**每一支巡邏中的哨兵狀態都是 `armed`**，只認終態的版本
        對真正要收的東西一支都收不到，而它的外觀是「很保守、很安全」（史料＝R89 收尾
        證據檔）。
        """
        for state in ("disarmed", "abandoned", "armed", "sentinel", None):
            reap, _ = sentinel_lifecycle.reap_verdict(
                transcript_exists=True, idle_seconds=10 * 3600.0, state=state,
                protected=False)
            self.assertTrue(reap, f"state={state} 竟然不收")

    def test_a_vanished_transcript_is_reaped(self) -> None:
        reap, _ = sentinel_lifecycle.reap_verdict(
            transcript_exists=False, idle_seconds=None, state=None, protected=False)
        self.assertTrue(reap)

    def test_an_unlocatable_transcript_dir_reaps_nothing(self) -> None:
        """🔴 dry-run 當場抓到的自產缺陷，釘成回歸鎖（實跑數字＝R89 收尾證據檔）。

        把「逐字稿目錄定位不到」與「這個 session 的檔真的被刪了」擠進同一個 `False`
        ⇒ 連當下正在跑的那一支都會被判為可收。同一條紀律（量不到 ≠ 量到零）本 repo
        寫了很多輪，而它在最貴的地方仍然被犯了一次——所以它需要的是鎖，不是提醒。
        """
        reap, why = sentinel_lifecycle.reap_verdict(
            transcript_exists=None, idle_seconds=None, state=None, protected=False)
        self.assertFalse(reap, why)
        self.assertIn("量不到", why)

    def test_gc_never_collapses_unknown_into_missing(self) -> None:
        """成因面：`gc()` 在目錄定位不到時必須傳 `None` 而不是 `False`。

        判準看的是**行為**（注入一個定位不到的環境，跑真的 `gc()`），不是原始碼字面：
        字面判準會被一個等價改寫繞過，而這一格的失效方向是「把活著的哨兵拆掉」。
        """
        with unittest.mock.patch.object(sentinel_lifecycle, "_transcript_dir",
                                        return_value=None), \
             unittest.mock.patch.object(sentinel_lifecycle, "sentinel_task_names",
                                        return_value=["AutoSDD_Sentinel_whoever"]):
            rows = sentinel_lifecycle.gc()
        self.assertEqual([r["reap"] for r in rows], [False], rows)

    def test_gc_defaults_to_dry_run(self) -> None:
        """預設不動任何東西：這支工具的失手不可逆，而它的價值 dry-run 就兌現了。"""
        source = (_REPO_ROOT / "tools" / "lib" / "sentinel_lifecycle.py").read_text(
            encoding="utf-8")
        tree = ast.parse(source)
        func = next(n for n in ast.walk(tree)
                    if isinstance(n, ast.FunctionDef) and n.name == "gc")
        default = dict(zip([a.arg for a in func.args.kwonlyargs],
                           func.args.kw_defaults))["apply"]
        self.assertIs(default.value, False)

    def _apply_once(self, sid: str):  # noqa: ANN202
        """跑一次真的 `gc(apply=True)`，但**不碰排程器**（`_remove_task` 換替身）。

        任務書記的逐字稿絕對路徑真的不存在（狀態終態）＝可收那一條路（ARCH-01：證據取自哨兵自己
        的任務書，不取呼叫者的專案目錄）；殘骸也真的落在磁碟上，所以掃殘骸與寫痕跡的先後順序
        是被真的走過一次的，不是靠讀原始碼推論的。
        """
        tmp = _tmpdir(self, "gc-trace-")
        plan = tmp / f"autosdd_resume_plan_{sid}.md"
        relay = planner.render_relay({"state": "disarmed", "transcript": str(tmp / "gone.jsonl")})
        plan.write_text(relay, encoding="utf-8", newline="\n")
        trace = planner.endurance_log_path(plan)
        self.addCleanup(lambda: trace.unlink(missing_ok=True))
        with unittest.mock.patch.object(
                sentinel_lifecycle, "sentinel_task_names",
                return_value=[sentinel_lifecycle.TASK_PREFIX + sid]), \
             unittest.mock.patch.object(
                sentinel_lifecycle, "_transcript_dir",
                return_value=_tmpdir(self, "gc-tx-")), \
             unittest.mock.patch.object(sentinel_lifecycle, "_remove_task",
                                        return_value=0):
            return sentinel_lifecycle.gc(apply=True, tmp_dir=str(tmp))[0], trace

    def test_reaping_a_sentinel_leaves_an_audit_trace(self) -> None:
        """🔴 回收**不得靜默**——少了這行痕跡，`--apply` 後的磁碟狀態與「哨兵自己靜默
        消失」完全同形（實機觀測原文＝R89 收尾證據檔）。斷言逐項對應歸因問題：
        誰（task／session_id）、為什麼（why）、排程拆了嗎（unregister_rc）、
        殘骸掃了幾件（swept）、何時（at）。sid 帶行程 pid（F-QA-02，見 R86 §F）。
        """
        sid = f"r83-gc-trace-{os.getpid()}"
        row, trace = self._apply_once(sid)
        self.assertTrue(row["reap"], row)
        self.assertEqual(row["trace"], str(trace), "回收沒有回報痕跡落在哪裡")
        self.assertTrue(trace.is_file(), f"痕跡檔根本沒生出來：{trace}")
        record = json.loads(trace.read_text(encoding="utf-8").splitlines()[-1])
        self.assertEqual(record["event"], "gc_reaped")
        self.assertEqual(record["session_id"], sid)
        self.assertEqual(record["task"], sentinel_lifecycle.TASK_PREFIX + sid)
        self.assertEqual(record["unregister_rc"], 0)
        for key in ("why", "swept", "at"):
            self.assertIn(key, record, record)

    def test_a_trace_that_never_landed_is_not_reported_as_landed(self) -> None:
        """🔴 上一條的**牙**：判準是「那個檔變大了」，不是「寫入沒有拋例外」。

        注入的是真實形態而不是合成例外：`planner.append_log` 對寫不進去是**刻意吞掉**的，
        所以「靜默沒寫成」是這條路上真的會發生的事。少了這條斷言，`_record_reap` 可以
        無條件回傳路徑字串而全綠＝「回報說留了痕跡，磁碟上沒有」，比完全不留痕跡更難看見。
        """
        with unittest.mock.patch.object(planner, "append_log",
                                        lambda *a, **k: None):
            row, trace = self._apply_once(f"r83-gc-trace-mute-{os.getpid()}")
        self.assertTrue(row["reap"], row)
        self.assertEqual(row["trace"], "", "痕跡沒寫成，卻回報成寫好了")
        self.assertFalse(trace.is_file(), f"對照組本身壞了：{trace} 竟然存在")

    def test_the_hook_arms_and_the_gc_reads_plans_in_the_same_directory(self) -> None:
        """DEF-200-465：武裝端寫任務書的目錄＝GC 預設掃的目錄；任一邊改家另一邊沒跟，GC 會靜默變成
        永遠量不到（保守側＝不收，外觀與「沒有殘骸」相同）。看行為：兩邊各自算出的路徑對帳。"""
        tmp, seen = _tmpdir(self, "plan-home-"), []
        fake = unittest.mock.Mock(
            maybe_arm=lambda transcript, sid, spawn, plan_path: seen.append(plan_path))
        home = {endurance_env.PLAN_DIR_ENV: str(tmp)}
        (tmp / "sys").mkdir()  # 系統暫存與 plan_dir() 分開：gc() 預設若退回只讀 TEMP 就量不到
        with unittest.mock.patch.object(tempfile, "tempdir", str(tmp / "sys")), \
                unittest.mock.patch.object(guard, "_has_carrier", return_value=True), \
                unittest.mock.patch.object(guard, "sentinel_lifecycle", fake), \
                unittest.mock.patch.dict(os.environ, {guard.SENTINEL_OFF_ENV: "", **home}):
            guard.arm_when_earned(tmp / "sid-465.jsonl")
        plan = tmp / "autosdd_resume_plan_sid-465.md"
        relay = planner.render_relay({"state": "disarmed", "transcript": str(tmp / "gone.jsonl")})
        plan.write_text(relay, encoding="utf-8", newline="\n")
        with unittest.mock.patch.object(tempfile, "tempdir", str(tmp / "sys")), \
                unittest.mock.patch.dict(os.environ, home), \
                unittest.mock.patch.object(
                    sentinel_lifecycle, "sentinel_task_names",
                    return_value=[sentinel_lifecycle.TASK_PREFIX + "sid-465"]), \
                unittest.mock.patch.object(sentinel_lifecycle, "_transcript_dir",
                                           return_value=_tmpdir(self, "tx-")):
            row = sentinel_lifecycle.gc()[0]  # 預設讀 plan_dir()（TEMP 在 tmp/sys，兩處不同目錄）
        self.assertEqual(Path(seen[0]), plan, "武裝端寫的任務書路徑不是 GC 預設會讀的那個")
        self.assertTrue(row["reap"], f"GC 讀不到武裝端寫的任務書 ⇒ 量不到：{row}")

    def test_the_hook_and_the_cli_arm_the_plan_in_the_same_directory(self) -> None:
        """DEF-200-566：hook 自動武裝的任務書路徑與 planner CLI 預設落點必須是同一個檔。"""
        tmp, hook_seen, cli_seen = _tmpdir(self, "plan-one-home-"), [], []
        live = _write_jsonl(tmp / "sid-566.jsonl", [1000])
        fake = unittest.mock.Mock(maybe_arm=lambda transcript, sid, spawn, plan_path:
                                  hook_seen.append(plan_path))
        env = {guard.SENTINEL_OFF_ENV: "", endurance_env.PLAN_DIR_ENV: str(tmp / "plans")}
        (tmp / "sys").mkdir()  # 系統暫存與 plan_dir() 分成兩個目錄，退回 gettempdir() 的站點才現形
        with unittest.mock.patch.dict(os.environ, env), \
                unittest.mock.patch.object(tempfile, "tempdir", str(tmp / "sys")), \
                unittest.mock.patch.object(guard, "_has_carrier", return_value=True), \
                unittest.mock.patch.object(guard, "sentinel_lifecycle", fake), \
                unittest.mock.patch.object(planner, "_arm_sentinel",
                                           lambda a, t, plan: cli_seen.append(plan) or 0), \
                contextlib.redirect_stdout(io.StringIO()):
            guard.arm_when_earned(live)
            with unittest.mock.patch.object(guard.subprocess, "run") as run:
                guard.write_resume_plan(live)  # hook 的另一個落點（:750）
            self.assertEqual(planner.main(["--transcript", str(live), "--arm-sentinel"]), 0)
        argv = run.call_args.args[0]
        self.assertEqual((Path(hook_seen[0]), len(cli_seen)), (cli_seen[0], 1))
        self.assertEqual({cli_seen[0].parent, Path(hook_seen[0]).parent,
                          Path(argv[argv.index("--out") + 1]).parent}, {tmp / "plans"},
                         "任務書沒落在 plan_dir() 之下（三個入口：hook 武裝、hook 骨架、CLI）")


# ═══════════════════════════════════════════════════════════════════════════
# R82／C2：`.env` 裡設的逃生口必須真的算數（病的複審鏡實測原文＝Resume 證據檔 §L-3.25）
# ═══════════════════════════════════════════════════════════════════════════
# 史料搬至 CrossPlatform_R189_SessionGate_Family_Lock_Audit_Evidence.md〈九-F〉§58。
class EnvFileReachesEveryEscapeHatchTest(unittest.TestCase):
    # 手寫清單；真正守「逃生口都在 `ENV_SPEC`」的是 `EveryHookEscapeHatchIsDeclaredTest`。
    # 沿革（R91／R97）已搬至 CrossPlatform_R127_Guard_Prose_Migration.md。 round-label-ok
    _FLAGS = ("AUTOSDD_QUOTA_GUARD_OFF", "AUTOSDD_SENTINEL_OFF",
              "AUTOSDD_CONTEXT_GUARD_OFF", "AUTOSDD_CONTEXT_SIGNAL_OFF",
              "AUTOSDD_RESUME_OFF")

    def setUp(self) -> None:
        # 🔴 開發機的 shell 真的會帶著這些鍵（落地當回合實測：`AUTOSDD_SENTINEL_OFF=1`
        # 就在環境裡）。不刷掉的話本組會拿「環境剛好有沒有設」當判準 ⇒ 在別人的機器上
        # 紅、在自己的機器上綠，而兩者都不是它要測的東西。
        patcher = unittest.mock.patch.dict(os.environ, {}, clear=False)
        patcher.start()
        self.addCleanup(patcher.stop)
        for spec in quota_policy.ENV_SPEC:
            os.environ.pop(spec.name, None)

    def _tmpdir(self) -> Path:
        """🔴 R84／SA84-06：夾具**自己收自己的垃圾**（測試不得在開發者機器上留下真實
        副作用）。量測數字原文＝Resume 證據檔 §L-3.26。
        """
        root = _tmpdir(self, "autosdd_dotenv_")
        return root

    def _dotenv(self, body: str) -> Path:
        root = self._tmpdir()
        (root / ".env").write_text(body, encoding="utf-8", newline="\n")
        return root

    def test_every_escape_hatch_in_the_example_reaches_the_process_env(self) -> None:
        """把 `.env.example` **原封不動**複製成 `.env`、只把三個開關填 1 ⇒ 三個都要生效。"""
        text = quota_policy.render_env_example()  # 逐字複製，不做任何清理
        for flag in self._FLAGS:
            text = text.replace(f"{flag}=", f"{flag}=1")
        root = self._dotenv(text)
        env: dict[str, str] = {}
        filled = qg.apply_env_defaults(env, root=root)
        for flag in self._FLAGS:
            with self.subTest(flag=flag):
                self.assertIn(flag, filled)
                self.assertEqual(env[flag], "1")

    def test_a_real_environment_variable_still_wins(self) -> None:
        """優先序 env > 檔案：已在行程 env 裡的鍵**不得**被檔案蓋掉。"""
        root = self._dotenv("AUTOSDD_QUOTA_HALT_PCT=60\n")
        env = {"AUTOSDD_QUOTA_HALT_PCT": "99"}
        self.assertEqual(qg.apply_env_defaults(env, root=root), [])
        self.assertEqual(env["AUTOSDD_QUOTA_HALT_PCT"], "99")

    def test_only_our_own_keys_are_filled(self) -> None:
        """🔴 `.env` 也是本 repo 放機密的地方（api_key／DSN）。白名單＝`ENV_SPEC`。

        整份灌進 `os.environ` 會讓機密隨 `Popen` 繼承到子行程——那是完全不同的授權面。
        """
        root = self._dotenv("MINIMAX_API_KEY=sk-secret\nAUTOSDD_SENTINEL_OFF=1\n")
        env: dict[str, str] = {}
        self.assertEqual(qg.apply_env_defaults(env, root=root), ["AUTOSDD_SENTINEL_OFF"])
        self.assertNotIn("MINIMAX_API_KEY", env)

    def test_red_without_the_prefill_the_hatch_is_invisible(self) -> None:
        """合成注入（缺陷本體）：不做前置填充時，`.env` 裡的開關對 `os.environ` 零影響。"""
        root = self._dotenv("AUTOSDD_QUOTA_GUARD_OFF=1\n")
        env: dict[str, str] = {}
        self.assertIsNone(env.get("AUTOSDD_QUOTA_GUARD_OFF"))
        qg.apply_env_defaults(env, root=root)     # ← 有它才看得到
        self.assertEqual(env.get("AUTOSDD_QUOTA_GUARD_OFF"), "1")

    def test_a_missing_env_file_is_not_a_fault(self) -> None:
        """額度守衛不得因為缺一個選配檔就變成故障源。"""
        self.assertEqual(qg.apply_env_defaults({}, root=self._tmpdir()), [])

    def test_the_quota_gate_itself_reads_the_hatch_through_the_merged_view(self) -> None:
        """端到端半：`quota_gate()` 對扇出型工具的放行必須真的吃 `.env` 的那個開關。"""
        root = self._dotenv("AUTOSDD_QUOTA_GUARD_OFF=1   # 我自己關掉\n")
        payload = {"tool_name": "Agent", "hook_event_name": "PreToolUse"}
        real = qg.policy_env   # 🔴 先抓住真的那一支，否則 patch 進去的 lambda 會自我遞迴
        with unittest.mock.patch.object(qg, "policy_env",
                                        lambda *_a, **_k: real(root)):
            with unittest.mock.patch.dict(os.environ, {}, clear=False):
                os.environ.pop("AUTOSDD_QUOTA_GUARD_OFF", None)
                rc = qg.quota_gate(payload, blocking=("Agent",),
                                   latch_read=lambda _p: set(),
                                   latch_write=lambda _p, _k: None,
                                   plan_writer=lambda _t: "", waker=lambda _t, _p: {})
        self.assertEqual(rc, 0)

    def test_the_hook_main_really_calls_the_prefill(self) -> None:
        """🔴 接線鎖（「機制蓋好沒接電」是本 repo 反覆記載的形態）。

        判準讀 AST 而不是字串比對：`main()` 裡必須真的有 `apply_env_defaults` 這個呼叫，
        而且必須在 `arm_sentinel` 之前——`arm_sentinel` 是本輪唯一改不到的讀取點，
        它靠的就是「前面已經填好了」。
        """
        tree = ast.parse(_HOOK.read_text(encoding="utf-8"))
        main = next(n for n in ast.walk(tree)
                    if isinstance(n, ast.FunctionDef) and n.name == "main")
        calls = [(getattr(n.func, "attr", getattr(n.func, "id", "")), n.lineno)
                 for n in ast.walk(main) if isinstance(n, ast.Call)]
        prefill = [ln for name, ln in calls if name == "apply_env_defaults"]
        armed = [ln for name, ln in calls if name == "arm_sentinel"]
        self.assertEqual(len(prefill), 1, "main() 沒有（或重複）呼叫 apply_env_defaults")
        self.assertTrue(armed, "main() 找不到 arm_sentinel 呼叫 ⇒ 這條鎖的錨已經漂掉")
        self.assertLess(prefill[0], min(armed),
                        "前置填充必須在 arm_sentinel 之前，否則那個讀取點仍然看不到 .env")


# ═══════════════════════════════════════════════════════════════════════════
# R97：`AUTOSDD_RESUME_OFF` 併入 `.env` 逃生口白名單（planner main() 同樣前置填充） round-label-ok
# ═══════════════════════════════════════════════════════════════════════════
class PlannerMainAlsoPrefillsFromDotEnvTest(unittest.TestCase):
    """🔴 接線鎖（同型 `test_the_hook_main_really_calls_the_prefill`）：`--allow-resume`
    的預設在 `build_parser()` 裡對 `RESUME_OFF_ENV` 求值，必須在那之前把 `.env` 填進
    `os.environ`，否則直接手動跑 `session_resume_planner.py`（不經過 hook 的
    `spawn_sentinel()`）時，`.env` 裡設的 `AUTOSDD_RESUME_OFF=1` 對它零影響。
    """

    def test_planner_main_calls_the_prefill_before_the_parser(self) -> None:
        tree = ast.parse(_PLANNER.read_text(encoding="utf-8"))
        main = next(n for n in ast.walk(tree)
                    if isinstance(n, ast.FunctionDef) and n.name == "main")
        calls = [(getattr(n.func, "attr", getattr(n.func, "id", "")), n.lineno)
                 for n in ast.walk(main) if isinstance(n, ast.Call)]
        prefill = [ln for name, ln in calls if name == "apply_env_defaults"]
        parsed = [ln for name, ln in calls if name == "build_parser"]
        self.assertEqual(len(prefill), 1,
                         "planner main() 沒有（或重複）呼叫 apply_env_defaults")
        self.assertTrue(parsed, "main() 找不到 build_parser 呼叫 ⇒ 這條鎖的錨已經漂掉")
        self.assertLess(prefill[0], min(parsed),
                        "前置填充必須在 build_parser 之前——`--allow-resume` 的預設在"
                        "那一刻就對 RESUME_OFF_ENV 求值，晚了就看不到 .env")

    def test_the_env_var_reaches_the_allow_resume_default_via_prefill(self) -> None:
        """單元層級：直接驗證 `apply_env_defaults` 填完之後，`RESUME_OFF_ENV` 的讀取點
        （`build_parser()` 的 `--allow-resume` 預設）真的看得到它。
        """
        root = _tmpdir(self, "resume-off-unit-")
        (root / ".env").write_text("AUTOSDD_RESUME_OFF=1\n", encoding="utf-8", newline="\n")
        env: dict[str, str] = {}
        filled = qg.apply_env_defaults(env, root=root)
        self.assertIn("AUTOSDD_RESUME_OFF", filled)
        with unittest.mock.patch.dict(os.environ, env, clear=False):
            args = planner.build_parser().parse_args([])
        self.assertFalse(args.allow_resume,
                         "apply_env_defaults 填完 .env 之後，--allow-resume 的預設沒有翻轉")


class QuotaGateIsWiredToTheBurnPathTest(unittest.TestCase):
    """WHY 全文搬至 CrossPlatform_Guard_Line_History.md〈R115 round-label-ok
    cbg QuotaGateIsWiredToTheBurnPathTest WHY〉節。"""

    def setUp(self) -> None:
        self.tmp = _tmpdir(self, "wired-burn-")
        # 18% context：遠低於 WARN_RATIO ⇒ context 那把尺全程靜默，rc 只可能來自額度軸。
        self.transcript = _write_jsonl(self.tmp / "s.jsonl", [36_000])
        for name, value in (("quota_cache_path", lambda: self.tmp / quota_meter.CACHE_NAME),
                            ("fanout_ledger_path", lambda: self.tmp / "l.jsonl"),
                            ("quota_latch_path", lambda: self.tmp / "latch.json"),
                            *_TRACE_ISOLATION(self)):
            old = getattr(qg, name)
            setattr(qg, name, value)
            self.addCleanup(setattr, qg, name, old)
        self.addCleanup(self._drain_model_msgs)  # in-process 的 halt 提醒排進送模型緩衝，不得外洩

    @staticmethod
    def _drain_model_msgs() -> None:
        with contextlib.redirect_stdout(io.StringIO()):
            qg.flush_to_model()

    def _post(self, tool: str) -> dict:
        return {"hook_event_name": "PostToolUse", "tool_name": tool,
                "transcript_path": str(self.transcript)}

    def _pre(self, tool: str = "Agent", transcript: Path | None = None, **extra: object) -> dict:
        """PreToolUse payload。DEF-200-435 起 halt 帶只有這一條路會 rc=2（PostToolUse 是提醒）。"""
        return {"hook_event_name": "PreToolUse", "tool_name": tool,
                "transcript_path": str(transcript or self.transcript), **extra}

    def test_the_post_tool_use_matcher_covers_the_burn_path(self) -> None:
        matchers = [m for m, argv in _hook_invocations("PostToolUse")
                    if ".claude/hooks/context_budget_guard.py" in argv]
        self.assertTrue(matchers, "PostToolUse 上沒有本守衛 ⇒ 燒額度那條路零觀測者")
        for matcher in matchers:
            for tool in ("Read", "Bash"):
                self.assertIn(tool, matcher.split("|"),
                              f"matcher 被改窄、少了 {tool}：{matcher}")

    def test_the_quota_call_is_no_longer_gated_on_the_fanout_edge(self) -> None:
        """AST：呼叫點不得再被 `blocking` 罩住（那是紅端），且必須把 `event` 傳下去。"""
        main = next(n for n in ast.walk(ast.parse(_HOOK.read_text(encoding="utf-8")))
                    if isinstance(n, ast.FunctionDef) and n.name == "main")
        holders = [n for n in ast.walk(main) if isinstance(n, ast.If) and any(
            isinstance(c, ast.Call) and getattr(c.func, "attr", "") == "quota_gate"
            for c in ast.walk(n.test))]
        self.assertEqual(len(holders), 1, "額度判定入口不是恰好一個 ⇒ 這條鎖的錨漂掉了")
        self.assertNotIn("blocking", {n.id for n in ast.walk(holders[0].test)
                                      if isinstance(n, ast.Name)},
                         "呼叫點又被 `blocking` 罩住 ⇒ 額度回到只在扇出邊緣被問一次")
        call = next(c for c in ast.walk(holders[0].test) if isinstance(c, ast.Call)
                    and getattr(c.func, "attr", "") == "quota_gate")
        self.assertIn("event", [kw.arg for kw in call.keywords],
                      "沒把事件名傳下去 ⇒ 射程與 D3 的事件名兩者同時失效")

    def test_the_model_scoped_axis_only_brakes_when_the_transcript_names_it(self) -> None:
        """DEF-200-202：`weekly_scoped`（Fable）軸此前 `active_model` 缺席 ⇒ 恆被排除在
        cap 聚合外，即使它自己已經爬到 halt 水位也零煞車力。逐字稿真的用 `claude-fable-5`
        時，`main()` 現在會把正規化後的家族字接進 `quota_gate()`，讓這軸真的能 halt；
        逐字稿用別的模型時，它依舊被正確排除（R98 的「不節流沒在用的模型」不能被本輪誤傷）。
        """
        wide = (("session", 5.0, 3600.0),)  # 寬鬆軸：不命中時應該是它決定 cap，不是 halt
        cache = _quota_cache(self.tmp, None, extra=(*wide, ("weekly_scoped", 99.0, 60.0)),
                             scope_models={"weekly_scoped": "Fable"})
        cache.replace(qg.quota_cache_path())
        sink = open(os.devnull, "w", encoding="utf-8")
        self.addCleanup(sink.close)
        old_err, sys.stderr = sys.stderr, sink
        self.addCleanup(setattr, sys, "stderr", old_err)
        for name, value in (("write_resume_plan", lambda t: str(self.tmp / "p.md")),
                            ("arm_when_earned", lambda t: None),
                            ("arm_quota_wakeup", lambda t, p: {"armed": True})):
            old = getattr(guard, name)
            setattr(guard, name, value)
            self.addCleanup(setattr, guard, name, old)
        # 對照組：`active_model` 缺席（紅端本身）——weekly_scoped 撞 halt 也不擋。
        # 觀測面是 PreToolUse×Agent：DEF-200-435 之後 PostToolUse 的 halt 只是 rc=0 的提醒。
        self.assertEqual(_gate(self._pre()), 0,
                         "紅端前提不成立：不帶 active_model 時本該零煞車力")
        other_ts = _write_jsonl(self.tmp / "other.jsonl", [36_000], model="claude-sonnet-5")
        old_read = guard.read_payload
        guard.read_payload = lambda: self._pre(transcript=other_ts)
        self.addCleanup(setattr, guard, "read_payload", old_read)
        self.assertEqual(guard.main(), 0,
                         "模型不同時 Fable 軸仍被誤煞車 ⇒ R98 的既有排除被本輪弄壞了")
        fable_ts = _write_jsonl(self.tmp / "fable.jsonl", [36_000], model="claude-fable-5")
        guard.read_payload = lambda: self._pre(transcript=fable_ts)
        self.assertEqual(guard.main(), 2,
                         "逐字稿真的用 Fable、該軸也真的撞 halt，卻沒被擋 ⇒ 接線沒生效")

    def test_a_fresh_window_takes_its_model_from_the_feed_so_the_scoped_axis_brakes(self) -> None:
        """DEF-200-433：新視窗首輪逐字稿（零 assistant 記錄）＋ feed 說 Fable、Fable 軸已撞 halt
        ⇒ 必擋（此前只讀逐字稿 ⇒ `active_model` None ⇒ 放行）。對照組：feed 說 sonnet ⇒ 不擋。"""
        _quota_cache(self.tmp, None, extra=(("session", 5.0, 3600.0),
                                            ("weekly_scoped", 99.0, 60.0)),
                     scope_models={"weekly_scoped": "Fable"})  # 落在 setUp 已改道的快取路徑
        feed_env = unittest.mock.patch.dict(
            os.environ, {guard.CONTEXT_FEED_DIR_ENV: str(self.tmp)}, clear=False)
        feed_env.start()
        self.addCleanup(feed_env.stop)
        sink = open(os.devnull, "w", encoding="utf-8")
        self.addCleanup(sink.close)
        old_err, sys.stderr = sys.stderr, sink
        self.addCleanup(setattr, sys, "stderr", old_err)
        for name, value in (("write_resume_plan", lambda t: str(self.tmp / "p.md")),
                            ("arm_when_earned", lambda t: None),
                            ("arm_quota_wakeup", lambda t, p: {"armed": True})):
            old = getattr(guard, name)
            setattr(guard, name, value)
            self.addCleanup(setattr, guard, name, old)
        fresh = _write_jsonl(self.tmp / "sid-fresh.jsonl", [])
        self.addCleanup(setattr, guard, "read_payload", guard.read_payload)
        guard.read_payload = lambda: self._pre(transcript=fresh)
        _write_feed(self.tmp, {**_FEED_SAMPLE, "session_id": "sid-fresh",
                               "model": {"id": "claude-sonnet-5"}})
        self.assertEqual(guard.main(), 0, "feed 說 sonnet 卻擋了 ⇒ Fable 軸被誤命中")
        _write_feed(self.tmp, {**_FEED_SAMPLE, "session_id": "sid-fresh"})  # 模型 claude-fable-5-1
        self.assertEqual(guard.main(), 2,
                         "新視窗首輪 feed 說 Fable、該軸也撞 halt，卻沒被擋 ⇒ 守衛仍只讀逐字稿")

    def test_post_tool_use_at_halt_writes_a_plan_and_says_so_once_without_an_error(self) -> None:
        """DEF-200-435：PostToolUse 時工具已跑完、無可擋，halt 提醒不得以 rc=2 紅字出現（會被讀
        成「工具被擋」）⇒ exit 0＋`additionalContext`；任務書仍要真的落磁碟（訴求 6c）。"""
        _quota_cache(self.tmp, 96.0, account_key="acct-fix")  # 帳號量得到 ⇒ 無「帳號量不到」雜訊
        rc, err, out = _run_hook3(self._post("Read"), self.tmp)
        self.assertEqual((rc, err), (0, ""), "halt 提醒又是錯誤樣式（rc!=0 或 stderr 有字）")
        ctx = json.loads(out)["hookSpecificOutput"]
        self.assertEqual(ctx["hookEventName"], "PostToolUse")
        for word in ("停止", "照常可用", "reset", qm.halt_convergent_clarification()):
            self.assertIn(word, ctx["additionalContext"])
        self.assertTrue(list(self.tmp.glob(f"{guard.PLAN_PREFIX}*.md")),
                        "halt 帶沒把任務書寫到磁碟上（訴求 6c 的「記錄所有狀態」）")

    def test_the_halt_notice_is_said_once_then_silent_but_fanout_still_blocks(self) -> None:
        """DEF-200-435：提醒只說一次；撞牆期間唯一出聲的 PreToolUse 扇出阻斷須如實說「這次呼叫
        沒有執行」（此前沿用「已正常執行完成」，與第一行矛盾）。期望字串向 SSOT 要。"""
        _quota_cache(self.tmp, 96.0)
        self.assertIn("additionalContext", _run_hook3(self._post("Read"), self.tmp)[2])
        for _ in range(2):
            self.assertEqual(_run_hook3(self._post("Read"), self.tmp), _SILENT,
                             "第二次起 PostToolUse 必須完全安靜（不是再印一次 rc=2）")
        rc, err = _run_hook(self._pre("Agent"), self.tmp)
        self.assertEqual(rc, 2, "扇出邊緣在 halt 帶必須照擋")
        for phrase in ("已被擋下", "沒有執行",
                       qm.halt_convergent_clarification(event="PreToolUse", tool="Agent")):
            self.assertIn(phrase, err)
        self.assertNotIn("已正常執行完成", err, "工具沒執行卻說「已正常執行完成」")

    def test_a_blocked_first_call_says_the_halt_in_its_first_line_and_not_executed(self) -> None:
        """DEF-200-435：halt 首見在 PreToolUse×Agent（新視窗第一個量測呼叫）：首則同樣不得說
        「已正常執行完成」，副作用照做一次；CC 摺疊列只顯示首行⇒首行要講清楚是停止水位。"""
        _quota_cache(self.tmp, 96.0, account_key="acct-fix")  # 帳號量得到 ⇒ 首行仍是 halt 訊息
        rc, err = _run_hook(self._pre("Agent"), self.tmp)
        self.assertEqual(rc, 2)
        self.assertIn("停止", err.splitlines()[0])
        self.assertIn("已被擋下", err)
        self.assertNotIn("已正常執行完成", err)
        self.assertTrue(list(self.tmp.glob(f"{guard.PLAN_PREFIX}*.md")), "首見沒寫任務書")

    def test_the_repeated_block_headline_names_halt_model_and_reset_not_an_axis_dump(self) -> None:
        """DEF-200-435 殘餘：重複阻斷訊息首行此前是 describe() 軸傾印（`band=free cap=None`
        排第一），摺疊列看起來與停止水位相反。首行要直接點明 halt、哪個模型、reset 時刻。"""
        _quota_cache(self.tmp, 96.0)
        _run_hook(self._pre("Agent"), self.tmp)            # 首則
        rc, err = _run_hook(self._pre("Agent"), self.tmp)  # 重複
        first = err.splitlines()[0]
        self.assertEqual(rc, 2)
        for token in ("停止水位", "session", "模型=", "reset="):
            self.assertIn(token, first)
        self.assertNotIn("horizon=", first, "首行又是 describe() 軸傾印")

    def test_the_notice_key_is_per_session_model_and_reset_window(self) -> None:
        """DEF-200-435：「說一次」的單位＝(逐字稿 sid, 模型家族, 停止軸, reset 分鐘)，換任一格才
        再提醒；鍵不含模型就會讓 Fable 的提醒吃掉 Opus 視窗的那一則（反之亦然）。"""
        _quota_cache(self.tmp, 96.0)  # session 軸停止：與模型無關，單獨檢驗鍵的各維度
        a = _write_jsonl(self.tmp / "sid-a.jsonl", [36_000])
        b = _write_jsonl(self.tmp / "sid-b.jsonl", [36_000])
        self.assertTrue(self._notice(a, "fable"), "首次必須提醒")
        self.assertEqual(self._notice(a, "fable"), "", "同 sid 同模型第二次必須安靜")
        self.assertTrue(self._notice(b, "fable"), "換 sid（新視窗／子 agent）要再提醒")
        self.assertTrue(self._notice(a, "sonnet"), "同視窗換模型家族要再提醒")
        self.assertEqual(self._notice(a, "sonnet"), "", "新鍵說過一次後也要安靜")
        _quota_cache(self.tmp, 96.0, resets_in=7200.0)
        self.assertTrue(self._notice(a, "fable"), "reset 翻頁（新的視窗期）要再提醒")

    def _notice(self, transcript: Path, model: str | None) -> str:
        """in-process 跑一次 PostToolUse 額度閘，回這次排進「送模型那份 JSON」的文字（`''`＝安靜）。
        任務書／喚醒以替身取代（不起 planner 子行程）；閂鎖走 hook 真正的 `announced_latches`。"""
        payload = {"hook_event_name": "PostToolUse", "tool_name": "Read",
                   "transcript_path": str(transcript)}
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            rc = qg.quota_gate(payload, blocking=guard.BLOCKING_TOOLS,
                               latch_read=guard.announced_latches,
                               latch_write=guard.remember_latch,
                               plan_writer=lambda t: str(self.tmp / "p.md"),
                               waker=lambda t, p: {"armed": True},
                               event="PostToolUse", active_model=model)
            said = qg.flush_to_model()
        self.assertEqual(rc, 0, "PostToolUse 的 halt 只提醒、不得回非 0")
        return said

    def test_a_halted_pace_prints_the_real_reading_when_the_cache_is_fresh(self) -> None:
        """DEF-200-435 殘餘：halt 標記未過期時 `--pace` 此前宣稱「量不到」，快取新鮮時為假。快
        取新鮮 ⇒ 印逐軸真實讀數（仍不打 API）；真的不可用才說沒有讀數；`--check` 末行共用同句。"""
        now = datetime.now(UTC).astimezone()
        sid = "sid-halted-pace"
        reset_at = (now + timedelta(days=2)).isoformat()
        # QVD C3：halted 行只在判決 HALT_WEEKLY（同帳號週軸標記）時出現；
        # 短窗標記改判 WAIT_RESET／PARK。
        qg.write_halt_marker(sid, {"sid": sid, "reset_at": reset_at, "at": now.isoformat(),
                                   "band": "halt", "binding": "seven_day"})
        _quota_cache(self.tmp, 96.0)
        fresh = RIO.pace_report(now=now, sid=sid)
        self.assertIn("halted", fresh)
        self.assertTrue(fresh.startswith("QUOTA_VERDICT=HALT_WEEKLY"), fresh.splitlines()[0])
        self.assertIn("kind=session", fresh, "快取新鮮卻沒印真實讀數")
        self.assertIn("可以放心關掉視窗", fresh)  # OI-20261229-003：週停的 --pace 要講可以關窗
        _quota_cache(self.tmp, 96.0, age=600.0)
        with unittest.mock.patch.object(qg, "quota_meter", None):  # 補量不得打真端點（密閉）
            stale = RIO.pace_report(now=now, sid=sid)
        self.assertNotIn("kind=", stale, "快取已過期卻印了讀數")
        self.assertIn("沒有新鮮讀數", stale)
        line = qm.halted_band_line({"reset_at": "2999-01-01T00:00:00+00:00"}, now)
        for text in (fresh, stale, line):
            self.assertNotIn("量不到本來就是事實", text)
    def test_a_fable_halt_does_not_poison_an_opus_window(self) -> None:
        """DEF-200-437（重放實測）：遲滯檔此前不分模型——Fable 視窗的 halt（cap=0）寫進去後，緊接著
        的 Opus 視窗首個 Agent 被「cap=0」擋下，而 Opus 自己各軸的 cap 是 2。遲滯鍵＝模型家族。"""
        far = 72 * 3600.0
        _quota_cache(self.tmp, None, extra=(("session", 5.0, 3600.0), ("weekly_all", 75.0, far),
                                            ("weekly_scoped", 99.0, far)),
                     scope_models={"weekly_scoped": "Fable"})
        self.assertTrue(self._notice(self.transcript, "fable"), "前提：Fable 視窗確實撞了 halt")
        self.assertEqual(_gate(self._pre("Agent"), active_model="opus"), 0,
                         "Opus 視窗首個 Agent 被 Fable 的 halt 遲滯擋下")
        stability = qg.quota_stability
        self.assertEqual(stability.load_state(scope="fable").cap, 0, "Fable 自己的遲滯被蓋掉")
        self.assertGreaterEqual(stability.load_state(scope="opus").cap, 1)

    def test_a_pace_query_never_changes_what_the_guard_enforces(self) -> None:
        """DEF-200-437：`--pace` 帶攤提的（可能更緊的）cap 此前寫進**守衛共用**的遲滯檔——查一次
        就讓之後一段時間內的扇出多擋一格（諮詢指令改了執法值）。兩把尺各有遲滯檔，`--pace` 只准
        寫 pace 那把；以替身讓其 cap 嚴於守衛，隔離「接線」（攤提算法見 test_quota_policy）。"""
        _quota_cache(self.tmp, 75.0, kind="seven_day", resets_in=72 * 3600.0,
                     extra=(("five_hour", 4.0, 42 * 60.0),))
        self._pace_contract_to_tmp()
        real = quota_policy.decide
        now = datetime.now(UTC).astimezone()
        unpaced = real(qg.read_quota(now), now, quota_policy.DEFAULT_POLICY,
                       active_model="opus").cap

        def stricter_when_paced(state, now, policy, ratio=None, *a, **k):  # noqa: ANN001,ANN002
            decision = real(state, now, policy, ratio, *a, **k)
            return decision if ratio is None else replace(
                decision, cap=1, recommended_fanout=min(decision.recommended_fanout, 1))

        for target, value in ((qg, "burn_ratio"), (quota_policy, "decide")):
            old = getattr(target, value)
            self.addCleanup(setattr, target, value, old)
        qg.burn_ratio = lambda state: (3.69, "n=21", "")
        quota_policy.decide = stricter_when_paced
        RIO.pace_report(model="opus")
        stability = qg.quota_stability
        self.assertIsNone(stability.load_state(scope="opus"), "--pace 寫進了守衛那把尺的遲滯檔")
        self.assertEqual(stability.load_state(scope="opus", ruler="pace").cap, 1,
                         "前提：pace 有寫自己那把")
        for n in range(1, unpaced + 1):  # 沒查過 --pace 時守衛放行 cap 個；查過也必須一樣多
            self.assertEqual(_gate(self._pre("Agent"), active_model="opus"), 0,
                             f"查過一次 --pace 之後，第 {n} 個 Agent 被多擋了一格")
        self.assertEqual(stability.load_state(scope="opus").cap, unpaced,
                         "守衛的執法 cap 被 --pace 改動")
        self.assertTrue((self.tmp / "autosdd_pace_opus.json").is_file(),
                        "pace 契約沒帶 model ⇒ 家族兄弟檔沒寫（canonical 仍是 last-writer-wins）")

    def _pace_contract_to_tmp(self) -> None:
        """`pace_contract.contract_path()` 走 quota 快取同目錄（引擎讀的那份）——測試不得寫真的。"""
        old = qg.pace_contract.contract_path
        qg.pace_contract.contract_path = lambda: self.tmp / "autosdd_pace.json"
        self.addCleanup(setattr, qg.pace_contract, "contract_path", old)

    def test_the_pace_report_far_reset_sentence_does_not_promise_a_window_clears(self) -> None:
        """DEF-200-435：`--pace` 每次（cap 非 None 即印）都帶遠期 reset 那句，而它根本沒有任何呼叫
        被擋——「被擋的這一次只要等窗口清空就能再派」在這個語境無所指，且叫人等一個不會來的事件。"""
        _quota_cache(self.tmp, 75.0, kind="weekly_all", resets_in=5 * 86400.0)
        self._pace_contract_to_tmp()
        text = RIO.pace_report(model="opus")
        self.assertIn("好幾天", text, "前提：遠期 reset 的節流句有印出來")
        for phrase in ("窗口清空", "被擋的這一次", "不是等一下就好"):
            self.assertNotIn(phrase, text, "--pace 語境下這句話為假或自相矛盾")

    def test_a_halted_pace_says_whether_switching_the_model_family_helps(self) -> None:
        """DEF-200-435：halt 未過期時 `--pace` 走短路，此前缺 `halt_model_hint`（其餘三處都有
        「換模型有沒有用」那句）。只在判讀本身確實停止時才印：不停止時印出來會是假話。"""
        now = datetime.now(UTC).astimezone()
        sid = "sid-halted-pace-hint"
        reset_at = (now + timedelta(seconds=600)).isoformat()
        qg.write_halt_marker(sid, {"sid": sid, "reset_at": reset_at, "at": now.isoformat(),
                                   "band": "halt", "binding": "x"})
        _quota_cache(self.tmp, None,
                     extra=(("session", 5.0, 3600.0), ("weekly_scoped", 99.0, 60.0)),
                     scope_models={"weekly_scoped": "Fable"})
        scoped = RIO.pace_report(now=now, sid=sid, model="fable")
        self.assertIn("halted", scoped, "前提：走的是 halt 標記短路")
        self.assertIn("換模型有用", scoped, "短路版 --pace 沒有換模型有沒有用那一句")
        other = RIO.pace_report(now=now, sid=sid, model="sonnet")
        self.assertNotIn("換模型", other, "該模型判讀並未停止，卻印了換模型的結論（假話）")
        _quota_cache(self.tmp, None, extra=(("session", 5.0, 3600.0), ("weekly_all", 99.0, 60.0)))
        self.assertIn("換模型沒有用", RIO.pace_report(now=now, sid=sid, model="opus"),
                      "全模型共用軸停止時，短路版沒說換模型沒有用")

    def test_a_raw_model_id_in_pace_reads_like_its_family_word(self) -> None:
        """DEF-200-437：`--pace --model claude-fable-5`（原始 id）此前不被當家族字，Fable 分軌
        軸被遮出攤提（放寬煞車）。原始 id 與家族字必須同答案：首行逐字相同。"""
        mins = 60.0
        _quota_cache(self.tmp, None, extra=(
            ("session", 3.0, 257 * mins), ("five_hour", 3.0, 257 * mins),
            ("weekly_all", 75.0, 3557 * mins), ("seven_day", 75.0, 3557 * mins),
            ("weekly_scoped", 97.0, 3557 * mins)), scope_models={"weekly_scoped": "Fable"})
        self._pace_contract_to_tmp()
        now = datetime.now(UTC).astimezone()  # 同一個 now：兩次呼叫跨分鐘邊界會讓「剩 N 分鐘」差 1
        raw = RIO.pace_report(now=now, model="claude-fable-5").splitlines()[2]
        family = RIO.pace_report(now=now, model="fable").splitlines()[2]
        self.assertEqual(raw, family, "原始 id 與家族字讀出不同的答案")
        self.assertIn("band=halt", raw, "擁有者自己的分軌軸（Fable 97%）沒讓它停止")
        self.assertTrue((self.tmp / "autosdd_pace_fable.json").is_file(),
                        "原始 id 沒落到該家族的 pace 兄弟檔")

    def test_a_failing_halt_action_takes_neither_the_brake_nor_the_reminder_with_it(self) -> None:
        """DEF-200-435：halt 副作用（寫任務書／武裝喚醒）拋例外時，例外一路冒到 hook catch-all
        ⇒ rc=0 **放行**（煞車消失）、提醒丟失、閂鎖已寫（之後永遠靜默）。要求：① 煞車不依賴副作
        用；② 提醒照送並如實說動作失敗；③ 副作用只試一次（否則 spawn 風暴）；④ 之後仍只說一次。"""
        _quota_cache(self.tmp, 96.0)
        calls: list[int] = []

        def boom(*_a: object, **_k: object) -> dict:
            calls.append(1)
            raise RuntimeError("planner exploded")

        old = qg.quota_halt_actions
        qg.quota_halt_actions = boom
        self.addCleanup(setattr, qg, "quota_halt_actions", old)
        blocked_err = io.StringIO()
        with contextlib.redirect_stderr(blocked_err):
            rc_pre = _gate(self._pre("Agent"))
        self.assertEqual(rc_pre, 2, "副作用拋例外時煞車跟著消失（rc!=2）")
        self.assertIn("停止", blocked_err.getvalue())
        self.assertIn("planner exploded", blocked_err.getvalue(), "失敗被吞掉、提醒沒說動作失敗")
        other = _write_jsonl(self.tmp / "other.jsonl", [36_000])
        rc_post = _gate({**self._post("Read"), "transcript_path": str(other)}, event="PostToolUse")
        said = qg.flush_to_model()
        self.assertEqual(rc_post, 0)
        self.assertIn("planner exploded", said, "PostToolUse 首見的提醒沒有送出（或沒說動作失敗）")
        self.assertEqual(len(calls), 2, "每個新鍵各試一次副作用，共兩次")
        self.assertEqual(_gate(self._post("Read"), event="PostToolUse"), 0)
        self.assertEqual(qg.flush_to_model(), "", "說過一次之後必須安靜")
        self.assertEqual(len(calls), 2, "副作用失敗後每次呼叫都重試 ⇒ spawn 風暴")

    def test_the_halt_latch_is_written_before_the_side_effects_run(self) -> None:
        """DEF-200-435：閂鎖先於副作用——副作用執行期間再進來的呼叫（平行 hook 行程的縮影）要讀到
        「說過了」而不再進副作用；閂鎖排在動作之後＝平行行程各自重跑一輪（spawn 風暴）。"""
        _quota_cache(self.tmp, 96.0)
        calls: list[int] = []

        def reenter(*_a: object, **_k: object) -> dict:
            calls.append(1)
            if len(calls) < 3:  # 閂鎖後寫時內層會再進來；封頂避免無窮遞迴
                with contextlib.redirect_stderr(io.StringIO()):
                    _gate(self._pre("Agent"))
            return HaltNoticeTest._ACT

        old = qg.quota_halt_actions
        qg.quota_halt_actions = reenter
        self.addCleanup(setattr, qg, "quota_halt_actions", old)
        with contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(_gate(self._pre("Agent")), 2)
        self.assertEqual(len(calls), 1, "副作用執行期間再進來的呼叫又跑了一輪 ⇒ 閂鎖排在動作之後")

    def test_the_halt_side_effects_run_exactly_once_per_reset_window(self) -> None:
        """副作用（寫任務書＋spawn 武裝）必須在閂鎖**之內**：否則 95% 之後每一次
        Read／Bash 都 spawn 一支 planner，而那會一直持續到 reset。"""
        _quota_cache(self.tmp, 96.0).replace(qg.quota_cache_path())
        calls, real = [], qg.quota_halt_actions

        def counted(*a: object, **k: object) -> dict:
            calls.append(1)
            return real(*a, **k)

        qg.quota_halt_actions = counted
        self.addCleanup(setattr, qg, "quota_halt_actions", real)
        sink = open(os.devnull, "w", encoding="utf-8")
        self.addCleanup(sink.close)
        old_err, sys.stderr = sys.stderr, sink
        self.addCleanup(setattr, sys, "stderr", old_err)
        rcs = {_gate(self._post("Read"), event="PostToolUse") for _ in range(20)}
        self.assertEqual(rcs, {0}, "PostToolUse 的 halt 只提醒、每一次都必須 rc=0（DEF-200-435）")
        self.assertEqual(len(calls), 1, f"halt 副作用跑了 {len(calls)} 次 ⇒ spawn 風暴")

    def test_quota_halt_does_not_preempt_the_context_sentinel(self) -> None:
        """Δ13＝接電**引入**的新缺陷（不是既有債）：halt 帶每次都回 2 ⇒ hook 提早 return ⇒
        整個 halt 期間 `arm_when_earned` 一次都不執行；而額度那層的喚醒武裝只在閂鎖第一次
        觸發時試一次、失敗不重試 ⇒ 兩層續航都沒了。紅端實測：武裝次數由 5 掉到 0。
        DEF-200-435 起 PostToolUse 的 halt 回 0、不提早 return，本測試仍鎖「哨兵每次都被武裝」。"""
        _quota_cache(self.tmp, 96.0).replace(qg.quota_cache_path())
        armed: list[object] = []
        for name, value in (("read_payload", lambda: self._post("Read")),
                            ("arm_when_earned", armed.append),
                            ("write_resume_plan", lambda t: str(self.tmp / "p.md")),
                            ("arm_quota_wakeup", lambda t, p: {"armed": True})):
            old = getattr(guard, name)
            setattr(guard, name, value)
            self.addCleanup(setattr, guard, name, old)
        sink = open(os.devnull, "w", encoding="utf-8")
        self.addCleanup(sink.close)
        old_err, sys.stderr = sys.stderr, sink
        self.addCleanup(setattr, sys, "stderr", old_err)
        self.assertEqual(guard.main(), 0, "halt 帶 PostToolUse 不是錯誤樣式（DEF-200-435）")
        self.assertTrue(armed, "halt 帶下 context 哨兵一次都沒被武裝（Δ13 復發）")
        self.assertEqual(guard.main(), 0)
        self.assertEqual(len(armed), 2,
                         "只有閂鎖那一次武裝 ⇒ halt 期間其餘每一次呼叫都沒有續航保護")

    def test_post_tool_use_never_charges_the_dispatch_ledger(self) -> None:
        """同一個 `Task` 會先觸發 Pre 再觸發 Post；兩邊都記帳＝一次派發記兩次，滾動視窗
        預算當場少一半。對照組在同一條測試裡：Pre 必須記到 1。"""
        _quota_cache(self.tmp, 60.0).replace(qg.quota_cache_path())
        now = datetime.now(UTC).astimezone()
        self.assertEqual(_gate(self._post("Task"), event="PostToolUse"), 0)
        self.assertEqual(qg.live_dispatches(qg.fanout_ledger_path(), now), 0,
                         "PostToolUse 記了派發帳 ⇒ 同一次派發被記兩次")
        self.assertEqual(_gate({"hook_event_name": "PreToolUse", "tool_name": "Task",
                                "transcript_path": str(self.transcript)}), 0)
        self.assertEqual(qg.live_dispatches(qg.fanout_ledger_path(), now), 1,
                         "對照組也沒記帳 ⇒ 上一條的 0 是恆 0，沒有鑑別力")

    # ── R93／DEF-200-122：換方案/換帳號的分區過濾（接線面） ─────────────────────
    def test_core_signature_reflects_only_known_kinds(self) -> None:
        """指紋只算 `KNOWN_KINDS`，未知桶不參與分類。"""
        _quota_cache(self.tmp, 50.0, kind="session",
                     extra=(("nimbus_quill", 0.0, None),))
        now = datetime.now(UTC).astimezone()
        state = qg.read_quota(now, qg.quota_cache_path())
        signature = qg.core_signature(state)
        self.assertNotIn("nimbus_quill", signature)
        self.assertIn("session", signature)

    def test_record_burn_writes_the_current_signature(self) -> None:
        _quota_cache(self.tmp, 40.0, kind="five_hour",
                     extra=(("seven_day", 30.0, 90_000.0),))
        now = datetime.now(UTC).astimezone()
        state = qg.read_quota(now, qg.quota_cache_path())
        qg.record_burn(state, 0)
        last_line = qg.burn_ledger_path().read_text(encoding="utf-8").splitlines()[-1]
        self.assertEqual(json.loads(last_line)["fp"], list(qg.core_signature(state)))

    def test_burn_ratio_excludes_a_prior_different_signature(self) -> None:
        """🔴 DEF-200-114 真正的閉環驗證：舊指紋的樣本不得混進新指紋的估計池。"""
        now = datetime.now(UTC).astimezone()
        sig_old = ("extra_usage", "five_hour", "seven_day")
        ledger = qg.burn_ledger_path()
        ledger.write_text(
            qg.quota_pace.row_of(
                "2026-08-01T00:00:00+08:00",
                (("five_hour", 1.0), ("seven_day", 70.0), ("extra_usage", 5.0)), fp=sig_old)
            + qg.quota_pace.row_of(
                "2026-08-01T01:00:00+08:00",
                (("five_hour", 10.0), ("seven_day", 71.0), ("extra_usage", 6.0)), fp=sig_old),
            encoding="utf-8")
        state_new = quota_policy.QuotaState(
            (quota_policy.Axis("five_hour", 20.0, (now + timedelta(seconds=100)).isoformat()),
             quota_policy.Axis("seven_day", 30.0, (now + timedelta(seconds=90_000)).isoformat()),
             quota_policy.Axis("weekly_scoped", 15.0,
                               (now + timedelta(seconds=90_000)).isoformat())),
            now.isoformat(), "test")
        sig_new = qg.core_signature(state_new)
        self.assertNotEqual(sig_old, sig_new, "測試前提本身沒有換指紋")
        rows = qg.quota_pace.rows_from_jsonl(ledger.read_text(encoding="utf-8"))
        pool = qg.quota_pace.filter_by_signature(rows, sig_new)
        self.assertEqual(pool, [], "舊指紋的樣本混進了新指紋的估計池")
        ratio, _note, _plan_note = qg.burn_ratio(state_new)
        self.assertIsNone(ratio, "沒有同指紋樣本卻算出了比值")

    def test_plan_note_fires_only_on_a_real_signature_change(self) -> None:
        now = datetime.now(UTC).astimezone()

        def _state(offset_s: float, weekly_kind: str, weekly_pct: float):
            t = now + timedelta(seconds=offset_s)
            return quota_policy.QuotaState(
                (quota_policy.Axis("five_hour", 20.0, (t + timedelta(seconds=100)).isoformat()),
                 quota_policy.Axis("seven_day", 30.0,
                                   (t + timedelta(seconds=90_000)).isoformat()),
                 quota_policy.Axis(weekly_kind, weekly_pct,
                                   (t + timedelta(seconds=90_000)).isoformat())),
                t.isoformat(), "test")

        state1 = _state(0.0, "extra_usage", 10.0)
        qg.record_burn(state1, 0)
        _ratio, _note, plan_note1 = qg.burn_ratio(state1)
        self.assertEqual(plan_note1, "", "史上第一筆不該有基準可比")

        state2 = _state(5.0, "weekly_scoped", 15.0)   # 真的換指紋：extra_usage → weekly_scoped
        qg.record_burn(state2, 0)
        _ratio, _note, plan_note2 = qg.burn_ratio(state2)
        self.assertIn("⚠️ 偵測到帳號軸組合改變", plan_note2)

        state3 = _state(10.0, "weekly_scoped", 20.0)   # 同指紋再量一次
        qg.record_burn(state3, 0)
        _ratio, _note, plan_note3 = qg.burn_ratio(state3)
        self.assertEqual(plan_note3, "", "同指紋卻又出聲一次")

    def test_plan_note_is_silent_on_the_very_first_reading(self) -> None:
        _quota_cache(self.tmp, 40.0, kind="five_hour",
                     extra=(("seven_day", 30.0, 90_000.0),))
        report = RIO.pace_report()
        self.assertNotIn("⚠️ 偵測到帳號軸組合改變", report)

    def test_pace_report_still_reads_only_cache_no_network(self) -> None:
        """回歸重跑既有的零 token 契約：新增的過濾/比對邏輯不得引入任何新的網路呼叫。"""
        _quota_cache(self.tmp, 35.0, kind="five_hour",
                     extra=(("seven_day", 30.0, 90_000.0),))
        calls: list[object] = []
        old = quota_meter.measure_detail
        quota_meter.measure_detail = lambda *a, **k: calls.append(a) or (None, "spy")
        self.addCleanup(setattr, quota_meter, "measure_detail", old)
        self.assertIn("可派", RIO.pace_report())
        self.assertEqual(calls, [], "新增的指紋過濾/比對邏輯讓 --pace 多打了一次端點")

    # ── R93 二次訂正（Architect REJECT 承接，DEF-200-114）：account_key 併入指紋 ──────
    def test_core_signature_falls_back_to_bare_kinds_without_an_account_key(self) -> None:
        """量不到帳號識別（舊快取／標頭缺席）⇒ 逐字退回今天的桶名指紋，行為不變。"""
        _quota_cache(self.tmp, 50.0, kind="session")
        state = qg.read_quota(datetime.now(UTC).astimezone(), qg.quota_cache_path())
        self.assertIsNone(state.account_key)
        self.assertEqual(qg.core_signature(state), ("session",))

    # ── R94／D1（SD 獨立複審阻塞項）：這一支退回路徑必須出聲，不得靜默 ──────────────
    def test_core_signature_reports_degraded_when_usable_but_account_key_is_missing(
            self) -> None:
        """🔴 紅綠自證：把 `core_signature()` 改回舊版（純 `return kinds`）會讓本測試失敗
        ——`quota_trace_path()` 不會被寫、`source=no-account-key` 那一列不會存在。"""
        _quota_cache(self.tmp, 50.0, kind="session")
        state = qg.read_quota(datetime.now(UTC).astimezone(), qg.quota_cache_path())
        self.assertTrue(state.usable(), "測試前提本身就不成立：這條讀數不該是量不到")
        self.assertIsNone(state.account_key)
        qg.core_signature(state)
        trace = qg.quota_trace_path()
        self.assertTrue(trace.is_file(),
                        "usable 但 account_key 缺席 ⇒ 必須留痕跡，而不是靜默退回裸桶名")
        lines = [json.loads(ln) for ln in
                 trace.read_text(encoding="utf-8").splitlines() if ln.strip()]
        self.assertTrue(any(r.get("source") == "no-account-key" for r in lines),
                        f"降級痕跡裡沒有這條退回路徑的記錄：{lines}")

    def test_core_signature_stays_silent_when_account_key_is_present(self) -> None:
        """控制組①：帳號指紋齊全時一個字都不准吵，否則出聲頻率失去鑑別力。"""
        _quota_cache(self.tmp, 50.0, kind="session", account_key="34cd3507237f")
        state = qg.read_quota(datetime.now(UTC).astimezone(), qg.quota_cache_path())
        qg.core_signature(state)
        self.assertFalse(qg.quota_trace_path().is_file(),
                         "account_key 齊全卻仍寫了降級痕跡")

    def test_core_signature_does_not_double_report_an_unusable_state(self) -> None:
        """控制組②：`usable()==False` 時已經有別的路徑在說「量不到」，這裡不該再蓋一次聲
        （否則同一次退化會在痕跡裡出現兩種不同 source，稀釋真正的訊號）。"""
        state = qg._blank("no-cache")
        self.assertFalse(state.usable())
        qg.core_signature(state)
        self.assertFalse(qg.quota_trace_path().is_file())

    def test_core_signature_separates_two_accounts_with_the_identical_known_kinds(self) -> None:
        """🔴 R90／Architect 盲區①：同方案換帳號、桶名集合逐字相同 ⇒ 舊機制抓不到，
        account_key 必須讓兩者的指紋不同。"""
        _quota_cache(self.tmp, 40.0, kind="session", account_key="34cd3507237f")
        sig_new = qg.core_signature(qg.read_quota(
            datetime.now(UTC).astimezone(), qg.quota_cache_path()))
        _quota_cache(self.tmp, 40.0, kind="session", account_key="6783a31eabf6")
        sig_other = qg.core_signature(qg.read_quota(
            datetime.now(UTC).astimezone(), qg.quota_cache_path()))
        self.assertNotEqual(sig_new, sig_other, "同桶名集合的兩個帳號指紋撞了")
        # 桶名分區仍然保留（互補而非取代）：兩者拆開帳號標籤後的桶名集合相同。
        self.assertEqual(sig_new[1:], sig_other[1:])

    def test_core_signature_separates_different_plans_with_coincidentally_equal_kinds(
            self) -> None:
        """🔴 Architect 盲區②：不同方案桶名集合恰好相同時，換帳號仍能拆開（ADR §6 補記）。"""
        _quota_cache(self.tmp, 90.0, kind="five_hour",
                     extra=(("seven_day", 10.0, 90_000.0),), account_key="aaaaaaaaaaaa")
        sig_plan_a = qg.core_signature(qg.read_quota(
            datetime.now(UTC).astimezone(), qg.quota_cache_path()))
        _quota_cache(self.tmp, 5.0, kind="five_hour",
                     extra=(("seven_day", 60.0, 90_000.0),), account_key="bbbbbbbbbbbb")
        sig_plan_b = qg.core_signature(qg.read_quota(
            datetime.now(UTC).astimezone(), qg.quota_cache_path()))
        self.assertEqual(sig_plan_a[1:], sig_plan_b[1:], "測試前提本身桶名集合就不同")
        self.assertNotEqual(sig_plan_a, sig_plan_b)

    def test_measure_detail_wires_the_account_key_into_the_reading(self) -> None:
        """端到端：`fetch_usage()` 的回應標頭 → `measure_detail()` 的讀數帶 `account_key`。

        🔴 憑證來源走 `_cred_kwargs`（同 `MeterFailureShapesTest` 既有紀律）：**不碰
        主機真正的憑證**，檔案欄一律指到 `mkdtemp` 下的路徑。
        """
        meter = _meter()
        old = meter.fetch_usage
        payload = {"limits": [{"kind": "session", "percent": 10,
                               "resets_at": "2026-08-20T00:00:00+00:00"}]}
        headers = {meter.ORG_HEADER: "org-x", meter.WORKSPACE_HEADER: "ws-y"}
        meter.fetch_usage = lambda token, timeout=10: (200, payload, headers)
        self.addCleanup(setattr, meter, "fetch_usage", old)
        creds = _cred_kwargs(self, meter, "win32", readable=True)
        reading, reason = meter.measure_detail(4, **creds)
        self.assertEqual(reason, "ok")
        self.assertEqual(reading["account_key"], meter.account_key_of(headers))
        self.assertIsNotNone(reading["account_key"])

    def test_measure_detail_reports_none_account_key_without_identity_headers(self) -> None:
        """對照組：回應沒帶身分標頭 ⇒ `account_key` 必須是 `None`，不得瞎猜一個值。"""
        meter = _meter()
        old = meter.fetch_usage
        payload = {"limits": [{"kind": "session", "percent": 10,
                               "resets_at": "2026-08-20T00:00:00+00:00"}]}
        meter.fetch_usage = lambda token, timeout=10: (200, payload, {})
        self.addCleanup(setattr, meter, "fetch_usage", old)
        creds = _cred_kwargs(self, meter, "win32", readable=True)
        reading, _reason = meter.measure_detail(4, **creds)
        self.assertIsNone(reading["account_key"])


class QuotaGateDecidesOnTheDispatchTargetModelTest(unittest.TestCase):
    """DEF-200-436：PreToolUse 扇出閘此前一律問**視窗自己的**模型——Fable 視窗停止時連 `model:
    sonnet` 的子 agent 都派不出去，反向 Sonnet 視窗派 `model: fable`（已停止）卻被放行。Agent／
    Task 帶 `model` 時改問目標家族；缺席／inherit／認不出／fork／Workflow 退回視窗模型＝舊行
    為。目標家族的停止只擋這一次派工，不替視窗落 session 級副作用（halt 標記／任務書／喚醒）。"""

    def setUp(self) -> None:
        self.tmp = _tmpdir(self, "target-model-")
        # 逐字稿檔名（＝session id）帶本次暫存目錄名：hook 對 sid 衍生的狀態檔路徑因此唯一，收尾才
        # 斷得了「真實 %TEMP% 沒有被本類留下東西」（共用 sid 會被別的測試類的殘留誤導）。
        self.token = self.tmp.name
        self.fable = self._window("fable", "claude-fable-5")
        self.sonnet = self._window("sonnet", "claude-sonnet-5")
        for name, value in (("quota_cache_path", lambda: self.tmp / quota_meter.CACHE_NAME),
                            ("fanout_ledger_path", lambda: self.tmp / "l.d"),
                            ("quota_latch_path", lambda: self.tmp / "latch.json"),
                            *_TRACE_ISOLATION(self)):
            self._patch(qg, name, value)
        for name, value in (("write_resume_plan", lambda t: str(self.tmp / "p.md")),
                            ("arm_when_earned", lambda t: None),
                            ("arm_quota_wakeup", lambda t, p: {"armed": True}),
                            ("state_path", lambda sid, tmp_dir=None: self.tmp / f"ctx-{sid}.json")):
            self._patch(guard, name, value)
        self._patch(qg.pace_contract, "contract_path", lambda: self.tmp / "autosdd_pace.json")
        self._patch(sys, "stderr", open(os.devnull, "w", encoding="utf-8"))
        self.addCleanup(sys.stderr.close)
        # Fable 分軌軸 99%（停止）＋一條寬鬆軸：停止與否只取決於「問的是不是 Fable」。
        _quota_cache(self.tmp, None,
                     extra=(("session", 5.0, 3600.0), ("weekly_scoped", 99.0, 60.0)),
                     scope_models={"weekly_scoped": "Fable"})
        self.addCleanup(QuotaGateIsWiredToTheBurnPathTest._drain_model_msgs)
        self.addCleanup(self._assert_real_temp_is_untouched)

    def _assert_real_temp_is_untouched(self) -> None:
        """hook 對 sid 衍生 `autosdd_ctxguard_<sid>.latches.d` 目錄；不隔離 `state_path` 就寫進
        真實 %TEMP%（此前每次全套留 2 個）。sid 帶唯一 token，零命中才算乾淨。"""
        left = sorted(p.name for p in Path(tempfile.gettempdir()).glob(f"autosdd_*{self.token}*"))
        self.assertEqual(left, [], "測試把 hook 狀態寫進了真實暫存目錄")

    def _window(self, name: str, model: str) -> Path:
        """一個「視窗」＝一份用該模型跑過的逐字稿（sid＝檔名，帶唯一 token）。"""
        return _write_jsonl(self.tmp / f"{self.token}-{name}.jsonl", [36_000], model=model)

    def _patch(self, obj: object, name: str, value: object) -> None:
        old = getattr(obj, name)
        setattr(obj, name, value)
        self.addCleanup(setattr, obj, name, old)

    @staticmethod
    def _payload(transcript: Path, tool: str = "Agent", tool_input: object = None,
                 event: str = "PreToolUse") -> dict:
        payload = {"hook_event_name": event, "tool_name": tool, "transcript_path": str(transcript)}
        if tool_input is not None:
            payload["tool_input"] = tool_input
        return payload

    def _main(self, transcript: Path, tool: str = "Agent", tool_input: object = None,
              event: str = "PreToolUse") -> int:
        payload = self._payload(transcript, tool, tool_input, event)
        with unittest.mock.patch.object(guard, "read_payload", return_value=payload):
            return guard.main()

    def test_a_fable_window_may_dispatch_a_subagent_on_another_family(self) -> None:
        # Task 與 Agent 同理：只鎖 Agent 時，把 hook 的 ("Agent", "Task") 改成 ("Agent",) 全類仍綠。
        for tool in ("Agent", "Task"):
            for model in ("sonnet", "claude-sonnet-5-5", "opus", "haiku", "SONNET"):
                with self.subTest(tool=tool, model=model):
                    self.assertEqual(self._main(self.fable, tool, {"model": model}), 0,
                                     "目標家族沒停止卻被視窗的 Fable 停止水位擋下")

    def test_the_window_model_still_rules_when_the_target_says_nothing_usable(self) -> None:
        for label, tool, tool_input in (
                ("沒帶 tool_input", "Agent", None), ("空 tool_input", "Agent", {}),
                ("inherit", "Agent", {"model": "inherit"}),
                ("認不出家族", "Agent", {"model": "mythos"}),
                ("model 是 None", "Agent", {"model": None}), ("tool_input 形狀不對", "Agent", "x"),
                ("fork 忽略 model", "Agent", {"model": "sonnet", "subagent_type": "fork"}),
                ("Workflow 看不到內部模型", "Workflow", {"model": "sonnet"}),
                ("目標就是 Fable", "Agent", {"model": "fable"}),
                ("Task 同理", "Task", {"model": "fable"})):
            with self.subTest(label):
                self.assertEqual(self._main(self.fable, tool, tool_input), 2,
                                 f"{label}：應退回視窗模型（Fable 停止）而擋下")

    def test_a_sonnet_window_cannot_dispatch_into_a_halted_family(self) -> None:
        """反向：只鎖放寬一個方向會被「順手修好」，另一個方向必須同時鎖。"""
        for tool in ("Agent", "Task"):
            with self.subTest(tool=tool):
                self.assertEqual(self._main(self.sonnet, tool, {"model": "fable"}), 2,
                                 "派往已停止的 Fable 家族卻被放行")
        for tool_input in (None, {"model": "sonnet"}, {"model": "inherit"}):
            with self.subTest(tool_input=tool_input):
                self.assertEqual(self._main(self.sonnet, tool_input=tool_input), 0)

    def test_a_window_dispatching_into_a_halted_family_is_blocked_without_a_session_halt(
            self) -> None:
        """DEF-200-436：自己模型沒停止的視窗試派已停止的 Fable，不得因此被標成 halted（否則
        `--pace` 首行變「🔴 halted」直到 Fable reset）。只擋這一次、明說目標模型。"""
        effects: list[str] = []
        self._patch(guard, "write_resume_plan",
                    lambda t: effects.append("plan") or str(self.tmp / "p.md"))
        self._patch(guard, "arm_quota_wakeup",
                    lambda t, p: effects.append("wake") or {"armed": True})
        for attempt in (1, 2):  # 第二次必須同樣出聲：這條路不吃閂鎖
            err = io.StringIO()
            with contextlib.redirect_stderr(err):
                rc = self._main(self.sonnet, tool_input={"model": "fable"})
            self.assertEqual(rc, 2, f"第 {attempt} 次：派往已停止的 Fable 家族卻被放行")
            for phrase in ("fable", "沒有執行", "換模型有用"):
                self.assertIn(phrase, err.getvalue())
            self.assertNotIn("任務書：", err.getvalue(), "只擋派工卻宣稱留下了任務書")
        self.assertEqual(effects, [], "只擋這一次派工卻做了視窗級副作用（任務書／喚醒）")
        self.assertFalse(qg.halt_marker_path(self.sonnet.stem).exists(),
                         "替自己模型沒停止的視窗落了 halt 標記")
        first = RIO.pace_report(sid=self.sonnet.stem, model="sonnet").splitlines()[2]
        self.assertIn("現在可派", first, "視窗自己的 --pace 沒有印「現在可派」")
        self.assertNotIn("halted", first, "視窗自己的 --pace 首行被 halt 標記短路成 halted")

    def test_the_windows_own_halt_still_records_the_session_level_effects(self) -> None:
        """對照組：視窗**自己的**模型撞 halt 時，session 級副作用（halt 標記）照舊——沒有這一格，
        「一律不做副作用」也能讓上一格全綠。兩條路：PreToolUse×Agent 不帶 model、PostToolUse。"""
        post = lambda ts: self._main(ts, "Read", None, "PostToolUse")  # noqa: E731
        for label, name, run in (("Agent 不帶 model", "own-pre", lambda ts: self._main(ts)),
                                 ("PostToolUse", "own-post", post)):
            ts = self._window(name, "claude-fable-5")
            with self.subTest(label):
                run(ts)
                self.assertTrue(qg.halt_marker_path(ts.stem).exists(),
                                f"{label}：視窗自己的模型停止了卻沒落 halt 標記")

    def test_a_halt_from_a_shared_axis_is_the_windows_own_even_when_the_target_is_named(
            self) -> None:
        """方向鎖：全模型共用軸停止＝不論派往哪個家族、視窗自己也停了 ⇒ session 級副作用照做。
        判準是「停止的軸是不是只有模型分軌軸」，不是「派工有沒有指名家族」。"""
        _quota_cache(self.tmp, None,
                     extra=(("session", 5.0, 3600.0), ("weekly_all", 99.0, 60.0)))
        self.assertEqual(self._main(self.sonnet, tool_input={"model": "sonnet"}), 2)
        self.assertTrue(qg.halt_marker_path(self.sonnet.stem).exists(),
                        "共用軸停止、視窗自己也停了，卻沒落 halt 標記（block-only 判得太寬）")

    def test_naming_the_halted_family_defers_the_window_level_effects_to_its_own_events(
            self) -> None:
        """視窗是 Fable、派工也指名 fable：PreToolUse payload 與「Sonnet 視窗派 fable」除逐字稿
        路徑外逐字相同、閘門端分不出 ⇒ 這一次只擋、不落標記；視窗自己的下一個工具事件才落。"""
        ts = self._window("same-family", "claude-fable-5")
        self.assertEqual(self._main(ts, tool_input={"model": "fable"}), 2)
        self.assertFalse(qg.halt_marker_path(ts.stem).exists())
        self._main(ts, "Read", None, "PostToolUse")
        self.assertTrue(qg.halt_marker_path(ts.stem).exists(),
                        "視窗自己的 PostToolUse 沒有補落 halt 標記")

    def test_the_gates_dispatch_target_agrees_with_what_the_hook_asked(self) -> None:
        """hook 求 `active_model` 的「派工目標」與閘門端 `dispatch_target()` 是同一判準的兩份複
        本（閘門不得 import hook），漂移會把「視窗自己的停止」誤當「只針對這次派工」。hook 傳進
        閘門的 `active_model` 須等於 `dispatch_target(payload)`，無目標時等於視窗家族。"""
        seen: list[object] = []
        self._patch(qg, "quota_gate",
                    lambda payload, **kw: seen.append(kw.get("active_model")) or 0)
        forms = (("指名 fable", "Agent", {"model": "fable"}, "PreToolUse"),
                 ("Task 指名完整 id", "Task", {"model": "claude-fable-5-1"}, "PreToolUse"),
                 ("指名顯示名", "Agent", {"model": "Opus 5.5"}, "PreToolUse"),
                 ("inherit", "Agent", {"model": "inherit"}, "PreToolUse"),
                 ("沒帶 tool_input", "Agent", None, "PreToolUse"),
                 ("空 tool_input", "Agent", {}, "PreToolUse"),
                 ("tool_input 形狀不對", "Agent", "x", "PreToolUse"),
                 ("model 不是字串", "Agent", {"model": 7}, "PreToolUse"),
                 ("fork", "Agent", {"model": "fable", "subagent_type": "fork"}, "PreToolUse"),
                 ("Workflow", "Workflow", {"model": "fable"}, "PreToolUse"),
                 ("PostToolUse", "Agent", {"model": "fable"}, "PostToolUse"))
        targets = []
        for label, tool, tool_input, event in forms:
            payload = self._payload(self.sonnet, tool, tool_input, event)
            target = qm.dispatch_target(payload, event)
            targets.append(target)
            with self.subTest(label):
                self._main(self.sonnet, tool, tool_input, event)
                self.assertEqual(seen[-1], target or "sonnet")
        self.assertGreaterEqual(len([t for t in targets if t]), 3, "語料大半沒有目標＝判準空轉")
        self.assertGreaterEqual(len([t for t in targets if not t]), 6, "語料沒有涵蓋退回視窗模型")

    def test_post_tool_use_always_measures_the_window_model(self) -> None:
        """PostToolUse 量的是「這個視窗自己的燃燒」：即使 tool_input 帶別家族 model 也不得改寫
        ——若被誤套目標模型，Fable 視窗的提醒會消失（這裡以「提醒仍有」斷言）。"""
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(self._main(self.fable, "Task", {"model": "sonnet"}, "PostToolUse"), 0)
            said = qg.flush_to_model()
        self.assertIn("停止", said, "PostToolUse 被誤套目標模型 ⇒ Fable 視窗的 halt 提醒消失")


# ═══════════════════════════════════════════════════════════════════════════
# R84：`ConsoleFreeSpawnTest` 的掃描面擴到 `AutoClaude/tools/hooks/**`
# ═══════════════════════════════════════════════════════════════════════════
# 史料搬至 CrossPlatform_R189_SessionGate_Family_Lock_Audit_Evidence.md〈九-F〉§59。
_AUTOCLAUDE_HOOK_NO_WINDOW_DEBT = frozenset({
    ("AutoClaude/tools/hooks/claude_md_freshness.py", "check_snapshot_drift"),
})


def _enclosing_function(src: str, lineno: int) -> str:
    """`lineno` 落在哪一支 `def` 裡（取最內層）。找不到回 `""`。"""
    best = ("", -1)
    for node in ast.walk(ast.parse(src)):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):  # 3.9 相容形態
            end = getattr(node, "end_lineno", node.lineno)
            if node.lineno <= lineno <= end and node.lineno > best[1]:
                best = (node.name, node.lineno)
    return best[0]


class AutoClaudeHookSpawnIsInScopeTest(unittest.TestCase):
    """子專案 hook 的 spawn 也必須不開視窗——它們與根層 hook 是同一種父行程。"""

    @staticmethod
    def _sources() -> dict[str, str]:
        base = _REPO_ROOT / "AutoClaude" / "tools" / "hooks"
        return {f"AutoClaude/tools/hooks/{p.name}": p.read_text(encoding="utf-8")
                for p in sorted(base.glob("*.py"))}

    def _violations(self) -> set[tuple[str, str]]:
        sources = self._sources()
        found = set()
        for problem in no_window_problems(sources):
            where = problem.split("：")[0]
            name, _, lineno = where.rpartition(":")
            found.add((name, _enclosing_function(sources[name], int(lineno))))
        return found

    def test_the_surface_is_not_empty(self) -> None:
        """分母自檢：掃到 0 支檔＝這道鎖靜默歸零（本 repo 判過的形態）。"""
        self.assertGreaterEqual(len(self._sources()), 5, "子專案 hook 掃描面疑似縮小")

    def test_no_unregistered_site_spawns_a_console(self) -> None:
        """新站點一律紅。已登記的存量放行——但只有這一筆。"""
        unregistered = self._violations() - _AUTOCLAUDE_HOOK_NO_WINDOW_DEBT
        self.assertEqual(unregistered, set(),
                         f"子專案 hook 新增了會開視窗的 spawn：{sorted(unregistered)}"
                         "（修法：`creationflags=getattr(subprocess, \"CREATE_NO_WINDOW\", 0)`）")

    def test_the_debt_registry_only_shrinks(self) -> None:
        """棘輪的另一半：登記的每一筆都必須**仍然真的違規**，否則這張表在放行空氣。"""
        stale = _AUTOCLAUDE_HOOK_NO_WINDOW_DEBT - self._violations()
        self.assertEqual(stale, set(),
                         f"這幾筆存量已經修好了，請把它們從登記表刪掉：{sorted(stale)}")

    def test_red_an_injected_flagless_spawn_is_caught(self) -> None:
        """🔴 合成注入：一支沒有旗標的新 hook ⇒ 判準必須指名它。"""
        injected = {"AutoClaude/tools/hooks/zz_new_hook.py":
                    "import subprocess\ndef main():\n    subprocess.run(['git', 'status'])\n"}
        problems = no_window_problems(injected)
        self.assertEqual(len(problems), 1, problems)
        self.assertIn("zz_new_hook.py:3", problems[0])
        self.assertEqual(
            _enclosing_function(injected["AutoClaude/tools/hooks/zz_new_hook.py"], 3), "main")
        # 綠端對照：同一支檔帶上旗標即放行（否則這條鎖鎖的是「有沒有 spawn」）
        self.assertEqual(no_window_problems({"z.py": (
            "import subprocess\ndef main():\n    subprocess.run(['git'], creationflags="
            'getattr(subprocess, "CREATE_NO_WINDOW", 0))\n')}), [])


# ═══════════════════════════════════════════════════════════════════════════
# R84／6C：prepare 帶（85~95%）真的要做準備動作 —— SA-03
# ═══════════════════════════════════════════════════════════════════════════
class QuotaPrepareBandActuallyPreparesTest(unittest.TestCase):
    """WHY 全文搬至 CrossPlatform_Guard_Line_History.md〈R115 round-label-ok
    cbg QuotaPrepareBandActuallyPreparesTest WHY〉節。"""

    def setUp(self) -> None:
        self.tmp = _tmpdir(self, "prepare-band-")
        self.transcript = _write_jsonl(self.tmp / "s.jsonl", [36_000])
        for name, value in (("quota_cache_path", lambda: self.tmp / quota_meter.CACHE_NAME),
                            ("fanout_ledger_path", lambda: self.tmp / "l.d"),
                            ("quota_latch_path", lambda: self.tmp / "latch.json"),
                            *_TRACE_ISOLATION(self)):
            old = getattr(qg, name)
            setattr(qg, name, value)
            self.addCleanup(setattr, qg, name, old)
        self.plans: list[object] = []
        self.err = io.StringIO()

    def _gate_with_spy(self, event: str, tool: str = "Read", pct: float = 86.0, *,
                       reseed: bool = True) -> int:
        if reseed:
            _quota_cache(self.tmp, pct)
        payload = {"hook_event_name": event, "tool_name": tool,
                   "transcript_path": str(self.transcript)}

        def plan_writer(transcript: object) -> str:
            self.plans.append(transcript)
            path = self.tmp / "prepare_plan.md"
            path.write_text("# 可重啟點骨架\n", encoding="utf-8", newline="\n")
            return str(path)

        with contextlib.redirect_stderr(self.err):
            return qg.quota_gate(payload, blocking=guard.BLOCKING_TOOLS,
                                 latch_read=guard.announced_latches,
                                 latch_write=guard.remember_latch,
                                 plan_writer=plan_writer,
                                 waker=guard.arm_quota_wakeup, event=event)

    def test_both_events_speak_and_leave_a_restart_point(self) -> None:
        """射程是**兩個**事件（R83 交棒書只記了 PostToolUse 那一半）；各自要出聲＋落任務書。

        🔴 誠實劃界：`PreToolUse` 只在扇出邊緣被叫 ⇒ `PreToolUse×Read` 86% 仍零位元組
        且**應該是**；那一格由 `PostToolUse` 覆蓋——合起來的性質＝「進了 prepare 帶之後
        **第一次**工具呼叫就出聲並留下可重啟點」。SA-03 紅端全文＝Resume 證據檔 §L-4.28。
        """
        for event, tool in (("PostToolUse", "Read"), ("PreToolUse", "Task")):
            with self.subTest(event=event, tool=tool):
                self.err, self.plans = io.StringIO(), []
                (self.tmp / "latch.json").unlink(missing_ok=True)
                # D22（SD-05）：閂鎖落點已改成 `guard._latch_marker_dir()` 目錄，需一併清。
                shutil.rmtree(guard._latch_marker_dir(self.tmp / "latch.json"),
                             ignore_errors=True)
                rc = self._gate_with_spy(event, tool)
                said = self.err.getvalue()
                self.assertEqual(rc, 0, "prepare 帶擋下了收斂型工具 ⇒ 人連收斂都做不完")
                self.assertGreater(len(said.encode("utf-8")), 0,
                                   f"{event} 在 86% 仍是零位元組 ⇒ 與「額度很健康」同形")
                self.assertIn("準備", said)
                self.assertEqual(len(self.plans), 1, "沒有產出可重啟點任務書骨架")
                self.assertTrue((self.tmp / "prepare_plan.md").is_file())

    def test_pre_tool_use_on_a_convergent_tool_is_still_silent_by_design(self) -> None:
        """對照組（守住上一支那句劃界不是藉口）：`PreToolUse×Read` 必須維持零位元組——
        收斂型工具不受額度節流，這一帶的出聲責任在 `PostToolUse` 那一側。"""
        self.assertEqual(self._gate_with_spy("PreToolUse", "Read"), 0)
        self.assertEqual(self.err.getvalue(), "")
        self.assertEqual(self.plans, [])

    def test_it_speaks_once_per_reset_window_not_once_per_tool_call(self) -> None:
        """去重沿用 halt 那套閂鎖鍵：否則 85% 之後每一次 Read 都 spawn 一支 planner。
        reset 是伺服器給的**絕對**時刻，所以整個視窗只種一次快取；逐次重種會讓
        `now+3600s` 在每次呼叫重算，閂鎖鍵（reset 取到分鐘）跨過整分鐘就換鍵
        （偶發 2≠1 的成因，DEF-200-616）。"""
        _quota_cache(self.tmp, 86.0)
        first = self._gate_with_spy("PostToolUse", reseed=False)
        for _ in range(9):
            self._gate_with_spy("PostToolUse", reseed=False)
        self.assertEqual(first, 0)
        self.assertEqual(len(self.plans), 1,
                         f"prepare 帶寫了 {len(self.plans)} 份任務書 ⇒ spawn 風暴")

    def test_the_latch_follows_the_servers_reset_not_the_wall_clock(self) -> None:
        """與時鐘無關的決定性版本：同一個絕對 reset 重讀快取多次（讀數新舊不同）⇒ 一份任務書；
        reset 換到下一個視窗（差 5 分鐘）⇒ 才會再出一份。"""
        def seed(resets_at: str, age: float) -> None:
            path = _quota_cache(self.tmp, 86.0, age=age)
            body = json.loads(path.read_text(encoding="utf-8"))
            body["axes"][0]["resets_at"] = resets_at
            path.write_text(json.dumps(body), encoding="utf-8", newline="\n")

        window = datetime.now(UTC).astimezone() + timedelta(hours=1)
        for age in (0.0, 5.0, 20.0):
            seed(window.isoformat(), age)
            self._gate_with_spy("PostToolUse", reseed=False)
        self.assertEqual(len(self.plans), 1, "同一個 reset 視窗被當成多個視窗")
        seed((window + timedelta(minutes=5)).isoformat(), 0.0)
        self._gate_with_spy("PostToolUse", reseed=False)
        self.assertEqual(len(self.plans), 2, "新視窗沒有重新武裝")

    def test_the_other_bands_stay_silent(self) -> None:
        """鑑別力：這一段不得把 notice／free 帶也變吵（那會讓守衛被整個關掉）。"""
        for pct in (20.0, 55.0):
            with self.subTest(pct=pct):
                self.err, self.plans = io.StringIO(), []
                (self.tmp / "latch.json").unlink(missing_ok=True)
                self.assertEqual(self._gate_with_spy("PostToolUse", pct=pct), 0)
                self.assertEqual(self.err.getvalue(), "")
                self.assertEqual(self.plans, [])

    def test_red_the_early_return_order_matters(self) -> None:
        """🔴 合成注入：把 prepare 段挪到那道早退**之後** ⇒ `PostToolUse` 一行都到不了。

        這一支守的是位置而不是存在——本缺陷的原形就是「函式對了但沒人叫它」，而
        `if decision.cap is None or event != "PreToolUse": return 0` 對 PostToolUse
        是無條件早退。
        """
        src = (_REPO_ROOT / "tools" / "lib" / "quota_gate.py").read_text(encoding="utf-8")
        body = next(n for n in ast.walk(ast.parse(src))
                    if isinstance(n, ast.FunctionDef) and n.name == "quota_gate").body
        def line_of(pred) -> int:
            return next(n.lineno for n in body if pred(n))
        prepare = line_of(lambda n: "BAND_PREPARE" in ast.dump(n))
        early = line_of(lambda n: isinstance(n, ast.If)
                        and "event !=" in ast.unparse(n.test)
                        and "PreToolUse" in ast.unparse(n.test))
        self.assertLess(prepare, early, "prepare 段落在早退之後 ⇒ PostToolUse 到不了")


# ═══════════════════════════════════════════════════════════════════════════
# R84／6b 第二半：「我現在能派幾個 agent」必須有一個人問得到的出口 —— SA-02／SA-06
# ═══════════════════════════════════════════════════════════════════════════
class QuotaPaceOutletIsReachableTest(unittest.TestCase):
    """🔴 紅端：`quota_policy.py` rc=2 只印用法、`quota_meter.py --from-cache --json`
    全文無 band／cap／pace／recommended、`describe()` 的唯一呼叫端是被擋下時的 stderr
    ⇒ 要拿到那個數字唯一的途徑是**先被守衛擋下**（訴求 6a 在人機面等於不存在）。"""

    def setUp(self) -> None:
        self.tmp = _tmpdir(self, "pace-outlet-")
        for name, value in (("quota_cache_path", lambda: self.tmp / quota_meter.CACHE_NAME),
                            *_TRACE_ISOLATION(self)):
            old = getattr(qg, name)
            setattr(qg, name, value)
            self.addCleanup(setattr, qg, name, old)

    def test_the_one_line_carries_all_five_facts(self) -> None:
        """一行內要有：可派幾個／cap／band／最緊那一軸具名／它距 reset 幾分鐘。"""
        _quota_cache(self.tmp, 35.0, kind="weekly_all", resets_in=99 * 3600,
                     extra=(("nimbus_quill", 0.0, None), ("session", 20.0, 20 * 60)))
        line = RIO.pace_report().splitlines()[2]
        for token in ("可派", "cap=", "band=", "最緊的一條＝", "分鐘"):
            self.assertIn(token, line, f"`--pace` 第一行少了 {token}：{line}")
        # SA-06：binding 必須是**真的在消耗**的那一軸，不是 0%／reset 不明那一個
        self.assertIn("weekly_all", line, f"binding 又指向零消耗的軸：{line}")
        self.assertNotIn("nimbus_quill", line)

    def test_it_reads_the_cache_and_does_not_touch_the_network(self) -> None:
        """🔴 零 token 是硬要求：舵手每次派工前查一次，不能因此付一次額度。"""
        _quota_cache(self.tmp, 35.0)
        calls: list[object] = []
        old = quota_meter.measure_detail
        quota_meter.measure_detail = lambda *a, **k: calls.append(a) or (None, "spy")
        self.addCleanup(setattr, quota_meter, "measure_detail", old)
        self.assertIn("可派", RIO.pace_report())
        self.assertEqual(calls, [], "快取新鮮卻還是去打端點 ⇒ 查一次就花一次")

    def test_an_unusable_cache_costs_at_most_one_measurement_per_ttl(self) -> None:
        """快取不可用時可以補量，但**每 TTL 至多一次**（否則它變成一個成本放大器）。"""
        calls: list[object] = []
        old = quota_meter.measure_detail
        quota_meter.measure_detail = lambda *a, **k: calls.append(a) or (None, "spy")
        self.addCleanup(setattr, quota_meter, "measure_detail", old)
        for _ in range(5):
            RIO.pace_report()
        self.assertEqual(len(calls), 1, f"補量 {len(calls)} 次 ⇒ TTL 名額沒生效")

    def test_the_cli_flag_exists_and_needs_no_transcript(self) -> None:
        """CLI 掛在既有人機入口；且**不依賴逐字稿**——找不到 session 不該連額度都查不到。"""
        args = planner.build_parser().parse_args(["--pace"])
        self.assertTrue(args.pace)
        main_src = ast.unparse(next(
            n for n in ast.walk(ast.parse(
                (_REPO_ROOT / "tools" / "session_resume_planner.py").read_text(
                    encoding="utf-8")))
            if isinstance(n, ast.FunctionDef) and n.name == "main"))
        pace_at = main_src.index("args.pace")
        resolve_at = main_src.index("resolve_transcript")
        self.assertLess(pace_at, resolve_at,
                        "--pace 掛在逐字稿解析之後 ⇒ 找不到 session 的機器上查不到額度")

    def test_it_says_why_an_empty_short_window_still_cannot_be_burned(self) -> None:
        """🔴 R86：「短窗還很空、卻只能派 2 個」時畫面必須自己回答為什麼；同一次呼叫也
        必須落款一列。判準本體＝`quota_criteria.pace_line_problems`。
        史料搬至 CrossPlatform_R189_SessionGate_Family_Lock_Audit_Evidence.md〈九-F〉§60。"""
        signature = ("five_hour", "seven_day")
        qg.burn_ledger_path().write_text(
            qg.quota_pace.row_of("2026-08-12T21:24:00+08:00",
                                 (("five_hour", 1.0), ("seven_day", 74.0)), fp=signature)
            + qg.quota_pace.row_of("2026-08-12T22:16:00+08:00",
                                   (("five_hour", 16.0), ("seven_day", 75.0)), fp=signature),
            encoding="utf-8")
        _quota_cache(self.tmp, 75.0, kind="seven_day", resets_in=72 * 3600,
                     extra=(("five_hour", 16.0, 42 * 60),))
        report = RIO.pace_report()
        self.assertEqual(quota_criteria.pace_line_problems(report), [], report)
        ledger = qg.burn_ledger_path()
        # 🔴 R93：基線由 2（預先落的同指紋歷史列）變成 3——多的那一列才是本次呼叫真的
        # 落款；判準仍是「查了一次只多一列」，不是「檔案恰好一列」。
        self.assertEqual(len(ledger.read_text(encoding="utf-8").splitlines()), 3,
                         "查了一次卻沒有落款 ⇒ 樣本永不累積")
        RIO.pace_report()   # 同一份快取再查一次：不得寫出第二列重複觀測
        self.assertEqual(len(ledger.read_text(encoding="utf-8").splitlines()), 3)

    def test_the_unmeasurable_case_says_so_instead_of_looking_healthy(self) -> None:
        """量不到時**不得**印一個看起來很寬鬆的數字（那正是本 repo 判過的假綠形態）。"""
        old = quota_meter.measure_detail
        quota_meter.measure_detail = lambda *a, **k: (None, "spy")
        self.addCleanup(setattr, quota_meter, "measure_detail", old)
        report = RIO.pace_report()
        self.assertIn("量不到", report, f"量不到卻沒說：{report}")

    # ── R89／`DEF-200-112`：cap=0 的兩型（等得到 reset／只能等人）此前在 `--pace` 上逐字
    # 相同。期望字串向 `reset_horizon_phrase()` 要、不複寫。四格的取捨、雙向注入實測與
    # R89 收尾對第四格期望值的翻面理由＝`CrossPlatform_R89_Closure_Evidence.md`
    def test_the_pace_outlet_tells_a_waitable_halt_from_one_needing_a_human(self) -> None:
        """等不到 reset／等得到／free 帶／保險軸撞頂——四型各自說對。"""
        human = qg.reset_horizon_phrase(qg.QUOTA_BRANCH_ESCALATE, None)
        for name, seed, want, deny in (
            # 🔴 R89：`spend` → `nimbus_quill`（保險軸不進 cap 聚合 ⇒ 拿它構造 halt 測到
            # 的就不再是「halt 兩型分得出來」）；保險軸撞頂本身改由第四格覆蓋。
            ("只能等人", {"pct": 100.0, "kind": "nimbus_quill", "resets_in": None,
                          "extra": (("session", 20.0, 1800),)}, human, None),
            ("等得到", {"pct": 99.0, "kind": "session", "resets_in": 1200}, "⏳", human),
            ("free 帶", {"pct": 35.0, "extra": (("nimbus_quill", 0.0, None),)},
             None, "這道節流"),
            # 🔴 R89 收尾／QA B-3：地板拆掉後 `spend` 不進 cap 聚合 ⇒ 誠實的答案是**一句
            # 節流都不宣稱**（宣告不存在的節流更難看見），故 deny 而非 assert escalate。
            ("保險軸撞頂但訂閱窗健康", {"pct": 100.0, "kind": "spend", "resets_in": None,
                                       "extra": (("session", 20.0, 1800),)},
             None, "這道節流"),
        ):
            with self.subTest(name):
                _quota_cache(self.tmp, **seed)
                report = RIO.pace_report()
                if want:
                    self.assertIn(want, report, f"{name}：{report}")
                if deny:
                    self.assertNotIn(deny, report, f"{name}：{report}")

    def test_pace_line_says_out_loud_when_the_cap_cannot_throttle(self) -> None:
        """DEF-200-198（M198-2）：`cap` 為 None（free 帶）或 ≥ `max_fanout` ＝ 這一格結構上擋不了
        任何扇出，輸出面必須說出口，且帶 `max_fanout` 的值（沒有值可對帳的宣稱不算宣稱）。"""
        fanout = quota_policy.DEFAULT_POLICY.max_fanout
        free = _decision((("session", 20.0, 3600.0),))
        line = qg.pace_line(free, 0, fanout)
        self.assertIn("不擋任何扇出", line, line)
        self.assertIn(f"max_fanout={fanout}", line, "free 臂沒帶 max_fanout 的值")
        # 第二臂：出廠值下不可達，env 把 cap_notice 推到 16 就可達（判準不是死碼）。
        loose = _decision((("session", 55.0, 3600.0),), {"AUTOSDD_QUOTA_CAP_NOTICE": "16"})
        self.assertEqual(loose.cap, fanout, "前提不成立：cap 沒有等於 max_fanout")
        line = qg.pace_line(loose, 0, fanout)
        self.assertIn("等同無節流", line, line)
        self.assertIn(f"max_fanout={fanout}", line, "第二臂沒帶 max_fanout 的值")
        # 對照組：真的在節流的格子兩句都不得出現（否則是替有牙的 cap 說假話）。
        tight = _decision((("session", 75.0, 3600.0),))
        line = qg.pace_line(tight, 0, fanout)
        for phrase in ("不擋任何扇出", "等同無節流"):
            self.assertNotIn(phrase, line, f"cap={tight.cap} 真的在節流卻說「{phrase}」")
        self.assertNotIn("本視窗已用", qg.pace_line(free, 0, fanout), "free 帶不借用節流措辭")
        with self.assertRaises(TypeError, msg="max_fanout 必須必填（同 live 的既有判例）"):
            qg.pace_line(free, 0)  # type: ignore[call-arg]

    def test_the_pace_report_says_the_policy_max_fanout_not_a_constant(self) -> None:
        """呼叫端傳的是**這次載入的 policy** 的 `max_fanout`（`.env` 改了就跟著變），不是寫死值。"""
        _quota_cache(self.tmp, 20.0)
        env = unittest.mock.patch.dict(os.environ, {"AUTOSDD_QUOTA_MAX_FANOUT": "12"})
        env.start()
        self.addCleanup(env.stop)
        self.assertIn("max_fanout=12", RIO.pace_report().splitlines()[2])

    def test_the_pace_report_carries_the_posture_line_read_from_the_cache_path(self) -> None:
        """`posture_line` 搬進人話面之後的接線鎖：快取路徑由 `pace_report` 傳入；讀不出來一律說
        「無 credits fallback」（保守），讀得出來照 posture 欄說話；re-export 與本尊同一個物件。"""
        cache = _quota_cache(self.tmp, 20.0)
        self.assertIn("帳號姿態讀不出來", RIO.pace_report(), "種的快取沒有 posture 欄，應走保守句")
        body = json.loads(cache.read_text(encoding="utf-8"))
        body["posture"] = {"plan_fingerprint": ["five_hour", "seven_day"],
                           "credits_present": True, "fallback_available": True}
        cache.write_text(json.dumps(body), encoding="utf-8", newline="\n")
        report = RIO.pace_report()
        self.assertIn("方案指紋=five_hour+seven_day", report)
        self.assertIn("credits **可用**", report)
        self.assertIs(qg.posture_line, qm.posture_line)


# 沿革已搬至 CrossPlatform_R122_Guard_Prose_Migration.md〈R96／B-3 兩個出口必須說同一句話的立案〉。
class WindowUsageIsToldTheSameWayByBothOutletsTest(unittest.TestCase):
    """節流訊息的 live 欄、`--pace` 的可派數、真閘的 rc——三者對同一份派發帳對帳。"""

    def setUp(self) -> None:
        self.tmp = _tmpdir(self, "window-usage-")
        # 18% context：遠低於 WARN_RATIO ⇒ context 那把尺全程靜默（同 `…WiredToTheBurnPath`）。
        self.transcript = _write_jsonl(self.tmp / "s.jsonl", [36_000])
        for name, value in (("quota_cache_path", lambda: self.tmp / quota_meter.CACHE_NAME),
                            ("fanout_ledger_path", lambda: self.tmp / "ledger.d"),
                            ("quota_latch_path", lambda: self.tmp / "latch.json"),
                            *_TRACE_ISOLATION(self)):
            old = getattr(qg, name)
            setattr(qg, name, value)
            self.addCleanup(setattr, qg, name, old)

    def _seed_dispatches(self, count: int) -> int:
        """種 `count` 筆真的派發（走 production 的 `claim_dispatch`），回真的數回來的量。"""
        now = datetime.now(UTC).astimezone()
        for _ in range(count):
            qg.claim_dispatch(qg.fanout_ledger_path(), now)
        return qg.live_dispatches(qg.fanout_ledger_path(), now)

    def _pre(self, tool: str) -> dict:
        return {"hook_event_name": "PreToolUse", "tool_name": tool,
                "transcript_path": str(self.transcript)}

    def _cap_now(self) -> tuple[int, datetime]:
        now = datetime.now(UTC).astimezone()
        state = qg.read_quota(now, qg.quota_cache_path())
        return quota_policy.decide(state, now, quota_policy.load_policy({})[0]).cap, now

    def test_both_fanout_branches_print_the_window_count_they_were_given(self) -> None:
        """① **渲染面**：`Agent`／`Workflow` 兩支都要把拿到的 `live` 說出來。

        `live=3` 挑選理由的沿革全文搬至 CrossPlatform_R151_Guard_Prose_Migration.md
        〈WindowUsageIsToldTheSameWayByBothOutletsTest〉節。
        """
        decision = _decision((("session", 88.0, 3600.0),))
        self.assertNotIn(decision.cap, (0, 3),
                         f"cap={decision.cap} 與挑的 live 撞號 ⇒ 本條分不出印的是哪一個數字")
        for tool in ("Agent", "Workflow"):
            with self.subTest(tool=tool):
                text = qg.quota_throttle_message(decision, tool, 3,
                                                 datetime.now(UTC).astimezone())
                self.assertIn("本視窗已用 3 次", text,
                              f"{tool} 分支沒把拿到的視窗用量說出來：{text}")

    def test_the_blocked_workflow_message_counts_the_real_ledger(self) -> None:
        """② **呼叫點**：走真的閘，訊息裡那個 N 必須等於當下 `live_dispatches()`。

        紅端逐字（R96 落地前，Workflow 分支傳字面 `0` 的缺陷）沿革全文搬至
        CrossPlatform_R151_Guard_Prose_Migration.md
        〈WindowUsageIsToldTheSameWayByBothOutletsTest〉節。
        """
        _quota_cache(self.tmp, 75.0, kind="session", resets_in=2 * 3600)
        live = self._seed_dispatches(3)
        self.assertEqual(live, 3, "派發帳沒種進去 ⇒ 下面那個相等會退化成 0==0 的恆真")
        err = _capture_stderr(
            lambda: self.assertEqual(_gate(self._pre("Workflow")), 2,
                                     "Workflow 在收斂帶沒被擋 ⇒ 本條的前提不成立"),
            self.tmp)
        self.assertIn(f"本視窗已用 {live} 次", err, err)
        self.assertNotIn("本視窗已用 0 次", err,
                         "呼叫點又把 live 寫死成 0 ⇒ 訊息裡混了一句假話")

    def test_a_full_window_reads_as_zero_on_both_sides(self) -> None:
        """③ **跨層對帳**：同一份帳、同一份快取，兩個出口不得說出不同的話。

        紅端（主控本輪實測，`--pace` 與守衛同一刻說出不同數字）沿革全文搬至
        CrossPlatform_R151_Guard_Prose_Migration.md
        〈WindowUsageIsToldTheSameWayByBothOutletsTest〉節。
        """
        _quota_cache(self.tmp, 75.0, kind="session", resets_in=2 * 3600)
        cap, _now = self._cap_now()
        self.assertTrue(cap, f"cap={cap} ⇒ 這一條要的「視窗剛好用滿」構造不出來")
        self.assertEqual(self._seed_dispatches(cap), cap, "派發帳沒種滿")
        line = RIO.pace_report().splitlines()[2]
        self.assertIn("現在可派 0 個", line, f"視窗已用滿，`--pace` 卻還在報可派：{line}")
        self.assertIn(f"cap={cap}", line, "cap 這個原始值不見了 ⇒ 「cap 很寬但視窗滿了」"
                                          "與「cap 本來就是 0」在畫面上同形")
        self.assertIn(f"本視窗已用 {cap} 次", line, f"live 這個原始值不見了：{line}")
        # 另一半：同一份帳下真的派一個 `Agent` 必須被擋——兩個出口這才算對得上。
        err = _capture_stderr(
            lambda: self.assertEqual(_gate(self._pre("Agent")), 2,
                                     "`--pace` 說可派 0，守衛卻放行 ⇒ 兩個出口說不同話"),
            self.tmp)
        self.assertIn(f"本視窗已用 {cap} 次", err, err)

    def test_an_empty_window_is_paced_by_the_recommendation_not_by_the_raw_cap(self) -> None:
        """④ **公式面**：畫面數字＝`min(rec, cap−live)`，既不是 `rec` 也不是 `cap−live`。

        沿革已搬至 CrossPlatform_R122_Guard_Prose_Migration.md
        〈test_an_empty_window_is_paced_by_the_recommendation_not_by_the_raw_cap 兩格設計〉。
        """
        decision = _decision((("session", 55.0, 3600.0),))
        cap, rec = decision.cap, decision.recommended_fanout
        self.assertIsNotNone(cap, "notice 帶的 cap 變成不設限 ⇒ 本條的前提不成立")
        self.assertGreater(cap, rec, f"cap={cap} rec={rec}：cap 不大於 rec ⇒ 「純差值」"
                                     "與「min」在第一格重合，本條分不出它們")
        self.assertGreaterEqual(rec, 2, f"rec={rec}：第二格要的 `rec − 1 >= 1` 構造不出來")
        fanout = quota_policy.DEFAULT_POLICY.max_fanout
        empty = qg.pace_line(decision, 0, fanout)
        self.assertIn(f"現在可派 {rec} 個", empty,
                      f"視窗還空著時印的不是配速建議 {rec}：{empty}")
        self.assertNotIn(f"現在可派 {cap} 個", empty,
                         f"視窗還空著時印了裸 cap {cap}＝把畫面數字放大到守衛之上：{empty}")
        live = cap - (rec - 1)
        partial = qg.pace_line(decision, live, fanout)
        self.assertIn(f"現在可派 {rec - 1} 個", partial,
                      f"視窗剩餘（{rec - 1}）已低於配速建議（{rec}），印的卻不是剩餘："
                      f"{partial}")
        self.assertIn(f"本視窗已用 {live} 次", partial,
                      f"live 這個原始值不見了 ⇒ 上一格斷言可能是被別的數字滿足的：{partial}")

    def test_a_free_band_keeps_its_own_wording(self) -> None:
        """對照組：free 帶沒有滾動視窗預算（閘對 `cap is None` 直接早退、連帳都不記）
        ⇒ 印一個 `cap − live` 就是替一道不存在的節流編數字。措辭必須逐字維持舊樣。"""
        free = _decision((("session", 20.0, 3600.0),))
        self.assertIsNone(free.cap, "free 帶的 cap 不是 None ⇒ 本對照組的前提不成立")
        line = qg.pace_line(free, 7, quota_policy.DEFAULT_POLICY.max_fanout)
        self.assertIn("cap=不設限", line)
        self.assertNotIn("本視窗已用", line, f"free 帶印出了一道不存在的節流：{line}")


class PaceAutoDerivesActiveModelTest(unittest.TestCase):
    """DEF-200-420：`--pace` 沒給 `--model` 時，此前一律 `active_model=None` ⇒
    模型分軌軸（`weekly_scoped` 等）恆被排除出 cap 聚合，即使逐字稿真的跑過那個模型。
    史料搬至 CrossPlatform_Guard_Line_History_2.md〈R190 收尾棒〉§7。 round-label-ok"""

    def setUp(self) -> None:
        self.tmp = _tmpdir(self, "pace-automodel-")
        for name, value in (("quota_cache_path", lambda: self.tmp / quota_meter.CACHE_NAME),
                            ("fanout_ledger_path", lambda: self.tmp / "ledger.d"),
                            ("quota_latch_path", lambda: self.tmp / "latch.json"),
                            *_TRACE_ISOLATION(self)):
            old = getattr(qg, name)
            setattr(qg, name, value)
            self.addCleanup(setattr, qg, name, old)
        # 寬鬆軸：不命中時應該是它決定 cap，不是 halt（同型見 :11078）。
        _quota_cache(self.tmp, None, extra=(("session", 5.0, 3600.0),
                                            ("weekly_scoped", 40.0, 60.0)),
                     scope_models={"weekly_scoped": "Fable"})
        # 逐字稿沒有模型時 `active_model_of` 會退讀 feed：feed 目錄導向 tmp，不讀真實 home。
        feed_env = unittest.mock.patch.dict(
            os.environ, {guard.CONTEXT_FEED_DIR_ENV: str(self.tmp)}, clear=False)
        feed_env.start()
        self.addCleanup(feed_env.stop)

    def _pace(self, argv: list[str]) -> str:
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(io.StringIO()):
            rc = planner.main(argv)
        self.assertEqual(rc, 0, buf.getvalue())
        return buf.getvalue()

    def test_pace_without_model_matches_the_explicit_fable_flag(self) -> None:
        ts = _write_jsonl(self.tmp / "fable.jsonl", [36_000], model="claude-fable-5-1")
        auto = self._pace(["--pace", "--transcript", str(ts)])
        explicit = self._pace(["--pace", "--model", "fable", "--transcript", str(ts)])
        self.assertNotIn("model-scoped-excluded", auto,
                         f"weekly_scoped 軸仍被排除 ⇒ 自動推導沒接上：{auto}")
        # 只比判定四欄（`cap=… recommended=… band=… binding=…`）：整段輸出（連 `⇒` 那一行
        # 都是逐軸片語接 tail）含「剩 N 分鐘」，兩次呼叫相隔數秒就可能跨分鐘邊界而假紅；
        # 判定值才是本格要釘的東西。
        verdict = lambda text: re.findall(  # noqa: E731
            r"⇒ cap=\S+ recommended=\S+ band=\S+ binding=\S+", text)
        self.assertTrue(verdict(auto), f"找不到判定摘要：{auto}")
        self.assertEqual(verdict(auto), verdict(explicit),
                         "同一份逐字稿，自動推導與顯式 --model fable 說出不同的判定")

    def test_explicit_model_overrides_a_different_transcript_model(self) -> None:
        ts = _write_jsonl(self.tmp / "sonnet.jsonl", [36_000], model="claude-sonnet-5")
        auto = self._pace(["--pace", "--transcript", str(ts)])
        overridden = self._pace(["--pace", "--model", "fable", "--transcript", str(ts)])
        self.assertIn("model-scoped-excluded", auto,
                      f"逐字稿跑的是 sonnet，沒有顯式 --model 卻沒排除 weekly_scoped：{auto}")
        self.assertNotIn("model-scoped-excluded", overridden,
                         "顯式 --model fable 沒能覆蓋逐字稿裡的 sonnet")

    def test_a_modelless_transcript_still_excludes_the_axis(self) -> None:
        """防呆鎖：逐字稿沒有任何 assistant/model 記錄時行為不變（不得誤判成命中）。"""
        ts = self.tmp / "nomodel.jsonl"
        ts.write_text('{"type":"user","message":{"role":"user"}}\n',
                     encoding="utf-8", newline="\n")
        out = self._pace(["--pace", "--transcript", str(ts)])
        self.assertIn("model-scoped-excluded", out, out)

    def test_pace_on_a_fresh_window_takes_the_model_from_the_feed(self) -> None:
        """新視窗首輪：逐字稿還沒有 assistant 記錄，模型只有 status line feed 知道。此前
        `--pace` 在這個狀態排除模型軸、印出比守衛寬鬆的 cap，等第一則回應落盤後 hook 才收緊。"""
        ts = _write_jsonl(self.tmp / "sess-harness.jsonl", [])
        _write_feed(self.tmp, {**_FEED_SAMPLE, "context_window": {
            **_FEED_SAMPLE["context_window"], "current_usage": None}})
        auto = self._pace(["--pace", "--transcript", str(ts)])
        explicit = self._pace(["--pace", "--model", "fable", "--transcript", str(ts)])
        self.assertNotIn("model-scoped-excluded", auto, f"新視窗仍排除模型軸 ⇒ 沒讀到 feed：{auto}")
        verdict = lambda text: re.findall(  # noqa: E731
            r"⇒ cap=\S+ recommended=\S+ band=\S+ binding=\S+", text)
        self.assertTrue(verdict(auto), f"找不到判定摘要：{auto}")
        self.assertEqual(verdict(auto), verdict(explicit),
                         "新視窗的自動推導與顯式 --model fable 說出不同的判定")

    def test_pace_follows_the_env_session_and_names_the_source_on_stderr(self) -> None:
        """DEF-200-431：不帶 `--transcript`／`--session-id` 時，`--pace` 的模型跟環境變數的視窗走、
        不被較新的別人劫持（此前 cap 偏寬）。來源行走 stderr，stdout 的四欄判定契約不動。"""
        mine = _write_jsonl(self.tmp / "sid-mine.jsonl", [36_000], model="claude-fable-5-1")
        other = _write_jsonl(self.tmp / "sid-other.jsonl", [36_000], model="claude-sonnet-5")
        now = time.time()
        os.utime(mine, (now - 600, now - 600))  # 本視窗的較舊
        os.utime(other, (now, now))  # 別的視窗較新＝「最後修改」
        env = unittest.mock.patch.dict(os.environ, {}, clear=False)
        env.start()
        self.addCleanup(env.stop)
        os.environ[harness_feed.SESSION_ID_ENV] = "sid-mine"
        out, err = io.StringIO(), io.StringIO()
        with unittest.mock.patch.object(planner, "project_transcript_dir", return_value=self.tmp), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            rc = planner.main(["--pace"])
        self.assertEqual(rc, 0, out.getvalue())
        self.assertNotIn("model-scoped-excluded", out.getvalue(), "讀到別的視窗的 sonnet ⇒ 被劫持")
        verdict = lambda text: re.findall(  # noqa: E731
            r"⇒ cap=\S+ recommended=\S+ band=\S+ binding=\S+", text)
        explicit = self._pace(["--pace", "--transcript", str(mine)])
        self.assertTrue(verdict(out.getvalue()), out.getvalue())
        self.assertEqual(verdict(out.getvalue()), verdict(explicit))
        self.assertIn(f"session 來源＝{harness_feed.SOURCE_ENV}（sid=sid-mine）", err.getvalue())
        self.assertNotIn("session 來源", out.getvalue(), "來源行不得進 stdout")


# 沿革已搬至 CrossPlatform_R122_Guard_Prose_Migration.md〈DEF-200-169 滾動視窗剩餘秒數的立案〉。
class FanoutWindowRemainingSecondsTest(unittest.TestCase):
    """派發帳最舊那一筆 → 視窗剩餘秒；三態渲染；`--pace` 真的印得出來。"""

    def setUp(self) -> None:
        self.tmp = _tmpdir(self, "fanout-window-")
        # 🔴 `now` 截到整秒：目錄項名字只到毫秒，帶微秒的 `now` 會讓 `int()` 截斷在 ±1 秒
        # 之間漂 ⇒ 斷言變 flaky，而 flaky 的鎖最後一定被刪掉（本 repo 既有判例）。
        self.now = datetime.now(UTC).astimezone().replace(microsecond=0)
        for name, value in (("quota_cache_path", lambda: self.tmp / quota_meter.CACHE_NAME),
                            ("fanout_ledger_path", lambda: self.tmp / "ledger.d"),
                            ("quota_latch_path", lambda: self.tmp / "latch.json"),
                            *_TRACE_ISOLATION(self)):
            old = getattr(qg, name)
            setattr(qg, name, value)
            self.addCleanup(setattr, qg, name, old)

    def _seed(self, *ages: int) -> Path:
        """走 production 的 `claim_dispatch()` 種幾筆派發，每筆各自幾秒前。"""
        root = qg.fanout_ledger_path()
        for age in ages:
            self.assertIsNotNone(
                qg.claim_dispatch(root, self.now - timedelta(seconds=age)),
                f"派發帳種不進去（age={age}）⇒ 底下的斷言會退化成在空帳上恆真")
        return root

    def test_the_countdown_anchors_on_the_oldest_dispatch_not_the_newest(self) -> None:
        """① **推算面**：剩餘秒＝`window −` 最舊那一筆的年齡，不是最新那一筆。

        三筆年齡（163／100／40）刻意互不相同且都在視窗內：錨點取錯成最新那一筆會得到
        260、取成中間那筆會得到 200，三個答案兩兩不同 ⇒ 這一格分得出來。若只種一筆，
        「最舊」與「最新」是同一個東西，判準會靜默失去鑑別力。
        """
        root = self._seed(163, 100, 40)
        self.assertEqual(qg.live_dispatches(root, self.now), 3,
                         "三筆沒有全部落在視窗內 ⇒ 本條的前提不成立")
        self.assertEqual(qg.fanout_window_left(root, self.now), (137, 163),
                         "剩餘秒沒有錨在最舊那一筆上（錨成最新會是 260）")

    def test_the_clock_is_injected_so_the_countdown_is_reproducible(self) -> None:
        """② **時鐘面**：同一份帳、兩個不同的 `now` 必須給出兩個不同的答案。

        紅端形態：實作若自己去叫 `datetime.now()`／`time.time()`，這兩格會回**同一個**
        答案（帳沒動、真實時鐘在兩次呼叫之間幾乎沒走）⇒ 第二個 `assertEqual` 當場紅。
        這是「時間可注入」這件事唯一測得到的形狀——它同時也是這支函式能被重現測試的前提。
        """
        root = self._seed(163)
        self.assertEqual(qg.fanout_window_left(root, self.now), (137, 163))
        later = self.now + timedelta(seconds=60)
        self.assertEqual(qg.fanout_window_left(root, later), (77, 223),
                         "`now` 往後推 60 秒，剩餘秒卻沒跟著少 60 ⇒ 實作在讀真實時鐘")

    def test_an_empty_ledger_says_the_window_is_empty_instead_of_zero_seconds(self) -> None:
        """③ **空帳邊界**：帳上一筆都沒有時**不得**印 `剩 0 秒`。
        史料搬至 CrossPlatform_R189_SessionGate_Family_Lock_Audit_Evidence.md〈九-F〉§61。"""
        root = qg.fanout_ledger_path()
        self.assertFalse(root.exists(), "帳目錄已存在 ⇒ 這一格測不到「目錄還沒建」那一支")
        self.assertEqual(qg.fanout_window_left(root, self.now), (None, None))
        line = qg.fanout_window_line((None, None), 0, qg.FANOUT_WINDOW_SECONDS)
        self.assertIn("視窗全空", line, f"空帳沒說自己是空的：{line}")
        self.assertNotIn("剩 0 秒", line,
                         f"空帳印成「剩 0 秒」⇒ 讀起來像視窗滿了正要放行，方向相反：{line}")

    def test_an_entry_past_the_window_neither_holds_it_open_nor_anchors_it(self) -> None:
        """④ **超期邊界**：年齡已超過 `window` 的目錄項不算數，兩格分開驗。
        史料搬至 CrossPlatform_R189_SessionGate_Family_Lock_Audit_Evidence.md〈九-F〉§62。"""
        stale = qg.FANOUT_WINDOW_SECONDS + 50
        root = self._seed(stale)
        self.assertEqual(qg.fanout_window_left(root, self.now), (None, None),
                         f"{stale}s 前那一筆早該滾出 {qg.FANOUT_WINDOW_SECONDS}s 視窗了")
        self.assertEqual(qg.live_dispatches(root, self.now), 0,
                         "超期那筆還被算成 live ⇒ 兩個出口對同一把 floor 說不同話")
        root = self._seed(stale, 120, 30)
        self.assertEqual(qg.fanout_window_left(root, self.now), (180, 120),
                         "錨點被超期那一筆搶走 ⇒ 會印出「剩 0 秒」這句假話")

    def test_an_unreachable_ledger_is_not_reported_as_an_empty_window(self) -> None:
        """⑤ **三態面**：「帳讀不到」與「視窗全空」不得同形。

        `quota_ledger` 是 try/except 降級成 `None` 的能力提供者（見 `quota_gate` 檔頭）。
        把那一支折進「視窗全空」就是把一個 fail-open 講成一句好消息——同本 repo 對
        「量不到 ≠ 量到零」的既有判準（`posture_line()`／`note_degraded()` 同族）。
        """
        old = qg.quota_ledger
        qg.quota_ledger = None
        self.addCleanup(setattr, qg, "quota_ledger", old)
        self.assertIsNone(qg.fanout_window_left(qg.fanout_ledger_path(), self.now),
                          "帳本原語不可達卻回了一個看起來像量到的答案")
        line = qg.fanout_window_line(None, 0, qg.FANOUT_WINDOW_SECONDS)
        self.assertIn("量不到", line, f"讀不到帳卻沒說：{line}")
        self.assertNotIn("視窗全空", line,
                         f"「帳讀不到」講成「視窗全空」＝把 fail-open 講成好消息：{line}")

    def test_the_pace_outlet_actually_prints_the_window_line(self) -> None:
        """⑥ **接電面**：函式對了但沒人叫它，是本 repo 反覆記載的形態（M10）。

        ①~⑤ 全部直接呼叫那兩支函式 ⇒ 把 `pace_report()` 裡那一行整段刪掉，五條都還是
        綠的。這一條走真的 `--pace` 全文，並順帶釘住既有鎖的前提：新那一行**不得**擠到
        第一行去（`test_the_one_line_carries_all_five_facts` 讀的是 `splitlines()[0]`）。
        """
        _quota_cache(self.tmp, 75.0, kind="session", resets_in=2 * 3600)
        self._seed(163, 40)
        report = RIO.pace_report(self.now)
        self.assertIn("扇出視窗：剩 137 秒", report, f"`--pace` 沒印視窗剩餘秒：{report}")
        self.assertIn("帳上 2 筆", report, f"帳上筆數不見了：{report}")
        self.assertIn("最舊 163 秒前", report, f"最舊那一筆的年齡不見了：{report}")
        self.assertIn("可派", report.splitlines()[2],  # QVD C3：首行＝判決行、第二行＝理由
                      "新那一行擠掉了第一行 ⇒ 既有的「一行五項事實」鎖會被連帶打紅")


# ═══════════════════════════════════════════════════════════════════════════
# R91：75% 提示走不走得到**模型**（`.claude/hooks/context_budget_guard.py` 的 WARN 分支
# ＋ `tools/lib/platform_utils.py` 的單一發射口）
# ═══════════════════════════════════════════════════════════════════════════
def _emitted(stdout: str) -> list[dict]:
    """把 hook 的 stdout 解析成 `hookSpecificOutput` 清單（非 JSON 行一律忽略）。"""
    out: list[dict] = []
    for line in stdout.splitlines():
        if not line.startswith("{"):
            continue
        out.append(json.loads(line)["hookSpecificOutput"])
    return out


class ContextWarnReachesTheModelTest(unittest.TestCase):
    """WHY 全文搬至 CrossPlatform_Guard_Line_History.md〈R115 round-label-ok
    cbg ContextWarnReachesTheModelTest WHY〉節。"""

    def _tmp(self, name: str) -> Path:
        root = _tmpdir(self, f"r91-emit-{name}-")
        return root

    def test_the_signal_declares_the_event_it_was_actually_called_from(self) -> None:
        """兩個事件各一組（各自獨立的暫存 ⇒ per-source TTL 閂鎖不互相吃掉）。

        用「額度量不到」那一軸取樣，是因為它是**唯一**兩個事件都到得了的發言者
        （context warn 只在 PostToolUse 出聲，PreToolUse 走 `block_verdict` 靜默）——
        而事件名的正確性住在共用發射口裡，兩軸共用同一個風險。
        """
        for event, tool in (("PostToolUse", "Read"), ("PreToolUse", "Agent")):
            with self.subTest(event=event):
                tmp = self._tmp(event.lower())
                payload = {"hook_event_name": event, "tool_name": tool,
                           "transcript_path": str(_write_jsonl(tmp / "s.jsonl", [30_000]))}
                _rc, _err, out = _run_hook3(payload, tmp)
                events = [o["hookEventName"] for o in _emitted(out)]
                self.assertTrue(events, f"{event}：一則都沒送進模型 context")
                self.assertEqual(set(events), {event},
                                 "事件名沒跟著 payload 走 ⇒ CC 會把整段 additionalContext 丟掉")

    def test_two_speakers_in_one_process_share_one_json_object(self) -> None:
        """🔴 本案最大的新風險：額度降級（TTL 180s／per source）與 context warn
        （per tier/window）**可以在同一次 hook 呼叫裡同時開火**。各自 `print` 一份就是
        兩個相接的 JSON 物件 ⇒ 實測模型兩則都收不到。故判準是「**恰好一個**物件」。
        """
        tmp = self._tmp("dual")
        env = _isolated_env(tmp)
        env["AUTOSDD_CONTEXT_WINDOW"] = "200000"   # 釘死分母：本組量的是送達形態不是判分母
        payload = json.dumps({
            "hook_event_name": "PostToolUse", "tool_name": "Read",
            "transcript_path": str(_write_jsonl(tmp / "s.jsonl", [170_000]))})
        proc = subprocess.run([sys.executable, str(_HOOK)], input=payload, env=env,
                              capture_output=True, encoding="utf-8", errors="replace",
                              timeout=180, check=False)
        objs = _emitted(proc.stdout)
        self.assertEqual(len(objs), 1,
                         f"stdout 上有 {len(objs)} 個 JSON 物件（必須恰好 1）：{proc.stdout[:400]}")
        body = objs[0]["additionalContext"]
        self.assertIn("context 水位 85.0%", body, "context 那一則沒併進來")
        self.assertIn("額度水位", body, "額度那一則沒併進來 ⇒ 併入邏輯只留了最後一個發言者")

    def test_the_signal_hatch_falls_back_to_the_old_stderr_only_shape(self) -> None:
        """`AUTOSDD_CONTEXT_SIGNAL_OFF` 只關**送達形態**：stdout 沒了、stderr 一字不少。

        成對寫（開／關）才證得出這個旗標真的接上了——只驗「設了就沒 stdout」時，
        一個從頭到尾就不發 stdout 的實作也會通過。
        """
        for off, want_stdout in ((None, True), ("1", False)):
            with self.subTest(off=off):
                tmp = self._tmp(f"hatch-{off}")
                env = _isolated_env(tmp)
                env["AUTOSDD_CONTEXT_WINDOW"] = "200000"
                if off:
                    env["AUTOSDD_CONTEXT_SIGNAL_OFF"] = off
                payload = json.dumps({
                    "hook_event_name": "PostToolUse", "tool_name": "Read",
                    "transcript_path": str(_write_jsonl(tmp / "s.jsonl", [170_000]))})
                proc = subprocess.run([sys.executable, str(_HOOK)], input=payload, env=env,
                                      capture_output=True, encoding="utf-8",
                                      errors="replace", timeout=180, check=False)
                bodies = [o["additionalContext"] for o in _emitted(proc.stdout)]
                got = any("context 水位" in b for b in bodies)
                self.assertEqual(got, want_stdout, f"stdout={proc.stdout[:300]}")
                self.assertIn("context 水位 85.0%", proc.stderr,
                              "stderr 那一半被一起關掉了——本旗標只准關送達形態")


class WarnBandLatchTest(unittest.TestCase):
    """🔴 M2：warn 帶（R92 起 84~94%）的**取樣**與**閂鎖**是兩件事，故拆成兩條、名字各自誠實。

    （原稿同 session 四樣本＝同一把閂鎖鑰匙的假綠，逐字敘事見證據檔 §I-5。）
    """

    def setUp(self) -> None:
        self.tmp = _tmpdir(self, "r91-warnband-")
        _quota_cache(self.tmp, 20.0)   # free 帶 ⇒ 額度軸全程靜默，stdout 只會有 context 那一則

    def _run(self, used: int, name: str) -> str:
        env = _isolated_env(self.tmp)
        env["AUTOSDD_CONTEXT_WINDOW"] = "100000"
        payload = json.dumps({
            "hook_event_name": "PostToolUse", "tool_name": "Read",
            "transcript_path": str(_write_jsonl(self.tmp / name, [used]))})
        proc = subprocess.run([sys.executable, str(_HOOK)], input=payload, env=env,
                              capture_output=True, encoding="utf-8", errors="replace",
                              timeout=180, check=False)
        return proc.stdout

    def test_every_sample_in_the_warn_band_reaches_the_model(self) -> None:
        """整條帶都要有訊號（每個樣本各自 fresh session）——守的是 `tier_of()` 無縫。"""
        for pct in (84, 87, 90, 93):
            with self.subTest(pct=pct):
                out = self._run(pct * 1000, f"s{pct}.jsonl")
                bodies = [o["additionalContext"] for o in _emitted(out)]
                self.assertTrue(any(f"{pct}.0%" in b for b in bodies),
                                f"{pct}% 沒有進到模型 context：{out[:300]}")

    def test_a_single_session_climbing_the_warn_band_speaks_exactly_once(self) -> None:
        """🔴 **把現行行為釘成契約**：同一 session 由 84% 爬到 93% 只出聲**一次**
        （閂鎖鍵＝(tier, window)；每次都出聲的守衛會被整個關掉）。
        史料搬至 CrossPlatform_Guard_Line_History_2.md〈R190 收尾棒〉§8。 round-label-ok"""
        spoke = [pct for pct in (84, 87, 90, 93)
                 if any("水位" in o["additionalContext"]
                        for o in _emitted(self._run(pct * 1000, "climb.jsonl")))]
        self.assertEqual(spoke, [84], f"同一 session 的警告次數不是 1：{spoke}")


class WarnGuidanceFollowsTheQuotaBandTest(unittest.TestCase):
    """🔴 PRD 前置條件（不可省的那一半）：§4.3 壓縮觸發是三個 AND，hook 原本只實作
    `K_ctx` 那一條；訊息換上模型通道後高額度勸壓縮就會**真的被執行**（PRD §0 第 1 條
    阻斷級）⇒ 分流與換通道必須同一個 commit。完整立案敘事見證據檔 §I-7（R92 搬出）。
    """

    def setUp(self) -> None:
        self.tmp = _tmpdir(self, "r91-drain-")

    def _guidance(self, quota_pct: float | None) -> str:
        if quota_pct is not None:
            _quota_cache(self.tmp, quota_pct)
        env = _isolated_env(self.tmp)
        env["AUTOSDD_CONTEXT_WINDOW"] = "100000"
        payload = json.dumps({
            "hook_event_name": "PostToolUse", "tool_name": "Read",
            "transcript_path": str(_write_jsonl(self.tmp / f"q{quota_pct}.jsonl", [87_000]))})
        proc = subprocess.run([sys.executable, str(_HOOK)], input=payload, env=env,
                              capture_output=True, encoding="utf-8", errors="replace",
                              timeout=180, check=False)
        bodies = [o["additionalContext"] for o in _emitted(proc.stdout)]
        hit = [b for b in bodies if "context 水位 87.0%" in b]
        self.assertTrue(hit, f"87% 的 context 提示沒送出：{proc.stdout[:300]}｜{proc.stderr[:300]}")
        return hit[0]

    def test_a_drained_account_is_told_to_hand_off_not_to_compact(self) -> None:
        """注入組：context 87% ＋ 額度 90%（prepare 帶＝已越過 PRD `DRAIN_PERCENT`）。"""
        body = self._guidance(90.0)
        self.assertIn("不要 `/compact`", body, "高額度下仍在勸壓縮 ⇒ PRD §0 第 1 條的阻斷級違反")
        self.assertIn("交棒", body, "沒給替代路線＝只擋不指路，那種提示會被無視")
        self.assertNotIn("建議現在跑", body, "同時給了兩個互相矛盾的下一步")

    def test_a_healthy_account_still_gets_the_compact_advice(self) -> None:
        """控制組：不加這一條，上面那條被「永遠都說不要壓縮」的實作也會通過。"""
        body = self._guidance(20.0)
        self.assertIn("機械 autocompact 將於觸發點自動壓縮", body)
        self.assertNotIn("不要 `/compact`", body)

    def test_an_unmeasurable_account_fails_safe_rather_than_assuming_room(self) -> None:
        """🔴 「量不到」不得折進「額度很低」：PRD §0 第 6 條明定遙測失效方向為 fail-safe，
        而 §4.3 的第二個 AND **證不出成立**就不該壓縮（同本 repo「量不到 ≠ 量到零」紀律）。
        """
        body = self._guidance(None)
        self.assertIn("量不到", body)
        self.assertNotIn("機械 autocompact 將於觸發點自動壓縮", body,
                         "沒量到卻宣稱壓縮成本付得起 ⇒ 把推論寫成了已知")


class PrdDrainPercentMapsToTheBandsTest(unittest.TestCase):
    """WHY 全文搬至 CrossPlatform_Guard_Line_History.md〈R115 round-label-ok
    cbg PrdDrainPercentMapsToTheBandsTest WHY〉節。"""

    _PRD = (_REPO_ROOT / "docs" / "01_requirements"
            / "AutoClaude_Token_監控與喚醒機制_PRD_v2.1.md")
    #: PRD §6 的出廠值 ↔ `Policy` 的欄位名。`notice_pct` 刻意沒有對應物：它比 PRD 更早
    #: 開始出聲，方向是收緊 ⇒ 不需要 PRD 授權，也不該假裝 PRD 講過它。
    _PAIRS = (("TOKEN_WARN_PERCENT", "converge_pct"),
              ("TOKEN_DRAIN_PERCENT", "prepare_pct"),
              ("TOKEN_HALT_PERCENT", "halt_pct"))

    def _prd_value(self, key: str) -> float:
        text = self._PRD.read_text(encoding="utf-8")
        found = re.findall(rf"^{key}=(\d+(?:\.\d+)?)", text, re.MULTILINE)
        self.assertEqual(len(found), 1, f"PRD 裡 `{key}` 的出廠值不是恰好一處：{found}")
        return float(found[0])

    def test_the_prd_thresholds_equal_the_policy_defaults(self) -> None:
        for key, field in self._PAIRS:
            with self.subTest(key=key):
                self.assertEqual(self._prd_value(key),
                                 getattr(quota_policy.DEFAULT_POLICY, field),
                                 f"PRD 的 {key} 與 Policy.{field} 已經漂開 ⇒ "
                                 "`DRAINING_BANDS` 那個對映不再成立")

    def test_draining_bands_are_derived_from_the_threshold_not_hand_listed(self) -> None:
        """由 `pct_band()` 掃出「≥ DRAIN 線」的帶別集合，再與 `DRAINING_BANDS` 對帳。

        刻意**推導**而不是複述常數：後者只會證明「我把同一句話寫了兩次」。
        """
        p = quota_policy.DEFAULT_POLICY
        drain = self._prd_value("TOKEN_DRAIN_PERCENT")
        above = {quota_policy.pct_band(x / 10, p)
                 for x in range(int(drain * 10), 1001)}
        below = {quota_policy.pct_band(x / 10, p) for x in range(0, int(drain * 10))}
        self.assertEqual(above, set(qg.DRAINING_BANDS))
        self.assertFalse(below & set(qg.DRAINING_BANDS),
                         "DRAIN 線以下的帶別跑進 DRAINING_BANDS ⇒ 會在額度健康時誤擋壓縮")

    def test_the_three_state_answer_never_folds_unmeasurable_into_no(self) -> None:
        """`draining()` 三態各自可達，且「量不到」不得長得像「額度很低」。"""
        tmp = _tmpdir(self, "r91-draining-")
        # 🔴 三個路徑一起關進沙箱（`TraceIsolationTest` 在守）：`draining()` 今天走不到
        # `note_degraded()`，但「今天走不到」不是隔離；下一次它多一條降級分支時，本測試
        # 就會吃掉 production 那個 180 秒閂鎖，而失效是靜默的。
        with (unittest.mock.patch.object(qg, "quota_cache_path",
                                         lambda: tmp / "autosdd_quota.json"),
              unittest.mock.patch.object(qg, "quota_trace_path",
                                         lambda: tmp / "trace.jsonl"),
              unittest.mock.patch.object(qg, "degraded_stamp_path",
                                         lambda source: tmp / f"stamp-{source}")):
            self.assertEqual(qg.draining(), "unknown", "沒有快取時竟然敢說話")
            _quota_cache(tmp, 90.0)
            self.assertEqual(qg.draining(), "yes")
            _quota_cache(tmp, 20.0)
            self.assertEqual(qg.draining(), "no")

    def test_the_compact_cost_margin_lives_in_policy_and_matches_the_prd(self) -> None:
        """DEF-200-137：邊際常數的家＝`Policy.compact_cost_budget_pp`（PRD §6 出廠值對帳），
        且 PRD §6.1 不變式 6（`< DRAIN − WARN`）由 `load_policy()` 的 live fail-safe 守——
        `.env` 把邊際調到吃掉整個帶時整組退回預設並出聲，不是只有一支靜態測試在看。"""
        p = quota_policy.DEFAULT_POLICY
        self.assertEqual(self._prd_value("COMPACT_COST_BUDGET_PP"), p.compact_cost_budget_pp)
        self.assertLess(p.compact_cost_budget_pp, p.prepare_pct - p.converge_pct,
                        "出廠值自己就違反 PRD §6.1 不變式 6")
        bad, problems = quota_policy.load_policy(
            {"AUTOSDD_QUOTA_COMPACT_COST_BUDGET_PP": str(p.prepare_pct - p.converge_pct)})
        self.assertEqual(bad, quota_policy.DEFAULT_POLICY, "違反不變式 6 卻沒有整組退回預設")
        self.assertTrue(any("不變式 6" in x for x in problems), f"退回預設卻沒出聲：{problems}")
        good, problems = quota_policy.load_policy({"AUTOSDD_QUOTA_COMPACT_COST_BUDGET_PP": "5"})
        self.assertEqual((good.compact_cost_budget_pp, problems), (5.0, []),
                         "合法值必須真的被採用（不然 .env 鍵是裝飾）")

    def test_draining_applies_the_margin_on_the_five_hour_axis_only(self) -> None:
        """DEF-200-137 行為：五小時軸 `pct + 3 > 85` ⇒ `"yes"`（band 仍是 converge）；
        `81.9` ⇒ `"no"`；`session`（文法解不出、靠同 reset 繼承＋kind 字面）同樣套邊際；
        只有週軸 83% ⇒ `"no"`（PRD 的 `U5h` 不是週軸，不套）。"""
        tmp = _tmpdir(self, "r126-drain-margin-")
        with (unittest.mock.patch.object(qg, "quota_cache_path",
                                         lambda: tmp / "autosdd_quota.json"),
              unittest.mock.patch.object(qg, "quota_trace_path",
                                         lambda: tmp / "trace.jsonl"),
              unittest.mock.patch.object(qg, "degraded_stamp_path",
                                         lambda source: tmp / f"stamp-{source}")):
            _quota_cache(tmp, 83.0, kind="five_hour")
            self.assertEqual(qg.draining(), "yes", "(82, 85] 帶內壓縮會推過 DRAIN 線")
            _quota_cache(tmp, 81.9, kind="five_hour")
            self.assertEqual(qg.draining(), "no", "邊際以下仍可壓縮")
            _quota_cache(tmp, 83.0, kind="session")
            self.assertEqual(qg.draining(), "yes", "session 是五小時軸的別名，同樣套邊際")
            _quota_cache(tmp, 83.0, kind="seven_day", resets_in=6 * 24 * 3600.0)
            self.assertEqual(qg.draining(), "no", "週軸不是 PRD 的 U5h，不套 3pp 邊際")
        self.assertFalse(qg.compact_margin_breached((), quota_policy.DEFAULT_POLICY),
                         "沒有任何軸 ⇒ 不發明數字、退回 band-only")


def flush_site_problems(sources: dict[str, str]) -> list[str]:
    """`flush_to_model` 的呼叫站點普查（空＝通過）。純函式，紅綠由注入自證。

    判準：production 面（`.claude/hooks/`＋`tools/lib/`）內對 `flush_to_model()` 的呼叫
    **只准出現在 `atexit.register(...)` 的引數位置**。理由是硬的：一個行程只要 flush 兩次，
    stdout 上就會有兩個相接的 JSON 物件，而那個形態本輪實測會讓**兩則訊息一起消失**。
    `re-export`（`from platform_utils import ... flush_to_model`）不是呼叫，不計。
    """
    problems: list[str] = []
    for rel, text in sorted(sources.items()):
        try:
            tree = ast.parse(text)
        except SyntaxError:  # pragma: no cover - 別人的壞檔不該讓本判準崩
            continue
        registered = {
            id(a) for n in ast.walk(tree) if isinstance(n, ast.Call)
            and getattr(n.func, "attr", "") == "register" for a in n.args}
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            if getattr(node.func, "id", getattr(node.func, "attr", "")) != "flush_to_model":
                continue
            if id(node.func) not in registered:
                problems.append(
                    f"[多重 flush] {rel}:{node.lineno} 直接呼叫 flush_to_model()"
                    "——一個行程 flush 兩次＝stdout 上兩個相接的 JSON 物件，"
                    "實測模型兩則都收不到（比只送一則更糟）")
    return problems


class UnmeasuredConvergesToThePrepareBandTest(unittest.TestCase):
    """WHY 全文搬至 CrossPlatform_Guard_Line_History.md〈R115 round-label-ok
    cbg UnmeasuredConvergesToThePrepareBandTest WHY〉節。"""

    _PRD = PrdDrainPercentMapsToTheBandsTest._PRD
    #: 🔴 PRD 面 ↔ 實作面的**對映登記**（F5）。刻意**不**併進 `_PAIRS`：那張表的消費者
    #: 逐字要求 PRD 側有恰好一個數字字面，而本鍵的 PRD 條文明文「留空＝取實作面出廠值、
    #: 本 PRD 不複寫數字」⇒ 併進去會讓「值的家在實作面」與「表要求 PRD 有值」直接衝突。
    #: 這是同一個判例的**第二種形狀**：登記對映（會漂紅）但值只有一個家。
    _DECLARED = ("TELEMETRY_UNMEASURED_CAP", "degraded_cap")

    def test_f1_unmeasured_converges_to_at_most_the_prepare_cap(self) -> None:
        """F1：`axes == ()` ⇒ `decide().cap ≤ cap_prepare`（對任意 env 輸入都成立）。"""
        p = quota_policy.DEFAULT_POLICY
        for dc in (1, p.cap_prepare, p.cap_converge, 99):
            with self.subTest(degraded_cap=dc):
                d = quota_policy.decide(qg._blank("no-cache"), _NOON,
                                        quota_policy.Policy(degraded_cap=dc))
                self.assertLessEqual(d.cap, p.cap_prepare)
                self.assertGreaterEqual(d.cap, 1, "F3：不得靜默鎖死")

    def test_red_the_shipped_unclamped_form_did_exceed_that_bound(self) -> None:
        """**紅綠自證**：改前的式子（`max(1, degraded_cap)`，無上夾）在出廠值下就破界。"""
        p = quota_policy.Policy(degraded_cap=quota_policy.DEFAULT_POLICY.cap_converge)
        self.assertGreater(max(1, p.degraded_cap), p.cap_prepare,
                           "舊式子若本來就在界內，本項沒有在修任何東西")

    def test_f2_the_band_is_still_unmeasured_and_draining_is_still_unknown(self) -> None:
        """F2 控制組：只動 cap。造假讀數的話 `band` 會變成具體帶別（可觀測的違規）。"""
        d = quota_policy.decide(qg._blank("no-cache"), _NOON, quota_policy.DEFAULT_POLICY)
        self.assertEqual(d.band, quota_policy.BAND_UNMEASURED)
        self.assertEqual(qg.draining(d.band), "unknown")

    def test_f3_a_finite_cap_is_never_zero_outside_halt(self) -> None:
        """F3：`cap is None or cap >= 1 or band == BAND_HALT`（掃 band × horizon）。

        判準形態取 PRD v2.1.9 的訂正版：照原字面「非 halt 一律 ≥1」寫會在 `BAND_FREE`
        那格 `TypeError`（三個 horizon 皆 `None`，而 `None >= 1` 直接炸）。
        """
        p = quota_policy.DEFAULT_POLICY
        for band in (quota_policy.BAND_FREE, quota_policy.BAND_NOTICE,
                     quota_policy.BAND_CONVERGE, quota_policy.BAND_PREPARE,
                     quota_policy.BAND_HALT):
            for horizon in ("near", "mid", "far"):
                with self.subTest(band=band, horizon=horizon):
                    cap = quota_policy._cap_for(band, horizon, p)
                    self.assertTrue(cap is None or cap >= 1
                                    or band == quota_policy.BAND_HALT)

    def test_f4_the_degraded_message_is_computed_not_written(self) -> None:
        """F4：姿態字面**同源**——換掉政策，訊息必須跟著變；且不得出現放行姿態詞。

        🔴 判準刻意不斷言某句特定文案（那只鎖死一句話，改用詞就假紅），而是：
        (a) 注入哨兵政策 ⇒ 訊息裡出現該政策算出來的 cap；(b) cap 有限時，放行姿態
        **詞彙表**一個都不准出現。
        """
        with unittest.mock.patch.object(
                qg, "policy_env", lambda *a, **k: {"AUTOSDD_QUOTA_DEGRADED_CAP": "1"}):
            tight = qg.degraded_posture(_NOON)
        live = qg.degraded_posture(_NOON)
        self.assertIn("1", tight)
        self.assertNotEqual(tight, live, "換了政策訊息沒變 ⇒ 那句話還是寫死的")
        for word in ("不節流", "照常放行", "不設限"):
            self.assertNotIn(word, live, f"cap 有限卻說「{word}」⇒ 姿態字面與致動器相反")

    def test_f5_the_knob_has_exactly_one_home_and_it_is_registered(self) -> None:
        """F5：對映機械登記 ＋ 出廠值滿足 `1 ≤ degraded_cap ≤ cap_prepare` ＋ 只有一個家。"""
        prd_key, attr = self._DECLARED
        text = self._PRD.read_text(encoding="utf-8")
        self.assertEqual(len(re.findall(rf"^{prd_key}=", text, re.MULTILINE)), 1,
                         f"PRD §6 沒有恰好一處宣告 {prd_key} ⇒ 對映的分母不存在")
        value = getattr(quota_policy.DEFAULT_POLICY, attr)
        self.assertGreaterEqual(value, 1)
        self.assertLessEqual(value, quota_policy.DEFAULT_POLICY.cap_prepare,
                             f"出廠值 {value} 破了本節登記的上界 ⇒ 量不到沒換來收緊")
        # 反向：不得同時存在第二個治同一個數字的 env 鍵。
        self.assertEqual([sp.name for sp in quota_policy.ENV_SPEC if sp.attr == attr],
                         ["AUTOSDD_QUOTA_DEGRADED_CAP"])


class SingleEmitterHasOneFlushSiteTest(unittest.TestCase):
    """🔴 `tools/lib/platform_utils.py` 的「一個行程至多發射一份 JSON」保證，靠的是
    **production 只有 `atexit` 這一個 flush 站點**——那件事必須是可查的，不是散文。
    """

    def _sources(self) -> dict[str, str]:
        files = sorted((_REPO_ROOT / ".claude" / "hooks").glob("*.py"))
        files += sorted((_REPO_ROOT / "tools" / "lib").glob("*.py"))
        return {p.relative_to(_REPO_ROOT).as_posix(): p.read_text(encoding="utf-8")
                for p in files}

    def test_the_real_tree_has_no_extra_flush_call(self) -> None:
        self.assertEqual(flush_site_problems(self._sources()), [])

    def test_the_atexit_registration_actually_exists(self) -> None:
        """反向：`atexit.register(flush_to_model)` 不見了 ⇒ 訊息永遠停在緩衝區裡，
        而失效表徵是「什麼都沒說」＝與「水位很低」完全相同。"""
        text = (_REPO_ROOT / "tools" / "lib" / "platform_utils.py").read_text(encoding="utf-8")
        tree = ast.parse(text)
        hits = [n for n in ast.walk(tree) if isinstance(n, ast.Call)
                and getattr(n.func, "attr", "") == "register"
                and any(getattr(a, "id", "") == "flush_to_model" for a in n.args)]
        self.assertEqual(len(hits), 1, "atexit 註冊不是恰好一處 ⇒ 送達保證沒有載體")

    def test_red_a_second_flush_site_is_caught(self) -> None:
        """合成注入（缺陷本體）：多一個直接呼叫就必須紅。"""
        self.assertTrue(flush_site_problems(
            {"fake.py": "import atexit\natexit.register(flush_to_model)\nflush_to_model()\n"}))


class EmitToModelSystemMessageTest(unittest.TestCase):
    """SA-02：`emit_to_model(system_message=)` 讓**人**看得到——頂層 `systemMessage` 與
    `hookSpecificOutput` 並列，仍是一個行程一份 JSON；不給時輸出逐位元組等於修前（HEAD 快照）。"""

    #: 修前（HEAD 933f0b16）對 ("第一則 a", 'second "q"\nline2') 的 stdout，逐位元組。
    _HEAD = ('{"hookSpecificOutput": {"hookEventName": "SessionStart", "additionalContext": '
             '"\\u7b2c\\u4e00\\u5247 a\\nsecond \\"q\\"\\nline2"}}\n')

    def _stdout(self, system_message: object = None) -> str:
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            try:
                qg.emit_to_model("SessionStart", "第一則 a")
                qg.emit_to_model("SessionStart", 'second "q"\nline2', system_message)
            finally:
                qg.flush_to_model()  # 排空，不留給 atexit
        return buf.getvalue()

    def test_without_it_the_bytes_equal_head_and_blank_counts_as_without(self) -> None:
        for blank in (None, "", "   "):
            self.assertEqual(self._stdout(blank), self._HEAD, repr(blank))

    def test_with_it_one_top_level_key_is_added_and_the_rest_is_untouched(self) -> None:
        out = self._stdout("給人看的")
        doc = json.loads(out)  # 單一 JSON 物件＝一個行程一份
        self.assertEqual(doc["systemMessage"], "給人看的")
        self.assertEqual(doc["hookSpecificOutput"], json.loads(self._HEAD)["hookSpecificOutput"])
        self.assertEqual(out.count("\n"), 1)
        self.assertIn("\\u7d66", out, "ensure_ascii=True（約束②）")


class SessionStartTellsTheHumanTest(unittest.TestCase):
    """SA-02／Q4（端到端）：真 hook（子行程、隔離 HOME／快取）在 statusLine 沒裝時，於同一份
    stdout JSON 多一個頂層 `systemMessage`（簡報只進模型 context、人看不到）；裝好的不帶。"""

    def _run(self, tmp: Path, source: str = "startup") -> dict:
        env = _isolated_env(tmp)
        env.pop("CLAUDE_CONFIG_DIR", None)  # 設了就不讀 $HOME/.claude（DEF-200-415）
        env.update(AUTOSDD_QUOTA_CACHE_DIR=str(tmp / "q"), AUTOSDD_TRACE_DIR=str(tmp / "t"))
        body = {"hook_event_name": "SessionStart", "source": source,
                "transcript_path": str(tmp / "sid-human.jsonl")}
        proc = subprocess.run([sys.executable, str(_HOOK)], input=json.dumps(body), env=env,
                              capture_output=True, encoding="utf-8", errors="replace",
                              timeout=180, check=False)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(len(proc.stdout.splitlines()), 1, proc.stdout)  # 一個行程一份 JSON
        return json.loads(proc.stdout)

    def test_missing_statusline_speaks_to_the_human_and_installed_does_not(self) -> None:
        import install_statusline  # noqa: PLC0415 — `tools/` 已在上方 sys.path
        tmp = _tmpdir(self, "sl-human-")
        doc = self._run(tmp)
        self.assertIn("install_statusline.py", doc["systemMessage"])
        self.assertIn("[SDD-CTX-GUARD]", doc["hookSpecificOutput"]["additionalContext"])
        self.assertNotIn("systemMessage", self._run(tmp, "compact"))
        install_statusline.install(tmp)
        self.assertNotIn("systemMessage", self._run(tmp))


class EveryHookEscapeHatchIsDeclaredTest(unittest.TestCase):
    """🔴 R82／C2 的那條路要對**每一個**逃生口成立：`.env` 裡設了卻不生效＝「關掉了」
    與「沒關掉」外觀相同。分母現查 hook 自己宣告的 `*_OFF_ENV` 常數，不寫死清單。
    誠實劃界（git／claim 兩支 hook 的逃生口今天到不了 `.env`＝已知缺口）全文＝
    Resume 證據檔 §L-4.21。
    """

    def test_every_off_switch_this_hook_declares_is_reachable_from_dot_env(self) -> None:
        names = {spec.name for spec in quota_policy.ENV_SPEC}
        declared = {v for k, v in vars(guard).items()
                    if k.endswith("_OFF_ENV") and isinstance(v, str)}
        self.assertTrue(declared, "一個 `*_OFF_ENV` 都抓不到 ⇒ 本判準的錨已經漂掉")
        self.assertEqual(sorted(declared - names), [],
                         "本 hook 宣告的逃生口沒進 ENV_SPEC ⇒ 使用者照 .env.example 設了也關不掉")


class _FenceJobs:
    """圍籠 A 面的假排程後端：`jobs` 由測試在 `run()` 內就地改，模擬「跑到一半真的多了
    一支工作」。`jobs is None` 代表列舉失敗（量不到），與三個真後端 `list_jobs()` 的
    三值語意（`[label…]`／`[]`／`None`）逐字一致，不自創第四種。"""

    name = "fake-carrier"

    def __init__(self, jobs: list[str] | None) -> None:
        self.jobs = jobs
        self.prefixes: list[str] = []

    def list_jobs(self, prefix: str) -> list[str] | None:
        self.prefixes.append(prefix)
        return None if self.jobs is None else list(self.jobs)

    def evidence_hint(self) -> str:
        return "（假後端：本測試不對真載具取證）"


class LeakFenceTest(unittest.TestCase):
    """M-04：`sentinel_lifecycle.leak_fence()` 本身的行為——判死面＝**真排程器工作清單
    的前後差集**，暫存檔差集降級為只印不判的輔助訊號（見該函式 docstring 的誠實劃界）。
    """

    def _fence_backend(self, jobs: list[str] | None) -> _FenceJobs:
        """A 面注入縫。整個類別預設走假後端（`setUp`），理由是量測面而非潔癖：不注入時
        每一支 leak_fence 測試都會真的叩 `launchctl list`／`Get-ScheduledTask`（Windows
        側是每次圍籠兩趟 PowerShell），而真排程器在測試期間的**合法**變動會讓它們間歇
        假紅——會間歇假紅的判死面第一件事就是被整個關掉。"""
        backend = _FenceJobs(jobs)
        patcher = unittest.mock.patch.object(sb, "select", return_value=backend)
        patcher.start()
        self.addCleanup(patcher.stop)
        return backend

    def setUp(self) -> None:
        self._fence_backend([])

    def test_a_job_that_appears_during_the_run_and_stays_reds_the_run(self) -> None:
        """🔴 判死面（M-04 的核心）：真排程器在 `run()` 期間多了一支工作、且**收尾時
        仍然在** ⇒ rc 必須非零，即使 `run()` 自己回 0。這就是 T-f4b 那類「測試真的種下
        排程、沒有人收」的洩漏，而 M-03 版對它結構上零反應（只印暫存檔、rc 不動）。"""
        tmp = _tmpdir(self, "leak-fence-leak-")
        backend = self._fence_backend(["AutoSDD_Sentinel_already_there"])
        leaked = "AutoSDD_Sentinel_T-leak"

        def _fake_run() -> int:
            backend.jobs.append(leaked)
            return 0

        buf = io.StringIO()
        with unittest.mock.patch.object(tempfile, "gettempdir", return_value=str(tmp)), \
                unittest.mock.patch.dict(os.environ, {endurance_env.TRACE_DIR_ENV: str(tmp)}), \
                contextlib.redirect_stderr(buf):
            rc = sentinel_lifecycle.leak_fence(_fake_run)
        self.assertEqual(rc, 1, "測試期間種下、收尾仍在的排程工作沒讓 rc 變非零＝判死面空轉")
        self.assertIn(leaked, buf.getvalue(), "判紅了卻沒點名是哪一支工作洩漏（無從歸因）")
        trace = tmp / sentinel_lifecycle.LEAK_FENCE_LOG_NAME
        record = json.loads(trace.read_text(encoding="utf-8").splitlines()[-1])
        self.assertEqual(record["leaked_jobs"], [leaked])
        self.assertEqual(record["fence_rc"], 1)
        self.assertEqual(backend.prefixes,
                         [sentinel_lifecycle.LEAK_FENCE_JOB_PREFIX] * 2,
                         "前後兩張快照必須都用同一個前綴問同一個載具，否則差集不可比")

    def test_a_job_registered_and_removed_during_the_run_is_not_a_leak(self) -> None:
        """鑑別力（不誤判）：某支測試合法地註冊完又立刻登出 ⇒ 收尾快照裡它已經不在、
        差集為空 ⇒ rc 維持 `run()` 原本的值。判準取「新增**且還在**」而不是「有沒有碰過
        排程器」，正是為了讓這一格結構上不必另寫豁免（豁免清單會腐化，形狀不會）。"""
        tmp = _tmpdir(self, "leak-fence-transient-")
        backend = self._fence_backend(["AutoSDD_Sentinel_already_there"])
        transient = "AutoSDD_Sentinel_T-transient"

        def _fake_run() -> int:
            backend.jobs.append(transient)
            backend.jobs.remove(transient)
            return 0

        with unittest.mock.patch.object(tempfile, "gettempdir", return_value=str(tmp)), \
                unittest.mock.patch.dict(os.environ, {endurance_env.TRACE_DIR_ENV: str(tmp)}), \
                contextlib.redirect_stderr(io.StringIO()):
            rc = sentinel_lifecycle.leak_fence(_fake_run)
        self.assertEqual(rc, 0, "暫時性工作被誤判成洩漏——會誤傷的判死面活不過一輪")

    def _real_session(self, projects: Path, sid: str, offset_seconds: float) -> None:
        """造「真 session」逐字稿：`<projects>/<slug>/<sid>.jsonl`，一筆 assistant 對話記錄
        （時間＝現在＋offset）。"""
        stamp = (datetime.now(UTC) + timedelta(seconds=offset_seconds)).isoformat()
        path = projects / "slug" / f"{sid}.jsonl"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"type": "assistant", "timestamp": stamp, "message": {
            "model": "claude-opus-5", "usage": {"input_tokens": 1}}}) + "\n", encoding="utf-8")

    def _fence_with(self, labels: list[str], projects: Path, tag: str):
        """`run()` 期間種下 `labels`（收尾仍在）；回 `(rc, 痕跡末列, stderr, stdout)`。"""
        tmp = _tmpdir(self, f"leak-fence-{tag}-")
        backend = self._fence_backend([])
        err, out = io.StringIO(), io.StringIO()

        def _fake_run() -> int:
            backend.jobs.extend(labels)
            return 0

        with unittest.mock.patch.object(tempfile, "gettempdir", return_value=str(tmp)), \
                unittest.mock.patch.dict(os.environ, {endurance_env.TRACE_DIR_ENV: str(tmp)}), \
                contextlib.redirect_stderr(err), contextlib.redirect_stdout(out):
            rc = sentinel_lifecycle.leak_fence(_fake_run, projects_dir=projects)
        trace = tmp / sentinel_lifecycle.LEAK_FENCE_LOG_NAME
        record = json.loads(trace.read_text(encoding="utf-8").splitlines()[-1])
        return rc, record, err.getvalue(), out.getvalue()

    def test_a_live_session_arming_mid_run_is_said_but_not_judged_dead(self) -> None:
        """🔴 假陽性修正（2026-11-13 20:48 實證：`rc:0, fence_rc:1`，洩漏清單只有發起全套的
        互動 session 自己的哨兵）：圍籬期間另一個**真** session 合法武裝＝其真實逐字稿在
        圍籬起點之後有對話記錄（`transcript_activity` 的尺）⇒ 只出聲、rc 不動、痕跡另記
        `live_session_jobs`。"""
        projects = _tmpdir(self, "leak-fence-projects-")
        sid = "aaaaaaaa-1111-2222-3333-444444444444"
        label = f"{sentinel_lifecycle.TASK_PREFIX}{sid}"
        self._real_session(projects, sid, +120)
        rc, record, err, out = self._fence_with([label], projects, "live")
        self.assertEqual(rc, 0, "真 session 的合法武裝被判洩漏＝這個判死面會被整個關掉")
        self.assertEqual((record["leaked_jobs"], record["live_session_jobs"], record["fence_rc"]),
                         ([], [label], 0))
        self.assertIn("不判死", out)
        self.assertNotIn("排程洩漏", err)

    def test_a_seeded_fake_job_or_a_stale_transcript_is_still_judged_a_leak(self) -> None:
        """鑑別力（修正不得變成漏洞）：測試種下的假 job（沒有真實逐字稿）、以及真實逐字稿的
        活動全在圍籬起點**之前**的 job，照舊判死；與合法武裝並存時只有假的被點名。"""
        projects = _tmpdir(self, "leak-fence-projects2-")
        live_sid = "bbbbbbbb-1111-2222-3333-444444444444"
        old_sid = "cccccccc-1111-2222-3333-444444444444"
        live = f"{sentinel_lifecycle.TASK_PREFIX}{live_sid}"
        old = f"{sentinel_lifecycle.TASK_PREFIX}{old_sid}"
        fake = f"{sentinel_lifecycle.TASK_PREFIX}T-fake-seeded"
        self._real_session(projects, live_sid, +120)
        self._real_session(projects, old_sid, -3600)
        rc, record, err, _out = self._fence_with([live, old, fake], projects, "mixed")
        self.assertEqual(rc, 1)
        self.assertEqual(sorted(record["leaked_jobs"]), sorted([old, fake]))
        self.assertEqual(record["live_session_jobs"], [live])
        self.assertIn(fake, err)
        self.assertNotIn(live, err, "合法武裝的 session 不得被點名成洩漏")
        rc2, record2, _e, _o = self._fence_with([fake], projects, "fake-only")
        self.assertEqual((rc2, record2["leaked_jobs"]), (1, [fake]))

    def _oi_ledger(self, label: str | None, by: str = "driver:OI-20261120-003",
                   offset_seconds: float = 60) -> Path:
        """造 OI 事件帳本（`tools/lib/sentinel_lifecycle.py::_driver_rearmed` 的判準來源）：
        一列 `ev=drive`、`task=label`、`ts`＝現在＋offset；`label=None`＝空帳。"""
        path = _tmpdir(self, "leak-fence-oi-") / "OpenItems_Event_Ledger.jsonl"
        stamp = (datetime.now(UTC) + timedelta(seconds=offset_seconds)).isoformat()
        row = {"ev": "drive", "id": "OI-20261120-003", "by": by, "ts": stamp, "task": label}
        path.write_text("" if label is None else json.dumps(row) + "\nnot json\n", encoding="utf-8")
        return path

    def _fence_oi(self, labels: list[str], ledger: Path):
        """同 `_fence_with`，但注入 OI 帳本（逐字稿根指向空目錄，排除 session 豁免路徑）。"""
        projects = _tmpdir(self, "leak-fence-oi-projects-")
        tmp = _tmpdir(self, "leak-fence-oi-tmp-")
        backend = self._fence_backend([])
        err, out = io.StringIO(), io.StringIO()

        def _fake_run() -> int:
            backend.jobs.extend(labels)
            return 0

        with unittest.mock.patch.object(tempfile, "gettempdir", return_value=str(tmp)), \
                unittest.mock.patch.dict(os.environ, {endurance_env.TRACE_DIR_ENV: str(tmp)}), \
                contextlib.redirect_stderr(err), contextlib.redirect_stdout(out):
            rc = sentinel_lifecycle.leak_fence(_fake_run, projects_dir=projects, oi_ledger=ledger)
        record = json.loads((tmp / sentinel_lifecycle.LEAK_FENCE_LOG_NAME)
                            .read_text(encoding="utf-8").splitlines()[-1])
        return rc, record, err.getvalue(), out.getvalue()

    def test_a_real_driver_rearm_recorded_in_the_oi_ledger_is_said_not_judged_dead(self) -> None:
        """🔴 DEF-200-649（2026-11-24 23:21 pre-push 實證，OI 帳本第 221 列）：真 driver 在圍籬期間
        自我重排 `AutoSDD_OpenItem_<id>_<時刻>`（無 session id），帳本有 `ev=drive`＋`by=driver:*`
        ＋同 label ⇒ 只出聲、rc 0、痕跡記 `live_session_jobs`。"""
        label = "AutoSDD_OpenItem_OI-20261120-003_202611250522"
        rc, record, err, out = self._fence_oi([label], self._oi_ledger(label))
        self.assertEqual(rc, 0, "真 driver 的合法重排被判洩漏＝推送被假紅擋住")
        self.assertEqual((record["leaked_jobs"], record["live_session_jobs"], record["fence_rc"]),
                         ([], [label], 0))
        self.assertIn("不判死", out)
        self.assertNotIn("排程洩漏", err)

    def test_a_seeded_oi_shaped_job_without_ledger_evidence_is_still_a_leak(self) -> None:
        """鑑別力：測試種的同名形 job——帳本無對應事件、事件 label 不同、`by` 非 driver、事件早於
        圍籬起點——一律照舊判死；帳本讀不到（檔不存在）也不脫罪。"""
        label = "AutoSDD_OpenItem_OI-20261120-003_202611250522"
        other = "AutoSDD_OpenItem_OI-20261120-003_999999999999"
        missing = _tmpdir(self, "leak-fence-oi-missing-") / "nope.jsonl"
        for tag, ledger in (("empty", self._oi_ledger(None)),
                            ("other-label", self._oi_ledger(other)),
                            ("human", self._oi_ledger(label, by="human")),
                            ("stale", self._oi_ledger(label, offset_seconds=-3600)),
                            ("unreadable", missing)):
            with self.subTest(tag):
                rc, record, err, _out = self._fence_oi([label], ledger)
                self.assertEqual((rc, record["leaked_jobs"]), (1, [label]))
                self.assertIn(label, err)

    def test_a_session_registered_drive_is_legit_but_a_seeded_leak_stays_red(self) -> None:
        """OI-20261217-026：`by=sid:*`（主控以 `openitems.py drive` 登記）有帳本事實 ⇒ 不判死；
        反例：同批另有帳本無記載的測試漏收 job ⇒ 仍判死、只點名它。"""
        label = "AutoSDD_OpenItem_OI-20261120-003_202611250522"
        seeded = "AutoSDD_OpenItem_OI-20261120-003_888888888888"
        ledger = self._oi_ledger(label, by="sid:5f85c23e-94e4-4194-8be4-c87402e21dd8")
        rc, record, err, _out = self._fence_oi([label, seeded], ledger)
        self.assertEqual((rc, record["leaked_jobs"], record["live_session_jobs"]),
                         (1, [seeded], [label]))
        self.assertNotIn(label, err)

    def test_a_real_oldwin_retry_is_legit_but_unindexed_or_sandbox_labels_stay_red(self) -> None:
        """OI-20261217-026 同型漏網（merge int1 假紅）：`handoff --ack` 的舊窗關閉重試
        每次「刪舊登新」，label 無 session 記錄、不在 OI 帳本。索引
        （trace_dir/oldwin/tasks.json）有記載且 at 在圍籬後 ⇒ 放行；同前綴但索引沒記載／
        at 太舊／無 at／沙盒前綴 ⇒ 仍判死（不得整個前綴放行）。"""
        real = "AutoSDD_OldWinClose_a1896666_0113"
        unindexed = "AutoSDD_OldWinClose_a1896666_0114"
        stale = "AutoSDD_OldWinClose_a1896666_0115"
        legacy = "AutoSDD_OldWinClose_a1896666_0116"
        sandbox = "AutoSDD_OldWinSandbox_a1896666_0117"
        ledger = self._oi_ledger(None)
        soon, long_ago = time.time() + 60, time.time() - 3600
        index = {real: {"at": soon}, stale: {"at": long_ago}, legacy: {"handoff": "x"},
                 sandbox: {"at": soon}}
        for name, label, want in (
                ("real", real, (0, [])), ("unindexed", unindexed, (1, [unindexed])),
                ("stale", stale, (1, [stale])), ("legacy", legacy, (1, [legacy])),
                ("sandbox", sandbox, (1, [sandbox]))):
            with self.subTest(name):
                trace = _tmpdir(self, "leak-fence-oldwin-")
                (trace / "oldwin").mkdir()
                (trace / "oldwin" / "tasks.json").write_text(json.dumps(index), encoding="utf-8")
                with unittest.mock.patch.object(endurance_env, "trace_dir_peek",
                                                return_value=(trace, False)):
                    rc, record, _err, _out = self._fence_oi([label], ledger)
                self.assertEqual((rc, record["leaked_jobs"]), want)

    def test_the_oldwin_literals_match_oldwin_sched(self) -> None:
        """字面相等鎖：`transcript_activity` 的舊窗前綴／索引檔名與 `oldwin_sched` 同值。"""
        import transcript_activity  # noqa: PLC0415

        sched = Path(sentinel_lifecycle.__file__).parent / "sessionctl" / "oldwin_sched.py"
        text = sched.read_text(encoding="utf-8")
        self.assertIn(f'DEFAULT_PREFIX = "{transcript_activity.OLDWIN_DEFAULT_PREFIX}"', text)
        self.assertIn(f'_INDEX = "{transcript_activity.OLDWIN_INDEX_REL[1]}"', text)

    def test_the_oi_ledger_path_literal_matches_the_openitems_params(self) -> None:
        """字面相等鎖：`transcript_activity.OI_LEDGER_REL` 與 `openitems/params.py::LEDGER_REL`
        是同一條路徑（平面匯入不能跨進該套件，改以文字鎖防漂移）。"""
        import transcript_activity  # noqa: PLC0415

        params = Path(sentinel_lifecycle.__file__).parent / "openitems" / "params.py"
        self.assertIn(f'LEDGER_REL = "{transcript_activity.OI_LEDGER_REL}"',
                      params.read_text(encoding="utf-8"))

    def test_the_main_worktree_oi_ledger_is_read_too_inside_an_autopilot_clone(self) -> None:
        """clone 內真 driver 寫主樹帳本：變數未設＝舊行為（判死）；設了且有 driver 事件＝豁免；
        `by` 非 driver 或指向無帳本目錄＝仍判死；carrier 常數字面相等。"""
        import transcript_activity as ta  # noqa: PLC0415

        label = "AutoSDD_OpenItem_OI-20261120-003_209912312359"
        main = _tmpdir(self, "leak-fence-main-")
        ledger = main / ta.OI_LEDGER_REL
        ledger.parent.mkdir(parents=True)
        since = datetime.now(UTC).timestamp() - 5
        for by, env_value, want in (("driver:OI-20261120-003", None, set()),
                                    ("driver:OI-20261120-003", str(main), {label}),
                                    ("human", str(main), set()),
                                    ("driver:OI-20261120-003", str(main / "nope"), set())):
            stamp = datetime.now(UTC).isoformat()
            ledger.write_text(json.dumps({"ev": "drive", "by": by, "ts": stamp, "task": label}),
                              encoding="utf-8")
            env = {} if env_value is None else {ta.MAIN_TREE_ENV: env_value}
            with self.subTest(by=by, env=env_value), unittest.mock.patch.dict(os.environ, env):
                if env_value is None:
                    os.environ.pop(ta.MAIN_TREE_ENV, None)
                self.assertEqual(ta.driver_rearmed_since([label], since), want)
        carrier = Path(ta.__file__).parent / "autopilot" / "carrier.py"
        self.assertIn(f'MAIN_TREE_ENV = "{ta.MAIN_TREE_ENV}"', carrier.read_text(encoding="utf-8"))

    def test_a_linked_worktree_also_reads_the_main_worktree_oi_ledger(self) -> None:
        """OI-20261224-004：linked worktree 跑全套時，主樹真 driver 換班只寫主樹帳本；沒有
        `AUTOSDD_MAIN_WORKTREE` 也要認得。兩邊帳本都沒記的新排程照舊判死。"""
        import transcript_activity as ta  # noqa: PLC0415

        label = "AutoSDD_OpenItem_OI-20261120-003_209912312359"
        main = _tmpdir(self, "leak-fence-main-")
        wt = _tmpdir(self, "leak-fence-wt-") / "wt"
        for args in (("init", "-q"),
                     ("-c", "user.name=t", "-c", "user.email=t@example.invalid",
                      "commit", "-q", "--allow-empty", "-m", "i"),
                     ("worktree", "add", "-q", "--detach", str(wt))):
            subprocess.run(["git", "-C", str(main), *args], check=True, capture_output=True,
                           env={k: v for k, v in os.environ.items() if not k.startswith("GIT_")})
        ledger = main / ta.OI_LEDGER_REL
        ledger.parent.mkdir(parents=True)
        row = self._oi_ledger(label).read_text(encoding="utf-8")
        fake = str(wt / "tools" / "lib" / "transcript_activity.py")
        with unittest.mock.patch.object(ta, "__file__", fake), \
                unittest.mock.patch.dict(os.environ):
            os.environ.pop(ta.MAIN_TREE_ENV, None)
            for text, want in ((row, (0, [])), ("", (1, [label]))):
                ledger.write_text(text, encoding="utf-8")
                with self.subTest(recorded=bool(text)):
                    rc, record, _err, _out = self._fence_oi([label], None)
                    self.assertEqual((rc, record["leaked_jobs"]), want)

    def test_unmeasurable_enumeration_is_said_out_loud_and_never_reds(self) -> None:
        """控制組（fail-open）：`list_jobs()` 回 `None`＝量不到 ⇒ **不判死**（沒有證據不能
        扣帽子，同 `_arm_sentinel` 對 `None` 的既有紀律），但必須出聲說「量不到」——把它
        讀成「沒有洩漏」正是 R83 複審 A-01 那則假陰性回報的病，痕跡也不得寫成一個數字。"""
        tmp = _tmpdir(self, "leak-fence-blind-")
        self._fence_backend(None)
        buf = io.StringIO()
        with unittest.mock.patch.object(tempfile, "gettempdir", return_value=str(tmp)), \
                unittest.mock.patch.dict(os.environ, {endurance_env.TRACE_DIR_ENV: str(tmp)}), \
                contextlib.redirect_stderr(buf):
            rc = sentinel_lifecycle.leak_fence(lambda: 0)
        self.assertEqual(rc, 0, "量不到卻判死＝沒有證據就扣帽子（fail-open 紀律被破壞）")
        self.assertIn("量不到", buf.getvalue(), "量不到卻一個字都不說＝假陰性回報")
        trace = tmp / sentinel_lifecycle.LEAK_FENCE_LOG_NAME
        record = json.loads(trace.read_text(encoding="utf-8").splitlines()[-1])
        self.assertIsNone(record["jobs_after"], "痕跡把「量不到」寫成了一個數字")

    def test_reports_and_logs_a_new_temp_file(self) -> None:
        """正面現查：`run()` 期間真的多出一個 `autosdd_*` 暫存檔 ⇒ 印出來＋落痕跡。"""
        tmp = _tmpdir(self, "leak-fence-")
        leaked = tmp / "autosdd_smoke_leak.jsonl"

        def _fake_run() -> int:
            leaked.write_text("{}\n", encoding="utf-8")
            return 0

        buf = io.StringIO()
        with unittest.mock.patch.object(tempfile, "gettempdir", return_value=str(tmp)), \
                unittest.mock.patch.dict(os.environ, {endurance_env.TRACE_DIR_ENV: str(tmp)}), \
                contextlib.redirect_stdout(buf):
            rc = sentinel_lifecycle.leak_fence(_fake_run)
        self.assertEqual(rc, 0)
        self.assertIn(str(leaked), buf.getvalue(),
                     "新增的 autosdd_* 暫存檔沒有被印出來——leak_fence 判準空轉")
        trace = tmp / sentinel_lifecycle.LEAK_FENCE_LOG_NAME
        self.assertTrue(trace.is_file(), "leak_fence 沒有落痕跡到 trace_dir()")
        records = [json.loads(ln) for ln in trace.read_text(encoding="utf-8").splitlines()
                  if ln.strip()]
        self.assertEqual(records[-1]["new_temp_files"], 1)
        self.assertEqual(records[-1]["rc"], 0)

    def test_stays_quiet_when_nothing_new_appears(self) -> None:
        """控制組（鑑別力）：`run()` 沒有製造新暫存檔 ⇒ 不印任何 leak_fence 訊息，
        證明上一條的輸出不是恆印——真的是差集比對，不是每次都印一段固定文字。"""
        tmp = _tmpdir(self, "leak-fence-quiet-")
        buf = io.StringIO()
        with unittest.mock.patch.object(tempfile, "gettempdir", return_value=str(tmp)), \
                unittest.mock.patch.dict(os.environ, {endurance_env.TRACE_DIR_ENV: str(tmp)}), \
                contextlib.redirect_stdout(buf):
            rc = sentinel_lifecycle.leak_fence(lambda: 0)
        self.assertEqual(rc, 0)
        self.assertNotIn("leak_fence", buf.getvalue(),
                         "沒有新增暫存檔卻印了 leak_fence 訊息（恆印＝沒有鑑別力）")

    def test_sentinel_off_is_setdefault_not_overwrite(self) -> None:
        """`AUTOSDD_SENTINEL_OFF` 缺席時補 `1`（底線防護）；已存在的值**不得**被覆寫
        （否則會蓋掉呼叫端故意要打開真排程器的顯式選擇）。"""
        tmp = _tmpdir(self, "leak-fence-env-")
        with unittest.mock.patch.object(tempfile, "gettempdir", return_value=str(tmp)), \
                unittest.mock.patch.dict(os.environ, {endurance_env.TRACE_DIR_ENV: str(tmp)}):
            with _sentinel_off_lifted():
                os.environ.pop(guard.SENTINEL_OFF_ENV, None)
                sentinel_lifecycle.leak_fence(lambda: 0)
                self.assertEqual(os.environ.get(guard.SENTINEL_OFF_ENV), "1",
                                 "缺席時沒有補上 AUTOSDD_SENTINEL_OFF=1 底線防護")
            with _sentinel_off_lifted():
                os.environ[guard.SENTINEL_OFF_ENV] = "0"
                sentinel_lifecycle.leak_fence(lambda: 0)
                self.assertEqual(os.environ.get(guard.SENTINEL_OFF_ENV), "0",
                                 "已存在的值被覆寫了（setdefault 語意被破壞）")

    def test_propagates_exceptions_from_run_instead_of_swallowing_them(self) -> None:
        """設計決策（誠實劃界，非疏漏）：`run()` 炸掉時 `leak_fence` 目前**不吞例外**
        ——CI／pre-push 的真實崩潰必須照樣可見，不得被偽裝成一個乾淨的 rc。"""
        def _boom() -> int:
            raise RuntimeError("boom")

        with self.assertRaises(RuntimeError):
            sentinel_lifecycle.leak_fence(_boom)

    def test_clamps_a_negative_rc_to_zero_but_keeps_positive_rc(self) -> None:
        tmp = _tmpdir(self, "leak-fence-rc-")
        with unittest.mock.patch.object(tempfile, "gettempdir", return_value=str(tmp)), \
                unittest.mock.patch.dict(os.environ, {endurance_env.TRACE_DIR_ENV: str(tmp)}), \
                contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(sentinel_lifecycle.leak_fence(lambda: -1), 0)
            self.assertEqual(sentinel_lifecycle.leak_fence(lambda: 3), 3)


class InvariantLocksArePresentTest(unittest.TestCase):
    """M-20：`tools/run_root_unittests.py` 只用 `MIN_TESTS`（測試總數下限）守門，其餘裕
    大於 INV1~5 相關測試類別的數量——整批刪掉這批測試，`MIN_TESTS` 也不會變紅。本測試
    把每個 INV/FIX 測試類別與「至少應有幾支測試方法」的清單釘住：類別消失，或方法數
    掉到清單數字以下，都必須紅；合法地替同一類別**新增**測試（後續各輪常態）不踩線
    （斷言用 `>=` 不是 `==`）。
    """

    #: 現查快照（2026-09-07）：本檔目前存在的 6 個 INV/FIX 類別，逐一登記其**當下**測試
    #: 方法數下限。數字是量測值不是常數——之後合法新增測試會讓現值大於此表（不紅）；
    #: 本表只在有人整批刪除／砍到低於下限時才出聲。2026-09-07 掌舵者裁決（INV2＋INV3
    #: 拆除）的沿革全文搬至
    #: CrossPlatform_R151_Guard_Prose_Migration.md〈InvariantLocksArePresentTest〉節。
    _EXPECTED_MIN_TEST_COUNTS = {
        "Inv1UnattendedZeroPaidProbeTest": 3,
        "Inv1ScheduledTickMarksUnattendedTest": 3,
        "Fix2ResumeCallScriptPathIsJsSafeTest": 2,
        "Inv4UnattendedStopsOnFirstNoProgressTest": 5,
        # 🔴 收尾單人窗口重釘 7→11 沿革全文搬至
        # CrossPlatform_R151_Guard_Prose_Migration.md〈InvariantLocksArePresentTest〉節。
        "Inv5SingleOwnerTest": 11,
        "Fix3UnattendedOutcomeBannerTest": 4,
    }

    def test_each_inv_and_fix_has_a_named_lock_that_is_collected(self) -> None:
        loader = unittest.defaultTestLoader
        for class_name, min_count in self._EXPECTED_MIN_TEST_COUNTS.items():
            with self.subTest(cls=class_name):
                try:
                    suite = loader.loadTestsFromName(
                        f"{__name__}.{class_name}")
                except (AttributeError, ImportError):
                    self.fail(f"{class_name} 消失了（整批刪除未被偵測）")
                count = suite.countTestCases()
                self.assertGreaterEqual(
                    count, min_count,
                    f"{class_name} 只剩 {count} 支測試方法（下限 {min_count}）"
                    "——INV/FIX 鎖被削弱且沒有任何守門變紅")


#: D32-5：官方 status line schema 的一份最小合法範例，供本節共用。
_FEED_SAMPLE = {
    "session_id": "sess-harness",
    "model": {"id": "claude-fable-5-1", "display_name": "Fable"},
    "context_window": {
        "context_window_size": 1_000_000,
        "used_percentage": 39.4,
        "current_usage": {"input_tokens": 300_000, "output_tokens": 1_200,
                          "cache_creation_input_tokens": 50_000,
                          "cache_read_input_tokens": 43_900},
    },
}


def _write_feed(tmp: Path, doc: dict) -> Path:
    p = tmp / f"{doc['session_id']}.json"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(doc), encoding="utf-8")
    return p


class HarnessFeedStageTest(unittest.TestCase):
    """D32-3／D32-4：status line 進料的分母階＋分子交叉比對（純函式，紅綠由注入自證）。"""

    def setUp(self) -> None:
        self.tmp = _tmpdir(self, "harness-feed-")
        self._env_patch = unittest.mock.patch.dict(
            os.environ, {guard.CONTEXT_FEED_DIR_ENV: str(self.tmp)}, clear=False)
        self._env_patch.start()
        self.addCleanup(self._env_patch.stop)

    def test_context_feed_path_honours_env_override(self) -> None:
        self.assertEqual(guard.context_feed_path("sid"), self.tmp / "sid.json")

    def test_no_feed_file_is_not_an_error(self) -> None:
        """D32b-3：沒有 feed 檔本身也是一種 reason（statusLine 未設定或本 session
        太新），不是壞事——但這句話必須被印出來，不能只是「非 None」就算過。"""
        got = guard.read_context_feed("nope", "claude-fable-5-1")
        self.assertIsNone(got["window"])
        self.assertIsNone(got["used"])
        self.assertEqual(got["reason"],
                         "無 feed（statusLine 未設定或本 session 尚無 assistant 訊息）")

    def test_valid_feed_yields_window_and_used(self) -> None:
        _write_feed(self.tmp, _FEED_SAMPLE)
        got = guard.read_context_feed("sess-harness", "claude-fable-5-1")
        self.assertEqual(got["window"], 1_000_000)
        self.assertEqual(got["used"], 393_900)
        self.assertIsNone(got["reason"])

    def test_session_id_mismatch_is_rejected(self) -> None:
        """注入：feed 檔名對得上但內容 `session_id` 對不上 ⇒ 必須拒絕，否則子行程間
        會互相讀到彼此的 feed（同一台機器上 session id 就是 feed 檔名，理應相等）。"""
        bad = {**_FEED_SAMPLE, "session_id": "someone-else"}
        (self.tmp / "sess-harness.json").write_text(json.dumps(bad), encoding="utf-8")
        got = guard.read_context_feed("sess-harness", "claude-fable-5-1")
        self.assertIsNone(got["window"])

    def test_non_utf8_bytes_are_read_as_unreadable_not_raised(self) -> None:
        """複審 SF1（DEF-200-433 新曝險）：守衛在額度閘之前多讀一次 feed；非 UTF-8 位元組若讓
        `read_context_feed()` 拋 `UnicodeDecodeError`，`main()` 的 fail-open 會連額度閘一起跳過。"""
        (self.tmp / "sess-harness.json").write_bytes(b"\xff\xfe\x00\x81garbage")
        got = guard.read_context_feed("sess-harness", "claude-fable-5-1")
        self.assertIsNone(got["window"])
        self.assertEqual(got["reason"], "feed 讀不到（非不存在）")

    def test_model_family_mismatch_is_rejected(self) -> None:
        _write_feed(self.tmp, _FEED_SAMPLE)
        got = guard.read_context_feed("sess-harness", "claude-sonnet-5")
        self.assertIsNone(got["window"], "fable feed 不得餵給 sonnet session")
        self.assertIn("家族", got["reason"])

    def test_unrecognisable_observed_model_does_not_veto(self) -> None:
        """認不出家族就不敢否決——同 `window_from_model` 既有的寬容度。"""
        _write_feed(self.tmp, _FEED_SAMPLE)
        got = guard.read_context_feed("sess-harness", None)
        self.assertEqual(got["window"], 1_000_000)

    def test_non_positive_window_size_is_rejected(self) -> None:
        bad = {**_FEED_SAMPLE, "context_window": {**_FEED_SAMPLE["context_window"],
                                                   "context_window_size": 0}}
        _write_feed(self.tmp, bad)
        got = guard.read_context_feed("sess-harness", "claude-fable-5-1")
        self.assertIsNone(got["window"])

    def test_corrupt_json_is_not_an_error(self) -> None:
        (self.tmp / "sess-harness.json").write_text("{not json", encoding="utf-8")
        got = guard.read_context_feed("sess-harness", "claude-fable-5-1")
        self.assertIsNone(got["window"])
        self.assertIsNone(got["used"])

    def test_no_session_id_is_not_an_error(self) -> None:
        got = guard.read_context_feed(None, "claude-fable-5-1")
        self.assertIsNone(got["window"])

    def test_resolve_window_prefers_harness_over_every_pinned_source(self) -> None:
        """D32-3：harness 回報排在 `resolve_window` 五階之上——之前的優先序測試
        （`WindowSourceOrderTest`）鎖住的是**沒有** harness 時的順序，這裡補上「有的
        話它贏」。"""
        every = {"cc_window_raw": "300000", "settings_window": 400_000,
                 "model_hint": "opus[1m]", "observed_model": "claude-opus-5"}
        window, source = guard.resolve_window(
            999_999, "123456", **every, harness_window=777_000)
        self.assertEqual(window, 777_000)
        self.assertIn("harness", source)

    def test_conflicting_pin_is_noted_but_not_used(self) -> None:
        window, source = guard.resolve_window(0, "967000", harness_window=1_000_000)
        self.assertEqual(window, 1_000_000)
        self.assertIn("967,000", source)
        self.assertIn("未採用", source)

    def test_agreeing_pin_is_not_flagged_as_unconverged(self) -> None:
        window, source = guard.resolve_window(0, "1000000", harness_window=1_000_000)
        self.assertEqual(window, 1_000_000)
        self.assertNotIn("未採用", source)

    def test_absent_harness_window_skips_the_stage_entirely(self) -> None:
        """向後相容：既有呼叫端不傳 `harness_window` ⇒ 這一階必須完全不介入
        （parity 鎖 `test_context_window_parity.py` 的既有案例仰賴這個事實）。"""
        window, source = guard.resolve_window(0, "500000")
        self.assertEqual(window, 500_000)
        self.assertNotIn("harness", source)

    def test_bad_harness_window_falls_through(self) -> None:
        for dud in ("abc", "0", "-1", "", None, 0, -5):
            window, source = guard.resolve_window(0, "500000", harness_window=dud)
            self.assertEqual(window, 500_000, repr(dud))

    # ── DEF-200-420：`harness_feed.active_model_of()`（純函式，`guard` 由呼叫端注入，
    # 同型見上方 `HarnessFeedStageTest` docstring）───────────────────────────────
    def test_active_model_of_is_none_without_a_transcript(self) -> None:
        """`None` 與不存在的路徑走同一段 fail-soft 分支——解不出就維持既有「不確定
        → 保守排除」行為，不是兩套判準。"""
        self.assertIsNone(harness_feed.active_model_of(None, guard))
        self.assertIsNone(harness_feed.active_model_of(self.tmp / "missing.jsonl", guard))

    def test_active_model_of_reads_the_last_model_family(self) -> None:
        """與 PreToolUse hook 同一組轉換規則：回傳值必須與 `guard.model_family()`
        本身一致，不是重寫的第二套判準。"""
        ts = _write_jsonl(self.tmp / "sess.jsonl", [1000], model="claude-fable-5-1")
        self.assertEqual(harness_feed.active_model_of(ts, guard),
                         guard.model_family("claude-fable-5-1"))

    def test_active_model_of_is_none_when_the_transcript_names_no_model(self) -> None:
        ts = self.tmp / "nomodel.jsonl"
        ts.write_text('{"type":"user","message":{"role":"user"}}\n',
                     encoding="utf-8", newline="\n")
        self.assertIsNone(harness_feed.active_model_of(ts, guard))

    def test_active_model_of_falls_back_to_the_feed_on_a_fresh_transcript(self) -> None:
        """新視窗首輪：逐字稿還沒有任何 assistant 記錄（hook 那一側此時同樣解不出模型），
        模型只有 status line feed 知道——`current_usage` 為 null 時 feed 也已有 `model.id`。
        此前這裡回 `None` ⇒ `--pace` 排除模型分軌軸，印出比守衛寬鬆的 cap。"""
        ts = _write_jsonl(self.tmp / "sess-harness.jsonl", [])
        self.assertEqual(guard.scan_transcript(ts), (None, 0, None), "前提：逐字稿零 assistant")
        _write_feed(self.tmp, {**_FEED_SAMPLE, "context_window": {
            **_FEED_SAMPLE["context_window"], "current_usage": None}})
        self.assertEqual(harness_feed.active_model_of(ts, guard), "fable")

    def test_active_model_of_prefers_the_transcript_over_the_feed(self) -> None:
        """逐字稿有模型字串就以它為準（與 hook 同尺）；feed 說的是另一個家族也不採。"""
        ts = _write_jsonl(self.tmp / "sess-harness.jsonl", [1000], model="claude-opus-5")
        _write_feed(self.tmp, _FEED_SAMPLE)  # feed 說 fable
        self.assertEqual(harness_feed.active_model_of(ts, guard), "opus")

    def test_active_model_of_ignores_a_foreign_or_broken_feed(self) -> None:
        """feed 只在「確實是本 session 的、而且真的寫了 model.id」時才算數：別人的 feed
        （`session_id` 不符）、壞 JSON、缺 `model`、model 不是物件、認不出家族——一律 `None`。
        `_feed_model_family` 自己也不得拋（外層的 try 會把例外吞成 `None`，只驗外層就看不出
        內層有沒有守住）。"""
        ts = _write_jsonl(self.tmp / "sess-harness.jsonl", [])
        feed = _write_feed(self.tmp, _FEED_SAMPLE)
        self.assertEqual(harness_feed.active_model_of(ts, guard), "fable", "對照組：好 feed 讀得到")
        cases = {
            "session_id 不符": json.dumps({**_FEED_SAMPLE, "session_id": "someone-else"}),
            "壞 JSON": "{not json",
            "不是物件": "[1, 2]",
            "缺 model 鍵": json.dumps({k: v for k, v in _FEED_SAMPLE.items() if k != "model"}),
            "model 不是物件": json.dumps({**_FEED_SAMPLE, "model": "claude-fable-5-1"}),
            "model.id 認不出家族": json.dumps({**_FEED_SAMPLE, "model": {"id": "mystery-9"}}),
        }
        for name, raw in cases.items():
            with self.subTest(name):
                feed.write_text(raw, encoding="utf-8")
                self.assertIsNone(harness_feed.active_model_of(ts, guard))
                self.assertIsNone(harness_feed._feed_model_family(ts, guard))

    # ── R158：`tools/lib/harness_feed.py::check_lines()`（純函式，紅綠由注入自證， round-label-ok
    # 與上面 `HarnessFeedStageTest` 同一份 fixture 家族，不需要 `self.tmp`）───────
    def test_a_cross_check_diff_is_printed_when_both_sides_measure(self) -> None:
        lines = harness_feed.check_lines(
            {"harness_used": 100, "used": 130, "harness_reason": None})
        self.assertEqual(lines, ["harness used=100 逐字稿 used=130 差=30" + harness_feed.DIFF_HINT])

    def test_an_absent_feed_reason_is_not_swallowed(self) -> None:
        reason = "無 feed（statusLine 未設定或本 session 尚無 assistant 訊息）"
        lines = harness_feed.check_lines(
            {"harness_used": None, "used": 130, "harness_reason": reason})
        self.assertEqual(lines, [f"harness feed 未採用：{reason}"])

    def test_a_compact_boundary_null_current_usage_is_no_longer_silent(self) -> None:
        """R158（refute_q3q4ci.md §1a／§1d 反駁者實測）：compact 後、下一次 API round-label-ok
        回應前的空窗（官方契約 `current_usage: null`）讓 `read_context_feed()` 同時回
        `used=None, reason=None`——此前這裡落到 `return []`，連「不採用」本身都被吞掉。
        紅端＝舊碼對這個輸入回 `[]`（見本檔 git 歷史修前版本）。
        """
        lines = harness_feed.check_lines(
            {"harness_used": None, "used": 130, "harness_reason": None})
        self.assertEqual(
            lines,
            ["harness feed 存在但當下無 current_usage"
             "（新視窗尚無第一次 API 回應，或 compact 後空窗），本次無交叉比對"])

    def test_the_null_usage_branch_names_both_a_fresh_window_and_a_compact_gap(self) -> None:
        """新視窗首輪（TUI 剛開、還沒有第一次 API 回應）與 compact 後空窗，feed 端都是
        `current_usage: null`；措辭只講 compact 會把根本沒 compact 過的新視窗說錯。"""
        for used in (None, 130):  # 逐字稿零 usage（新視窗）／逐字稿留有舊 usage（compact 空窗）
            with self.subTest(used=used):
                (line,) = harness_feed.check_lines(
                    {"harness_used": None, "used": used, "harness_reason": None})
                self.assertIn("新視窗", line)
                self.assertIn("compact", line)

    def test_measure_marks_a_fresh_window_only_when_the_feed_side_is_readable(self) -> None:
        """`fresh_window`＝逐字稿零 assistant usage（`used`／`model` 皆 None）且 feed 讀得通。
        史料搬至 CrossPlatform_R189_SessionGate_Family_Lock_Audit_Evidence.md〈九-F〉§63。"""
        ts, feed = self.tmp / "sess-harness.jsonl", self.tmp / "sess-harness.json"
        user = '{"type":"user","message":{"role":"user"}}\n'
        assistant = lambda usage: json.dumps(  # noqa: E731
            {"type": "assistant", "message": {"model": "claude-fable-5-1", "usage": usage}}) + "\n"
        no_usage_key = json.dumps(
            {"type": "assistant", "message": {"model": "claude-fable-5-1"}}) + "\n"
        null_usage = {**_FEED_SAMPLE, "context_window": {
            **_FEED_SAMPLE["context_window"], "current_usage": None}}
        cases = (  # (名稱, 逐字稿全文, feed 文件（None＝不寫檔）, 期望)
            ("TUI 剛開：feed 的 current_usage 為 null", user, null_usage, True),
            ("第一則回應到手：feed 已有值、逐字稿還沒落盤", user, _FEED_SAMPLE, True),
            ("沒有 feed 檔", user, None, False),
            ("別人的 feed", user, {**_FEED_SAMPLE, "session_id": "someone-else"}, False),
            ("compact 空窗：逐字稿留有舊 usage", user + assistant(_usage(2, 3, 125)),
             null_usage, False),
            ("逐字稿見到 model 卻沒有可用 usage", user + assistant({"input_tokens": "x"}),
             null_usage, False),
            ("assistant 記錄整個沒有 usage 鍵（欄位改名／synthetic）", user + no_usage_key,
             _FEED_SAMPLE, False),
        )
        for name, text, doc, want in cases:
            with self.subTest(name):
                ts.write_text(text, encoding="utf-8", newline="\n")
                feed.unlink(missing_ok=True)
                if doc is not None:
                    feed.write_text(json.dumps(doc), encoding="utf-8")
                self.assertIs(harness_feed.measure(ts, guard)["fresh_window"], want)

    def test_a_fresh_window_check_report_is_informational_not_an_error(self) -> None:
        """`tools/lib/endurance_env.py::check_report()`：新視窗首輪的「量不到」是正常態，
        開場不該是紅叉。仍要說明「量不到 ≠ 量到零」且不印百分比、不導向 `used=` 字面
        （那會被當成水位佐證，把「沒量到」洗成「有佐證」）。"""
        text = endurance_env.check_report(
            {"used": None, "transcript": "T.jsonl", "fresh_window": True}, guard)
        self.assertTrue(text.startswith("ℹ️ T.jsonl"), text)
        for needle in ("新視窗", "量不到", "量到零", "--pace"):
            self.assertIn(needle, text)
        # 複審鏡 S2：負向清單對齊 claim guard 的 BLOCK_EVIDENCE_RE 詞表——文案若帶這些字面，
        # Stop hook 會把一句「新視窗尚無數字」當成「查過了」的佐證。
        for needle in ("❌", "%", "used=", "--check", "band=", "cap=", "kind="):
            self.assertNotIn(needle, text)

    def test_a_no_usage_report_without_a_confirmed_fresh_window_keeps_the_alarm(self) -> None:
        """對照組：旗標為假或缺席（含 feed 不存在、分不出新視窗還是欄位格式漂移）⇒ 維持
        ❌ 原句。若分類只看 `used is None`，這格就紅（「量不到」與「新視窗」被混為一談）。"""
        for name, data in (("旗標為假", {"used": None, "transcript": "T", "fresh_window": False}),
                           ("缺旗標", {"used": None, "transcript": "T"})):
            with self.subTest(name):
                text = endurance_env.check_report(data, guard)
                self.assertTrue(text.startswith("❌ T"), text)
                self.assertIn("掃不到任何帶 message.usage 的 assistant 記錄", text)

    def test_the_planner_check_path_carries_fresh_window_into_the_report(self) -> None:
        """接線鎖：`planner.measure()` 是 `harness_feed.measure()` 的薄轉呼叫，`fresh_window`
        必須一路流到 `check_report()`——中途遺失＝靜默維持舊 ❌，不崩、也沒人發現。"""
        ts = _write_jsonl(self.tmp / "sess-harness.jsonl", [])
        _write_feed(self.tmp, _FEED_SAMPLE)
        data = planner.measure(ts)
        self.assertIs(data["fresh_window"], True)
        self.assertTrue(endurance_env.check_report(data, guard).startswith("ℹ️"))

    def test_may_block_accepts_the_harness_source(self) -> None:
        _, source = guard.resolve_window(0, harness_window=500_000)
        self.assertTrue(guard.may_block(source))

    def test_window_evidence_threads_session_id_into_the_feed_lookup(self) -> None:
        _write_feed(self.tmp, _FEED_SAMPLE)
        ev = guard.window_evidence("claude-fable-5-1", session_id="sess-harness")
        self.assertEqual(ev["harness_window"], 1_000_000)
        window, source = guard.resolve_window(0, **ev)
        self.assertEqual(window, 1_000_000)
        self.assertIn("harness", source)

    def test_cross_check_note_is_silent_within_five_percent(self) -> None:
        """D32b-1a：`feed` 由呼叫端傳入（不再是 session_id／observed_model），
        `cross_check_note()` 本身不重複讀檔。"""
        _write_feed(self.tmp, _FEED_SAMPLE)
        feed = guard.read_context_feed("sess-harness", "claude-fable-5-1")
        self.assertEqual(guard.cross_check_note(393_900, feed), "")
        self.assertEqual(guard.cross_check_note(400_000, feed), "")

    def test_cross_check_note_fires_past_five_percent(self) -> None:
        """注入：分子相差一倍以上——必須真的印出兩個數字與差值，不是只出聲不帶內容。"""
        _write_feed(self.tmp, _FEED_SAMPLE)
        feed = guard.read_context_feed("sess-harness", "claude-fable-5-1")
        note = guard.cross_check_note(700_000, feed)
        self.assertIn("393,900", note)
        self.assertIn("700,000", note)
        self.assertIn("306,100", note)

    def test_cross_check_note_surfaces_reason_without_a_feed(self) -> None:
        """D32b-3：沒有 feed 也是一種 reason，必須被印出來，不能悄悄吞掉——這是
        本輪對舊行為（舊案「cross_check_note 無 feed 時靜默」，已改名）的訂正。"""
        feed = guard.read_context_feed("no-such-session", "claude-fable-5-1")
        note = guard.cross_check_note(700_000, feed)
        self.assertIn("harness feed 未採用", note)
        self.assertIn(feed["reason"], note)

    def test_end_to_end_hook_reports_harness_source_and_appends_cross_check(self) -> None:
        """子行程等級：feed 檔存在時，hook 的 hard 訊息裡 window 來源標 harness、且交叉
        比對那一行真的出現（用故意灌水的逐字稿 used 觸發 >5% 差）。
        史料搬至 CrossPlatform_Guard_Line_History_2.md〈R190 收尾棒〉§9。 round-label-ok"""
        home_dir = _tmpdir(self, "harness-e2e-")
        transcript_used = 950_000  # 遠高於 feed 的 393,900 ⇒ 差 > 5%
        transcript = home_dir / "e2e-sess.jsonl"
        transcript.write_text(
            json.dumps({"type": "assistant", "message": {
                "model": "claude-fable-5-1",
                "usage": {"input_tokens": transcript_used, "cache_creation_input_tokens": 0,
                         "cache_read_input_tokens": 0, "output_tokens": 0}}}) + "\n",
            encoding="utf-8")
        feed_dir = home_dir / ".autosdd" / "context_feed"
        feed_doc = {**_FEED_SAMPLE, "session_id": "e2e-sess"}
        _write_feed(feed_dir, feed_doc)
        rc, stderr = _run_hook(
            {"hook_event_name": "PostToolUse", "transcript_path": str(transcript),
             "tool_name": "Read"}, home_dir)
        self.assertEqual(rc, 2, stderr)
        self.assertIn("harness 回報", stderr)
        self.assertIn("分子交叉比對", stderr)

    def test_end_to_end_hook_surfaces_unadopted_feed_reason(self) -> None:
        """D32b-3 端到端：完全沒有 status line 進料時，hard 訊息仍要把 reason 印
        出來——不能因為「沒有 feed」這件事本身就在這句話上沉默（同 `HarnessFeedStageTest.
        test_cross_check_note_surfaces_reason_without_a_feed` 的行為，這裡驗子行程
        真的接上）。分母走 ⑥ 查表階（`claude-fable-5-1` → 1,000,000），不需要釘值。
        """
        home_dir = _tmpdir(self, "harness-e2e-noreason-")
        transcript = home_dir / "e2e-noreason.jsonl"
        transcript.write_text(
            json.dumps({"type": "assistant", "message": {
                "model": "claude-fable-5-1",
                "usage": {"input_tokens": 950_000, "cache_creation_input_tokens": 0,
                         "cache_read_input_tokens": 0, "output_tokens": 0}}}) + "\n",
            encoding="utf-8")
        rc, stderr = _run_hook(
            {"hook_event_name": "PostToolUse", "transcript_path": str(transcript),
             "tool_name": "Read"}, home_dir)
        self.assertEqual(rc, 2, stderr)
        self.assertIn("harness feed 未採用", stderr)
        self.assertIn("無 feed", stderr)

    def test_a_fresh_window_report_shows_the_harness_number_when_the_feed_has_one(self) -> None:
        """審查 H5：新視窗首輪 `--check` 只印 ℹ️，但 feed（與 /context 同源）此時常已有 `used`；
        有就補一行（仍是 ℹ️、不印百分比、rc 不變），沒有就不補。"""
        base = {"used": None, "transcript": "T.jsonl", "fresh_window": True}
        shown = endurance_env.check_report({**base, "harness_used": 257_479}, guard)
        self.assertTrue(shown.startswith("ℹ️ T.jsonl"), shown)
        self.assertIn("harness 回報 used=257,479（feed，尚無逐字稿可交叉比對）", shown)
        self.assertNotIn("harness 回報", endurance_env.check_report(
            {**base, "harness_used": None}, guard), "feed 沒有數字卻印了 harness 回報")
        self.assertNotIn("harness 回報", endurance_env.check_report(base, guard))
        # 接線：真的 measure() → check_report()，數字來自 feed 而不是測試自己捏的
        ts = _write_jsonl(self.tmp / "sess-harness.jsonl", [])
        _write_feed(self.tmp, _FEED_SAMPLE)
        self.assertIn("harness 回報 used=393,900", endurance_env.check_report(
            planner.measure(ts), guard))


#: DEF-200-431／432／433 共用：額度行判定四欄 `⇒ cap=… recommended=… band=… binding=…`。
_VERDICT_RE = re.compile(r"⇒ cap=(\S+) recommended=(\S+) band=(\S+) binding=(\S+)")


def _brief_verdict(text: str) -> tuple[str, ...]:
    """額度行的判定四欄；找不到回 `()`（斷言端會紅，不會靜默通過）。"""
    m = _VERDICT_RE.search(text)
    return m.groups() if m else ()


def _scoped_quota_state(now: datetime) -> quota_policy.QuotaState:
    """與真機 `--pace` 同形的新鮮讀數：Fable 分軌軸已進收緊帶、其餘軸寬鬆。"""
    def iso(minutes: int) -> str:
        return (now + timedelta(minutes=minutes)).isoformat()
    return quota_policy.QuotaState(
        (quota_policy.Axis("five_hour", 12.0, iso(200)),
         quota_policy.Axis("seven_day", 50.0, iso(4864)),
         quota_policy.Axis("weekly_scoped", 86.0, iso(4864), scope_model="Fable")),
        now.isoformat(), "cache", "ok")


def _decided_verdict(state: quota_policy.QuotaState, now: datetime,
                     active_model: str | None) -> tuple[str, ...]:
    """期望值：對同一份讀數跑真的 `decide()` 取同一組四欄——不在測試裡重寫判準。"""
    policy, _problems = quota_policy.load_policy({})
    d = quota_policy.decide(state, now, policy, active_model=active_model)
    return (str(d.cap), str(d.recommended_fanout), d.band, d.binding.kind if d.binding else "-")


class PlannerSessionResolutionTest(unittest.TestCase):
    """DEF-200-431（受測：`harness_feed.pick_transcript`／`session_resume_planner.
    resolve_transcript_source`／`--check` 的來源行）：不帶 `--session-id` 時此前取「最後修改」的
    逐字稿，無視 `CLAUDE_CODE_SESSION_ID` ⇒ 多視窗下 `--check` 與重啟指令會綁到別人的 session。"""

    def setUp(self) -> None:
        self.tmp = _tmpdir(self, "session-pick-")
        self.base = self.tmp / "proj"  # 假的逐字稿目錄（planner 只看這一層）
        self.base.mkdir()
        self.mine = _write_jsonl(self.base / "sid-mine.jsonl", [111_000], model="claude-fable-5-1")
        self.other = _write_jsonl(self.base / "sid-other.jsonl", [222_000],
                                  model="claude-haiku-4-5")
        self.decoy = _write_jsonl(self.tmp / "decoy.jsonl", [333_000])  # 目錄之外
        now = time.time()
        os.utime(self.mine, (now - 600, now - 600))  # 本視窗的較舊
        os.utime(self.other, (now, now))  # 別的視窗較新＝「最後修改」
        self.assertGreater(self.other.stat().st_mtime, self.mine.stat().st_mtime, "夾具前提")
        env = unittest.mock.patch.dict(os.environ, {
            guard.CONTEXT_FEED_DIR_ENV: str(self.tmp / "feed"),
            endurance_env.TRACE_DIR_ENV: str(self.tmp / "traces")}, clear=False)
        env.start()
        self.addCleanup(env.stop)
        proj = unittest.mock.patch.object(planner, "project_transcript_dir", return_value=self.base)
        proj.start()
        self.addCleanup(proj.stop)
        self._env(None)

    @staticmethod
    def _env(sid: str | None) -> None:
        """顯式設（`None`＝刪）`CLAUDE_CODE_SESSION_ID`，不繼承開發機真值（由 setUp 還原）。"""
        if sid is None:
            os.environ.pop(harness_feed.SESSION_ID_ENV, None)
        else:
            os.environ[harness_feed.SESSION_ID_ENV] = sid

    def _main(self, argv: list[str]) -> tuple[str, str]:
        out, err = io.StringIO(), io.StringIO()
        with unittest.mock.patch.object(planner.sentinel_lifecycle, "liveness_line",
                                        lambda *_a, **_k: ""), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            rc = planner.main(argv)
        self.assertEqual(rc, 0, out.getvalue() + err.getvalue())
        return out.getvalue(), err.getvalue()

    def test_the_env_session_beats_a_newer_foreign_transcript(self) -> None:
        self._env("sid-mine")
        got, source = planner.resolve_transcript_source()
        self.assertEqual(got, self.mine, "被最後修改的別人劫持了")
        self.assertEqual(source, harness_feed.SOURCE_ENV)
        self.assertEqual(planner.resolve_transcript(), self.mine, "薄包裝與本體答案不一致")

    def test_an_env_session_without_a_transcript_falls_back_and_says_why(self) -> None:
        self._env("sid-gone")
        got, source = planner.resolve_transcript_source()
        self.assertEqual(got, self.other)
        self.assertTrue(source.startswith("最後修改"), source)
        self.assertIn("sid-gone", source)
        self.assertIn("不存在", source)

    def test_without_the_env_the_last_modified_is_used_and_admitted(self) -> None:
        got, source = planner.resolve_transcript_source()
        self.assertEqual(got, self.other, "環境變數未設時必須維持既有行為")
        self.assertTrue(source.startswith("最後修改"), source)
        self.assertIn(f"未設 {harness_feed.SESSION_ID_ENV}", source)

    def test_explicit_arguments_beat_the_env(self) -> None:
        self._env("sid-mine")
        got, source = planner.resolve_transcript_source("sid-other")
        self.assertEqual((got, source), (self.other, harness_feed.SOURCE_ARG))
        got, source = planner.resolve_transcript_source(None, str(self.other))
        self.assertEqual((got, source), (self.other, harness_feed.SOURCE_TRANSCRIPT))

    def test_an_explicit_session_id_that_does_not_exist_is_not_replaced_by_the_env(self) -> None:
        """明示的參數不退用：點名的 id 找不到就是找不到（呼叫端 fail-loud），不換成別的。"""
        self._env("sid-mine")
        self.assertEqual(planner.resolve_transcript_source("sid-nope"),
                         (None, harness_feed.SOURCE_ARG))

    def test_an_env_value_that_is_not_a_plain_id_never_becomes_a_path(self) -> None:
        unsafe = ("../decoy", "..\\decoy", "sid-mine/../../decoy", "sid mine", "sid-mine.jsonl",
                  "   ", "C:\\x\\decoy")  # platform-ok: 刻意構造的不合格值，只驗被拒絕
        for bad in unsafe:
            with self.subTest(env=bad):
                self._env(bad)
                got, _source = planner.resolve_transcript_source()
                self.assertEqual(got, self.other, "不合格的環境變數值應視同無效，退用最後修改")
                self.assertNotEqual(got, self.decoy)

    def test_check_reads_the_env_session_and_names_the_source(self) -> None:
        self._env("sid-mine")
        out, _err = self._main(["--check"])
        self.assertIn(f"session 來源＝{harness_feed.SOURCE_ENV}（sid=sid-mine）", out)
        self.assertIn("session   sid-mine", out)
        self.assertIn("111,000", out)
        self.assertIn("claude -r sid-mine", out, "重啟指令綁到別人的 id")
        self.assertNotIn("sid-other", out)
        self.assertNotIn("haiku", out)

    def test_check_without_the_env_admits_it_is_guessing(self) -> None:
        out, _err = self._main(["--check"])
        self.assertIn("session 來源＝最後修改", out)
        self.assertIn(f"未設 {harness_feed.SESSION_ID_ENV}", out)
        self.assertIn("session   sid-other", out)

    def test_the_plan_writer_names_the_source_next_to_the_restart_command(self) -> None:
        """任務書骨架綁的 session id 就是重啟指令唯一的參數；綁錯的後果最重，來源要看得見。"""
        self._env("sid-mine")
        plan = self.tmp / "plan.md"
        out, _err = self._main(["--out", str(plan)])
        self.assertIn("claude -r sid-mine", out)
        self.assertIn(f"session 來源＝{harness_feed.SOURCE_ENV}（sid=sid-mine）", out)
        self.assertIn("sid-mine", plan.read_text(encoding="utf-8"))

    def test_the_cli_still_fails_loud_when_nothing_can_be_located(self) -> None:
        # DEF-200-471：環境變數的 sid 會跨 slug 找；`empty` 若與放著 sid-mine 的 `proj` 同層，
        # 就等於「別的 slug 有它」——要讓「到處都找不到」成立，得把它放到沒有手足目錄的地方。
        empty = self.tmp / "nowhere" / "empty"
        empty.mkdir(parents=True)
        self._env("sid-mine")
        err = io.StringIO()
        with unittest.mock.patch.object(planner, "project_transcript_dir", return_value=empty), \
                contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(err):
            rc = planner.main(["--check"])
        self.assertEqual(rc, 1)
        self.assertIn("找不到逐字稿", err.getvalue())


class SessionTranscriptWriterReaderMatrixTest(unittest.TestCase):
    """DEF-200-471（受測：`tools/lib/harness_feed.py::pick_transcript`）：writer＝harness 把 session
    寫在 `<claude_home>/projects/<slug(啟動 cwd)>/<sid>.jsonl`，reader＝planner 只問 repo 根那一個
    slug 目錄；子目錄啟動的 session 落在別的 slug，兩邊對不上就靜默讀到他窗（`--check` rc=0）。
    性質（writer==reader）：已知 sid（環境變數或 `--session-id`）⇒ 回的就是 writer 寫的那一支，
    與啟動 cwd 無關；沒有 sid ⇒ 維持本 slug 最後修改（承認在猜，不跨 slug 瞎猜）。兩邊的 slug 都走
    **生產的** `project_transcript_dir`（`CLAUDE_CONFIG_DIR` 注入假家目錄），路徑風味 Windows／POSIX
    各一組。"""

    _FLAVORS = (("windows", PureWindowsPath("D:/Work/AISDCL_Agent")),
                ("posix", PurePosixPath("/Users/koala/AISDCL_Agent")))
    _SID = "sid-writer-1"

    @staticmethod
    def _touch(path: Path, age: int) -> Path:
        """建一支假逐字稿並把 mtime 設成 `age` 秒前（越小越新）。"""
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("{}\n", encoding="utf-8", newline="\n")
        stamp = time.time() - age
        os.utime(path, (stamp, stamp))
        return path

    def _home(self):
        """假的 `~/.claude`：只有 with 區塊內，`project_transcript_dir` 才解到它底下。"""
        return unittest.mock.patch.dict(
            os.environ, {"CLAUDE_CONFIG_DIR": str(_tmpdir(self, "writer-reader-"))})

    def _cell(self, root: PureWindowsPath | PurePosixPath,
              cwd: PureWindowsPath | PurePosixPath, mode: str, noisy: bool) -> None:
        with self._home():
            written = self._touch(planner.project_transcript_dir(cwd) / f"{self._SID}.jsonl", 600)
            base = planner.project_transcript_dir(root)
            other = self._touch(base / "sid-neighbour.jsonl", 0) if noisy else None
        got, source = harness_feed.pick_transcript(
            base, self._SID if mode == "arg" else None,
            {harness_feed.SESSION_ID_ENV: self._SID} if mode == "env" else {})
        if mode == "none":
            self.assertEqual(got, other or (written if cwd == root else None),
                             "沒有 sid 時必須維持本 slug 最後修改（不跨 slug 猜）")
            self.assertTrue(source.startswith("最後修改"), source)
            return
        label = harness_feed.SOURCE_ENV if mode == "env" else harness_feed.SOURCE_ARG
        self.assertEqual(got, written, "回的不是 writer 寫的那一支（被他窗或他 slug 劫持）")
        if cwd == root:
            self.assertEqual(source, label)
        else:
            self.assertTrue(source.startswith(label) and written.parent.name in source, source)

    def test_a_known_sid_finds_the_writers_file_wherever_the_session_started(self) -> None:
        cells = 0
        for flavor, root in self._FLAVORS:
            wheres = {"root": root, "subdir": root / "AutoClaude",
                      "deeper": root / "AISDLC_SDD" / "AISDLC_SDD_v0.30",
                      "elsewhere": root.parent / "scratch"}
            for where, cwd in wheres.items():
                for mode in ("env", "arg", "none"):
                    for noisy in (False, True):
                        with self.subTest(flavor=flavor, cwd=where, sid=mode, noisy=noisy):
                            self._cell(root, cwd, mode, noisy)
                        cells += 1
        self.assertEqual(cells, 48, "矩陣被悄悄縮小了")

    def test_a_sid_that_exists_nowhere_is_not_replaced_by_a_neighbours_file(self) -> None:
        """任何 slug 都沒有這個 sid ⇒ 環境變數照舊退用本 slug 最後修改並說明「不存在」；明示的 id
        找不到＝`None`。別的 slug 底下別人的檔不是候選。"""
        root = self._FLAVORS[1][1]
        with self._home():
            base = planner.project_transcript_dir(root)
            mine = self._touch(base / "sid-neighbour.jsonl", 5)
            self._touch(planner.project_transcript_dir(root / "AutoClaude")
                        / "sid-elsewhere.jsonl", 0)
        got, source = harness_feed.pick_transcript(
            base, None, {harness_feed.SESSION_ID_ENV: "sid-gone"})
        self.assertEqual(got, mine)
        self.assertTrue(source.startswith("最後修改") and "不存在" in source, source)
        self.assertEqual(harness_feed.pick_transcript(base, "sid-gone", {}),
                         (None, harness_feed.SOURCE_ARG))

    def test_a_sid_with_glob_characters_never_matches_another_session(self) -> None:
        """跨 slug 搜尋用 glob：sid 裡的 `*`／`?`／`[` 不得讓它變成萬用字元而撿到別人的逐字稿。"""
        root = self._FLAVORS[0][1]
        with self._home():
            base = planner.project_transcript_dir(root)
            mine = self._touch(base / "sid-mine.jsonl", 5)
            self._touch(planner.project_transcript_dir(root / "AutoClaude") / "sid-abc.jsonl", 0)
        for bad in ("*", "sid-*", "sid-?bc", "sid-[a]bc"):
            with self.subTest(sid=bad):
                self.assertEqual(harness_feed.pick_transcript(base, bad, {}),
                                 (None, harness_feed.SOURCE_ARG), "明示的 id 被當成萬用字元")
                got, _source = harness_feed.pick_transcript(
                    base, None, {harness_feed.SESSION_ID_ENV: bad})
                self.assertEqual(got, mine, "不合格的環境變數值應視同無效，退用最後修改")

    def test_the_own_slug_wins_and_among_other_slugs_the_newest_wins(self) -> None:
        """同一個 sid 多處都有：本 slug 優先（標籤不帶「跨 slug」）；
        只在他 slug 時取最近寫入的。"""
        root, env = self._FLAVORS[0][1], {harness_feed.SESSION_ID_ENV: self._SID}
        name = f"{self._SID}.jsonl"
        with self._home():
            base = planner.project_transcript_dir(root)
            self._touch(planner.project_transcript_dir(root / "AutoClaude") / name, 900)
            newer = self._touch(planner.project_transcript_dir(root / "scratch") / name, 100)
            self.assertEqual(harness_feed.pick_transcript(base, None, env)[0], newer)
            own = self._touch(base / name, 3000)  # 最舊，但在本 slug
        self.assertEqual(harness_feed.pick_transcript(base, None, env),
                         (own, harness_feed.SOURCE_ENV))

    # DEF-200-478 的 writer oracle：逐字取自真實 harness 寫出的目錄名（本機 projects 普查）。
    # Windows 磁碟機字母保留啟動 shell 給的小寫，reader 從 `resolve()` 拿到大寫——NTFS／APFS 不分
    # 大小寫所以讀得到、字串比對才失配，故用 casefold 比。
    _GOLDEN = ((PureWindowsPath("D:/CursorProject/AISDCL_Agent"), "d--CursorProject-AISDCL-Agent"),
               (PurePosixPath("/Users/koala/AISDCL_Agent"), "-Users-koala-AISDCL-Agent"))

    def test_the_slug_rule_reproduces_what_the_writer_really_wrote(self) -> None:
        """上面的矩陣兩側都走生產的 slug 推導，規則改錯時兩邊一起錯、仍相等；這裡拿真實輸出對。"""
        for cwd, golden in self._GOLDEN:
            with self.subTest(cwd=str(cwd)):
                self.assertEqual(planner.project_transcript_dir(cwd).name.casefold(),
                                 golden.casefold())

    def _reader_cell(self, root, cwd, noisy: bool, label: str) -> None:
        tmp = _tmpdir(self, "writer-reader-")
        cfg = {"set": {"CLAUDE_CONFIG_DIR": str(tmp / "cfg")}, "blank": {"CLAUDE_CONFIG_DIR": "  "},
               "unset": {}}[label]
        home = tmp / "cfg" if label == "set" else tmp / ".claude"  # 預期值獨立算
        env = {"HOME": str(tmp), "USERPROFILE": str(tmp), "CLAUDE_CODE_SESSION_ID": self._SID,
               "CLAUDE_PROJECT_DIR": str(root), **cfg}
        with unittest.mock.patch.dict(os.environ, env):
            if not cfg:
                os.environ.pop("CLAUDE_CONFIG_DIR", None)
            base = planner.project_transcript_dir(root)
            self.assertEqual(base.parent.parent, home, "claude_home() 解到別的家目錄")
            self._touch(home / "projects" / planner.project_transcript_dir(cwd).name
                        / f"{self._SID}.jsonl", 600)
            if noisy:
                self._touch(base / "sid-neighbour.jsonl", 0)  # 他窗剛寫的檔：最後修改的會是它
            readers = {
                "planner": lambda: planner.resolve_transcript_source(repo_root=root)[0],
                "halt 交棒": lambda: qg.resolve_halt_transcript({})[0],
                "哨兵 GC 安全底線": lambda: sentinel_lifecycle._newest_session(base)}
            for name, read in readers.items():
                got = read()
                self.assertEqual(getattr(got, "stem", got), self._SID, f"{name}沒回 writer 那一支")
            # sid 對不上任何檔：halt 標記以 sid 為鍵，不得退用「最後修改」亂猜（那會替他窗寫標記）
            os.environ["CLAUDE_CODE_SESSION_ID"] = "sid-gone"
            self.assertEqual(qg.resolve_halt_transcript({}), (None, "unavailable"))

    def test_every_which_one_is_me_reader_names_the_writers_file(self) -> None:
        """DEF-200-478（受測：三個「哪一支是我」的讀者）：writer 寫在 `<claude 家>/projects/
        <slug(啟動 cwd)>/<sid>.jsonl`，環境變數有 sid ⇒ planner／halt 交棒／哨兵 GC 安全底線回的都
        是那一支，不論啟動位置（根／子目錄＝別的 slug，連本 slug 目錄都可能不存在）、有沒有一支更
        新的他窗檔、`CLAUDE_CONFIG_DIR` 設定／未設／空白（三態各驗一次 `claude_home()`）。"""
        cells = 0
        for flavor, root in self._FLAVORS:
            for where, cwd in (("root", root), ("subdir", root / "AutoClaude")):
                for noisy in (False, True):
                    for label in ("set", "unset", "blank"):
                        with self.subTest(flavor=flavor, cwd=where, noisy=noisy, home=label):
                            self._reader_cell(root, cwd, noisy, label)
                        cells += 1
        self.assertEqual(cells, 24, "矩陣被悄悄縮小了")


class StartModelOfTest(unittest.TestCase):
    """DEF-200-432（受測：`harness_feed.start_model_of`，純函式）：簡報額度行的 active model，順序
    payload `model` → 逐字稿最後模型 → 同 sid feed `model.id`；逐字稿檔還沒建時也要退到 feed。"""

    def setUp(self) -> None:
        self.tmp = _tmpdir(self, "start-model-")
        env = unittest.mock.patch.dict(
            os.environ, {guard.CONTEXT_FEED_DIR_ENV: str(self.tmp)}, clear=False)
        env.start()
        self.addCleanup(env.stop)
        self.missing = self.tmp / "sess-harness.jsonl"  # 刻意不建

    def test_the_payload_model_beats_the_transcript_and_the_feed(self) -> None:
        ts = _write_jsonl(self.tmp / "sess-harness.jsonl", [1000], model="claude-sonnet-5")
        _write_feed(self.tmp, {**_FEED_SAMPLE, "model": {"id": "claude-opus-5"}})
        self.assertEqual(
            harness_feed.start_model_of({"model": "claude-fable-5-1"}, ts, guard), "fable")

    def test_without_a_payload_model_the_transcript_beats_the_feed(self) -> None:
        ts = _write_jsonl(self.tmp / "sess-harness.jsonl", [1000], model="claude-sonnet-5")
        _write_feed(self.tmp, _FEED_SAMPLE)  # feed 說 fable
        self.assertEqual(harness_feed.start_model_of({}, ts, guard), "sonnet")

    def test_a_transcript_that_does_not_exist_yet_still_falls_back_to_the_feed(self) -> None:
        _write_feed(self.tmp, _FEED_SAMPLE)
        self.assertFalse(self.missing.exists(), "夾具前提：逐字稿檔不存在")
        self.assertEqual(harness_feed.start_model_of({}, self.missing, guard), "fable")
        self.assertIsNone(harness_feed.active_model_of(self.missing, guard),
                          "對照：active_model_of 對不存在的檔回 None（本函式為何不能只靠它）")

    def test_a_zero_assistant_transcript_falls_back_to_the_feed(self) -> None:
        ts = _write_jsonl(self.tmp / "sess-harness.jsonl", [])
        _write_feed(self.tmp, _FEED_SAMPLE)
        self.assertEqual(harness_feed.start_model_of({}, ts, guard), "fable")

    def test_an_existing_transcript_with_an_unrecognised_model_is_not_overruled_by_the_feed(
            self) -> None:
        """與 `--pace` 同規則：逐字稿有 model 字串（哪怕認不出家族）就以它為準；全無才退 feed。"""
        ts = _write_jsonl(self.tmp / "sess-harness.jsonl", [1000])  # 預設模型 claude-test-double-3
        _write_feed(self.tmp, _FEED_SAMPLE)  # feed 說 fable
        self.assertIsNone(harness_feed.active_model_of(ts, guard), "夾具前提")
        self.assertIsNone(harness_feed.start_model_of({}, ts, guard))

    def test_nothing_known_is_none(self) -> None:
        self.assertIsNone(harness_feed.start_model_of({}, self.missing, guard))
        self.assertIsNone(harness_feed.start_model_of({}, None, guard))
        self.assertIsNone(harness_feed.start_model_of(None, None, guard))  # type: ignore[arg-type]

    def test_an_unrecognisable_payload_model_falls_through(self) -> None:
        """認不出家族的 `model`（未來新模型名、空字串、非字串）不得吞掉後面兩階。"""
        _write_feed(self.tmp, _FEED_SAMPLE)
        for junk in ("mystery-9", "", None, 42, {"id": "x"}):
            with self.subTest(model=junk):
                self.assertEqual(
                    harness_feed.start_model_of({"model": junk}, self.missing, guard), "fable")

    def test_a_payload_model_needs_no_transcript_at_all(self) -> None:
        self.assertEqual(
            harness_feed.start_model_of({"model": "claude-opus-5"}, None, guard), "opus")


class SessionStartBriefIsModelAwareTest(unittest.TestCase):
    """DEF-200-432（接線面：`guard.main()` 的 SessionStart 分支 → `session_brief.
    sessionstart_brief(guard=…)`）：簡報額度行此前不帶 `active_model` ⇒ 與 `--pace` 判定分歧
    （簡報 `cap=8 band=notice`／`--pace` `cap=1 band=prepare`）。期望值取自真的 `decide()`。"""

    def setUp(self) -> None:
        self.tmp = _tmpdir(self, "brief-model-wire-")
        (self.tmp / "hb").mkdir()
        self.transcript = self.tmp / "sid-brief.jsonl"  # 刻意不建：新視窗那一刻它還不存在
        self.now = datetime.now(UTC).astimezone()
        self.state = _scoped_quota_state(self.now)
        env = unittest.mock.patch.dict(os.environ, {
            guard.CONTEXT_FEED_DIR_ENV: str(self.tmp),
            endurance_env.HANDBACK_DIR_ENV: str(self.tmp / "hb"),
            guard.SENTINEL_OFF_ENV: "1"}, clear=False)
        env.start()
        self.addCleanup(env.stop)
        self.seen: list[tuple[str, str]] = []
        emit = lambda event, msg, *_: self.seen.append((event, msg)) is None  # noqa: E731
        for target, name, value in ((guard.quota_gate, "read_quota",
                                     lambda now, path=None: self.state),
                                    (guard, "emit_to_model", emit)):
            patcher = unittest.mock.patch.object(target, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def _expect(self, active_model: str | None) -> tuple[str, ...]:
        return _decided_verdict(self.state, self.now, active_model)

    def _write_feed(self, model_id: str) -> None:
        _write_feed(self.tmp, {**_FEED_SAMPLE, "session_id": "sid-brief",
                               "model": {"id": model_id}})

    def _brief(self, **payload: object) -> str:
        body = {"hook_event_name": "SessionStart", "transcript_path": str(self.transcript),
                **payload}
        with unittest.mock.patch.object(guard, "read_payload", return_value=body):
            self.assertEqual(guard.main(), 0)
        briefs = [m for _event, m in self.seen if "[SDD-CTX-GUARD]" in m]
        self.assertEqual(len(briefs), 1, "SessionStart 沒有送出真實數字簡報")
        self.seen.clear()
        return briefs[0]

    def test_a_fresh_window_brief_speaks_the_pace_verdict_when_the_feed_says_fable(self) -> None:
        self._write_feed("claude-fable-5-1")
        got = self._brief()
        self.assertEqual(_brief_verdict(got), self._expect("fable"),
                         "簡報額度行沒按 Fable 算 ⇒ 仍比 --pace 寬")
        self.assertNotEqual(self._expect("fable"), self._expect(None), "夾具對模型沒有鑑別力")
        self.assertIn("model=Fable", got)
        self.assertIn(" mdl=fable", got)  # QVD C10：模型在判決行 mdl= 欄

    def test_the_payload_model_alone_is_enough(self) -> None:
        got = self._brief(model="claude-fable-5-1")
        self.assertEqual(_brief_verdict(got), self._expect("fable"))

    def test_another_model_keeps_the_fable_axis_out(self) -> None:
        self._write_feed("claude-sonnet-5-5")
        got = self._brief()
        self.assertEqual(_brief_verdict(got), self._expect(None))
        self.assertIn(" mdl=sonnet", got)

    def test_nothing_known_is_the_legacy_brief(self) -> None:
        got = self._brief()
        self.assertEqual(_brief_verdict(got), self._expect(None))
        self.assertNotIn("active_model", got)

    def test_the_real_launcher_path_wires_the_guard_module_too(self) -> None:
        """production 的 hook 經 `_hook_launcher.py` 以 `runpy.run_path` 起，`guard` 指到暫時模組——
        in-process 的 `guard.main()` 測不到，故子行程真跑一次。"""
        tmp = _tmpdir(self, "brief-launcher-")
        _quota_cache(tmp, None, extra=(("session", 5.0, 3600.0),
                                       ("weekly_scoped", 90.0, 3 * 86400.0)),
                     scope_models={"weekly_scoped": "Fable"})
        launcher = _REPO_ROOT / ".claude" / "hooks" / "_hook_launcher.py"

        def run(**payload: object) -> str:
            body = {"hook_event_name": "SessionStart",
                    "transcript_path": str(tmp / "sid-launch.jsonl"), **payload}
            proc = subprocess.run(  # child-encoding-ok: launcher 轉手 runpy，guard 自帶 UTF-8
                [sys.executable, str(launcher), ".claude/hooks/context_budget_guard.py"],
                input=json.dumps(body), env=_isolated_env(tmp), capture_output=True,
                encoding="utf-8", errors="replace", timeout=180, check=False)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            briefs = [o["additionalContext"] for o in _emitted(proc.stdout)
                      if "[SDD-CTX-GUARD]" in o["additionalContext"]]
            self.assertEqual(len(briefs), 1, proc.stdout + proc.stderr)
            return briefs[0]

        blind = run()
        aware = run(model="claude-fable-5-1")
        self.assertNotIn("binding=weekly_scoped", blind, "夾具對模型沒有鑑別力")
        self.assertIn("binding=weekly_scoped", aware,
                      "launcher 路徑沒把 guard 傳進 sessionstart_brief ⇒ 簡報仍不知道模型")
        self.assertIn(" mdl=fable", aware)


class ActiveModelFallsBackToFeedInTheGuardTest(unittest.TestCase):
    """DEF-200-433（受測：`context_budget_guard.main()` 的 `active_model` 解析）：此前只讀逐字稿 ⇒
    新視窗首輪模型軸被排除，比 `--pace`（DEF-200-424 起退用 feed）寬。spy 攔 `quota_gate.quota_gate`
    收到的 `active_model`，並與 planner 的 `harness_feed.active_model_of` 逐格對照（同尺）。"""

    def setUp(self) -> None:
        self.tmp = _tmpdir(self, "guard-model-")
        env = unittest.mock.patch.dict(
            os.environ, {guard.CONTEXT_FEED_DIR_ENV: str(self.tmp)}, clear=False)
        env.start()
        self.addCleanup(env.stop)
        self.seen: list[object] = []
        spy = unittest.mock.patch.object(
            guard.quota_gate, "quota_gate",
            side_effect=lambda payload, **kw: self.seen.append(kw.get("active_model", "<未傳>")))
        spy.start()
        self.addCleanup(spy.stop)
        noop = unittest.mock.patch.object(guard, "arm_when_earned", lambda t: None)
        noop.start()
        self.addCleanup(noop.stop)

    def _feed(self, sid: str, model_id: object = "claude-fable-5-1", **over: object) -> None:
        _write_feed(self.tmp, {**_FEED_SAMPLE, "session_id": sid, "model": {"id": model_id},
                               **over})

    def _active(self, transcript: Path | None, event: str = "PreToolUse") -> object:
        payload: dict = {"hook_event_name": event, "tool_name": "Read"}
        if transcript is not None:
            payload["transcript_path"] = str(transcript)
        self.seen.clear()
        with unittest.mock.patch.object(guard, "read_payload", return_value=payload), \
                contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(guard.main(), 0)
        self.assertEqual(len(self.seen), 1, "額度閘沒被問到恰好一次 ⇒ 接線斷了")
        return self.seen[0]

    def test_a_fresh_transcript_takes_the_model_from_the_feed_like_pace_does(self) -> None:
        ts = _write_jsonl(self.tmp / "sid-fresh.jsonl", [])
        self._feed("sid-fresh")
        self.assertEqual(guard.scan_transcript(ts), (None, 0, None), "夾具前提：逐字稿零 assistant")
        self.assertEqual(self._active(ts), "fable")
        self.assertEqual(self._active(ts, "PostToolUse"), "fable")
        self.assertEqual(harness_feed.active_model_of(ts, guard), "fable", "planner 那把尺")

    def test_a_transcript_that_does_not_exist_yet_still_takes_the_feed(self) -> None:
        self._feed("sid-nofile")
        self.assertEqual(self._active(self.tmp / "sid-nofile.jsonl"), "fable")

    def test_the_transcript_model_beats_the_feed(self) -> None:
        ts = _write_jsonl(self.tmp / "sid-both.jsonl", [1000], model="claude-sonnet-5")
        self._feed("sid-both")  # feed 說 fable
        self.assertEqual(self._active(ts), "sonnet", "feed 蓋過了逐字稿 ⇒ 與 --pace 不同尺")
        self.assertEqual(harness_feed.active_model_of(ts, guard), "sonnet")

    def test_nothing_known_stays_none(self) -> None:
        ts = _write_jsonl(self.tmp / "sid-blank.jsonl", [])
        self.assertIsNone(self._active(ts), "沒有 feed 卻憑空猜了模型")
        self.assertIsNone(harness_feed.active_model_of(ts, guard))
        self.assertIsNone(self._active(None), "payload 沒給逐字稿路徑 ⇒ 沒有 sid 可查 feed")

    def test_a_foreign_broken_or_unrecognisable_feed_is_not_believed(self) -> None:
        ts = _write_jsonl(self.tmp / "sid-picky.jsonl", [])
        feed = self.tmp / "sid-picky.json"
        good = {**_FEED_SAMPLE, "session_id": "sid-picky"}
        cases = {
            "session_id 不符": json.dumps({**good, "session_id": "someone-else"}),
            "壞 JSON": "{not json",
            "不是物件": "[1, 2]",
            "缺 model 鍵": json.dumps({k: v for k, v in good.items() if k != "model"}),
            "model.id 認不出家族": json.dumps({**good, "model": {"id": "mystery-9"}}),
            # 邊角：feed 不合格到連 window 都不採用時，模型也不採用（共用 `read_context_feed()`）。
            "缺 context_window_size": json.dumps({**good, "context_window": {}}),
        }
        feed.write_text(json.dumps(good), encoding="utf-8")
        self.assertEqual(self._active(ts), "fable", "對照組：好 feed 讀得到")
        for name, raw in cases.items():
            with self.subTest(name):
                feed.write_text(raw, encoding="utf-8")
                self.assertIsNone(self._active(ts))
                self.assertIsNone(harness_feed.active_model_of(ts, guard))


class SimulationProbeSelftestTest(unittest.TestCase):
    """PRD §11 驗收探針（§11.1／§11.2／§11.7／§11.8）自證必須 rc=0（ARCH-13：此前只鎖兩支）。"""

    _PROBES = (("zero_token_patrol_sim.py", ["--selftest"], "全數符合"),
               ("day_long_relay_sim.py", ["--selftest"], "全數符合"),
               ("pacing_simulator.py", ["--selftest"], "FAIL 0"),
               ("zero_token_telemetry_window.py", ["--selftest"], "自證：6/6"),
               ("two_project_fanout_probe.py", [], None),
               ("engine_resume_job_sim.py", ["--selftest"], "自證：14/14"))

    def test_each_simulation_probe_selftest_passes(self) -> None:
        for probe, flags, phrase in self._PROBES:  # 模擬器狀態住記憶體（逾 300 s＝又走回落盤）
            argv = [sys.executable, str(_REPO_ROOT / "tools" / "probe" / probe), *flags]
            done = subprocess.run(
                argv, capture_output=True, encoding="utf-8", errors="replace", timeout=300,
                check=False, env={**os.environ, "AUTOSDD_SENTINEL_OFF": "1"})
            self.assertEqual(done.returncode, 0, probe + done.stdout[-1500:] + done.stderr[-500:])
            if phrase:
                self.assertIn(phrase, done.stdout, probe)


class SentinelParkTakeoverWiringTest(unittest.TestCase):
    """tools/session_resume_planner.py::_sentinel_tick：每次巡邏呼叫哨兵接手 park 失敗
    （QW Q3，REQ-QW-36；判準本體與行為測試在 test_sessionctl_park_q3.py::TakeoverTest）。"""

    def test_the_patrol_calls_the_park_takeover_before_it_logs_the_wake(self) -> None:
        """WHY 在 `sentinel_woken` 之前：接手讀「上次巡邏」＝日誌裡最後一筆 `sentinel_woken`，先寫了
        本次的就會把本次當成上次、永遠判「失敗早於上次巡邏」。接線漏掉＝park 失敗沒有第二道網。"""
        tree = ast.parse((_REPO_ROOT / "tools" / "session_resume_planner.py").read_text(
            encoding="utf-8"))
        func = next(n for n in ast.walk(tree)
                    if isinstance(n, ast.FunctionDef) and n.name == "_sentinel_tick")
        calls = sorted(((n.lineno, n) for n in ast.walk(func) if isinstance(n, ast.Call)),
                       key=lambda pair: pair[0])
        takeover = [ln for ln, n in calls if isinstance(n.func, ast.Attribute)
                    and n.func.attr == "on_patrol"]
        woke = [ln for ln, n in calls if isinstance(n.func, ast.Name)
                and n.func.id == "append_log" and n.args and len(n.args) > 1
                and isinstance(n.args[1], ast.Constant) and n.args[1].value == "sentinel_woken"]
        self.assertTrue(takeover and woke, (takeover, woke))
        self.assertLess(takeover[0], woke[0])


class RefreshSlotScopeFollowsTheCacheHomeTest(unittest.TestCase):
    """DEF-200-688（`tools/lib/quota_gate.py`）：補量名額的範圍＝快取家，不是全機。
    WHY：名額全機一份、讀數卻可改指別處（RealVerify 沙盒的 `qcache/`）時，搶輸者等的是寫進
    **另一個**目錄的讀數 ⇒ 永遠 `no-cache`（RV-K2B ENV 的成因）。無人行程補量失敗也必須留痕。"""

    def setUp(self) -> None:
        self.tmp = _tmpdir(self, "slot-scope-")
        self.home = {name: self.tmp / name for name in "AB"}
        self.home["A"].mkdir()  # B 不建：首次用的快取家（新機器／沙盒空 qcache/，RV-PX08／23）
        self.cache = self.home["A"] / "c.json"
        good = json.loads(_quota_cache(self.tmp, 40.0).read_text(encoding="utf-8"))
        self.meter = _FakeMeter("ok", good)
        for name, value in (("quota_cache_path", lambda: self.cache), ("quota_meter", self.meter),
                            ("quota_trace_path", lambda: self.tmp / "trace.jsonl"),
                            ("degraded_stamp_path", lambda source: self.tmp / f"s-{source}"),
                            ("burn_ledger_path", lambda: self.tmp / "burn.jsonl"),
                            ("fanout_ledger_path", lambda: self.tmp / "l.d"),
                            ("quota_latch_path", lambda: self.tmp / "latch.json")):
            old = getattr(qg, name)
            setattr(qg, name, value)
            self.addCleanup(setattr, qg, name, old)
        old = qg.pace_contract.contract_path
        qg.pace_contract.contract_path = lambda: self.tmp / "autosdd_pace.json"
        self.addCleanup(setattr, qg.pace_contract, "contract_path", old)

    def test_stamp_sits_beside_the_cache_it_guards(self) -> None:
        a = qg.refresh_stamp_path()
        self.cache = self.home["B"] / "c.json"
        b = qg.refresh_stamp_path()
        self.assertEqual((a.parent, b.parent), (self.home["A"], self.home["B"]))

    def test_another_cache_home_gets_its_own_slot_and_measures(self) -> None:
        qg.refresh_stamp_path().write_text("", encoding="utf-8")   # 家 A 的名額已被佔
        self.cache = self.home["B"] / "c.json"                     # 沙盒：另一個快取家
        state = qg.pace_state(datetime.now().astimezone())
        self.assertTrue(state.usable(), "沙盒須用自己的名額補量到真讀數，而不是 no-cache")
        self.assertTrue(self.cache.is_file(), "家目錄尚未建立時仍須佔到名額並寫出快取")

    def test_a_failed_measure_by_the_winner_leaves_a_trace(self) -> None:
        self.meter.reading, self.meter.reason = None, "http-401"
        qg.pace_state(datetime.now().astimezone())
        self.assertIn("http-401", (self.tmp / "trace.jsonl").read_text(encoding="utf-8"))


def tearDownModule() -> None:
    """把測試期間累積、卻沒有任何斷言在讀的模型訊息**排掉**（R91）。
    史料搬至 CrossPlatform_R189_SessionGate_Family_Lock_Audit_Evidence.md〈九-F〉§64。"""
    sentinel_lifecycle.fence_exit(_MODULE_FENCES.pop())  # 與 setUpModule 的進入後進先出成對
    with contextlib.redirect_stdout(io.StringIO()):
        qg.flush_to_model()


if __name__ == "__main__":
    unittest.main()
