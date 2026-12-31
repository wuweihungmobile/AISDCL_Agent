# ruff: noqa: E501
# WHY：中文敘述訊息與內嵌 PowerShell／C# 腳本不宜折行（東亞寬字元計 2 欄）。
"""RV-UI1 的畫面擷取＋OCR 零件（Windows 限定）：列頂層可見視窗、PrintWindow 擷圖成 PNG、Windows.Media.Ocr 讀字。

全部經 `powershell.exe -File` 子行程做（Add-Type／WinRT 在 PS 5.1 內建），本模組只負責組腳本與解析輸出；
不在 repo 內寫任何暫存檔（腳本與輸出都落呼叫端給的目錄）。擷不到、OCR 不可用一律 `EnvMissing`（不算綠）。
"""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

from .driver import EnvMissing

_NOWIN = getattr(subprocess, "CREATE_NO_WINDOW", 0)

_PS_COMMON = r"""
$ErrorActionPreference = 'Stop'
Add-Type -ReferencedAssemblies System.Drawing -TypeDefinition @'
using System; using System.Text; using System.Collections.Generic; using System.Runtime.InteropServices;
using System.Drawing; using System.Drawing.Imaging;
public static class RvWin {
  public delegate bool EnumProc(IntPtr h, IntPtr l);
  [DllImport("user32.dll")] static extern bool EnumWindows(EnumProc p, IntPtr l);
  [DllImport("user32.dll")] static extern bool IsWindowVisible(IntPtr h);
  [DllImport("user32.dll")] static extern bool IsIconic(IntPtr h);
  [DllImport("user32.dll")] static extern bool ShowWindow(IntPtr h, int cmd);
  [DllImport("user32.dll")] static extern IntPtr GetForegroundWindow();
  [DllImport("user32.dll")] static extern bool SetWindowPos(IntPtr h, IntPtr a, int x, int y, int w, int t, uint f);
  [DllImport("user32.dll", CharSet=CharSet.Unicode)] static extern int GetWindowText(IntPtr h, StringBuilder s, int n);
  [DllImport("user32.dll", CharSet=CharSet.Unicode)] static extern int GetClassName(IntPtr h, StringBuilder s, int n);
  [DllImport("user32.dll")] static extern uint GetWindowThreadProcessId(IntPtr h, out uint pid);
  [DllImport("user32.dll")] static extern bool GetWindowRect(IntPtr h, out RECT r);
  [DllImport("user32.dll")] static extern bool PrintWindow(IntPtr h, IntPtr dc, uint flags);
  [StructLayout(LayoutKind.Sequential)] public struct RECT { public int L, T, R, B; }
  public static List<string> List() {
    var o = new List<string>();
    EnumWindows((h, l) => {
      if (!IsWindowVisible(h)) return true;
      var t = new StringBuilder(256); GetWindowText(h, t, 256);
      var c = new StringBuilder(128); GetClassName(h, c, 128);
      uint pid; GetWindowThreadProcessId(h, out pid);
      RECT r; GetWindowRect(h, out r);
      o.Add(h.ToInt64() + "\t" + pid + "\t" + c + "\t" + (r.R - r.L) + "x" + (r.B - r.T) + "\t" + (IsIconic(h) ? 1 : 0) + "\t" + (h == GetForegroundWindow() ? 1 : 0) + "\t" + t);
      return true; }, IntPtr.Zero);
    return o;
  }
  // SW_SHOWNOACTIVATE 還原，再放 HWND_BOTTOM（SWP_NOSIZE|SWP_NOMOVE|SWP_NOACTIVATE）
  public static bool Behind(long hwnd) {
    ShowWindow(new IntPtr(hwnd), 4);
    return SetWindowPos(new IntPtr(hwnd), new IntPtr(1), 0, 0, 0, 0, 0x13); }
  public static string Shot(long hwnd, string path) {
    var h = new IntPtr(hwnd); RECT r; GetWindowRect(h, out r);
    int w = r.R - r.L, ht = r.B - r.T; if (w <= 0 || ht <= 0) return "EMPTY";
    using (var bmp = new Bitmap(w, ht, PixelFormat.Format32bppArgb))
    using (var g = Graphics.FromImage(bmp)) {
      IntPtr dc = g.GetHdc(); bool ok = PrintWindow(h, dc, 2); g.ReleaseHdc(dc);
      if (!ok) return "PRINTFAIL";
      bmp.Save(path, ImageFormat.Png); }
    return "OK " + w + "x" + ht;
  }
}
'@
"""

_PS_OCR = r"""
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Runtime.WindowsRuntime
[void][Windows.Media.Ocr.OcrEngine,Windows.Foundation,ContentType=WindowsRuntime]
[void][Windows.Graphics.Imaging.BitmapDecoder,Windows.Foundation,ContentType=WindowsRuntime]
[void][Windows.Storage.StorageFile,Windows.Foundation,ContentType=WindowsRuntime]
$asTask = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object { $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1' })[0]
function Await($op, $type) { $t = $asTask.MakeGenericMethod($type).Invoke($null, @($op)); $t.Wait(-1) | Out-Null; $t.Result }
$eng = [Windows.Media.Ocr.OcrEngine]::TryCreateFromUserProfileLanguages()
if ($null -eq $eng) { Write-Output 'NOENGINE'; exit 3 }
$file = Await ([Windows.Storage.StorageFile]::GetFileFromPathAsync($args[0])) ([Windows.Storage.StorageFile])
$stream = Await ($file.OpenAsync([Windows.Storage.FileAccessMode]::Read)) ([Windows.Storage.Streams.IRandomAccessStream])
$dec = Await ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($stream)) ([Windows.Graphics.Imaging.BitmapDecoder])
$bmp = Await ($dec.GetSoftwareBitmapAsync()) ([Windows.Graphics.Imaging.SoftwareBitmap])
$res = Await ($eng.RecognizeAsync($bmp)) ([Windows.Media.Ocr.OcrResult])
Write-Output $res.Text
"""


def _run_ps(script: str, workdir: Path, name: str, args: list[str], timeout: int = 90) -> subprocess.CompletedProcess:
    if os.name != "nt":
        raise EnvMissing("擷圖＋OCR 只在 Windows（PrintWindow／Windows.Media.Ocr）")
    path = workdir / name
    path.write_text(script, encoding="utf-8-sig", newline="\n")
    return subprocess.run(  # noqa: S603
        ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(path), *args],
        capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout, creationflags=_NOWIN)


def list_windows(workdir: Path) -> dict[int, dict]:
    """目前全部可見頂層視窗：`{hwnd: {pid, cls, size, iconic, foreground, title}}`。"""
    r = _run_ps(_PS_COMMON + "[RvWin]::List() | ForEach-Object { $_ }\n", workdir, "ui_list.ps1", [])
    if r.returncode != 0:
        raise EnvMissing(f"列舉視窗失敗 rc={r.returncode} {r.stderr.strip()[:160]}")
    out: dict[int, dict] = {}
    for ln in r.stdout.splitlines():
        parts = ln.split("\t", 6)
        if len(parts) == 7 and parts[0].lstrip("-").isdigit():
            out[int(parts[0])] = {"pid": int(parts[1]), "cls": parts[2], "size": parts[3],
                                  "iconic": parts[4] == "1", "foreground": parts[5] == "1", "title": parts[6]}
    return out


def restore_behind(hwnd: int, workdir: Path) -> None:
    """最小化的視窗還原到最底層、不啟用（最小化畫不出內容；PrintWindow 被蓋住也擷得到）。"""
    r = _run_ps(_PS_COMMON + f"[RvWin]::Behind({hwnd})\n", workdir, "ui_behind.ps1", [])
    if r.returncode != 0 or r.stdout.strip() != "True":
        raise EnvMissing(f"SetWindowPos 失敗 rc={r.returncode} {r.stderr.strip()[:160]}")


def screenshot(hwnd: int, png: Path, workdir: Path) -> str:
    """PrintWindow（PW_RENDERFULLCONTENT）把視窗存成 PNG；回 `OK WxH`，失敗 raise EnvMissing。"""
    r = _run_ps(_PS_COMMON + f"[RvWin]::Shot({hwnd}, '{png}')\n", workdir, "ui_shot.ps1", [])
    res = r.stdout.strip()
    if r.returncode != 0 or not res.startswith("OK"):
        raise EnvMissing(f"PrintWindow 擷圖失敗 rc={r.returncode} out={res[:80]!r} err={r.stderr.strip()[:160]}")
    return res


def ocr_text(png: Path, workdir: Path) -> str:
    """Windows.Media.Ocr 讀圖；元件不可用（NOENGINE／rc≠0）⇒ EnvMissing（TCS REQ-WP-91：不算綠）。"""
    r = _run_ps(_PS_OCR, workdir, "ui_ocr.ps1", [str(png)])
    if r.returncode != 0:
        raise EnvMissing(f"Windows.Media.Ocr 不可用 rc={r.returncode} out={r.stdout.strip()[:80]!r} err={r.stderr.strip()[:160]}")
    return r.stdout
