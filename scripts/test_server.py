#!/usr/bin/env python3
"""Automated unit and stdio JSON-RPC protocol tests for scripts/server.py."""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
import urllib.parse

SCRIPTS_DIR = os.path.dirname(os.path.abspath(__file__))
PLUGIN_DIR = os.path.dirname(SCRIPTS_DIR)
SERVER_PATH = os.path.join(SCRIPTS_DIR, "server.py")
DIST_HTML = os.path.join(PLUGIN_DIR, "dist", "app.html")

sys.path.insert(0, SCRIPTS_DIR)
import server as srv  # noqa: E402


def _to_file_uri(abs_path: str) -> str:
    norm = os.path.abspath(abs_path).replace("\\", "/")
    if not norm.startswith("/"):
        norm = "/" + norm
    return "file://" + urllib.parse.quote(norm, safe="/:")


class PathNormalizationTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.mkdtemp(prefix="feo_path_test_")
        self.notepad = os.path.abspath(os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "notepad.exe"))

        self.chinese_dir = os.path.join(self.temp_dir, "中文 目录")
        os.makedirs(self.chinese_dir, exist_ok=True)
        self.chinese_file = os.path.join(self.chinese_dir, "测试 笔记.md")
        with open(self.chinese_file, "w", encoding="utf-8") as fh:
            fh.write("hello")

        self.hash_file = os.path.join(self.temp_dir, "C# test.txt")
        with open(self.hash_file, "w", encoding="utf-8") as fh:
            fh.write("hash")

    def tearDown(self):
        shutil.rmtree(self.temp_dir, ignore_errors=True)

    def _assert_path_eq(self, actual: str, expected: str):
        self.assertEqual(os.path.normcase(actual), os.path.normcase(expected))

    def test_standard_and_encoded_file_uris(self):
        self._assert_path_eq(srv.normalize_input_path("file:///C:/Windows/notepad.exe"), self.notepad)
        self._assert_path_eq(srv.normalize_input_path("file:///c%3A/Windows/notepad.exe#L5"), self.notepad)
        self._assert_path_eq(srv.normalize_input_path("file://C:/Windows/notepad.exe"), self.notepad)
        self._assert_path_eq(srv.normalize_input_path("file://localhost/C:/Windows/notepad.exe"), self.notepad)

    def test_chinese_space_and_hash_uris(self):
        chinese_uri = _to_file_uri(self.chinese_file) + "#L12-L30"
        self._assert_path_eq(srv.normalize_input_path(chinese_uri), os.path.abspath(self.chinese_file))

        hash_uri = _to_file_uri(self.hash_file) + "#L10-L20"
        self._assert_path_eq(srv.normalize_input_path(hash_uri), os.path.abspath(self.hash_file))

    def test_ide_uris_and_suffixes(self):
        self._assert_path_eq(srv.normalize_input_path("antigravity://file/C:/Windows/notepad.exe"), self.notepad)
        self._assert_path_eq(srv.normalize_input_path("vscode://file/C:/Windows/notepad.exe:10:5"), self.notepad)
        self._assert_path_eq(srv.normalize_input_path(r"C:\Windows\notepad.exe:42:10"), self.notepad)
        self._assert_path_eq(srv.normalize_input_path(r"C:\Windows\notepad.exe(42,10)"), self.notepad)
        self._assert_path_eq(srv.normalize_input_path(r'"C:\Windows\notepad.exe"'), self.notepad)
        self._assert_path_eq(srv.normalize_input_path("`C:\\Windows\\notepad.exe`"), self.notepad)

    def test_env_and_wsl_paths(self):
        self._assert_path_eq(srv.normalize_input_path(r"%WINDIR%\notepad.exe"), self.notepad)
        self._assert_path_eq(srv.normalize_input_path("/mnt/c/Windows/notepad.exe"), self.notepad)
        self.assertEqual(srv.normalize_input_path("not a real path"), "")


class TranscriptScannerTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.mkdtemp(prefix="feo_brain_test_")
        self.files_dir = os.path.join(self.temp_dir, "workspace")
        os.makedirs(self.files_dir, exist_ok=True)

        self.f1 = os.path.join(self.files_dir, "first.py")
        self.f2 = os.path.join(self.files_dir, "second.md")
        self.f3 = os.path.join(self.files_dir, "third.txt")
        self.hidden_thinking_file = os.path.join(self.files_dir, "thinking_only.txt")
        for f in (self.f1, self.f2, self.f3, self.hidden_thinking_file):
            with open(f, "w", encoding="utf-8") as fh:
                fh.write("x")

        conv_dir = os.path.join(self.temp_dir, "conv-1111", ".system_generated", "logs")
        os.makedirs(conv_dir, exist_ok=True)
        jsonl_path = os.path.join(conv_dir, "transcript.jsonl")

        records = [
            {
                "type": "USER_INPUT",
                "content": "<USER_REQUEST>\n帮我整理一下项目文件\n</USER_REQUEST>\n<ADDITIONAL_METADATA>\ntime\n</ADDITIONAL_METADATA>",
            },
            {
                "type": "PLANNER_RESPONSE",
                "thinking": f"Should ignore {_to_file_uri(self.hidden_thinking_file)}",
                "tool_calls": [{"args": _to_file_uri(self.hidden_thinking_file)}],
                "content": f"旧回复：[first.py]({_to_file_uri(self.f1)}#L1-L5) 与占位符 file:///...",
            },
            {
                "type": "PLANNER_RESPONSE",
                "content": (
                    f"最新回复：[second.md]({_to_file_uri(self.f2)})、"
                    f"{_to_file_uri(self.f3)} 和重复的 {_to_file_uri(self.f1)}"
                ),
            },
        ]
        with open(jsonl_path, "w", encoding="utf-8") as fh:
            for rec in records:
                fh.write(json.dumps(rec, ensure_ascii=False) + "\n")

    def tearDown(self):
        shutil.rmtree(self.temp_dir, ignore_errors=True)

    def test_scan_orders_newest_reply_first_and_filters_noise(self):
        res = srv.scan_recent_conversations(brain_dir=self.temp_dir, max_conversations=5)
        self.assertEqual(len(res["conversations"]), 1)
        self.assertEqual(res["conversations"][0]["title"], "帮我整理一下项目文件")
        self.assertEqual(res["selectedConversationId"], "conv-1111")

        paths = [item["path"] for item in res["conversationItems"]]
        expected = [
            os.path.abspath(self.f2),
            os.path.abspath(self.f3),
            os.path.abspath(self.f1),
        ]
        self.assertEqual(paths, expected)
        self.assertEqual(res["conversationItems"][0]["label"], "second.md")


class StdioProtocolTests(unittest.TestCase):
    def setUp(self):
        self.data_dir = tempfile.mkdtemp(prefix="feo_data_test_")

    def tearDown(self):
        shutil.rmtree(self.data_dir, ignore_errors=True)

    def _rpc(self, proc, req_id, method, params=None):
        msg = {"jsonrpc": "2.0", "id": req_id, "method": method}
        if params is not None:
            msg["params"] = params
        proc.stdin.write((json.dumps(msg, ensure_ascii=False) + "\n").encode("utf-8"))
        proc.stdin.flush()
        line = proc.stdout.readline().decode("utf-8")
        self.assertTrue(line, f"EOF waiting for response to {method}")
        return json.loads(line)

    def test_end_to_end_stdio_mcp(self):
        self.assertTrue(os.path.isfile(DIST_HTML), f"Missing built UI bundle: {DIST_HTML}")
        self.assertLess(os.path.getsize(DIST_HTML), 1024 * 1024)

        proc = subprocess.Popen(
            [sys.executable, "-u", SERVER_PATH, "--data-dir", self.data_dir],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        try:
            init_resp = self._rpc(proc, 1, "initialize", {"protocolVersion": "2025-06-18"})
            self.assertEqual(init_resp["result"]["protocolVersion"], "2025-06-18")
            self.assertIn("tools", init_resp["result"]["capabilities"])
            self.assertIn("resources", init_resp["result"]["capabilities"])

            # Notification must not emit a response
            notif = {"jsonrpc": "2.0", "method": "notifications/initialized"}
            proc.stdin.write((json.dumps(notif) + "\n").encode("utf-8"))
            proc.stdin.flush()

            ping_resp = self._rpc(proc, 2, "ping", {})
            self.assertEqual(ping_resp["id"], 2)
            self.assertEqual(ping_resp["result"], {})

            res_list = self._rpc(proc, 3, "resources/list", {})
            resources = res_list["result"]["resources"]
            self.assertEqual(len(resources), 1)
            self.assertEqual(resources[0]["uri"], srv.APP_URI)
            self.assertEqual(resources[0]["mimeType"], "text/html;profile=mcp-app")

            res_read = self._rpc(proc, 4, "resources/read", {"uri": srv.APP_URI})
            content_item = res_read["result"]["contents"][0]
            self.assertEqual(content_item["mimeType"], "text/html;profile=mcp-app")
            self.assertIn("File Explorer Opener", content_item["text"])
            self.assertEqual(content_item["_meta"]["ui"]["prefersBorder"], False)

            tools_resp = self._rpc(proc, 5, "tools/list", {})
            tools_by_name = {t["name"]: t for t in tools_resp["result"]["tools"]}
            self.assertEqual(
                set(tools_by_name.keys()),
                {"show_files", "open_file_explorer", "app_reveal_in_explorer", "app_copy_path", "app_refresh_panel"},
            )
            self.assertEqual(
                tools_by_name["show_files"]["_meta"]["ui"]["resourceUri"],
                srv.APP_URI,
            )
            self.assertNotIn("com.google.antigravity/ui", tools_by_name["show_files"]["_meta"])
            self.assertEqual(
                tools_by_name["open_file_explorer"]["_meta"]["com.google.antigravity/ui"]["entrypoints"],
                [
                    {"type": "aux_pane", "title": "File Explorer"},
                    {"type": "global", "title": "File Explorer"},
                ],
            )
            self.assertEqual(tools_by_name["app_reveal_in_explorer"]["_meta"]["ui"]["visibility"], ["app"])

            notepad = os.path.abspath(os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "notepad.exe"))
            show_resp = self._rpc(
                proc,
                6,
                "tools/call",
                {"name": "show_files", "arguments": {"title": "测试卡片", "files": [notepad]}},
            )
            sc_show = show_resp["result"]["structuredContent"]
            self.assertEqual(sc_show["mode"], "inline")
            self.assertEqual(len(sc_show["items"]), 1)
            self.assertEqual(os.path.normcase(sc_show["items"][0]["path"]), os.path.normcase(notepad))

            open_resp = self._rpc(proc, 7, "tools/call", {"name": "open_file_explorer", "arguments": {}})
            sc_open = open_resp["result"]["structuredContent"]
            self.assertEqual(sc_open["mode"], "panel")
            self.assertGreaterEqual(len(sc_open["historyItems"]), 1)

            refresh_resp = self._rpc(proc, 8, "tools/call", {"name": "app_refresh_panel", "arguments": {}})
            self.assertEqual(refresh_resp["result"]["structuredContent"]["mode"], "panel")
        finally:
            try:
                proc.stdin.close()
            except Exception:
                pass
            proc.wait(timeout=5)
            stderr_txt = proc.stderr.read().decode("utf-8", errors="replace")
            try:
                proc.stdout.close()
                proc.stderr.close()
            except Exception:
                pass
            self.assertEqual(proc.returncode, 0, f"Server exited {proc.returncode}, stderr: {stderr_txt}")


class ExplorerWindowSelectionTests(unittest.TestCase):
    def test_get_folder_display_name_and_list_windows(self):
        win_dir = os.environ.get("WINDIR", r"C:\Windows")
        display = srv._get_folder_display_name(win_dir)
        self.assertTrue(isinstance(display, str) and len(display) > 0)

        windows = srv._list_explorer_windows()
        self.assertIsInstance(windows, list)
        for item in windows:
            self.assertIsInstance(item, tuple)
            self.assertEqual(len(item), 2)
            self.assertIsInstance(item[0], int)
            self.assertIsInstance(item[1], str)

    def test_select_target_explorer_hwnd_priorities(self):
        before = [(100, "下载"), (200, "桌面")]

        after_new = [(300, "scripts"), (100, "下载"), (200, "桌面")]
        self.assertEqual(
            srv._select_target_explorer_hwnd(before, after_new, ["下载"], allow_title_match=True, allow_fallback=True),
            300,
        )

        after_title_changed = [(100, "下载"), (200, "scripts")]
        self.assertEqual(
            srv._select_target_explorer_hwnd(before, after_title_changed, ["下载"], allow_title_match=True, allow_fallback=True),
            200,
        )

        self.assertIsNone(
            srv._select_target_explorer_hwnd(before, before, ["桌面"], allow_title_match=False, allow_fallback=False)
        )
        self.assertEqual(
            srv._select_target_explorer_hwnd(before, before, ["桌面"], allow_title_match=True, allow_fallback=False),
            200,
        )

        self.assertIsNone(
            srv._select_target_explorer_hwnd(before, before, ["不存在的目录"], allow_title_match=True, allow_fallback=False)
        )
        self.assertEqual(
            srv._select_target_explorer_hwnd(before, before, ["不存在的目录"], allow_title_match=True, allow_fallback=True),
            100,
        )

        self.assertIsNone(
            srv._select_target_explorer_hwnd(before, [], ["桌面"], allow_title_match=True, allow_fallback=True)
        )


if __name__ == "__main__":
    unittest.main(verbosity=2)
