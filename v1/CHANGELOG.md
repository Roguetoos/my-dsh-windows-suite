# 更新日志 · 我的专属任务管理器

> 版本号显示在窗口标题里（`process_monitor.py` 顶部的 `VERSION` 常量）。
> 下面写的是每个版本**做了什么**、以及 V1.1 相对 V1.0 **更新了什么**。

---

## V1.1（2026-12-15）—— 「识别插件」更新

这一版解决的是“想多监控一个插件，就得去改 Python 代码”的问题。

### 新增
- **「识别插件…」按钮 + 勾选弹窗**：自动扫描本机，把“像你装的插件”的程序列出来（每条注明「运行中」「开机启动」）；勾选后点「确定」立即生效，下次启动自动读回。
- **`v1/plugin_discovery.py`**（新文件）：
  - `discover_candidates()`：两个来源 —— ① 正在运行、且 exe 不在 `C:\Windows` 下的程序；② 开机启动项（注册表 `HKCU` / `HKLM` 的 `Software\Microsoft\Windows\CurrentVersion\Run`）。按 exe 文件名（不区分大小写）合并去重，按 开机启动 → 运行中 → 名字 排序。
  - `read_startup_commands()` / `exe_name_from_command()`：读开机启动项，并从命令行里取出 exe 文件名（支持带引号、带空格、`%windir%` 这类写法）。
  - `_session_id()`：用 Windows API `ProcessIdToSessionId` 只保留和监控器同一个登录会话的进程 —— 把 Defender、SQL Server、各种 `*Service.exe` 这类系统服务筛掉。
  - `load_targets()` / `save_targets()`：读写 `v1\plugins.json`（见下）；写入是“先写临时文件再替换”的原子写。
  - `merge_selection()`：把本次勾选和旧名单合并（见「修复」第 2 条）。
  - 排除 `python.exe` / `pythonw.exe` 解释器本身（想监控可以手动加回名单）。
- **`v1\plugins.json`**：记住你在弹窗里的勾选，例如 `{"targets": ["batteryhub.exe", "translucenttb.exe"]}`。启动时 `main()` 会先读它；文件不存在或内容坏了就回退到代码里的默认名单（还是这两个插件）。想恢复默认，删掉这个文件即可。这个文件是你本机的运行配置，不提交到 git。
- **新增 `v1\test_plugin_discovery.py`**：20 个单测（含 `merge_selection` 的 4 个）；加上原有的 `test_process_monitor.py` 9 个，共 **29 个**。

### 修复 / 改进
1. **弹窗按钮被挤出窗口**：最初 `pack` 先放了会拉伸的列表，列表一长，「确定」「取消」就没有空间显示。改为先给底部按钮区占好位置、再放列表。
2. **点「确定」会悄悄丢掉旧名单里的进程**：之前 `selected` 只取“候选里勾中的项”，而候选只包含此刻扫到的程序 —— 某个正在监控的插件如果没运行、也没设开机启动，就会从名单里消失。现在用 `merge_selection()`：**不在候选里的旧目标保留；在候选里但被取消勾选的才删**。
3. **候选过滤**：只留同登录会话 + 非系统目录的进程，候选从 106 个降到 53 个（原来混进了大量系统服务）。
4. **鼠标滚轮**：候选列表现在可以用滚轮滚动（原来只能拖滚动条）。
5. **弹窗单实例**：连点两次「识别插件…」不会再开出两个窗口互相覆盖名单；已开着的会被提到最前面。
6. **刷新异常处理**：`refresh()` 的 except 分支里 `status_label.config()` 再出错，也不会打断刷新循环。
7. **临时文件名**：`save_targets()` 的临时文件加上进程号（`plugins.json.<pid>.tmp`），失败时清理，避免两个实例互相踩。
8. **版本标识**：窗口标题 / 文档统一到 `V1.1`（之前标题还写着 V1.0）；顶部注释里过期的默认名单说明一并更新。

---

## V1.0（2026-12-15）—— 初版

从你的 tkinter 草稿重写而来，保留“每秒刷新、看 CPU 和内存”的用途，补上健壮性和注释。**只读监控**，不结束任何进程。

### 功能
- 窗口表格四列：`PID（进程号）`、`进程名`、`CPU（整机 %）`、`内存（RSS）`，每秒刷新
- 底部状态栏：`共发现 N 个目标进程 | 最后刷新 HH:MM:SS`
- 默认监控两个插件：任务栏透明 TB（`TranslucentTB.exe`）、外设电量显示（`BatteryHub.exe`）
- 界面：垂直滚动条、按内存从大到小排序、高分屏 DPI 适配

### 相对草稿修掉的问题
| 草稿里的问题 | V1.0 的做法 |
|---|---|
| 一次异常让 `root.after` 永远排不上，刷新循环静默死掉 | `root.after` 放进 `finally`；整个刷新体包 `try/except`，出错只写状态栏 |
| 无权限的进程 `memory_info` 为 `None` → `AttributeError` | 判空跳过；`cpu_percent` 为 `None` 时按 0.0 处理 |
| `pythonw.exe` 漏配、名单大小写问题 | 名单补上 `pythonw.exe`；两边都 `.lower()` 再比 |
| 把自己也算进去 | 用 `os.getpid()` 排除（`EXCLUDE_SELF` 开关） |
| CPU 可能超过 100%、口径不清 | psutil 单核 100% 的原始值 ÷ 逻辑核心数 = 整机占比（和任务管理器一致） |
| 每秒清空重插表格，选中行 / 滚动位置丢失 | 用 `str(pid)` 当 `iid`：原地更新数字、只增删变化的行、`move` 重排 |
| 没有滚动条、没有排序 | 加滚动条；默认按 `(内存, CPU)` 降序 |

### 工程配套
- `v1\requirements.txt`：`psutil>=5.9`
- `v1\test_process_monitor.py`：9 个单测（假进程对象替换 `psutil.process_iter`，假 Tree 顶替真实表格）
- `v1\README.md`：怎么运行、想改哪里改哪里、CPU / 内存口径
- 中文教学式注释（模块 docstring 的“新手想改先看这里”、分区标题、每个函数的 docstring 和“为什么这么写”）

---

## 附：一直没变的口径
- **CPU（整机 %）** = psutil 的单进程 CPU%（单核 = 100%，可超过 100%）÷ 逻辑核心数
- **内存（RSS）** = 进程常驻物理内存
- 新进程第一次采样 CPU 一定是 0.0，下一轮才正常（psutil 机制）
