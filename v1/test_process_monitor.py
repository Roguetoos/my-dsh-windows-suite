"""
process_monitor.py 的单元测试（不用弹窗、不用真的开着进程）。

运行方式（在仓库根目录）：
    python -m unittest v1/test_process_monitor.py -v

思路：
- 用“假进程对象”替换真实的 psutil.process_iter，就能精确控制它返回什么，
  从而把每个分支（大小写、无权限、自己、消失……）都测到。
- 表格用 FakeTree 顶替真实的 tkinter 表格，也能验证“原地更新”的逻辑。
"""

import os
import sys
import types
import unittest
from pathlib import Path
from unittest import mock

# 让 `import process_monitor` 找得到同目录下的文件（不管从哪个目录运行测试）
sys.path.insert(0, str(Path(__file__).resolve().parent))
import process_monitor as pm  # noqa: E402


# ------------------------- 造假的测试替身 -------------------------

class FakeProcess:
    """假装成一个 psutil.Process：只需要有一个 .info 字典就够了。"""

    def __init__(self, info):
        self.info = info


def fake_process(name, pid, cpu, memory_mb):
    """造一个假进程。

    - memory_mb 传 None 表示“没权限读内存”（psutil 会把该字段填成 None）
    - cpu 传 None 表示“没采样到 CPU”
    """
    memory_info = (
        None
        if memory_mb is None
        else types.SimpleNamespace(rss=int(memory_mb * pm.BYTES_PER_MB))
    )
    return FakeProcess({
        "pid": pid,
        "name": name,
        "cpu_percent": cpu,
        "memory_info": memory_info,
    })


class FakeTree:
    """假装成 tkinter 的 Treeview，只实现 update_tree() 用到的那几个方法。"""

    def __init__(self):
        self.rows = {}      # iid -> values
        self.order = []     # 行在表格里的显示顺序

    def exists(self, iid):
        return iid in self.rows

    def item(self, iid, values=None):
        self.rows[iid] = values

    def insert(self, parent, index, iid=None, values=None):
        self.rows[iid] = values
        self.order.append(iid)

    def get_children(self):
        return tuple(self.order)

    def delete(self, iid):
        del self.rows[iid]
        self.order.remove(iid)

    def move(self, iid, parent, index):
        self.order.remove(iid)
        self.order.insert(index, iid)


# ------------------------- 采集数据这一层 -------------------------

class CollectTargetsTest(unittest.TestCase):
    def setUp(self):
        self.own_pid = os.getpid()
        # 测试用一套独立的“名单”，不依赖 process_monitor.py 里真实配置的监控对象 ——
        # 这样以后你把 TARGET_PROCESSES 改成别的插件，这些测试依然成立。
        # addCleanup 会在每个测试结束后自动把名单改回原来的样子。
        self.addCleanup(setattr, pm, "TARGET_PROCESSES", pm.TARGET_PROCESSES)
        pm.TARGET_PROCESSES = ["python.exe", "pythonw.exe", "node.exe"]
        # 造 6 个假进程，覆盖所有分支：
        self.fakes = [
            fake_process("python.exe", 100, 50.0, 100.0),       # 正常
            fake_process("PythonW.EXE", 200, None, 30.0),       # 大写名字 + CPU 为 None
            fake_process("NODE.EXE", 300, 100.0, 500.0),        # 大写名字 + 原始 CPU 100
            fake_process("explorer.exe", 400, 1.0, 999.0),      # 不在名单里
            fake_process("python.exe", self.own_pid, 1.0, 10.0),  # 监控程序自己
            fake_process("python.exe", 500, 1.0, None),         # 没权限读内存
        ]
        # 用假的 process_iter 换掉真实的 psutil.process_iter
        patcher = mock.patch.object(
            pm.psutil, "process_iter", side_effect=lambda *a, **k: iter(self.fakes)
        )
        self.addCleanup(patcher.stop)
        patcher.start()

        self.rows = pm.collect_targets()
        self.by_pid = {row["pid"]: row for row in self.rows}

    def test_keeps_only_target_processes_case_insensitive(self):
        # 只留下名单里的进程；大小写不同也要命中
        self.assertEqual({row["pid"] for row in self.rows}, {100, 200, 300})

    def test_excludes_own_process(self):
        # 监控程序自己（own_pid）不能出现
        self.assertNotIn(self.own_pid, self.by_pid)

    def test_skips_row_when_memory_is_none(self):
        # 没权限读内存的 pid 500 被跳过，不是显示 0 MB
        self.assertNotIn(500, self.by_pid)

    def test_missing_cpu_becomes_zero(self):
        # CPU 为 None 时按 0.0 处理
        self.assertEqual(self.by_pid[200]["cpu"], 0.0)

    def test_cpu_is_converted_to_whole_machine_share(self):
        # 原始 CPU 50 → 整机占比 50 / 核心数
        self.assertAlmostEqual(self.by_pid[100]["cpu"], 50.0 / pm.CPU_COUNT)
        # 原始 CPU 100 → 整机占比 100 / 核心数
        self.assertAlmostEqual(self.by_pid[300]["cpu"], 100.0 / pm.CPU_COUNT)

    def test_sorted_by_memory_descending(self):
        # 内存：300=500MB > 100=100MB > 200=30MB
        self.assertEqual([row["pid"] for row in self.rows], [300, 100, 200])

    def test_vanishing_process_is_skipped(self):
        # 进程在遍历的一瞬间消失：psutil 会抛 NoSuchProcess，
        # 我们应该跳过它、继续，而不是让整个刷新崩掉。
        class Vanishing:
            @property
            def info(self):
                raise pm.psutil.NoSuchProcess(pid=999)

        patcher = mock.patch.object(
            pm.psutil, "process_iter", side_effect=lambda *a, **k: iter([Vanishing()])
        )
        patcher.start()
        self.addCleanup(patcher.stop)
        self.assertEqual(pm.collect_targets(), [])


# ------------------------- 界面更新这一层 -------------------------

class UpdateTreeTest(unittest.TestCase):
    def setUp(self):
        # 把全局的 tree 临时换成 FakeTree；测完自动换回去
        self.addCleanup(setattr, pm, "tree", pm.tree)
        pm.tree = FakeTree()

    def test_inserts_rows_in_given_order(self):
        pm.update_tree([
            {"pid": 2, "name": "node.exe", "cpu": 1.0, "memory_mb": 20.0},
            {"pid": 1, "name": "python.exe", "cpu": 2.0, "memory_mb": 10.0},
        ])
        self.assertEqual(pm.tree.order, ["2", "1"])

    def test_updates_in_place_and_removes_gone_rows(self):
        pm.update_tree([
            {"pid": 1, "name": "python.exe", "cpu": 1.0, "memory_mb": 10.0},
            {"pid": 2, "name": "node.exe", "cpu": 1.0, "memory_mb": 20.0},
        ])
        # 第二轮：pid 2 结束了，pid 3 新出现，pid 1 的数字变了
        pm.update_tree([
            {"pid": 3, "name": "pythonw.exe", "cpu": 0.0, "memory_mb": 30.0},
            {"pid": 1, "name": "python.exe", "cpu": 5.0, "memory_mb": 12.5},
        ])
        # 行按新顺序重排，消失的 2 没了，1 的数字被更新
        self.assertEqual(pm.tree.order, ["3", "1"])
        self.assertEqual(pm.tree.rows["1"], (1, "python.exe", "5.0%", "12.5 MB"))
        self.assertNotIn("2", pm.tree.rows)


if __name__ == "__main__":
    unittest.main()
