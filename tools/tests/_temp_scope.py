"""暫存落點接縫：`from _temp_scope import tempfile` 取代 `import tempfile`（名單鎖在 test_temp_roots）。

匯入即生效——單檔直跑、`-m unittest`、pytest、全套都一樣：暫存落設定根，行程結束整個清掉。
"""
import sys
import tempfile  # noqa: F401  # 供測試檔就地取用
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))
import link_safe_remove  # noqa: E402
import temp_roots  # noqa: E402

temp_roots.scope_process_tmp()


def drop_tree(path: str | Path) -> None:
    """測試收尾刪樹：唯讀 git 物件也刪得掉（mtree(ignore_errors=True) 在 Windows 會靜默留下）。
    刪不掉（被占用）只出聲不讓案例轉紅——行程結束時整個小區還會再清一次。"""
    try:
        link_safe_remove.rmtree(path)
    except OSError as exc:
        print(f"⚠️  暫存樹沒清乾淨（{path}）：{exc}", file=sys.stderr)
