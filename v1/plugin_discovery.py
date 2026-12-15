"""
plugin_discovery.py —— 自动找出“可能是我装的插件”的候选。

为什么叫“候选”而不是“识别结果”？
    Windows 里没有“插件”这个正式分类，没有任何字段写着“这是插件”。
    所以这里只能用特征来猜：
        * 正在运行、而且 exe 不在 Windows 系统目录里的程序
        * 在“开机启动项”里登记过的程序（注册表 HKCU/HKLM 的 Run 键）
    把两个来源按 exe 文件名合并去重，最后交给用户在界面上勾选确认。

本模块只负责“找候选”和“存取名单”，不创建任何界面。
"""

import json
import os

import psutil

try:
    # winreg 只有 Windows 才自带；导入失败说明不在 Windows 上
    import winreg
except ImportError:  # pragma: no cover - 非 Windows 环境
    winreg = None


# 内置默认名单：plugins.json 不存在（还没在界面上勾选过）时使用。
DEFAULT_TARGETS = ["translucenttb.exe", "batteryhub.exe"]

# 保存用户勾选结果的 JSON 文件，和本文件放在同一个目录（v1\plugins.json）。
PLUGINS_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "plugins.json")

# 开机启动项（Run 键）所在的注册表位置。
# 每个元素：(根键, 路径标签)。真正的根键在 read_startup_commands() 里按 winreg 取。
RUN_KEY_PATHS = [
    ("HKCU", r"Software\Microsoft\Windows\CurrentVersion\Run"),
    ("HKLM", r"Software\Microsoft\Windows\CurrentVersion\Run"),
]


# ---------------------------------------------------------------- 开机启动项

def read_startup_commands():
    """读取开机启动项，返回 [(根键名, 命令行), ...]。

    例如 ("HKCU", '"C:\\Users\\Mika\\...\\BatteryHub.exe"')。
    注册表读不到（没权限、键不存在）就当作没有，不抛异常。
    """
    if winreg is None:
        return []

    found = []
    for root_name, subkey in RUN_KEY_PATHS:
        root = winreg.HKEY_CURRENT_USER if root_name == "HKCU" else winreg.HKEY_LOCAL_MACHINE
        try:
            with winreg.OpenKey(root, subkey) as key:
                index = 0
                while True:
                    try:
                        _name, value, _kind = winreg.EnumValue(key, index)
                    except OSError:
                        break  # 枚举到头了
                    if isinstance(value, str) and value.strip():
                        found.append((root_name, value))
                    index += 1
        except OSError:
            continue  # 这个键读不到，跳过
    return found


def exe_name_from_command(command):
    """从一行启动命令里取出 exe 文件名（只要文件名，不要路径）。

    能处理这几种写法：
        "C:\\Program Files\\App\\my app.exe" --minimized   -> my app.exe
        D:\\Program Files\\Some Tool\\Some.util.exe        -> Some.util.exe
        %windir%\\system32\\SecurityHealthSystray.exe     -> SecurityHealthSystray.exe
    解析不出来就返回 None。
    """
    text = (command or "").strip()
    if not text:
        return None

    if text[0] == '"':
        # 带引号：取第一对引号之间的部分
        end = text.find('"', 1)
        if end == -1:
            return None
        target = text[1:end]
    else:
        # 不带引号：路径里可能有空格，所以从 ".exe" 的位置往前切
        cut = text.lower().find(".exe")
        target = text[: cut + 4] if cut != -1 else text.split()[0]

    name = target.replace("/", "\\").rsplit("\\", 1)[-1].strip()
    return name or None


# ---------------------------------------------------------------- 找候选

def _session_id(pid):
    """查一个进程属于哪个 Windows 登录会话（同一个会话 = 同一个用户桌面里的进程）。

    用 Windows API 的 ProcessIdToSessionId。查不到（没权限 / 进程刚退出 / 不是 Windows）
    就返回 None。

    为什么要这个：Defender、SQL Server、各种 *Service.exe 这些系统服务也跑在
    C:\\Windows 外面，光看 exe 路径排不掉；它们和我们的桌面不在同一个会话里，
    用会话号一筛就能分出去。
    """
    try:
        import ctypes
        kernel32 = ctypes.windll.kernel32
        session = ctypes.c_ulong()
        if kernel32.ProcessIdToSessionId(pid, ctypes.byref(session)) == 0:
            return None
        return session.value
    except Exception:
        return None


# Python 解释器本身不是“插件”，不列进候选（想监控 python 的话，手动把名字加进名单即可）
_INTERPRETER_NAMES = {"python.exe", "pythonw.exe"}


def discover_candidates():
    """扫描本机，返回“像插件”的候选列表（按开机启动 → 运行中 → 名字排序）。

    每一项是一个字典：
        {
            "exe": "TranslucentTB.exe",   # 进程名（exe 文件名）
            "label": "TranslucentTB",     # 给界面显示的名字（默认去掉 .exe）
            "running": True,              # 现在在不在跑
            "startup": False,             # 是不是开机启动项
            "path": "...\\TranslucentTB.exe"  # 看到的 exe 路径（可能为空）
        }
    """
    system_root = os.environ.get("SystemRoot", r"C:\Windows").rstrip("\\/").lower()
    own_pid = os.getpid()
    own_session = _session_id(own_pid)
    candidates = {}

    def ensure(exe_name):
        """按 exe 名（小写）拿一个候选；没有就新建。这样两个来源会自动合并。"""
        key = exe_name.lower()
        item = candidates.get(key)
        if item is None:
            label = exe_name[:-4] if key.endswith(".exe") else exe_name
            item = {"exe": exe_name, "label": label, "running": False, "startup": False, "path": ""}
            candidates[key] = item
        return item

    # 来源一：正在运行的程序
    for proc in psutil.process_iter(["pid", "name", "exe"]):
        try:
            info = proc.info
            exe_path = info.get("exe")
            if not exe_path:
                continue  # 系统进程有时读不到路径，跳过
            pid = info.get("pid")
            if pid == own_pid:
                continue  # 不把监控器自己列进来
            lowered = exe_path.replace("/", "\\").lower()
            if lowered.startswith(system_root + "\\"):
                continue  # Windows 系统目录里的程序不算“你装的插件”
            if own_session is not None and _session_id(pid) != own_session:
                # 只留和监控器在同一个登录会话里的进程：把系统服务（找不到会话 / 别的会话）筛掉
                continue
            name = info.get("name") or os.path.basename(exe_path)
            if name.lower() in _INTERPRETER_NAMES:
                continue  # Python 解释器本身不算插件
            item = ensure(name)
            item["running"] = True
            if not item["path"]:
                item["path"] = exe_path
        except (psutil.NoSuchProcess, psutil.AccessDenied, psutil.ZombieProcess):
            continue  # 进程刚好退出 / 没权限：跳过这一个

    # 来源二：开机启动项
    for _root_name, command in read_startup_commands():
        name = exe_name_from_command(command)
        if not name:
            continue
        ensure(name)["startup"] = True

    # 排序：开机启动的排前面，然后是在跑的，最后按名字字母序
    return sorted(
        candidates.values(),
        key=lambda item: (not item["startup"], not item["running"], item["exe"].lower()),
    )


# ---------------------------------------------------------------- 名单的存取

def merge_selection(shown_exes, checked_exes, previous_targets):
    """把弹窗里勾选的结果，和上一次的监控名单合并成新名单。

    为什么需要合并：弹窗里只列出“这次扫到的候选”。如果某个已经在监控的
    进程现在既没运行、又没登记开机启动，它就不会出现在候选里 ——
    直接拿勾选项当新名单，会把它悄悄删掉。所以：
      * 出现在候选里、但没勾的  -> 从名单里去掉（用户明确不选了）
      * 出现在候选里、勾了的    -> 进入新名单
      * 不在候选里的旧目标      -> 原样保留
    返回去重后的小写名字，按字母排序。
    """
    shown = {name.strip().lower() for name in shown_exes if isinstance(name, str) and name.strip()}
    checked = {name.strip().lower() for name in checked_exes if isinstance(name, str) and name.strip()}
    kept = {
        name.strip().lower()
        for name in previous_targets
        if isinstance(name, str) and name.strip() and name.strip().lower() not in shown
    }
    return sorted(checked | kept)


def load_targets(path=PLUGINS_FILE):
    """从 plugins.json 读回用户勾选过的名单。

    返回 exe 名字的小写列表；文件不存在、读不了或内容坏掉则返回 None
    （调用方看到 None 就退回内置默认名单）。
    """
    try:
        with open(path, "r", encoding="utf-8") as fh:
            data = json.load(fh)
    except (OSError, ValueError):
        # 文件不存在(FileNotFoundError)、没权限、JSON 格式坏了 —— 都当作“没有保存过”
        return None

    if not isinstance(data, dict) or not isinstance(data.get("targets"), list):
        return None

    cleaned = []
    for name in data["targets"]:
        if isinstance(name, str) and name.strip():
            cleaned.append(name.strip().lower())
    return cleaned


def save_targets(path, exes):
    """把用户勾选的名单写进 plugins.json（原子写：先写临时文件再替换）。"""
    targets = sorted({name.strip().lower() for name in exes if isinstance(name, str) and name.strip()})

    directory = os.path.dirname(os.path.abspath(path))
    os.makedirs(directory, exist_ok=True)
    # 临时文件名带上进程号：万一同时开了两个程序，它们不会抢同一个临时文件
    tmp_path = f"{path}.{os.getpid()}.tmp"
    try:
        with open(tmp_path, "w", encoding="utf-8") as fh:
            json.dump({"targets": targets}, fh, ensure_ascii=False, indent=2)
        os.replace(tmp_path, path)  # 替换的一瞬间完成，不会写出半截文件
    except OSError:
        try:
            os.remove(tmp_path)      # 失败了就把半截临时文件清掉
        except OSError:
            pass
        raise
    return targets
