"""
plugin_discovery.py 的单元测试（不用弹窗、不依赖机器上真的开着什么）。

运行方式（在仓库根目录）：
    python -m unittest v1/test_plugin_discovery.py -v

思路和 test_process_monitor.py 一样：
- 用假进程 + 假的“开机启动项”替换掉真实数据，把每个分支都测到；
- 名单读写用临时目录里的假 plugins.json，不碰你真实的 v1/plugins.json。
"""

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import plugin_discovery as pd  # noqa: E402


# ------------------------- 造假的测试替身 -------------------------

class FakeProcess:
    """假装成 psutil.Process：只要有一个 .info 字典就够了。"""

    def __init__(self, info):
        self.info = info


def fake_process(pid, name, exe):
    return FakeProcess({"pid": pid, "name": name, "exe": exe})


# ------------------------- 命令行 -> exe 名字 -------------------------

class ExeNameFromCommandTest(unittest.TestCase):
    def test_quoted_path_with_args(self):
        self.assertEqual(
            pd.exe_name_from_command(r'"C:\Program Files\App\my app.exe" --minimized'),
            "my app.exe",
        )

    def test_unquoted_path_with_spaces_and_args(self):
        self.assertEqual(
            pd.exe_name_from_command(r"C:\Program Files\Some Tool\Some.util.exe --hidden"),
            "Some.util.exe",
        )

    def test_path_with_env_variable(self):
        self.assertEqual(
            pd.exe_name_from_command(r"%windir%\system32\SecurityHealthSystray.exe"),
            "SecurityHealthSystray.exe",
        )

    def test_empty_or_unterminated_returns_none(self):
        self.assertIsNone(pd.exe_name_from_command(""))
        self.assertIsNone(pd.exe_name_from_command('"C:\\unterminated'))


# ------------------------- 找候选 -------------------------

class DiscoverCandidatesTest(unittest.TestCase):
    def setUp(self):
        own_pid = os.getpid()
        self.fakes = [
            fake_process(
                100, "TranslucentTB.exe",
                r"C:\Program Files\WindowsApps\28017CharlesMilette.TranslucentTB_2026.4.0.0_x64__v826wp6bftszj\TranslucentTB.exe",
            ),
            fake_process(101, "svchost.exe", r"C:\Windows\System32\svchost.exe"),  # 系统目录 -> 排除
            fake_process(own_pid, "pythonw.exe", r"E:\tools\python\pythonw.exe"),  # 自己 -> 排除
            fake_process(102, "weird.exe", None),                                   # 读不到路径 -> 排除
            fake_process(103, "MsMpEng.exe", r"C:\Program Files\Windows Defender\MsMpEng.exe"),  # 别的会话 -> 排除
            fake_process(104, "python.exe", r"E:\tools\python\python.exe"),            # Python 解释器 -> 排除
        ]
        self.startup = [
            ("HKCU", r'"C:\Users\Mika\AppData\Local\Programs\BatteryHub\BatteryHub.exe"'),
            ("HKCU", r"C:\Program Files\Some Tool\Some.util.exe --hidden"),
        ]
        p1 = mock.patch.object(pd.psutil, "process_iter", side_effect=lambda *a, **k: iter(self.fakes))
        p2 = mock.patch.object(pd, "read_startup_commands", return_value=list(self.startup))
        # 假装“大多数进程和监控器在同一个会话(1)”，只有 pid 103 在另一个会话(2)
        p3 = mock.patch.object(pd, "_session_id", side_effect=lambda pid: 2 if pid == 103 else 1)
        for p in (p1, p2, p3):
            self.addCleanup(p.stop)
            p.start()

        self.items = pd.discover_candidates()
        self.by_exe = {item["exe"].lower(): item for item in self.items}

    def test_system_and_self_are_excluded(self):
        self.assertNotIn("svchost.exe", self.by_exe)   # C:\Windows 下面的不算
        self.assertNotIn("pythonw.exe", self.by_exe)   # 监控器自己不算
        self.assertNotIn("weird.exe", self.by_exe)     # 没有 exe 路径的不算
        self.assertNotIn("msmpeng.exe", self.by_exe)   # 别的登录会话里的（系统服务）不算
        self.assertNotIn("python.exe", self.by_exe)    # Python 解释器本身不算

    def test_same_session_process_is_kept_even_outside_system_dir(self):
        # 只要会话号相同，就算 exe 在 Program Files 里也应该被认出来（msmpeng 在这里被当作同会话）
        with mock.patch.object(pd, "_session_id", return_value=1):
            items = pd.discover_candidates()
        self.assertIn("msmpeng.exe", {item["exe"].lower() for item in items})

    def test_running_program_found(self):
        item = self.by_exe["translucenttb.exe"]
        self.assertTrue(item["running"])
        self.assertFalse(item["startup"])
        self.assertTrue(item["path"].endswith("TranslucentTB.exe"))

    def test_startup_entries_are_candidates(self):
        self.assertTrue(self.by_exe["batteryhub.exe"]["startup"])
        self.assertTrue(self.by_exe["some.util.exe"]["startup"])
        self.assertFalse(self.by_exe["batteryhub.exe"]["running"])

    def test_sorted_startup_then_running_then_name(self):
        self.assertEqual(
            [item["exe"].lower() for item in self.items],
            ["batteryhub.exe", "some.util.exe", "translucenttb.exe"],
        )

    def test_same_exe_from_both_sources_is_merged(self):
        # 同一个程序既在运行又在开机启动项里 -> 合并成一条，两个标记都是 True
        extra = self.startup + [(
            "HKCU",
            r'"C:\Program Files\WindowsApps\28017CharlesMilette.TranslucentTB_2026.4.0.0_x64__v826wp6bftszj\TranslucentTB.exe"',
        )]
        with mock.patch.object(pd, "read_startup_commands", return_value=extra):
            items = pd.discover_candidates()
        matches = [item for item in items if item["exe"].lower() == "translucenttb.exe"]
        self.assertEqual(len(matches), 1)
        self.assertTrue(matches[0]["running"])
        self.assertTrue(matches[0]["startup"])


# ------------------------- 名单存取 -------------------------

class TargetsFileTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = os.path.join(self.tmp.name, "plugins.json")

    def test_roundtrip(self):
        pd.save_targets(self.path, ["BatteryHub.exe", "translucenttb.exe", " translucenttb.exe "])
        self.assertEqual(pd.load_targets(self.path), ["batteryhub.exe", "translucenttb.exe"])

    def test_file_format(self):
        pd.save_targets(self.path, ["BatteryHub.exe"])
        with open(self.path, "r", encoding="utf-8") as fh:
            self.assertEqual(json.load(fh), {"targets": ["batteryhub.exe"]})

    def test_missing_file_returns_none(self):
        self.assertIsNone(pd.load_targets(os.path.join(self.tmp.name, "nope.json")))

    def test_broken_json_returns_none(self):
        with open(self.path, "w", encoding="utf-8") as fh:
            fh.write("{ not json")
        self.assertIsNone(pd.load_targets(self.path))

    def test_wrong_shape_returns_none(self):
        with open(self.path, "w", encoding="utf-8") as fh:
            json.dump(["translucenttb.exe"], fh)
        self.assertIsNone(pd.load_targets(self.path))

    def test_empty_list_is_kept_as_empty(self):
        pd.save_targets(self.path, [])
        self.assertEqual(pd.load_targets(self.path), [])


# ------------------------- 勾选结果与旧名单的合并 -------------------------

class MergeSelectionTest(unittest.TestCase):
    """「识别插件」点确定时，把勾选结果和旧名单合并的规则。"""

    def test_previous_targets_not_in_candidates_are_kept(self):
        # 候选里只有 bar/baz；旧名单里的 foo 不在候选里 -> 保留
        # bar 在候选里但没勾 -> 去掉；baz 新勾上
        merged = pd.merge_selection(
            shown_exes=["bar.exe", "baz.exe"],
            checked_exes=["baz.exe"],
            previous_targets=["foo.exe", "bar.exe"],
        )
        self.assertEqual(merged, ["baz.exe", "foo.exe"])

    def test_checking_adds_and_unchecking_removes(self):
        merged = pd.merge_selection(
            shown_exes=["foo.exe", "bar.exe"],
            checked_exes=["foo.exe"],
            previous_targets=["bar.exe"],
        )
        self.assertEqual(merged, ["foo.exe"])

    def test_case_insensitive_and_deduplicated(self):
        merged = pd.merge_selection(
            shown_exes=["Bar.EXE"],
            checked_exes=["BAR.exe"],
            previous_targets=["bar.exe"],
        )
        self.assertEqual(merged, ["bar.exe"])

    def test_empty_check_with_no_candidates_keeps_previous(self):
        # 一个候选都没有的时候点确定：旧名单原样保留，不会被清空
        merged = pd.merge_selection([], [], ["TranslucentTB.exe", "BatteryHub.exe"])
        self.assertEqual(merged, ["batteryhub.exe", "translucenttb.exe"])


if __name__ == "__main__":
    unittest.main()
