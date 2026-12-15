"""
我的专属任务管理器 · V1.1
========================

一句话：每隔一秒，看看你关心的几个 Windows 插件（默认是 任务栏透明 TranslucentTB、
外设电量显示 BatteryHub）有没有在跑，并把它们的 CPU 和内存占用显示在一个表格里。
窗口右下角的「识别插件…」按钮会扫描候选、勾选后把你的名单记在 plugins.json 里。

怎么运行
--------
1. 只装一次依赖：   python -m pip install psutil
2. 启动：           python process_monitor.py

新手想自己改，先看这里
----------------------
* 想监控别的程序     -> 用「识别插件…」按钮勾选；或改下面的 TARGET_PROCESSES（写 exe 文件名）
* 想刷新快/慢一点     -> 改 REFRESH_INTERVAL_MS（毫秒，1000 = 1 秒）
* 不想统计自己       -> 改 EXCLUDE_SELF
* 想改表格列 / 表头  -> 看 build_ui() 里的 tree.heading / tree.column
* 想改 CPU 的算法    -> 看 collect_targets() 里“CPU 口径”那段注释
* 想改排序规则       -> 看 collect_targets() 最后一行 rows.sort(...)
* 更新记录           -> 看同目录的 CHANGELOG.md

整个文件分成四块，从上到下读就行：
    1) 配置区       —— 你以后最常改的地方
    2) 采集进程数据 —— collect_targets()，只算数据，不碰界面
    3) 界面         —— build_ui() 搭表格，update_tree() 填数据，open_plugin_dialog() 管「识别插件」
    4) 刷新循环     —— refresh() 每秒跑一次，最后是启动入口

另外同目录的 plugin_discovery.py 负责“找候选插件”和读写 plugins.json 名单。
"""

import os
import time
import tkinter as tk
from tkinter import messagebox, ttk

try:
    import psutil
except ModuleNotFoundError:
    # 没装 psutil 时，给一句人话提示，而不是一屏红色 traceback。
    raise SystemExit(
        "缺少依赖 psutil。请在命令行执行：\n"
        "    python -m pip install psutil\n"
        "装好后再运行本程序。"
    )

# 同目录下的 plugin_discovery.py：负责扫描候选插件、读写 plugins.json 名单。
# “同目录”能直接 import，是因为运行脚本时 Python 会把脚本所在目录放进 sys.path。
from plugin_discovery import (  # noqa: E402
    DEFAULT_TARGETS,
    PLUGINS_FILE,
    discover_candidates,
    load_targets,
    merge_selection,
    save_targets,
)


# ============================ 1. 配置区 ============================
# 这一块都是“常量”：全大写的名字是一种约定，表示“这里放的是可以改的配置”。

# 程序版本号：窗口标题会显示它。发新版时改这里（更新记录见 CHANGELOG.md）。
VERSION = "V1.1"

# 要盯住的进程名称（exe 的文件名，不是窗口标题）。匹配时不区分大小写。
# 怎么查一个插件的进程名：任务管理器 -> 详细信息 -> “名称”列；
# 或者在 PowerShell 里执行 Get-Process，看 ProcessName 那一列。
#
# 现在盯的是两个 Windows 桌面插件：
#   translucenttb.exe —— 任务栏透明 TB（TranslucentTB，微软商店版）
#   batteryhub.exe    —— 外设电量显示（BatteryHub）
#
# 以后要再加插件，只需要往这个列表里加一个字符串，例如：
#   TARGET_PROCESSES = ["translucenttb.exe", "batteryhub.exe", "新插件的.exe"]
# 想同时看 python / node，就把 "python.exe"、"node.exe" 加回去即可。
#
# 注意：这只是“还没在界面上勾选过”时的默认名单。一旦你用窗口里的
# 「识别插件…」按钮勾选并点了确定，启动时就会改读同目录下的 plugins.json
#（读写名单的代码在 plugin_discovery.py 的 load_targets / save_targets）。
TARGET_PROCESSES = list(DEFAULT_TARGETS)

# 每次刷新之间间隔多少毫秒。1000 毫秒 = 1 秒。
REFRESH_INTERVAL_MS = 1000

# 是否把“监控程序自己”从列表里排除掉。
# 不排除的话，这个窗口本身是一个 pythonw.exe；如果监控名单里也有 pythonw.exe，
# 它就会把自己也算进去 —— 这不算错，只是容易让人误会“我明明没开别的 python 啊”。
EXCLUDE_SELF = True

# 1 MB = 1024 * 1024 字节。psutil 给的内存数字单位是字节，除以它变成 MB 好读。
BYTES_PER_MB = 1024 * 1024

# 逻辑 CPU 核心数（比如 8 核 16 线程就是 16）。
# psutil 的 cpu_percent 是“单核 = 100%”，这颗 CPU 全开可以到 1600%。
# 为了和 Windows 任务管理器的口径一致，后面会除以这个数，换算成“整机占比 0~100%”。
CPU_COUNT = psutil.cpu_count() or 1

# 表格的列（顺序就是显示顺序）。想加列的话：这里加一个名字，
# 再到 build_ui() 和 update_tree() 里各补一行就行。
COLUMNS = ("pid", "name", "cpu", "memory")


# ========================= 2. 采集进程数据 =========================

def collect_targets():
    """扫描系统进程，返回“目标进程”的数据列表。

    返回值示例（每个元素是一个字典）：
        [
            {"pid": 1234, "name": "python.exe", "cpu": 0.3, "memory_mb": 25.4},
            ...
        ]

    cpu       是“整机占比”：0~100 的浮点数，100 表示所有核心都吃满。
    memory_mb 取进程的 RSS（常驻内存），也就是此刻真正占在物理内存里的那部分。

    注意：这个函数只管算数据，不创建任何界面控件 —— 这样才好在测试里单独跑它。
    """
    targets = {name.lower() for name in TARGET_PROCESSES}  # 统一转小写，后面比较不怕大小写
    own_pid = os.getpid()                                  # 我们自己这个进程的编号
    rows = []

    # process_iter 会遍历系统里所有进程。给它一个“字段名单”，它内部会一次性批量取，
    # 比一个一个进程去问快得多。
    # 关键点：某个字段因为“没权限”读不到时，psutil 会把它填成 None（而不是报错）。
    for proc in psutil.process_iter(["pid", "name", "cpu_percent", "memory_info"]):
        try:
            info = proc.info
            name = info.get("name")
            if not name or name.lower() not in targets:
                continue                                   # 不是要盯的进程，跳过

            pid = info["pid"]
            if EXCLUDE_SELF and pid == own_pid:
                continue                                   # 跳过监控程序自己

            memory_info = info.get("memory_info")
            if memory_info is None:
                # 没权限读内存（比如系统进程）：这一行就不显示，免得数字骗人。
                continue

            # ---- CPU 口径 ----
            # info["cpu_percent"] 是 psutil 按“上一次采样到现在”这段时间算出来的。
            # 新进程第一次采样一定拿到 0.0，下一轮（1 秒后）才是真实值 —— 正常现象。
            # 原始值 100 = 1 个逻辑核全满；除以核心数 = 整机占比 0~100，和任务管理器一致。
            raw_cpu = info.get("cpu_percent") or 0.0
            cpu_share = raw_cpu / CPU_COUNT

            memory_mb = memory_info.rss / BYTES_PER_MB

            rows.append({
                "pid": pid,
                "name": name,
                "cpu": cpu_share,
                "memory_mb": memory_mb,
            })
        except (psutil.NoSuchProcess, psutil.AccessDenied, psutil.ZombieProcess):
            # 进程在遍历的这一瞬间正好退出了 / 没权限看 / 变成了僵尸进程：
            # 跳过它，继续看下一个，绝对不能让一行坏数据把整次刷新搞崩。
            continue

    # 按内存从大到小排（内存一样大就比 CPU）。想换排序规则，改这一行就行。
    rows.sort(key=lambda row: (row["memory_mb"], row["cpu"]), reverse=True)
    return rows


# ============================ 3. 界面 ============================
# 界面相关的对象建成全局变量，refresh() 和 update_tree() 要用。
# （新手提示：全局变量不是好习惯，但 tkinter 这种“回调函数”风格里用起来最直白，
#   V1.0 先这样，等你熟了可以把它封进一个 class 里。）

root = None          # 整个窗口
tree = None          # 中间的表格
status_label = None  # 底部状态栏
_plugin_dialog = None  # 当前开着的「识别插件」弹窗（防止连点开出好几个）


def build_ui():
    """创建窗口、表格、滚动条和状态栏。只在启动时调用一次。"""
    global root, tree, status_label

    # 让界面跟着系统缩放走，高分屏上文字不糊。
    # 这是 Windows 专属的小技巧，写在 try 里：万一不是 Windows 也不影响程序。
    try:
        import ctypes
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except Exception:
        pass

    root = tk.Tk()
    root.title(f"我的专属任务管理器 · {VERSION}")
    root.geometry("640x420")

    # ttk 主题和字体。clam 是 tkinter 自带、各个平台上都长得一样的主题。
    style = ttk.Style()
    style.theme_use("clam")
    style.configure("Treeview", rowheight=25, font=("Segoe UI", 10))
    style.configure("Treeview.Heading", font=("Segoe UI", 10, "bold"))

    # 用一个 Frame 容器把“表格 + 滚动条”装在一起，方便一起布局。
    table_frame = tk.Frame(root)
    table_frame.pack(pady=10, padx=10, fill=tk.BOTH, expand=True)

    tree = ttk.Treeview(table_frame, columns=COLUMNS, show="headings")

    # 表头文字（想改列的名字就改这里）
    tree.heading("pid", text="PID（进程号）")
    tree.heading("name", text="进程名")
    tree.heading("cpu", text="CPU（整机 %）")
    tree.heading("memory", text="内存（RSS）")

    # 每一列的宽度和对齐方式（anchor: center 居中，w 靠左）
    tree.column("pid", width=100, anchor="center")
    tree.column("name", width=150, anchor="w")
    tree.column("cpu", width=120, anchor="center")
    tree.column("memory", width=130, anchor="center")

    # 滚动条：把它的滚动 绑到 表格的 yview（上下滚动），把表格的滚动位置 绑回 滚动条
    scrollbar = ttk.Scrollbar(table_frame, orient=tk.VERTICAL, command=tree.yview)
    tree.configure(yscrollcommand=scrollbar.set)

    tree.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
    scrollbar.pack(side=tk.RIGHT, fill=tk.Y)

    # 底部状态栏
    status_label = tk.Label(root, text="正在初始化…", anchor="w", bd=1, relief=tk.SUNKEN)
    status_label.pack(side=tk.BOTTOM, fill=tk.X)

    # 状态栏上面的一小条：放「识别插件…」按钮。
    # （tk.Button 的 command 填函数名，不加括号 —— 点的时候 Tk 才去调用它。）
    button_bar = tk.Frame(root)
    button_bar.pack(side=tk.BOTTOM, fill=tk.X, padx=10, pady=(0, 6))
    tk.Button(button_bar, text="识别插件…", command=open_plugin_dialog).pack(side=tk.RIGHT)

    return root


def update_tree(rows):
    """把数据写进表格。

    和“先清空再重插”不同：这里用进程号(pid)当作每一行的身份证(iid)。
    - 还活着的进程：原地更新数字，不删不插
    - 新冒出来的进程：insert 一行
    - 已经不在了的：delete 那一行
    - 最后用 move 把它们按新顺序摆好（Treeview 没有“设置排序”的方法，只能挪位置）

    好处：你选中的那一行不会每秒被取消选中，滚动条也不会弹回顶部。
    """
    seen = set()  # 记下这次出现过的 pid，等会儿用来删掉消失的行

    for row in rows:
        iid = str(row["pid"])  # iid 必须是字符串
        seen.add(iid)
        values = (
            row["pid"],
            row["name"],
            f'{row["cpu"]:.1f}%',
            f'{row["memory_mb"]:.1f} MB',
        )
        if tree.exists(iid):
            tree.item(iid, values=values)                    # 老行：只改数字
        else:
            tree.insert("", tk.END, iid=iid, values=values)  # 新行

    # 刚才没有出现过的行 = 进程已经结束，删掉
    for iid in tree.get_children():
        if iid not in seen:
            tree.delete(iid)

    # 按 rows 的顺序重新排列（挪到第 0、1、2… 的位置上）
    for index, row in enumerate(rows):
        tree.move(str(row["pid"]), "", index)


# ========================== 4. 刷新循环 ==========================

def refresh():
    """每秒被调用一次：取最新数据 -> 更新表格 -> 排好下一次刷新。"""
    try:
        rows = collect_targets()
        update_tree(rows)
        status_label.config(
            text=f"共发现 {len(rows)} 个目标进程 | 最后刷新: {time.strftime('%H:%M:%S')}"
        )
    except Exception as error:  # 任何意外都只显示在状态栏
        # 出错时不要把程序弄停。状态栏里写清楚原因，并且告诉用户还在重试。
        try:
            status_label.config(text=f"刷新失败：{error}（仍会继续重试）")
        except Exception:
            pass  # 窗口正在关闭时状态栏可能已经不在了，忽略
    finally:
        # ★ 最关键的一行：不管上面成没成功，都把“下一次刷新”排上。
        #   如果这行只写在 try 里面，一旦出错，循环就永远停了 ——
        #   界面停在最后一帧、没有任何提示，这是第一版里最隐蔽的 bug。
        root.after(REFRESH_INTERVAL_MS, refresh)


def _on_plugin_dialog_destroy(event):
    """「识别插件」弹窗被关掉（确定 / 取消 / 右上角 X）时，忘掉它。"""
    global _plugin_dialog
    if event.widget is _plugin_dialog:
        _plugin_dialog = None


def open_plugin_dialog():
    """弹出「识别插件…」窗口：列出自动扫描到的候选，勾选后保存为监控名单。

    数据流：
        discover_candidates()  ->  勾选（Checkbutton）
        -> 确定 -> save_targets() 写 plugins.json -> 改 TARGET_PROCESSES
        -> 下一秒 refresh() 自动按新名单显示
    """
    global TARGET_PROCESSES, _plugin_dialog

    # 弹窗已经开着？把它提到最前面就行，不再开第二个。
    # （开两个的话，先后点确定会互相覆盖名单。）
    if _plugin_dialog is not None:
        try:
            if _plugin_dialog.winfo_exists():
                _plugin_dialog.lift()
                _plugin_dialog.focus_set()
                return
        except tk.TclError:
            pass  # 已经被销毁了，当它不存在

    # 第一步：扫描。万一扫的时候出错，弹个提示框，不要把主界面弄崩。
    try:
        candidates = discover_candidates()
    except Exception as error:
        messagebox.showerror("识别插件", f"扫描失败：{error}")
        return

    dialog = tk.Toplevel(root)          # 在主窗口上面再开一个子窗口
    dialog.title("识别插件 · 勾选你要监控的")
    dialog.geometry("560x460")
    dialog.transient(root)              # 跟着主窗口，最小化时一起最小化
    _plugin_dialog = dialog             # 记住这个弹窗，防止连点开出第二个
    dialog.bind("<Destroy>", _on_plugin_dialog_destroy)  # 关掉时清掉记录

    tk.Label(
        dialog,
        text="下面是从「正在运行的程序」和「开机启动项」里找到的候选。\n"
             "勾选你的插件后点「确定」；下次启动会自动记住。",
        justify="left", anchor="w",
    ).pack(fill=tk.X, padx=10, pady=(10, 6))

    # Tk 的 pack 小技巧：先给「底部按钮区」占好位置，最后再 pack 可伸缩的列表。
    # 否则列表内容一长，后 pack 的按钮会被挤出窗口、看不见也点不到。
    buttons = tk.Frame(dialog)
    buttons.pack(side=tk.BOTTOM, fill=tk.X, padx=10, pady=10)

    # 可滚动的勾选列表：Canvas（画布）+ 内部 Frame + 滚动条
    list_frame = tk.Frame(dialog)
    list_frame.pack(fill=tk.BOTH, expand=True, padx=10)
    canvas = tk.Canvas(list_frame, highlightthickness=0)
    scrollbar = ttk.Scrollbar(list_frame, orient=tk.VERTICAL, command=canvas.yview)
    inner = tk.Frame(canvas)            # 所有 Checkbutton 都放这个里面

    # 内部 Frame 大小一变（添加了选项），就告诉 Canvas 可滚动区域有多大
    inner.bind("<Configure>", lambda _event: canvas.configure(scrollregion=canvas.bbox("all")))
    canvas.create_window((0, 0), window=inner, anchor="nw")
    canvas.configure(yscrollcommand=scrollbar.set)
    canvas.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
    scrollbar.pack(side=tk.RIGHT, fill=tk.Y)

    # 鼠标滚轮也能滚这个候选列表（滚轮事件会从子控件冒泡到弹窗这一层）
    dialog.bind("<MouseWheel>", lambda event: canvas.yview_scroll(int(-event.delta / 120), "units"))

    chosen = {name.lower() for name in TARGET_PROCESSES}
    vars_by_exe = {}                    # exe 名字 -> 这个勾选框的变量（1=勾上，0=没勾）
    if not candidates:
        tk.Label(inner, text="没有找到候选程序。").pack(anchor="w", padx=6, pady=6)

    for item in candidates:
        var = tk.IntVar(value=1 if item["exe"].lower() in chosen else 0)
        vars_by_exe[item["exe"]] = var
        notes = []
        if item["running"]:
            notes.append("运行中")
        if item["startup"]:
            notes.append("开机启动")
        note = f"　（{' · '.join(notes)}）" if notes else ""
        tk.Checkbutton(inner, text=f'{item["exe"]}{note}', variable=var, anchor="w").pack(anchor="w", padx=4)

    def confirm():
        """点「确定」时执行：把勾选的名单存盘并立即生效。"""
        global TARGET_PROCESSES
        shown = [item["exe"] for item in candidates]
        checked = [exe for exe, var in vars_by_exe.items() if var.get() == 1]
        # 注意用 merge_selection 而不是直接拿 checked：不在候选里的旧目标（此刻没运行、
        # 也没开机启动）要保留下来，否则会被这一下「确定」悄悄删掉。
        selected = merge_selection(shown, checked, TARGET_PROCESSES)
        try:
            save_targets(PLUGINS_FILE, selected)
        except OSError as error:
            messagebox.showerror("识别插件", f"保存名单失败：{error}")
            return
        TARGET_PROCESSES = selected     # 全局名单换掉，下一秒 refresh() 就用新名单
        dialog.destroy()

    # 两个按钮放进上面已经占好位的 buttons 框里
    tk.Button(buttons, text="确定", width=10, command=confirm).pack(side=tk.RIGHT, padx=(6, 0))
    tk.Button(buttons, text="取消", width=10, command=dialog.destroy).pack(side=tk.RIGHT)


def main():
    """程序入口：读保存的名单 -> 搭界面 -> 立刻刷新一次 -> 进入主循环等事件。"""
    global TARGET_PROCESSES
    # 之前点「确定」保存过名单（plugins.json 存在且内容合法）就用它；
    # 否则保留配置区里写的默认名单。
    saved = load_targets(PLUGINS_FILE)
    if saved is not None:
        TARGET_PROCESSES = saved

    build_ui()
    refresh()        # 立刻画第一屏（此刻 CPU 会显示 0.0，1 秒后才有真实数字）
    root.mainloop()  # 停在事件循环里：等你关窗口，或者等定时器来叫 refresh()


# 只有“直接运行这个文件”才启动界面；被别的程序 import（比如测试）时不会弹窗。
if __name__ == "__main__":
    main()
