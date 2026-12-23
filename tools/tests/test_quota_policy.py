"""`tools/lib/quota_policy.py` 的機械物（R82 HELM-04 規格 M1~M10）。

每一支都帶**合成注入紅綠自證**：注入錯誤形態必須被判準抓到（紅），正確形態必須
放行（綠）。只斷言「今天的實作是綠的」不算機械物——本 repo 分群實測「鎖存在但沒有
鑑別力」曾是最大的一桶。

🔴 **本檔的射程只到判讀層本身**（接線是第二步，由持有 hook／meter／adapter 的包做）。
以下四個半條在本包**結構上驗不到**，已逐條標明，不得被讀成「已驗證」：
  · M8 的「adapter 讀得到 /2 快取」——adapter 與 meter 兩支檔本包一行都不准動；
    本檔只交付**純文字判準** ＋ 對現存兩支檔的「兩邊 SCHEMA 必須相等」比對。
  · M9 的端到端半（`quota_gate` 連呼 21 次）——`quota_gate` 住 hook，本包不動 hook。
  · M10 的 spy 半（`quota_gate` 必須恰好呼叫 `decide` 一次）——同上。
  · ✅ **M5 靜態半的四個掃描面已於 R82／C4 全數轉成硬 gate**（見
    `TestM5EveryScanSurfaceIsGatedHard`；立案史料＝R89 收尾證據檔）。
本檔另外釘住**本層**可釘的那一半：`Decision` 的建構點必須唯一（＝`decide`），
讓「hook 裡再長出第二條自己推導 band/cap 的路徑」在接線時就沒有可抄的樣板。

🔴 **本檔各鎖的立案史料原文一律住 `docs/06_quality/CrossPlatform_R89_Closure_Evidence.md`**
（R89 起的搬遷體例：判準與判準的理由留在本檔，事故數字／裁決逐字／舊版形態進證據檔）。
下文以「R89 收尾證據檔」指稱它——**指標的家只有這一處**，逐處複寫完整路徑會讓同一份
知識住十幾個家，而其中只有一個會被人改（本 repo 對 `Find-GitBash` 已下過同型判決）。

執行：python -m unittest test_quota_policy -v   （cwd＝tools/tests）
"""
from __future__ import annotations

import ast
import contextlib
import dataclasses
import inspect
import io
import itertools
import json
import os
import random
import re
import shutil
import subprocess
import sys
import time
import unittest
from _temp_scope import tempfile
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest import mock

_HERE = Path(__file__).resolve()
_REPO = _HERE.parents[2]
sys.path.insert(0, str(_REPO / "tools" / "lib"))
# 🔴 判準本體（M2／M5／M7／M10 ＋ R86 三缺陷）住 `tools/lib/quota_criteria.py`，本檔只留
# 「呼叫判準 ＋ 斷言」；理由見該檔檔頭。**鑑別力不得下降**（搬家後注入自證全數重跑）。
import endurance_env as EE  # noqa: E402  # R102：可得性軸持久化的目錄 SSOT  round-label-ok
import pace_contract as PC  # noqa: E402
import quota_availability as QA  # noqa: E402  # R102：可得性軸遲滯狀態機（§4.2.4a）  round-label-ok
import quota_boot_check as QBC  # noqa: E402  # R102／R16：啟動自檢（H6／H7）  round-label-ok
import quota_criteria as QC  # noqa: E402
import quota_gate as QG  # noqa: E402  # R95 修4：halt 動作接線面（waker 注入驗證）
import quota_ledger as QL  # noqa: E402  # R102：`with_lock()` 互斥原語（F24 修復）  round-label-ok
import quota_messages as QM  # noqa: E402  # R95 修4：halt 多軸 reset 裁決的家
import quota_meter as M  # noqa: E402
import quota_pace as W  # noqa: E402
import quota_policy as Q  # noqa: E402
import quota_stability as QS  # noqa: E402  # R102：併發上限死區/變化率/最小停留時間  round-label-ok
import sentinel_lifecycle as SL  # noqa: E402  # DEF-200-446：模組級圍籬原語
from _bounded_wait import wait_for_exit  # noqa: E402

from lib.sessionctl import ruling_io as RIO  # noqa: E402  # QVD §9：pace_report 搬出 hub

_MODULE_SRC = (_REPO / "tools" / "lib" / "quota_policy.py").read_text(encoding="utf-8")

_MODULE_FENCES: list[dict] = []  # DEF-200-446：模組級圍籬 handle 堆疊（後進先出）


def setUpModule() -> None:  # DEF-200-446：單模組直跑也不得碰真實 TEMP／快取目錄
    _MODULE_FENCES.append(SL.fence_enter())


def tearDownModule() -> None:
    SL.fence_exit(_MODULE_FENCES.pop())


#: 固定時刻（aware）。刻意不用 `datetime.now()`——判準不得隨掛鐘漂移。
NOW = datetime(2026, 8, 9, 5, 15, 3, tzinfo=UTC)
P = Q.DEFAULT_POLICY

_INF = float("inf")


def at(minutes: float | None) -> str | None:
    """把「幾分鐘後 reset」寫成**伺服器形態的原字串**（帶 offset，不轉本地）。"""
    if minutes is None:
        return None
    return (NOW + timedelta(minutes=minutes)).isoformat()


def axis(kind: str, pct: float, minutes: float | None, **kw) -> Q.Axis:
    return Q.Axis(kind=kind, pct=pct, resets_at=at(minutes), **kw)


def state(*specs, reason: str = "ok", source: str = "endpoint") -> Q.QuotaState:
    axes = tuple(axis(k, p, m) for k, p, m in specs)
    return Q.QuotaState(axes=axes, measured_at=NOW.isoformat(),
                        source=source, reason=reason)


# ═══════════════════════════════════════════════════════════════════════════
# 決策表：規格 S4 的 15 列，直接當參數表用
# ═══════════════════════════════════════════════════════════════════════════
#: `(標籤, state, 期望 cap, 期望 rec, 期望 binding.kind, 語意)`
_TABLE = [
    ("S4-1 不緊的長期程軸不得吃掉加速",
     state(("session", 0, 30), ("weekly_all", 20, 8640)), None, 16, "weekly_all"),
    ("S4-2 加速真的看得到（單軸）",
     state(("session", 0, 30)), None, 16, "session"),
    ("S4-3 今天的實測活值",
     state(("session", 61, 13.5), ("weekly_all", 57, 8233)), 4, 4, "weekly_all"),
    ("S4-4 79%@3min",
     state(("session", 79, 3)), 4, 2, "session"),
    ("S4-5 79%@240min",
     state(("session", 79, 240)), 4, 2, "session"),
    ("S4-6 79%@6d",
     state(("session", 79, 8640)), 2, 1, "session"),
    ("S4-7 A：短期程高水位",
     state(("session", 90, 34), ("weekly_all", 20, 8640)), 2, 1, "session"),
    ("S4-8 B：長期程高水位",
     state(("session", 10, 34), ("weekly_all", 90, 8640)), 1, 1, "weekly_all"),
    ("S4-9 55%@6d（50 錨點生效）",
     state(("session", 55, 8640)), 4, 2, "session"),
    ("S4-10 75%@6d（70 錨點生效）",
     state(("session", 75, 8640)), 2, 1, "session"),
    ("S4-11 96% halt 絕對",
     state(("session", 96, 20), ("weekly_all", 20, 8640)), 0, 0, "session"),
    ("S4-12 任一軸 halt 即全域 halt",
     state(("session", 10, 20), ("weekly_all", 96, 8640)), 0, 0, "weekly_all"),
    ("S4-13 spend 88%（無 reset）",
     state(("spend", 88, None)), 1, 1, "spend"),
    ("S4-14 時鐘偏移（強制不加速）",
     state(("session", 0, -5)), None, 8, "session"),
    # 🔴 R100／PRD §4.1.5 F1：`4` → `2`。這一列的字面此前恰好等於 `cap_converge`
    # ⇒ 「完全量不到」與「量到 70%」在致動器上同一個 cap＝量不到**沒有**換來收緊，
    # 而列名寫的是「不是不設限」——它守住了下界，卻讓上界名存實亡。放回 4 即再度與
    # `cap_converge` 相等（那是本列的紅綠線，也是 `Unmeasured...PrepareBandTest` 的分母）。
    ("S4-15 量不到＝degraded（收斂到 cap_prepare 語意），不是不設限",
     Q.QuotaState(axes=(), measured_at=NOW.isoformat(), source="cache",
                  reason="stale-cache"), 2, 2, None),
]


class TestDecisionTable(unittest.TestCase):
    """規格 S4 的 15 列逐列釘住（parametrized；一列一個 subTest）。"""

    def test_every_row_of_the_spec_table(self) -> None:
        for label, st, want_cap, want_rec, want_binding in _TABLE:
            with self.subTest(row=label):
                d = Q.decide(st, NOW, P)
                got_binding = d.binding.kind if d.binding else None
                self.assertEqual(d.cap, want_cap, f"{label}: cap")
                self.assertEqual(d.recommended_fanout, want_rec, f"{label}: rec")
                self.assertEqual(got_binding, want_binding, f"{label}: binding")

    def test_the_two_anchors_the_helm_asked_for_now_exist(self) -> None:
        """實測坐實今天 `pct=55` 與 `pct=75` 都回 `normal/None` ⇒ 兩錨點不存在。"""
        self.assertEqual(Q.pct_band(55, P), Q.BAND_NOTICE)
        self.assertEqual(Q.pct_band(75, P), Q.BAND_CONVERGE)
        self.assertNotEqual(Q.axis_cap(55, 8640, P), Q.axis_cap(75, 8640, P))

    def test_band_boundaries_on_both_sides_of_every_anchor(self) -> None:
        """0/50/70/85/95 各自的上下鄰域（`>=` 與 `>` 差一個 pp 就是整帶錯位）。"""
        cases = [
            (0.0, Q.BAND_FREE), (49.9, Q.BAND_FREE),
            (50.0, Q.BAND_NOTICE), (50.1, Q.BAND_NOTICE), (69.9, Q.BAND_NOTICE),
            (70.0, Q.BAND_CONVERGE), (84.9, Q.BAND_CONVERGE),
            (85.0, Q.BAND_PREPARE), (94.9, Q.BAND_PREPARE),
            (95.0, Q.BAND_HALT), (100.0, Q.BAND_HALT),
        ]
        for pct, want in cases:
            with self.subTest(pct=pct):
                self.assertEqual(Q.pct_band(pct, P), want)

    def test_horizon_boundaries_on_both_sides(self) -> None:
        """30／360 兩條線的鄰域；`None` 自成一檔。"""
        cases = [
            (0.0, Q.AXIS_NEAR), (30.0, Q.AXIS_NEAR), (30.1, Q.AXIS_MID),
            (360.0, Q.AXIS_MID), (360.1, Q.AXIS_FAR), (None, Q.AXIS_NONE),
        ]
        for minutes, want in cases:
            with self.subTest(minutes=minutes):
                self.assertEqual(Q.horizon_band(minutes, P), want)


class TestTheTableIsProducedByTheRuleNotByHand(unittest.TestCase):
    """🔴 上表每一列都必須從**寫下來的聚合規則**重算得到（本測試不呼叫 `decide()`，
    照 `quota_policy` 檔頭的 cap／rec 兩式獨立重算——兩條互不相干的算法對得上，才排除
    「表是照著實作抄的」）。S4 表兩列與交件時判定不同的歸因＝R95 Pace 證據檔 §7.4；
    規則原文與重算取捨全文＝同檔 §7-R95-L1。
    """

    def test_every_row_follows_from_the_documented_rule(self) -> None:
        for label, st, want_cap, want_rec, _ in _TABLE:
            if not st.axes:
                continue
            with self.subTest(row=label):
                readings = Q.axes_of(st, NOW, P)
                cap = min(QC.cap_num(r.cap) for r in readings)
                base = min(Q._base_rec(r.band, P) for r in readings)
                rec = Q._bound(Q._clamp(int(base * Q._pace_of(readings, P)), P),
                               None if cap == _INF else int(cap))
                live = [r.minutes for r in readings if r.minutes is not None
                        and not {Q.NOTE_ELAPSED, Q.NOTE_SKEW} & set(r.note.split("+"))]
                if live and min(live) < P.wrap_minutes:   # 收尾保留段：只動 rec，不動 cap
                    rec = min(rec, P.cap_prepare)
                self.assertEqual(cap, QC.cap_num(want_cap), f"{label}: cap")
                self.assertEqual(rec, want_rec, f"{label}: rec")

    def test_every_axis_recommendation_stays_under_its_own_cap(self) -> None:
        """逐軸也必須 `rec <= cap`——否則跨軸那一層是在替單軸的矛盾擦屁股。"""
        for _label, st, *_ in _TABLE:
            for r in Q.axes_of(st, NOW, P):
                with self.subTest(kind=r.axis.kind, band=r.band):
                    self.assertLessEqual(float(r.recommended), QC.cap_num(r.cap))


# ═══════════════════════════════════════════════════════════════════════════
# M1 兩個相反情境必須得到不同且**方向正確**的 cap（本案頭號鎖）
# ═══════════════════════════════════════════════════════════════════════════
_A = state(("session", 90, 34), ("weekly_all", 20, 8640))   # 短期程高水位
_B = state(("session", 10, 34), ("weekly_all", 90, 8640))   # 長期程高水位


def m1_problems(cap_of) -> list[str]:
    """判準本體：`cap(A)` 必須**嚴格大於** `cap(B)`。刻意不斷言「binding／reset 分支
    ／訊息不同」——那三條今天就是綠的，寫進去就是零鑑別力的鎖。"""
    a, b = QC.cap_num(cap_of(_A)), QC.cap_num(cap_of(_B))
    if a <= b:
        return [f"cap(A)={a} 未嚴格大於 cap(B)={b}：短期程與長期程被壓成同一件事"]
    return []


def _worst_cap(st: Q.QuotaState) -> int | None:
    """注入形態＝shipped 的 `worst()`：只看 max(pct)，horizon 一律當 mid。"""
    worst = max(a.pct for a in st.axes)
    return Q._cap_for(Q.pct_band(worst, P), Q.AXIS_MID, P)


class TestM1OppositeScenariosDiverge(unittest.TestCase):
    def test_green_the_real_implementation_passes(self) -> None:
        self.assertEqual(m1_problems(lambda s: Q.decide(s, NOW, P).cap), [])

    def test_red_the_shipped_scalar_version_fails(self) -> None:
        """注入：換回 `max(pct)` 單軸版 ⇒ A 與 B 皆 cap=2 ⇒ 判準必紅。"""
        self.assertEqual(_worst_cap(_A), _worst_cap(_B))
        self.assertTrue(m1_problems(_worst_cap), "注入了缺陷卻沒轉紅＝零鑑別力")

    def test_regression_pin_todays_live_reading(self) -> None:
        """迴歸釘（**非鑑別力來源**）：今天的實測活值 ＋ session 那一列必須在。"""
        d = Q.decide(state(("session", 61, 13.5), ("weekly_all", 57, 8233)), NOW, P)
        self.assertEqual(d.cap, 4)
        self.assertEqual(d.binding.kind, "weekly_all")
        kinds = [r.axis.kind for r in d.per_axis]
        self.assertIn("session", kinds, "session 那一列在消費端不得結構性缺席")

    def test_is_active_is_never_used_to_pick_a_bucket(self) -> None:
        """五次觀測 `is_active` 都等於 argmax，但五次一致不構成契約：把它掛到低水位
        那一軸，決策必須一個位元都不變（否則＝`worst()` 換個寫法再犯一次）。"""
        plain = state(("session", 10, 34), ("weekly_all", 90, 8640))
        flagged = Q.QuotaState(
            axes=(axis("session", 10, 34, is_active=True),
                  axis("weekly_all", 90, 8640, is_active=False)),
            measured_at=NOW.isoformat(), source="endpoint")
        d1, d2 = Q.decide(plain, NOW, P), Q.decide(flagged, NOW, P)
        self.assertEqual((d1.cap, d1.recommended_fanout, d1.binding.kind),
                         (d2.cap, d2.recommended_fanout, d2.binding.kind))

    def test_group_is_never_used_to_classify(self) -> None:
        """四個 top-level 桶實測**一個 `group` 欄都沒有** ⇒ group 只能當標籤。"""
        without = Q.decide(state(("five_hour", 79, 3)), NOW, P)
        with_group = Q.decide(Q.QuotaState(
            axes=(axis("five_hour", 79, 3, group="weekly"),),
            measured_at=NOW.isoformat(), source="endpoint"), NOW, P)
        self.assertEqual(without.cap, with_group.cap)
        self.assertEqual(without.band, with_group.band)


# ── R89 `is_active`／`severity`：接好卻沒有電的線（通電不得改判）────────────────
# 🔴 判準的**立案史料原文**（為何交付條件的字面不可滿足、抹回聲欄的判準為何更強、
#    反向判準為何必要）＝`tools/lib/quota_meter.py` 的〈R89 觀測欄〉段，本節不複寫。
#: 新帳號（Team）payload 形狀，2026-08-15 真機節錄（時間欄改為相對 NOW）。與舊帳號的
#: 形狀差異即本節要驗的兩點：`extra_usage` 各欄皆 `None`（⇒ 不成一個軸）、多 `weekly_scoped`。
_R89_TEAM = {
    "five_hour": {"utilization": 6.0, "resets_at": at(264), "limit_dollars": None},
    "seven_day": {"utilization": 1.0, "resets_at": at(9624)},
    "nimbus_quill": {"utilization": 0.0, "resets_at": None},
    "extra_usage": {"is_enabled": False, "monthly_limit": None, "used_credits": None},
    "limits": [{"kind": "session", "group": "session", "percent": 6,
                "severity": "normal", "resets_at": at(264), "is_active": True},
               {"kind": "weekly_all", "group": "weekly", "percent": 1,
                "severity": "normal", "resets_at": at(9624), "is_active": False},
               {"kind": "weekly_scoped", "group": "weekly", "percent": 0,
                "severity": "normal", "resets_at": None, "is_active": False}],
    "spend": {"used": {"amount_minor": 0}, "limit": None, "percent": 0,
              "severity": "normal", "enabled": False},
}


def _r89_state(rows, carry: bool) -> Q.QuotaState:
    """建 `QuotaState`；`carry=False`＝重演通電前。欄序同 `quota_gate.read_quota()`。"""
    return Q.QuotaState(tuple(
        Q.Axis(str(r["kind"]), float(r["pct"]), r.get("resets_at"), r.get("group"),
               r.get("is_active") if carry else None,
               r.get("severity") if carry else None, str(r.get("via") or ""))
        for r in rows), NOW.isoformat(), "cache", "ok")


def r89_decision_drift_problems(decide_fn, rows, ratio=None) -> list[str]:
    """判準本體：同一批讀數餵兩次（不帶／帶新欄），**抹掉回聲欄後**決策須逐位元相同。"""
    def strip(a):
        return a and dataclasses.replace(a, is_active=None, severity=None)

    def blank(d):
        return dataclasses.replace(d, binding=strip(d.binding), per_axis=tuple(
            r._replace(axis=strip(r.axis)) for r in d.per_axis))
    old = decide_fn(_r89_state(rows, False), ratio)
    new = decide_fn(_r89_state(rows, True), ratio)
    return [] if blank(new) == old else [f"通電改判：舊={old}／新={blank(new)}"]


def _r89_decide(st: Q.QuotaState, ratio) -> Q.Decision:
    return Q.decide(st, NOW, P, ratio, "r89-fixture")


class TestR89ObservationFieldsAreWiredButInert(unittest.TestCase):
    """兩個新欄位必須**真的送達**，且**一格都不得參與**分類／選桶／band／cap／rec。"""

    def test_green_neither_account_shape_moves_a_single_decision_bit(self) -> None:
        """兩種帳號形狀 ×「攤提分支開不開」。`ratio` 那一組不是湊數：不帶它時
        `Decision.amort` 恆為 `None`＝那個欄位從未真的被比對過。"""
        legacy = TestR87TheMeterMayNotDropAThrottlingAxis.INCIDENT
        self.assertIn("critical", [r.get("severity") for r in M.bucket_readings(legacy)],
                      "舊帳號 fixture 沒有 critical ⇒ severity 那一半沒被測到")
        for label, payload in (("team", _R89_TEAM), ("legacy", legacy)):
            for ratio in (None, 7.5):
                with self.subTest(shape=label, ratio=ratio):
                    self.assertEqual(r89_decision_drift_problems(
                        _r89_decide, M.bucket_readings(payload), ratio), [])
        self.assertIsNotNone(
            _r89_decide(_r89_state(M.bucket_readings(_R89_TEAM), True), 7.5).amort,
            "fixture 沒觸發攤提 ⇒ 上面那組 ratio 沒有在多守什麼")

    def test_red_an_aggregator_that_reads_either_field_is_caught(self) -> None:
        """合成注入：把新欄位接進 cap／binding ⇒ 必紅（那是 `worst()` 換個寫法再犯）。"""
        def by_severity(st, ratio):
            d = _r89_decide(st, ratio)
            return dataclasses.replace(d, cap=0) if any(a.severity for a in st.axes) else d

        def by_is_active(st, ratio):
            d, hot = _r89_decide(st, ratio), [a for a in st.axes if a.is_active]
            return dataclasses.replace(d, binding=hot[0]) if hot else d
        for name, fn in (("severity→cap", by_severity), ("is_active→binding", by_is_active)):
            with self.subTest(injection=name):
                self.assertTrue(r89_decision_drift_problems(
                    fn, M.bucket_readings(_R89_TEAM)), "注入了缺陷卻沒轉紅＝零鑑別力")

    def test_severity_is_never_used_to_pick_a_bucket(self) -> None:
        """`test_is_active_is_never_used_to_pick_a_bucket` 的雙生子：`critical` 至今只
        出現在已被判為**保險軸**的池子上 ⇒ 拿它當節流訊號＝把 R89 剛拿掉的否決權從後門
        還回去。把它掛到**低水位**那一軸，決策必須一個位元都不變。"""
        plain = state(("session", 10, 34), ("weekly_all", 90, 8640))
        flagged = Q.QuotaState(
            axes=(axis("session", 10, 34, severity="critical"),
                  axis("weekly_all", 90, 8640, severity="normal")),
            measured_at=NOW.isoformat(), source="endpoint")
        d1, d2 = Q.decide(plain, NOW, P), Q.decide(flagged, NOW, P)
        self.assertEqual((d1.cap, d1.recommended_fanout, d1.binding.kind, d1.band),
                         (d2.cap, d2.recommended_fanout, d2.binding.kind, d2.band))

    def test_the_meter_really_energises_both_fields_end_to_end(self) -> None:
        """**反向判準**（史料見 meter 檔頭）：端到端走到 `read_quota()`，只驗
        `bucket_readings()` 的回傳值等於只驗了半條線。順帶釘住交付座標那句括號註記為假
        ——頂層桶**不是**「一律 `None`」，`spend` 自帶 `severity`。"""
        from _temp_scope import tempfile  # noqa: PLC0415 — 與本檔既有的延後 import 同形態

        import quota_gate as G  # noqa: PLC0415
        rows = M.bucket_readings(_R89_TEAM)
        by = {r["kind"]: r for r in rows}
        self.assertIs(by["weekly_all"]["is_active"], False,
                      "`False` 被壓成 `None` ⇒ 「沒給」與「給了 false」分不開")
        self.assertIsNone(by["five_hour"]["is_active"], "頂層真的沒有它，不得偽造")
        path = Path(tempfile.mkdtemp(prefix="quotapolicy_")) / M.CACHE_NAME
        # 🔴 時刻改釘 `NOW`（原本兩處都讀掛鐘）：`_R89_TEAM` 的 `resets_at` 全部由 `at()`
        # 相對 `NOW` 算出，拿掛鐘去讀就是把一份凍結的舊 payload 重播成「現值」——
        # DEF-200-200 ① 的死窗降級（`expired-window`）會**正確地**把它整份判掉。本鎖驗的
        # 是欄位通電，不是期程 ⇒ 讓它與自己的 fixture 同一個時間框，age 仍為 0（未過 TTL）。
        self.assertTrue(M.write_cache({"schema": M.SCHEMA, "axes": rows,
                                       "source": "endpoint",
                                       "measured_at": NOW.isoformat()}, path))
        got = {a.kind: (a.is_active, a.severity)
               for a in G.read_quota(NOW, path).axes}
        self.assertEqual((got["session"], got["spend"]),
                         ((True, "normal"), (None, "normal")))

    def test_backward_compatibility_holds_in_both_directions(self) -> None:
        """① `SCHEMA` 不得升版（純追加鍵；升版會把 AutoClaude adapter 拉進同一次 commit
        ＝另一個持有面）；② 通電前寫下的舊快取沒有這兩鍵，`_report()` 不得 KeyError。"""
        self.assertEqual(M.SCHEMA, "autosdd.quota/2")
        old = {"schema": M.SCHEMA, "measured_at": NOW.isoformat(),
               "denominator": {"kind": "undisclosed", "text": "t", "cross_check": None},
               "axes": [{"kind": "session", "pct": 6.0, "resets_at": at(264),
                         "group": "session", "via": "limits[].percent"}]}
        self.assertIn("is_active=None", M._report(old))

# ═══════════════════════════════════════════════════════════════════════════
# M1b 加速訊號必須**穿過 `decide()`**，不是只穿 `axis_cap()`（R82 複驗鏡 ①；
# 立案與複驗鏡實測數字原文＝Pace 證據檔 §7，R89 搬遷體例）。
# ═══════════════════════════════════════════════════════════════════════════
#: 掃描點刻意跨過 30／360 兩條 horizon 線的兩側（1 分鐘 ~ 6 天）。
_SWEEP_MINUTES = (1, 5, 15, 30, 31, 120, 360, 361, 1000, 8640)


def m1b_problems(decide_fn, other: tuple, pct: float = 0.0) -> list[str]:
    """固定一條長期程軸，掃短期程軸的 reset 距離：`rec` 必須**動**且方向正確。收尾帶
    （剩餘分鐘 < `wrap_minutes`）內 rec 被刻意壓到 cap_prepare，不在加速可觀測性的掃描面。"""
    recs = [decide_fn(state(("session", pct, m), other)).recommended_fanout
            for m in _SWEEP_MINUTES if m >= P.wrap_minutes]
    problems = []
    if len(set(recs)) < 2:
        problems.append(
            f"8640 倍的期程掃描下 rec 只有一個值 {sorted(set(recs))}"
            "：多軸下加速結構上不可觀測（＝本案要治的病原封不動）")
    if any(b > a for a, b in zip(recs, recs[1:], strict=False)):
        problems.append(f"方向錯：reset 愈遠 rec 反而愈大 {recs}")
    if recs[0] <= recs[-1]:
        problems.append(f"最近端 {recs[0]} 未嚴格大於最遠端 {recs[-1]}")
    return problems


#: 今天的實測活值（binding 恆為 weekly）／一條不緊的長期程軸（binding 會換手）。
_TIGHT_WEEKLY = ("weekly_all", 57, 8233)
_LOOSE_WEEKLY = ("weekly_all", 20, 8640)


def _min_min_decide(st: Q.QuotaState) -> Q.Decision:
    """注入形態＝**舊聚合**：cap 與 rec 都取 `min(逐軸)`。這就是被抓到的那個實作。"""
    readings = Q.axes_of(st, NOW, P)
    binding = min(readings, key=Q._binding_key)
    return Q.Decision(binding.cap, min(r.recommended for r in readings),
                      binding.band, binding.axis, readings, "injected")


class TestM1bAccelerationSurvivesAggregation(unittest.TestCase):
    def test_green_the_real_decide_passes_on_both_weeklies(self) -> None:
        for label, other in (("tight", _TIGHT_WEEKLY), ("loose", _LOOSE_WEEKLY)):
            with self.subTest(weekly=label):
                self.assertEqual(
                    m1b_problems(lambda s: Q.decide(s, NOW, P), other), [])

    def test_red_the_min_min_aggregation_swallows_the_signal(self) -> None:
        """注入：舊聚合 ⇒ 兩組掃描都只剩一個 rec 值 ⇒ 判準必紅。"""
        for label, other in (("tight", _TIGHT_WEEKLY), ("loose", _LOOSE_WEEKLY)):
            with self.subTest(weekly=label):
                problems = m1b_problems(_min_min_decide, other)
                self.assertTrue(problems, "注入舊聚合卻沒轉紅＝零鑑別力")
                self.assertIn("只有一個值", problems[0])

    def test_the_helm_anchor_survives_a_second_axis(self) -> None:
        """使用者原句「剩 30Min 就 Reset、還有 100% 沒用 ⇒ 加速」：加一條不緊的長期程
        軸後必須仍成立且不低於中性基準 8（複驗鏡量到 rec=4，方向相反）。"""
        solo = Q.decide(state(("session", 0, 30)), NOW, P)
        paired = Q.decide(state(("session", 0, 30), _LOOSE_WEEKLY), NOW, P)
        self.assertEqual((solo.recommended_fanout, paired.recommended_fanout),
                         (16, 16))
        self.assertGreater(paired.recommended_fanout, P.cap_notice)
        self.assertEqual(_min_min_decide(
            state(("session", 0, 30), _LOOSE_WEEKLY)).recommended_fanout, 4)

    def test_the_hard_cap_still_moves_with_the_short_axis(self) -> None:
        """cap 那一半也要看得見期程：session 90% 在 near/mid/far 三檔 ⇒ 2/2/1（cap 隨期程單調
        不增：near 不再放寬，只有 far 收緊；加速由 rec 那一半承接，見上方掃描）。"""
        caps = [Q.decide(state(("session", 90, m), _TIGHT_WEEKLY), NOW, P).cap
                for m in (3, 240, 8640)]
        self.assertEqual(caps, [2, 2, 1])

    def test_a_tighter_axis_still_wins_the_hard_cap(self) -> None:
        """反向鑑別力：加速**不得**穿過煞車。weekly 撞線 ⇒ 兩者皆 0，掃描全平。"""
        halting = ("weekly_all", 96, 8640)
        for m in _SWEEP_MINUTES:
            with self.subTest(minutes=m):
                d = Q.decide(state(("session", 0, m), halting), NOW, P)
                self.assertEqual((d.cap, d.recommended_fanout), (0, 0))

    def test_the_pace_never_exceeds_the_binding_cap(self) -> None:
        """`rec <= cap` 是加速那一半的安全條件，掃描全域都必須成立。"""
        for pct in (0, 20, 55, 79, 90, 96):
            for m in _SWEEP_MINUTES:
                for other in (_TIGHT_WEEKLY, _LOOSE_WEEKLY):
                    d = Q.decide(state(("session", pct, m), other), NOW, P)
                    with self.subTest(pct=pct, minutes=m, other=other[1]):
                        self.assertLessEqual(
                            float(d.recommended_fanout), QC.cap_num(d.cap))

    def test_an_axis_with_no_horizon_but_a_real_cap_blocks_acceleration(self) -> None:
        """fail-closed 那一半原封不動：期程不明且真的在煞車的軸仍一票否決（不變式＝
        不參與 cap 的軸不得參與 pace；R84／SA-01 史料＝R89 收尾證據檔）。"""
        # 🔴 R89：fixture 由 `spend` 換成 `nimbus_quill`——`spend` 是保險軸、不進 gate，
        # 拿它當煞車軸的例子，測的就不再是本測試宣稱的性質。
        braking = Q.decide(state(("session", 75, 3), ("nimbus_quill", 55, None)), NOW, P)
        self.assertEqual(braking.recommended_fanout, 2, "期程不明的煞車軸必須仍能否決加速")
        self.assertEqual(braking.cap, 4, "它的 cap 也必須真的在（否則它不是煞車軸）")

    def test_red_dropping_the_conjunct_lets_a_braking_null_axis_be_overtaken(self) -> None:
        """🔴 合成注入：拿掉 `r.cap is not None` 的**對偶**——把否決整條移除 ⇒ 上一支的
        情境從 2 變 4 ⇒ fail-closed 那一半有牙齒，不是恆綠。"""
        readings = Q.axes_of(state(("session", 75, 3), ("nimbus_quill", 55, None)), NOW, P)
        no_veto = max(Q._mult(r.horizon, P) for r in readings)      # ＝拿掉整個 if
        base = min(Q._base_rec(r.band, P) for r in readings)
        cap = min(QC.cap_num(r.cap) for r in readings)
        self.assertEqual(Q._pace_of(readings, P), 1.0)
        self.assertEqual(no_veto, 2.0)
        self.assertEqual(Q._bound(Q._clamp(int(base * no_veto), P), int(cap)), 4)

    def test_a_toothless_null_axis_no_longer_vetoes_acceleration(self) -> None:
        """治本那一半：`cap is None`（free 帶）的無期程軸**不得**否決加速（live 形狀
        實測修前 8、修後 16）。R89／QA B-3：fixture 換 `nimbus_quill`（保險軸到不了
        `_pace_of()` ⇒ `spend` 對它零鑑別力），紅端自證同步換軸。"""
        with_none = Q.decide(state(("session", 0, 5), ("nimbus_quill", 0, None)), NOW, P)
        without = Q.decide(state(("session", 0, 5), ("nimbus_quill", 0, 8640)), NOW, P)
        self.assertEqual(with_none.recommended_fanout, 16, "零煞車力的軸仍在從後門煞車")
        self.assertEqual(without.recommended_fanout, 16, "對照組：沒有 null 軸時本來就 16")

    def test_red_the_old_any_none_predicate_halves_the_recommendation(self) -> None:
        """🔴 合成注入：把判準退回舊形態（`any(horizon == NONE)`）⇒ 上一支必紅（8 != 16）。"""
        readings = Q.axes_of(state(("session", 0, 5), ("nimbus_quill", 0, None)), NOW, P)
        fastest = max(Q._mult(r.horizon, P) for r in readings)
        old_pace = (min(1.0, fastest)
                    if any(r.horizon == Q.AXIS_NONE for r in readings) else fastest)
        base = min(Q._base_rec(r.band, P) for r in readings)
        self.assertEqual(Q._clamp(int(base * old_pace), P), 8)
        self.assertEqual(Q._clamp(int(base * Q._pace_of(readings, P)), P), 16)

    def test_the_binding_axis_is_never_the_toothless_one(self) -> None:
        """SA-06：cap 平手時 binding 必須落在**真的在消耗**的軸上，不是零消耗那一軸。

        live 快取實測（修前）`binding=nimbus_quill`＝0%、reset 不明、cap=None：指著一個
        完全不消耗的軸說它是最緊的一條，正是「裸百分比誤讀」的下一代形態。
        """
        d = Q.decide(state(("weekly_all", 35, 5976), ("nimbus_quill", 0, None),
                           ("spend", 0, None)), NOW, P)
        self.assertEqual(d.binding.kind, "weekly_all")
        # 🔴 反向：halt／節流帶的無期程軸**必須**保留原優先權——否則 `reset_branch()` 會從
        # `escalate`（只有人去提額）翻成 `arm`（排一支等 reset 的工作）＝R59 事故同形。
        # 🔴 R89：同上，fixture 由 `spend` 換成 `nimbus_quill`（`spend` 已是保險軸）。
        halting = Q.decide(state(("weekly_all", 96, 5976), ("nimbus_quill", 96, None)),
                           NOW, P)
        self.assertEqual(halting.binding.kind, "nimbus_quill")
        self.assertIsNone(halting.binding.resets_at)


# ═══════════════════════════════════════════════════════════════════════════
# M2 reset 距離必須真的影響輸出（6b 的存在性證明）
# ═══════════════════════════════════════════════════════════════════════════
def m2_problems_capped(cap_fn, rec_fn) -> list[str]:
    """M2（期程必須真的影響輸出）在 cap 不吃加速乘數之後的判準：固定 pct=79，cap 隨 reset 變遠
    **非遞增**且遠端嚴格小於中段（near 不再放寬 cap）；加速只剩 rec 一個出口，rec 仍須
    near>mid>far。`QC.m2_problems` 要求 cap 近端嚴格大於中段，與 `DEF-200-198` 的設計互斥。"""
    problems = []
    near, mid, far = (QC.cap_num(cap_fn(79, m)) for m in (3, 240, 8640))
    if not near >= mid > far:
        problems.append(f"79% 的 cap 未隨期程單調（要 near≥mid>far）：{near}/{mid}/{far}")
    seq = [QC.cap_num(cap_fn(79, m)) for m in range(1, 20000, 37)]
    if any(b > a for a, b in zip(seq, seq[1:], strict=False)):
        problems.append("cap 隨 minutes 增大而變寬（方向掃描失敗）")
    if cap_fn(20, 3) is not None or cap_fn(20, 240) is not None:
        problems.append("free 帶的 cap 不該被設限")
    recs = [rec_fn(79, m) for m in (3, 240, 8640)]
    if not recs[0] > recs[1] > recs[2]:
        problems.append(f"79% 的 rec 未隨期程遞減：{recs}（加速只剩 rec 這個出口）")
    if rec_fn(20, 3) <= rec_fn(20, 240):
        problems.append("free 帶的『加速』沒有出口（rec 必須隨 reset 逼近而變大）")
    return problems


class TestM2HorizonActuallyMoves(unittest.TestCase):
    def test_green_the_real_implementation_passes(self) -> None:
        self.assertEqual(
            m2_problems_capped(lambda pct, m: Q.axis_cap(pct, m, P),
                               lambda pct, m: Q.axis_recommended(pct, m, P)), [])

    def test_the_cap_ladder_steps_down_only_at_far_and_the_rec_ladder_has_three_values(
            self) -> None:
        """規格 M2 的定點：cap 4 / 4 / 2（near 不再放寬）、rec 4 / 2 / 1（加速只在 rec）。"""
        self.assertEqual(
            [Q.axis_cap(79, 3, P), Q.axis_cap(79, 240, P), Q.axis_cap(79, 8640, P)],
            [4, 4, 2])
        self.assertEqual(
            [Q.axis_recommended(79, 3, P), Q.axis_recommended(79, 240, P),
             Q.axis_recommended(79, 8640, P)], [4, 2, 1])

    def test_red_when_the_minutes_parameter_is_ignored(self) -> None:
        """注入：`axis_cap` 無視 `minutes`（＝今天 shipped 的形態）⇒ 必紅。"""
        problems = m2_problems_capped(lambda pct, _m: Q.axis_cap(pct, 240, P),
                                      lambda pct, _m: Q.axis_recommended(pct, 240, P))
        self.assertTrue(problems, "無視 minutes 卻沒轉紅＝零鑑別力")

    def test_red_when_the_direction_is_inverted(self) -> None:
        """注入：方向寫反（reset 愈遠愈寬）⇒ 方向掃描必紅。"""
        inverted = {Q.AXIS_NEAR: 0.5, Q.AXIS_MID: 1.0,
                    Q.AXIS_FAR: 2.0, Q.AXIS_NONE: 2.0}
        self.assertTrue(
            m2_problems_capped(lambda pct, m: _mult_cap(pct, m, inverted),
                               lambda pct, m: Q.axis_recommended(pct, m, P)))


def _mult_cap(pct: float, minutes: float | None, table: dict) -> int | None:
    """以自訂乘數表重算 cap（只給注入用；不進 production 路徑）。"""
    band = Q.pct_band(pct, P)
    if band == Q.BAND_HALT:
        return 0
    base = Q._base_cap(band, P)
    if base is None:
        return None
    return Q._clamp(int(base * table[Q.horizon_band(minutes, P)]), P)


# ═══════════════════════════════════════════════════════════════════════════
# M3 加入更緊的軸永不放寬（`min` 而非 `max`）＋ halt 絕對
# ═══════════════════════════════════════════════════════════════════════════
def m3_problems(aggregate) -> list[str]:
    """property：對任意軸集合 A 與任一新軸 x，`cap(A+[x]) <= cap(A)`。"""
    problems = []
    rng = random.Random(20260809)

    def rand_axis(name: str) -> tuple[str, float, float | None]:
        return (name, rng.uniform(0, 100),
                rng.choice([None, rng.uniform(0, 20000)]))

    for _ in range(400):
        base = [rand_axis(f"k{i}") for i in range(rng.randint(1, 4))]
        extra = rand_axis("x")
        before = QC.cap_num(aggregate(state(*base)))
        after = QC.cap_num(aggregate(state(*base, extra)))
        if after > before:
            problems.append(f"加入 {extra} 後 cap 由 {before} 放寬為 {after}")
            break
    return problems


def _min_aggregate(st: Q.QuotaState) -> int | None:
    return Q.decide(st, NOW, P).cap


def _max_aggregate(st: Q.QuotaState) -> int | None:
    """注入形態：跨軸取**最寬**的那一格。"""
    readings = Q.axes_of(st, NOW, P)
    return max(readings, key=Q._binding_key).cap


class TestM3TighterAxisNeverLoosens(unittest.TestCase):
    def test_green_min_aggregation_passes(self) -> None:
        self.assertEqual(m3_problems(_min_aggregate), [])

    def test_red_max_aggregation_fails(self) -> None:
        self.assertTrue(m3_problems(_max_aggregate), "聚合寫成 max 卻沒轉紅")

    def test_a_halt_axis_swallows_an_accelerating_one(self) -> None:
        """定點：`[session 0%@30min]`（cap None、rec 16）＋ `[weekly 96%@6d]` ⇒ 0。"""
        solo = Q.decide(state(("session", 0, 30)), NOW, P)
        self.assertEqual((solo.cap, solo.recommended_fanout), (None, 16))
        both = Q.decide(state(("session", 0, 30), ("weekly_all", 96, 8640)), NOW, P)
        self.assertEqual((both.cap, both.recommended_fanout), (0, 0))

    def test_halt_does_not_eat_the_env_override(self) -> None:
        """`AUTOSDD_QUOTA_FANOUT_CAP=99` 之下，96% 那一軸仍必須 `cap==0`。"""
        policy, problems = Q.load_policy({"AUTOSDD_QUOTA_FANOUT_CAP": "99"})
        self.assertEqual(problems, [])
        self.assertEqual(policy.fanout_cap_override, 99)
        d = Q.decide(state(("session", 96, 20)), NOW, policy)
        self.assertEqual(d.cap, 0)
        self.assertEqual(d.recommended_fanout, 0)

    def test_the_override_does_reach_the_throttle_bands(self) -> None:
        """鑑別力反證：覆寫必須對**節流帶**真的有效（否則是「設了沒生效」）。"""
        policy, _ = Q.load_policy({"AUTOSDD_QUOTA_FANOUT_CAP": "1"})
        self.assertEqual(Q.decide(state(("session", 79, 240)), NOW, policy).cap, 1)
        self.assertEqual(Q.decide(state(("session", 79, 240)), NOW, P).cap, 4)


# ═══════════════════════════════════════════════════════════════════════════
# M3b 三個純實作缺陷（R82 複驗鏡 ②）：覆寫被放大／rec > cap／負值防線是死碼
# ═══════════════════════════════════════════════════════════════════════════
def _override_as_multiplicand(pct: float, minutes: float | None,
                              override: int) -> int | None:
    """注入形態＝舊寫法：把覆寫值當成 base 丟進 horizon 乘法。"""
    band = Q.pct_band(pct, P)
    if band == Q.BAND_HALT:
        return 0
    if Q._base_cap(band, P) is None:
        return None
    return Q._clamp(int(override * Q._mult(Q.horizon_band(minutes, P), P)), P)


def rec_over_cap_problems(cap_fn, rec_fn) -> list[str]:
    """`rec > cap` ＝自相矛盾的建議（「建議派 4 個」而「上限只准 2 個」）。"""
    problems = []
    for pct in (0, 20, 55, 61, 79, 88, 90, 96):
        for minutes in (1, 30, 240, 8640, None):
            cap, rec = cap_fn(pct, minutes), rec_fn(pct, minutes)
            if cap is not None and rec > cap:
                problems.append(f"pct={pct} minutes={minutes}: rec={rec} > cap={cap}")
    return problems


def _horizon_without_negative_guard(minutes: float | None, p: Q.Policy) -> str:
    """注入形態＝把 `horizon_band` 的負值分支當死碼刪掉。"""
    if minutes is None:
        return Q.AXIS_NONE
    if minutes <= p.accel_window_minutes:
        return Q.AXIS_NEAR
    if minutes <= p.far_horizon_minutes:
        return Q.AXIS_MID
    return Q.AXIS_FAR


class TestM3bImplementationDefects(unittest.TestCase):
    def test_the_override_is_a_ceiling_not_a_multiplicand(self) -> None:
        """`AUTOSDD_QUOTA_FANOUT_CAP=8` 在任何 horizon 下都不得產出 >8 的 cap。

        舊寫法把覆寫值當 base 丟進乘法 ⇒ near 檔實得 **16**：一個名字叫 CAP 的旋鈕
        給出比使用者要求**更鬆**的值，而且不出聲。
        """
        policy, problems = Q.load_policy({"AUTOSDD_QUOTA_FANOUT_CAP": "8"})
        self.assertEqual(problems, [])
        for pct in (55, 79, 90):
            for minutes in (3, 240, 8640, None):
                with self.subTest(pct=pct, minutes=minutes):
                    self.assertLessEqual(Q.axis_cap(pct, minutes, policy), 8)
        self.assertEqual(_override_as_multiplicand(79, 3, 8), 16)  # 注入版必紅

    def test_the_override_only_tightens_never_loosens(self) -> None:
        """把覆寫調大不得放寬（它是上限）；調小必須真的生效。"""
        loose, _ = Q.load_policy({"AUTOSDD_QUOTA_FANOUT_CAP": "99"})
        tight, _ = Q.load_policy({"AUTOSDD_QUOTA_FANOUT_CAP": "1"})
        self.assertEqual(Q.axis_cap(79, 3, loose), Q.axis_cap(79, 3, P))
        self.assertEqual(Q.axis_cap(79, 3, tight), 1)

    def test_green_recommendation_never_exceeds_the_cap(self) -> None:
        for label, env in (("預設", {}), ("覆寫 1", {"AUTOSDD_QUOTA_FANOUT_CAP": "1"}),
                           ("覆寫 3", {"AUTOSDD_QUOTA_FANOUT_CAP": "3"})):
            policy, _ = Q.load_policy(env)
            with self.subTest(policy=label):
                self.assertEqual(rec_over_cap_problems(
                    lambda pct, m: Q.axis_cap(pct, m, policy),
                    lambda pct, m: Q.axis_recommended(pct, m, policy)), [])

    def test_red_an_unbounded_recommendation_is_caught(self) -> None:
        """注入＝舊實作（rec 不看 cap）＋覆寫 1 ⇒ 79%@3min 得 rec=4 > cap=1。"""
        policy, _ = Q.load_policy({"AUTOSDD_QUOTA_FANOUT_CAP": "1"})
        unbounded = lambda pct, m: Q._clamp(  # noqa: E731
            int(Q._base_rec(Q.pct_band(pct, policy), policy)
                * Q._mult(Q.horizon_band(m, policy), policy)), policy)
        problems = rec_over_cap_problems(
            lambda pct, m: Q.axis_cap(pct, m, policy), unbounded)
        self.assertTrue(problems, "rec 超過 cap 卻沒轉紅＝零鑑別力")

    def test_the_negative_horizon_guard_is_live_not_dead_code(self) -> None:
        """時鐘偏移的負號必須**真的走進** `horizon_band`，那道防線才不是死碼（舊實作
        提前夾 0 ⇒ 負值分支任何生產路徑都到不了＝同一份知識的第二個家）。"""
        past = (NOW - timedelta(minutes=5)).isoformat()
        raw, note = Q._delta_minutes(past, NOW, NOW.isoformat())   # 量測當下就已過去＝偏移
        self.assertLess(raw, 0.0, "負號沒有傳到 horizon_band ⇒ 那道防線是死碼")
        self.assertEqual(note, Q.NOTE_SKEW)
        self.assertEqual(Q.horizon_band(raw, P), Q.AXIS_MID)
        self.assertEqual(_horizon_without_negative_guard(raw, P), Q.AXIS_NEAR)
        st = Q.QuotaState(axes=(Q.Axis(kind="session", pct=0.0, resets_at=past),),
                          measured_at=NOW.isoformat(), source="endpoint")
        self.assertEqual(Q.axes_of(st, NOW, P)[0].horizon, Q.AXIS_MID)


# ═══════════════════════════════════════════════════════════════════════════
# M3c 單調性不變式：任何合法設定下，pct 愈高 cap 必須單調不增（R82 複驗鏡 ③）
# ═══════════════════════════════════════════════════════════════════════════
def cap_monotonicity_problems(policy: Q.Policy) -> list[str]:
    """獨立於實作的判準：直接掃 pct 0~100，逐 horizon 檢查 cap／rec 非遞增。刻意不
    呼叫 `Q.policy_monotonicity_problems`（被判的對象不能判自己）；這一支掃連續水位、
    模組那一支只取樣帶邊界——兩者對得上才排除「取樣點剛好避開違規」。"""
    problems = []
    for minutes in (3, 240, 8640, None):
        caps = [QC.cap_num(Q.axis_cap(pct / 2.0, minutes, policy)) for pct in range(0, 201)]
        recs = [float(Q.axis_recommended(pct / 2.0, minutes, policy))
                for pct in range(0, 201)]
        for label, seq in (("cap", caps), ("rec", recs)):
            problems += [
                f"minutes={minutes} 的 {label}：pct={i / 2.0} 得 {a}，"
                f"pct={(i + 1) / 2.0} 反而得 {b}（水位愈高愈鬆）"
                for i, (a, b) in enumerate(zip(seq, seq[1:], strict=False)) if b > a]
    return problems


class TestM3cHigherUsageNeverLoosensTheCap(unittest.TestCase):
    def test_green_the_shipped_defaults_are_monotone(self) -> None:
        self.assertEqual(cap_monotonicity_problems(P), [])
        self.assertEqual(Q.policy_monotonicity_problems(P), [])

    def test_red_a_bumped_prepare_cap_is_caught_by_both_criteria(self) -> None:
        """複驗鏡實測可走的那條路：`CAP_PREPARE=16` ⇒ 90% 得 16、60% 得 8。"""
        broken = Q.Policy(cap_prepare=16)
        self.assertEqual(Q.axis_cap(90, 240, broken), 16)
        self.assertEqual(Q.axis_cap(60, 240, broken), 8)
        self.assertTrue(cap_monotonicity_problems(broken))
        self.assertTrue(Q.policy_monotonicity_problems(broken))

    def test_load_policy_refuses_the_setting_instead_of_taking_it_silently(self) -> None:
        """🔴 舊行為：`problems=[]`（每個值都在自己區間內，區間檢查看不到關係）。"""
        policy, problems = Q.load_policy({"AUTOSDD_QUOTA_CAP_PREPARE": "16"})
        self.assertTrue(problems, "水位愈高愈鬆的設定被靜默接受")
        self.assertTrue(any("非單調" in x for x in problems), problems)
        self.assertEqual(policy, Q.DEFAULT_POLICY, "壞設定必須整組退回預設")
        self.assertEqual(Q.axis_cap(90, 240, policy), 2)

    def test_a_legal_tightening_of_the_same_knob_still_works(self) -> None:
        """鑑別力反證：合法的收緊（prepare 1 < converge 4）必須放行。"""
        policy, problems = Q.load_policy({"AUTOSDD_QUOTA_CAP_PREPARE": "1"})
        self.assertEqual(problems, [])
        self.assertEqual(policy.cap_prepare, 1)
        self.assertEqual(cap_monotonicity_problems(policy), [])

    def test_a_broken_percentage_falls_closed_not_open(self) -> None:
        """`pct=NaN` 舊行為＝`band=free／cap=None／rec=16`＝全場最寬鬆的一格。"""
        for bad in (float("nan"), float("inf"), float("-inf")):
            with self.subTest(pct=bad):
                self.assertEqual(Q.pct_band(bad, P), Q.BAND_PREPARE)
                self.assertEqual(Q.axis_cap(bad, 240, P), 2)
        st = Q.QuotaState(
            axes=(Q.Axis(kind="session", pct=float("nan"), resets_at=at(240)),),
            measured_at=NOW.isoformat(), source="endpoint")
        d = Q.decide(st, NOW, P)
        self.assertEqual((d.band, d.cap, d.recommended_fanout),
                         (Q.BAND_PREPARE, 2, 1))
        self.assertIn(Q.NOTE_BAD_PCT, d.reason, "壞水位不得靜默")
        self.assertIn(Q.NOTE_BAD_PCT, Q.describe(d))

    def test_an_out_of_range_percentage_is_clamped_and_reported(self) -> None:
        """越界水位夾回 [0,100] 並出聲；150% 仍必須落 halt（不得因夾而放寬）。"""
        self.assertEqual(Q.pct_band(150, P), Q.BAND_HALT)
        self.assertEqual(Q.pct_band(-5, P), Q.BAND_FREE)
        self.assertEqual(Q._sane_pct(150)[1], Q.NOTE_BAD_PCT)
        self.assertEqual(Q._sane_pct(61.0), (61.0, Q.NOTE_OK))


# ═══════════════════════════════════════════════════════════════════════════
# M4 加速的三道 fail-closed（`None` / 猜出來的時刻 / 時鐘偏移）
# ═══════════════════════════════════════════════════════════════════════════
def m4_problems(resolve_horizon) -> list[str]:
    """`resolve_horizon(axis) -> horizon`。三種輸入都**不得**落進 near。"""
    problems = []
    if resolve_horizon(axis("spend", 88, None)) != Q.AXIS_NONE:
        problems.append("`resets_at` 缺席時沒有落進 none 檔")
    skewed = Q.Axis(kind="session", pct=0.0,
                    resets_at=(NOW - timedelta(minutes=5)).isoformat())
    if resolve_horizon(skewed) == Q.AXIS_NEAR:
        problems.append("時鐘偏移被當成『reset 就在眼前』⇒ 偏移可以把預算調高")
    if resolve_horizon(Q.Axis(kind="x", pct=0.0, resets_at="not-a-time")) == Q.AXIS_NEAR:
        problems.append("解不出的 `resets_at` 被當成可加速的證據")
    return problems


def _real_horizon(a: Q.Axis) -> str:
    st = Q.QuotaState(axes=(a,), measured_at=NOW.isoformat(), source="endpoint")
    return Q.axes_of(st, NOW, P)[0].horizon


def _naive_horizon(a: Q.Axis) -> str:
    """注入形態：把負值 `max(0, …)` 夾完就直接餵 `horizon_band`。"""
    minutes, _note = Q._delta_minutes(a.resets_at, NOW)
    return Q.horizon_band(max(0.0, minutes) if minutes is not None else 0.0, P)


class TestM4AccelerationFailsClosed(unittest.TestCase):
    def test_green_the_real_resolver_passes(self) -> None:
        self.assertEqual(m4_problems(_real_horizon), [])

    def test_red_the_naive_clamp_falls_into_near(self) -> None:
        """`max(0, …)` 之後餵 `horizon_band` ⇒ 偏移與缺席都會落 near ⇒ 必紅。"""
        problems = m4_problems(_naive_horizon)
        self.assertTrue(problems)
        self.assertGreaterEqual(len(problems), 2, problems)

    def test_missing_horizon_only_slows_down(self) -> None:
        """M4-①：`axis_cap(88, None) == 1`（＝2×0.5），**不是** 2×2。"""
        self.assertEqual(Q.horizon_band(None, P), Q.AXIS_NONE)
        self.assertEqual(Q.axis_cap(88, None, P), 1)

    def test_minutes_cannot_be_injected_from_outside_the_contract(self) -> None:
        """M4-②：`resets_at=None` 的軸，走正規路徑必定落 none 檔。

        呼叫端就算自己算出一個 `minutes=5`，`axes_of` 也只認 `axis.resets_at`。
        """
        st = Q.QuotaState(axes=(axis("spend", 88, None),),
                          measured_at=NOW.isoformat(), source="endpoint")
        reading = Q.axes_of(st, NOW, P)[0]
        self.assertIsNone(reading.minutes)
        self.assertEqual(reading.horizon, Q.AXIS_NONE)
        self.assertEqual(reading.note, Q.NOTE_MISSING)
        self.assertEqual(Q.axis_cap(88, 5, P), 2)   # 硬塞 5 分鐘會得到完全不同的答案

    def test_clock_skew_is_zero_minutes_but_forced_mid(self) -> None:
        """M4-③：偏移 ⇒ `minutes==0.0`、`note=clock-skew`、檔位**強制 mid**。"""
        past = (NOW - timedelta(minutes=5)).isoformat()
        self.assertEqual(Q.minutes_to_reset(past, NOW), 0.0)
        st = Q.QuotaState(axes=(Q.Axis(kind="session", pct=0.0, resets_at=past),),
                          measured_at=NOW.isoformat(), source="endpoint")
        reading = Q.axes_of(st, NOW, P)[0]
        self.assertEqual((reading.minutes, reading.note, reading.horizon),
                         (0.0, Q.NOTE_SKEW, Q.AXIS_MID))

    def test_missing_and_unparseable_are_different_notes(self) -> None:
        """缺席（正常）與格式變了（伺服器改了）**必須分得開**；今天共用 `None`。"""
        self.assertEqual(Q._delta_minutes(None, NOW), (None, Q.NOTE_MISSING))
        self.assertEqual(Q._delta_minutes("", NOW), (None, Q.NOTE_MISSING))
        self.assertEqual(Q._delta_minutes("2026-13-99", NOW)[1], Q.NOTE_BAD)
        self.assertEqual(Q._delta_minutes("2026-08-09T05:20:00", NOW)[1], Q.NOTE_BAD)

    def test_a_naive_now_is_refused_loudly(self) -> None:
        """naive `now` 相減跨 DST 實測差 3600 秒且完全靜默 ⇒ 一律拒收。"""
        with self.assertRaises(ValueError):
            Q._delta_minutes(at(30), datetime(2026, 8, 9, 5, 15, 3))

    def test_resets_at_is_persisted_verbatim(self) -> None:
        """伺服器原字串原封不動：不轉本地、不重新格式化。"""
        raw = "2026-08-14T22:00:00.249193+00:00"
        a = Q.Axis(kind="weekly_all", pct=58.0, resets_at=raw)
        self.assertEqual(a.resets_at, raw)
        self.assertEqual(Q.decide(
            Q.QuotaState(axes=(a,), measured_at=NOW.isoformat(), source="endpoint"),
            NOW, P).binding.resets_at, raw)


# ═══════════════════════════════════════════════════════════════════════════
# M5 決策不得由任何單一純量驅動（`worst()` 的墓碑 ＋ 純量簽章禁令）
# ═══════════════════════════════════════════════════════════════════════════
class TestM5NoSingleScalarDrivesDecisions(unittest.TestCase):
    def test_green_the_module_itself_is_clean(self) -> None:
        self.assertEqual(QC.scalar_decision_defs(_MODULE_SRC), [])
        self.assertEqual(QC.worst_mentions(_MODULE_SRC), [])

    def test_red_the_shipped_signatures_are_caught(self) -> None:
        """注入：貼回 `fanout_cap(pct)` 與 `quota_tier_of(pct)` ⇒ 兩支都必須被抓。"""
        injected = (
            "def fanout_cap(pct: float | None) -> int | None:\n    return 2\n"
            "def quota_tier_of(pct: float) -> str:\n    return 'normal'\n")
        self.assertEqual(sorted(QC.scalar_decision_defs(injected)),
                         ["fanout_cap", "quota_tier_of"])

    def test_green_a_display_helper_is_not_caught(self) -> None:
        """鑑別力反證：顯示用的 `format_pct` 必須放行，否則只是在抓 `pct` 這個字。"""
        harmless = ("def format_pct(pct: float) -> str:\n    return f'{pct}%'\n"
                    "def pct_band(pct: float, p: object) -> str:\n    return 'free'\n")
        self.assertEqual(QC.scalar_decision_defs(harmless), [])

    def test_green_the_two_axis_signature_is_not_caught(self) -> None:
        """規格自己的 `axis_cap(pct, minutes, p)` 必須綠——否則判準把正解判成違規。"""
        good = ("def axis_cap(pct: float, minutes: float | None, p: object):\n"
                "    return 1\n")
        self.assertEqual(QC.scalar_decision_defs(good), [])

    def test_red_none_of_the_three_whitewash_paths_works(self) -> None:
        """🔴 三條洗白路徑逐條注入：加 `now`／加 `state`／寫成 `async def`。

        每一條都是「換個寫法就出射程」，而失明的表徵是**恆綠**——掃描器照跑、
        照回報 0 命中，只是那一族從此不在分母裡。
        """
        for label, injected in (
            ("加 now", "def fanout_cap(pct: float | None, now: datetime) -> int:\n"
                       "    return 2\n"),
            ("加 state", "def fanout_cap(pct: float | None, state: object) -> int:\n"
                        "    return 2\n"),
            ("async def", "async def fanout_cap(pct: float | None) -> int:\n"
                          "    return 2\n"),
            ("三條一起", "async def fanout_cap(pct: float, now: object,\n"
                          "                    state: object) -> int:\n"
                          "    return 2\n"),
        ):
            with self.subTest(whitewash=label):
                self.assertEqual(QC.scalar_decision_defs(injected), ["fanout_cap"])

    def test_green_a_real_state_consumer_has_no_scalar_parameter(self) -> None:
        """鑑別力反證：真的吃狀態的函式**不會**有 `pct` 參數 ⇒ 一開始就不在射程內。"""
        real = ("def decide(state: object, now: object, p: object) -> object:\n"
                "    return state\n")
        self.assertEqual(QC.scalar_decision_defs(real), [])

    def test_the_tombstone_catches_call_sites_not_only_definitions(self) -> None:
        """判準自證：只認 `def worst` 會漏掉「別處定義、這裡呼叫」的版本。"""
        call_only = "top = worst(readings)\npct = top['pct']\n"
        self.assertEqual(QC.worst_mentions(call_only), ["call worst()"])
        self.assertEqual(QC.worst_mentions("def worst(rs):\n    return rs[0]\n"),
                         ["def worst"])

    def test_axis_has_no_scalar_escape_hatch(self) -> None:
        self.assertEqual(QC.scalar_escape_problems(Q.Axis), [])
        with self.assertRaises(TypeError):
            float(axis("session", 61, 13.5))
        with self.assertRaises(TypeError):
            _ = axis("session", 61, 13.5) < axis("weekly_all", 57, 8233)

    def test_red_a_subclass_that_adds_float_is_caught(self) -> None:
        """注入：在 `Axis` 上加 `__float__` ⇒ 執行期半必紅。"""
        class Leaky(Q.Axis):
            def __float__(self) -> float:
                return self.pct

        self.assertTrue(QC.scalar_escape_problems(Leaky))

    def test_quota_state_has_no_pct(self) -> None:
        st = state(("session", 61, 13.5), ("weekly_all", 57, 8233))
        self.assertIsNone(getattr(st, "pct", None))
        with self.assertRaises(AttributeError):
            _ = st.pct   # type: ignore[attr-defined]
        self.assertTrue(st.usable())


# ── M5 靜態半的**掃描面**（規格點名三個；本包只 gate 得動第一個，見檔頭誠實劃界）──
_M5_SCAN_SURFACES: dict[str, list[Path]] = {
    "tools/lib/quota_*.py": sorted((_REPO / "tools" / "lib").glob("quota_*.py")),
    ".claude/hooks/context_budget_guard.py":
        [_REPO / ".claude" / "hooks" / "context_budget_guard.py"],
    "AutoClaude/autoclaude/**": sorted(
        (_REPO / "AutoClaude" / "autoclaude").rglob("*quota*.py")),
}
#: 🔴 R82／C4：規格 M5-④ 點名的「活標的」常數（名字刻意不用反引號寫出來——它已經不存在，
#: 而 `TestR78GhostSymbolClaims` 會把「反引號指名一個不存在的符號」判成幽靈引用，
#: 那正是本輪 C4 在治的同一種病）已刪除。它服務的那條測試是
#: `if 定義還在: assertIn(...)`——定義被拆掉之後整條靜默沉默，**結構上不可能失敗**。
#: 取代它的是下方 `TestM5EveryScanSurfaceIsGatedHard`：逐檔硬判 ＋ 五組注入自證。


class TestM5ScanSurfaceScope(unittest.TestCase):
    """射程本身要可查：掃描面解析成空集合＝鎖靜默歸零，而那與全綠無法區分。"""

    def test_all_three_surfaces_from_the_spec_are_enumerated_and_parseable(self) -> None:
        self.assertEqual(len(_M5_SCAN_SURFACES), 3)
        for label, files in _M5_SCAN_SURFACES.items():
            with self.subTest(surface=label):
                self.assertTrue(files, f"{label} 解析成空集合＝射程靜默歸零")
                for path in files:
                    if path.is_file():   # in-flight 的包可能還沒把檔放上來
                        self.assertIsInstance(
                            QC.scalar_decision_defs(path.read_text(encoding="utf-8")),
                            list, f"{path} 掃不動＝這一面實際上沒有被掃")

    def test_the_owned_surface_is_gated_hard(self) -> None:
        """本包擁有的那一面是硬 gate；其餘兩面見 `TestM5EveryScanSurfaceIsGatedHard`。"""
        self.assertEqual(QC.scalar_decision_defs(_MODULE_SRC), [])
        self.assertEqual(QC.worst_mentions(_MODULE_SRC), [])
        self.assertIn(_REPO / "tools" / "lib" / "quota_policy.py",
                      _M5_SCAN_SURFACES["tools/lib/quota_*.py"])


# 🔴 R82／C4：「三個掃描面」從列舉升成硬 gate——四個面每一支檔都必須同時
# `QC.scalar_decision_defs == []` 且 `QC.worst_mentions == []`（不准有人放回去）。
# 立案史料原文＝R89 收尾證據檔；五組注入全綠的病灶全文＝R95 Pace 證據檔 §7-R95-L2。
class TestM5EveryScanSurfaceIsGatedHard(unittest.TestCase):
    def _files(self) -> list[Path]:
        return [p for files in _M5_SCAN_SURFACES.values() for p in files if p.is_file()]

    def test_the_surface_is_not_empty(self) -> None:
        """分母自證：掃到 0 支檔時「全部乾淨」與「什麼都沒掃」rc 完全相同。"""
        self.assertGreaterEqual(len(self._files()), 4, "掃描面塌成 <4 支檔＝射程靜默歸零")

    def test_no_scalar_driven_decision_anywhere_on_the_surface(self) -> None:
        for path in self._files():
            with self.subTest(file=path.name):
                self.assertEqual(
                    QC.scalar_decision_defs(path.read_text(encoding="utf-8")), [],
                    f"{path} 出現「只吃一個純量水位就做決策」的函式 ⇒ "
                    "(pct, 距 reset 幾分鐘) 的後半在簽章層就不存在了")

    def test_the_worst_tombstone_holds_on_every_file(self) -> None:
        for path in self._files():
            with self.subTest(file=path.name):
                self.assertEqual(
                    QC.worst_mentions(path.read_text(encoding="utf-8")), [],
                    f"{path} 又出現 worst()（定義或呼叫）⇒ 那是 R82 的墓碑")

    def test_red_all_five_injections_from_the_review_turn_red(self) -> None:
        """🔴 判準自證：複審鏡那五組注入，逐組必須被抓到。

        沒有這一條，上面兩支就只是「今天恰好是空的」——與「判準看不見任何東西」
        在 rc 上完全相同。這裡直接把注入文字餵給判準本體（不動磁碟）。
        """
        cases = {
            "worst 回到 quota_gate": ("def worst(readings):\n    return readings[0]\n",
                                      QC.worst_mentions),
            "worst 回到 quota_meter": ("top = worst(bucket_readings(payload))\n",
                                       QC.worst_mentions),
            "fanout_cap 回到 quota_gate": (
                "def fanout_cap(pct: float | None) -> int | None:\n    return 2\n",
                QC.scalar_decision_defs),
            "quota_tier_of 回到 hook": (
                "def quota_tier_of(pct: float) -> str:\n    return 'normal'\n",
                QC.scalar_decision_defs),
            "fanout_cap 進 AutoClaude adapter": (
                "class A:\n    def fanout_cap(self, pct: float) -> int:\n        return 2\n",
                QC.scalar_decision_defs),
        }
        for label, (injected, judge) in cases.items():
            with self.subTest(injection=label):
                self.assertTrue(judge(injected), f"注入「{label}」沒有被判準抓到")

    def test_red_the_gate_really_fails_when_a_real_file_is_polluted(self) -> None:
        """端到端半：把注入**接在真檔內容後面**，本 gate 的斷言必須翻紅。

        上一條驗的是判準，這一條驗的是「判準真的套在這些檔上」——兩者是不同的失效。
        """
        for path in self._files():
            with self.subTest(file=path.name):
                polluted = path.read_text(encoding="utf-8") + (
                    "\n\ndef fanout_cap(pct: float) -> int:\n    return 2\n")
                self.assertEqual(QC.scalar_decision_defs(polluted), ["fanout_cap"])


# ═══════════════════════════════════════════════════════════════════════════
# M6 `.env.example` ↔ 讀取點 雙向鎖
# ═══════════════════════════════════════════════════════════════════════════
class TestM6EnvExampleBidirectionalLock(unittest.TestCase):
    def test_green_the_generated_text_is_self_consistent(self) -> None:
        self.assertEqual(Q.env_example_problems(Q.render_env_example()), [])

    def test_red_a_ghost_key_is_caught(self) -> None:
        """注入①：手工加一行 `AUTOSDD_QUOTA_FOO=1` ⇒ 必紅。"""
        problems = Q.env_example_problems(
            Q.render_env_example() + "AUTOSDD_QUOTA_FOO=1\n")
        self.assertTrue(any("幽靈鍵" in x for x in problems), problems)

    def test_red_a_dropped_key_is_caught(self) -> None:
        """注入②：`ENV_SPEC` 有、範例檔沒有 ⇒ 必紅（防「讀了但沒寫進範例」）。"""
        lines = [x for x in Q.render_env_example().splitlines()
                 if not x.startswith("AUTOSDD_QUOTA_HALT_PCT=")]
        problems = Q.env_example_problems("\n".join(lines) + "\n")
        self.assertTrue(any("漏鍵" in x for x in problems), problems)

    def test_red_handwritten_drift_is_caught(self) -> None:
        """注入③：鍵集合對、但內容被手改 ⇒ 相等斷言必紅。"""
        problems = Q.env_example_problems(
            Q.render_env_example().replace("# 開始收斂", "# 隨手改的說明"))
        self.assertTrue(any("不同步" in x for x in problems), problems)

    def test_the_four_anchors_really_are_tunable(self) -> None:
        """M6-③：現存測試逐字宣告「這兩個數字是規格，不是可調參數」，與 6c 矛盾。"""
        policy, problems = Q.load_policy({"AUTOSDD_QUOTA_HALT_PCT": "88"})
        self.assertEqual(problems, [])
        self.assertEqual(policy.halt_pct, 88.0)
        self.assertEqual(Q.pct_band(89, policy), Q.BAND_HALT)
        self.assertEqual(Q.pct_band(89, P), Q.BAND_PREPARE)

    def test_non_monotonic_thresholds_fall_back_loudly(self) -> None:
        """M6-④：非單調 ⇒ problems 非空 ＋ 回傳的 Policy **等於預設**（不靜默夾）。"""
        policy, problems = Q.load_policy({"AUTOSDD_QUOTA_NOTICE_PCT": "90",
                                          "AUTOSDD_QUOTA_CONVERGE_PCT": "50"})
        self.assertTrue(problems)
        self.assertEqual(policy, Q.DEFAULT_POLICY)

    def test_an_inverted_horizon_pair_also_falls_back(self) -> None:
        """`accel >= far` 會讓 mid 檔變成空集合——同一類的靜默失效。"""
        policy, problems = Q.load_policy({"AUTOSDD_QUOTA_ACCEL_WINDOW_MINUTES": "600"})
        self.assertTrue(problems)
        self.assertEqual(policy, Q.DEFAULT_POLICY)


# ═══════════════════════════════════════════════════════════════════════════
# R82／C1：產生器 ↔ **消費者** 的 round-trip（此前整條不存在）
# ═══════════════════════════════════════════════════════════════════════════
# 病與複審鏡實測：沿革已搬至 CrossPlatform_R127_Guard_Prose_Migration.md。
class TestM6TheGeneratedFileSurvivesItsOwnConsumer(unittest.TestCase):
    #: 帶值且真的會進 `Policy` 的鍵數（機械導出，不寫死——ENV_SPEC 長大時自己跟著走）。
    def _valued(self) -> list[Q.EnvVar]:
        return [s for s in Q.ENV_SPEC if s.attr is not None]

    def test_round_trip_render_parse_load_is_clean(self) -> None:
        """`load_policy(parse(render()))` 必須 `problems == []` 且等於 `DEFAULT_POLICY`。"""
        policy, problems = Q.load_policy(Q.parse_env_text(Q.render_env_example()))
        self.assertEqual(problems, [])
        self.assertEqual(policy, Q.DEFAULT_POLICY)

    def test_red_the_old_consumer_fails_on_every_valued_key(self) -> None:
        """🔴 合成注入：把「不剝行內註解」的舊消費者貼回來 ⇒ 每個帶值的鍵都必須報錯。

        這一條同時是上一條的鑑別力證明：沒有它，round-trip 在「產生器與消費者一起
        壞掉」時也會綠。
        """
        naive = {k.strip(): v.strip() for k, _, v in
                 (ln.strip().partition("=") for ln in Q.render_env_example().splitlines()
                  if ln.strip() and not ln.strip().startswith("#") and "=" in ln)}
        # (b) 半落地之後產生器已經不產行內註解 ⇒ 直接手工造一份「使用者手寫加註解」的檔。
        handwritten = "\n".join(
            f"{s.name}={Q._fmt_default(s.default)}    # 我自己的註記" for s in Q.ENV_SPEC)
        naive.update({k.strip(): v.strip() for k, _, v in
                      (ln.partition("=") for ln in handwritten.splitlines())})
        _policy, problems = Q.load_policy(naive)
        self.assertEqual(len(problems), len(self._valued()),
                         f"舊消費者應該讓 {len(self._valued())} 個帶值鍵全部失敗，實得 {problems}")

    def test_green_the_new_parser_handles_handwritten_inline_comments(self) -> None:
        """(a) 半：使用者手寫時加行內註解，值仍然解得出來、且真的生效。"""
        parsed = Q.parse_env_text(
            "AUTOSDD_QUOTA_HALT_PCT=88   # 我的帳號方案比較小\n"
            "# 整行註解不算鍵\n"
            "AUTOSDD_QUOTA_GUARD_OFF=    # 空值＝沒設\n")
        self.assertEqual(parsed["AUTOSDD_QUOTA_HALT_PCT"], "88")
        self.assertEqual(parsed["AUTOSDD_QUOTA_GUARD_OFF"], "")
        policy, problems = Q.load_policy(parsed)
        self.assertEqual(problems, [])
        self.assertEqual(policy.halt_pct, 88.0)

    def test_a_value_that_contains_a_hash_is_not_truncated(self) -> None:
        """鑑別力反證：只認「行首或空白之後的 #」⇒ 值本身帶 # 不得被剝掉。"""
        self.assertEqual(Q.parse_env_text("K=a#b\n")["K"], "a#b")
        self.assertEqual(Q.parse_env_text("K=a #b\n")["K"], "a")

    def test_the_generated_file_no_longer_carries_inline_comments(self) -> None:
        """(b) 半：鍵那一行只剩 `KEY=value`，說明在自己的一行上。"""
        for line in Q.render_env_example().splitlines():
            if line and not line.startswith("#"):
                self.assertNotIn("#", line, f"生成物又出現行內註解：{line!r}")

    def test_the_disk_copy_is_in_sync(self) -> None:
        """磁碟上那一份（進 repo 的範本）必須等於生成物——手寫＝第二個家。"""
        path = _REPO / ".env.example"
        self.assertTrue(path.is_file(), "根層 .env.example 不見了")
        self.assertEqual(Q.env_example_problems(path.read_text(encoding="utf-8")), [])

    def test_bad_values_are_reported_not_silently_clamped(self) -> None:
        """M6-⑤：`abc` ／ `-5` ／ `150` 三種壞值各一筆皆須進 problems。"""
        for raw in ("abc", "-5", "150"):
            with self.subTest(raw=raw):
                policy, problems = Q.load_policy({"AUTOSDD_QUOTA_HALT_PCT": raw})
                self.assertTrue(problems, f"{raw} 被靜默接受")
                self.assertEqual(policy.halt_pct, P.halt_pct, "壞值必須採用預設")

    def test_escape_hatches_are_listed_for_humans(self) -> None:
        """逃生口此前只散落在 hook 註解裡，零使用者可讀清單。"""
        names = [spec.name for spec in Q.ENV_SPEC]
        for key in ("AUTOSDD_QUOTA_GUARD_OFF", "AUTOSDD_QUOTA_FANOUT_CAP",
                    "AUTOSDD_SENTINEL_OFF", "AUTOSDD_CONTEXT_GUARD_OFF",
                    "AUTOSDD_RESUME_OFF"):
            self.assertIn(key, names)

    def test_the_resume_off_hatch_reaches_the_process_env_from_dot_env(self) -> None:
        """🔴 R97：`AUTOSDD_RESUME_OFF` 此前只讀 `os.environ`，`.env` 設了也關不掉—— round-label-ok

        `session_resume_planner.py` 要 Windows `[Environment]::SetEnvironmentVariable`
        寫登錄檔＋整個重啟 Claude Code 才吃得到。補進白名單後，同一份前置填充機制
        （`quota_gate.apply_env_defaults`）必須也能把它從 `.env` 帶進 `os.environ`。
        """
        spec = next(s for s in Q.ENV_SPEC if s.name == "AUTOSDD_RESUME_OFF")
        self.assertEqual(spec.kind, "flag")
        self.assertIsNone(spec.attr, "逃生口不得誤植進 Policy 欄位")
        self.assertEqual(spec.section, "escape")

    def test_the_disk_file_matches_the_generator_once_it_lands(self) -> None:
        """接線後 `.env.example` 必須逐字等於生成物。誠實劃界：刻意不寫 skip（skip 會
        被當成通過）而是「存在才判」——紅綠已由上面三支注入自證，這一支只負責在接線
        落地那一刻自動長出牙齒。"""
        path = _REPO / ".env.example"
        if path.exists():
            self.assertEqual(
                Q.env_example_problems(path.read_text(encoding="utf-8")), [])


# ═══════════════════════════════════════════════════════════════════════════
# M7 每一個印出去的百分比都必須指名桶名與剩餘分鐘
# ═══════════════════════════════════════════════════════════════════════════
class TestM7EveryPercentNamesItsBucket(unittest.TestCase):
    def test_green_describe_passes_for_every_table_row(self) -> None:
        for label, st, *_ in _TABLE:
            with self.subTest(row=label):
                self.assertEqual(QC.m7_problems(Q.describe(Q.decide(st, NOW, P))), [])

    def test_red_a_bare_percentage_is_caught(self) -> None:
        """注入＝掌舵者當場誤讀的**那個**形狀。"""
        self.assertTrue(QC.m7_problems("額度 54% 了，要收斂"))

    def test_red_naming_the_bucket_but_not_the_horizon(self) -> None:
        """只補桶名不補分鐘 ⇒ 仍必紅（兩個都是 6b 的輸入）。"""
        problems = QC.m7_problems("kind=weekly_all 54% 了，要收斂")
        self.assertEqual(len(problems), 1, problems)

    def test_both_axes_are_named_when_both_halt(self) -> None:
        """兩軸同時 halt 時訊息必須**兩軸都說**；今天只渲染 `worst()` 那一格。"""
        text = Q.describe(Q.decide(
            state(("session", 96, 20), ("weekly_all", 97, 8640)), NOW, P))
        self.assertIn("kind=session", text)
        self.assertIn("kind=weekly_all", text)
        self.assertEqual(QC.m7_problems(text), [])

    def test_red_removing_the_separators_no_longer_launders_a_bare_percentage(
            self) -> None:
        """🔴 ⑦ 的紅綠自證：chunk 級判準被「拿掉分隔符」矇混（第二個百分比坐在第一個
        桶的名牌旁即放行）；百分比級判準逐個問 ⇒ 抓到兩筆。"""
        laundered = "kind=session 61% 剩 13 分鐘 57% 剩 8233 分鐘"
        self.assertEqual(QC.chunk_level_m7_problems(laundered), [],
                         "控制組：舊判準本來就該放行這一則（那正是它的病）")
        problems = QC.m7_problems(laundered)
        self.assertEqual(len(problems), 1, problems)
        self.assertIn("沒說是哪一桶", problems[0])

    def test_the_separator_is_not_part_of_the_criterion(self) -> None:
        """把 `describe()` 的分隔符全換掉，判準的答案必須一個字都不變。"""
        text = Q.describe(Q.decide(
            state(("session", 61, 13.5), ("weekly_all", 57, 8233)), NOW, P))
        for old, new in (("；", " / "), ("　", " ")):
            text = text.replace(old, new)
        self.assertEqual(QC.m7_problems(text), [])
        self.assertEqual(len(QC.PCT_RE.findall(text)), 2)

    def test_the_unmeasurable_message_carries_no_bare_percentage(self) -> None:
        d = Q.decide(Q.QuotaState(axes=(), measured_at=NOW.isoformat(),
                                  source="cache", reason="http-401"), NOW, P)
        text = Q.describe(d)
        self.assertEqual(QC.PCT_RE.findall(text), [])
        self.assertIn("http-401", text)


# ═══════════════════════════════════════════════════════════════════════════
# M8 檔案契約的兩個消費者必須同步（本包只交付判準 ＋ 比對，不動那兩支檔）
# ═══════════════════════════════════════════════════════════════════════════
_METER = _REPO / "tools" / "lib" / "quota_meter.py"
_ADAPTER = (_REPO / "AutoClaude" / "autoclaude" / "infra" / "adapters"
            / "file_quota_meter.py")
_SCHEMA_RE = re.compile(r'SCHEMA\s*[:=]\s*(?:str\s*=\s*)?"([^"]+)"')


def schema_sync_problems(meter_src: str, adapter_src: str) -> list[str]:
    """兩支檔宣告的 `SCHEMA` 字串必須相等（純文字判準，可注入）。"""
    a = _SCHEMA_RE.search(meter_src)
    b = _SCHEMA_RE.search(adapter_src)
    if a is None or b is None:
        return ["至少一側找不到 SCHEMA 宣告"]
    if a.group(1) != b.group(1):
        return [f"SCHEMA 不同步：meter={a.group(1)} adapter={b.group(1)}——"
                "adapter 對 schema 不符的反應是回 None，而 None 被它自己的測試"
                "釘成正確行為 ⇒ 失效全綠、完全靜默"]
    return []


class TestM8SchemaStaysInSync(unittest.TestCase):
    def test_green_two_matching_declarations(self) -> None:
        self.assertEqual(schema_sync_problems(
            'SCHEMA = "autosdd.quota/2"', 'SCHEMA: str = "autosdd.quota/2"'), [])

    def test_red_only_one_side_bumped(self) -> None:
        """注入①：meter 升到 /2、adapter 留 /1 ⇒ 必紅。"""
        self.assertTrue(schema_sync_problems(
            'SCHEMA = "autosdd.quota/2"', 'SCHEMA: str = "autosdd.quota/1"'))

    def test_red_a_missing_declaration(self) -> None:
        self.assertTrue(schema_sync_problems('SCHEMA = "autosdd.quota/2"', "pass"))

    def test_the_two_real_files_agree_today(self) -> None:
        """對磁碟現況比對。🔴 兩支檔皆**不屬本包**（in-flight），故存在才判。

        誠實劃界：M8-②③（餵一份合法 /2 快取給 adapter、`resume_wait_seconds`
        必須約 360 秒）本包**驗不到**——那要動 adapter，而 adapter 一行都不准動。
        """
        if _METER.exists() and _ADAPTER.exists():
            self.assertEqual(schema_sync_problems(
                _METER.read_text(encoding="utf-8"),
                _ADAPTER.read_text(encoding="utf-8")), [])


# ═══════════════════════════════════════════════════════════════════════════
# M8-b 檔案契約的**路徑**那一半（R83／F2-①）：判準＝兩邊算路徑的「家」token 序列相等
# ——搬家可以，但必須同一次 commit 動兩支檔。立案與取捨原文＝R95 Pace 證據檔 §7。
# ═══════════════════════════════════════════════════════════════════════════
#: 「家」只可能來自這幾個地方——刻意白名單（抓所有識別字會把寫法差異也算進去＝假紅，
#: 第一版實測如此；假紅的鎖活不過一輪）。
_HOME_SOURCE_RE = re.compile(
    r"tempfile\.gettempdir|Path\.home|os\.path\.expanduser|expanduser|"
    r"os\.environ|os\.getenv")
#: 檔名那一段由 `QuotaCacheContractHomeTest` 另一側守（meter↔hook 的 `CACHE_NAME` 間接
#: 層）。本判準只問「**目錄**那一段是不是同一個算法」，所以在這兩個 token 處截斷。
_FILENAME_TOKENS = ("CACHE_NAME", '"autosdd_quota.json"')


def cache_home_tokens(source: str) -> list[str]:
    """把一支檔算「快取住哪裡」的那個運算式抽成可比對的 token 序列（家 ＋ 目錄字面）。"""
    tokens: list[str] = []
    for line in source.splitlines():
        text = line.strip()
        # 註解裡照抄契約是允許的（adapter 檔頭就有一行）——它不是第二個實作。
        if text.startswith("#") or not any(t in text for t in _FILENAME_TOKENS):
            continue
        head = text
        for token in _FILENAME_TOKENS:
            head = head.split(token)[0]
        tokens += _HOME_SOURCE_RE.findall(head)
        tokens += re.findall(r'"([^"]+)"', head)   # `.cache` / `autosdd` 這種目錄字面
    return tokens


def cache_home_sync_problems(meter_src: str, adapter_src: str) -> list[str]:
    """兩支檔算出來的快取**目錄**必須來自同一個算法（純文字判準，可注入）。"""
    a, b = cache_home_tokens(meter_src), cache_home_tokens(adapter_src)
    if not a or not b:
        return ["至少一側找不到快取路徑運算式 ⇒ 契約的路徑那一半沒有家"]
    if a != b:
        return [f"快取路徑算法不同步：meter={a} adapter={b}——adapter 對「檔不在」的反應是"
                "回 None（＝量不到），而 None 被它自己的測試釘成正確行為 ⇒ 失效全綠、"
                "完全靜默。搬家必須同一次 commit 動兩支檔"]
    return []


class TestM8bCacheHomeStaysInSync(unittest.TestCase):
    _METER_LIKE = "    return Path(tempfile.gettempdir()) / CACHE_NAME\n"
    _ADAPTER_LIKE = ('        self._path = Path(path) if path else '
                     'Path(tempfile.gettempdir()) / "autosdd_quota.json"\n')

    def test_green_two_matching_expressions(self) -> None:
        self.assertEqual(cache_home_sync_problems(
            self._METER_LIKE, self._ADAPTER_LIKE), [])

    def test_red_only_the_meter_moves_home(self) -> None:
        """注入①＝F2-① 提議的那個修法只做一半 ⇒ 必紅（這就是它存在的理由）。"""
        moved = '    return Path.home() / ".cache" / "autosdd" / CACHE_NAME\n'
        problems = cache_home_sync_problems(moved, self._ADAPTER_LIKE)
        self.assertEqual(len(problems), 1, problems)
        self.assertIn("完全靜默", problems[0])

    def test_green_when_both_move_together(self) -> None:
        """對稱的控制組：**一起**搬家必須放行，否則這道鎖鎖的是實作不是性質。"""
        self.assertEqual(cache_home_sync_problems(
            '    return Path.home() / ".cache" / "autosdd" / CACHE_NAME\n',
            '        self._path = Path(path) if path else '
            'Path.home() / ".cache" / "autosdd" / "autosdd_quota.json"\n'), [])

    def test_red_a_missing_expression(self) -> None:
        self.assertTrue(cache_home_sync_problems(self._METER_LIKE, "pass"))

    def test_the_two_real_files_agree_today(self) -> None:
        """對磁碟現況比對（adapter 不屬本包，故存在才判——同 M8 的體例）。"""
        if _METER.exists() and _ADAPTER.exists():
            self.assertEqual(cache_home_sync_problems(
                _METER.read_text(encoding="utf-8"),
                _ADAPTER.read_text(encoding="utf-8")), [])

    def test_the_cache_dir_env_literal_matches_verbatim_in_both_homes(self) -> None:
        """DEF-200-225：上面的目錄運算式判準**掃不到常數字串本身**——任一側單獨改
        `CACHE_DIR_ENV` 字面，另一側的快取目錄覆寫從此靜默讀不到 ⇒ 逐字比對兩家。"""
        if not (_METER.exists() and _ADAPTER.exists()):
            return  # 同 M8 體例：adapter 不屬本包，存在才判
        found = {p.name: re.search(r'^CACHE_DIR_ENV\s*=\s*"([^"]*)"',
                                   p.read_text(encoding="utf-8"), re.M)
                 for p in (_METER, _ADAPTER)}
        missing = sorted(name for name, mo in found.items() if mo is None)
        self.assertEqual(missing, [], "抽不到 CACHE_DIR_ENV 字面——判準基底失效，不是「已同步」")
        self.assertEqual(found[_METER.name].group(1), found[_ADAPTER.name].group(1),
                         "CACHE_DIR_ENV 兩家字面不同步（DEF-200-225）："
                         f"{ {n: m.group(1) for n, m in found.items()} }")


class TestPaceContractLivesBesideTheQuotaCache(unittest.TestCase):
    """DEF-200-445：配速契約的寫入端寫 TEMP、引擎讀取端讀家目錄，分家一個多月沒人發現——
    `TestR86…` 只比檔名與 schema 兩個字面，`TestM8b…` 只比 quota 快取本身。引擎以
    `_path.with_name(...)` 衍生契約檔，所以**目錄**必須由同一個 SSOT（`quota_meter.cache_path()`）
    決定；跨側的真寫入→真讀取 E2E 住 `AutoClaude/tests/test_r86_pace_contract.py`。"""

    def setUp(self) -> None:
        env = mock.patch.dict(os.environ)  # 本類改的環境變數不得外洩到同行程的其他測試
        env.start()
        self.addCleanup(env.stop)
        os.environ.pop(M.CACHE_DIR_ENV, None)
        self.tmp = Path(tempfile.mkdtemp(prefix="pc_beside_"))
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)

    def test_the_cache_dir_override_moves_both_files_together(self) -> None:
        """一個旋鈕要同時搬動兩個檔：任一側不認它，兩邊就不再碰面，而失敗表徵與成功相同。"""
        os.environ[M.CACHE_DIR_ENV] = str(self.tmp)
        self.assertEqual(PC.contract_path().parent, M.cache_path().parent)
        self.assertEqual(PC.contract_path().parent, self.tmp)

    def test_without_the_override_both_files_live_in_the_home_directory(self) -> None:
        """預設落點＝家目錄（DEF-200-012：macOS 每個 launchd 服務的 `$TMPDIR` 各自獨立，
        暫存目錄不能是跨行程共享契約的家）。"""
        with mock.patch.object(Path, "home", return_value=self.tmp):
            self.assertEqual(PC.contract_path().parent, M.cache_path().parent)
            self.assertEqual(PC.contract_path().parent, self.tmp)

    def test_the_writer_never_resolves_its_directory_from_the_temp_dir_again(self) -> None:
        """DEF-200-445 的原症狀字面是 `gettempdir`。AST 判準只看程式碼、不看 docstring 與註解：
        說明文字可以提它，呼叫不行。"""
        tree = ast.parse((_REPO / "tools" / "lib" / "pace_contract.py").read_text(
            encoding="utf-8"))
        hits = [n.lineno for n in ast.walk(tree)
                if (isinstance(n, ast.Attribute) and n.attr == "gettempdir")
                or (isinstance(n, ast.Name) and n.id == "gettempdir")]
        self.assertEqual(hits, [], f"pace_contract.py 的程式碼又在用 gettempdir（行 {hits}）")

    def test_the_family_sibling_is_written_beside_the_canonical_file(self) -> None:
        """DEF-200-437 的家族兄弟檔由 canonical 的檔名衍生——目錄一旦分家，兄弟檔跟著失蹤。
        走預設路徑（不注入 `path=`）：兩份都必須落在 quota 快取目錄。"""
        os.environ[M.CACHE_DIR_ENV] = str(self.tmp)
        st = state(("session", 10, 30))
        self.assertTrue(PC.write(Q.decide(st, NOW, P), st, P.max_fanout, P.halt_pct,
                                 model="claude-fable-5-1"))
        self.assertEqual(sorted(p.name for p in self.tmp.glob("autosdd_pace*.json")),
                         ["autosdd_pace.json", "autosdd_pace_fable.json"])
        self.assertEqual((self.tmp / "autosdd_pace_fable.json").read_text(encoding="utf-8"),
                         (self.tmp / "autosdd_pace.json").read_text(encoding="utf-8"))

    def test_a_cache_dir_that_does_not_exist_yet_is_created_by_the_first_write(self) -> None:
        """目錄不再保證存在（修前走的 `gettempdir()` 必存在）：覆寫目錄指向尚未建立的子目錄時，
        寫入端須與 `quota_meter.write_cache` 同語意先建；否則首次寫入只回 False、引擎走保守地板。"""
        target = self.tmp / "not" / "yet"
        os.environ[M.CACHE_DIR_ENV] = str(target)
        st = state(("session", 10, 30))
        self.assertTrue(PC.write(Q.decide(st, NOW, P), st, P.max_fanout, P.halt_pct))
        self.assertTrue((target / PC.CONTRACT_NAME).is_file())

    def test_an_unresolvable_home_makes_write_fail_soft_instead_of_raising(self) -> None:
        """`Path.home()` 拋 RuntimeError（家目錄解析不出）時，`write()` 說一次、回 False，不拋。"""
        st, err = state(("session", 10, 30)), io.StringIO()
        with mock.patch.object(Path, "home", side_effect=RuntimeError("no home")), \
                mock.patch.object(sys, "stderr", err):
            ok = PC.write(Q.decide(st, NOW, P), st, P.max_fanout, P.halt_pct)
        self.assertFalse(ok)
        self.assertEqual(err.getvalue().count("⚠️"), 1, err.getvalue())


# ═══════════════════════════════════════════════════════════════════════════
# M9 「量不到」不得等於「不設限」
# ═══════════════════════════════════════════════════════════════════════════
#: 規格 S7 的失效字面（`no-horizon` 那一列有桶，不在本表）。本表是「每個字面都必須
#: 被 M9 兩條不變量掃過」的登記處（家在 `quota_meter.REASON_*`；同步由
#: `TestMeterReasonsAreAllRegistered` 機械守）。keychain-timeout 立案全文＝Pace 證據檔 §7-R95-L3。
_UNMEASURABLE_REASONS = (
    "no-credentials", "no-credentials-darwin", "keychain-timeout",
    "http-401", "http-5xx", "meter-unreachable", "no-buckets",
    "stale-cache", "expired-cache", "schema-mismatch", "no-cache",
    "http-429-unmeasured", "token-expired",
)


# 🔴 立案（R83／F2-③，同 `TestM8SchemaStaysInSync` 形狀）：漏登記＝失明而 rc 全綠。
# 分母是**現查** meter 的 `REASON_*` 宣告集合，不是寫死清單。全文＝Pace 證據檔 §7-R95-L5。
_METER_REASON_RE = re.compile(r"^REASON_([A-Z0-9_]+)\s*=\s*\"([^\"]+)\"", re.MULTILINE)
#: 「量到了」的字面，語意上不屬本表——例外必須**具名**而不是靠註解。目前只有 `ok`：429 已改走
#: 「量不到」（`http-429-unmeasured`，登記在上表），兩表互斥見下方
#: `test_the_exemptions_are_not_also_registered_as_unmeasurable`。
_NOT_A_FAILURE = ("ok",)


def reason_registry_problems(meter_src: str, registered: tuple[str, ...]) -> list[str]:
    """meter 宣告的每一個失效字面都必須登記進 `_UNMEASURABLE_REASONS`（純文字判準）。"""
    declared = {value for _, value in _METER_REASON_RE.findall(meter_src)}
    missing = sorted(declared - set(registered) - set(_NOT_A_FAILURE))
    return [f"`{name}` 是 quota_meter 宣告的失效字面，卻沒有登記進 _UNMEASURABLE_REASONS"
            "⇒ M9 那兩條不變量對它零覆蓋，而分母少一項是靜默的" for name in missing]


class TestMeterReasonsAreAllRegistered(unittest.TestCase):
    def test_the_exemptions_are_not_also_registered_as_unmeasurable(self) -> None:
        """兩表**互斥**：一個字面不得同時是「量到了」與「量不到」。

        沒有這一格時 `_NOT_A_FAILURE` 就是一個無代價的消音清單（往裡面加一個名字即可
        讓漏登記的鎖閉嘴）。互斥讓「豁免」變成一個**有語意的宣稱**：宣稱它帶著讀數。
        """
        self.assertEqual(set(_NOT_A_FAILURE) & set(_UNMEASURABLE_REASONS), set())

    def test_green_the_real_meter_is_fully_registered(self) -> None:
        if _METER.exists():
            self.assertEqual(reason_registry_problems(
                _METER.read_text(encoding="utf-8"), _UNMEASURABLE_REASONS), [])

    def test_red_a_newly_declared_reason_that_nobody_registered(self) -> None:
        """注入①：取數層長出一個新字面而本表沒動 ⇒ 必紅。"""
        problems = reason_registry_problems(
            'REASON_FOO = "brand-new-failure"\n', _UNMEASURABLE_REASONS)
        self.assertEqual(len(problems), 1, problems)
        self.assertIn("brand-new-failure", problems[0])

    def test_red_this_rounds_own_reason_would_have_been_caught(self) -> None:
        """注入②：拿掉本輪新增的那一個 ⇒ 必紅（證明它不是事後補記的裝飾）。"""
        without = tuple(r for r in _UNMEASURABLE_REASONS if r != "keychain-timeout")
        self.assertTrue(reason_registry_problems(
            'REASON_KEYCHAIN_TIMEOUT = "keychain-timeout"\n', without))

    def test_ok_is_the_only_exemption_and_it_is_named(self) -> None:
        """控制組：`REASON_OK` 不得因為這道鎖而被逼進失效表（它是「量到了」）。"""
        self.assertEqual(reason_registry_problems(
            'REASON_OK = "ok"\n', _UNMEASURABLE_REASONS), [])
        self.assertNotIn("ok", _UNMEASURABLE_REASONS)


def m9_problems(decide_fn) -> list[str]:
    """兩條不變量：量不到時 `0 < cap <= degraded_cap`，且**永不** halt。"""
    problems = []
    for reason in _UNMEASURABLE_REASONS:
        st = Q.QuotaState(axes=(), measured_at=NOW.isoformat(),
                          source="cache", reason=reason)
        cap = decide_fn(st).cap
        if cap is None:
            problems.append(f"{reason}: cap 是 None ⇒ 量不到等於不設限")
        elif cap == 0:
            problems.append(f"{reason}: cap 是 0 ⇒ 對一個沒量到的值開火")
        elif cap > P.degraded_cap:
            problems.append(f"{reason}: cap={cap} 超過 degraded_cap")
    return problems


class TestM9UnmeasurableIsNotUnlimited(unittest.TestCase):
    def test_green_the_real_decide_passes(self) -> None:
        self.assertEqual(m9_problems(lambda st: Q.decide(st, NOW, P)), [])

    def test_red_when_unmeasurable_falls_back_to_none(self) -> None:
        """注入＝今天 shipped 的行為（`fanout_cap(None) is None`）⇒ 必紅。"""
        broken = lambda st: Q.Decision(None, 0, Q.BAND_FREE, None, (), st.reason)  # noqa: E731
        self.assertEqual(len(m9_problems(broken)), len(_UNMEASURABLE_REASONS))

    def test_red_when_unmeasurable_is_escalated_to_halt(self) -> None:
        """反向：把量不到升級成 halt 也必紅（絕不對未量到的值開火）。"""
        broken = lambda st: Q.Decision(0, 0, Q.BAND_HALT, None, (), st.reason)  # noqa: E731
        self.assertEqual(len(m9_problems(broken)), len(_UNMEASURABLE_REASONS))

    def test_no_horizon_only_slows_down_it_does_not_degrade(self) -> None:
        """S7「200、有桶、無任何 `resets_at`」那一列：走 ×0.5，不是 degraded。"""
        d = Q.decide(Q.QuotaState(
            # 🔴 R89：`spend` → `weekly_all`（保險軸不進 cap 聚合，拿它測 cap 會失準）。
            axes=(axis("weekly_all", 88, None), axis("nimbus_quill", 0, None)),
            measured_at=NOW.isoformat(), source="endpoint",
            reason="no-horizon"), NOW, P)
        self.assertEqual([r.horizon for r in d.per_axis],
                         [Q.AXIS_NONE, Q.AXIS_NONE])
        self.assertEqual(d.cap, 1)

    def test_the_degraded_band_is_not_a_measured_band(self) -> None:
        """band 不得填成 `converge`——那是一句沒量到卻宣稱量到的假話。"""
        d = Q.decide(Q.QuotaState(axes=(), measured_at=NOW.isoformat(),
                                  source="cache", reason="http-401"), NOW, P)
        self.assertEqual(d.band, Q.BAND_UNMEASURED)
        self.assertNotIn(d.band, (Q.BAND_FREE, Q.BAND_NOTICE, Q.BAND_CONVERGE,
                                  Q.BAND_PREPARE, Q.BAND_HALT))

    def test_a_zero_degraded_cap_still_never_locks_solid(self) -> None:
        """設定把 degraded_cap 逼到 0 時仍必須 `>=1`（禁止靜默鎖死）。"""
        weird = Q.Policy(degraded_cap=0)
        d = Q.decide(Q.QuotaState(axes=(), measured_at=NOW.isoformat(),
                                  source="cache", reason="no-cache"), NOW, weird)
        self.assertEqual(d.cap, 1)


# ═══════════════════════════════════════════════════════════════════════════
# M10 決策入口唯一化（本層可釘的那一半）
# ═══════════════════════════════════════════════════════════════════════════
class TestM10SingleDecisionEntry(unittest.TestCase):
    def test_green_only_decide_builds_a_decision(self) -> None:
        self.assertEqual(QC.decision_constructors(_MODULE_SRC), ["decide"])

    def test_red_a_second_derivation_path_is_caught(self) -> None:
        """注入：hook 裡再長出一條自己推導 band/cap 的路徑 ⇒ 必紅。"""
        injected = _MODULE_SRC + (
            "\n\ndef quota_gate(payload):\n"
            "    return Decision(2, 1, BAND_PREPARE, None, (), 'ok')\n")
        self.assertEqual(QC.decision_constructors(injected), ["decide", "quota_gate"])

    def test_decide_is_patchable_so_a_spy_can_be_installed(self) -> None:
        """接線時 M10 要用 `mock.patch` 裝 spy；`decide` 必須是模組層可替換的名字。"""
        self.assertTrue(callable(Q.decide))
        self.assertIs(getattr(Q, "decide"), Q.decide)
        self.assertEqual(Q.decide.__module__, "quota_policy")

    def test_the_module_is_pure_no_io_no_network(self) -> None:
        """純函式層：不得 import 網路／檔案系統／os.environ 那一族。"""
        banned = {"urllib", "requests", "socket", "http", "subprocess", "os"}
        imported = set()
        for node in ast.walk(ast.parse(_MODULE_SRC)):
            if isinstance(node, ast.Import):
                imported |= {a.name.split(".")[0] for a in node.names}
            elif isinstance(node, ast.ImportFrom) and node.module:
                imported.add(node.module.split(".")[0])
        self.assertEqual(imported & banned, set(), f"實得 {sorted(imported)}")
        self.assertNotIn("open(", _MODULE_SRC.replace("path.open(", ""))


# ═══════════════════════════════════════════════════════════════════════════
# R84／6b：pace 兩個係數必須可由 `.env` 調，而**方向**必須被機械守
# ═══════════════════════════════════════════════════════════════════════════
# 病＝乘數寫死的 dict 結構上不可能被參數化；開放後的新危害＝「near < far」這種跨鍵
# 關係錯誤會讓加速變減速。立案全文＝R95 Pace 證據檔 §7-R95-L4。
class TestR84ThePaceCoefficientsAreTunableAndDirectional(unittest.TestCase):
    def test_the_two_knobs_are_declared_and_reach_the_policy(self) -> None:
        """`.env` 兩個鍵 → `Policy` 欄位 → 真的改變 rec（三段都要接上）。"""
        names = [s.name for s in Q.ENV_SPEC]
        self.assertIn("AUTOSDD_QUOTA_PACE_NEAR", names)
        self.assertIn("AUTOSDD_QUOTA_PACE_FAR", names)
        policy, problems = Q.load_policy({"AUTOSDD_QUOTA_PACE_NEAR": "4"})
        self.assertEqual(problems, [])
        self.assertEqual(policy.pace_near, 4.0)
        # 0%＋5 分鐘後 reset：預設 ×2 ⇒ 16（撞 max_fanout）；把 max_fanout 一起放大才看得到 ×4
        loose, _ = Q.load_policy({"AUTOSDD_QUOTA_PACE_NEAR": "4",
                                  "AUTOSDD_QUOTA_MAX_FANOUT": "64"})
        self.assertEqual(Q.decide(state(("session", 0, 5)), NOW, loose).recommended_fanout, 32)
        self.assertEqual(Q.decide(state(("session", 0, 5)), NOW, P).recommended_fanout, 16)

    def test_a_reversed_direction_is_reported_not_silently_applied(self) -> None:
        """🔴 near<1 或 far>1 ＝「近 reset 就減速」⇒ 必須進 problems 並整組退回預設。"""
        for env in ({"AUTOSDD_QUOTA_PACE_NEAR": "0.5"}, {"AUTOSDD_QUOTA_PACE_FAR": "2"}):
            with self.subTest(env=env):
                policy, problems = Q.load_policy(env)
                self.assertTrue(problems, f"{env} 被靜默接受＝方向鎖恆綠")
                self.assertEqual(policy, Q.DEFAULT_POLICY)

    def test_red_removing_the_direction_check_makes_the_reversal_silent(self) -> None:
        """🔴 合成注入：直接構造反向 `Policy`（繞過 env 值域）⇒ 方向判準必須自己抓到。

        沒有這一支，上一支可能只是被 `ENV_SPEC` 的 lo／hi 擋掉——那守不到程式內構造。
        """
        reversed_policy = Q.Policy(pace_near=0.5, pace_far=2.0)
        problems = Q.policy_monotonicity_problems(reversed_policy)
        self.assertTrue([p for p in problems if "[方向]" in p], f"實得 {problems}")
        self.assertEqual([p for p in Q.policy_monotonicity_problems(P) if "[方向]" in p], [])

    def test_the_multiplier_has_exactly_one_home(self) -> None:
        """乘數不得再有模組層寫死的第二個家（同 repo 判過的「同一份知識兩個家」）。"""
        self.assertFalse(hasattr(Q, "_MULTIPLIER"), "舊的寫死 dict 又長回來了")
        self.assertEqual(Q._mult(Q.AXIS_NEAR, P), P.pace_near)
        self.assertEqual(Q._mult(Q.AXIS_FAR, P), P.pace_far)
        self.assertEqual(Q._mult(Q.AXIS_NONE, P), P.pace_far)
        self.assertEqual(Q._mult(Q.AXIS_MID, P), 1.0)


# ═══════════════════════════════════════════════════════════════════════════
# R86 缺陷 A（門檻是絕對分鐘數）／B（瞬時 pct 無意義）／C（cap 保護錯的配額）
# ═══════════════════════════════════════════════════════════════════════════
# 判準本體、對照組（R85 版判讀的程式重建）、掃描網格與 CLI 校準基準全住
# `tools/lib/quota_criteria.py`；逐項實測數字與治法辯護住
# `docs/06_quality/CrossPlatform_R86_Pace_Calibration.md`。本節只做斷言。
class TestR86WindowRelativeHorizonAndCrossWindowAmortization(unittest.TestCase):
    def test_defect_a_the_same_distance_means_different_things_per_window(self) -> None:
        """同 pct、同 reset 距離、不同窗長 ⇒ 新版必須分歧；R85 版必須**逐格相同**。"""
        old, new = QC.defect_a_divergence(P, Q, NOW)
        self.assertEqual(old[0], old[1], "對照組：R85 版本來就看不到窗長（那正是缺陷 A）")
        self.assertEqual(new, (Q.AXIS_FAR, Q.AXIS_NEAR), f"新版仍然看不到窗長：{new}")

    def test_defect_b_the_same_pct_at_two_burn_rates_gets_two_caps(self) -> None:
        """74% ＋ 已過 20%／90% ⇒ 新版 cap 必須不同；R85 版必須相同。"""
        old, new = QC.defect_b_divergence(P, Q, NOW)
        self.assertEqual(old[0], old[1], "對照組：R85 版對燃燒率整片失明（那正是缺陷 B）")
        self.assertLess(new[0], new[1], f"超支的那一格必須比省的那一格緊：{new}")

    def test_defect_c_this_window_allowance_moves_with_the_long_window(self) -> None:
        """短窗讀數完全相同、長窗剩餘窗數不同 ⇒ 本窗餘裕與 cap 必須不同。"""
        old, caps, headrooms = QC.defect_c_divergence(P, Q, NOW)
        self.assertEqual(old[0], old[1], "對照組：R85 版沒有跨窗攤提這個概念")
        self.assertNotEqual(caps[0], caps[1], f"攤提沒有進到 cap：{caps}")
        self.assertGreater(headrooms[0], headrooms[1], "長窗剩餘窗數愈多 ⇒ 本窗配額愈小")

    def test_acceleration_never_happens_without_evidence_of_thrift(self) -> None:
        """🔴 方向鎖（本節最重要的一支）：新版**只准**在有節省證據時比 R85 版鬆。"""
        looser, unlicensed = QC.unlicensed_acceleration(P, Q, W, NOW)
        self.assertTrue(looser, "一格都沒有放寬 ⇒ 這支測試失去鑑別力（缺陷 A 沒被治）")
        self.assertEqual(unlicensed, [], f"無證據就放寬了：{unlicensed[:5]}")

    def test_amortization_only_tightens_and_never_triggers_halt(self) -> None:
        """攤提是 `max(原始 pct, 攤提後)` ⇒ 換算比被設成任何值都不可能放寬；且封頂在 halt-1。"""
        for ratio in (0.1, 1.0, 7.0, 1e6):
            shown = W.band_inputs((("five_hour", 40.0), ("seven_day", 75.0)),
                                  (100.0, 9000.0), (300.0, 10080.0), ratio, 95.0)[0]
            self.assertGreaterEqual(shown[0], 40.0, f"r={ratio} 讓攤提放寬了")
            self.assertEqual(shown[1], 75.0, "攤提不得動長窗那一軸的水位")
        hot = W.band_inputs((("five_hour", 90.0), ("seven_day", 99.0)),
                            (100.0, 9000.0), (300.0, 10080.0), 1.0, 95.0)[0]
        self.assertEqual(Q.pct_band(hot[0], P), Q.BAND_PREPARE, "推導值把短窗推進 halt 帶")
        self.assertEqual(W.band_inputs((("five_hour", 99.0),), (100.0,), (300.0,),
                                       1.0, 95.0)[0][0], 99.0, "真 halt 的軸被放寬了")

    def test_an_unresolvable_window_keeps_the_shipped_absolute_thresholds(self) -> None:
        """窗長解不出 ⇒ 逐格等於 R85 版（向後相容是**跑出來的**，不是宣稱的）。"""
        self.assertIsNone(W.window_minutes("session"))
        self.assertEqual(QC.backward_compat_problems(P, Q, NOW), [])

    def test_the_conversion_ratio_is_conservative_while_samples_are_thin(self) -> None:
        """樣本不足 ⇒ 取 min 並**說出來**；翻頁不得被讀成一次負燃燒的觀測。"""
        ratio, note = W.estimate_ratio(list(W.SEED_OBSERVATIONS))
        self.assertIn("保守", note)
        self.assertLess(ratio, 15.0, "點估 15 是上界；下界才是保守側")
        self.assertEqual(W.estimate_ratio([])[0], None)
        text = "".join(W.row_of(ts, (("five_hour", s), ("seven_day", lg)))
                       for ts, s, lg, _fp in W.SEED_OBSERVATIONS)
        self.assertEqual(len(W.rows_from_jsonl(text + text)), 2)
        self.assertEqual(W.rows_from_jsonl("not json\n{}\n{\"pct\": 3}\n"), [])
        rows = [("2026-08-12T01:00+08:00", 10.0, 70.0), ("2026-08-12T02:00+08:00", 40.0, 72.0),
                ("2026-08-12T07:00+08:00", 5.0, 73.0), ("2026-08-12T08:00+08:00", 35.0, 75.0)]
        self.assertEqual([len(s) for s in W.segments(rows)], [2, 2])
        self.assertIsNone(W.ratio_of(-30.0, 1.0), "翻頁的負差值不得產生換算比")

    def test_the_helm_cli_screen_reconciles_with_the_axes_snapshot(self) -> None:
        """🔴 外部校準憑證：CLI 畫面上的兩個數字 vs 程式從 `axes[]` 算出來的兩個數字。"""
        text, pct, resets_at, read_at, cli_minutes = QC.CLI_CALIBRATION
        self.assertIn(f"{pct:g}% used", text)
        when = datetime.fromisoformat(read_at)
        self.assertAlmostEqual(Q.minutes_to_reset(resets_at, when), cli_minutes,
                               delta=QC.CLI_TOLERANCE_MINUTES)
        reading = Q.axes_of(Q.QuotaState((Q.Axis("session", pct, resets_at),),
                                         read_at, "endpoint", "ok"), when, P)[0]
        self.assertEqual(reading.axis.pct, pct, "pct 必須逐字吻合，不吃容差")
        self.assertAlmostEqual(reading.minutes, cli_minutes,
                               delta=QC.CLI_TOLERANCE_MINUTES)


class TestR93PlanChangeAdaptiveAmortization(unittest.TestCase):
    """R93／DEF-200-122：換方案/換帳號的分區過濾（`filter_by_signature`）。分區優於
    偵測——過濾發生在 `segments()`／`estimate_ratio()` 之前，兩者零改動。
    """

    def test_row_of_round_trips_the_signature(self) -> None:
        text = W.row_of("2026-08-16T00:00:00+08:00",
                        (("five_hour", 10.0), ("seven_day", 20.0)),
                        fp=("five_hour", "session"))
        rows = W.rows_from_jsonl(text)
        self.assertEqual(rows[0][3], ("five_hour", "session"))

    def test_legacy_rows_without_fp_key_parse_to_none(self) -> None:
        """本輪落地之前寫下的舊落款沒有 `fp` 鍵 ⇒ 必須解成 `None`，不是 `()`。"""
        line = json.dumps({"ts": "2026-08-16T00:00:00+08:00",
                           "pct": {"five_hour": 10.0, "seven_day": 20.0}})
        rows = W.rows_from_jsonl(line + "\n")
        self.assertEqual(len(rows), 1)
        self.assertIsNone(rows[0][3])

    def test_filter_by_signature_excludes_none_even_when_signature_is_empty(self) -> None:
        rows = [("t1", 1.0, 2.0, None)]
        self.assertEqual(W.filter_by_signature(rows, ()), [])

    def test_filter_by_signature_is_symmetric_for_shrink_and_grow(self) -> None:
        """🔴 SA 條件②，本規格最重要的一支：雙向都要驗，不能只驗其一。"""
        sig_a = ("extra_usage", "five_hour", "session")   # 大→小：extra_usage 之後消失
        sig_b = ("five_hour", "session", "weekly_scoped")  # 小→大：weekly_scoped 新增
        rows_a = [("2026-08-01T00:00:00+08:00", 1.0, 70.0, sig_a),
                 ("2026-08-01T01:00:00+08:00", 10.0, 71.0, sig_a)]
        rows_b = [("2026-08-02T00:00:00+08:00", 2.0, 60.0, sig_b),
                 ("2026-08-02T01:00:00+08:00", 12.0, 61.0, sig_b)]
        mixed = rows_a + rows_b
        only_a = W.filter_by_signature(mixed, sig_a)
        only_b = W.filter_by_signature(mixed, sig_b)
        self.assertEqual(only_a, [(r[0], r[1], r[2]) for r in rows_a])
        self.assertEqual(only_b, [(r[0], r[1], r[2]) for r in rows_b])
        self.assertTrue(all(row not in only_b for row in only_a), "大→小的樣本混進了另一池")
        self.assertTrue(all(row not in only_a for row in only_b), "小→大的樣本混進了另一池")

    def test_seed_observations_never_enter_any_pool(self) -> None:
        for signature in ((), ("five_hour",), ("five_hour", "seven_day")):
            with self.subTest(signature=signature):
                self.assertEqual(
                    W.filter_by_signature(list(W.SEED_OBSERVATIONS), signature), [])

    def test_estimate_ratio_on_a_fresh_signature_falls_back_safely(self) -> None:
        rows = [("2026-08-01T00:00:00+08:00", 1.0, 70.0, ("five_hour", "seven_day")),
               ("2026-08-01T01:00:00+08:00", 10.0, 71.0, ("five_hour", "seven_day"))]
        pool = W.filter_by_signature(rows, ("session", "weekly_all"))
        self.assertEqual(pool, [])
        ratio, note = W.estimate_ratio(pool)
        self.assertIsNone(ratio)
        self.assertIn("無可用區段", note)
        self.assertIsNone(W.amortize((("five_hour", 40.0),), (100.0,), (300.0,), ratio, note))

    def test_the_amortization_floor_survives_arbitrary_ratio_sourced_from_a_filtered_pool(
            self) -> None:
        """🔴 SA 條件④，最關鍵的不變式：`shown_pct >= raw_pct` 不因換算比的來源改變而破。"""
        sig = ("five_hour", "seven_day")
        rows = [("2026-08-01T00:00:00+08:00", 1.0, 70.0, sig),
               ("2026-08-01T01:00:00+08:00", 10.0, 71.0, sig),
               ("2026-08-01T02:00:00+08:00", 20.0, 72.0, sig),
               ("2026-08-01T03:00:00+08:00", 30.0, 73.0, sig)]
        for signature in (sig, ("session",)):   # 同指紋（有樣本）／陌生指紋（無樣本）
            with self.subTest(signature=signature):
                pool = W.filter_by_signature(rows, signature)
                ratio, note = W.estimate_ratio(pool)
                shown = W.band_inputs((("five_hour", 40.0), ("seven_day", 75.0)),
                                     (100.0, 9000.0), (300.0, 10080.0), ratio, 95.0, note)[0]
                self.assertGreaterEqual(shown[0], 40.0, f"ratio={ratio} 讓攤提放寬了")

    def test_cross_signature_isolation_end_to_end(self) -> None:
        sig_x, sig_y, sig_z = (("five_hour", "session"), ("five_hour", "weekly_all"),
                               ("seven_day", "session"))
        rows = [("2026-08-01T00:00:00+08:00", 1.0, 61.0, sig_x),
               ("2026-08-01T01:00:00+08:00", 2.0, 62.0, sig_x),
               ("2026-08-02T00:00:00+08:00", 5.0, 65.0, sig_y),
               ("2026-08-02T01:00:00+08:00", 6.0, 66.0, sig_y),
               ("2026-08-03T00:00:00+08:00", 10.0, 70.0, sig_z),
               ("2026-08-03T01:00:00+08:00", 11.0, 71.0, sig_z)]
        for target in (sig_x, sig_y, sig_z):
            with self.subTest(target=target):
                filtered = W.filter_by_signature(rows, target)
                self.assertEqual(len(filtered), 2)
                others = [r for r in rows if r[3] != target]
                self.assertTrue(all((r[0], r[1], r[2]) not in filtered for r in others),
                                f"{target} 的過濾結果混進了別的指紋")


class TestR86ThePaceContractWriterMatchesTheEngineReader(unittest.TestCase):
    """引擎不准 import 根層（`no-harness-import`）⇒ 檔名與 schema 兩個字面必然有兩個家。"""

    def test_both_literals_are_identical_on_the_two_sides(self) -> None:
        engine = _REPO / "AutoClaude" / "autoclaude"
        self.assertEqual(QC.contract_literal_problems(
            PC, (engine / "infra" / "adapters" / "file_quota_meter.py").read_text(
                encoding="utf-8"),
            (engine / "core" / "ports" / "quota_meter.py").read_text(encoding="utf-8")), [])

    def test_the_payload_never_writes_a_null_cap_and_carries_provenance(self) -> None:
        """`cap=None`（不設限）必須映射成整數；`measured_at` 是**量測**時刻不是現在。"""
        st = state(("session", 0, 30))
        free = PC.payload(Q.decide(st, NOW, P), st, P.max_fanout, P.halt_pct)
        self.assertEqual((free["cap"], free["schema"]), (P.max_fanout, PC.CONTRACT_SCHEMA))
        self.assertEqual(free["measured_at"], NOW.isoformat())
        halted = PC.payload(Q.decide(state(("session", 96, 20)), NOW, P), st,
                            P.max_fanout, P.halt_pct)
        self.assertEqual((halted["cap"], halted["band"]), (0, Q.BAND_HALT))
        for key in ("headroom_pct", "headroom_pct_per_hour", "binding_kind", "source"):
            self.assertIn(key, free)


class TestDef200116HeadroomExcludesFallbackAxes(unittest.TestCase):
    """DEF-200-116：`headroom_pct` 必須讀 gate 面的 binding 軸，與 `band`/`cap` 同一取樣面。

    立案形態：`decision.per_axis` 含保險軸（`Q.FALLBACK_KINDS`），舊實作取
    `max(全部軸 pct)` ⇒ 同一份 payload 對引擎同時說「還可派 N 個」與「餘裕 0.0」。
    斷言**值域**而非 docstring 字面——值域鎖比字面鎖強（字面鎖只證明兩邊抄了同一句話）。
    """

    def test_a_fallback_axis_at_100_pct_does_not_zero_the_headroom(self) -> None:
        """gate 軸 72% ＋ 保險軸 100%、halt=95 ⇒ 餘裕必須是 23.0（修復前實跑＝0.0）。"""
        st = state(("session", 72, 30), ("spend", 100, None))
        decision = Q.decide(st, NOW, P)
        assert decision.binding is not None
        self.assertEqual(decision.binding.kind, "session",
                         "保險軸不得成為 binding（`_in_cap_gate` 排除它）——前提壞了")
        contract = PC.payload(decision, st, P.max_fanout, P.halt_pct)
        self.assertEqual(contract["headroom_pct"], 23.0)

    def test_unmeasured_still_yields_a_null_headroom(self) -> None:
        """邊界：量不到（binding=None）⇒ None 不變，不得折成 0.0。"""
        st = state(reason="quota_unavailable", source="degraded")
        contract = PC.payload(Q.decide(st, NOW, P), st, P.max_fanout, P.halt_pct)
        self.assertIsNone(contract["headroom_pct"])

    def test_a_binding_axis_at_the_halt_line_keeps_the_nonnegative_floor(self) -> None:
        """邊界：binding 100% ⇒ `max(0,…)`＝0.0，非負契約保持。"""
        st = state(("session", 100, 30))
        contract = PC.payload(Q.decide(st, NOW, P), st, P.max_fanout, P.halt_pct)
        self.assertEqual(contract["headroom_pct"], 0.0)


class TestDef200213QuotaReconcileSelfTest(unittest.TestCase):
    """DEF-200-213④ 的薄調用：紅綠本體住 `quota_reconcile.py --self-test`（零 env 依賴、
    零機器本地路徑——R100 §D-14 否決 scratchpad 版測試的理由①③反例落在該檔）。"""

    def test_quota_reconcile_self_test_is_green(self) -> None:
        proc = subprocess.run(
            [sys.executable, str(_REPO / "tools" / "lib" / "quota_reconcile.py"),
             "--self-test"],
            capture_output=True, text=True, encoding="utf-8", errors="replace",
            timeout=120)
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertIn("RED  PASS", proc.stdout, "紅側標記缺席＝自證失去鑑別力那半")
        self.assertIn("GREEN  PASS", proc.stdout, "綠側標記缺席＝自證失去對照組那半")


class TestR87TheMeterMayNotDropAThrottlingAxis(unittest.TestCase):
    """R87 事故鎖：**取數層不得把「已撞頂但自報 `enabled:false`」的軸丟掉**（判讀層
    只保證給定的軸不被放寬，不保證軸不消失）。立案史料原文＝R89 收尾證據檔
    〈護欄層史料搬遷（R89 收尾批）〉節（路徑見檔頭）。
    """

    #: 事故當回合 http 200 回應的**真實**節錄（關鍵欄位逐字保留，時間欄改為相對本檔 NOW）。
    INCIDENT = {
        "limits": [{"kind": "session", "percent": 1, "resets_at": at(30),
                    "group": "session", "is_active": True}],
        "five_hour": {"utilization": 1.0, "resets_at": at(30),
                      "limit_dollars": None, "used_dollars": None},
        "extra_usage": {"is_enabled": False, "monthly_limit": 500,
                        "used_credits": 610.0, "utilization": 100.0,
                        "disabled_reason": "org_level_disabled_until",
                        "spend_limit_reached": True, "credits_ever_enabled": True},
        "spend": {"used": {"amount_minor": 610}, "limit": {"amount_minor": 500},
                  "percent": 100, "severity": "critical", "enabled": False,
                  "disabled_reason": "org_level_disabled_until",
                  "can_purchase_credits": False},
    }

    @staticmethod
    def _state_from(readings) -> Q.QuotaState:
        return Q.QuotaState(
            axes=tuple(Q.Axis(kind=r["kind"], pct=r["pct"], resets_at=r["resets_at"])
                       for r in readings),
            measured_at=NOW.isoformat(), source="endpoint", reason="ok")

    def test_the_throttling_axes_survive_the_meter(self) -> None:
        """`spend`／`extra_usage` 必須出現在取數層的輸出裡——這是被繞過的那一格。"""
        kinds = {r["kind"] for r in M.bucket_readings(self.INCIDENT)}
        self.assertIn("spend", kinds)
        self.assertIn("extra_usage", kinds)

    def test_the_incident_payload_still_carries_both_axes_end_to_end(self) -> None:
        """端到端：逐軸讀數原封不動，只有 cap 聚合不吃它們。判準刻意不守「結論必須是
        halt」（正確與 R87 錯誤實作四欄逐字相同＝假鎖）。史料＝R89 證據檔。"""
        d = Q.decide(self._state_from(M.bucket_readings(self.INCIDENT)), NOW, P)
        seen = {r.axis.kind: r for r in d.per_axis}
        for kind in ("spend", "extra_usage"):
            self.assertIn(kind, seen, f"{kind} 從 per_axis 消失＝R87 原樣復發")
            self.assertEqual(seen[kind].axis.pct, 100.0, "水位被改寫")
            self.assertEqual(seen[kind].band, Q.BAND_HALT, "逐軸帶別被放寬")
            self.assertEqual(seen[kind].cap, 0, "逐軸 cap 被放寬")
            self.assertIn(f"kind={kind} 100%", Q.describe(d), "人看的那一面少一軸")
        # 🔴 R89 收尾：舊斷言 `assertEqual(d.cap, 1)`＝那道地板的契約，地板已拆（三條理由
        # ＝`quota_policy.decide()` 的墓碑段）。改守它拆掉才回來的**不變式**：cap 由 binding
        # 解釋，否則取 binding `resets_at` 的人機訊息會講另一條軸的 reset＝假話。
        self.assertEqual(d.cap, seen[d.binding.kind].cap, "cap 不再由 binding 解釋")
        self.assertNotIn(d.binding.kind, Q.FALLBACK_KINDS, "binding 落在保險軸")

    def test_the_lock_discriminates(self) -> None:
        """合成注入自證：**重演** R87 那個錯誤實作，必須被抓到。判準指向 R87 真正的
        差異＝**軸在不在**（舊版「重演組必須不再 halt」已恆真＝假鎖）。"""
        dropped = [r for r in M.bucket_readings(self.INCIDENT)
                   if r["kind"] not in ("spend", "extra_usage")]
        self.assertTrue(dropped, "重演組不得為空，否則本自證無鑑別力")
        d_broken = Q.decide(self._state_from(dropped), NOW, P)
        kinds = {r.axis.kind for r in d_broken.per_axis}
        self.assertNotIn("spend", kinds, "重演組沒把軸拿掉＝這個自證沒有在重演 R87")
        self.assertNotIn("extra_usage", kinds)
        # 🔴 R89 收尾：舊斷言 `assertNotEqual(d_broken.cap, 1)` 隨地板作廢；反向判準改指
        # 第二個出口（`per_axis` 與 `describe()` 各自會失明，R87 是兩條同時失明）。
        self.assertNotIn("kind=spend ", Q.describe(d_broken), "掉軸之後人看的那一面仍印得出它")

    def test_disabled_is_not_a_reason_to_drop_an_axis(self) -> None:
        """`enabled:false` 本身**不得**成為排除依據：同一份 payload 只把布林翻成 True，
        兩者收到的軸集合必須逐字相同（那是這次事故裡唯一被動過的那一行）。"""
        enabled = {k: (dict(v, **({"enabled": True} if "enabled" in v else {}),
                          **({"is_enabled": True} if "is_enabled" in v else {}))
                       if isinstance(v, dict) else v)
                   for k, v in self.INCIDENT.items()}
        self.assertEqual(
            {r["kind"] for r in M.bucket_readings(self.INCIDENT)},
            {r["kind"] for r in M.bucket_readings(enabled)})


class TestR87AccountPostureIsKnownBeforeDispatch(unittest.TestCase):
    """R87：**派工前**要先知道 Account Type 與有沒有可用 credits（掌舵者裁決）。

    立案逐字與事故機制史料＝R89 收尾證據檔（路徑見檔頭）。
    結論：**credits 是「還有沒有救」的布林，不是節流軸**。"""

    INCIDENT = TestR87TheMeterMayNotDropAThrottlingAxis.INCIDENT

    def test_the_exhausted_and_disabled_pool_gives_no_fallback(self) -> None:
        """事故當下的真實 payload：兩池皆 `used>limit` 且 `enabled:false`。"""
        p = M.account_posture(self.INCIDENT)
        self.assertTrue(p["credits_present"])
        self.assertFalse(p["credits_enabled"])
        self.assertTrue(p["credits_exhausted"])
        self.assertFalse(p["fallback_available"])

    def test_an_account_without_credits_defaults_to_no_fallback(self) -> None:
        """掌舵者：「（通常沒有）」⇒ 沒有 credits 欄的帳號＝訂閱窗即硬牆。"""
        bare = {k: v for k, v in self.INCIDENT.items()
                if k not in M.CREDIT_POOL_KEYS}
        p = M.account_posture(bare)
        self.assertFalse(p["credits_present"])
        self.assertFalse(p["fallback_available"])

    def test_a_healthy_pool_does_give_fallback(self) -> None:
        """**鑑別力**：池若真的可用，必須回 `True`，否則本判準恆假＝假鎖。"""
        healthy = dict(self.INCIDENT)
        healthy["extra_usage"] = dict(self.INCIDENT["extra_usage"],
                                      is_enabled=True, used_credits=10.0)
        healthy["spend"] = dict(self.INCIDENT["spend"], enabled=True,
                                used={"amount_minor": 10})
        self.assertTrue(M.account_posture(healthy)["fallback_available"])

    def test_unreadable_payload_is_not_read_as_healthy(self) -> None:
        """「量不到 ≠ 量到零」：讀不出來一律**無 fallback**，不得樂觀。"""
        for bad in (None, [], "x", {}, {"spend": "not-a-dict"}):
            self.assertFalse(M.account_posture(bad)["fallback_available"], bad)

    def test_the_fingerprint_is_the_axis_set_not_a_plan_name(self) -> None:
        """指紋＝軸組合（payload 沒有方案名），不是拿去查一組寫死的參數。"""
        p = M.account_posture(self.INCIDENT)
        self.assertIn("spend", p["plan_fingerprint"])
        self.assertIn("session", p["plan_fingerprint"])
        self.assertEqual(p["plan_fingerprint"], tuple(sorted(p["plan_fingerprint"])))


class TestR93AccountKeyIsDerivedFromExistingResponseHeaders(unittest.TestCase):
    """R93／DEF-200-114（Architect REJECT 承接）：帳號身分訊號＝
    `sha256(org-id:workspace-id)[:12]`，取自 `fetch_usage()` 已在發的回應標頭；純函式
    測試（零網路）。立案史料與真實對照組＝`docs/06_quality/
    Quota_R90_CrossAccount_Experiment.md` §2.5。
    """

    ORG_A, WS_A = "8b63e143-0d4a-4c6a-a0fc-53229d07b7f5", "wrkspc_01RVxG93ofY2Rq2SQyNhqHm5"
    ORG_B, WS_B = "c7716c3e-4510-4d6e-9473-6c639f6c77d6", "wrkspc_01AaQ7rxzXCosJbx4LkJXQnn"

    def _headers(self, org: str, ws: str) -> dict:
        return {M.ORG_HEADER: org, M.WORKSPACE_HEADER: ws}

    def test_both_headers_present_yields_a_deterministic_short_hash(self) -> None:
        """R90 §2.5 一手實測值：兩個真實帳號的標頭 → 兩個相異、穩定的 12-hex 摘要。"""
        key = M.account_key_of(self._headers(self.ORG_B, self.WS_B))
        self.assertEqual(key, "34cd3507237f", "與 R90 §2.5 的一手實測值不符")
        self.assertEqual(key, M.account_key_of(self._headers(self.ORG_B, self.WS_B)),
                         "同輸入兩次呼叫必須逐字相同")

    def test_two_real_accounts_from_r90_give_different_keys(self) -> None:
        """這正是要解的盲區：同方案換帳號時，兩個帳號的 key 必須不同。"""
        self.assertNotEqual(M.account_key_of(self._headers(self.ORG_A, self.WS_A)),
                            M.account_key_of(self._headers(self.ORG_B, self.WS_B)))

    def test_either_header_missing_or_blank_is_unmeasurable(self) -> None:
        """量不到 ≠ 量到零：缺席／空字串／非字串一律回 `None`，不得猜。"""
        for headers in ({}, {M.ORG_HEADER: self.ORG_A}, {M.WORKSPACE_HEADER: self.WS_A},
                        {M.ORG_HEADER: "", M.WORKSPACE_HEADER: self.WS_A},
                        {M.ORG_HEADER: "  ", M.WORKSPACE_HEADER: self.WS_A},
                        {M.ORG_HEADER: 123, M.WORKSPACE_HEADER: self.WS_A}, None, []):
            with self.subTest(headers=headers):
                self.assertIsNone(M.account_key_of(headers))

    def test_the_headers_are_not_credentials_and_never_appear_in_the_key(self) -> None:
        """R90 §2.5／§3.2：標頭不是憑證。雜湊後的輸出不得逐字含任一原始標頭值。"""
        key = M.account_key_of(self._headers(self.ORG_B, self.WS_B))
        self.assertNotIn(self.ORG_B, key)
        self.assertNotIn(self.WS_B, key)


class TestR89TheFallbackSetMayNotSwallowASubscriptionAxis(unittest.TestCase):
    """🔴 R89／Architect 複審②：`FALLBACK_KINDS` 是新開的繞過面，本鎖是它唯一的觀測者。
    立案實測與 R89 收尾的判準翻面（黑名單 → 白名單）史料＝R89 收尾證據檔。"""

    #: 🔴 R89 收尾／QA 複審 N1：判準由「黑名單四個訂閱軸」翻成**白名單以外一律紅**（舊黑
    #: 名單只罩 7 個活體軸中的 4 個，注入 `weekly_scoped` 紅 0 支＝對它完全失明）。前三個
    #: 成員的出處＝PRD `:78`；`spend` PRD 未列，是端點頂層鍵，由 payload 實測補入。
    ALLOWED_FALLBACK = frozenset({"extra_usage", "overage", "spend",
                                  "seven_day_overage_included"})
    #: 舊黑名單，只留給下一支注入自證當對照組（不再是任何生效判準）。
    OLD_BLACKLIST = frozenset({"session", "five_hour", "seven_day", "weekly_all"})

    def test_no_subscription_axis_is_ever_a_fallback_axis(self) -> None:
        """四條一起：白名單以外一律不得是保險軸／兩家是**包含**不是相等／PRD 明列的
        overage 類必須在／訂閱軸撞線仍然 halt。"""
        self.assertEqual(Q.FALLBACK_KINDS - self.ALLOWED_FALLBACK, set(),
                         "保險集吞了一個沒有出處的 kind＝主節流可能被整條關掉")
        # 🔴 SA 複審 B-3：由 `==` 改為**子集**——兩者命名空間不同（頂層美元池 vs bucket
        # kind），今天恰好同值卻被焊死 ⇒「補齊保險軸」這件事本身會轉紅（本輪實測到）。
        self.assertLessEqual(frozenset(M.CREDIT_POOL_KEYS), Q.FALLBACK_KINDS,
                             "美元計價池不是保險軸 ⇒ 它會進 cap 聚合＝憲法裁決被繞過")
        # PRD `:78` 的 overage 類：取數層原樣帶出 kind ⇒ 漏列＝本輪剛治好的病原樣復發。
        self.assertLessEqual({"overage", "seven_day_overage_included"}, Q.FALLBACK_KINDS)
        # 排除「這道放寬只准作用在保險軸上」：訂閱軸自己撞線必須仍然 cap=0。
        self.assertEqual(
            Q.decide(state(("five_hour", 96, 30), ("spend", 0, None)), NOW, P).cap, 0,
            "訂閱軸撞停止水位卻沒 halt ⇒ 這道改動放寬到了不該放寬的地方")

    def test_red_the_old_blacklist_was_blind_to_the_axes_it_did_not_name(self) -> None:
        """🔴 合成注入：`weekly_scoped` 被吞——舊黑名單全綠，新白名單必紅。"""
        injected = Q.FALLBACK_KINDS | {"weekly_scoped"}
        self.assertEqual(injected & self.OLD_BLACKLIST, frozenset(), "舊判準對它全綠")
        self.assertNotEqual(injected - self.ALLOWED_FALLBACK, set(), "新判準必須紅")


class TestR89UnknownKindsAreLoudButNeverReclassified(unittest.TestCase):
    """🔴 R89 收尾／SA 複審 B-3 末項：未知 kind（live 實測 `nimbus_quill`）的**預設分類**
    ＝維持訂閱軸／保守側，但必須出聲。兩個方向缺一即假鎖：①`note` 與 `reason` 兩個出口都
    要看得到；②`KNOWN_KINDS` 的成員資格對 `band`／`cap`／`rec` 必須**零影響**，否則它就
    變成檔頭紀律「禁止寫死桶名清單」真正要禁的那種東西（過期即靜默答錯）。
    史料＝R89 收尾證據檔（路徑見檔頭）。"""

    KNOWN_PAIR = (("session", 10, 60), ("seven_day", 88, 30))

    def test_an_unknown_kind_says_so_in_both_outlets(self) -> None:
        d = Q.decide(state(("session", 10, 60), ("nimbus_quill", 0, None)), NOW, P)
        seen = {r.axis.kind: r for r in d.per_axis}
        self.assertIn(Q.NOTE_UNKNOWN, seen["nimbus_quill"].note, "note 出口沒說")
        self.assertIn(Q.NOTE_UNKNOWN, d.reason, "reason 出口沒說")
        self.assertNotIn(Q.NOTE_UNKNOWN, seen["session"].note, "已知軸被誤標")

    def test_membership_changes_nothing_but_the_note(self) -> None:
        """②：同一組讀數換一個「已知」的軸名，三個決策欄必須逐字相同。"""
        unknown = Q.decide(state(("session", 10, 60), ("nimbus_quill", 88, 30)), NOW, P)
        known = Q.decide(state(*self.KNOWN_PAIR), NOW, P)
        self.assertEqual(
            (unknown.cap, unknown.recommended_fanout, unknown.band),
            (known.cap, known.recommended_fanout, known.band),
            "未知 kind 的成員資格改變了決策 ⇒ 它已經在分類，而過期的名單會靜默答錯")

    def test_red_a_stale_vocabulary_only_adds_noise(self) -> None:
        """🔴 合成注入（fail-safe 方向）：把一個**已知**軸從詞彙表拿掉 ⇒ 只多一句話、
        三個決策欄一格不動＝「名單過期只會多說、不會答錯」那句宣稱的證明。"""
        before = Q.decide(state(*self.KNOWN_PAIR), NOW, P)
        with mock.patch.object(Q, "KNOWN_KINDS", Q.KNOWN_KINDS - {"seven_day"}):
            after = Q.decide(state(*self.KNOWN_PAIR), NOW, P)
        self.assertEqual((before.cap, before.recommended_fanout, before.band),
                         (after.cap, after.recommended_fanout, after.band))
        self.assertNotIn(Q.NOTE_UNKNOWN, before.reason)
        self.assertIn(Q.NOTE_UNKNOWN, after.reason, "詞彙表少一項卻沒多說＝觀測者失效")


# ═══════════════════════════════════════════════════════════════════════════
# R95 配速致動器三合一：攤提窗尾修正／模型降級建議／PACE_INDEX 與可調配速上限
# 立案史料與設計辯護＝docs/06_quality/CrossPlatform_R95_Pace_Actuator_Evidence.md
# ═══════════════════════════════════════════════════════════════════════════
class TestR95AmortizationSpeaksButDoesNotTightenBelowConverge(unittest.TestCase):
    """掌舵者 2026-08-16 裁決：長窗自軸未達 converge 錨點 ⇒ 攤提**出聲不收緊**
    （窗尾額度 use-it-or-lose-it、weekly 同一消耗池 ⇒ 空等純浪費牆鐘）。
    立案實案數字全文＝Pace 證據檔 §2。
    """

    HELM = (("five_hour", 25.0, 33.0), ("seven_day", 46.0, 4000.0))
    ARGS = ((("five_hour", 25.0), ("seven_day", 46.0)), (33.0, 4000.0), (300.0, 10080.0))

    def test_the_helm_case_is_no_longer_pressed_by_amortization(self) -> None:
        """生產路徑（`decide` 帶 ratio）：長窗 free band ⇒ 短窗不再被推導水位壓制。"""
        d = Q.decide(state(*self.HELM), NOW, P, 1.0, "r95")
        self.assertIsNone(d.cap, f"長窗 free band 仍被攤提壓制：{Q.describe(d)}")
        self.assertIsNotNone(d.amort, "出聲那一半不見了（amort 必須照算照回）")
        self.assertNotIn(W.NOTE_AMORT, d.reason, "水位沒被調高就不該掛 amortized 註記")

    def test_red_the_unconditional_form_still_tightens_the_same_input(self) -> None:
        """合成注入自證：不帶 converge 錨點（＝R94 版行為）同一組輸入**必被**壓制。"""
        old = W.band_inputs(*self.ARGS, 1.0, 95.0)[0]
        new = W.band_inputs(*self.ARGS, 1.0, 95.0, converge_pct=70.0)[0]
        self.assertGreater(old[0], 25.0, "對照組失去鑑別力：R94 版本來就會壓制這一格")
        self.assertEqual(new[0], 25.0, "出聲不收緊：餵 pct_band 的水位必須是原值")
        self.assertIsNotNone(W.band_inputs(*self.ARGS, 1.0, 95.0, converge_pct=70.0)[1])

    def test_at_or_above_the_converge_anchor_nothing_relaxes(self) -> None:
        """方向鎖：長窗自軸 ≥ converge（含錨點本身＝fail-safe 側）⇒ 逐格等於 R94 版。"""
        for long_pct in (70.0, 75.0, 99.0):
            pcts = (("five_hour", 40.0), ("seven_day", long_pct))
            with self.subTest(long_pct=long_pct):
                self.assertEqual(
                    W.band_inputs(pcts, (100.0, 9000.0), (300.0, 10080.0), 1.0, 95.0,
                                  converge_pct=70.0)[0],
                    W.band_inputs(pcts, (100.0, 9000.0), (300.0, 10080.0), 1.0, 95.0)[0])

    def test_the_feed_never_drops_below_the_raw_pct_for_any_anchor(self) -> None:
        """不變式 `shown >= raw`（SA 條件④）對任何 converge 值仍成立，含 `None`。"""
        for converge in (None, 0.0, 50.0, 70.0, 100.0):
            shown = W.band_inputs((("five_hour", 40.0), ("seven_day", 46.0)),
                                  (100.0, 9000.0), (300.0, 10080.0), 7.0, 95.0,
                                  converge_pct=converge)[0]
            with self.subTest(converge=converge):
                self.assertGreaterEqual(shown[0], 40.0)
                self.assertEqual(shown[1], 46.0, "攤提不得動長窗那一軸的水位")

    def test_explain_says_out_loud_that_it_did_not_tighten(self) -> None:
        cool = W.amortize(*self.ARGS, 1.0, "n=1")
        hot = W.amortize((("five_hour", 40.0), ("seven_day", 75.0)),
                         (100.0, 9000.0), (300.0, 10080.0), 1.0, "n=1")
        self.assertIn("出聲不收緊", W.explain(cool, converge_pct=70.0))
        self.assertIn("攤提", W.explain(cool, converge_pct=70.0), "免除不得吃掉整行說明")
        self.assertNotIn("出聲不收緊", W.explain(cool), "錨點不明＝維持 R94 字面")
        self.assertNotIn("出聲不收緊", W.explain(hot, converge_pct=70.0))


class TestR95ModelHintOnlyInTighteningBands(unittest.TestCase):
    """PRD §4.2.3 第 7 步／致動器表：模型降級**建議**。方向鎖兩條：
    ① hint 只在收緊帶出現（converge 帶起；模型分軌 kind 為 notice 帶起＝PRD
    `MODEL_DOWNGRADE_PERCENT=50` 出廠值逐格對齊）；② cap 完全不受 hint 影響
    （建構順序保證：`decide()` 先算完 cap／rec 才產生 hint）。"""

    def test_no_hint_below_the_tightening_bands(self) -> None:
        for kind, pct in (("session", 0), ("session", 55), ("session", 69),
                          ("weekly_scoped", 0), ("weekly_scoped", 49)):
            with self.subTest(kind=kind, pct=pct):
                self.assertEqual(
                    Q.decide(state((kind, pct, 8640)), NOW, P).model_hint, "")

    def test_a_model_scoped_axis_hints_from_the_notice_band(self) -> None:
        """模型分軌（weekly_scoped）在 notice 帶（≥50）就建議＝PRD 第 7 步的水位。"""
        d = Q.decide(state(("weekly_scoped", 55, 8640)), NOW, P)
        self.assertIn("weekly_scoped", d.model_hint)
        self.assertEqual(Q.decide(state(("session", 55, 8640)), NOW, P).model_hint,
                         "", "非模型分軌的 notice 帶不該觸發（那是 converge 的事）")

    def test_any_tight_axis_hints_from_the_converge_band(self) -> None:
        for pct in (70, 85, 96):
            with self.subTest(pct=pct):
                self.assertIn("session",
                              Q.decide(state(("session", pct, 8640)), NOW, P).model_hint)

    def test_the_hint_never_moves_a_single_decision_bit(self) -> None:
        """S4-10 的釘值（cap 2／rec 1）在 hint 出現時逐格不變。"""
        d = Q.decide(state(("session", 75, 8640)), NOW, P)
        self.assertEqual((d.cap, d.recommended_fanout), (2, 1))
        self.assertTrue(d.model_hint)

    def test_a_healthy_subscription_is_not_hinted_by_the_fallback_pool(self) -> None:
        """R89 同判：保險軸不進 cap 聚合，也不由它觸發降級建議。"""
        d = Q.decide(state(("spend", 88, None), ("session", 20, 30)), NOW, P)
        self.assertEqual(d.model_hint, "")

    def test_unmeasured_never_hints(self) -> None:
        st = Q.QuotaState(axes=(), measured_at=NOW.isoformat(), source="cache",
                          reason="stale-cache")
        self.assertEqual(Q.decide(st, NOW, P).model_hint, "")

    def test_the_screen_line_appears_only_with_a_hint(self) -> None:
        import quota_messages as QM  # noqa: PLC0415 — 與本檔既有的延後 import 同形態
        tight = Q.decide(state(("weekly_scoped", 75, 8640)), NOW, P)
        free = Q.decide(state(("weekly_scoped", 20, 8640)), NOW, P)
        self.assertIn("sonnet/haiku", QM.model_hint_line(tight))
        self.assertIn("weekly_scoped", QM.model_hint_line(tight))
        self.assertEqual(QM.model_hint_line(free), "", "free 帶印降級建議＝一句假話")


class TestR95PaceIndexAndTunableCeiling(unittest.TestCase):
    """PRD §4.2.8：`pace_index` 比值形式（供人讀與校準）與 `lead_pp` 差值形式（供決策）
    並存；`AUTOSDD_QUOTA_PACE_CEILING` 預設 1.0＝逐位元維持現行「任何超前即減速」。"""

    def test_the_ratio_form_matches_the_prd_formula(self) -> None:
        self.assertAlmostEqual(W.pace_index(74.0, 8064.0, 10080.0), 3.7)
        self.assertAlmostEqual(W.pace_index(74.0, 1008.0, 10080.0), 74.0 / 90.0)
        for bad in ((74.0, None, 10080.0), (74.0, -5.0, 10080.0), (74.0, 100.0, None)):
            with self.subTest(bad=bad):
                self.assertIsNone(W.pace_index(*bad))

    def test_the_denominator_floor_prevents_blowup_at_window_start(self) -> None:
        self.assertEqual(W.pace_index(5.0, 300.0, 300.0), 5.0)

    def test_the_default_ceiling_keeps_the_shipped_burn_step_verbatim(self) -> None:
        """預設 1.0 ⇒ 超前判定逐位元等於既有 `lead > 0`（含省與中性兩側）。"""
        for pct in (0.0, 5.0, 40.0, 74.0, 96.0):
            for minutes in (33.0, 100.0, 1008.0, 8064.0, 10080.0):
                lead = W.lead_pp(pct, minutes, 10080.0)
                want = (1 if lead > 0 else
                        (-1 if lead <= -W.anchor_margin_pp(10080.0) else 0))
                with self.subTest(pct=pct, minutes=minutes):
                    self.assertEqual(W.burn_step(pct, minutes, 10080.0)[0], want)

    def test_a_raised_ceiling_releases_the_brake_but_never_grants_speed(self) -> None:
        """方向鎖：調高上限只把「超前⇒強制 far」放回中性，絕不越過絕對門檻版。"""
        eased = dataclasses.replace(P, pace_ceiling=1e9)
        _looser, unlicensed = QC.unlicensed_acceleration(eased, Q, W, NOW)
        self.assertEqual(unlicensed, [], "調高配速上限造出了無節省證據的放寬")
        self.assertEqual(W.burn_step(74.0, 100.0, 300.0, 1e9), (0, ""))
        self.assertEqual(W.burn_step(74.0, 100.0, 300.0), (1, W.NOTE_AHEAD))

    def test_the_ceiling_reaches_the_production_path(self) -> None:
        """five_hour 74%@100min（pace_index≈1.11）：預設判超前（far、cap 2）；
        上限調高後回中性（mid、cap 4）——仍逐格等於 R85 絕對門檻版的 cap 4。"""
        tight = QC.new_axis(P, Q, NOW, "five_hour", 74.0, 100.0)
        eased = QC.new_axis(dataclasses.replace(P, pace_ceiling=1e9), Q, NOW,
                            "five_hour", 74.0, 100.0)
        self.assertEqual((tight.horizon, tight.cap), (Q.AXIS_FAR, 2))
        self.assertEqual((eased.horizon, eased.cap), (Q.AXIS_MID, 4))
        self.assertEqual(QC.r85_axis(P, Q, 74.0, 100.0)[1], 4, "中性不得越過對照組")

    def test_the_ceiling_is_declared_bounded_and_reaches_the_policy(self) -> None:
        policy, problems = Q.load_policy({"AUTOSDD_QUOTA_PACE_CEILING": "1.5"})
        self.assertEqual(problems, [])
        self.assertEqual(policy.pace_ceiling, 1.5)
        bad, problems = Q.load_policy({"AUTOSDD_QUOTA_PACE_CEILING": "0.5"})
        self.assertTrue(problems, "低於 1 的上限被靜默接受（會反轉節儉判定）")
        self.assertEqual(bad.pace_ceiling, 1.0, "壞值必須採用預設")
        self.assertIn("AUTOSDD_QUOTA_PACE_CEILING", Q.render_env_example())

    def test_explain_carries_the_pace_index_with_its_own_axis_semantics(self) -> None:
        """DEF-200-201：index 與本窗餘裕不同軸，同行同印必須自帶語意（不可讀成互抵）。"""
        text = W.explain(W.amortize((("five_hour", 16.0), ("seven_day", 75.0)),
                                    (2520.0, 4320.0), (300.0, 10080.0), 7.0, "n"))
        self.assertIn("pace_index=", text)
        self.assertIn("不同軸", text, "index 片段沒說出自己的分母軸 ⇒ 相反符號同印再現")


# ═══════════════════════════════════════════════════════════════════════════
# R95 修4（PRD R-4.5.6-5／A3；ADR §2.9）：halt 武裝分支不得只看 binding 單軸；方向鎖＝
# 只准更早喚醒、絕不把可等的 reset 判成 escalate。事故立案全文＝Pace 證據檔 §7-R95-修4。
# ═══════════════════════════════════════════════════════════════════════════
class TestR95HaltArmsOffTheEarliestResettableAxis(unittest.TestCase):
    def test_the_incident_shape_now_arms_instead_of_escalating(self) -> None:
        """A3 前半＝事故重演（紅面：修前 binding 單軸判 escalate，本測試必紅）。
        binding 軸無 reset 的訂閱側重現：halt 帶兩軸 cap 同為 0（優先權判例只管平手時
        的 cap），`-remaining=-INF` 的那一軸依 `_binding_key` 勝出。"""
        d = Q.decide(state(("session", 96, None), ("five_hour", 96, 188)), NOW, P)
        self.assertIsNone(d.binding.resets_at,
                          "前提破了：binding 必須是無期程那一軸才有鑑別力")
        self.assertEqual(QM.halt_resets_at(d), at(188), "沒取到 ≥halt 中最早可 reset 軸")
        self.assertEqual(QM.reset_branch(QM.halt_resets_at(d), NOW), QM.QUOTA_BRANCH_ARM)
        # 事故原形自證：對照組（binding 單軸）確實是 escalate——修的正是這一格。
        self.assertEqual(QM.reset_branch(QM.binding_resets_at(d), NOW),
                         QM.QUOTA_BRANCH_ESCALATE)

    def test_the_literal_incident_binding_shape_is_also_covered(self) -> None:
        """事故閂鎖逐字 `halt@extra_usage@None`＝binding 落在保險軸（R89 起保險軸不進
        gate，這只在全軸皆保險的 `or readings` fail-safe 路上成立）——這一格也要 arm：
        錯付的代價是一次探測，漏喚醒的代價是空轉八小時。"""
        d = Q.decide(state(("extra_usage", 100, None),
                           ("seven_day_overage_included", 96, 188)), NOW, P)
        self.assertEqual(d.binding.kind, "extra_usage", "前提：重現事故閂鎖的 binding")
        self.assertEqual(QM.reset_branch(QM.halt_resets_at(d), NOW), QM.QUOTA_BRANCH_ARM)

    def test_no_resettable_axis_anywhere_still_escalates(self) -> None:
        """A3 後半：全軸皆無 reset ⇒ 仍 escalate（提額是唯一的路，排程等於白等）。"""
        d = Q.decide(state(("extra_usage", 100, None), ("spend", 96, None)), NOW, P)
        self.assertIsNone(QM.halt_resets_at(d))
        self.assertEqual(QM.reset_branch(QM.halt_resets_at(d), NOW),
                         QM.QUOTA_BRANCH_ESCALATE)

    def test_the_choice_is_directionally_locked(self) -> None:
        """方向鎖三格：①只會更早不會更晚（候選含 binding 自己 ⇒ min 不可能更晚）；
        ②未到 halt 的軸不得進候選（醒在它的 reset 上是白醒——那一刻 halt 軸仍滿）；
        ③遠 reset 走 notify 而非 arm（R59 同形防護）、也絕非 escalate。"""
        self.assertEqual(QM.halt_resets_at(
            Q.decide(state(("session", 97, 300), ("five_hour", 96, 120)), NOW, P)), at(120))
        self.assertEqual(QM.halt_resets_at(
            Q.decide(state(("session", 96, 200), ("five_hour", 55, 10)), NOW, P)), at(200))
        far = Q.decide(state(("extra_usage", 100, None),
                             ("weekly_all", 96, 6 * 24 * 60)), NOW, P)
        self.assertEqual(QM.reset_branch(QM.halt_resets_at(far), NOW),
                         QM.QUOTA_BRANCH_NOTIFY)

    def test_the_halt_actions_and_message_follow_the_choice(self) -> None:
        """接線＋訊息面：事故形狀下 waker 真的被按下去（修前 branch=escalate ⇒ waker
        一次都不會被叫），且已武裝那一句印**被選中的** reset 而非 binding 的 None。

        DEF-200-281／RC-1：`quota_halt_actions()` 有落盤副作用（`write_halt_marker()`
        寫 `endurance_env.trace_dir()`），且 `payload` 沒帶 `transcript_path` 時會走
        `resolve_halt_transcript()` 的 env-derived 分支，吃 `CLAUDE_CODE_SESSION_ID`／
        `CLAUDE_PROJECT_DIR`。本測試此前未隔離這三者：在任何真實 Claude Code session
        裡跑 pytest 都會用本檔頂端「刻意固定、不隨掛鐘漂移」的 `NOW`（一個月前的時刻）
        把 halt 標記寫進**真實**session 的 `~/.autosdd/traces/halt_<真實 sid>.json`
        ——本場鑑識實測三份真實現場標記逐位元組相同，根因正是本測試（見
        `tools/tests/test_wake_chain_halt_r278.py::HaltMarkerSelfCheckTest` 的
        `test_frozen_now_a_month_stale_is_rejected_and_not_written` 逐位元組重現）。
        隔離手法同既有先例 `tools/tests/test_context_budget_guard.py::_isolate_trace_dir`
        （DEF-200-239 同型止血）。"""
        tmp = Path(tempfile.mkdtemp(prefix="def281_r95_halt_"))
        self.addCleanup(lambda: shutil.rmtree(tmp, ignore_errors=True))
        with mock.patch.dict(os.environ, {EE.TRACE_DIR_ENV: str(tmp)}, clear=False):
            os.environ.pop("CLAUDE_CODE_SESSION_ID", None)  # patch.dict 出區塊會整份還原
            d = Q.decide(state(("session", 96, None), ("five_hour", 96, 188)), NOW, P)
            woken: list[str] = []
            act = QG.quota_halt_actions(
                {"transcript_path": ""}, d, NOW, plan_writer=lambda t: "",
                waker=lambda t, p: woken.append(p) or {"armed": True})
        self.assertEqual((act["branch"], act["armed"], len(woken)),
                         (QM.QUOTA_BRANCH_ARM, True, 1))
        self.assertIn(str(at(188)), QM.quota_halt_message(d, act),
                      "halt 訊息還在印 binding 軸的期程（None）")
        self.assertFalse(list(tmp.glob("halt_*.json")),
                         "本測試的 NOW 凍結在一個月前 ⇒ F-1 自檢必須拒寫，"
                         "任何落盤都是 DEF-200-281 復發")


# ═══════════════════════════════════════════════════════════════════════════
# R98／掌舵者判定嚴重錯誤：`MODEL_SCOPED_KINDS` 的軸（`weekly_scoped` 等）此前**沒有**
# 被排除在 `gate`（cap 聚合）之外，於是一個本次派工完全沒碰過的模型的水位會被當成硬牆。
# 立案數字逐字取自本輪主控實測：UI「Fable 61%」與 `weekly_scoped=61.0` 逐格吻合
# （`scope.model.display_name="Fable"`），而本 session 全程只用
# `claude-opus-5[1m]`／`claude-sonnet-5`，Fable 一次都沒用過。
# ═══════════════════════════════════════════════════════════════════════════
class TestR98ModelScopedAxisDoesNotBindWithoutDispatch(unittest.TestCase):
    """不變式：`MODEL_SCOPED_KINDS` 的軸在其模型未被派工時，不得成為 `decision.binding`，
    也不得壓低 `cap`（見掌舵者任務書〈修法要求〉第 1、4 條）。"""

    @staticmethod
    def _r98_state(**scope_kw) -> Q.QuotaState:
        """本輪真實 7 軸讀數（`measured_at 2026-08-21T23:30:36+08:00`）。session／
        five_hour 剩 270 分鐘（≈4.5h，對齊 UI「Resets in 4 hr 31 min」）；weekly_all／
        weekly_scoped／seven_day 剩 2700 分鐘（≈45h，對齊 UI「Resets Sun 1:59 AM」）；
        nimbus_quill／spend 無 reset 可解析（實測 `resets_at=null`）。"""
        axes = (
            Q.Axis("session", 11.0, at(270)),
            Q.Axis("weekly_all", 42.0, at(2700)),
            Q.Axis("weekly_scoped", 61.0, at(2700), **scope_kw),
            Q.Axis("five_hour", 11.0, at(270)),
            Q.Axis("seven_day", 42.0, at(2700)),
            Q.Axis("nimbus_quill", 0.0, None),
            Q.Axis("spend", 0.0, None),
        )
        return Q.QuotaState(axes, NOW.isoformat(), "endpoint", "ok")

    def test_a_model_scoped_axis_never_binds_when_its_model_was_not_dispatched(self) -> None:
        """`active_model` 缺席（既有呼叫端現況）：61% 的 Fable 軸不得綁住 42% 的訂閱軸。"""
        d = Q.decide(self._r98_state(scope_model="Fable"), NOW, P)
        self.assertNotEqual(d.binding.kind, "weekly_scoped", "被一個沒派工用到的模型節流")
        self.assertIn(d.binding.kind, ("weekly_all", "seven_day"))
        self.assertEqual(d.band, Q.BAND_FREE)
        self.assertIsNone(d.cap, "42% 未過 notice 門檻，cap 不該被 61% 的旁支模型壓低")
        self.assertGreaterEqual(d.recommended_fanout, 4, "整輪扇出被腰斬正是本缺陷的可觀後果")
        # 排除軸中立：被排除的 weekly_scoped（61%／halt 帶 97%）與「完全沒有該軸」，決策逐欄相同。
        base = self._r98_state(scope_model="Fable")
        bare = dataclasses.replace(
            base, axes=tuple(a for a in base.axes if a.kind != "weekly_scoped"))
        want = Q.decide(bare, NOW, P)
        for pct in (61.0, 97.0):   # 97＝halt 帶：若誤入 gate，rec 會被壓到 0
            hot = dataclasses.replace(base, axes=tuple(
                dataclasses.replace(a, pct=pct) if a.kind == "weekly_scoped" else a
                for a in base.axes))
            got = Q.decide(hot, NOW, P)
            with self.subTest(excluded_pct=pct):
                self.assertEqual((got.cap, got.recommended_fanout, got.band),
                                 (want.cap, want.recommended_fanout, want.band), "排除軸改了決策")

    def test_a_mismatched_active_model_is_excluded_the_same_way(self) -> None:
        """`active_model` 給了、但與伺服器回報的模型不同（本 session 真實模型）：
        結果必須逐格同「不知道」那一支——**不確定命中就是不確定**，不是半確定。"""
        d = Q.decide(self._r98_state(scope_model="Fable"), NOW, P,
                     active_model="claude-opus-5[1m]")
        self.assertNotEqual(d.binding.kind, "weekly_scoped")
        self.assertIsNone(d.cap)

    def test_a_matching_active_model_lets_the_axis_back_into_the_gate(self) -> None:
        """精準版不是假裝存在的旋鈕：命中時 weekly_scoped 真的能夠 binding（大小寫不敏感）。
        這裡它確實是全場最緊（notice／cap=8），命中後就該由它決定 cap——證明排除的是
        「不確定」，不是「這個 kind 本身」。"""
        d = Q.decide(self._r98_state(scope_model="Fable"), NOW, P, active_model="fable")
        self.assertEqual(d.binding.kind, "weekly_scoped")
        self.assertEqual(d.cap, 8)

    def test_the_axis_never_silently_disappears(self) -> None:
        """🔴 絕對不可以讓它靜默消失（任務書逐字）：即使被排除在 gate 外，`per_axis`
        與人看的 `describe()` 仍必須帶著它的水位、它是哪個模型、以及被排除這件事。"""
        d = Q.decide(self._r98_state(scope_model="Fable"), NOW, P)
        seen = {r.axis.kind: r for r in d.per_axis}
        self.assertIn("weekly_scoped", seen, "軸從 per_axis 消失＝R87 同型的靜默失明")
        self.assertEqual(seen["weekly_scoped"].axis.pct, 61.0, "水位被改寫")
        self.assertIn(Q.NOTE_MODEL_EXCLUDED, seen["weekly_scoped"].note)
        text = Q.describe(d)
        self.assertIn("kind=weekly_scoped 61%", text, "人看的那一面少一軸")
        self.assertIn("model=Fable", text, "看不出是哪一個模型，等於白排除")
        self.assertIn(Q.NOTE_MODEL_EXCLUDED, text)

    def test_an_axis_without_a_known_scope_model_stays_excluded(self) -> None:
        """分軌軸（`weekly_scoped`）缺 `scope_model`＝來源不明：仍必須保守排除，不得因為「反正
        是 None」就放行（`None == None` 不是「命中」）。DEF-200-441 對 kind 自帶家族字的頂層桶
        另有導出，見 `TestModelScopedBindingSurvivesNamingDrift`。"""
        d = Q.decide(self._r98_state(), NOW, P, active_model="claude-sonnet-5")
        self.assertNotEqual(d.binding.kind, "weekly_scoped")

    def test_red_the_old_unconditional_gate_would_have_bound_the_unused_model(self) -> None:
        """合成注入自證（R98 的 `test_the_lock_discriminates` 同型）：**重演**修前的
        `gate` 判準（只排 `FALLBACK_KINDS`，`MODEL_SCOPED_KINDS` 一律放行），必須被
        本測試抓到——這是本輪修好的那個判準真的有鑑別力的證據，不是空鎖。"""
        readings = Q.axes_of(self._r98_state(scope_model="Fable"), NOW, P)
        old_gate = [r for r in readings if r.axis.kind not in Q.FALLBACK_KINDS] or readings
        old_binding = min(old_gate, key=Q._binding_key)  # noqa: SLF001 — 刻意重演舊私有邏輯
        self.assertEqual(old_binding.axis.kind, "weekly_scoped",
                         "重演組沒有重現 R98＝這個自證沒有在重演事故")
        self.assertEqual(old_binding.cap, 8, "重演組必須看得到腰斬——這正是本輪修的病")
        new_d = Q.decide(self._r98_state(scope_model="Fable"), NOW, P)
        self.assertNotEqual(new_d.binding.kind, "weekly_scoped", "新判準必須不再重演")

    def test_binding_follows_the_current_account_not_a_stale_determination(self) -> None:
        """掌舵者訴求〈帳號動態切換〉：同一份 `decide()`、不同帳號指紋（不同 `account_key`
        ／不同軸組合）餵進去，binding 必須**跟著這次的資料變**，不得沿用另一次呼叫的
        判定——`decide()` 是純函式，沒有模組層狀態可以讓判定「黏住」不放。"""
        team_state = dataclasses.replace(
            self._r98_state(scope_model="Fable"), account_key="team-aaaa1111")
        pro_axes = (Q.Axis("session", 20.0, at(120)),
                   Q.Axis("weekly_all", 80.0, at(4000)))
        pro_state = Q.QuotaState(pro_axes, NOW.isoformat(), "endpoint", "ok",
                                 account_key="pro-bbbb2222")
        d_team = Q.decide(team_state, NOW, P)
        d_pro = Q.decide(pro_state, NOW, P)
        self.assertNotEqual(d_team.binding.kind, "weekly_scoped")
        self.assertEqual(d_pro.binding.kind, "weekly_all")
        self.assertEqual(d_pro.band, Q.BAND_CONVERGE, "80% 應落在 pro 帳號自己的緊帶")
        self.assertNotEqual((d_team.binding.kind, d_team.band),
                            (d_pro.binding.kind, d_pro.band),
                            "兩個帳號的判定必須各自成立，證明沒有跨呼叫的殘留狀態")


class TestModelScopedBindingSurvivesNamingDrift(unittest.TestCase):
    """DEF-200-441：模型分軌軸與視窗模型的綁定不得因命名一漂移就靜默失明。舊判準是
    `scope_model` 與 `active_model` 的**全等**比對：伺服器改顯示名（「Opus 5.5」）或改發頂層
    `seven_day_opus`／`seven_day_sonnet`（`scope_model` 缺席）時該軸永遠被排除＝零煞車，表徵與
    「帳號沒在用這個模型」完全相同（與 R87 同型）。線上那兩個頂層桶仍是 null：前置鎖，非現況缺
    陷。🔴 放寬成「包含」的代價是誤命中，方向鎖（別家／空字串／來源不明不得命中）與正例同重。"""

    @staticmethod
    def _decide(model, kind="weekly_scoped", scope_model=None) -> Q.Decision:
        """該分軌軸 92%@3557（weekly 窗），其餘軸都很空；命中它的視窗 cap 會被它壓到 1。"""
        st = Q.QuotaState((
            Q.Axis("session", 5.0, at(257)), Q.Axis("five_hour", 5.0, at(257)),
            Q.Axis("weekly_all", 40.0, at(3557)), Q.Axis("seven_day", 40.0, at(3557)),
            Q.Axis(kind, 92.0, at(3557), scope_model=scope_model)),
            NOW.isoformat(), "endpoint", "ok")
        return Q.decide(st, NOW, P, active_model=model)

    def test_a_display_name_with_a_version_suffix_still_binds(self) -> None:
        for shown in ("Opus", "OPUS", "Opus 5.5", "Claude Opus 5.5"):
            with self.subTest(scope_model=shown):
                d = self._decide("opus", scope_model=shown)
                self.assertEqual((d.cap, d.band, d.binding.kind),
                                 (1, Q.BAND_PREPARE, "weekly_scoped"),
                                 "顯示名一帶版號分軌軸就失明了（全等比對）")

    def test_a_top_level_family_bucket_binds_its_own_family(self) -> None:
        for family in ("opus", "sonnet"):
            with self.subTest(family=family):
                d = self._decide(family, kind=f"seven_day_{family}")
                self.assertEqual((d.cap, d.binding.kind), (1, f"seven_day_{family}"),
                                 "頂層家族桶（scope_model 缺席）結構上永不啟用")

    def test_other_families_and_unknown_sources_never_match(self) -> None:
        unbound = (("fable", "seven_day_opus", None), ("sonnet", "seven_day_opus", None),
                   ("opus", "seven_day_sonnet", None), ("opus", "weekly_scoped", "Sonnet 5.5"),
                   ("opus", "weekly_scoped", None),  # 分軌軸但來源不明：量不到不猜
                   ("", "weekly_scoped", "Opus 5.5"), ("  ", "weekly_scoped", "Opus 5.5"))
        for model, kind, shown in unbound:
            with self.subTest(model=model, kind=kind, scope_model=shown):
                d = self._decide(model, kind=kind, scope_model=shown)
                self.assertIsNone(d.cap, "誤命中：別家／空字串／來源不明的軸不得進 cap 聚合")
                self.assertNotEqual(d.binding.kind, kind)


# ═══════════════════════════════════════════════════════════════════════════
# `explain()` 必須具名真的被用到的那一軸、且原語 `amortize()` 的納入方向為保守側（別家模型
# 軸的排除在呼叫端，見 `TestPaceAmortizationUsesTheGateRuler`）；立案沿革已搬至
# CrossPlatform_R127_Guard_Prose_Migration.md〈TestAmortizationNamesTheAxisItActuallyUsed〉。
# ═══════════════════════════════════════════════════════════════════════════
class TestAmortizationNamesTheAxisItActuallyUsed(unittest.TestCase):
    """輸入＝2026-08-22T11:46:51 `--pace` 實測軸集合（session/five_hour 37%＠212 分鐘；
    weekly_all 52%、weekly_scoped 61%(Fable)、seven_day 52%＠852 分鐘）。"""

    PCTS = (("session", 37.0), ("five_hour", 37.0), ("weekly_all", 52.0),
            ("weekly_scoped", 61.0), ("seven_day", 52.0))
    MINS = (212.0, 212.0, 852.0, 852.0, 852.0)
    WINS = (300.0, 300.0, 10080.0, 10080.0, 10080.0)
    #: 去掉 Fable 軸的對照組（＝「把排除搬進攤提」會得到的那一組）。
    WITHOUT = (PCTS[0], PCTS[1], PCTS[2], PCTS[4])
    W_MINS, W_WINS = MINS[:4], WINS[:4]
    RATIO = 4.5

    def _amort(self, scoped: float = 61.0):
        return W.amortize(tuple((k, scoped if k == "weekly_scoped" else p)
                                for k, p in self.PCTS),
                          self.MINS, self.WINS, self.RATIO, "n=4")

    def _base(self):
        return W.amortize(self.WITHOUT, self.W_MINS, self.W_WINS, self.RATIO, "n=4")

    def test_the_named_axis_is_the_one_whose_pct_set_remaining(self) -> None:
        """① 具名 ↔ 取值同一軸。舊實作取 `total[0][0]`（同窗長第一軸）當名字，而
        `remaining` 取 `max(pct)` ⇒ argmax 不是第一軸時那句話就是假的。這不是排版問題：
        主控就是照著這句話去找 61 的來源，而它指錯了軸。"""
        a = self._amort()
        self.assertEqual(a.remaining_pp, 39.0, "取值面漂移了，本鎖的前提不成立")
        self.assertEqual(a.total_kind, "weekly_scoped",
                         "39pp 來自 weekly_scoped(61%)，卻具名成另一軸＝一句假話")
        self.assertIn(f"kind={a.total_kind} 剩 {a.remaining_pp:.0f}pp", W.explain(a, 70.0))

    def test_ties_keep_the_pre_existing_wording_byte_for_byte(self) -> None:
        """同窗長諸軸等值（`weekly_all == seven_day` 的常態）⇒ 字面逐字不變：修的是
        「說錯軸」，不是換一套命名法。短窗那一對（session/five_hour 同值）同理——
        `rate_kind` 一併證明本修法沒有順手改掉平手時的既有字面。"""
        a = W.amortize((("session", 37.0), ("five_hour", 37.0),
                        ("weekly_all", 55.0), ("seven_day", 55.0)),
                       self.W_MINS, self.W_WINS, self.RATIO, "n=4")
        self.assertEqual((a.total_kind, a.rate_kind), ("weekly_all", "session"))
        self.assertEqual((self._amort().rate_kind, self._amort().used_pp),
                         ("session", 37.0), "短窗平手仍須維持既有字面與取值")

    def test_including_the_model_scoped_axis_can_only_tighten(self) -> None:
        """② 方向鎖：**原語** `amortize()` 納入 model-scoped 軸的差異方向恆為「只會更緊」⇒ 原語
        結構上不可能替任何人核准超支。DEF-200-438 之後別家模型的軸由**呼叫端**（`decide()`／
        `axes_of()`）在 active_model 已知時遮掉（理由見 `quota_pace.amortize` 上方判詞，決策面
        的鎖是 `TestPaceAmortizationUsesTheGateRuler`）；把排除搬進原語仍禁止（對所有呼叫端無條
        件放寬）。🔴 嚴格不等式是鑑別力所在：只用 `<=` 時搬排除會讓兩組相等而全部假綠。"""
        base = self._base()
        for scoped in (0.0, 30.0, 52.0, 61.0, 71.0, 99.0):
            with self.subTest(scoped=scoped):
                a = self._amort(scoped)
                self.assertLessEqual(a.allowance_pp, base.allowance_pp,
                                     "納入被排除的軸讓本窗配額變大＝放寬，方向反了")
                self.assertLessEqual(int(W.amort_relaxed(a, 70.0)),
                                     int(W.amort_relaxed(base, 70.0)))
                if scoped > 52.0:
                    self.assertLess(a.allowance_pp, base.allowance_pp,
                                    "排除規則被搬進攤提了：差異整個消失＝煞車被拿掉")
                    self.assertLess(a.headroom_pp, base.headroom_pp)
        self.assertFalse(W.amort_relaxed(self._amort(71.0), 70.0),
                         "越過 converge 仍不收緊＝納入是死碼")

    def test_the_relaxation_today_is_not_caused_by_the_excluded_axis(self) -> None:
        """主控假設「Fable 軸正在替我核准超支」的**證偽**：把 Fable 軸整個抽掉，
        `amort_relaxed` 仍為 True（52 < converge 70）⇒ 今天的免除由真的在消耗的
        weekly_all／seven_day 決定，與被排除的那一軸無關。"""
        self.assertTrue(W.amort_relaxed(self._amort(), 70.0))
        self.assertTrue(W.amort_relaxed(self._base(), 70.0),
                        "抽掉它就翻轉的話本結論才會不成立")


class TestPaceAmortizationUsesTheGateRuler(unittest.TestCase):
    """DEF-200-438：`--pace` 的攤提與 cap 聚合用同一把尺——別家的 model-scoped 軸不進攤提。
    史料搬至 CrossPlatform_R190_FixRound_Evidence.md〈九-F〉§72。"""

    RATIO = 3.69

    @staticmethod
    def _state() -> Q.QuotaState:
        """主控親測形態：短窗兩軸 3%@257 分鐘；週軸 75%@3557；Fable 分軌 97%@3557。"""
        return Q.QuotaState((
            Q.Axis("session", 3.0, at(257)), Q.Axis("five_hour", 3.0, at(257)),
            Q.Axis("weekly_all", 75.0, at(3557)), Q.Axis("seven_day", 75.0, at(3557)),
            Q.Axis("weekly_scoped", 97.0, at(3557), scope_model="Fable")),
            NOW.isoformat(), "endpoint", "ok")

    def _pace(self, model) -> Q.Decision:
        return Q.decide(self._state(), NOW, P, self.RATIO, "n=21", active_model=model)

    @staticmethod
    def _reading(d: Q.Decision, kind: str) -> Q.AxisReading:
        return next(r for r in d.per_axis if r.axis.kind == kind)

    def test_a_foreign_model_scoped_axis_no_longer_tightens_the_pace_decision(self) -> None:
        for model in ("opus", "sonnet"):
            with self.subTest(model=model):
                d = self._pace(model)
                self.assertEqual((d.cap, d.band, d.binding.kind),
                                 (2, Q.BAND_CONVERGE, "seven_day"),
                                 "Fable 97% 經攤提把 five_hour 3% 抬成緊帶（舊行為 cap=1）")
                self.assertIn(d.amort.total_kind, ("weekly_all", "seven_day"))
                self.assertEqual(self._reading(d, "five_hour").band, Q.BAND_FREE)
                scoped = self._reading(d, "weekly_scoped")  # 被排除的軸照樣完整顯示、不被抬水位
                self.assertEqual((scoped.axis.pct, scoped.band), (97.0, Q.BAND_HALT))

    def test_pace_and_gate_agree_for_the_same_cache_and_model(self) -> None:
        gate = Q.decide(self._state(), NOW, P, active_model="opus")
        pace = self._pace("opus")
        self.assertEqual((pace.cap, pace.band, pace.binding.kind),
                         (gate.cap, gate.band, gate.binding.kind),
                         "同快取同模型 `--pace` 與守衛仍是兩把尺（主控親測 cap=1 vs 2）")

    def test_the_owning_model_is_not_relaxed(self) -> None:
        """對照組：擁有該軸的模型不得被放寬——防止有人用「全排除」蒙混。"""
        d = self._pace("fable")
        self.assertEqual((d.cap, d.band, d.binding.kind), (0, Q.BAND_HALT, "weekly_scoped"))
        self.assertEqual(d.amort.total_kind, "weekly_scoped", "擁有者視窗的攤提排掉了自己的軸")

    def test_an_unknown_model_keeps_the_axis_in_the_amortization(self) -> None:
        """方向鎖（保守側）：不知道是誰就不猜著排除，結果與排除規則存在前逐字相同。"""
        for model in (None, "", "  "):
            with self.subTest(model=model):
                d = self._pace(model)
                self.assertEqual((d.cap, d.band, d.binding.kind),
                                 (1, Q.BAND_PREPARE, "five_hour"))
                self.assertEqual(d.amort.total_kind, "weekly_scoped")

    def test_without_a_ratio_the_decision_is_unchanged(self) -> None:
        """gate 形（不帶換算比）逐字不變：排除只作用在攤提，而攤提沒有換算比就不存在。"""
        for model, want in (("opus", (2, Q.BAND_CONVERGE, "seven_day")),
                            (None, (2, Q.BAND_CONVERGE, "seven_day")),
                            ("fable", (0, Q.BAND_HALT, "weekly_scoped"))):
            with self.subTest(model=model):
                d = Q.decide(self._state(), NOW, P, active_model=model)
                self.assertEqual((d.cap, d.band, d.binding.kind), want)
                self.assertIsNone(d.amort)


_HOOK_PATH = _REPO / ".claude" / "hooks" / "context_budget_guard.py"


def _hook():
    """根 hook（`model_family()` 的本家）。延後 import：同一行程裡其他測試檔也以這個名字載入它。"""
    if str(_HOOK_PATH.parent) not in sys.path:
        sys.path.insert(0, str(_HOOK_PATH.parent))
    import context_budget_guard  # noqa: PLC0415

    return context_budget_guard


def _hook_family_tuple() -> tuple[str, ...]:
    """hook `model_family()` 內 `for family in (...)` 那組字（AST 取值：hook 沒有把它做成常數）。"""
    tree = ast.parse(_HOOK_PATH.read_text(encoding="utf-8"))
    fn = next(n for n in ast.walk(tree)
              if isinstance(n, ast.FunctionDef) and n.name == "model_family")
    loop = next(n for n in ast.walk(fn)
                if isinstance(n, ast.For) and isinstance(n.iter, ast.Tuple))
    return tuple(c.value for c in loop.iter.elts)


class TestFamilyKeyAgreesWithTheHookModelFamily(unittest.TestCase):
    """DEF-200-437：「這個模型字串是哪一家」只有一種答案。

    hook 的 `model_family()`（子字串比對）是 `active_model` 的來源；遲滯檔／pace 兄弟檔／攤提遮
    罩用的 `family_key()` 此前另立精確比對，對 `claude-opus-5-5`、`opus[1m]`、`Opus 5.5` 答案不
    同：`--pace --model <原始 id>` 時擁有者自己的分軌軸被 `_amort_skip` 遮出攤提（放寬煞車）。
    判準本體不另造第二份：同語意＋家族元組逐字釘在 hook 那一組上。"""

    CORPUS = ("claude-opus-5-5", "claude-fable-5-1", "claude-sonnet-5-5",
              "claude-haiku-4-5-20251001", "opus", "Opus 5.5", "opus[1m]", "sonnet", "fable",
              "haiku", "inherit", "", None, "mythos", "  FABLE  ", "opus sonnet",
              "claude-SONNET-5", 7, ["opus"])

    def test_the_family_tuple_is_the_hooks_own(self) -> None:
        self.assertEqual(Q.MODEL_FAMILIES, _hook_family_tuple(),
                         "家族元組與 hook `model_family()` 那組字不同步（順序也算：先命中者勝）")

    def test_every_model_string_gets_the_same_answer_from_both(self) -> None:
        guard = _hook()
        answers = [guard.model_family(raw) for raw in self.CORPUS]
        self.assertGreaterEqual(len([a for a in answers if a]), 10, "語料大半認不出家族＝判準空轉")
        for raw, want in zip(self.CORPUS, answers):
            with self.subTest(raw=raw):
                self.assertEqual(Q.family_key(raw), want)

    def test_a_raw_model_id_is_read_like_its_family_word(self) -> None:
        """擁有者自己的分軌軸不得因為傳進來的是原始 id 就被遮：`--pace --model claude-fable-5`
        與 `--model fable` 必須是同一個答案（遮罩、cap、binding、攤提所用的軸逐項相同）。"""
        st = TestPaceAmortizationUsesTheGateRuler._state()
        for raw, family in (("claude-fable-5", "fable"), ("Fable 5.1", "fable"),
                            ("claude-opus-5-5", "opus"), ("claude-sonnet-5-5", "sonnet")):
            with self.subTest(raw=raw):
                self.assertEqual(Q._amort_skip(st, raw), Q._amort_skip(st, family))
                a = Q.decide(st, NOW, P, 3.69, "n=21", active_model=raw)
                b = Q.decide(st, NOW, P, 3.69, "n=21", active_model=family)
                self.assertEqual((a.cap, a.band, a.binding.kind, a.amort.total_kind),
                                 (b.cap, b.band, b.binding.kind, b.amort.total_kind))
        self.assertEqual(Q._amort_skip(st, "claude-fable-5"), (False,) * len(st.axes),
                         "Fable 視窗（原始 id）的 Fable 分軌軸被遮出攤提＝擁有者被放寬")
        self.assertEqual(Q.decide(st, NOW, P, active_model="claude-fable-5").binding.kind,
                         "weekly_scoped", "原始 id 沒讓擁有者自己的分軌軸進 cap 聚合")

    def test_an_unrecognised_model_string_keeps_every_axis_in_the_amortization(self) -> None:
        """認不出家族＝不知道是誰：與 `None` 同，一軸都不遮（納入只會更緊，不猜著放寬）。"""
        st = TestPaceAmortizationUsesTheGateRuler._state()
        for raw in ("mythos", "inherit", "../x", 7):
            with self.subTest(raw=raw):
                self.assertEqual(Q._amort_skip(st, raw), ())


class AvailabilityHysteresisTest(unittest.TestCase):
    """R102／PRD §4.2.4(a)＋R7：可得性軸遲滯狀態機與其持久化。  round-label-ok

    每一支斷言**行為／方向**（同 `SentinelDecisionTest` 的既有風格），不是單純比對一個
    今天恰好如此的數字：那種鎖存在但沒有鑑別力，是本檔檔頭已點名的最大缺陷桶。
    """

    NOW = datetime(2026, 8, 24, 12, 0, 0, tzinfo=UTC)

    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp(prefix="r102_availability_"))
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        # DEF-200-464：還原整份環境而非 pop（pop 會把模組圍籬釘的 TRACE_DIR 一併吃掉）
        env = mock.patch.dict(os.environ)
        env.start()
        self.addCleanup(env.stop)
        os.environ[EE.TRACE_DIR_ENV] = str(self.tmp / "traces")

    # ── (a) 進入 unmeasured：立即生效，不受遲滯／dwell 約束 ──────────────────────
    def test_entering_unmeasured_is_immediate_regardless_of_dwell(self) -> None:
        """剛進 `measured` 才 0 秒，下一次讀數就量不到 ⇒ 當場翻，不必等任何停留時間。"""
        prev = QA.AvailabilityState(QA.AVAILABILITY_MEASURED,
                                    self.NOW.isoformat(timespec="seconds"), 0)
        nxt = QA.advance(prev, usable=False, now=self.NOW + timedelta(seconds=1))
        self.assertEqual(nxt.availability, QA.AVAILABILITY_UNMEASURED,
                         "量不到卻沒有立即翻成 unmeasured——收緊方向被遲滯擋住了")

    def test_tightening_direction_never_needs_a_streak(self) -> None:
        """方向鎖：無論 `exit_streak`／`min_dwell_seconds` 設多大，收緊（進入 unmeasured）
        這一步的行為都不變——那兩個參數只管**離開**，不得反過來也擋住進入。"""
        prev = QA.AvailabilityState(QA.AVAILABILITY_MEASURED,
                                    self.NOW.isoformat(timespec="seconds"), 0)
        for streak, dwell in ((2, 0.0), (10, 999999.0)):
            with self.subTest(exit_streak=streak, min_dwell_seconds=dwell):
                nxt = QA.advance(prev, usable=False, now=self.NOW,
                                 exit_streak=streak, min_dwell_seconds=dwell)
                self.assertEqual(nxt.availability, QA.AVAILABILITY_UNMEASURED)

    # ── 離開需要連續達標「且」停留滿時間；任一條件缺席都不得放行 ──────────────────
    def test_leaving_requires_both_the_streak_and_the_dwell(self) -> None:
        """streak 達標但 dwell 沒到、dwell 到了但 streak 沒達標——兩者單獨都不足以放行。

        `exit_streak=3` 讓兩種「只滿足一半」的情境可以同時被建構：情境①的這一次呼叫把
        streak 由 0 推到 1（< 3，dwell 卻早已過了）；情境②先墊到 streak=2、這一次呼叫
        推到 3（達標），但 dwell 只過了 10 秒（< 360）。
        """
        entered = self.NOW
        # 情境①：streak 只到 1（< exit_streak=3），dwell 早就過了：不准離開。
        prev = QA.AvailabilityState(QA.AVAILABILITY_UNMEASURED,
                                    entered.isoformat(timespec="seconds"), 0)
        nxt = QA.advance(prev, usable=True, now=entered + timedelta(seconds=9999),
                         exit_streak=3, min_dwell_seconds=360.0)
        self.assertEqual(nxt.availability, QA.AVAILABILITY_UNMEASURED,
                         "streak 未達標卻放行——只有 dwell 满足是不夠的")
        self.assertEqual(nxt.streak, 1, "這一次成功没有被算進 streak")
        # 情境②：streak 這次推到 3（已達標），但 dwell 只過了 10 秒（< 360）：不准離開。
        prev2 = QA.AvailabilityState(QA.AVAILABILITY_UNMEASURED,
                                     entered.isoformat(timespec="seconds"), 2)
        nxt2 = QA.advance(prev2, usable=True, now=entered + timedelta(seconds=10),
                          exit_streak=3, min_dwell_seconds=360.0)
        self.assertEqual(nxt2.availability, QA.AVAILABILITY_UNMEASURED,
                         "dwell 未滿卻放行——只有 streak 满足是不夠的")

    def test_leaving_succeeds_only_once_both_conditions_hold(self) -> None:
        """控制組：兩個條件同時滿足時才真的離開——證明上一支鎖不是恆紅（沒有鑑別力）。"""
        entered = self.NOW
        prev = QA.AvailabilityState(QA.AVAILABILITY_UNMEASURED,
                                    entered.isoformat(timespec="seconds"), 1)
        nxt = QA.advance(prev, usable=True, now=entered + timedelta(seconds=400),
                         exit_streak=2, min_dwell_seconds=360.0)
        self.assertEqual(nxt.availability, QA.AVAILABILITY_MEASURED,
                         "streak 與 dwell 都滿足卻仍不放行")
        self.assertEqual(nxt.streak, 0, "離開後 streak 沒有歸零")

    # ── 單次量測失敗又立即恢復：不得被誤判成「已經離開」/「快離開了」 ──────────────
    def test_a_single_blip_recovery_does_not_leave_unmeasured(self) -> None:
        """`unmeasured` 期間單獨一次 `usable=True`（streak 只到 1）必須仍是 unmeasured
        ——不是「離開了」，也不會因為只差一次就悄悄放寬判準。"""
        entered = self.NOW
        prev = QA.AvailabilityState(QA.AVAILABILITY_UNMEASURED,
                                    entered.isoformat(timespec="seconds"), 0)
        nxt = QA.advance(prev, usable=True, now=entered + timedelta(seconds=400),
                         exit_streak=2, min_dwell_seconds=360.0)
        self.assertEqual(nxt.availability, QA.AVAILABILITY_UNMEASURED,
                         "單次成功就被判成已離開——streak 門檻形同虛設")

    def test_a_failure_between_successes_resets_the_streak(self) -> None:
        """連續對兩次中間夾一次失敗：streak 必須歸零，不能把失敗前後的成功接在一起算。"""
        entered = self.NOW
        after_one_success = QA.AvailabilityState(
            QA.AVAILABILITY_UNMEASURED, entered.isoformat(timespec="seconds"), 1)
        failed_again = QA.advance(after_one_success, usable=False,
                                  now=entered + timedelta(seconds=100))
        self.assertEqual(failed_again.streak, 0, "失敗沒有把 streak 歸零")
        self.assertEqual(failed_again.entered_at, after_one_success.entered_at,
                         "仍在同一段 unmeasured 內，entered_at 不該被这次失敗重算"
                         "（否則會偽造出更短的停留時間）")
        # 這次失敗之後立刻再成功一次：streak 從 1（不是從 2）開始，仍不足以離開。
        recovered_once = QA.advance(failed_again, usable=True,
                                    now=entered + timedelta(seconds=500))
        self.assertEqual(recovered_once.availability, QA.AVAILABILITY_UNMEASURED,
                         "夾在中間的失敗沒有真的重置 streak——被誤判成已經連續兩次")

    # ── 持久化：跨行程存活（寫入後重新讀取拿到同一組值） ─────────────────────────
    def test_persisted_state_survives_a_fresh_read(self) -> None:
        """`save_state()` 之後另一次 `load_state()`（模擬下一個行程）必須拿回同一組值。"""
        state = QA.AvailabilityState(QA.AVAILABILITY_UNMEASURED,
                                     self.NOW.isoformat(timespec="seconds"), 1)
        path = self.tmp / "state.json"
        self.assertTrue(QA.save_state(state, path), "原子寫入回報失敗")
        reloaded = QA.load_state(path, now=self.NOW)
        self.assertEqual(reloaded, state, "重新讀取拿到的不是剛寫入的那一組值")

    def test_persistence_is_a_single_atomic_replace_not_a_partial_patch(self) -> None:
        """R7 規範性形態：只留下最終檔，`.tmp` 暫存檔必須在 `save_state()` 回來時已清空
        （成功路徑靠 `os.replace` 本身清掉暫存名；此鎖確保沒有殘留的半成品檔）。"""
        path = self.tmp / "state2.json"
        state = QA.AvailabilityState(QA.AVAILABILITY_MEASURED,
                                     self.NOW.isoformat(timespec="seconds"), 0)
        QA.save_state(state, path)
        self.assertTrue(path.is_file())
        self.assertFalse(path.with_suffix(path.suffix + ".tmp").exists(),
                         "暫存檔沒有被 os.replace 清乾淨——不是真正的原子換名")

    def test_a_corrupt_persisted_file_degrades_to_the_safe_default_not_a_crash(self) -> None:
        """壞掉的舊檔（schema 不符／非 JSON）必須回安全起點，不得拋例外污染呼叫端。"""
        path = self.tmp / "corrupt.json"
        path.write_text("not json at all", encoding="utf-8")
        state = QA.load_state(path, now=self.NOW)
        self.assertEqual(state.availability, QA.AVAILABILITY_MEASURED)

    # ── R7：持久目錄退回系統暫存時，三件事都必須發生 ────────────────────────────
    def test_a_reverted_trace_dir_triggers_all_three_r7_behaviours(self) -> None:
        """(i) loud 一次、(ii) 自檢文字逐字含「遲滯已降級」＋實際路徑、
        (iii) 該次判定視同 unmeasured——三者必須**同時**成立，不是三選一。"""
        # 🔴 loud 的 TTL 閂鎖刻意落在系統暫存（見 `_trace_degraded_stamp` 的 WHY：那裡
        # 此刻才是真的寫得進去的地方），但這代表它是**跨測試行程共用的真實檔案**——
        # 不隔離會讓「這一輪剛跑過」的舊閂鎖讓下一次呼叫誤判成「TTL 內已經說過了」，
        # 於是本鎖對「有沒有真的 loud」失去鑑別力。注入到沙箱路徑以保持測試獨立。
        stamp = self.tmp / "degraded.stamp"
        with (mock.patch.object(EE.os, "access", return_value=False),
              mock.patch.object(QA, "_trace_degraded_stamp", return_value=stamp)):
            fallback = Path(tempfile.gettempdir())
            dir_path, degraded = EE.trace_dir_status()
            self.assertTrue(degraded, "測試前提本身不成立：trace_dir 沒有真的退化")
            self.assertEqual(dir_path, fallback)

            captured: list[str] = []
            with mock.patch.object(sys.stderr, "write", side_effect=captured.append):
                result = QA.evaluate(self.NOW, usable=True)  # usable=True 也要被壓成收緊側

        self.assertEqual(result.availability, QA.AVAILABILITY_UNMEASURED,
                         "(iii) 目錄退化時沒有視同 unmeasured——即使這次量測本身成功")
        joined = "".join(captured)
        self.assertIn(QA.DEGRADED_TRACE_PHRASE, joined,
                     "(ii) 自檢輸出沒有逐字含「遲滯已降級」")
        self.assertIn(str(fallback), joined, "(ii) 自檢輸出沒有附上退回後的實際路徑")
        self.assertTrue(captured, "(i) 沒有走既有通知通道 loud 一次（stderr 為空）")

    def test_a_trace_dir_mkdir_oserror_also_triggers_all_three_r7_behaviours(self) -> None:
        """R102 修復（四方審查 F9/F19/F14①）：H4b 逐字要求兩處退回**各要一格**——  round-label-ok
        `os.access` 為假只是三元運算那一支，`want.mkdir()` 拋 `OSError` 是完全不同的
        程式路徑（`endurance_env.trace_dir_status()` 的 try/except 分支），此前結構上
        零測試覆蓋。斷言內容與上一支鎖完全對稱，只換了退回的觸發點。"""
        stamp = self.tmp / "degraded-mkdir.stamp"
        with (mock.patch.object(EE.Path, "mkdir", side_effect=OSError("boom")),
              mock.patch.object(QA, "_trace_degraded_stamp", return_value=stamp)):
            fallback = Path(tempfile.gettempdir())
            dir_path, degraded = EE.trace_dir_status()
            self.assertTrue(degraded, "測試前提本身不成立：mkdir 沒有真的拋出 OSError")
            self.assertEqual(dir_path, fallback)

            captured: list[str] = []
            with mock.patch.object(sys.stderr, "write", side_effect=captured.append):
                result = QA.evaluate(self.NOW, usable=True)

        self.assertEqual(result.availability, QA.AVAILABILITY_UNMEASURED,
                         "(iii) mkdir OSError 時沒有視同 unmeasured")
        joined = "".join(captured)
        self.assertIn(QA.DEGRADED_TRACE_PHRASE, joined,
                     "(ii) mkdir OSError 分支的自檢輸出沒有逐字含「遲滯已降級」")
        self.assertIn(str(fallback), joined, "(ii) 自檢輸出沒有附上退回後的實際路徑")
        self.assertTrue(captured, "(i) mkdir OSError 分支沒有走既有通知通道 loud 一次")

    def test_a_healthy_trace_dir_does_not_get_the_degradation_notice(self) -> None:
        """控制組：目錄正常時不准印那句話——否則上一支鎖對「有沒有印」沒有鑑別力。"""
        captured: list[str] = []
        with mock.patch.object(sys.stderr, "write", side_effect=captured.append):
            result = QA.evaluate(self.NOW, usable=True)
        self.assertNotIn(QA.DEGRADED_TRACE_PHRASE, "".join(captured))
        self.assertEqual(result.availability, QA.AVAILABILITY_MEASURED)

    def test_evaluate_persists_across_calls_when_the_dir_is_healthy(self) -> None:
        """`evaluate()` 是接線用的正規入口：目錄正常時，狀態必須真的跨呼叫累積 streak
        （而不是每次都從 `_default_state` 重來）——這是持久化真的被接上的端到端證據。"""
        t0 = self.NOW
        first = QA.evaluate(t0, usable=False)  # 進入 unmeasured
        self.assertEqual(first.availability, QA.AVAILABILITY_UNMEASURED)
        second = QA.evaluate(t0 + timedelta(seconds=1), usable=True,
                             exit_streak=2, min_dwell_seconds=360.0)
        self.assertEqual(second.availability, QA.AVAILABILITY_UNMEASURED,
                         "只成功一次就跨行程離開了——persist 沒有真的把 streak 帶到下一次呼叫")
        third = QA.evaluate(t0 + timedelta(seconds=400), usable=True,
                            exit_streak=2, min_dwell_seconds=360.0)
        self.assertEqual(third.availability, QA.AVAILABILITY_MEASURED,
                         "第二次成功、且 dwell 已滿，仍然沒有真的離開")


class ConcurrencyStabilityTest(unittest.TestCase):
    """R102（第二棒）／PRD §4.2.4(b)(c)(d)：死區／變化率限制／最小停留時間  round-label-ok
    （`tools/lib/quota_stability.py`）。
    史料搬至 CrossPlatform_R190_FixRound_Evidence.md〈九-F〉§73。"""

    NOW = datetime(2026, 8, 24, 12, 0, 0, tzinfo=UTC)

    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp(prefix="r102_stability_"))
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        # DEF-200-464：還原整份環境而非 pop（pop 會把模組圍籬釘的 TRACE_DIR 一併吃掉）
        env = mock.patch.dict(os.environ)
        env.start()
        self.addCleanup(env.stop)
        os.environ[EE.TRACE_DIR_ENV] = str(self.tmp / "traces")

    def _state(self, cap: int, at: datetime | None = None) -> QS.StabilityState:
        return QS.StabilityState(cap, (at or self.NOW).isoformat(timespec="seconds"))

    # ── (b) 死區：|C_target − C_current| < 1（整數域 ⟺ 相等）⇒ 不變更 ────────────
    def test_dead_zone_leaves_the_state_object_untouched(self) -> None:
        prev = self._state(4)
        nxt = QS.stabilize(prev, 4, Q.BAND_NOTICE, self.NOW + timedelta(seconds=1))
        self.assertIs(nxt, prev, "目標與目前相同（死區）卻換了一個新物件／新時刻")

    # ── (c) 變化率限制：一般帶最多 ±1，安全帶／量不到可直接到位 ──────────────────
    def test_loosening_outside_the_dead_zone_advances_by_at_most_one_step(self) -> None:
        prev = self._state(2)
        nxt = QS.stabilize(prev, 8, Q.BAND_NOTICE, self.NOW + timedelta(seconds=400))
        self.assertEqual(nxt.cap, 3, "目標比目前高很多，但一次只准 +1")

    def test_tightening_outside_the_dead_zone_jumps_straight_to_the_target(self) -> None:
        """R102 修復（四方審查 F1/F15/F16/F23）：PRD §4.2.4(c) v2.1.8 逐字「收緊方向  round-label-ok
        不限速，允許直接到位」，沒有帶別限定詞——目標 2、目前 8，notice 帶也要直接到 2，
        不是被 ±1 變化率卡在 7。此前的實作誤把舊版（v2.0~v2.1.7）「僅升級到
        DRAINING／FREEZING 才允許直接歸零」的窄例外當成新條文，把這支鎖釘成了錯誤方向
        （同一筆修復把舊版對應的非安全帶收緊測試改寫成了本測試，方向由「卡 ±1」
        改成「一步到位」）。"""
        prev = self._state(8)
        nxt = QS.stabilize(prev, 2, Q.BAND_NOTICE, self.NOW)
        self.assertEqual(nxt.cap, 2, "notice 帶（非安全帶）的收緊沒有一步到位")

    def test_safety_band_tightening_jumps_straight_to_the_target_including_zero(self) -> None:
        """PRD (c)：升級到 DRAINING（prepare）／FREEZING（halt）不限速，可直接歸零
        ——這兩個帶別只是「收緊不限速」這條規則的其中兩個例子，不是唯一允許的帶別
        （見上面 `test_tightening_outside_the_dead_zone_jumps_straight_to_the_target`）。"""
        for band in (Q.BAND_PREPARE, Q.BAND_HALT):
            with self.subTest(band=band):
                prev = self._state(8)
                nxt = QS.stabilize(prev, 0, band, self.NOW)
                self.assertEqual(nxt.cap, 0, f"{band} 帶的收緊沒有一步到位")

    # ── (d) 最小停留時間：只卡「增加」方向 ───────────────────────────────────────
    def test_increase_is_refused_before_the_dwell_elapses(self) -> None:
        prev = self._state(2, at=self.NOW)
        nxt = QS.stabilize(prev, 4, Q.BAND_NOTICE, self.NOW + timedelta(seconds=100),
                           min_dwell_seconds=300.0)
        self.assertIs(nxt, prev, "停留時間還沒到卻放行了增加")

    def test_increase_is_allowed_once_the_dwell_has_elapsed(self) -> None:
        prev = self._state(2, at=self.NOW)
        nxt = QS.stabilize(prev, 4, Q.BAND_NOTICE, self.NOW + timedelta(seconds=301),
                           min_dwell_seconds=300.0)
        self.assertEqual(nxt.cap, 3, "停留時間已滿卻仍然沒有放行增加（一步 +1）")

    def test_decrease_is_never_gated_by_dwell(self) -> None:
        """方向鎖：dwell 剛剛才開始算（0 秒），減少仍必須立即生效——(d) 只管「增加」，
        且 R102 修復後收緊方向本身就是直接到位（非 ±1），預期值即目標本身（4）。 round-label-ok"""
        prev = self._state(8, at=self.NOW)
        nxt = QS.stabilize(prev, 4, Q.BAND_NOTICE, self.NOW + timedelta(seconds=1))
        self.assertEqual(nxt.cap, 4, "減少方向被 dwell 卡住了，PRD 逐字只卡『增加』")

    # ── availability=unmeasured 接線：放寬方向全部失效，收緊永遠立即生效 ──────────
    def test_unmeasured_blocks_any_increase_even_past_the_dwell(self) -> None:
        prev = self._state(2, at=self.NOW)
        nxt = QS.stabilize(prev, 8, Q.BAND_NOTICE, self.NOW + timedelta(seconds=99999),
                           min_dwell_seconds=300.0, unmeasured=True)
        self.assertIs(nxt, prev, "量不到時放寬方向必須整段失效，dwell 再久都不該放行")

    def test_the_age_limit_only_releases_a_reading_that_is_itself_unmeasurable(self) -> None:
        """DEF-200-466：年齡上限只放掉「這一刻的讀數也量不到」（band＝unmeasured）的舊前值；
        讀數已回來、僅可得性遲滯還沒離開時 band 是真實水位帶，前值再老也維持（即上一支鎖的
        情境）。否則一次成功的讀數就把前值一步放開，繞過 PRD (a) 的離開遲滯與 (c) 的每次至多
        +1。輸入刻意相同，只有 band 不同。"""
        prev = self._state(0, at=self.NOW)
        later = self.NOW + timedelta(seconds=QS.MAX_HELD_AGE_SECONDS + 1)
        for band, want in ((Q.BAND_UNMEASURED, 2), (Q.BAND_NOTICE, 0)):
            with self.subTest(band=band):
                nxt = QS.stabilize(prev, 2, band, later, unmeasured=True)
                self.assertEqual(nxt.cap, want, f"{band} 帶：年齡上限的放與留不對")

    def test_unmeasured_still_tightens_immediately_and_directly(self) -> None:
        """量不到時收緊方向「永遠立即生效」——即使帶別不是安全帶，也不受 (c) 的 ±1 限速。"""
        prev = self._state(8, at=self.NOW)
        nxt = QS.stabilize(prev, 1, Q.BAND_NOTICE, self.NOW, unmeasured=True)
        self.assertEqual(nxt.cap, 1, "量不到時的收緊仍被變化率限速卡住，PRD 逐字要求不限速")

    def test_tightening_direct_jump_does_not_depend_on_the_unmeasured_flag(self) -> None:
        """R102 修復（F1/F15/F16/F23）後的更新版控制組：拿掉 `unmeasured=True`，  round-label-ok
        同一組輸入仍必須直接到位——PRD §4.2.4(c) 的「收緊不限速」判準是 `target < current`
        本身（見 `test_tightening_outside_the_dead_zone_jumps_straight_to_the_target`），
        不是靠 `unmeasured` 這個旗標才生效；`unmeasured` 只管**放寬**方向（見
        `test_unmeasured_blocks_any_increase_even_past_the_dwell`）。此前這支測試斷言
        `nxt.cap == 7`（受限速），那是與上一支修復同一個根因的誤植，已一併修正。"""
        prev = self._state(8, at=self.NOW)
        nxt = QS.stabilize(prev, 1, Q.BAND_NOTICE, self.NOW, unmeasured=False)
        self.assertEqual(nxt.cap, 1, "measured 狀態下的收緊不該被限速卡住")

    # ── free 帶（`cap=None`）：直接放行、清空持久狀態 ────────────────────────────
    def test_free_band_bypasses_the_state_machine_entirely(self) -> None:
        self.assertIsNone(QS.evaluate(None, Q.BAND_FREE, self.NOW))

    def test_free_band_clears_any_prior_persisted_history(self) -> None:
        """回到 free 之後再進受限帶：必須從第一次收斂重新開始，不沿用舊歷史（見檔頭 WHY）。"""
        QS.evaluate(2, Q.BAND_PREPARE, self.NOW)  # 建立一段歷史（cap=2）
        self.assertIsNone(QS.evaluate(None, Q.BAND_FREE, self.NOW + timedelta(seconds=1)))
        # free 之後第一次回到受限帶：沒有歷史 ⇒ 直接採用這一次的目標（8），不是從 2 爬升。
        got = QS.evaluate(8, Q.BAND_NOTICE, self.NOW + timedelta(seconds=2))
        self.assertEqual(got, 8, "free 帶沒有把舊歷史清乾淨，下一次受限判定被舊值污染")

    # ── `evaluate()`：持久化真的跨呼叫累積（不是每次都從無歷史重來） ─────────────
    def test_evaluate_persists_the_stabilized_cap_across_calls(self) -> None:
        t0 = self.NOW
        first = QS.evaluate(2, Q.BAND_PREPARE, t0)
        self.assertEqual(first, 2)
        second = QS.evaluate(8, Q.BAND_NOTICE, t0 + timedelta(seconds=301),
                             min_dwell_seconds=300.0)
        self.assertEqual(second, 3, "第二次呼叫沒有讀到第一次留下的歷史，直接跳到目標值")

    def test_atomic_write_leaves_no_tmp_file_behind(self) -> None:
        QS.evaluate(4, Q.BAND_NOTICE, self.NOW)
        leftovers = list(QS.state_path().parent.glob("*.tmp"))
        self.assertEqual(leftovers, [], f"原子寫入留下了 tmp 殘影：{leftovers}")


class StabilityConstantsTest(unittest.TestCase):
    """R102（四方審查 F3）：`quota_stability.SAFETY_BANDS` 的檔頭註解逐字宣稱「與  round-label-ok
    `quota_gate.DRAINING_BANDS` 的同步由本檔的方向鎖測試直接比對兩者相等」——這支就是
    那個測試（此前該註解指向一支不存在的測試，屬於「文件宣稱與測試不符」的缺陷）。
    兩個常數未來各自漂移不會被抓到，除了這一支。
    """

    def test_safety_bands_matches_quota_gate_draining_bands(self) -> None:
        self.assertEqual(QS.SAFETY_BANDS, frozenset(QG.DRAINING_BANDS),
                         "SAFETY_BANDS 與 quota_gate.DRAINING_BANDS 已經漂移")

    def test_the_held_age_limit_is_the_reset_arm_horizon_and_outlives_one_dwell(self) -> None:
        """DEF-200-466：量不到時沿用持久 cap 的年齡上限與「6 小時內才算近」是同一把尺（單一出口，
        不另寫字面），且不得短於一次最小停留——否則停留都沒滿的 cap 就先被當成過期。"""
        self.assertEqual(QS.MAX_HELD_AGE_SECONDS, QM.RESET_ARM_HORIZON_SECONDS)
        self.assertGreaterEqual(QS.MAX_HELD_AGE_SECONDS, QS.MIN_DWELL_SECONDS_DEFAULT)


class StabilityHeldAgeTest(unittest.TestCase):
    """DEF-200-466：量不到時 `stabilize()` 回前值（放寬方向整段失效），而持久 cap 沒有任何東西會
    讓它自己過期——上一個視窗的 halt 殘值（cap=0）可被無限期沿用，新視窗仍被擋。年齡上限只作用在
    「量不到」這一支；量得到仍走慢放寬（PRD §4.2.4(c) 每次至多 +1，不得被年齡繞過）。"""

    NOW = datetime(2026, 10, 3, 12, 0, 0, tzinfo=UTC)
    WEEK = 7 * 86400.0

    def _at(self, seconds: float) -> str:
        return (self.NOW + timedelta(seconds=seconds)).isoformat(timespec="seconds")

    def _held(self, cap: int, age_seconds: float, **at: float) -> QS.StabilityState:
        """`reset_at=`／`confirmed_at=`＝距 NOW 的秒數（正＝未來）；皆缺＝v1 舊檔形態。"""
        return QS.StabilityState(cap, self._at(-age_seconds),
                                 **{key: self._at(secs) for key, secs in at.items()})

    def _unmeasured(self, prev: QS.StabilityState, **kw) -> QS.StabilityState:
        """量不到、這一刻的目標是 2（`degraded_cap`）：前值 0 要不要被沿用。"""
        return QS.stabilize(prev, 2, Q.BAND_UNMEASURED, self.NOW, unmeasured=True, **kw)

    def test_a_week_old_halt_zero_is_not_held_while_unmeasured(self) -> None:
        nxt = self._unmeasured(self._held(0, self.WEEK))
        self.assertEqual(nxt.cap, 2, "一週前的 halt 殘值（cap=0）量不到時仍被無限期沿用")
        self.assertEqual(nxt.last_change, self.NOW.isoformat(timespec="seconds"),
                         "退回目標值卻沒有重新落款（把舊時間戳帶進了新值）")

    def test_a_recent_zero_is_still_held_while_unmeasured(self) -> None:
        prev = self._held(0, 600.0)
        self.assertIs(self._unmeasured(prev), prev, "控制組：10 分鐘前的 cap=0 量不到時必須沿用")

    def test_the_limit_is_inclusive_and_one_second_past_it_is_not(self) -> None:
        edge = self._held(0, QS.MAX_HELD_AGE_SECONDS)
        self.assertIs(self._unmeasured(edge), edge, "剛好等於上限就不沿用（判準是嚴格大於）")
        past = self._held(0, QS.MAX_HELD_AGE_SECONDS + 1)
        self.assertEqual(self._unmeasured(past).cap, 2, "超過上限一秒仍被沿用")

    def test_an_unreadable_stamp_is_not_held_forever(self) -> None:
        self.assertEqual(self._unmeasured(QS.StabilityState(0, "not-a-time")).cap, 2,
                         "年齡不可知的前值被無限期沿用")

    def test_the_measured_branch_ignores_the_age_and_still_relaxes_one_step(self) -> None:
        """量得到時舊前值只是穩定、不是過期：0→2 仍每次至多 +1，不得因年齡一步跳到目標。"""
        nxt = QS.stabilize(self._held(0, self.WEEK), 2, Q.BAND_CONVERGE, self.NOW)
        self.assertEqual(nxt.cap, 1, "年齡上限漏進了量得到分支，繞過 PRD (c) 的每次至多 +1")

    def test_evaluate_applies_the_limit_to_the_persisted_state_and_forwards_an_override(
            self) -> None:
        with tempfile.TemporaryDirectory(prefix="def466_age_") as td, \
                mock.patch.dict(os.environ, {EE.TRACE_DIR_ENV: td}):
            QS.save_state(self._held(0, self.WEEK))
            got = QS.evaluate(2, Q.BAND_UNMEASURED, self.NOW, unmeasured=True)
            self.assertEqual((got, QS.load_state().cap), (2, 2), "舊 cap 沒被放掉或沒有落地")
            QS.save_state(self._held(0, 600.0))
            self.assertEqual(QS.evaluate(2, Q.BAND_UNMEASURED, self.NOW, unmeasured=True), 0)
            self.assertEqual(QS.evaluate(2, Q.BAND_UNMEASURED, self.NOW, unmeasured=True,
                                         max_age_seconds=60.0), 2, "上限沒有透傳到 stabilize()")

    def test_a_halt_whose_reset_is_still_ahead_is_held_however_old_it_is(self) -> None:
        """DEF-200-479：已知 reset 還沒到時，年齡（含盲了 7 小時）不得放掉 halt——舊規則會放。"""
        prev = self._held(0, self.WEEK, reset_at=3600.0, confirmed_at=-7 * 3600.0)
        self.assertIs(self._unmeasured(prev), prev, "reset 還沒到卻被年齡放掉")

    def test_a_halt_whose_reset_has_passed_is_released_to_the_degraded_cap(self) -> None:
        """DEF-200-479：reset 一過、量不到就無從確認 halt 還在不在 ⇒ fail-open，不等滿 6 小時。"""
        nxt = self._unmeasured(self._held(0, 600.0, reset_at=-1.0, confirmed_at=-60.0))
        self.assertEqual(nxt.cap, 2, "reset 已過仍沿用 halt")

    def test_with_no_known_reset_only_the_blind_duration_releases_it(self) -> None:
        """DEF-200-479：單次瞬斷不得因 last_change 老而放，永久量不到又不得永久停派。"""
        fresh = self._held(0, self.WEEK, confirmed_at=-600.0)  # 一週前才變 0，10 分鐘前還量得到
        self.assertIs(self._unmeasured(fresh), fresh, "剛量到過的長 halt 因 last_change 老而被放")
        blind = self._held(0, self.WEEK, confirmed_at=-QS.MAX_HELD_AGE_SECONDS - 1)
        self.assertEqual(self._unmeasured(blind).cap, 2, "盲超過上限仍沿用")

    def test_a_v1_file_without_the_new_keys_loads_and_keeps_the_old_clock(self) -> None:
        """DEF-200-479：升級日不得讓既有持久檔失效——沒有新欄位的舊檔照舊鐘走。"""
        with tempfile.TemporaryDirectory(prefix="def479_") as td, \
                mock.patch.dict(os.environ, {EE.TRACE_DIR_ENV: td}):
            QS.state_path().parent.mkdir(parents=True, exist_ok=True)
            v1 = {"schema": QS.SCHEMA, "cap": 0, "last_change": self._at(-self.WEEK)}
            QS.state_path().write_text(json.dumps(v1), encoding="utf-8")
            old = QS.load_state()
            self.assertEqual((old.reset_at, old.confirmed_at), (None, None))
            self.assertEqual(QS.evaluate(2, Q.BAND_UNMEASURED, self.NOW, unmeasured=True), 2)

    def test_evaluate_records_the_halt_reset_and_a_blind_call_never_refreshes_the_clock(
            self) -> None:
        """DEF-200-479：一次釘四件事——撐到 reset、盲不刷新時鐘、放手只出聲一次、量到即收緊。"""
        reset, blind = self._at(30 * 3600.0), {"unmeasured": True, "event": "PostToolUse"}
        at7h, past = (self.NOW + timedelta(hours=h) for h in (7, 31))
        tick = timedelta(seconds=1)
        with tempfile.TemporaryDirectory(prefix="def479_") as td, \
                mock.patch.dict(os.environ, {EE.TRACE_DIR_ENV: td}), \
                mock.patch.object(QS, "emit_to_model") as said:
            self.assertEqual(QS.evaluate(0, Q.BAND_HALT, self.NOW, reset_at=reset), 0)
            seen = QS.load_state()
            self.assertEqual((seen.reset_at, seen.confirmed_at), (reset, self._at(0)))
            self.assertEqual(QS.evaluate(2, Q.BAND_UNMEASURED, at7h, **blind), 0,
                             "reset 在 30h 後，盲 7h 不得放")
            self.assertEqual(QS.load_state().confirmed_at, seen.confirmed_at,
                             "盲的呼叫刷新了上次量到")
            self.assertEqual(QS.evaluate(2, Q.BAND_UNMEASURED, past, **blind), 2)
            self.assertEqual(QS.evaluate(2, Q.BAND_UNMEASURED, past + tick, **blind), 2)
            said.assert_called_once_with("PostToolUse", QS.FAIL_OPEN_NOTICE)
            self.assertEqual(QS.evaluate(0, Q.BAND_HALT, past + 2 * tick, reset_at=reset), 0,
                             "量到沒有立即收緊")


class DegradedNoticeCapIsTheEnforcedCapTest(unittest.TestCase):
    """DEF-200-466：量不到首則通知的「硬上限收到 N」必須是致動器真的會用的 N。此前通知在
    `quota_stability.evaluate()` 之前出聲、印 `decide()` 的未平穩值——持久 cap=0 時印「收到 2」，
    實際 Agent 卻被擋（上限 0）。分母用致動器的行為（rc），不只比字面。"""

    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp(prefix="def466_notice_"))
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        env = mock.patch.dict(os.environ, {EE.TRACE_DIR_ENV: str(self.tmp / "traces")})
        env.start()
        self.addCleanup(env.stop)

        def blank(*_args, **_kwargs) -> Q.QuotaState:
            return QG._blank("stale-cache", "stale-cache")

        swaps = {"quota_cache_path": lambda: self.tmp / "c.json",
                 "fanout_ledger_path": lambda: self.tmp / "l.d",
                 "quota_latch_path": lambda: self.tmp / "latch.json",
                 "quota_trace_path": lambda: self.tmp / "trace.jsonl",
                 "degraded_stamp_path": lambda source: self.tmp / f"stamp-{source}",
                 "policy_env": lambda *_a, **_k: {},
                 "read_quota": blank, "settled_quota": blank,
                 "claim_refresh_slot": lambda: False,
                 "quota_floor_reading": lambda *_a, **_k: None}
        for name, value in swaps.items():
            patcher = mock.patch.object(QG, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    @staticmethod
    def _ago(**kw) -> str:
        return (datetime.now(UTC) - timedelta(**kw)).isoformat(timespec="seconds")

    @staticmethod
    def _degraded() -> int:
        """量不到時 `decide()` 自己算的上限（不寫死 2：出廠值可被 `.env` 調）。"""
        return Q.decide(QG._blank("posture-probe"), NOW, P).cap

    def _notice(self, held: QS.StabilityState | None) -> tuple[int, int]:
        """走真的 `quota_gate()`（量不到、無地板、PreToolUse×Agent），回 `(rc, 通知印的上限)`。"""
        if held is not None:
            QS.save_state(held)
        err = io.StringIO()
        with contextlib.redirect_stderr(err), contextlib.redirect_stdout(io.StringIO()):
            rc = QG.quota_gate(
                {"hook_event_name": "PreToolUse", "tool_name": "Agent", "transcript_path": ""},
                blocking=("Agent",), latch_read=lambda _p: set(),
                latch_write=lambda _p, _k: None, plan_writer=lambda *_a, **_k: "",
                waker=lambda *_a, **_k: {})
            QG.flush_to_model()   # 排空 emit_to_model 的累積，不留給 atexit／後面的測試
        said = re.search(r"硬上限收到 (\d+)", err.getvalue())
        self.assertIsNotNone(said, f"通知沒有姿態句：{err.getvalue()!r}")
        return rc, int(said.group(1))

    def test_without_history_the_notice_and_the_enforced_cap_are_the_degraded_cap(self) -> None:
        self.assertEqual(self._notice(None), (0, self._degraded()), "控制組：沒有持久歷史")

    def test_a_recent_halt_zero_is_held_and_the_notice_says_zero(self) -> None:
        held = QS.StabilityState(0, self._ago(minutes=10))
        self.assertEqual(self._notice(held), (2, 0), "通知印的上限與致動器真正用的不同源")

    def test_a_week_old_zero_is_dropped_and_the_notice_says_the_degraded_cap(self) -> None:
        held = QS.StabilityState(0, self._ago(days=7))
        self.assertEqual(self._notice(held), (0, self._degraded()), "舊 halt 殘值擋住了新視窗")
        self.assertEqual(QS.load_state().cap, self._degraded(), "退回的值沒有落地")

    def test_degraded_posture_prints_a_given_cap_and_computes_its_own_otherwise(self) -> None:
        self.assertIn("收到 0（", QG.degraded_posture(cap=0))
        self.assertIn("收到 3（", QG.degraded_posture(cap=3))
        self.assertIn(f"收到 {self._degraded()}（", QG.degraded_posture())

    def _gate(self, active_model: str | None) -> tuple[int, list[int]]:
        """走真的 `quota_gate()`，讓取數失敗（`refresh_quota_blocking` ⇒ 沒給 cap 的降級呼叫點）
        先出聲；回 `(rc, 依序印出的上限)`：第一則出自沒給 cap 的呼叫點、第二則是致動器自己。"""
        meter = mock.Mock(measure_detail=lambda *_a, **_k: (None, "no-credentials"))
        err = io.StringIO()
        with mock.patch.object(QG, "quota_meter", meter), \
                mock.patch.object(QG, "claim_refresh_slot", lambda: True), \
                mock.patch.dict(QG._QUOTA_CTX), \
                contextlib.redirect_stderr(err), contextlib.redirect_stdout(io.StringIO()):
            rc = QG.quota_gate(
                {"hook_event_name": "PreToolUse", "tool_name": "Agent", "transcript_path": ""},
                blocking=("Agent",), latch_read=lambda _p: set(),
                latch_write=lambda _p, _k: None, plan_writer=lambda *_a, **_k: "",
                waker=lambda *_a, **_k: {}, active_model=active_model)
            QG.flush_to_model()
        return rc, [int(n) for n in re.findall(r"硬上限收到 (\d+)", err.getvalue())]

    def test_the_cap_less_sites_print_what_the_actuator_enforces(self) -> None:
        """DEF-200-479（writer==reader）：6 個降級呼叫點不傳 cap，姿態句改讀與致動器同一支
        `stabilize()` 的唯讀一步（含家族鍵）。第一則（沒給 cap）、第二則（致動器）與落地的持久
        cap 必須同值；此前第一則印未平穩的「收到 2」而致動器擋在 0。"""
        for name, held in (("無歷史", None),
                           ("10 分鐘前的 0", QS.StabilityState(0, self._ago(minutes=10))),
                           ("10 分鐘前的 1", QS.StabilityState(1, self._ago(minutes=10))),
                           ("7 天前的 0", QS.StabilityState(0, self._ago(days=7)))):
            for family in (None, "fable"):
                with self.subTest(case=name, family=family):
                    for stamp in self.tmp.glob("stamp-*"):
                        stamp.unlink()  # 每個子案例都要有自己的首則通知（TTL 閂鎖）
                    for scope in (None, "fable"):  # 歷史只放在被測的那個家族鍵上
                        QS.save_state(held if scope == family else None, scope=scope)
                    rc, said = self._gate(family)
                    self.assertEqual(len(said), 2, f"兩則通知都該有姿態句：{said}")
                    self.assertEqual(said[0], said[1], "沒給 cap 的呼叫點與致動器不同源")
                    self.assertEqual(said[1], QS.load_state(scope=family).cap, "與落地的 cap 不同")
                    if name == "10 分鐘前的 0":
                        self.assertEqual((rc, said), (2, [0, 0]), "最近的 halt 殘值被印成別的值")

    def test_the_read_only_step_never_writes_and_an_injected_now_stays_pure(self) -> None:
        QS.save_state(QS.StabilityState(0, self._ago(minutes=10)))
        path = QS.state_path()
        before = path.read_bytes()
        with mock.patch.dict(QG._QUOTA_CTX, {"model": None}):
            self.assertIn("收到 0（", QG.degraded_posture(), "沒讀到持久的 cap")
            self.assertEqual(path.read_bytes(), before, "唯讀一步竟寫了遲滯檔")
            self.assertIn(f"收到 {self._degraded()}（", QG.degraded_posture(NOW),
                          "注入 now 必須是純函式（不讀磁碟）：否則離線重放隨機器狀態漂移")


class TestStabilityIsKeyedByModelFamilyAndRuler(unittest.TestCase):
    """DEF-200-437：遲滯檔的鍵＝（模型家族, 尺），不再是帳號級單檔；兩個獨立污染源各一把鎖：
    ① 家族：遲滯輸入 `decision.cap` 對模型的相依只經 `_in_cap_gate()` 的 model-scoped 軸成員資格，
       同家族共用一份歷史是對的；Fable halt 寫下的 cap=0 讓 Opus 視窗首個扇出被擋才是污染。
    ② 尺：`--pace`（帶攤提）與守衛（不帶）對同一份快取算出不同 cap，`--pace` 卻把較嚴的 cap 存
       進守衛共用的遲滯檔（重演：兩次 Agent 間插一次 `--pace` 即被擋）。查詢不得改變執法值。"""

    T0 = datetime(2026, 9, 30, 12, 0, 0, tzinfo=UTC)
    FAMILIES = ("opus", "sonnet", "haiku", "fable")

    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp(prefix="def437_stability_"))
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        env = mock.patch.dict(os.environ, {EE.TRACE_DIR_ENV: str(self.tmp / "traces")})
        env.start()
        self.addCleanup(env.stop)

    def _at(self, seconds: float) -> datetime:
        return self.T0 + timedelta(seconds=seconds)

    def test_a_fable_halt_does_not_poison_an_opus_window(self) -> None:
        self.assertEqual(QS.evaluate(0, Q.BAND_HALT, self._at(0), scope="fable"), 0)
        got = QS.evaluate(2, Q.BAND_CONVERGE, self._at(5), scope="opus")
        self.assertEqual(got, 2, "Fable 的 halt 遲滯歷史污染了 Opus 視窗（共用單檔＝被 cap=0 擋）")
        self.assertEqual(QS.load_state(scope="fable").cap, 0, "Opus 的寫入蓋掉了 Fable 的歷史")
        self.assertEqual(QS.load_state(scope="opus").cap, 2)

    def test_hysteresis_inside_one_key_is_unchanged(self) -> None:
        """方向鎖：分檔只換「誰跟誰共用歷史」；同一把鍵內放寬仍是 ≥300 秒且每次 +1。"""
        for key in ({"scope": "fable"}, {"ruler": "pace"}, {"scope": "fable", "ruler": "pace"}):
            with self.subTest(**key):
                QS.evaluate(0, Q.BAND_HALT, self._at(0), **key)
                self.assertEqual(QS.evaluate(2, Q.BAND_CONVERGE, self._at(5), **key), 0,
                                 "停留未滿 300 秒卻放寬了")
                self.assertEqual(QS.evaluate(2, Q.BAND_CONVERGE, self._at(301), **key), 1,
                                 "放寬一次應只 +1")

    def test_a_pace_query_does_not_change_what_the_guard_enforces(self) -> None:
        def second_agent_cap(pace_query_in_between: bool) -> int | None:
            with tempfile.TemporaryDirectory(prefix="def437_ruler_") as td, \
                    mock.patch.dict(os.environ, {EE.TRACE_DIR_ENV: td}):
                self.assertEqual(
                    QS.evaluate(2, Q.BAND_CONVERGE, self._at(0), scope="opus"), 2)
                if pace_query_in_between:  # `--pace` 帶攤提算出較嚴的 1（收緊立即落地）
                    QS.evaluate(1, Q.BAND_PREPARE, self._at(10), scope="opus", ruler="pace")
                return QS.evaluate(2, Q.BAND_CONVERGE, self._at(20), scope="opus")

        quiet, queried = second_agent_cap(False), second_agent_cap(True)
        self.assertEqual(quiet, 2, "對照組本身就不是 2——前提壞了")
        self.assertEqual(queried, quiet, "先跑 --pace 壓低了守衛的執法值（查詢改變了執法）")

    def test_the_legacy_account_file_belongs_to_the_unkeyed_gate_caller_only(self) -> None:
        legacy = QS.state_path()
        self.assertEqual(legacy.name, QS.STATE_NAME, "不帶鍵的呼叫端必須仍讀寫既有檔（免遷移）")
        legacy.parent.mkdir(parents=True, exist_ok=True)
        legacy.write_text(json.dumps(
            {"schema": QS.SCHEMA, "cap": 1,
             "last_change": self.T0.isoformat(timespec="seconds")}), encoding="utf-8")
        self.assertEqual(QS.load_state().cap, 1)
        for key in ({"scope": "opus"}, {"ruler": "pace"}, {"scope": "opus", "ruler": "pace"}):
            with self.subTest(**key):
                self.assertIsNone(QS.load_state(**key), "舊檔被別的鍵讀到了（污染面沒縮小）")
        self.assertEqual(QS.evaluate(4, Q.BAND_NOTICE, self._at(1)), 1,
                         "舊檔的遲滯必須仍對未分檔的呼叫端生效")
        self.assertEqual(QS.evaluate(4, Q.BAND_NOTICE, self._at(1), scope="opus"), 4)

    def test_a_full_model_id_keys_the_same_file_as_its_family_word(self) -> None:
        """DEF-200-437：`--pace --model <原始 id>` 此前落到不分家族的共用檔（與守衛用的家族字檔
        分兩份）。`family_key` 與 hook `model_family()` 同語意後，含家族字的字串都落到該家族那
        份；檔名仍只由四個固定家族字組成（夾帶的路徑成分進不了檔名）。"""
        shared = QS.state_path()
        for raw, family in (("claude-opus-5[1m]", "opus"), ("opus/../x", "opus"),
                            ("Claude-Fable-5-1", "fable"), ("sonnet-5", "sonnet")):
            with self.subTest(raw=raw):
                for ruler in (QS.RULER_GATE, QS.RULER_PACE):
                    got = QS.state_path(scope=raw, ruler=ruler)
                    self.assertEqual(got, QS.state_path(scope=family, ruler=ruler))
                    self.assertNotEqual(got, shared)
                    self.assertEqual(got.parent, shared.parent, "檔名夾帶了路徑成分")

    def test_unknown_keys_share_the_unkeyed_file_and_never_name_a_file(self) -> None:
        shared = QS.state_path()
        for scope in (None, "", "  ", "mythos", "../x", 7):
            with self.subTest(scope=scope):
                self.assertEqual(QS.state_path(scope=scope), shared)
        for ruler in (None, "", "gate", "mythos", "../x", 7):
            with self.subTest(ruler=ruler):
                self.assertEqual(QS.state_path(ruler=ruler), shared)
        self.assertEqual(QS.state_path(scope=" Fable "), QS.state_path(scope="fable"))
        self.assertEqual(QS.state_path(ruler=" PACE "), QS.state_path(ruler="pace"))
        QS.evaluate(3, Q.BAND_NOTICE, self._at(0), scope="../x", ruler="../y")  # 不拋例外
        left = {p.name for p in shared.parent.iterdir()}
        self.assertTrue(all(n.startswith(QS.STATE_NAME) for n in left), f"長出奇怪檔名：{left}")

    def test_every_family_and_ruler_has_its_own_file_next_to_the_shared_one(self) -> None:
        shared = QS.state_path()
        want = {(None, "gate"): shared.name, (None, "pace"): "autosdd_quota_stability_pace.json"}
        for fam in self.FAMILIES:
            want[(fam, "gate")] = f"autosdd_quota_stability_{fam}.json"
            want[(fam, "pace")] = f"autosdd_quota_stability_{fam}_pace.json"
        got = {key: QS.state_path(scope=key[0], ruler=key[1]) for key in want}
        for key, path in got.items():
            with self.subTest(key=key):
                self.assertEqual((path.parent, path.name), (shared.parent, want[key]))
        self.assertEqual(len(set(got.values())), len(want), "兩把鍵撞到同一個檔")
        self.assertEqual((QS.RULER_GATE, QS.RULER_PACE), ("gate", "pace"))

    def test_the_free_band_clears_only_its_own_key(self) -> None:
        QS.evaluate(0, Q.BAND_HALT, self._at(0), scope="fable")
        QS.evaluate(2, Q.BAND_PREPARE, self._at(0), scope="opus")
        QS.evaluate(2, Q.BAND_PREPARE, self._at(0), scope="opus", ruler="pace")
        self.assertIsNone(QS.evaluate(None, Q.BAND_FREE, self._at(1), scope="opus"))
        self.assertIsNone(QS.load_state(scope="opus"), "free 帶沒清掉自己那份")
        self.assertEqual(QS.load_state(scope="fable").cap, 0, "opus 回 free 把 fable 的歷史清了")
        self.assertEqual(QS.load_state(scope="opus", ruler="pace").cap, 2,
                         "gate 尺回 free 把 pace 尺的歷史也清了")


class TestPaceContractSiblingPerFamily(unittest.TestCase):
    """DEF-200-437：`pace_contract.write(..., model=)` 另寫家族兄弟檔（canonical 不動）。引擎讀
    的 `autosdd_pace.json` 是 last-writer-wins——Fable 的 `--pace` 寫出 cap=0 會被 Opus 視窗的引
    擎讀到，兄弟檔讓各家族各有不互蓋的真相。「引擎依模型讀」是跨包另案（讀端住 AutoClaude/）。"""

    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp(prefix="def437_pace_"))
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.canon = self.tmp / PC.CONTRACT_NAME

    def _write(self, *specs, model=None, dest: Path | None = None) -> bool:
        st = state(*specs)
        return PC.write(Q.decide(st, NOW, P), st, P.max_fanout, P.halt_pct,
                        path=dest or self.canon, model=model)

    def _read(self, name: str) -> dict:
        return json.loads((self.tmp / name).read_text(encoding="utf-8"))

    def test_a_family_write_adds_a_sibling_with_the_identical_payload(self) -> None:
        self.assertTrue(self._write(("session", 96, 20), model="fable"))
        sibling = (self.tmp / "autosdd_pace_fable.json").read_bytes()
        self.assertEqual(self.canon.read_bytes(), sibling, "兄弟檔與 canonical 內容不同")
        (self.tmp / "plain").mkdir()  # 對照：不帶 model 寫出的 canonical 必須逐位元組相同
        self._write(("session", 96, 20), dest=self.tmp / "plain" / PC.CONTRACT_NAME)
        self.assertEqual((self.tmp / "plain" / PC.CONTRACT_NAME).read_bytes(), sibling,
                         "canonical 隨 model 參數改變＝引擎讀端契約被動到")
        st = state(("session", 96, 20))
        body = self._read(PC.CONTRACT_NAME)
        self.assertEqual(set(body), set(PC.payload(Q.decide(st, NOW, P), st, P.max_fanout,
                                                   P.halt_pct)), "payload 鍵集合被動到")
        self.assertEqual((body["schema"], body["cap"]), (PC.CONTRACT_SCHEMA, 0))

    def test_families_do_not_overwrite_each_other(self) -> None:
        self._write(("session", 96, 20), model="fable")
        self._write(("session", 0, 30), model="opus")
        fable, opus = self._read("autosdd_pace_fable.json"), self._read("autosdd_pace_opus.json")
        self.assertEqual((fable["cap"], fable["band"]), (0, Q.BAND_HALT), "fable 的決策被蓋掉")
        self.assertEqual((opus["cap"], opus["band"]), (P.max_fanout, Q.BAND_FREE))
        self.assertEqual(self._read(PC.CONTRACT_NAME), opus, "canonical 仍是最後寫入者")

    def test_no_model_or_an_unknown_model_writes_only_the_canonical_file(self) -> None:
        for model in (None, "", "mythos", "../x", 7):
            with self.subTest(model=model):
                self.assertTrue(self._write(("session", 0, 30), model=model))
                self.assertEqual([p.name for p in self.tmp.iterdir()], [PC.CONTRACT_NAME])

    def test_a_full_model_id_writes_its_family_sibling(self) -> None:
        """DEF-200-437：`--pace --model claude-fable-5` 此前因 `family_key` 只認家族字而沒寫。"""
        self.assertTrue(self._write(("session", 96, 20), model="claude-fable-5"))
        self.assertEqual(sorted(p.name for p in self.tmp.iterdir()),
                         ["autosdd_pace.json", "autosdd_pace_fable.json"])

    def test_a_failing_sibling_is_soft_and_leaves_the_canonical_written(self) -> None:
        (self.tmp / "autosdd_pace_fable.json").mkdir()  # os.replace 蓋不掉目錄 ⇒ OSError
        err = io.StringIO()
        with mock.patch.object(sys, "stderr", err):
            ok = self._write(("session", 0, 30), model="fable")
        self.assertFalse(ok, "兄弟檔寫失敗卻回報成功")
        self.assertEqual(self._read(PC.CONTRACT_NAME)["schema"], PC.CONTRACT_SCHEMA,
                         "兄弟檔失敗連帶讓引擎讀的 canonical 也沒寫")
        self.assertIn("autosdd_pace_fable.json", err.getvalue(), "失敗沒出聲或沒指名哪一份")
        self.assertNotIn("保守地板", err.getvalue(), "引擎不讀兄弟檔，不得借用「走保守地板」那句")

    def test_a_failing_canonical_still_says_the_engine_falls_to_the_floor(self) -> None:
        self.canon.mkdir()
        err = io.StringIO()
        with mock.patch.object(sys, "stderr", err):
            ok = self._write(("session", 0, 30))
        self.assertFalse(ok)
        self.assertIn("保守地板", err.getvalue())


#: 獨立行程的 worker：壁鐘 barrier 對齊後，對同一個計數檔做一次「讀 → +1 → 寫」——
#: 刻意用**非原子**的讀寫（不靠 `with_lock` 以外的任何保護），逼互斥點必須是
#: `with_lock()` 本身而不是巧合。
_LOCK_WORKER_SRC = '''
import sys, time
from pathlib import Path
sys.path.insert(0, sys.argv[1])
import quota_ledger as ql  # noqa: E402
counter, lock, start = Path(sys.argv[2]), Path(sys.argv[3]), float(sys.argv[4])
while time.time() < start:      # 壁鐘 barrier：所有行程在同一瞬間被放行
    pass


def _step():
    n = int(counter.read_text(encoding="utf-8"))
    counter.write_text(str(n + 1), encoding="utf-8")


ql.with_lock(lock, _step)
'''


class LockedReadModifyWriteTest(unittest.TestCase):
    """R102 修復（四方審查 F24／QA MUST FIX）：`quota_ledger.with_lock()` 必須真的讓  round-label-ok
    整段讀-算-寫互斥，不能只靠寫入本身原子。用**真正獨立的行程**＋壁鐘 barrier 重現
    （同 `test_context_budget_guard.py::RefreshSlotConcurrencyTest`／
    `FanoutLedgerConcurrencyTest` 的既有慣例）——執行緒在 GIL 下無法重現跨行程的
    check-then-act 競態，這正是本鎖要證明「治得住」的那個情境。
    """

    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp(prefix="r102_lock_"))
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)

    def test_twenty_processes_incrementing_under_the_lock_lose_nothing(self) -> None:
        counter = self.tmp / "counter.txt"
        counter.write_text("0", encoding="utf-8")
        lock = self.tmp / "counter.txt.lock"
        worker = self.tmp / "_lock_worker.py"
        worker.write_text(_LOCK_WORKER_SRC, encoding="utf-8", newline="\n")
        lib_dir = str(_REPO / "tools" / "lib")
        start = str(time.time() + 2.0)
        procs = [subprocess.Popen(
            [sys.executable, str(worker), lib_dir, str(counter), str(lock), start],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL) for _ in range(20)]
        for proc in procs:
            self.assertEqual(wait_for_exit(proc), 0, "worker 行程本身就跑失敗")
        self.assertEqual(int(counter.read_text(encoding="utf-8")), 20,
                         "20 個行程各自 +1，讀回的不是 20——read-modify-write 掉了更新")

    def test_a_lock_left_behind_by_a_dead_holder_does_not_deadlock_the_next_caller(
            self) -> None:
        """反向對照：只鎖「互斥」不鎖「孤兒鎖回收」，會做出一個永遠卡死的守衛。模擬持有者
        中途死掉留下的鎖檔（mtime 早已超過 `stale_after`），下一個呼叫者必須拿得到鎖。"""
        lock = self.tmp / "orphan.lock"
        lock.write_text("", encoding="utf-8")
        stale_mtime = time.time() - 999.0
        os.utime(lock, (stale_mtime, stale_mtime))
        result = QL.with_lock(lock, lambda: "ran", stale_after=5.0, max_wait=10.0)
        self.assertEqual(result, "ran", "孤兒鎖沒有被回收，呼叫端被卡死")

    def test_evaluate_wraps_its_read_modify_write_in_with_lock(self) -> None:
        """接線面：兩個 `evaluate()` 都必須真的呼叫 `quota_ledger.with_lock()`，不是
        鎖蓋好沒接電（同 `ConcurrencyDecisionPathWiringTest` 的既有判例）。"""
        avail_src = (_REPO / "tools" / "lib" / "quota_availability.py").read_text(
            encoding="utf-8")
        stability_src = (_REPO / "tools" / "lib" / "quota_stability.py").read_text(
            encoding="utf-8")
        self.assertIn("quota_ledger.with_lock(", avail_src,
                      "quota_availability.evaluate() 沒有用 with_lock 互斥 RMW")
        self.assertIn("quota_ledger.with_lock(", stability_src,
                      "quota_stability.evaluate() 沒有用 with_lock 互斥 RMW")


class DynamicPacingBootCheckTest(unittest.TestCase):
    """R16／PRD §15.7：動態配速跨模組不變式（H6／H7）的啟動自檢
    （`tools/lib/quota_boot_check.py`）。三種越界情境各自觸發拒絕 ＋ 一個健康控制組。
    """

    #: 與 `.env.example` 出廠值逐格對齊（180／360／900／300），確保「什麼都沒調」時
    #: 這條自檢本身是綠的——若這組值都不過，代表自檢的門檻本身而非任何注入值有問題。
    _OK = {"cache_ttl_seconds": 180.0, "sentinel_interval_seconds": 900.0,
           "fanout_window_seconds": 300.0, "step_median_wall_seconds": 60.0}

    def test_the_shipped_defaults_pass_every_invariant(self) -> None:
        problems = QBC.dynamic_pacing_invariant_problems(360.0, **self._OK)
        self.assertEqual(problems, [], f"出廠值本身就不自洽：{problems}")

    def test_h6_rejects_a_dwell_below_the_cache_ttl(self) -> None:
        kw = dict(self._OK)
        problems = QBC.dynamic_pacing_invariant_problems(100.0, **kw)  # < cache_ttl 180
        self.assertTrue(any(p.startswith("[H6]") for p in problems),
                        f"dwell 低於 cache_ttl 卻沒有觸發 H6：{problems}")

    def test_h6_rejects_a_dwell_above_the_sentinel_interval(self) -> None:
        kw = dict(self._OK)
        problems = QBC.dynamic_pacing_invariant_problems(1000.0, **kw)  # > sentinel 900
        self.assertTrue(any(p.startswith("[H6]") for p in problems),
                        f"dwell 高於 sentinel_interval 卻沒有觸發 H6：{problems}")

    def test_h7_rejects_a_fanout_window_narrower_than_the_cache_ttl(self) -> None:
        kw = dict(self._OK)
        kw["fanout_window_seconds"] = 100.0  # < cache_ttl 180
        problems = QBC.dynamic_pacing_invariant_problems(360.0, **kw)
        self.assertTrue(any(p.startswith("[H7]") for p in problems),
                        f"fanout_window 比 cache_ttl 還快卻沒有觸發 H7：{problems}")

    def test_h7_rejects_a_fanout_window_below_twice_the_step_median(self) -> None:
        kw = dict(self._OK)
        kw["step_median_wall_seconds"] = 200.0  # 2× = 400 > fanout_window 300
        problems = QBC.dynamic_pacing_invariant_problems(360.0, **kw)
        self.assertTrue(any(p.startswith("[H7]") for p in problems),
                        f"fanout_window 不到 2×Step 中位時間卻沒有觸發 H7：{problems}")

    # ── §6.1 不變式 4 後半：EXIT_STREAK ≥ 2（R102 修復，四方審查 F5/F17/F25）  round-label-ok
    def test_h6_rejects_an_exit_streak_below_two(self) -> None:
        kw = dict(self._OK)
        kw["availability_exit_streak"] = 1
        problems = QBC.dynamic_pacing_invariant_problems(360.0, **kw)
        self.assertTrue(any(p.startswith("[H6]") and "EXIT_STREAK" in p for p in problems),
                        f"exit_streak=1 卻沒有觸發 H6 的後半段：{problems}")

    def test_the_default_exit_streak_passes_when_the_caller_injects_nothing(self) -> None:
        """控制組：不注入 `availability_exit_streak` 時走函式簽章預設值 2，必須通過
        ——證明上一支鎖不是恆紅，且預設值本身不違反不變式（預設值只補「沒有值可餵」的
        情境，不是「越界時靜默退回」，見函式 docstring）。"""
        problems = QBC.dynamic_pacing_invariant_problems(360.0, **self._OK)
        self.assertEqual(problems, [])

    def test_validate_entry_point_catches_a_directly_constructed_policy_bypassing_env(
            self) -> None:
        """🔴 這是本修復要堵的那個洞：`quota_policy_env.py` 的 `EnvVar(lo=2.0)` 只擋
        `.env` 解析路徑，任何直接 `Policy(availability_exit_streak=1)` 建構點會完全繞過
        它——但接進 `validate_dynamic_pacing_invariants()` 之後必須被攔下。"""

        class _BypassPolicyModule:
            @staticmethod
            def load_policy(_env):
                return (dataclasses.replace(Q.DEFAULT_POLICY, availability_exit_streak=1), [])

        class _BypassGate:
            QUOTA_CACHE_TTL_SECONDS = 180.0
            FANOUT_WINDOW_SECONDS = 300.0
            quota_policy = _BypassPolicyModule

            @staticmethod
            def policy_env():
                return {}

        problems = QBC.validate_dynamic_pacing_invariants(_BypassGate(), 900.0)
        self.assertTrue(any(p.startswith("[H6]") and "EXIT_STREAK" in p for p in problems),
                        f"直接構造的越界 Policy 沒有被 R16 自檢攔下：{problems}")

    def test_validate_entry_point_delegates_to_the_same_pure_problems_list(self) -> None:
        """`validate_dynamic_pacing_invariants()` 是接線入口：注入一個假的 `gate` 模組，
        驗證它真的把三個常數與 `Policy.availability_min_dwell_seconds`／
        `.availability_exit_streak` 餵進同一份判準——不是另外重寫一份邏輯
        （同一份知識只有一個家）。"""

        class _FakeGate:
            QUOTA_CACHE_TTL_SECONDS = 180.0
            FANOUT_WINDOW_SECONDS = 300.0
            quota_policy = Q

            @staticmethod
            def policy_env():
                return {}

        problems = QBC.validate_dynamic_pacing_invariants(_FakeGate(), 900.0)
        self.assertEqual(problems, [], f"用真實預設值注入卻回報越界：{problems}")
        bad = QBC.validate_dynamic_pacing_invariants(_FakeGate(), 100.0)  # sentinel<180
        self.assertTrue(any(p.startswith("[H6]") for p in bad))


class ConcurrencyDecisionPathWiringTest(unittest.TestCase):
    """接線面：`quota_stability`／`quota_availability` 必須真的被**呼叫**，不是蓋好沒接電
    （同 repo 既有『函式對了但沒人叫它』判例，見 `quota_policy.py` 對 M10 的引用）。
    史料搬至 CrossPlatform_R190_FixRound_Evidence.md〈九-F〉§74。"""

    _SRC = (_REPO / "tools" / "lib" / "quota_gate.py").read_text(encoding="utf-8")

    def _body_of(self, func_name: str) -> str:
        start = self._SRC.index(f"def {func_name}(")
        rest = self._SRC[start:]
        nxt = rest.find("\ndef ", 1)  # 找不到（本函式是檔案最後一個 def）⇒ 到檔尾
        return rest if nxt == -1 else rest[:nxt]

    #: QVD §9：`pace_report` 搬到 `sessionctl/ruling_io.py`（hub 成員只縮不長）。
    _PACE_SRC = (_REPO / "tools" / "lib" / "sessionctl" / "ruling_io.py").read_text(
        encoding="utf-8")

    def test_quota_gate_calls_both_the_availability_and_stability_layers(self) -> None:
        # QVD §3.1：管線自 `quota_gate()` 原樣抽出為 `dispatch_decision()`（派工閘與判決共用）。
        self.assertIn("dispatch_decision(", self._body_of("quota_gate"),
                      "quota_gate() 沒有經 dispatch_decision ⇒ 派工閘與判決不是同一條管線")
        body = self._body_of("dispatch_decision")
        self.assertIn("quota_availability.evaluate(", body,
                      "quota_gate() 沒有呼叫可得性軸遲滯 ⇒ (a) 沒有真的接進派發路徑")
        self.assertIn("quota_stability.evaluate(", body,
                      "quota_gate() 沒有呼叫平穩性機制 ⇒ (b)(c)(d) 沒有真的接進派發路徑")

    def test_pace_report_calls_both_layers_before_writing_the_engine_contract(self) -> None:
        start = self._PACE_SRC.index("def pace_report(")
        body = self._PACE_SRC[start:self._PACE_SRC.index("\ndef ", start + 1)]
        self.assertIn("quota_stability.evaluate(", body,
                      "pace_report() 沒有套用平穩性機制 ⇒ 引擎讀到的 pace_contract 仍是"
                      "未平穩化的原始 cap")
        self.assertLess(body.index("quota_stability.evaluate("),
                        body.index("pace_contract.write("),
                        "平穩化必須發生在寫入引擎契約**之前**，否則引擎讀到的是舊值")

    def test_both_rulers_forward_the_halt_reset_to_the_stabilizer(self) -> None:
        """DEF-200-479：兩處呼叫都得把 halt 在等的 reset 交給遲滯層，否則 reset 感知是死碼。"""
        calls = [n for src in (self._SRC, self._PACE_SRC) for n in ast.walk(ast.parse(src))
                 if isinstance(n, ast.Call) and ast.unparse(n.func).removeprefix("qg.")
                 == "quota_stability.evaluate"]
        kws = [{k.arg: ast.unparse(k.value).removeprefix("qg.") for k in c.keywords}
               for c in calls]
        self.assertEqual([k.get("reset_at") for k in kws], ["halt_resets_at(decision)"] * 2)
        self.assertEqual(sum(k.get("event") == "event" for k in kws), 1,
                         "守衛尺沒帶 event ⇒ 放手時出不了聲")


# R104／PRD §4.2.5＋§4.2.1：`bursting_ok()`／`ewma_burn_rate()`——只算不接線，round-label-ok
# 不進 `quota_gate.py` 決策鏈；本檔是這兩支函式唯一的呼叫端。
class TestR104BurstingOkAndEwmaBurnRate(unittest.TestCase):
    """`bursting_ok()`＝六條件短路（`None` fail-closed；佇列/旗標不傳＝不放寬）；
    `ewma_burn_rate()`＝僅供診斷（重用 `segments()` 斷點規則，翻頁後只剩 1 筆
    ⇒ cold-start，不回報翻頁前的舊燃燒率）。"""

    _OK = dict(t_rem_minutes=30.0, u5h_percent=20.0, u7d_percent=40.0,
              u7d_lead_pp=-5.0, queue_has_work=True, task_interruptible=True,
              enable_bursting=True)

    def test_bursting_ok_six_conditions(self) -> None:
        cases = [
            ({}, True),                            # 全部成立，含 T_rem=30 邊界恰好通過
            ({"t_rem_minutes": 30.0001}, False),    # 剛好超過邊界
            ({"t_rem_minutes": None}, False),       # 以下四條 fail-closed
            ({"u5h_percent": None}, False),
            ({"u7d_percent": None}, False),
            ({"u7d_lead_pp": None}, False),
            ({"u5h_percent": 60.0001}, False),
            ({"u7d_percent": 60.0001}, False),
            ({"u7d_lead_pp": 0.01}, False),         # 週額度已超線性預算（v1 最危險缺漏）
            ({"queue_has_work": False}, False),
            ({"task_interruptible": False}, False),
            ({"enable_bursting": False}, False),
        ]
        for override, want in cases:
            with self.subTest(override=override):
                self.assertEqual(W.bursting_ok(**{**self._OK, **override})[0], want)

    def test_bursting_ok_omitted_relaxing_params_default_closed(self) -> None:
        kw = {k: v for k, v in self._OK.items()
             if k not in ("queue_has_work", "task_interruptible", "enable_bursting")}
        self.assertFalse(W.bursting_ok(**kw)[0])

    def test_ewma_burn_rate_edge_cases(self) -> None:
        cases = [
            ([], (W.V_FLOOR, "cold-start")),
            ([("2026-08-25T00:00:00+00:00", 10.0)], (W.V_FLOOR, "cold-start")),
            ([("not-a-timestamp", 10.0)], (W.V_FLOOR, "cold-start")),
            ([("2026-08-25T00:00:00+00:00", 10.0),
              ("2026-08-25T00:01:00+00:00", 10.0)], (W.V_FLOOR, "n=2")),
            ([("2026-08-25T00:00:00+00:00", 50.0),      # 翻頁後只剩 1 筆新讀數
              ("2026-08-25T00:01:00+00:00", 60.0),      # ⇒ cold-start，不是翻頁前的舊值
              ("2026-08-25T00:02:00+00:00", 5.0)], (W.V_FLOOR, "cold-start")),
        ]
        for rows, want in cases:
            with self.subTest(rows=rows):
                self.assertEqual(W.ewma_burn_rate(rows), want)

    def test_ewma_burn_rate_seeds_then_blends_via_the_prd_formula(self) -> None:
        rate2, note2 = W.ewma_burn_rate(
            [("2026-08-25T00:00:00+00:00", 10.0), ("2026-08-25T00:01:00+00:00", 10.5)])
        self.assertAlmostEqual(rate2, 0.5)
        self.assertEqual(note2, "n=2")
        # v1=0.5；v2=(11.5-10.5)/1=1.0；alpha=0.25 ⇒ 0.25*1.0+0.75*0.5=0.625
        rate3, _note3 = W.ewma_burn_rate(
            [("2026-08-25T00:00:00+00:00", 10.0), ("2026-08-25T00:01:00+00:00", 10.5),
             ("2026-08-25T00:02:00+00:00", 11.5)])
        self.assertAlmostEqual(rate3, 0.625)


# ── DEF-200-230：額度取數端點的「單一家」回歸鎖（PRD §15.5 紅線 1 條件 (b)） ──────────
# 立案敘事（帳本 DEF-200-230 逐字）已搬至 CrossPlatform_R127_Guard_Prose_Migration.md。
# 史料搬至 CrossPlatform_R190_FixRound_Evidence.md〈九-F〉§75。
_USAGE_URL_HALVES = ("api.anthropic.com", "/api/oauth/usage")
#: 唯一合法的家（相對 repo 根的 posix 路徑）。
_USAGE_URL_HOME = "tools/lib/quota_meter.py"


def _usage_url_needle() -> str:
    """端點 URL 的完整字面——**全檔唯一的組回處**（見上方 WHY）。"""
    return "".join(_USAGE_URL_HALVES)


def usage_url_homes(files: dict[str, str]) -> list[str]:
    """帶完整端點 URL 字面的檔（排序）。純函式，紅綠由合成注入自證。"""
    needle = _usage_url_needle()
    return sorted(rel for rel, text in files.items() if needle in text)


def usage_url_scan_surface() -> dict[str, str]:
    """掃描面現查：`{repo 相對路徑: 全文}`，全部 tracked `*.py`。

    刻意**整棵樹全讀**而不先用 `git grep` 過濾候選：過濾器漏掉的檔對判準結構上不可見，
    而「靜默縮面」的表徵正是「看起來更乾淨」。實測整棵樹 5,572 支讀完 0.44s，不值得
    為這點成本換一個盲區。列舉走 `git_paths`（quotepath SSOT，見該模組檔頭）。
    """
    import git_paths  # noqa: PLC0415  # 只有本鎖需要，避免 import 期擴大本檔相依面

    out: dict[str, str] = {}
    for rel in git_paths.ls_files(_REPO, "--", "*.py"):
        try:
            out[rel] = (_REPO / rel).read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
    return out


class TestUsageUrlHasExactlyOneHome(unittest.TestCase):
    """DEF-200-230 的機械物：取數端點字面只准住一個家。"""

    def test_usage_url_single_home_is_quota_meter(self) -> None:
        surface = usage_url_scan_surface()
        self.assertGreater(len(surface), 1000,
                           f"掃描面只有 {len(surface)} 支 tracked .py ⇒ 取數管道壞掉"
                           "（列舉失敗回空 list），此時「恰 1 命中」是被空集合滿足的假綠")
        self.assertEqual(
            usage_url_homes(surface), [_USAGE_URL_HOME],
            f"額度取數端點的完整 URL 字面不再是「恰好住在 {_USAGE_URL_HOME} 一支檔」——"
            "多一個家＝多一個取數站點（PRD §15.5 紅線 1 條件 (b)）；少一個家＝那個 SSOT "
            "被改名或刪掉，本鎖從此無物可守，兩個方向都必須有人來看")

    def test_usage_url_single_home_detector_is_not_vacuous(self) -> None:
        """紅綠自證：第二個家出現即紅；改名／消失亦紅；判準本身抓得到子字串。"""
        needle = _usage_url_needle()
        one = {_USAGE_URL_HOME: f'USAGE_URL = "https://{needle}"'}
        self.assertEqual(usage_url_homes(one), [_USAGE_URL_HOME])
        second = {**one, "tools/lib/some_new_meter.py": f"URL = '{needle}'"}
        self.assertEqual(usage_url_homes(second),
                         [_USAGE_URL_HOME, "tools/lib/some_new_meter.py"],
                         "第二個家竟然沒被看見 ⇒ 本鎖對它要防的那個形態失明")
        self.assertNotEqual(usage_url_homes(second), [_USAGE_URL_HOME],
                            "注入第二個家後判準結果與現況相同 ⇒ 鑑別力為零")
        self.assertEqual(usage_url_homes({"a.py": "https://api.anthropic.com/v1/messages"}),
                         [], "只要 host 相同就命中 ⇒ 判準寬到會把訊息 API 也算成取數端點")
        self.assertEqual(usage_url_homes({}), [],
                         "空掃描面必須回空清單（由上一支測試的下限斷言 fail-loud，"
                         "不在本純函式裡代為決定）")


# ═══════════════════════════════════════════════════════════════════════════
# DEF-200-200：一個「已過期」述詞供四層共用，且它必須**分流兩義**
# 立案實測（四層今日皆複驗成立）＝本輪交付報告；判準的理由逐條寫在方法名與一行摘要。
# ═══════════════════════════════════════════════════════════════════════════
def _past_cache(tmp: Path, reset_offset_s: float, age_s: float = 60.0) -> Path:
    """一份**未過 TTL**（age < 180s）但該軸 reset 已在過去的合成快取。"""
    path = tmp / "autosdd_quota.json"
    path.write_text(json.dumps({
        "schema": QG.quota_schema(),
        "measured_at": (NOW - timedelta(seconds=age_s)).isoformat(),
        "axes": [{"kind": "five_hour", "pct": 97.0,
                  "resets_at": (NOW + timedelta(seconds=reset_offset_s)).isoformat()}]}),
        encoding="utf-8", newline="\n")
    return path


class TestDef200200ExpiryPredicate(unittest.TestCase):
    """四層共用一個述詞；「時刻已過去」與「時鐘歪了」必須是兩個**不同**的回答。"""

    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp(prefix="quotapolicy_"))
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def test_a_rolled_over_window_and_a_skewed_clock_are_different_answers(self) -> None:
        """②：量測**之後**才到期＝翻頁（重量）；量測**之前**就到期＝鐘不一致（校時）。
        兩者共用一個字面時，operator 會被指向一個沒壞的子系統（本缺陷 ② 的病灶）。"""
        past = at(-5)
        rolled = W.expiry_of(past, NOW, at(-10))
        skewed = W.expiry_of(past, NOW, NOW.isoformat())
        self.assertEqual((rolled[1], skewed[1]), (W.EXPIRY_ELAPSED, W.EXPIRY_SKEW))
        self.assertNotEqual(rolled[1], skewed[1], "兩義共用一個字面 ⇒ 只是把 bug 集中一處")
        self.assertLess(rolled[0], 0.0, "負號被夾掉 ⇒ 下游 horizon 的負值分支變死碼")
        self.assertEqual(W.expiry_of(past, NOW)[1], W.EXPIRY_ELAPSED,
                         "沒有參考時刻卻指控時鐘 ⇒ 無證據的歸因，正是 ② 的形態")
        self.assertEqual([W.expiry_of(x, NOW, NOW.isoformat())[1]
                          for x in (at(5), None, "", "2026-13-99")],
                         [W.EXPIRY_FUTURE, W.EXPIRY_MISSING, W.EXPIRY_MISSING, W.EXPIRY_BAD],
                         "未到期／缺席／解不出被併進『已過期』⇒ 述詞失去鑑別力")
        self.assertEqual([W.expired(n) for n in (W.EXPIRY_ELAPSED, W.EXPIRY_SKEW,
                                                 W.EXPIRY_FUTURE, W.EXPIRY_MISSING)],
                         [True, True, False, False])

    def test_the_predicate_has_exactly_one_home_and_takes_an_injected_now(self) -> None:
        """述詞只有一個家（`quota_policy` 的 note 常數轉引它），且 `now` 必須注入。"""
        self.assertEqual((Q.NOTE_SKEW, Q.NOTE_ELAPSED, Q.NOTE_MISSING, Q.NOTE_BAD),
                         (W.EXPIRY_SKEW, W.EXPIRY_ELAPSED, W.EXPIRY_MISSING, W.EXPIRY_BAD))
        self.assertEqual(Q._delta_minutes(at(-5), NOW, at(-10))[1], W.EXPIRY_ELAPSED,
                         "判讀層沒有走共用述詞 ⇒ 又是第二個家")
        self.assertIs(inspect.signature(W.expiry_of).parameters["now"].default,
                      inspect.Parameter.empty,
                      "`now` 有預設值 ⇒ 生產碼會偷偷去讀掛鐘，測試就注入不了時間")
        with self.assertRaises(ValueError):   # naive now 相減跨 DST 會靜默差一小時
            W.expiry_of(at(-5), NOW.replace(tzinfo=None))

    def test_a_reading_whose_window_already_rolled_over_is_not_taken_as_current(self) -> None:
        """①：cache age 60s < TTL 180s **但**該軸 reset 已過去 ⇒ 不得把死窗 97% 當現值。
        對照組（reset 在未來）必須照樣可用，否則這道降級把好讀數也一起吃掉。"""
        dead = QG.read_quota(NOW, _past_cache(self.tmp, -30.0))
        self.assertFalse(dead.usable(), "跨窗的 97% 被當現值 ⇒ 憑死窗值判 halt")
        self.assertEqual(dead.source, "expired-window")
        self.assertNotEqual(dead.source, "stale-cache",
                            "與『太舊』共用字面 ⇒ 兩者要求 operator 做的事不同卻分不出")
        self.assertIn("已過去", dead.reason)
        live = QG.read_quota(NOW, _past_cache(self.tmp, 3600.0))
        self.assertTrue(live.usable(), "reset 在未來的讀數也被降級 ⇒ 判準寬到無法工作")
        self.assertEqual(live.axes[0].pct, 97.0)

    def test_the_presentation_layer_never_calls_a_past_moment_soon_self_releasing(self) -> None:
        """③：已過去的時刻不得播報成「很快就會自己解除」——那句話的方向是**叫人繼續等**
        一個不會發生的事件（DEF-200-044 無做工空轉同形）。未來的時刻必須照樣說得出來。"""
        def _line(reset_min: float, measured_min: float) -> str:
            state = Q.QuotaState((Q.Axis("five_hour", 97.0, at(reset_min)),),
                                 at(measured_min), "test")
            return QM.throttle_horizon_line(Q.decide(state, NOW, P), NOW, at(measured_min))
        rolled, skewed, future = _line(-5, -10), _line(-5, 0), _line(20, 0)
        for label, line in (("翻頁", rolled), ("偏移", skewed)):
            self.assertNotIn("很快就會自己解除", line, f"{label}：對死掉的時刻說它快好了")
            self.assertNotIn("6 小時內", line, f"{label}：把已過去的時刻算成還有 6 小時")
        self.assertIn("已經過去", rolled)
        self.assertIn("校時", skewed)
        self.assertNotEqual(rolled, skewed, "兩義在畫面上同形 ⇒ 分流沒有到達呈現層")
        self.assertIn("很快就會自己解除", future,
                      "未來的時刻也不說了 ⇒ 本鎖只是把那句話刪掉，不是分得出兩件事")

    def test_row_of_persists_resets_at_and_old_rows_without_it_still_read(self) -> None:
        """④（①②③ 的前提）：落款要記下逐軸 `resets_at`；缺這一鍵的舊列仍可讀成空 dict。
        時間戳一律**原字串**寫下（naive 本地時間戳跨 DST 相減會靜默差一小時）。"""
        raw = at(-5)
        # 兩條**窗長不同**的軸是 `rows_from_jsonl` 收列的既有前提（單軸列本來就會被略過）。
        new = W.row_of(NOW.isoformat(), (("five_hour", 97.0), ("seven_day", 30.0)), 0,
                       ("five_hour",), resets=(("five_hour", raw), ("spend", None)))
        self.assertEqual(json.loads(new)["resets_at"], {"five_hour": raw, "spend": None},
                         "④ 沒落欄位 ⇒ ①②③ 三層事後結構上無資料可驗")
        old = ('{"fp": [], "live": 0, "pct": {"five_hour": 1.0, "seven_day": 20.0}, '
               '"ts": "2026-08-01T00:00:00+08:00"}\n')
        self.assertEqual(W.resets_from_jsonl(old), {"2026-08-01T00:00:00+08:00": {}},
                         "缺欄位的舊列整批變無效／炸掉 ⇒ 既有 quota_burn.jsonl 報廢")
        self.assertEqual(W.resets_from_jsonl(new)[NOW.isoformat()]["five_hour"], raw)
        self.assertEqual(len(W.rows_from_jsonl(old + new)), 2,
                         "新欄位讓既有取數層讀不到列 ⇒ 換算比樣本池被清空")

    def test_record_burn_actually_writes_the_axis_resets_at(self) -> None:
        """④ 的接線半：純函式落得下欄位，但生產呼叫端沒帶＝欄位永遠是空的。"""
        ledger = self.tmp / "quota_burn.jsonl"
        with mock.patch.object(QG, "burn_ledger_path", lambda: ledger):
            self.assertTrue(QG.record_burn(Q.QuotaState(
                (Q.Axis("five_hour", 40.0, at(30)), Q.Axis("seven_day", 30.0, at(9000))),
                NOW.isoformat(), "cache"), 0))
        written = json.loads(ledger.read_text(encoding="utf-8").splitlines()[-1])
        self.assertEqual(written["resets_at"], {"five_hour": at(30), "seven_day": at(9000)},
                         "`record_burn` 沒把 resets_at 餵進 `row_of` ⇒ ④ 只是形式上落地")


class TestDef200244GateExclusionIsObservable(unittest.TestCase):
    """PRD §4.2.2-b (4c)（v2.1.14；`DEF-200-244` 方向 B）：gate 聚合面排除 FALLBACK／
    未命中 MODEL_SCOPED 軸是設計內例外（R89／R98），實作義務只有一條＝**可觀測**——
    `Decision.reason` 帶 `gate_excluded=<kind+kind>`。band／cap／rec 一個位元不變由對照組釘住。
    """

    def test_a_fallback_axis_leaves_a_trace_and_changes_nothing_else(self) -> None:
        base = Q.decide(state(("session", 20, 60)), NOW, P)
        with_spend = Q.decide(state(("session", 20, 60), ("spend", 90, None)), NOW, P)
        self.assertIn("gate_excluded=spend", with_spend.reason)
        self.assertNotIn("gate_excluded", base.reason, "沒有排除就不得寫「被排除」")
        for field in ("cap", "recommended_fanout", "band"):
            self.assertEqual(getattr(base, field), getattr(with_spend, field),
                             f"(4c) 只補痕跡，{field} 不得因保險軸而變")

    def test_when_every_axis_is_fallback_the_gate_falls_back_and_writes_no_trace(self) -> None:
        """`gate = gate_list or readings` 的 fail-safe：全部被排除 ⇒ 退回全部參與 ⇒ 等於沒排除。"""
        d = Q.decide(state(("spend", 90, None), ("extra_usage", 10, None)), NOW, P)
        self.assertNotIn("gate_excluded", d.reason, "fallback 觸發時寫「被排除」與事實不符")

    def test_an_unmatched_model_scoped_axis_is_named_next_to_the_model_note(self) -> None:
        scoped = Q.Axis("weekly_scoped", 30.0, at(8000), scope_model="Fable")
        st = Q.QuotaState((axis("session", 20, 60), scoped), NOW.isoformat(), "endpoint")
        d = Q.decide(st, NOW, P, active_model="Sonnet")
        self.assertIn(Q.NOTE_MODEL_EXCLUDED, d.reason)
        self.assertIn("gate_excluded=weekly_scoped", d.reason)
        hit = Q.decide(st, NOW, P, active_model="Fable")
        self.assertNotIn("gate_excluded", hit.reason, "命中的模型軸有進 gate ⇒ 沒有排除")

    def test_excluded_kinds_are_deduplicated_and_sorted(self) -> None:
        d = Q.decide(state(("session", 20, 60), ("spend", 90, None), ("spend", 91, None),
                           ("extra_usage", 5, None)), NOW, P)
        self.assertIn("gate_excluded=extra_usage+spend", d.reason)


class TestDef200243InheritedWindowMayOnlyTighten(unittest.TestCase):
    """`DEF-200-243` 方向 B（R121 裁決；R126 四方修正 round-label-ok）：`windows()` 鄰軸繼承來的
    窗長對**自身文法解不出**的軸只准讓 horizon 更緊——與 window=None 的完整 `effective_horizon()`
    取 `tightest`。四方以真函式實測否決「純絕對門檻」：那會把 session（繼承 300）在剩
    (150, 360] 分整段由 far 放寬成 mid（每個 5 小時窗的後半、任何水位），再經 `_pace_of()`
    的 `max()` 外溢成全域 rec 翻倍，並牴觸 R110 Q9(i) 接受的 A2=4 round-label-ok。本類三支：缺陷本體
    （spend）修好、session 逐位元不變（掃描式）、攤提仍吃繼承值。
    """

    def _horizon_of(self, decision: Q.Decision, kind: str) -> str:
        return next(r.horizon for r in decision.per_axis if r.axis.kind == kind)

    def test_spend_inheriting_a_week_window_no_longer_accelerates(self) -> None:
        """修憲檔 §8-11 首例：spend 剩 504 分、無鄰軸 ⇒ far；加同 `resets_at` 的 `weekly_all`
        ⇒ 改前繼承 10080 分窗翻成 near（rec 4→16），改後仍 far，rec 不得變大。"""
        alone = Q.decide(state(("spend", 10, 504)), NOW, P)
        paired = Q.decide(state(("spend", 10, 504), ("weekly_all", 10, 504)), NOW, P)
        self.assertEqual(self._horizon_of(alone, "spend"), Q.AXIS_FAR)
        self.assertEqual(self._horizon_of(paired, "spend"), Q.AXIS_FAR,
                         "繼承來的週窗讓 spend 加速 ⇒ DEF-200-243 缺陷本體仍在")
        # 🔴 rec 不是本案的觀測面：`weekly_all` 剩 504 分（自己的文法窗 10080 ⇒ near 門檻 1008）
        # 本來就合法加速（rec 16），與 spend 無關。本案關的是「spend 自己不得因繼承而加速」——
        # 有牙的斷言是 spend 的 horizon（舊碼給 near），以及 spend 的乘數不得高於鄰軸單獨時的節奏。
        neighbour_only = Q.decide(state(("weekly_all", 10, 504)), NOW, P)
        self.assertEqual(paired.recommended_fanout, neighbour_only.recommended_fanout,
                         "spend 靠繼承窗長替全域節奏加碼 ⇒ 通道 B 未關")
        self.assertEqual(Q._mult(self._horizon_of(paired, "spend"), P), P.pace_far)
        # 程式碼複審（SD）抓到：只覆寫 horizon 會留下「far ＋ burn-thrifty」自相矛盾的 note。
        spend_note = next(r.note for r in paired.per_axis if r.axis.kind == "spend")
        self.assertNotIn(W.NOTE_THRIFTY, spend_note,
                         "被絕對門檻壓回 far 的軸不得仍掛「省著點可放寬」的 burn note")

    def test_session_classification_is_bit_for_bit_unchanged(self) -> None:
        """🔴 四方點名的那個軸：session 與 five_hour 同 reset（繼承 300），掃 minutes∈[5,300]
        × pct 跨 burn_step 三支路徑，horizon 必須與「今天」（用繼承窗 300 跑完整
        `effective_horizon`）逐位元相同——尤其 (150, 300] 這一半不得由 far 變 mid。"""
        for minutes in range(5, 301, 5):
            for pct in (0, 20, 50, 80, 95):
                d = Q.decide(state(("session", pct, minutes), ("five_hour", pct, minutes)), NOW, P)
                expected = W.effective_horizon(float(pct), float(minutes), 300.0,
                                               P.accel_window_minutes, P.far_horizon_minutes,
                                               P.pace_ceiling)[0]
                self.assertEqual(self._horizon_of(d, "session"), expected,
                                 f"session@{minutes}min/{pct}% 與今天不同 ⇒ 放寬或收緊都不對")
                self.assertEqual(self._horizon_of(d, "five_hour"), expected,
                                 "文法解得出的軸不得被本修法碰到")

    def test_amortization_still_sees_the_inherited_window(self) -> None:
        """只拆 horizon 這一條通道：跨窗攤提（速率軸／總量軸分類）仍吃繼承後的窗長。"""
        d = Q.decide(state(("session", 60, 120), ("five_hour", 60, 120), ("weekly_all", 50, 8000)),
                     NOW, P, ratio=1.0)
        self.assertIsNotNone(d.amort, "三軸含短窗與長窗卻算不出攤提 ⇒ 攤提通道被本修法弄壞")
        self.assertEqual(d.amort.rate_window, 300.0, "速率軸窗長不再是繼承後的 300 ⇒ 攤提也被拆了")


#: HEAD 的 rec 表（band × horizon）：W1 只准收緊 cap、一格 rec 都不准動（歷史快照常數）。
_REC_SNAPSHOT = {
    Q.BAND_FREE: (16, 8, 4, 4), Q.BAND_NOTICE: (8, 4, 2, 2),
    Q.BAND_CONVERGE: (4, 2, 1, 1), Q.BAND_PREPARE: (2, 1, 1, 1), Q.BAND_HALT: (0, 0, 0, 0)}
_HORIZONS = (Q.AXIS_NEAR, Q.AXIS_MID, Q.AXIS_FAR, Q.AXIS_NONE)


class TestDef200198CapIsABrakeNotAnAccelerator(unittest.TestCase):
    """`DEF-200-198`（M198-1）：加速乘數只准作用在 rec，不得抬高 cap——notice×near 此前
    8×2.0＝16＝`max_fanout`，結構上擋不了任何扇出。cap 隨 horizon 單調不增（near==mid 是新
    設計），rec 的 near>mid>far 三值與錨點①（free×near rec 16）一格不動。"""

    def test_no_cell_caps_at_max_fanout_and_rec_is_unchanged(self) -> None:
        for band, recs in _REC_SNAPSHOT.items():
            for horizon, want_rec in zip(_HORIZONS, recs, strict=True):
                with self.subTest(band=band, horizon=horizon):
                    cap = Q._cap_for(band, horizon, P)
                    self.assertTrue(cap is None or cap < P.max_fanout,
                                    f"cap={cap} 等於 max_fanout={P.max_fanout} ⇒ 擋不了任何扇出")
                    if cap is not None and band != Q.BAND_HALT:
                        self.assertLessEqual(cap, Q._base_cap(band, P),
                                             "cap 被加速乘數抬過 base ⇒ 煞車被抹掉")
                    self.assertEqual(Q._rec_for(band, horizon, P), want_rec,
                                     "rec 不得因 cap 夾層而變（W1 只動 cap）")

    def test_the_cap_still_depends_on_the_horizon_only_downward(self) -> None:
        """cap 仍是 horizon 的函式（far 嚴格小於 mid），只是 near 不再放寬到 mid 之上。"""
        for band in (Q.BAND_NOTICE, Q.BAND_CONVERGE, Q.BAND_PREPARE):
            near, mid, far, none = (Q._cap_for(band, h, P) for h in _HORIZONS)
            self.assertEqual(near, mid, f"{band}: near 的 cap 不得高於 mid")
            self.assertGreater(mid, far, f"{band}: far 必須比 mid 更緊（cap 仍是期程的函式）")
            self.assertEqual(far, none)

    def test_the_helm_anchor_one_free_near_is_untouched(self) -> None:
        """錨點①「剩 30Min 就 Reset、還有 100% 沒用 ⇒ 加速」住在 free 帶：cap None、rec 16。"""
        self.assertIsNone(Q._cap_for(Q.BAND_FREE, Q.AXIS_NEAR, P))
        self.assertEqual(Q._rec_for(Q.BAND_FREE, Q.AXIS_NEAR, P), P.max_fanout)
        d = Q.decide(state(("session", 0, 30)), NOW, P)
        self.assertEqual((d.cap, d.recommended_fanout), (None, 16))

    def test_an_env_knob_can_still_push_a_cell_back_to_max_fanout_and_that_is_the_second_arm(
            self) -> None:
        """出廠值下 cap==max_fanout 不可達，但 `AUTOSDD_QUOTA_CAP_NOTICE=16` 把它推回可達——
        所以 `pace_line` 的第二臂判準不是死碼（cbg 側釘措辭）；本格只釘「可達」這個前提。"""
        policy, problems = Q.load_policy({"AUTOSDD_QUOTA_CAP_NOTICE": "16"})
        self.assertEqual(problems, [])
        self.assertEqual(Q._cap_for(Q.BAND_NOTICE, Q.AXIS_MID, policy), policy.max_fanout)

    def test_the_factory_pace_far_is_untouched_by_the_pacing_batch(self) -> None:
        """DEF-200-199 的已否決方向（動 `pace_far` 會同時鬆掉週軸）：出廠值逐字釘死。
        此前只有 `_mult(far)==P.pace_far`（引用而非字面）一鎖，改 0.75 時全綠。"""
        self.assertEqual(Q.DEFAULT_POLICY.pace_far, 0.5)
        spec = next(s for s in Q.ENV_SPEC if s.name == "AUTOSDD_QUOTA_PACE_FAR")
        self.assertEqual(spec.default, 0.5)


class TestDef200197RateLimitIsUnmeasuredAndSyntheticReadingsAreNamed(unittest.TestCase):
    """`DEF-200-197`（M197-1／E3）：429 是遙測端點的限流、不是模型額度——走「量不到」而不是
    「量到 100%」的地板讀數；repo 自己合成的讀數（逐字稿地板）note 說 `synthetic-reading`，
    不再冒充伺服器吐出的陌生桶（`unknown-kind`）。判別以 provenance（`via`），不是 kind 清單。"""

    def _floor_state(self, via: str) -> Q.QuotaState:
        floor = Q.Axis(kind="quota_session", pct=100.0, resets_at=at(60), via=via)
        return Q.QuotaState((floor,), NOW.isoformat(), "transcript-floor", "transcript-floor")

    def test_the_429_reason_is_registered_as_unmeasurable_and_the_floor_shape_is_gone(self) -> None:
        self.assertEqual(M.REASON_RATE_LIMITED_UNMEASURED, "http-429-unmeasured")
        self.assertIn(M.REASON_RATE_LIMITED_UNMEASURED, _UNMEASURABLE_REASONS)
        for gone in ("REASON_RATE_LIMITED", "rate_limited_reading"):
            self.assertFalse(hasattr(M, gone), f"{gone} 還在 ⇒ 429 又有機會被轉譯成量到 100%")

    def test_the_transcript_floor_axis_says_synthetic_and_not_unknown_kind(self) -> None:
        note = Q.decide(self._floor_state("transcript-floor"), NOW, P).per_axis[0].note
        self.assertIn(Q.NOTE_SYNTHETIC, note)
        self.assertNotIn(Q.NOTE_UNKNOWN, note, "repo 自己合成的軸被說成伺服器吐出的陌生桶")

    def test_the_literal_and_the_member_set_are_named(self) -> None:
        self.assertEqual(Q.NOTE_SYNTHETIC, "synthetic-reading")
        self.assertEqual(Q.SYNTHETIC_VIA, frozenset({"transcript-floor"}))

    def test_a_server_axis_of_the_same_unknown_kind_still_says_unknown_kind(self) -> None:
        """對照組：判別看 provenance——同一個 kind 由伺服器端點吐出時仍是 `unknown-kind`。"""
        note = Q.decide(self._floor_state("limits[].percent"), NOW, P).per_axis[0].note
        self.assertIn(Q.NOTE_UNKNOWN, note)
        self.assertNotIn(Q.NOTE_SYNTHETIC, note)

    def test_the_synthetic_note_classifies_nothing_and_leaves_the_fingerprint_alone(self) -> None:
        """B17：只動 note 字面一面——band／cap／rec／binding 與指紋一個位元都不變。"""
        floor = Q.decide(self._floor_state("transcript-floor"), NOW, P)
        server = Q.decide(self._floor_state("limits[].percent"), NOW, P)
        for field in ("cap", "recommended_fanout", "band"):
            self.assertEqual(getattr(floor, field), getattr(server, field), field)
        self.assertEqual(floor.binding.kind, server.binding.kind)
        self.assertNotIn("quota_session", Q.KNOWN_KINDS, "自造讀數的 kind 不得收進 KNOWN_KINDS")
        with mock.patch.object(QG, "note_degraded", return_value=""):
            self.assertEqual(QG.core_signature(self._floor_state("transcript-floor")),
                             QG.core_signature(self._floor_state("limits[].percent")))

    def test_the_production_floor_stamps_a_via_that_the_set_knows(self) -> None:
        """兩個家對得上：`quota_floor_reading` 蓋的 `via` 必須在 `SYNTHETIC_VIA` 裡。"""
        with tempfile.TemporaryDirectory() as tmp:
            transcript = Path(tmp) / "s.jsonl"
            ok = {"type": "assistant", "timestamp": "2026-08-07T18:00:00Z",
                  "message": {"model": "claude-opus-5", "usage": {"input_tokens": 5}}}
            hit = {"type": "assistant", "timestamp": "2026-08-07T18:36:53Z",
                   "message": {"model": "<synthetic>", "content": [
                       {"text": "You've hit your session limit \u00b7 resets 9am (Asia/Taipei)"}]}}
            transcript.write_text(json.dumps(ok) + "\n" + json.dumps(hit) + "\n",
                                  encoding="utf-8", newline="\n")
            floor = QG.quota_floor_reading({"transcript_path": str(transcript)}, NOW)
        self.assertIsNotNone(floor, "前提不成立：地板夾具沒有被判成未復原的撞線")
        self.assertTrue(floor.axes and all(a.via in Q.SYNTHETIC_VIA for a in floor.axes))


class TestDef200198TWrapMustFinishGuard(unittest.TestCase):
    """`DEF-200-198` 拆殘（T_WRAP；PRD 增補檔 §5.3）：剩餘分鐘低於 `wrap_minutes`（出廠＝一個扇出
    視窗 5 分）⇒ 建議派工數收到 `cap_prepare`、reason 具名 `must-finish`；cap 與 band 一格不動
    （本段治的是「派了也做不完」，不是「額度不夠」）。只看進 cap 聚合的軸，排除已過期（elapsed）
    與鐘偏移（clock-skew）的軸——它們的分鐘數被夾成 0，不是「真的剩 0 分鐘」。"""

    def _decide(self, *specs, **kw) -> Q.Decision:
        return Q.decide(state(*specs), NOW, kw.pop("policy", P), **kw)

    def test_the_factory_wrap_equals_the_fanout_window_and_has_a_floor(self) -> None:
        """policy 不得 import gate，故以對等測試釘出廠值＝`FANOUT_WINDOW_SECONDS/60`。"""
        self.assertEqual(Q.Policy().wrap_minutes * 60, QG.FANOUT_WINDOW_SECONDS)
        spec = next(s for s in Q.ENV_SPEC if s.name == "AUTOSDD_QUOTA_WRAP_MINUTES")
        self.assertEqual((spec.attr, spec.default, spec.lo), ("wrap_minutes", 5.0, 2.0))
        self.assertIn("AUTOSDD_QUOTA_WRAP_MINUTES", Q.render_env_example())

    def test_crossing_the_wrap_line_caps_the_recommendation_but_never_the_cap(self) -> None:
        """掃過 `wrap_minutes` 兩側與邊界：越線 ⇒ rec≤cap_prepare＋reason 具名，cap／band 不動。"""
        wrap = P.wrap_minutes
        for pct in (0, 55, 75):
            inside = self._decide(("session", pct, wrap - 0.01))
            edge = self._decide(("session", pct, wrap))
            outside = self._decide(("session", pct, wrap + 0.01))
            with self.subTest(pct=pct):
                self.assertLessEqual(inside.recommended_fanout, P.cap_prepare)
                self.assertIn(Q.NOTE_MUST_FINISH, inside.reason.split(","))
                self.assertEqual((inside.cap, inside.band), (outside.cap, outside.band),
                                 "must-finish 動到了 cap 或 band（它只准動 rec）")
                self.assertEqual((edge.cap, edge.band), (outside.cap, outside.band))
                for clear in (edge, outside):
                    self.assertNotIn(Q.NOTE_MUST_FINISH, clear.reason.split(","),
                                     "邊界值（剛好等於 wrap）不屬收尾帶：判準是嚴格小於")
        # 越線真的壓低了建議值（不是本來就不高）：free 帶 near 的 rec 是 16。
        self.assertEqual(self._decide(("session", 0, wrap + 0.01)).recommended_fanout, 16)
        self.assertEqual(self._decide(("session", 0, wrap - 0.01)).recommended_fanout,
                         P.cap_prepare)

    def test_zero_minutes_left_is_not_a_halt_and_still_recommends_at_least_one(self) -> None:
        """P15：`T_rem=0`（resets_at 恰等於現在、未過期）非 halt ⇒ rec 落在 [1, cap_prepare]；
        下界不得是 0（禁止靜默鎖死）。"""
        for pct in (0, 75, 90):
            d = self._decide(("session", pct, 0))
            with self.subTest(pct=pct):
                self.assertNotEqual(d.band, Q.BAND_HALT)
                self.assertGreaterEqual(d.recommended_fanout, 1)
                self.assertLessEqual(d.recommended_fanout, P.cap_prepare)
                self.assertIn(Q.NOTE_MUST_FINISH, d.reason.split(","))
        # 程式性構造（env 的下界是 1）：收尾保留段也不得把非 halt 鎖死。
        weird = self._decide(("session", 40, 0), policy=Q.Policy(cap_prepare=0))
        self.assertGreaterEqual(weird.recommended_fanout, 1)

    def test_the_smallest_remaining_gate_axis_decides(self) -> None:
        near = self._decide(("session", 0, 3), ("weekly_all", 20, 8640))
        far = self._decide(("session", 0, 120), ("weekly_all", 20, 8640))
        self.assertIn(Q.NOTE_MUST_FINISH, near.reason.split(","))
        self.assertNotIn(Q.NOTE_MUST_FINISH, far.reason.split(","))

    def test_an_axis_that_is_not_really_ending_does_not_trigger(self) -> None:
        """四個不觸發格：鐘偏移／已翻頁（分鐘被夾 0）、無期程、保險軸與別家模型軸（不進 gate）。"""
        skewed = self._decide(("session", 0, -5))                   # reset 在量測前就已過去
        elapsed = Q.decide(Q.QuotaState((Q.Axis("session", 0.0, at(-2)),),
                                        (NOW - timedelta(minutes=10)).isoformat(), "endpoint"),
                           NOW, P)                                   # 量測後才翻頁
        no_horizon = self._decide(("weekly_all", 20, None))
        insurance = self._decide(("session", 0, 120), ("spend", 90, 3))
        scoped = Q.Axis("weekly_scoped", 30.0, at(3), scope_model="Fable")
        scoped_st = Q.QuotaState((axis("session", 0, 120), scoped), NOW.isoformat(), "endpoint")
        other_model = Q.decide(scoped_st, NOW, P, active_model="Sonnet")
        for label, d, minutes_clamped in (("鐘偏移", skewed, True), ("已翻頁", elapsed, True),
                                          ("無期程", no_horizon, False),
                                          ("保險軸", insurance, False),
                                          ("別家模型軸", other_model, False)):
            with self.subTest(label):
                self.assertNotIn(Q.NOTE_MUST_FINISH, d.reason.split(","))
        self.assertEqual(next(r.minutes for r in skewed.per_axis), 0.0, "前提：偏移軸分鐘被夾 0")
        self.assertEqual(next(r.minutes for r in elapsed.per_axis), 0.0, "前提：翻頁軸分鐘被夾 0")
        # 對照組：命中的模型軸（進 gate）剩 3 分鐘就是真的在收尾。
        hit = Q.decide(scoped_st, NOW, P, active_model="Fable")
        self.assertIn(Q.NOTE_MUST_FINISH, hit.reason.split(","))

    def test_the_wrap_knob_is_tunable_and_must_stay_below_the_accel_window(self) -> None:
        """env 鍵接通 `Policy`；且必須 < accel_window（否則整個 near 帶都成收尾帶＝錨點①消失）。"""
        policy, problems = Q.load_policy({"AUTOSDD_QUOTA_WRAP_MINUTES": "10"})
        self.assertEqual((problems, policy.wrap_minutes), ([], 10.0))
        self.assertIn(Q.NOTE_MUST_FINISH,
                      self._decide(("session", 0, 8), policy=policy).reason.split(","))
        self.assertNotIn(Q.NOTE_MUST_FINISH, self._decide(("session", 0, 8)).reason.split(","))
        for raw in ("30", "45"):          # == accel_window（30）與其上
            bad, problems = Q.load_policy({"AUTOSDD_QUOTA_WRAP_MINUTES": raw})
            with self.subTest(raw=raw):
                self.assertTrue(any("wrap_minutes" in x for x in problems), problems)
                self.assertEqual(bad, Q.DEFAULT_POLICY, "壞設定必須整組退回預設")
        floor, problems = Q.load_policy({"AUTOSDD_QUOTA_WRAP_MINUTES": "1"})
        self.assertTrue(problems, "低於下界 2 被靜默接受")
        self.assertEqual(floor.wrap_minutes, P.wrap_minutes)


# ═══════════════════════════════════════════════════════════════════════════
# DEF-200-199（L1-γ）：rec 的跨軸聚合——稀缺度與節奏同軸；唯有近期程加速（pace>1）沿用 base×pace
# ═══════════════════════════════════════════════════════════════════════════
#: 4 個非 halt band × 4 horizon ＝ 16 格；三軸全笛卡兒積＝ 4096 組（只斷言方向與非空，不凍導出數）。
_G_CELLS = [(b, h) for b in (Q.BAND_FREE, Q.BAND_NOTICE, Q.BAND_CONVERGE, Q.BAND_PREPARE)
            for h in _HORIZONS]
#: 出廠值之外再掃兩組合法 Policy：出廠值下 cap 恰為 rec 的兩倍，加速臂取 min／max 的 base 輸出相同，
#: 只掃出廠值會讓這類改動隱形。
_G_POLICIES = (P, Q.Policy(pace_near=1.5, pace_far=0.5),
               Q.Policy(cap_notice=6, cap_converge=3, cap_prepare=1, pace_near=3.0, pace_far=0.25))


def _g_gate(trio, pol=P) -> tuple:
    """(band, horizon)×3 ⇒ 三條注入讀數（kind 非保險軸／非分軌＝全進 gate；cap 取生產值）。"""
    return tuple(Q.AxisReading(Q.Axis(f"k{i}", 0.0, None), b, h, Q._cap_for(b, h, pol),
                               Q._rec_for(b, h, pol), None, "") for i, (b, h) in enumerate(trio))


def _g_decide(gate: tuple, pol=P) -> Q.Decision:
    """真 `decide()`：只把 `axes_of` 換成注入讀數——gate／binding／rec 聚合與收尾段全是生產碼。"""
    st = Q.QuotaState(tuple(r.axis for r in gate), NOW.isoformat(), "endpoint")
    with mock.patch.object(Q, "axes_of", return_value=gate):
        return Q.decide(st, NOW, pol)


def _g_veto(gate) -> bool:
    return any(r.horizon == Q.AXIS_NONE and r.cap is not None for r in gate)


def _g_pace(gate, pol=P) -> float:
    """凍結的舊 pace 律：最短期程那一軸的乘數；期程不明且真的在煞車的軸一票否決（夾 1.0）。"""
    fastest = max(Q._mult(r.horizon, pol) for r in gate)
    return min(1.0, fastest) if _g_veto(gate) else fastest


def _g_today(gate, pol=P) -> int:
    """凍結的舊聚合律＝修前的 `decide()`：base 取最緊稀缺度、乘最短期程乘數、夾 binding cap。"""
    caps = [r.cap for r in gate if r.cap is not None]
    base = min(Q._base_rec(r.band, pol) for r in gate)
    return Q._bound(Q._clamp(int(base * _g_pace(gate, pol)), pol), min(caps) if caps else None)


def _g_per_axis_min(gate, veto_clamp: bool = True, pol=P) -> int:
    """逐軸 `_rec_for` 取 min；否決在場時近期程軸只准當 mid（乘數夾 1.0）＝施工圖 L1 原文的聚合。"""
    veto = veto_clamp and _g_veto(gate)
    return min(Q._rec_for(r.band, Q.AXIS_MID if veto and r.horizon == Q.AXIS_NEAR else r.horizon,
                          pol) for r in gate)


def g_direction_problems(rec_fn, pol=P) -> list[str]:
    """判準本體（PRD 增補檔 §7 P8 ＋錨點①一格）：4096 組對舊聚合律——① 放寬（new>old）組數 == 0；
    ② 收緊組數 > 0；③ 舊律在近期程加速（pace>1）的組，新律必須逐格等於舊律。`rec_fn(gate, pol)`。"""
    loosened = tightened = squeezed = 0
    for trio in itertools.product(_G_CELLS, repeat=3):
        gate = _g_gate(trio, pol)
        old, new = _g_today(gate, pol), rec_fn(gate, pol)
        loosened += new > old
        tightened += new < old
        squeezed += _g_pace(gate, pol) > 1.0 and new != old
    problems = []
    if loosened:
        problems.append(f"對舊聚合律放寬 {loosened} 組（方向鎖：必須 0）")
    if not tightened:
        problems.append("收緊組數為 0：同軸聚合什麼都沒治（A／A2 反向原封不動）")
    if squeezed:
        problems.append(f"錨點①被壓：{squeezed} 組近期程加速（pace>1）被改判")
    return problems


class TestDef200199RecFollowsOneAxisUnlessANearAxisAccelerates(unittest.TestCase):
    """`DEF-200-199`（L1-γ）：此前 rec 的稀缺度（base）與節奏（pace）可來自兩條不相干的軸，週軸
    在自己窗裡的位置就讓 rec 4→8（A／A2）。γ＝無近期程加速時逐軸取 min（同軸；否決夾層保留）；
    近期程加速（pace>1）時沿用 base×pace——錨點①在多軸下不得被長窗軸吃掉（L1 原文會讓
    helm-anchor 由 (16,16) 變 (16,4)）。已知殘餘：近期程臂仍是兩軸乘積，見施工圖增補註記。"""

    def test_p8_the_real_decide_never_loosens_tightens_somewhere_and_keeps_the_anchor(self) -> None:
        for pol in _G_POLICIES:
            with self.subTest(pace_near=pol.pace_near, cap_prepare=pol.cap_prepare):
                self.assertEqual(g_direction_problems(
                    lambda g, pl: _g_decide(g, pl).recommended_fanout, pol), [])

    def test_p8_red_dropping_the_veto_clamp_loosens_something(self) -> None:
        """注入：逐軸 min 但拿掉 `AXIS_NONE` 否決夾層 ⇒ 必有組放寬（施工圖引的反例同形）。"""
        problems = g_direction_problems(lambda g, pl: _g_per_axis_min(g, False, pl))
        self.assertTrue(any("放寬" in x for x in problems), problems)

    def test_p8_red_reverting_to_the_cross_axis_law_tightens_nothing(self) -> None:
        """注入：退回跨軸 base×pace（舊律）⇒ 收緊組數 0 ⇒ 判準必紅（它不是只會對新律說綠）。"""
        problems = g_direction_problems(_g_today)
        self.assertTrue(any("收緊組數為 0" in x for x in problems), problems)

    def test_p8_red_l1_original_squeezes_the_near_anchor_and_only_that(self) -> None:
        """注入：L1 原文（逐軸 min、不分近期程）——不放寬、有收緊，唯獨近期程加速的組被壓 ⇒ 只有錨點①
        那一條轉紅。這是 γ 與 L1 原文的唯一分野，也是第三條判準不是廢話的證據。"""
        problems = g_direction_problems(lambda g, pl: _g_per_axis_min(g, True, pl))
        self.assertEqual(len(problems), 1, problems)
        self.assertIn("錨點①被壓", problems[0])

    def test_p9_the_rec_is_one_axes_own_output_unless_a_near_axis_accelerates(self) -> None:
        """放寬後的 P9（增補檔 §7 原式要求 rec 恆為單軸自洽輸出，與錨點①互斥）：pace<=1 ⇒ rec＝逐軸
        `_rec_for`（否決在場時近期程軸只當 mid）的 min＝某一條真實軸的輸出；pace>1（近期程加速）
        ⇒ rec＝舊律 base×pace（已知殘餘：兩軸乘積）。"""
        for pol in _G_POLICIES:
            wrong = []
            for trio in itertools.product(_G_CELLS, repeat=3):
                gate = _g_gate(trio, pol)
                want = (_g_today(gate, pol) if _g_pace(gate, pol) > 1.0
                        else _g_per_axis_min(gate, True, pol))
                got = _g_decide(gate, pol).recommended_fanout
                if got != want:
                    wrong.append((trio, got, want))
            with self.subTest(pace_near=pol.pace_near, cap_prepare=pol.cap_prepare):
                self.assertEqual(wrong[:3], [], f"{len(wrong)} 組與結構判準不符")

    def test_moving_the_weekly_axis_between_far_and_mid_no_longer_moves_rec(self) -> None:
        """帳本 A／A2：session／five_hour 同為 far、一格未動，只把週軸在自己窗裡的位置由剩 6000 分
        （far）移到 5000 分（mid）——此前 rec 4→8（週軸的『位置』蓋過兩條短窗軸的『餘裕』）。"""
        def rec(weekly_minutes):
            return Q.decide(state(("session", 4, 283), ("five_hour", 4, 283),
                                  ("seven_day", 40, weekly_minutes)), NOW, P).recommended_fanout
        self.assertEqual([rec(m) for m in (6000, 5000, 4000, 2000, None)], [4, 4, 4, 4, 4])
        # 邊界＝近期程加速臂：週軸真的快 reset（<=1008 分，窗的 10%）沿用 base×pace ⇒ 16，不脫鉤。
        self.assertEqual([rec(m) for m in (1008, 500, 60)], [16, 16, 16])

    def test_the_four_scenarios_of_the_pacing_drawing(self) -> None:
        """施工圖情境表（真 `decide()`；修前 A=4／A2=8／B=8／C=1／A39=4）：只有 A2 因同軸聚合
        8→4，與裁決 Q9(i) 已接受的 A2=4 同值；cap 與其餘各格不動。"""
        short = (("session", 4, 283), ("five_hour", 4, 283))
        rows = [("A", short + (("seven_day", 40, 6000),), None, 4),
                ("A2", short + (("seven_day", 40, 5000),), None, 4),
                ("B", (("session", 53, 6), ("five_hour", 53, 6), ("seven_day", 40, 5000)), 8, 8),
                ("C", short + (("seven_day", 70, 6000),), 2, 1),
                ("A39", short + (("seven_day", 39, 6000),), None, 4)]
        for label, specs, want_cap, want_rec in rows:
            with self.subTest(scenario=label):
                d = Q.decide(state(*specs), NOW, P)
                self.assertEqual((d.cap, d.recommended_fanout), (want_cap, want_rec))

    def test_the_helm_anchor_contrast_gamma_vs_l1_original(self) -> None:
        """錨點①多軸對照：近期程軸旁邊有長窗軸的三個情境，γ 的值（＝既有 helm-anchor／S4-3 逐字引用
        的值）與 L1 原文的值不同——對照組不同，才證明那幾支鎖對 L1 原文有牙。"""
        short = (("session", 4, 283), ("five_hour", 4, 283))
        for label, specs, want in (
                ("helm", (("session", 0, 30), _LOOSE_WEEKLY), 16),
                ("S4-3", (("session", 61, 13.5), ("weekly_all", 57, 8233)), 4),
                ("週軸近期程", short + (("seven_day", 40, 500),), 16)):
            with self.subTest(case=label):
                st = state(*specs)
                self.assertEqual(Q.decide(st, NOW, P).recommended_fanout, want)
                self.assertNotEqual(_g_per_axis_min(Q.axes_of(st, NOW, P)), want, "對照組沒有分歧")

    def test_the_veto_counterexample_of_the_drawing_stays_at_one(self) -> None:
        """施工圖 L1 引的反例 `free×near＋notice×none＋prepare×near`：舊律 1；逐軸 min 若漏掉否決
        夾層會變 2（放寬）。真 `decide()` 必須仍是 1。"""
        gate = _g_gate(((Q.BAND_FREE, Q.AXIS_NEAR), (Q.BAND_NOTICE, Q.AXIS_NONE),
                        (Q.BAND_PREPARE, Q.AXIS_NEAR)))
        self.assertEqual((_g_today(gate), _g_per_axis_min(gate, False)), (1, 2))
        self.assertEqual(_g_decide(gate).recommended_fanout, 1)


# ═══════════════════════════════════════════════════════════════════════════
# ADR-XPLAT-004 §2.15 配速床：decide／政策／env／gate 接線（TCS-TokenWaste-20261114 §10.4.4）
# ═══════════════════════════════════════════════════════════════════════════
_PWHY = "測試用趕工理由八字以上"
_PINF = float("inf")


def _pace_state(fh: float, fh_min: float, wk: float = 30.0, wk_min: float = 8000.0,
                scoped: float | None = None, session: bool = True) -> Q.QuotaState:
    """五小時＋（選配）session 同 reset、weekly_all，（選配）別家分軌 weekly_scoped(Fable)。"""
    axes = [axis("five_hour", fh, fh_min)]
    if session:
        axes.append(axis("session", fh, fh_min))
    axes.append(axis("weekly_all", wk, wk_min))
    if scoped is not None:
        axes.append(axis("weekly_scoped", scoped, wk_min, scope_model="Fable"))
    return Q.QuotaState(tuple(axes), NOW.isoformat(), "test")


def _five(decision: Q.Decision) -> Q.AxisReading:
    return next(r for r in decision.per_axis if r.axis.kind == "five_hour")


def _same_but_pace(on: Q.Decision, off: Q.Decision) -> bool:
    """除 `pace` 欄外逐欄相等（`Decision` 是 frozen dataclass，`==` 比全部欄位含 reason）。"""
    return dataclasses.replace(on, pace=()) == off


class PaceFloorDecideTest(unittest.TestCase):
    """AT-QP-25～33：床進致動器；關閉路徑＝改前行為。"""

    def test_at_qp_25_the_incident_point_gets_converge_and_the_control_group_proves_it(self):
        """事故實測點；對照組（`pace_floor=False`）證明差異來自床而非其他軸（證據 3 的 cap=None）。
        整體 `Decision.cap` 因 weekly_scoped 78 本來就 <=2 不具鑑別力，
        鑑別看 five_hour 逐軸讀數。"""
        st = _pace_state(38, 247, wk=71, wk_min=8467, scoped=78)
        on = Q.decide(st, NOW, P, active_model="fable")
        off = Q.decide(st, NOW, P, active_model="fable", pace_floor=False)
        five = _five(on)
        self.assertEqual((five.band, five.horizon, five.cap), ("converge", "far", 2))
        self.assertIn("pace-floor", on.reason)
        self.assertTrue(any(f.state == "lifted" for f in on.pace))
        self.assertEqual((_five(off).band, _five(off).cap), ("free", None))
        self.assertNotIn("pace-floor", off.reason)
        self.assertEqual(off.pace, ())

    def test_at_qp_26_the_other_two_real_points(self):
        """另外兩個真實點，防止只對單點調參。"""
        for pct, minutes in ((43, 244), (48, 230)):
            with self.subTest(pct=pct, minutes=minutes):
                d = Q.decide(_pace_state(pct, minutes), NOW, P)
                self.assertEqual((d.band, d.cap), ("converge", 2))

    def test_at_qp_27_a_big_overshoot_reaches_prepare(self):
        """S 的分級要真的進致動器，不只停在函式層。"""
        d = Q.decide(_pace_state(61, 210), NOW, P)
        self.assertEqual((d.band, d.cap), ("prepare", 1))

    def test_at_qp_28_window_tail_decides_exactly_as_without_the_floor(self):
        """use-it-or-lose-it 在 `decide` 層同樣成立：逐欄相等且 reason 不含 pace-floor。"""
        st = _pace_state(80, 40)
        on, off = Q.decide(st, NOW, P), Q.decide(st, NOW, P, pace_floor=False)
        self.assertTrue(_same_but_pace(on, off))
        self.assertNotIn("pace-floor", on.reason)

    def test_at_qp_29_a_weekly_reset_inside_the_window_exempts_at_decide_level(self):
        """免套用②在整合層成立；軸級對、整合層漏接線是本 repo 反覆記載的失敗型。"""
        st = _pace_state(38, 247, wk_min=100)
        on, off = Q.decide(st, NOW, P), Q.decide(st, NOW, P, pace_floor=False)
        self.assertTrue(_same_but_pace(on, off))

    def test_at_qp_30_a_valid_rush_is_bit_identical_to_no_floor(self):
        """「與無本功能逐位元相同」的直接斷言（含 reason、per_axis 的 note）。"""
        st = _pace_state(38, 247)
        p = dataclasses.replace(P, pace_rush_until=NOW.timestamp() + 3600)
        on, off = Q.decide(st, NOW, p), Q.decide(st, NOW, p, pace_floor=False)
        self.assertTrue(_same_but_pace(on, off))
        self.assertTrue(on.pace and all(f.state in ("exempt-rush", "n/a") for f in on.pace))
        self.assertEqual(Q.decide(st, NOW, P).band, "converge", "控制組：沒戳記床照常套用")

    def test_at_qp_31_rush_boundaries_are_strict(self):
        """上限與到期都是嚴格不等式；`<=`／`<` 寫錯一格就讓 6 小時戳記或剛到期的戳記仍然生效。"""
        st = _pace_state(38, 247)
        off = Q.decide(st, NOW, P, pace_floor=False)
        for delta, rushed in ((18000, True), (18001, False), (0, False), (-1, False)):
            with self.subTest(delta=delta):
                p = dataclasses.replace(P, pace_rush_until=NOW.timestamp() + delta)
                self.assertEqual(_same_but_pace(Q.decide(st, NOW, p), off), rushed)

    def test_at_qp_32_the_floor_never_loosens_anywhere_on_a_grid(self):
        """AC-3 的整合層網格：任何一格 cap／rec／band 變鬆即紅。"""
        weeklies = ((20.0, 8000.0), (75.0, 8000.0), (20.0, 100.0))
        order = {b: i for i, b in enumerate(Q._BAND_LADDER)}
        for pct in range(0, 101, 10):
            for minutes in range(0, 301, 30):
                for wk, wk_min in weeklies:
                    st = _pace_state(pct, minutes, wk=wk, wk_min=wk_min)
                    on, off = Q.decide(st, NOW, P), Q.decide(st, NOW, P, pace_floor=False)
                    where = (pct, minutes, wk, wk_min)
                    self.assertLessEqual(_PINF if on.cap is None else on.cap,
                                         _PINF if off.cap is None else off.cap, where)
                    self.assertLessEqual(on.recommended_fanout, off.recommended_fanout, where)
                    self.assertGreaterEqual(order[on.band], order[off.band], where)

    def test_at_qp_70_new_floor_text_passes_the_existing_m7_criterion(self):
        """M7：每個 `%` 都要帶 `kind=` 與剩餘分鐘。
        床段一律用 pp、`describe` 的新增句不得出現孤立 `%`。"""
        import quota_pace_floor as PF

        d = Q.decide(_pace_state(38, 247), NOW, P)
        self.assertIn("sessionctl.py rush --hours", Q.describe(d))
        self.assertEqual(QC.m7_problems(Q.describe(d)), [])
        self.assertEqual(QC.m7_problems(PF.line(d.pace)), [])
        self.assertNotIn("%", PF.line(d.pace))
        calm = Q.describe(Q.decide(_pace_state(80, 40), NOW, P))
        self.assertNotIn("sessionctl.py rush", calm, "非床阻斷不附趕工句")

    #: 凍結的外部基準：動工前（step 0）自**未改版**程式擷取，`(cap, rec, band, binding.kind)`。
    #: 沒有它，「關閉路徑逐位元相同」只是與自己比、永遠綠（AT-QP-33）。
    GOLDEN_LEGACY = {
        "g01": (None, 4, "free", "weekly_all"), "g02": (None, 4, "free", "weekly_all"),
        "g03": (None, 4, "free", "weekly_all"), "g04": (4, 2, "notice", "five_hour"),
        "g05": (4, 2, "converge", "five_hour"), "g06": (0, 0, "halt", "five_hour"),
        "g07": (None, 4, "free", "weekly_all"), "g08": (4, 2, "notice", "weekly_all"),
        "g09": (2, 1, "converge", "weekly_all"), "g10": (None, 16, "free", "five_hour"),
        "g11": (1, 1, "prepare", "five_hour"), "g12": (2, 2, "unmeasured", None),
    }

    def test_at_qp_33_floor_off_equals_the_frozen_pre_change_baseline(self):
        """證明關閉路徑＝改前行為；基準是外部凍結的字面表，不是跟現行 decide 自比。"""
        cases = {
            "g01": _pace_state(38, 247), "g02": _pace_state(43, 244), "g03": _pace_state(48, 230),
            "g04": _pace_state(61, 210), "g05": _pace_state(80, 40), "g06": _pace_state(99, 30),
            "g07": _pace_state(10, 280), "g08": _pace_state(55, 240, wk=60.0),
            "g09": _pace_state(38, 247, wk=71.0, wk_min=8467, scoped=78.0),
            "g10": _pace_state(38, 247, wk_min=100), "g11": _pace_state(90, 230),
            "g12": Q.QuotaState((), NOW.isoformat(), "test", reason="unmeasurable"),
        }
        for name, st in cases.items():
            with self.subTest(case=name):
                d = Q.decide(st, NOW, P, active_model="fable", pace_floor=False)
                got = (d.cap, d.recommended_fanout, d.band, d.binding.kind if d.binding else None)
                self.assertEqual(got, self.GOLDEN_LEGACY[name])

    def test_at_qp_33b_default_path_changes_exactly_where_the_floor_lifts(self):
        """對照：沒超線（窗尾、窗初低水位）或被免套用（週軸先 reset）的案例，
        預設路徑仍逐位元同改前；
        床只改「超線」的案例。若床誤傷這四格，這條會紅。"""
        cases = {"g05": _pace_state(80, 40), "g06": _pace_state(99, 30),
                 "g07": _pace_state(10, 280), "g10": _pace_state(38, 247, wk_min=100)}
        for name in cases:
            with self.subTest(case=name):
                d = Q.decide(cases[name], NOW, P, active_model="fable")
                got = (d.cap, d.recommended_fanout, d.band, d.binding.kind if d.binding else None)
                self.assertEqual(got, self.GOLDEN_LEGACY[name])


class PaceFloorPolicyTest(unittest.TestCase):
    """AT-QP-34～36：政策欄位、方向鎖、env 與生成物。"""

    def test_at_qp_34_monotonicity_criterion_rejects_pathological_pace_values(self):
        """單調判準管「值與值之間的關係」，`ENV_SPEC` 的 lo／hi 管不到（既有判詞）。"""
        self.assertEqual(Q.policy_monotonicity_problems(P), [])
        for fields in ({"pace_burst_pp": -1.0}, {"pace_step_pp": 0.0}, {"pace_step_pp": -5.0}):
            with self.subTest(fields=fields):
                problems = Q.policy_monotonicity_problems(dataclasses.replace(P, **fields))
                self.assertTrue(problems and all(x.startswith("[方向]") for x in problems))

    def test_at_qp_35_env_bounds_are_per_key_and_only_tighten(self):
        """只准下修由 `hi` 鎖住（放寬＝可調旋鈕變後門）；越界是「該鍵退預設」不連坐其他鍵，
        與 Architect 稿「整組退預設」不同，以程式為準，此條釘現況。"""
        def load(**kv):
            return Q.load_policy({"AUTOSDD_QUOTA_CONVERGE_PCT": "65", **kv})

        pol, problems = load(AUTOSDD_QUOTA_PACE_BURST_PP="25")
        self.assertEqual(pol.pace_burst_pp, 20.0)
        self.assertTrue(any("AUTOSDD_QUOTA_PACE_BURST_PP" in x and "高於上界 20.0" in x
                            for x in problems), problems)
        self.assertEqual(pol.converge_pct, 65.0, "單鍵退預設，不連坐")
        pol, problems = load(AUTOSDD_QUOTA_PACE_BURST_PP="15")
        self.assertEqual((pol.pace_burst_pp, problems), (15.0, []))
        for key, raw in (("BURST_PP", "-1"), ("STEP_PP", "11"), ("STEP_PP", "0.5"),
                         ("STEP_PP", "0"), ("RUSH_UNTIL", "abc")):
            with self.subTest(key=key, raw=raw):
                pol, problems = load(**{f"AUTOSDD_QUOTA_PACE_{key}": raw})
                self.assertTrue(any(f"AUTOSDD_QUOTA_PACE_{key}" in x for x in problems))
                self.assertEqual((pol.pace_burst_pp, pol.pace_step_pp, pol.pace_rush_until),
                                 (20.0, 10.0, None))
        pol, problems = load(AUTOSDD_QUOTA_PACE_RUSH_UNTIL="1e12")
        self.assertEqual((pol.pace_rush_until, problems), (1e12, []))
        far = Q.decide(_pace_state(38, 247), NOW, pol)
        self.assertEqual(far.band, "converge", "遠超過上限的 until 在 decide 層被忽略")

    def test_at_qp_36_example_file_carries_the_three_keys_and_stays_in_sync(self):
        """生成物不同步＝使用者抄範例得到錯誤預設；範例值 `0` 會讓 `overlay` 的「空白或 <=0」判準
        失去意義，所以 RUSH_UNTIL 範例必須是空值。"""
        text = Q.render_env_example()
        parsed = Q.parse_env_text(text)
        for key in ("AUTOSDD_QUOTA_PACE_BURST_PP", "AUTOSDD_QUOTA_PACE_STEP_PP",
                    "AUTOSDD_QUOTA_PACE_RUSH_UNTIL"):
            self.assertIn(key, parsed)
        self.assertEqual(parsed["AUTOSDD_QUOTA_PACE_RUSH_UNTIL"], "")
        self.assertEqual(parsed["AUTOSDD_QUOTA_PACE_BURST_PP"], "20")
        disk = (_REPO / ".env.example").read_text(encoding="utf-8")
        self.assertEqual(Q.env_example_problems(disk), [])


class _GateHarness(unittest.TestCase):
    """真 `quota_gate`／`draining`／`pace_report`，快取／帳／痕跡全落 tmp、環境全清。"""

    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp(prefix="pace_gate_"))
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        patcher = mock.patch.dict(os.environ, {EE.TRACE_DIR_ENV: str(self.tmp / "traces")})
        patcher.start()
        self.addCleanup(patcher.stop)
        for key in [k for k in os.environ if k.startswith("AUTOSDD_QUOTA")] + [
                "AUTOSDD_UNATTENDED"]:
            os.environ.pop(key, None)
        swaps = {"quota_cache_path": lambda: self.tmp / "c.json",
                 "fanout_ledger_path": lambda: self.tmp / "l.d",
                 "quota_latch_path": lambda: self.tmp / "latch.json",
                 "quota_trace_path": lambda: self.tmp / "trace.jsonl",
                 "degraded_stamp_path": lambda source: self.tmp / f"stamp-{source}"}
        for name, value in swaps.items():
            p = mock.patch.object(QG, name, value)
            p.start()
            self.addCleanup(p.stop)
        for target, name, value in ((QG.quota_env_layers, "merged_file_env", lambda _b: {}),
                                    (PC, "contract_path", lambda: self.tmp / "pace.json")):
            p = mock.patch.object(target, name, value)
            p.start()
            self.addCleanup(p.stop)

    def cache(self, fh: float, fh_min: float = 247.0, wk: float = 30.0) -> datetime:
        now = datetime.now().astimezone()
        reset = (now + timedelta(minutes=fh_min)).isoformat()
        (self.tmp / "c.json").write_text(json.dumps({
            "schema": QG.quota_schema(),
            "measured_at": (now - timedelta(seconds=10)).isoformat(),
            "axes": [{"kind": "five_hour", "pct": fh, "resets_at": reset},
                     {"kind": "session", "pct": fh, "resets_at": reset},
                     {"kind": "weekly_all", "pct": wk,
                      "resets_at": (now + timedelta(minutes=8000)).isoformat()}]}),
            encoding="utf-8")
        return now

    def gate(self, event: str = "PreToolUse", tool: str = "Agent") -> tuple[int, str]:
        err = io.StringIO()
        with contextlib.redirect_stderr(err), contextlib.redirect_stdout(io.StringIO()):
            rc = QG.quota_gate({"hook_event_name": event, "tool_name": tool,
                                "transcript_path": ""}, blocking=("Agent",),
                               latch_read=lambda _p: set(), latch_write=lambda _p, _k: None,
                               plan_writer=lambda *_a, **_k: "", waker=lambda *_a, **_k: {},
                               event=event)
            QG.flush_to_model()
        return rc, err.getvalue()


class PaceFloorGateTest(_GateHarness):
    """AT-QP-37～40：致動器真的接上電。"""

    def test_at_qp_37_draining_ignores_the_floor_while_decide_does_not(self):
        """`draining` 若吃床，水位 55 就被判「不得壓縮」，與 context 守衛要求壓縮相衝；
        用只抬到 converge 的點（45@240）測不出差別，所以取會抬到 prepare 的 55@240。"""
        now = self.cache(55.0, 240.0)
        self.assertEqual(QG.draining(now), "no")
        policy, _ = Q.load_policy(QG.policy_env())
        with_floor = Q.decide(QG.read_quota(now), now, policy)
        self.assertEqual(with_floor.band, "prepare")
        self.assertIn(with_floor.band, QG.DRAINING_BANDS)

    def test_at_qp_38_pace_report_says_the_floor_and_stays_m7_clean(self):
        """`--pace` 是派工前的詢問口；不說床就看不出為何被擋。"""
        now = self.cache(38.0, 247.0)
        text = RIO.pace_report(now)
        for part in ("配速床：", "kind=five_hour", "pp", "超線"):
            self.assertIn(part, text)
        self.assertRegex(text, r"剩 24[67] 分鐘，已用")
        # 全文的第一行（`pace_line`）自帶既有的 `五小時軸 % 剩 N 分鐘` 形態、不在本期射程；
        # 本期新增的床段必須單獨過 M7（AT-QP-70 同判準）。
        floor_lines = "".join(x + "\n" for x in text.splitlines() if x.startswith("  配速床："))
        self.assertTrue(floor_lines)
        self.assertEqual(QC.m7_problems(floor_lines), [])
        calm = RIO.pace_report(self.cache(10.0, 247.0))
        self.assertIn("未超線", calm)

    def test_at_qp_39_the_third_dispatch_is_blocked_and_a_rush_unblocks_all(self):
        """函式層對、gate 層沒人叫＝「機制蓋好沒接電」；weekly 軸一律低以免週軸本身就擋。"""
        self.cache(38.0, 247.0)
        results = [self.gate() for _ in range(3)]
        self.assertEqual([rc for rc, _ in results], [0, 0, 2])
        self.assertIn("pace-floor", results[2][1])
        shutil.rmtree(self.tmp / "l.d", ignore_errors=True)
        import quota_rush as R

        self.assertEqual(R.issue(1, _PWHY, now=datetime.now().astimezone(), env={})[0], 0)
        self.cache(38.0, 247.0)
        self.assertEqual([self.gate()[0] for _ in range(3)], [0, 0, 0])

    def test_at_qp_40_only_floor_blocks_advertise_the_rush_exit(self):
        """阻斷必有確切下一步；非床阻斷不得推銷趕工（誤導）。"""
        self.cache(38.0, 247.0)
        blocked = [self.gate() for _ in range(3)][2][1]
        self.assertIn("sessionctl.py rush --hours", blocked)
        shutil.rmtree(self.tmp / "l.d", ignore_errors=True)
        self.cache(72.0, 60.0)  # 窗尾：床不抬
        with mock.patch.dict(os.environ, {"AUTOSDD_QUOTA_FANOUT_CAP": "1"}):
            second = [self.gate() for _ in range(2)]
        self.assertEqual(second[1][0], 2, "控制組：覆寫 cap=1 時第二次被擋")
        self.assertNotIn("pace-floor", second[1][1])
        self.assertNotIn("sessionctl.py rush", second[1][1])


if __name__ == "__main__":
    unittest.main(verbosity=2)
