"""模擬 GitHub Windows runner 的管線編碼（快檢把本目錄放進 PYTHONPATH，OI-20261225-009）。

runner 是 en-US：Python 沒開 UTF-8 模式、也沒指定 `PYTHONIOENCODING` 時，被導向的 stdio 是 cp1252。
本機（zh-TW 是 cp950）印得出中文，這類錯要到 GitHub 才現形（`e2915c70`）。判準同直譯器：UTF-8 模式
與 `PYTHONIOENCODING` 照舊優先。
"""
import os
import sys

if not sys.flags.utf8_mode and not os.environ.get("PYTHONIOENCODING"):
    for _stream in (sys.stdin, sys.stdout, sys.stderr):
        if _stream is not None and not _stream.isatty():
            _stream.reconfigure(encoding="cp1252", errors=_stream.errors)
