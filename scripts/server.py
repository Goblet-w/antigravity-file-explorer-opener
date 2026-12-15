#!/usr/bin/env python3
"""Cross-platform MCP stdio server for File Explorer Opener (Antigravity Plugin + MCP App)."""

import argparse
import ctypes
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.parse

APP_URI = "ui://file-explorer-opener/app.html"
APP_MIME_TYPE = "text/html;profile=mcp-app"
DEFAULT_PROTOCOL_VERSION = "2025-06-18"
MAX_HISTORY_ITEMS = 100
MAX_CONVERSATIONS = 8

PLUGIN_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DIST_HTML_PATH = os.path.join(PLUGIN_ROOT, "dist", "app.html")
DEFAULT_BRAIN_DIR = os.path.join(os.path.expanduser("~"), ".gemini", "antigravity", "brain")

ZERO_WIDTH_CHARS = ("\u200b", "\ufeff", "\u200e", "\u200f")

RX_IDE_URI = re.compile(r"^(?:vscode|vscode-insiders|antigravity|cursor)://file/+(.+)$", re.IGNORECASE)
RX_FILE_TWO_SLASH_DRIVE = re.compile(r"^file://([a-zA-Z](?::|%3[aA])[\\/])", re.IGNORECASE)
RX_FILE_ENCODED_COLON = re.compile(r"^(file:///+)([a-zA-Z])%3[aA]([\\/])", re.IGNORECASE)
RX_WSL_PATH = re.compile(r"^/mnt/([a-zA-Z])/(.*)$")
RX_TILDE_PATH = re.compile(r"^~[\\/](.*)$")
RX_ABS_WIN_PATH = re.compile(r"^(?:[a-zA-Z]:\\|\\\\[^\\]+\\[^\\]+)")

RX_LINE_HASH_FRAGMENT = re.compile(r"#L\d+(?:C\d+)?(?:-L?\d+(?:C\d+)?)?$", re.IGNORECASE)
RX_GENERIC_HASH_FRAGMENT = re.compile(r"#[^\\/]*$")
RX_QUERY_SUFFIX = re.compile(r"\?[^\\/]*$")
RX_COLON_LINE_COL = re.compile(r":\d+(?::\d+)?$")
RX_PAREN_LINE_COL = re.compile(r"\(\d+(?:,\s*\d+)?\)$")
RX_TRAILING_PUNCT = re.compile(r"[,;\uFF0C\u3002\uFF1A]+$")

RX_MD_FILE_LINK = re.compile(r"\[([^\]]+)\]\((file:///[^\s\)]+)\)")
RX_BARE_FILE_URI = re.compile(r"file:///[^\s\"'\)\]<>\x5c]+")
RX_USER_REQ_TAG = re.compile(r"</?USER_REQUEST>", re.IGNORECASE)
RX_META_BLOCK = re.compile(r"<ADDITIONAL_METADATA>.*?</ADDITIONAL_METADATA>", re.IGNORECASE | re.DOTALL)


# ---------------------------------------------------------------------------
# Win32 bindings (explicit 64-bit argtypes/restype to prevent pointer truncation)
# ---------------------------------------------------------------------------

if os.name == "nt":
    from ctypes import wintypes as wt

    class _SHFILEINFOW(ctypes.Structure):
        _fields_ = [
            ("hIcon", wt.HICON),
            ("iIcon", ctypes.c_int),
            ("dwAttributes", wt.DWORD),
            ("szDisplayName", wt.WCHAR * 260),
            ("szTypeName", wt.WCHAR * 80),
        ]

    _WNDENUMPROC = ctypes.WINFUNCTYPE(wt.BOOL, wt.HWND, wt.LPARAM)

    _ole32 = ctypes.WinDLL("ole32", use_last_error=True)
    _ole32.CoInitialize.argtypes = [ctypes.c_void_p]
    _ole32.CoInitialize.restype = ctypes.c_long

    _shell32 = ctypes.WinDLL("shell32", use_last_error=True)
    _shell32.ILCreateFromPathW.argtypes = [wt.LPCWSTR]
    _shell32.ILCreateFromPathW.restype = ctypes.c_void_p
    _shell32.SHOpenFolderAndSelectItems.argtypes = [
        ctypes.c_void_p,
        wt.UINT,
        ctypes.c_void_p,
        wt.DWORD,
    ]
    _shell32.SHOpenFolderAndSelectItems.restype = ctypes.c_long
    _shell32.ILFree.argtypes = [ctypes.c_void_p]
    _shell32.ILFree.restype = None
    _shell32.SHGetFileInfoW.argtypes = [
        wt.LPCWSTR,
        wt.DWORD,
        ctypes.POINTER(_SHFILEINFOW),
        wt.UINT,
        wt.UINT,
    ]
    _shell32.SHGetFileInfoW.restype = ctypes.c_size_t

    _user32 = ctypes.WinDLL("user32", use_last_error=True)
    _user32.OpenClipboard.argtypes = [wt.HWND]
    _user32.OpenClipboard.restype = wt.BOOL
    _user32.EmptyClipboard.argtypes = []
    _user32.EmptyClipboard.restype = wt.BOOL
    _user32.SetClipboardData.argtypes = [wt.UINT, ctypes.c_void_p]
    _user32.SetClipboardData.restype = ctypes.c_void_p
    _user32.CloseClipboard.argtypes = []
    _user32.CloseClipboard.restype = wt.BOOL
    _user32.EnumWindows.argtypes = [_WNDENUMPROC, wt.LPARAM]
    _user32.EnumWindows.restype = wt.BOOL
    _user32.IsWindowVisible.argtypes = [wt.HWND]
    _user32.IsWindowVisible.restype = wt.BOOL
    _user32.IsIconic.argtypes = [wt.HWND]
    _user32.IsIconic.restype = wt.BOOL
    _user32.GetClassNameW.argtypes = [wt.HWND, wt.LPWSTR, ctypes.c_int]
    _user32.GetClassNameW.restype = ctypes.c_int
    _user32.GetWindowTextLengthW.argtypes = [wt.HWND]
    _user32.GetWindowTextLengthW.restype = ctypes.c_int
    _user32.GetWindowTextW.argtypes = [wt.HWND, wt.LPWSTR, ctypes.c_int]
    _user32.GetWindowTextW.restype = ctypes.c_int
    _user32.GetForegroundWindow.argtypes = []
    _user32.GetForegroundWindow.restype = wt.HWND
    _user32.GetWindowThreadProcessId.argtypes = [wt.HWND, ctypes.POINTER(wt.DWORD)]
    _user32.GetWindowThreadProcessId.restype = wt.DWORD
    _user32.AttachThreadInput.argtypes = [wt.DWORD, wt.DWORD, wt.BOOL]
    _user32.AttachThreadInput.restype = wt.BOOL
    _user32.AllowSetForegroundWindow.argtypes = [wt.DWORD]
    _user32.AllowSetForegroundWindow.restype = wt.BOOL
    _user32.ShowWindow.argtypes = [wt.HWND, ctypes.c_int]
    _user32.ShowWindow.restype = wt.BOOL
    _user32.BringWindowToTop.argtypes = [wt.HWND]
    _user32.BringWindowToTop.restype = wt.BOOL
    _user32.SetForegroundWindow.argtypes = [wt.HWND]
    _user32.SetForegroundWindow.restype = wt.BOOL
    _user32.SetWindowPos.argtypes = [
        wt.HWND,
        wt.HWND,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_int,
        wt.UINT,
    ]
    _user32.SetWindowPos.restype = wt.BOOL

    _kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    _kernel32.GlobalAlloc.argtypes = [wt.UINT, ctypes.c_size_t]
    _kernel32.GlobalAlloc.restype = ctypes.c_void_p
    _kernel32.GlobalLock.argtypes = [ctypes.c_void_p]
    _kernel32.GlobalLock.restype = ctypes.c_void_p
    _kernel32.GlobalUnlock.argtypes = [ctypes.c_void_p]
    _kernel32.GlobalUnlock.restype = wt.BOOL
    _kernel32.GlobalFree.argtypes = [ctypes.c_void_p]
    _kernel32.GlobalFree.restype = ctypes.c_void_p
    _kernel32.GetCurrentThreadId.argtypes = []
    _kernel32.GetCurrentThreadId.restype = wt.DWORD
else:
    wt = None
    _SHFILEINFOW = None
    _WNDENUMPROC = None
    _ole32 = None
    _shell32 = None
    _user32 = None
    _kernel32 = None


def init_com() -> None:
    if os.name == "nt" and _ole32 is not None:
        try:
            _ole32.CoInitialize(None)
        except Exception as exc:
            print(f"[warn] CoInitialize failed: {exc}", file=sys.stderr)


# ---------------------------------------------------------------------------
# Path normalization
# ---------------------------------------------------------------------------

def _clean_zero_width(text: str) -> str:
    for ch in ZERO_WIDTH_CHARS:
        if ch in text:
            text = text.replace(ch, "")
    return text


def _strip_outer_wrappers(text: str) -> str:
    s = text.strip()
    changed = True
    while changed and len(s) >= 2:
        changed = False
        first, last = s[0], s[-1]
        if (
            (first == '"' and last == '"')
            or (first == "'" and last == "'")
            or (first == "`" and last == "`")
            or (first == "<" and last == ">")
        ):
            s = s[1:-1].strip()
            changed = True
    return s


def _has_illegal_colon(win_path: str) -> bool:
    if win_path.startswith("\\\\"):
        return ":" in win_path
    if len(win_path) >= 2 and win_path[1] == ":":
        return ":" in win_path[2:]
    return ":" in win_path


def _trim_trailing_sep(path: str) -> str:
    if os.name == "nt":
        if len(path) == 3 and path[1] == ":" and path[2] == "\\":
            return path
        return path.rstrip("\\/")
    if path == "/":
        return "/"
    return path.rstrip("/")


def _strip_one_suffix(value: str) -> str:
    for rx in (
        RX_LINE_HASH_FRAGMENT,
        RX_GENERIC_HASH_FRAGMENT,
        RX_QUERY_SUFFIX,
        RX_COLON_LINE_COL,
        RX_PAREN_LINE_COL,
        RX_TRAILING_PUNCT,
    ):
        updated = rx.sub("", value)
        if updated != value:
            return updated
    if len(value) > 3 and value.endswith(":"):
        return value[:-1]
    return value


def _normalize_windows_path(s: str) -> str:
    if s.lower().startswith("file://"):
        uri = RX_FILE_TWO_SLASH_DRIVE.sub(r"file:///\1", s)
        uri = RX_FILE_ENCODED_COLON.sub(r"\1\2:\3", uri)
        parsed = urllib.parse.urlparse(uri)
        unquoted_path = urllib.parse.unquote(parsed.path or "")

        if parsed.netloc and parsed.netloc.lower() != "localhost":
            candidate = "\\\\" + parsed.netloc + unquoted_path.replace("/", "\\")
        else:
            if re.match(r"^/[a-zA-Z]:", unquoted_path):
                unquoted_path = unquoted_path[1:]
            candidate = unquoted_path.replace("/", "\\")

        # Handle rare unencoded '#' inside a real filename when fragment isn't a line anchor
        if (
            candidate
            and not os.path.exists(candidate)
            and parsed.fragment
            and not re.match(r"^L\d+", parsed.fragment, re.IGNORECASE)
        ):
            with_frag = candidate + "#" + urllib.parse.unquote(parsed.fragment)
            if os.path.exists(with_frag):
                candidate = with_frag
    else:
        wsl_match = RX_WSL_PATH.match(s)
        if wsl_match:
            drive = wsl_match.group(1).upper()
            rest = wsl_match.group(2).replace("/", "\\")
            candidate = f"{drive}:\\{rest}"
        else:
            tilde_match = RX_TILDE_PATH.match(s)
            if tilde_match:
                rest = tilde_match.group(1).replace("/", "\\")
                candidate = os.path.join(os.path.expanduser("~"), rest)
            else:
                if "%" in s:
                    s = os.path.expandvars(s)
                candidate = s

    candidate = candidate.strip().replace("/", "\\")
    if not RX_ABS_WIN_PATH.match(candidate):
        return ""

    if not os.path.exists(candidate):
        stripped = candidate
        for _ in range(8):
            nxt = _strip_one_suffix(stripped)
            if nxt == stripped:
                break
            stripped = nxt
            if not RX_ABS_WIN_PATH.match(stripped):
                break
            if os.path.exists(stripped):
                candidate = stripped
                break
        else:
            candidate = stripped
        if not os.path.exists(candidate) and RX_ABS_WIN_PATH.match(stripped):
            candidate = stripped

    if not RX_ABS_WIN_PATH.match(candidate) or _has_illegal_colon(candidate):
        return ""

    try:
        normalized = _trim_trailing_sep(os.path.abspath(candidate))
        if len(normalized) >= 2 and normalized[1] == ":":
            normalized = normalized[0].upper() + normalized[1:]
        return normalized
    except Exception:
        return ""


def _normalize_posix_path(s: str) -> str:
    if s.lower().startswith("file://"):
        parsed = urllib.parse.urlparse(s)
        candidate = urllib.parse.unquote(parsed.path or "")
        if (
            candidate
            and not os.path.exists(candidate)
            and parsed.fragment
            and not re.match(r"^L\d+", parsed.fragment, re.IGNORECASE)
        ):
            with_frag = candidate + "#" + urllib.parse.unquote(parsed.fragment)
            if os.path.exists(with_frag):
                candidate = with_frag
    else:
        candidate = os.path.expanduser(os.path.expandvars(s))

    candidate = candidate.strip()
    if not candidate.startswith("/"):
        return ""

    if not os.path.exists(candidate):
        stripped = candidate
        for _ in range(8):
            nxt = _strip_one_suffix(stripped)
            if nxt == stripped:
                break
            stripped = nxt
            if not stripped.startswith("/"):
                break
            if os.path.exists(stripped):
                candidate = stripped
                break
        else:
            candidate = stripped
        if not os.path.exists(candidate) and stripped.startswith("/"):
            candidate = stripped

    if not candidate.startswith("/"):
        return ""

    try:
        return _trim_trailing_sep(os.path.abspath(candidate))
    except Exception:
        return ""


def normalize_input_path(raw: str) -> str:
    """Normalize a URI, IDE link, WSL path, env path, or local path into an abspath or ''."""
    if not raw or not isinstance(raw, str):
        return ""

    s = _strip_outer_wrappers(_clean_zero_width(raw))
    if not s:
        return ""

    ide_match = RX_IDE_URI.match(s)
    if ide_match:
        rest = ide_match.group(1)
        if os.name == "nt":
            s = "file:///" + rest.lstrip("/")
        else:
            s = "file:///" + rest.lstrip("/")

    if os.name == "nt":
        return _normalize_windows_path(s)
    return _normalize_posix_path(s)


# ---------------------------------------------------------------------------
# Shell Explorer / Finder & Clipboard actions
# ---------------------------------------------------------------------------

def _list_explorer_windows() -> list:
    """Return visible top-level File Explorer (CabinetWClass) windows as [(hwnd, title), ...] in Z-order."""
    if os.name != "nt" or _user32 is None or _WNDENUMPROC is None:
        return []

    results = []
    class_buf = ctypes.create_unicode_buffer(64)

    def _enum_cb(hwnd, _lparam):
        if not hwnd or not _user32.IsWindowVisible(hwnd):
            return True
        if _user32.GetClassNameW(hwnd, class_buf, 64) <= 0:
            return True
        if class_buf.value != "CabinetWClass":
            return True

        title = ""
        text_len = _user32.GetWindowTextLengthW(hwnd)
        if text_len > 0:
            text_buf = ctypes.create_unicode_buffer(text_len + 1)
            if _user32.GetWindowTextW(hwnd, text_buf, text_len + 1) > 0:
                title = text_buf.value
        results.append((int(hwnd), title))
        return True

    cb = _WNDENUMPROC(_enum_cb)
    _user32.EnumWindows(cb, 0)
    return results


def _get_folder_display_name(dir_path: str) -> str:
    """Return Windows localized Shell display name for dir_path (fallback to basename)."""
    if not dir_path:
        return ""
    if os.name == "nt" and _shell32 is not None and _SHFILEINFOW is not None:
        try:
            SHGFI_DISPLAYNAME = 0x00000200
            info = _SHFILEINFOW()
            ok = _shell32.SHGetFileInfoW(
                dir_path,
                0,
                ctypes.byref(info),
                ctypes.sizeof(info),
                SHGFI_DISPLAYNAME,
            )
            if ok and info.szDisplayName:
                return info.szDisplayName
        except Exception:
            pass
    return os.path.basename(dir_path.rstrip("\\/")) or dir_path


def _select_target_explorer_hwnd(
    before_windows: list,
    after_windows: list,
    match_names: list,
    allow_title_match: bool = False,
    allow_fallback: bool = False,
):
    """Select which Explorer HWND was just opened/activated using 4 priority tiers."""
    if not after_windows:
        return None

    before_map = {}
    for hwnd, title in before_windows or []:
        before_map[hwnd] = title

    # Priority 1: newly created Explorer window
    for hwnd, _title in after_windows:
        if hwnd not in before_map:
            return hwnd

    # Priority 2: existing Explorer window whose title changed
    for hwnd, title in after_windows:
        if hwnd in before_map and before_map[hwnd] != title:
            return hwnd

    # Priority 3: existing Explorer window matching target folder display/base name
    if allow_title_match and match_names:
        lower_tokens = [tok.lower() for tok in match_names if tok and tok.strip()]
        for hwnd, title in after_windows:
            title_lower = (title or "").lower()
            if any(tok in title_lower for tok in lower_tokens):
                return hwnd

    # Priority 4: highest Z-order Explorer window
    if allow_fallback:
        return after_windows[0][0]

    return None


def _bring_window_to_front(hwnd: int) -> bool:
    """Lift hwnd to the top of Z-order above Antigravity and grant keyboard focus."""
    if os.name != "nt" or not hwnd or _user32 is None or _kernel32 is None or wt is None:
        return False

    SW_SHOW = 5
    SW_RESTORE = 9
    HWND_TOPMOST = wt.HWND(-1)
    HWND_NOTOPMOST = wt.HWND(-2)
    SWP_NOSIZE = 0x0001
    SWP_NOMOVE = 0x0002
    SWP_SHOWWINDOW = 0x0040
    SWP_FLAGS = SWP_NOSIZE | SWP_NOMOVE | SWP_SHOWWINDOW
    ASFW_ANY = 0xFFFFFFFF

    target_hwnd = wt.HWND(hwnd)
    if _user32.IsIconic(target_hwnd):
        _user32.ShowWindow(target_hwnd, SW_RESTORE)
    else:
        _user32.ShowWindow(target_hwnd, SW_SHOW)

    _user32.AllowSetForegroundWindow(ASFW_ANY)

    cur_tid = _kernel32.GetCurrentThreadId()
    fg_hwnd = _user32.GetForegroundWindow()
    fg_tid = _user32.GetWindowThreadProcessId(fg_hwnd, None) if fg_hwnd else 0
    target_tid = _user32.GetWindowThreadProcessId(target_hwnd, None)

    attached_fg = False
    attached_target = False
    try:
        if fg_tid and fg_tid != cur_tid:
            attached_fg = bool(_user32.AttachThreadInput(cur_tid, fg_tid, True))
        if target_tid and target_tid != cur_tid and target_tid != fg_tid:
            attached_target = bool(_user32.AttachThreadInput(cur_tid, target_tid, True))

        _user32.SetWindowPos(target_hwnd, HWND_TOPMOST, 0, 0, 0, 0, SWP_FLAGS)
        _user32.SetWindowPos(target_hwnd, HWND_NOTOPMOST, 0, 0, 0, 0, SWP_FLAGS)
        _user32.BringWindowToTop(target_hwnd)
        _user32.SetForegroundWindow(target_hwnd)
        return True
    finally:
        if attached_target:
            _user32.AttachThreadInput(cur_tid, target_tid, False)
        if attached_fg:
            _user32.AttachThreadInput(cur_tid, fg_tid, False)


def _focus_opened_explorer(before_windows: list, target_dir: str) -> bool:
    """Wait briefly for the Explorer window to appear/update, then force it to top."""
    if os.name != "nt" or _user32 is None:
        return False

    match_names = []
    for cand in (
        _get_folder_display_name(target_dir),
        os.path.basename((target_dir or "").rstrip("\\/")),
    ):
        if cand and cand not in match_names:
            match_names.append(cand)
    if target_dir and len(target_dir) <= 3 and len(target_dir) >= 2 and target_dir[1] == ":":
        drive_token = f"({target_dir[0].upper()}:)"
        if drive_token not in match_names:
            match_names.append(drive_token)

    target_hwnd = None
    start = time.monotonic()
    while time.monotonic() - start < 1.2:
        after_windows = _list_explorer_windows()
        target_hwnd = _select_target_explorer_hwnd(
            before_windows,
            after_windows,
            match_names,
            allow_title_match=False,
            allow_fallback=False,
        )
        if target_hwnd is not None:
            before_ids = {h for h, _ in before_windows}
            if target_hwnd not in before_ids:
                time.sleep(0.06)
            break

        if time.monotonic() - start >= 0.35:
            target_hwnd = _select_target_explorer_hwnd(
                before_windows,
                after_windows,
                match_names,
                allow_title_match=True,
                allow_fallback=False,
            )
            if target_hwnd is not None:
                break

        time.sleep(0.05)

    if target_hwnd is None:
        target_hwnd = _select_target_explorer_hwnd(
            before_windows,
            _list_explorer_windows(),
            match_names,
            allow_title_match=True,
            allow_fallback=True,
        )

    if target_hwnd is None:
        return False

    _bring_window_to_front(target_hwnd)
    if _user32.GetForegroundWindow() != target_hwnd:
        time.sleep(0.08)
        _bring_window_to_front(target_hwnd)
    return True


def _open_directory(dir_path: str) -> None:
    if os.name == "nt":
        try:
            os.startfile(dir_path)
            return
        except Exception:
            pass
        subprocess.Popen(["explorer.exe", dir_path])
    elif sys.platform == "darwin":
        subprocess.Popen(["open", dir_path])
    else:
        subprocess.Popen(["xdg-open", dir_path])


def _select_file(file_path: str) -> None:
    if os.name == "nt":
        pidl = None
        try:
            pidl = _shell32.ILCreateFromPathW(file_path)
            if pidl:
                hr = _shell32.SHOpenFolderAndSelectItems(pidl, 0, None, 0)
                if hr == 0:
                    return
        except Exception as exc:
            print(f"[warn] SHOpenFolderAndSelectItems failed, falling back: {exc}", file=sys.stderr)
        finally:
            if pidl:
                _shell32.ILFree(pidl)

        subprocess.Popen(f'explorer.exe /select,"{file_path}"')
    elif sys.platform == "darwin":
        subprocess.Popen(["open", "-R", file_path])
    else:
        parent = os.path.dirname(file_path) or "/"
        subprocess.Popen(["xdg-open", parent])


def _safe_focus_explorer(before_windows: list, target_dir: str) -> None:
    if os.name != "nt":
        return
    try:
        _focus_opened_explorer(before_windows, target_dir)
    except Exception as exc:
        print(f"[warn] Failed to focus Explorer window: {exc}", file=sys.stderr)


def reveal_in_explorer(raw_path: str, open_parent: bool = False) -> dict:
    norm = normalize_input_path(raw_path)
    if not norm:
        return {
            "ok": False,
            "action": "invalid_path",
            "path": raw_path or "",
            "message": "无法识别有效的本地路径",
        }

    try:
        before_windows = _list_explorer_windows() if os.name == "nt" else []
        if os.name == "nt" and _user32 is not None:
            _user32.AllowSetForegroundWindow(0xFFFFFFFF)

        if open_parent:
            if os.path.isdir(norm):
                _open_directory(norm)
                _safe_focus_explorer(before_windows, norm)
                return {
                    "ok": True,
                    "action": "opened_dir",
                    "path": norm,
                    "message": f"已打开目录：{norm}",
                }
            parent = os.path.dirname(norm)
            if parent and os.path.isdir(parent):
                _open_directory(parent)
                _safe_focus_explorer(before_windows, parent)
                return {
                    "ok": True,
                    "action": "opened_dir",
                    "path": parent,
                    "message": f"已打开所在目录：{parent}",
                }

        if os.path.isfile(norm):
            _select_file(norm)
            _safe_focus_explorer(before_windows, os.path.dirname(norm))
            return {
                "ok": True,
                "action": "selected_file",
                "path": norm,
                "message": f"已在文件管理器中定位：{norm}",
            }

        if os.path.isdir(norm):
            _open_directory(norm)
            _safe_focus_explorer(before_windows, norm)
            return {
                "ok": True,
                "action": "opened_dir",
                "path": norm,
                "message": f"已打开目录：{norm}",
            }

        parent = os.path.dirname(norm)
        if parent and os.path.isdir(parent):
            _open_directory(parent)
            _safe_focus_explorer(before_windows, parent)
            return {
                "ok": True,
                "action": "parent_fallback",
                "path": parent,
                "message": f"文件不存在，已打开所在目录：{parent}",
            }

        return {
            "ok": False,
            "action": "not_found",
            "path": norm,
            "message": f"路径不存在：{norm}",
        }
    except Exception as exc:
        return {
            "ok": False,
            "action": "error",
            "path": norm,
            "message": f"打开文件管理器失败：{exc}",
        }


def _set_windows_clipboard(text: str) -> dict:
    GMEM_MOVEABLE = 0x0002
    CF_UNICODETEXT = 13

    payload = (str(text) + "\0").encode("utf-16-le")
    hmem = _kernel32.GlobalAlloc(GMEM_MOVEABLE, len(payload))
    if not hmem:
        return {"ok": False, "message": "GlobalAlloc 失败"}

    ptr = _kernel32.GlobalLock(hmem)
    if not ptr:
        _kernel32.GlobalFree(hmem)
        return {"ok": False, "message": "GlobalLock 失败"}

    try:
        ctypes.memmove(ptr, payload, len(payload))
    finally:
        _kernel32.GlobalUnlock(hmem)

    opened = False
    for _ in range(5):
        if _user32.OpenClipboard(None):
            opened = True
            break
        time.sleep(0.03)

    if not opened:
        _kernel32.GlobalFree(hmem)
        return {"ok": False, "message": "剪贴板被其他程序占用，请重试"}

    try:
        _user32.EmptyClipboard()
        result = _user32.SetClipboardData(CF_UNICODETEXT, hmem)
        if not result:
            _kernel32.GlobalFree(hmem)
            return {"ok": False, "message": "SetClipboardData 失败"}
        # Ownership of hmem transferred to OS upon successful SetClipboardData
        return {"ok": True, "text": text, "message": "已复制到剪贴板"}
    finally:
        _user32.CloseClipboard()


def set_clipboard_text(text: str) -> dict:
    if text is None:
        return {"ok": False, "message": "空文本"}

    if os.name == "nt":
        return _set_windows_clipboard(str(text))

    data = str(text).encode("utf-8")
    if sys.platform == "darwin":
        try:
            subprocess.run(["pbcopy"], input=data, check=True)
            return {"ok": True, "text": text, "message": "已复制到剪贴板"}
        except Exception as exc:
            return {"ok": False, "message": f"pbcopy 失败：{exc}"}

    for cmd in (
        ["wl-copy"],
        ["xclip", "-selection", "clipboard"],
        ["xsel", "--clipboard", "--input"],
    ):
        if shutil.which(cmd[0]):
            try:
                subprocess.run(cmd, input=data, check=True)
                return {"ok": True, "text": text, "message": "已复制到剪贴板"}
            except Exception as exc:
                return {"ok": False, "message": f"复制失败：{exc}"}

    return {"ok": False, "message": "未找到剪贴板工具（wl-copy / xclip / xsel）"}


# ---------------------------------------------------------------------------
# Transcript scanner & history storage
# ---------------------------------------------------------------------------

def _extract_text_content(content_field) -> str:
    if isinstance(content_field, str):
        return content_field
    if isinstance(content_field, list):
        parts = []
        for item in content_field:
            if isinstance(item, str):
                parts.append(item)
            elif isinstance(item, dict) and isinstance(item.get("text"), str):
                parts.append(item["text"])
        return "\n".join(parts)
    return ""


def _clean_conv_title(raw_user_text: str, fallback_id: str) -> str:
    txt = RX_META_BLOCK.sub("", raw_user_text or "")
    txt = RX_USER_REQ_TAG.sub("", txt)
    txt = " ".join(txt.split()).strip()
    if not txt:
        return f"对话 {fallback_id[:8]}"
    if len(txt) > 48:
        return txt[:45] + "..."
    return txt


def _build_file_item(resolved_path: str, label: str = "", note: str = "", source: str = "") -> dict:
    is_dir = os.path.isdir(resolved_path)
    exists = os.path.exists(resolved_path)
    base = os.path.basename(resolved_path) or resolved_path
    display_label = (label or "").strip() or base
    parent_dir = resolved_path if is_dir else os.path.dirname(resolved_path)
    return {
        "path": resolved_path,
        "label": display_label,
        "note": (note or "").strip(),
        "dir": parent_dir,
        "isDir": is_dir,
        "exists": exists,
        "source": source,
    }


def _scan_single_transcript(conv_id: str, jsonl_path: str) -> dict:
    title = ""
    planner_texts = []

    try:
        with open(jsonl_path, "r", encoding="utf-8", errors="replace") as fh:
            for line in fh:
                line = line.strip()
                if not line:
                    continue
                try:
                    obj = json.loads(line)
                except Exception:
                    continue
                rec_type = obj.get("type")
                if rec_type == "USER_INPUT" and not title:
                    raw_u = _extract_text_content(obj.get("content"))
                    title = _clean_conv_title(raw_u, conv_id)
                elif rec_type == "PLANNER_RESPONSE":
                    txt = _extract_text_content(obj.get("content"))
                    if txt:
                        planner_texts.append(txt)
    except Exception as exc:
        print(f"[warn] Failed to scan {jsonl_path}: {exc}", file=sys.stderr)

    if not title:
        title = f"对话 {conv_id[:8]}"

    items = []
    seen = set()

    # Newest assistant reply first; preserve link order within each reply
    for txt in reversed(planner_texts):
        md_labels = {}
        for lbl, url in RX_MD_FILE_LINK.findall(txt):
            if url not in md_labels and lbl.strip():
                md_labels[url] = lbl.strip()

        for url in RX_BARE_FILE_URI.findall(txt):
            resolved = normalize_input_path(url)
            if not resolved or not os.path.exists(resolved):
                continue
            key = os.path.normcase(resolved)
            if key in seen:
                continue
            seen.add(key)
            items.append(_build_file_item(resolved, label=md_labels.get(url, ""), source="transcript"))

    return {
        "id": conv_id,
        "title": title,
        "items": items,
    }


def scan_recent_conversations(
    brain_dir: str = DEFAULT_BRAIN_DIR,
    selected_id: str = None,
    max_conversations: int = MAX_CONVERSATIONS,
) -> dict:
    if not brain_dir or not os.path.isdir(brain_dir):
        return {
            "conversations": [],
            "selectedConversationId": "",
            "conversationItems": [],
        }

    candidates = []
    try:
        for entry in os.scandir(brain_dir):
            if not entry.is_dir():
                continue
            jsonl = os.path.join(entry.path, ".system_generated", "logs", "transcript.jsonl")
            if os.path.isfile(jsonl):
                try:
                    mtime = os.path.getmtime(jsonl)
                except OSError:
                    mtime = 0.0
                candidates.append((mtime, entry.name, jsonl))
    except Exception as exc:
        print(f"[warn] Error scanning brain dir {brain_dir}: {exc}", file=sys.stderr)

    candidates.sort(key=lambda t: t[0], reverse=True)
    candidates = candidates[:max_conversations]

    conversations = []
    items_by_id = {}
    for mtime, conv_id, jsonl in candidates:
        parsed = _scan_single_transcript(conv_id, jsonl)
        updated_str = time.strftime("%m-%d %H:%M", time.localtime(mtime)) if mtime else ""
        conversations.append({
            "id": conv_id,
            "title": parsed["title"],
            "count": len(parsed["items"]),
            "updatedAt": updated_str,
        })
        items_by_id[conv_id] = parsed["items"]

    resolved_selected = ""
    if selected_id and selected_id in items_by_id:
        resolved_selected = selected_id
    else:
        for conv in conversations:
            if conv["count"] > 0:
                resolved_selected = conv["id"]
                break
        if not resolved_selected and conversations:
            resolved_selected = conversations[0]["id"]

    return {
        "conversations": conversations,
        "selectedConversationId": resolved_selected,
        "conversationItems": items_by_id.get(resolved_selected, []),
    }


def _history_file_path(data_dir: str) -> str:
    return os.path.join(data_dir, "history.json")


def load_history(data_dir: str) -> list:
    path = _history_file_path(data_dir)
    if not os.path.isfile(path):
        return []
    try:
        with open(path, "r", encoding="utf-8") as fh:
            data = json.load(fh)
        if not isinstance(data, list):
            return []
        refreshed = []
        for entry in data:
            if not isinstance(entry, dict) or not entry.get("path"):
                continue
            p = entry["path"]
            item = _build_file_item(
                p,
                label=entry.get("label", ""),
                note=entry.get("note", ""),
                source="history",
            )
            item["addedAt"] = entry.get("addedAt", "")
            refreshed.append(item)
        return refreshed
    except Exception as exc:
        print(f"[warn] Failed to load history: {exc}", file=sys.stderr)
        return []


def save_history_items(data_dir: str, new_items: list) -> None:
    if not new_items:
        return
    os.makedirs(data_dir, exist_ok=True)
    existing = load_history(data_dir)
    now_str = time.strftime("%Y-%m-%d %H:%M")

    merged = []
    seen = set()

    for raw in new_items:
        p = raw.get("path", "")
        if not p:
            continue
        key = os.path.normcase(p)
        if key in seen:
            continue
        seen.add(key)
        merged.append({
            "path": p,
            "label": raw.get("label", ""),
            "note": raw.get("note", ""),
            "addedAt": now_str,
        })

    for old in existing:
        p = old.get("path", "")
        if not p:
            continue
        key = os.path.normcase(p)
        if key in seen:
            continue
        seen.add(key)
        merged.append({
            "path": p,
            "label": old.get("label", ""),
            "note": old.get("note", ""),
            "addedAt": old.get("addedAt", ""),
        })

    merged = merged[:MAX_HISTORY_ITEMS]
    target = _history_file_path(data_dir)
    fd, tmp_path = tempfile.mkstemp(prefix="history_", suffix=".tmp", dir=data_dir)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(merged, fh, ensure_ascii=False, indent=2)
        os.replace(tmp_path, target)
    except Exception:
        try:
            os.remove(tmp_path)
        except OSError:
            pass
        raise


# ---------------------------------------------------------------------------
# MCP server handler
# ---------------------------------------------------------------------------

class FileExplorerMcpServer:
    def __init__(self, data_dir: str, brain_dir: str = DEFAULT_BRAIN_DIR, dist_html_path: str = DIST_HTML_PATH):
        self.data_dir = data_dir
        self.brain_dir = brain_dir
        self.dist_html_path = dist_html_path

    def handle_request(self, req: dict):
        """Return a JSON-RPC response dict, or None for notifications."""
        if not isinstance(req, dict):
            return self._error(None, -32600, "Invalid Request")

        has_id = "id" in req
        req_id = req.get("id")
        method = req.get("method", "")
        params = req.get("params") or {}

        # Notifications carry no id and expect no reply
        if not has_id:
            return None

        if method == "initialize":
            client_ver = params.get("protocolVersion") or DEFAULT_PROTOCOL_VERSION
            return self._result(req_id, {
                "protocolVersion": client_ver,
                "capabilities": {
                    "tools": {},
                    "resources": {},
                },
                "serverInfo": {
                    "name": "file-explorer-opener-explorer",
                    "version": "1.0.0",
                },
            })

        if method == "ping":
            return self._result(req_id, {})

        if method == "resources/list":
            return self._result(req_id, {
                "resources": [
                    {
                        "uri": APP_URI,
                        "name": "File Explorer Opener UI",
                        "description": "Interactive inline cards and side-pane explorer for File Explorer / Finder",
                        "mimeType": APP_MIME_TYPE,
                        "_meta": {
                            "ui": {
                                "prefersBorder": False,
                            }
                        },
                    }
                ]
            })

        if method == "resources/read":
            uri = params.get("uri")
            if uri != APP_URI:
                return self._error(req_id, -32602, f"Unknown resource URI: {uri}")
            if not os.path.isfile(self.dist_html_path):
                return self._error(req_id, -32603, f"App UI bundle missing: {self.dist_html_path}")
            with open(self.dist_html_path, "r", encoding="utf-8") as fh:
                html_text = fh.read()
            return self._result(req_id, {
                "contents": [
                    {
                        "uri": APP_URI,
                        "mimeType": APP_MIME_TYPE,
                        "text": html_text,
                        "_meta": {
                            "ui": {
                                "prefersBorder": False,
                            }
                        },
                    }
                ]
            })

        if method == "tools/list":
            return self._result(req_id, {"tools": self._get_tools_definition()})

        if method == "tools/call":
            tool_name = params.get("name", "")
            args = params.get("arguments") or {}
            if not isinstance(args, dict):
                return self._tool_error(req_id, "Tool arguments must be an object")
            return self._dispatch_tool(req_id, tool_name, args)

        return self._error(req_id, -32601, f"Method not found: {method}")

    def _get_tools_definition(self) -> list:
        return [
            {
                "name": "show_files",
                "title": "在对话中展示文件定位卡片",
                "description": (
                    "在当前对话中渲染一个交互式文件列表卡片，为每个文件提供一键 "
                    "Show in File Explorer（在文件管理器中定位）和复制路径按钮。"
                    "当生成、修改、编译或引用本地文件时调用，传入最多 12 个核心路径。"
                ),
                "inputSchema": {
                    "type": "object",
                    "properties": {
                        "title": {
                            "type": "string",
                            "description": "卡片标题，例如“本次生成的文件”",
                        },
                        "files": {
                            "type": "array",
                            "description": "本地文件或目录路径列表（字符串或 {path, label?, note?} 对象）",
                            "items": {
                                "anyOf": [
                                    {"type": "string"},
                                    {
                                        "type": "object",
                                        "properties": {
                                            "path": {"type": "string"},
                                            "label": {"type": "string"},
                                            "note": {"type": "string"},
                                        },
                                        "required": ["path"],
                                    },
                                ]
                            },
                        },
                    },
                    "required": ["files"],
                },
                "_meta": {
                    "ui": {
                        "resourceUri": APP_URI,
                        "visibility": ["model", "app"],
                    }
                },
            },
            {
                "name": "open_file_explorer",
                "title": "File Explorer",
                "description": (
                    "打开 File Explorer 面板，自动提取当前及近期对话中的文件链接，"
                    "并提供手动路径定位和历史记录，支持一键在系统文件管理器中打开。"
                ),
                "inputSchema": {
                    "type": "object",
                    "properties": {
                        "conversationId": {
                            "type": "string",
                            "description": "可选，指定要展示的对话 ID",
                        },
                        "initialTab": {
                            "type": "string",
                            "enum": ["conversation", "history"],
                            "description": "可选，初始标签页",
                        },
                    },
                },
                "_meta": {
                    "ui": {
                        "resourceUri": APP_URI,
                        "visibility": ["model", "app"],
                    },
                    "com.google.antigravity/ui": {
                        "entrypoints": [
                            {"type": "aux_pane", "title": "File Explorer"},
                            {"type": "global", "title": "File Explorer"},
                        ]
                    },
                },
            },
            {
                "name": "app_reveal_in_explorer",
                "title": "在文件管理器中打开",
                "description": "UI 内部调用：在系统文件管理器中打开并高亮选中指定文件或目录。",
                "inputSchema": {
                    "type": "object",
                    "properties": {
                        "path": {"type": "string"},
                        "openParent": {"type": "boolean"},
                    },
                    "required": ["path"],
                },
                "_meta": {
                    "ui": {
                        "visibility": ["app"],
                    }
                },
            },
            {
                "name": "app_copy_path",
                "title": "复制路径到剪贴板",
                "description": "UI 内部调用：将文件路径写入系统剪贴板。",
                "inputSchema": {
                    "type": "object",
                    "properties": {
                        "text": {"type": "string"},
                    },
                    "required": ["text"],
                },
                "_meta": {
                    "ui": {
                        "visibility": ["app"],
                    }
                },
            },
            {
                "name": "app_refresh_panel",
                "title": "刷新面板文件列表",
                "description": "UI 内部调用：重新扫描最近对话链接与历史记录。",
                "inputSchema": {
                    "type": "object",
                    "properties": {
                        "conversationId": {"type": "string"},
                    },
                },
                "_meta": {
                    "ui": {
                        "visibility": ["app"],
                    }
                },
            },
        ]

    def _dispatch_tool(self, req_id, tool_name: str, args: dict):
        if tool_name == "show_files":
            return self._handle_show_files(req_id, args)
        if tool_name == "open_file_explorer":
            return self._handle_open_panel(req_id, args)
        if tool_name == "app_reveal_in_explorer":
            return self._handle_app_reveal(req_id, args)
        if tool_name == "app_copy_path":
            return self._handle_app_copy(req_id, args)
        if tool_name == "app_refresh_panel":
            return self._handle_app_refresh(req_id, args)
        return self._tool_error(req_id, f"Unknown tool: {tool_name}")

    def _handle_show_files(self, req_id, args: dict):
        raw_files = args.get("files")
        if raw_files is None:
            raw_files = []
        if not isinstance(raw_files, list):
            return self._tool_error(req_id, "'files' must be an array")

        title = (args.get("title") or "").strip() or "文件快速定位"
        items = []
        seen = set()

        for entry in raw_files[:24]:
            if isinstance(entry, str):
                raw_path, label, note = entry, "", ""
            elif isinstance(entry, dict):
                raw_path = entry.get("path", "")
                label = entry.get("label", "")
                note = entry.get("note", "")
            else:
                continue

            resolved = normalize_input_path(raw_path)
            if not resolved:
                resolved = (raw_path or "").strip()
            if not resolved:
                continue

            key = os.path.normcase(resolved)
            if key in seen:
                continue
            seen.add(key)
            items.append(_build_file_item(resolved, label=label, note=note, source="inline"))
            if len(items) >= 12:
                break

        try:
            save_history_items(self.data_dir, items)
        except Exception as exc:
            print(f"[warn] Failed to save history: {exc}", file=sys.stderr)

        payload = {
            "mode": "inline",
            "title": title,
            "items": items,
        }
        paths_preview = ", ".join(item["path"] for item in items)
        summary = f"已渲染文件卡片「{title}」，共 {len(items)} 项：{paths_preview}" if items else f"卡片「{title}」无有效路径"
        return self._tool_ok(req_id, summary, payload)

    def _build_panel_payload(self, conversation_id: str = None, initial_tab: str = "conversation") -> dict:
        scan = scan_recent_conversations(
            brain_dir=self.brain_dir,
            selected_id=conversation_id,
            max_conversations=MAX_CONVERSATIONS,
        )
        history_items = load_history(self.data_dir)
        return {
            "mode": "panel",
            "initialTab": initial_tab if initial_tab in ("conversation", "history") else "conversation",
            "conversations": scan["conversations"],
            "selectedConversationId": scan["selectedConversationId"],
            "conversationItems": scan["conversationItems"],
            "historyItems": history_items,
        }

    def _handle_open_panel(self, req_id, args: dict):
        conv_id = args.get("conversationId")
        initial_tab = args.get("initialTab") or "conversation"
        payload = self._build_panel_payload(conversation_id=conv_id, initial_tab=initial_tab)
        count = len(payload["conversationItems"])
        summary = f"已打开 File Explorer 面板（当前对话共提取 {count} 个文件链接，历史记录 {len(payload['historyItems'])} 条）。"
        return self._tool_ok(req_id, summary, payload)

    def _handle_app_refresh(self, req_id, args: dict):
        conv_id = args.get("conversationId")
        payload = self._build_panel_payload(conversation_id=conv_id, initial_tab="conversation")
        return self._tool_ok(req_id, "已刷新文件列表", payload)

    def _handle_app_reveal(self, req_id, args: dict):
        raw_path = args.get("path", "")
        open_parent = bool(args.get("openParent", False))
        res = reveal_in_explorer(raw_path, open_parent=open_parent)
        return self._tool_ok(req_id, res.get("message", ""), res, is_error=(not res.get("ok", False)))

    def _handle_app_copy(self, req_id, args: dict):
        text = args.get("text", "")
        res = set_clipboard_text(text)
        return self._tool_ok(req_id, res.get("message", ""), res, is_error=(not res.get("ok", False)))

    @staticmethod
    def _result(req_id, result: dict) -> dict:
        return {"jsonrpc": "2.0", "id": req_id, "result": result}

    @staticmethod
    def _error(req_id, code: int, message: str) -> dict:
        return {"jsonrpc": "2.0", "id": req_id, "error": {"code": code, "message": message}}

    @staticmethod
    def _tool_ok(req_id, summary_text: str, structured: dict, is_error: bool = False) -> dict:
        result = {
            "content": [{"type": "text", "text": summary_text}],
            "structuredContent": structured,
        }
        if is_error:
            result["isError"] = True
        return {"jsonrpc": "2.0", "id": req_id, "result": result}

    @staticmethod
    def _tool_error(req_id, message: str) -> dict:
        return {
            "jsonrpc": "2.0",
            "id": req_id,
            "result": {
                "content": [{"type": "text", "text": message}],
                "structuredContent": {"ok": False, "message": message},
                "isError": True,
            },
        }


def run_stdio_loop(server: FileExplorerMcpServer) -> None:
    stdin_buf = sys.stdin.buffer
    stdout_buf = sys.stdout.buffer

    while True:
        raw_line = stdin_buf.readline()
        if not raw_line:
            break
        line = raw_line.decode("utf-8", errors="replace").strip()
        if not line:
            continue

        try:
            req = json.loads(line)
        except Exception as exc:
            resp = {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": f"Parse error: {exc}"}}
            stdout_buf.write((json.dumps(resp, ensure_ascii=False) + "\n").encode("utf-8"))
            stdout_buf.flush()
            continue

        resp = server.handle_request(req)
        if resp is not None:
            stdout_buf.write((json.dumps(resp, ensure_ascii=False) + "\n").encode("utf-8"))
            stdout_buf.flush()


def main() -> None:
    parser = argparse.ArgumentParser(description="File Explorer Opener MCP Server")
    parser.add_argument(
        "--data-dir",
        default=os.path.join(PLUGIN_ROOT, "data"),
        help="Persistent directory for history storage",
    )
    args = parser.parse_args()

    init_com()
    os.makedirs(args.data_dir, exist_ok=True)
    server = FileExplorerMcpServer(data_dir=args.data_dir)
    run_stdio_loop(server)


if __name__ == "__main__":
    main()
