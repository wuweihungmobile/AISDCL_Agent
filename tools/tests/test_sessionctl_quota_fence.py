"""DEF-200-706／OI-20261207-012：起真 hook 或判決函式的 sessionctl 測試圍籬不得受真實額度牽動。

WHY：真實額度在 WAIT_RESET（短窗 88%、21 分後重置）時，下列圍籬原本沒指定額度來源，
Stop／PreToolUse 判決被「請掛 keepwarm」推回取代，四支測試假紅。本檔造出**外部**
WAIT_RESET 快取（臨時目錄＋環境變數，不碰使用者真檔），驗每個圍籬建好後的判決仍是平靜的
CONTINUE——圍籬自有的額度來源蓋過外部的。
"""
from __future__ import annotations

import json
import os
import re
import subprocess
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

import _quota_fence  # noqa: E402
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


_PRELUDE = (
    "import sys\n"
    "sys.path.insert(0, sys.argv[1])\n"
    "from _temp_scope import tempfile\n"
    "import os, urllib.request\n"
)


class RealQuotaIsUnreachableTest(unittest.TestCase):
    """OI-20261210-023：匯入 `_temp_scope` 的行程讀不到真實額度，漏網的那條路直接紅。"""

    def _child(self, body: str, fake_home: str) -> subprocess.CompletedProcess[str]:
        env = {k: v for k, v in os.environ.items() if k != _quota_fence.REAL_HOME_ENV}
        env.update(HOME=fake_home, USERPROFILE=fake_home, PYTHONIOENCODING="utf-8")
        return subprocess.run(
            [sys.executable, "-c", _PRELUDE + body, str(Path(__file__).resolve().parent)],
            env=env, capture_output=True, text=True, encoding="utf-8", errors="replace",
            timeout=60, check=False)

    def test_this_process_points_away_from_the_real_cache(self) -> None:
        real = Path(os.environ[_quota_fence.REAL_HOME_ENV]) / quota_meter.CACHE_NAME
        self.assertNotEqual(quota_meter.cache_path(), real)
        self.assertEqual(os.environ["https_proxy"], _quota_fence.DEAD_PROXY)
        self.assertEqual(_quota_fence.CACHE_FILE, quota_meter.CACHE_NAME)
        self.assertIn(_quota_fence.USAGE_PATH, quota_meter.USAGE_URL)

    def test_reading_the_real_cache_is_red_even_behind_a_fail_open_except(self) -> None:
        body = ("os.environ.pop('AUTOSDD_QUOTA_CACHE_DIR')\n"
                "try:\n    open(os.path.join(os.path.expanduser('~'), 'autosdd_quota.json'))\n"
                "except Exception:\n    pass\n")
        with tempfile.TemporaryDirectory(prefix="qf-home-") as home:
            proc = self._child(body, home)
        self.assertNotEqual(proc.returncode, 0, proc.stdout)
        self.assertIn("RealQuotaRead", proc.stderr)

    def test_calling_the_real_endpoint_without_the_proxy_is_red(self) -> None:
        body = ("del os.environ['https_proxy']\nos.environ.pop('HTTPS_PROXY', None)\n"
                f"urllib.request.urlopen({quota_meter.USAGE_URL!r}, timeout=5)\n")
        with tempfile.TemporaryDirectory(prefix="qf-home-") as home:
            proc = self._child(body, home)
        self.assertNotEqual(proc.returncode, 0, proc.stdout)
        self.assertIn("RealQuotaRead", proc.stderr)

    def test_every_test_file_that_uses_quota_code_imports_the_seam(self) -> None:
        """新寫的測試碰到額度／sessionctl／哨兵／hook 卻沒匯入接縫＝沒有上面那三層。"""
        names = r"(quota_|sessionctl|session_brief|context_budget_guard|sentinel)"
        uses = re.compile(
            rf"(?m)^\s*(?:from|import)\s+\S*{names}|[\"'](?:sessionctl|session_brief|"
            r"context_budget_guard|session_resume_planner)\.py[\"']")
        seam = re.compile(r"(?m)^\s*(?:from _temp_scope import|import _temp_scope)")
        offenders = []
        for path in sorted(Path(__file__).resolve().parent.glob("test_*.py")):
            text = path.read_text(encoding="utf-8")
            if uses.search(text) and not seam.search(text):
                offenders.append(path.name)
        self.assertEqual(offenders, [], "加上 `from _temp_scope import tempfile`")


if __name__ == "__main__":
    unittest.main()
