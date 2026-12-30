"""暫存落點接縫：`from _temp_scope import tempfile` 取代 `import tempfile`。

匯入即生效——單檔直跑、`-m unittest`、pytest、全套都一樣：暫存落設定根，行程結束整個清掉；
真實額度快取與用量端點一併隔離（`_quota_fence.isolate_process_quota`）。名單鎖在 `test_temp_roots`
與 `test_sessionctl_quota_fence`。
"""
import sys
import tempfile  # noqa: F401  # 供測試檔就地取用
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))
import link_safe_remove  # noqa: E402
import temp_roots  # noqa: E402
from _quota_fence import isolate_process_quota  # noqa: E402

temp_roots.scope_process_tmp()
# 機器當下的真實額度不得牽動任何測試（OI-20261210-023）：落點緊接在暫存小區之後
isolate_process_quota(tempfile.gettempdir())


def drop_tree(path: str | Path) -> None:
    """測試收尾刪樹：唯讀 git 物件也刪得掉（忽略錯誤的 rmtree 在 Windows 會靜默留下）。

    刪不掉（被占用）只出聲不讓案例轉紅——行程結束時整個小區還會再清一次。
    """
    try:
        link_safe_remove.rmtree(path)
    except OSError as exc:
        print(f"⚠️  暫存樹沒清乾淨（{path}）：{exc}", file=sys.stderr)
