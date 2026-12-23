"""DEF-200-706／OI-20261207-012：起真 hook 或判決函式的 sessionctl 測試圍籬不得受真實額度牽動。

WHY：真實額度在 WAIT_RESET（短窗 88%、21 分後重置）時，下列圍籬原本沒指定額度來源，
Stop／PreToolUse 判決被「請掛 keepwarm」推回取代，四支測試假紅。本檔造出**外部**
WAIT_RESET 快取（臨時目錄＋環境變數，不碰使用者真檔），驗每個圍籬建好後的判決仍是平靜的
CONTINUE——圍籬自有的額度來源蓋過外部的。
"""
from __future__ import annotations

import json
import os
import sys
import unittest
from _temp_scope import tempfile
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest import mock

_REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(_REPO / "tools"))
sys.path.insert(0, str(_REPO / "tools" / "lib"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import quota_meter  # noqa: E402
import quota_ruling  # noqa: E402
import test_sessionctl_converge as converge_tests  # noqa: E402
import test_sessionctl_sealhandover as sealhandover_tests  # noqa: E402
import test_sessionctl_switchexec as switchexec_tests  # noqa: E402

from lib.sessionctl import ruling_io  # noqa: E402


def _external_wait_reset_dir() -> tuple[tempfile.TemporaryDirectory, str]:
    """外部狀態：短窗 88%、21 分後重置的新鮮快取（＝事故當下真實額度的形狀）。"""
    holder = tempfile.TemporaryDirectory(prefix="qf-ext-")
    now = datetime.now(UTC).astimezone()
    axes = [{"kind": kind, "pct": 88.0, "group": None, "via": "limits[].percent",
             "resets_at": (now + timedelta(minutes=21)).isoformat()}
            for kind in ("session", "five_hour")]
    body = {"schema": quota_meter.SCHEMA, "axes": axes, "source": "endpoint",
            "measured_at": now.isoformat(timespec="seconds")}
    (Path(holder.name) / quota_meter.CACHE_NAME).write_text(json.dumps(body), encoding="utf-8")
    return holder, holder.name


class _ExternalWaitReset:
    """混入：圍籬 setUp 之前先把外部 WAIT_RESET 快取放進行程環境。"""

    def setUp(self) -> None:
        holder, path = _external_wait_reset_dir()
        self.addCleanup(holder.cleanup)
        outer = mock.patch.dict(os.environ, {"AUTOSDD_QUOTA_CACHE_DIR": path})
        outer.start()
        self.addCleanup(outer.stop)
        super().setUp()
        # 在飛數（真名冊）也是外部狀態：代理在飛時曾推成 NODISPATCH（12-09 推送假紅）
        live = mock.patch.object(ruling_io, "_file_live", lambda *_a, **_k: (0, False))
        live.start()
        self.addCleanup(live.stop)

    def assert_calm(self) -> None:
        action = ruling_io.cached(sid="", now=datetime.now().astimezone()).ruling.action
        self.assertEqual(action, quota_ruling.CONTINUE, "圍籬內的額度判決被外部真實額度牽動")


class ConvergeFenceTest(_ExternalWaitReset, converge_tests._Fence, unittest.TestCase):
    def test_fence_overrides_the_external_quota(self) -> None:
        self.assert_calm()


class SwitchexecFenceTest(_ExternalWaitReset, switchexec_tests._Box, unittest.TestCase):
    def test_fence_overrides_the_external_quota(self) -> None:
        self.assert_calm()

    def test_hook_subprocess_env_carries_the_fenced_quota_dir(self) -> None:
        self.assertNotEqual(self.env.get("AUTOSDD_QUOTA_CACHE_DIR"), None)
        self.assertTrue(str(self.tmp) in self.env["AUTOSDD_QUOTA_CACHE_DIR"])


class SealhandoverFenceTest(_ExternalWaitReset, sealhandover_tests._Box, unittest.TestCase):
    def test_fence_overrides_the_external_quota(self) -> None:
        self.assert_calm()


if __name__ == "__main__":
    unittest.main()
