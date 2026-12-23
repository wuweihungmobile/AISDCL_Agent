"""只為 repo 根起的 `python -m unittest tools.tests.<模組>`：讓同目錄的接縫／夾具匯得到。"""
import sys
from pathlib import Path

sys.path.append(str(Path(__file__).resolve().parent))
