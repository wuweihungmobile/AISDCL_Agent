"""cherry-pick 衝突包（`autopilot merge` 的 `conflict` 結局附件）。

自 `merge.py` 搬出（行為逐字相同）：`merge.py` 在根層護欄層 LOC 分級的預算上已滿（headroom 0），
Linux 腿接線需要的行數以「先拆職責」換得，不調高預算。
"""

from __future__ import annotations

from pathlib import Path

from . import carrier as cr


def write_bundle(clone_git: cr.Git, sha: str, dest: Path) -> list[str]:
    """把衝突檔的 base／ours／theirs 三份、提交訊息與檔清單寫進 `dest`；回衝突檔路徑清單。"""
    dest.mkdir(parents=True, exist_ok=True)
    files = clone_git.out("diff", "--name-only", "--diff-filter=U").splitlines()
    for i, f in enumerate(files):
        for stage, tag in ((1, "base"), (2, "ours"), (3, "theirs")):
            body = clone_git("show", f":{stage}:{f}").stdout
            (dest / f"{i:02d}-{Path(f).name}.{tag}").write_text(body, encoding="utf-8")
    (dest / "message.txt").write_text(
        clone_git.out("log", "-1", "--format=%B", sha), encoding="utf-8"
    )
    (dest / "files.txt").write_text("\n".join(files) + "\n", encoding="utf-8")
    return files
