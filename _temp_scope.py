"""只給 repo 根起的 `python -m unittest tools.tests.<模組>`：換成 tools/tests/_temp_scope 本體。

不在 tools/tests 放 `__init__.py`：那會讓 pytest 把模組名改成 `tests.<模組>`，與扁平名比對的鎖全錯。
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "tools" / "tests"))
del sys.modules[__name__]
import _temp_scope  # noqa: E402, F401  # 本體接手 sys.modules 的同名位置
