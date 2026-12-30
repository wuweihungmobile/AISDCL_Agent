#!/usr/bin/env python3
"""外部模型代理（薄入口；本體在 `lib/externalagent/`；PRD §4.8；OI-20261230-013）。

    python tools/external_agent.py route --brief <任務書>     # 這件該派給誰
    python tools/external_agent.py run --brief <任務書>       # 跑一件（背景跑）
    python tools/external_agent.py queue run                  # 佇列：要你時才結束
    python tools/external_agent.py --help

工作者關在 Docker 容器裡；主控視窗要開著，關了就停。末行恆為 `EA_VERDICT=<字> k=v …`。
"""
from __future__ import annotations

import sys
from pathlib import Path

_TOOLS = Path(__file__).resolve().parent
sys.path[:0] = [str(_TOOLS), str(_TOOLS / "lib")]

import platform_utils  # noqa: E402

from lib.externalagent import cli  # noqa: E402

if __name__ == "__main__":
    platform_utils.init_utf8_streams()
    sys.exit(cli.main(sys.argv[1:]))
