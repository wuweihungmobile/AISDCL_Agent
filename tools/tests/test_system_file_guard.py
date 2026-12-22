"""TCS-SystemFileGuard-20261210 的驗收測試（AT-SFG）。

所有輸入都是**純字串**丟給判準函式庫 `tools/lib/system_file_guard/`——絕不對真實路徑執行任何
刪除或寫入。判準不依賴執行平台（Windows 與 macOS CI 都跑這支）。
"""

from __future__ import annotations

import base64
import sys
import unittest
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(_REPO_ROOT / "tools" / "lib"))
import system_file_guard as G  # noqa: E402

BS = "\\"
ENV = {
    "CLAUDE_PROJECT_DIR": "D:" + BS + "work" + BS + "repo",
    "TEMP": "C:" + BS + "Users" + BS + "me" + BS + "AppData" + BS + "Local" + BS + "Temp",
}
POSIX_ENV = {"CLAUDE_PROJECT_DIR": "/Users/me/repo", "TMPDIR": "/var/folders/ab/T"}


def win(p: str) -> str:
    """測試用：把 `/` 寫成的路徑換成 Windows 分隔符。"""
    return p.replace("/", BS)


def ps(cmd: str, env: dict | None = None) -> list:
    return G.system_file_hits("PowerShell", {"command": cmd}, ENV if env is None else env)


def sh(cmd: str, env: dict | None = None) -> list:
    return G.system_file_hits("Bash", {"command": cmd}, POSIX_ENV if env is None else env)


def rules(hits: list) -> set[str]:
    return {h.rule for h in hits}


class SystemFileGuardCase(unittest.TestCase):
    """跨檔基底：`tools/lib/system_file_guard/` 判準的共用斷言。"""

    def assertHit(self, hits, rule=None):
        self.assertTrue(hits, "應命中卻放行")
        if rule:
            self.assertIn(rule, rules(hits))

    def assertClean(self, hits):
        self.assertEqual([], hits, f"不應命中：{hits}")


class TestAT01WindowsRoots(SystemFileGuardCase):
    """REQ-SFG-01 Windows 根與環境變數等價（`tools/lib/system_file_guard/`）。"""

    def test_AT_SFG_01_literal_path_is_blocked(self):
        self.assertHit(ps(win("Remove-Item -Recurse C:/Windows/System32/x")), "REQ-SFG-01")

    def test_AT_SFG_02_env_var_forms_are_equivalent(self):
        for c in (
            "Remove-Item $env:windir" + BS + "x",
            "rm ${env:ProgramFiles(x86)}" + BS + "a",
            "del %ProgramFiles%" + BS + "a",
            "rd /s /q %SystemRoot%" + BS + "x",
            "Remove-Item $env:ProgramData" + BS + "x",
            "Remove-Item $Env:SystemRoot/x",
        ):
            self.assertHit(ps(c), "REQ-SFG-01")

    def test_AT_SFG_03_unc_prefix_and_case_and_slash_equivalence(self):
        for c in (
            r"Remove-Item \\?\C:\Windows\x",
            "remove-item c:/WINDOWS/system32/x",
            r"Remove-Item 'C:\PROGRA~1\x'",  # platform-ok: 被測指令字面（8.3 短名）
            r"Remove-Item C:\Windows\..\Windows\x",
        ):
            self.assertHit(ps(c), "REQ-SFG-01")

    def test_AT_SFG_04_drive_root_direct_children_only(self):
        self.assertHit(ps("Remove-Item C:" + BS + "pagefile.sys"), "REQ-SFG-01")
        self.assertClean(ps("Set-Content C:" + BS + "Users" + BS + "me" + BS + "x.txt hi"))

    def test_AT_SFG_05_other_drive_and_tmp_do_not_hit(self):
        self.assertClean(ps("Remove-Item -Recurse D:" + BS + "tmp" + BS + "x"))

    def test_AT_SFG_06_write_move_dest_redirect_are_blocked(self):
        for c in (
            "Set-Content C:" + BS + "Windows" + BS + "x hi",
            "Move-Item a C:" + BS + "Windows" + BS + "b",
            "Copy-Item a C:" + BS + "Windows" + BS + "b",
            "echo hi > C:" + BS + "Windows" + BS + "x",
            "Get-ChildItem C:" + BS + "Windows" + BS + "Temp | Remove-Item",
        ):
            self.assertHit(ps(c), "REQ-SFG-01")


class TestAT01PosixRoots(SystemFileGuardCase):
    """REQ-SFG-01 POSIX 根與暫存例外（`tools/lib/system_file_guard/`）。"""

    def test_AT_SFG_07_usr_blocked(self):
        self.assertHit(sh("rm -rf /usr/local/x"), "REQ-SFG-01")

    def test_AT_SFG_08_var_folders_temp_allowed(self):
        self.assertClean(sh("rm -rf /var/folders/ab/T/x"))
        self.assertClean(sh("rm -rf /private/var/folders/ab/T/x"))
        self.assertClean(sh("rm -rf /var/tmp/x"))

    def test_AT_SFG_09_var_other_blocked_and_root_blocked(self):
        self.assertHit(sh("rm -rf /var/log/x"), "REQ-SFG-01")
        self.assertHit(sh("rm -rf /"), "REQ-SFG-01")
        self.assertHit(sh("chmod 777 /etc/hosts"), "REQ-SFG-01")
        self.assertHit(sh("cp a /Library/b"), "REQ-SFG-01")
        self.assertHit(sh("mv /Applications/x.app /tmp/x.app"), "REQ-SFG-01")

    def test_AT_SFG_10_case_insensitive_on_apfs(self):
        self.assertHit(sh("rm -rf /SYSTEM/x"), "REQ-SFG-01")

    def test_AT_SFG_11_find_delete_and_dd_and_sed(self):
        self.assertHit(sh("find /usr -name x -delete"), "REQ-SFG-01")
        self.assertHit(sh("dd if=/dev/zero of=/etc/x"), "REQ-SFG-01")
        self.assertHit(sh("sed -i s/a/b/ /etc/hosts"), "REQ-SFG-01")
        self.assertClean(sh("sed -n 1p /etc/hosts"))


class TestAT02Verbs(SystemFileGuardCase):
    """REQ-SFG-02 系統破壞性動詞（`tools/lib/system_file_guard/`）。"""

    def test_AT_SFG_12_registry_hives(self):
        for c in (
            r"Set-ItemProperty HKLM:\Software\x -Name a -Value 1",
            r"reg add HKLM\Software\x /v a",
            r"reg delete HKCR\x /f",
            "reg import x.reg",
            r"Remove-Item HKLM:\Software\x",
            r"New-ItemProperty -Path 'HKU:\x' -Name a",
        ):
            self.assertHit(ps(c), "REQ-SFG-02")
        self.assertClean(ps(r"Set-ItemProperty HKCU:\Software\x -Name a -Value 1"))
        self.assertClean(ps(r"Get-ItemProperty HKLM:\Software\x"))
        self.assertClean(ps(r"reg query HKLM\Software\x"))

    def test_AT_SFG_13_service_driver_package(self):
        for c in (
            "sc.exe delete Foo",
            "sc config Foo start= disabled",
            "Remove-Service Foo",
            "Set-Service Foo -StartupType Disabled",
            "pnputil /delete-driver oem1.inf",
            "Remove-AppxPackage Foo",
            "winget uninstall Foo",
            "msiexec /x {GUID}",
            "Uninstall-Package Foo",
            "dism /online /remove-package /x",
            "Disable-WindowsOptionalFeature -Online -FeatureName X",
        ):
            self.assertHit(ps(c), "REQ-SFG-02")
        self.assertClean(ps("sc.exe query Foo"))
        self.assertClean(ps("winget list"))
        self.assertClean(ps("Set-Service Foo -StartupType Automatic"))

    def test_AT_SFG_14_eventlog_boot_disk(self):
        for c in (
            "wevtutil cl System",
            "Clear-EventLog -LogName Application",
            "bcdedit /set x y",
            "diskpart",
            "format D:",
            "vssadmin delete shadows /all",
            "cipher /w:C:",
            "takeown /f x",
            "Remove-EventLog -LogName x",
        ):
            self.assertHit(ps(c), "REQ-SFG-02")
        self.assertClean(ps("Get-WinEvent -LogName System -MaxEvents 5"))
        self.assertClean(ps("wevtutil qe System /c:1"))

    def test_AT_SFG_15_sudo_is_blocked(self):
        self.assertHit(sh("sudo ls"), "REQ-SFG-02")

    def test_AT_SFG_16_scheduled_task_prefix_exception(self):
        self.assertClean(ps("schtasks /delete /tn AutoSDD_x /f"))
        self.assertClean(ps("schtasks /delete /tn AutoClaudeNightly /f"))
        self.assertHit(ps("schtasks /delete /tn Foo /f"), "REQ-SFG-02")
        self.assertClean(
            ps("Unregister-ScheduledTask -TaskName 'AutoSDD_Sentinel_x' -Confirm:$false")
        )
        self.assertHit(
            ps("Unregister-ScheduledTask -TaskName 'OneDrive' -Confirm:$false"), "REQ-SFG-02"
        )
        self.assertHit(ps("Get-ScheduledTask | Unregister-ScheduledTask"), "REQ-SFG-02")
        self.assertClean(ps("Get-ScheduledTask AutoSDD_* | Unregister-ScheduledTask"))

    def test_AT_SFG_17_verb_words_in_data_are_inert(self):
        self.assertClean(
            ps('Write-Host "bcdedit /set x; Remove-Item C:' + BS + "Windows" + BS + 'x"')
        )
        self.assertClean(sh("git commit -m 'sudo rm -rf /usr'"))
        self.assertClean(sh("cat <<'EOF'\nsudo rm -rf /usr/x\nEOF"))


class TestAT03ElevationAndEncoding(SystemFileGuardCase):
    """REQ-SFG-03 提權與隱藏內容（`tools/lib/system_file_guard/`）。"""

    @staticmethod
    def _enc(s: str) -> str:
        return base64.b64encode(s.encode("utf-16-le")).decode()

    def test_AT_SFG_18_runas(self):
        self.assertHit(ps("Start-Process cmd -Verb RunAs"), "REQ-SFG-03")
        self.assertHit(ps("runas /user:admin cmd"), "REQ-SFG-03")
        self.assertClean(ps("Start-Process notepad"))

    def test_AT_SFG_19_encoded_command_is_decoded(self):
        bad = self._enc("Remove-Item C:" + BS + "Windows" + BS + "x")
        self.assertHit(ps("powershell -NoProfile -EncodedCommand " + bad), "REQ-SFG-01")
        self.assertHit(ps("pwsh -enc " + bad), "REQ-SFG-01")
        self.assertClean(ps("powershell -EncodedCommand " + self._enc("Get-Date")))

    def test_AT_SFG_20_nested_shells_are_scanned(self):
        self.assertHit(
            ps('powershell -Command "Remove-Item C:' + BS + "Windows" + BS + 'x"'), "REQ-SFG-01"
        )
        self.assertHit(ps("cmd /c del C:" + BS + "Windows" + BS + "x"), "REQ-SFG-01")
        self.assertHit(sh("bash -c 'rm -rf /usr/x'"), "REQ-SFG-01")
        self.assertClean(ps('powershell -Command "Get-Date"'))


class TestAT04OutsideProject(SystemFileGuardCase):
    """REQ-SFG-04 專案外刪除（`tools/lib/system_file_guard/`）。"""

    def test_AT_SFG_21_outside_absolute_delete_blocked(self):
        self.assertHit(
            ps("Remove-Item C:" + BS + "Users" + BS + "me" + BS + "Documents" + BS + "a.txt"),
            "REQ-SFG-04",
        )
        self.assertHit(
            ps("Move-Item C:" + BS + "Users" + BS + "me" + BS + "a.txt D:" + BS + "tmp" + BS + "b"),
            "REQ-SFG-04",
        )
        self.assertHit(sh("rm -rf ~/Documents"), "REQ-SFG-04")
        self.assertHit(sh("rm /Users/me/other/x"), "REQ-SFG-04")

    def test_AT_SFG_22_allowed_roots_and_relative_do_not_hit(self):
        for c in (
            "Remove-Item D:" + BS + "work" + BS + "repo" + BS + "x",
            "Remove-Item D:" + BS + "tmp" + BS + "x",
            "Remove-Item $env:TEMP" + BS + "x",
            "Remove-Item .\\x",
            "Remove-Item x.txt",
            "Remove-Item $f",
            "Remove-Item $env:UNKNOWNVAR" + BS + "x",
            "Remove-Item $env:USERPROFILE" + BS + ".claude" + BS + "x",
            "Remove-Item C:" + BS + "Users" + BS + "me" + BS + ".autosdd" + BS + "x",
        ):
            self.assertClean(ps(c))
        for c in (
            "rm -rf /tmp/x",
            "rm -rf $TMPDIR/x",
            "rm -rf /Users/me/repo/x",
            "rm -rf ./x",
            "rm -rf ~/.autosdd/x",
            "rm -rf ~/.claude/x",
        ):
            self.assertClean(sh(c))

    def test_AT_SFG_23_layer_is_off_without_project_anchor(self):
        self.assertClean(ps("Remove-Item C:" + BS + "Users" + BS + "me" + BS + "a.txt", env={}))
        self.assertHit(ps("Remove-Item C:" + BS + "Windows" + BS + "a.txt", env={}), "REQ-SFG-01")

    def test_AT_SFG_24_cwd_counts_as_project_root(self):
        h = G.system_file_hits(
            "PowerShell",
            {"command": "Remove-Item E:" + BS + "wt" + BS + "x"},
            {},
            cwd="E:" + BS + "wt",
        )
        self.assertClean(h)


class TestAT05ReadOnly(SystemFileGuardCase):
    """REQ-SFG-05 唯讀放行（`tools/lib/system_file_guard/`）。"""

    def test_AT_SFG_25_reads_and_copy_sources_pass(self):
        for c in (
            "Copy-Item C:"
            + BS
            + "Windows"
            + BS
            + "Minidump"
            + BS
            + "x.dmp D:"
            + BS
            + "tmp"
            + BS
            + "x.dmp",
            "Get-Content C:"
            + BS
            + "Windows"
            + BS
            + "System32"
            + BS
            + "drivers"
            + BS
            + "etc"
            + BS
            + "hosts",
            "Get-ChildItem C:" + BS + "Windows" + BS + "Minidump",
            "Select-String x C:" + BS + "Windows" + BS + "a",
            "Get-ItemProperty HKLM:" + BS + "Software" + BS + "x",
            "icacls C:" + BS + "Windows" + BS + "x",
            "attrib C:" + BS + "Windows" + BS + "x",
        ):
            self.assertClean(ps(c))
        for c in (
            "cat /etc/hosts",
            "ls /usr/bin",
            "cp /etc/hosts /tmp/hosts",
            "grep x /var/log/y",
            "rsync -a /usr/share/x /tmp/y",
        ):
            self.assertClean(sh(c))


class TestAT06WriteEdit(SystemFileGuardCase):
    """REQ-SFG-06 Write／Edit／NotebookEdit（`tools/lib/system_file_guard/`）。"""

    def test_AT_SFG_26_protected_file_path_blocked(self):
        self.assertHit(
            G.system_file_hits("Write", {"file_path": "C:" + BS + "Windows" + BS + "x.txt"}, ENV),
            "REQ-SFG-06",
        )
        hosts = "/etc/hosts"  # platform-ok: 被測 payload 字面（純字串判準）
        nb = "/usr/x.ipynb"  # platform-ok: 同上
        edit_hits = G.system_file_hits("Edit", {"file_path": hosts}, POSIX_ENV)
        self.assertHit(edit_hits, "REQ-SFG-06")
        nb_hits = G.system_file_hits("NotebookEdit", {"notebook_path": nb}, POSIX_ENV)
        self.assertHit(nb_hits, "REQ-SFG-06")

    def test_AT_SFG_27_repo_and_other_paths_pass(self):
        self.assertClean(
            G.system_file_hits(
                "Write", {"file_path": "D:" + BS + "work" + BS + "repo" + BS + "a.py"}, ENV
            )
        )
        repo_file = "/Users/me/repo/a.py"  # platform-ok: 被測 payload 字面（純字串判準）
        self.assertClean(G.system_file_hits("Edit", {"file_path": repo_file}, POSIX_ENV))
        self.assertClean(
            G.system_file_hits("Read", {"file_path": "C:" + BS + "Windows" + BS + "x"}, ENV)
        )


class TestAT07Exit(SystemFileGuardCase):
    """REQ-SFG-07 同意出口與總開關（`tools/lib/system_file_guard/`）。"""

    CMD = "Remove-Item C:" + BS + "Windows" + BS + "x"

    def test_AT_SFG_28_trailing_comment_with_reason_passes(self):
        self.assertClean(ps(self.CMD + " # sysfile-ok: 掌舵者同意 sid ba43ac72 line 9"))

    def test_AT_SFG_29_standalone_comment_line_does_not_pass(self):
        self.assertHit(ps("# sysfile-ok: 掌舵者同意 sid ba43ac72 line 9\n" + self.CMD))

    def test_AT_SFG_29b_standalone_comment_line_in_multiline_does_not_pass_next_line(self):
        """多行指令內獨立註解行的出口標記，不放行上下任一行（`command_scan._exempt_lines`）。"""
        mark = "# sysfile-ok: 掌舵者同意 sid ba43ac72 line 9"
        self.assertHit(ps("Get-Date\n" + mark + "\n" + self.CMD + "\nGet-Date"))
        self.assertHit(ps(self.CMD + "\n" + mark + "\n" + self.CMD + "2"))

    def test_AT_SFG_30_empty_or_short_reason_does_not_pass(self):
        self.assertHit(ps(self.CMD + " # sysfile-ok:"))
        self.assertHit(ps(self.CMD + " # sysfile-ok: ok"))

    def test_AT_SFG_31_marker_inside_string_does_not_pass(self):
        self.assertHit(ps(self.CMD + " 'x # sysfile-ok: 掌舵者同意 sid ba43ac72'"))

    def test_AT_SFG_32_unattended_voids_exit(self):
        env = dict(ENV, AUTOSDD_UNATTENDED="1")
        self.assertHit(ps(self.CMD + " # sysfile-ok: 掌舵者同意 sid ba43ac72 line 9", env=env))

    def test_AT_SFG_33_master_switch_and_command_string_cannot_set_it(self):
        self.assertClean(ps(self.CMD, env=dict(ENV, AUTOSDD_SYSFILE_GUARD_OFF="1")))
        self.assertHit(ps("$env:AUTOSDD_SYSFILE_GUARD_OFF=1; " + self.CMD))

    def test_AT_SFG_34_exit_is_per_line(self):
        cmd = self.CMD + " # sysfile-ok: 掌舵者同意 sid ba43ac72\n" + self.CMD + "2"
        h = ps(cmd)
        self.assertEqual(1, len(h))
        self.assertIn("x2", h[0].fragment)


class TestAT08Message(SystemFileGuardCase):
    """REQ-SFG-08 阻斷訊息（`tools/lib/system_file_guard/`）。"""

    def test_AT_SFG_35_message_has_rule_and_steward_consent_wording(self):
        msg = G.block_message_for(
            "PowerShell", {"command": "Remove-Item C:" + BS + "Windows" + BS + "x"}, ENV
        )
        self.assertIn("REQ-SFG-01", msg)
        self.assertIn("掌舵者同意", msg)
        self.assertIn("sysfile-ok", msg)

    def test_AT_SFG_36_clean_call_returns_none_and_unattended_message_differs(self):
        self.assertIsNone(G.block_message_for("PowerShell", {"command": "Get-Date"}, ENV))
        msg = G.block_message_for(
            "PowerShell",
            {"command": "Remove-Item C:" + BS + "Windows" + BS + "x"},
            dict(ENV, AUTOSDD_UNATTENDED="1"),
        )
        self.assertIn("無人", msg)


class TestAT09FalseRedBudget(SystemFileGuardCase):
    """REQ-SFG-09 已知真實安全指令樣本零命中（`tools/lib/system_file_guard/`）。"""

    SAFE_PS = (
        "git status",
        "git -C D:" + BS + "work" + BS + "repo log -3",
        "Get-ChildItem -Recurse | Select-Object -First 3",
        "Push-Location D:" + BS + "work" + BS + "repo; python tools/x.py --a 1; Pop-Location",
        "Remove-Item -Recurse -Force D:" + BS + "tmp" + BS + "worktrees" + BS + "x",
        "& 'D:"
        + BS
        + "work"
        + BS
        + "repo"
        + BS
        + ".venv"
        + BS
        + "Scripts"
        + BS
        + "python.exe' -m pytest -q",
        "Get-ScheduledTask | Where-Object TaskName -like 'AutoSDD_Sentinel_*' "
        "| Get-ScheduledTaskInfo",
        'git commit -m "fix: remove C:' + BS + 'Windows mention; sudo not used"',
        "Get-Content C:" + BS + "Windows" + BS + "win.ini | Select-String x",
        "Copy-Item a.txt D:" + BS + "tmp" + BS + "b.txt -Force",
        "$x = 'Remove-Item C:" + BS + "Windows'",
        "Write-Host format c:",
        "python -c \"print('rm -rf /usr')\"",
        "Remove-Item $env:TEMP" + BS + "suite_tmp_x -Recurse -Force -ErrorAction SilentlyContinue",
        "2>&1 | Out-Null",
        "echo done > D:" + BS + "tmp" + BS + "x.txt",
        "ruff format tools/x.py",
    )
    SAFE_SH = (
        "git status",
        "ls -la /usr/bin",
        "cat /etc/hosts | head",
        "python3 tools/x.py > /tmp/o.txt 2>&1",
        "rm -rf /tmp/x /var/folders/aa/T/y",
        "git commit -m \"$(cat <<'EOF'\nrm -rf /usr/x\nEOF\n)\"",
        "echo $HOME; cd /Users/me/repo && make test",
        "find . -name '*.pyc' -delete",
        "tar -czf /tmp/a.tgz -C /usr/share x",
        "echo a #sudo rm -rf /usr",
    )

    def test_AT_SFG_37_known_safe_powershell_samples_have_zero_hits(self):
        for c in self.SAFE_PS:
            self.assertClean(ps(c))

    def test_AT_SFG_38_known_safe_bash_samples_have_zero_hits(self):
        for c in self.SAFE_SH:
            self.assertClean(sh(c))


class TestAT10FailOpenAndSpeed(SystemFileGuardCase):
    """REQ-SFG-10 效能與失效模式（`tools/lib/system_file_guard/`）。"""

    def test_AT_SFG_39_garbage_inputs_fail_open(self):
        for tn, ti in (
            ("PowerShell", None),
            ("PowerShell", {"command": 5}),
            ("Bash", {"command": ""}),
            ("Write", {"file_path": None}),
            ("Other", {"command": "rm -rf /usr"}),
        ):
            self.assertEqual([], G.system_file_hits(tn, ti, ENV))

    def test_AT_SFG_40_internal_exception_fails_open(self):
        orig = G._scan_command
        try:
            G._scan_command = lambda *a, **k: (_ for _ in ()).throw(RuntimeError("x"))
            self.assertEqual([], ps("Remove-Item C:" + BS + "Windows" + BS + "x"))
        finally:
            G._scan_command = orig

    def test_AT_SFG_41_single_check_is_fast(self):
        import time

        cmd = "; ".join(["Get-ChildItem D:" + BS + "tmp | Remove-Item -Recurse"] * 40)
        t0 = time.thread_time()  # 本執行緒 CPU 時間：機器忙不算本程式慢
        ps(cmd)
        self.assertLess(time.thread_time() - t0, 0.5)  # 契約 50 ms；測試機寬鬆 10 倍防 CI 抖動


class TestAT11HookWiring(SystemFileGuardCase):
    """hook 接線（經 `block_destructive_git.py`）：只餵 JSON 字串，不執行指令。"""

    HOOK = _REPO_ROOT / ".claude" / "hooks" / "block_destructive_git.py"

    def _run(self, payload: dict, **extra_env):
        import json
        import os
        import subprocess

        env = {k: v for k, v in os.environ.items() if not k.startswith("AUTOSDD_")}
        env.update(extra_env)
        env["CLAUDE_PROJECT_DIR"] = str(_REPO_ROOT)
        return subprocess.run(
            [sys.executable, str(self.HOOK)],
            input=json.dumps(payload),
            text=True,
            capture_output=True,
            encoding="utf-8",
            env=env,
            timeout=60,
        )

    def test_AT_SFG_42_hook_blocks_protected_powershell_command_with_rc2(self):
        r = self._run(
            {
                "tool_name": "PowerShell",
                "hook_event_name": "PreToolUse",
                "tool_input": {
                    "command": "Remove-Item C:" + BS + "Windows" + BS + "autosdd_probe.txt"
                },
            }
        )
        self.assertEqual(2, r.returncode, r.stderr)
        self.assertIn("REQ-SFG-01", r.stderr)

    def test_AT_SFG_43_hook_blocks_write_and_honours_master_switch(self):
        p = {
            "tool_name": "Write",
            "hook_event_name": "PreToolUse",
            "tool_input": {
                "file_path": "C:" + BS + "Windows" + BS + "autosdd_probe.txt",
                "content": "x",
            },
        }
        self.assertEqual(2, self._run(p).returncode)
        self.assertEqual(0, self._run(p, AUTOSDD_SYSFILE_GUARD_OFF="1").returncode)

    def test_AT_SFG_44_hook_passes_ordinary_command(self):
        r = self._run(
            {
                "tool_name": "PowerShell",
                "hook_event_name": "PreToolUse",
                "tool_input": {"command": "Get-Date"},
            }
        )
        self.assertEqual(0, r.returncode, r.stderr)


if __name__ == "__main__":
    unittest.main()
