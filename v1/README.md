# 我的专属任务管理器 · V1.1

看看你装的几个 Windows 桌面插件有没有在跑，以及它们占了多少 CPU 和内存。独立运行，不依赖 DSH。

> 两个版本各自做了什么、V1.1 更新了什么：见 [CHANGELOG.md](CHANGELOG.md)。

## 现在监控的插件

| 插件 | 进程名（exe 文件名） |
|---|---|
| 任务栏透明 TB（TranslucentTB） | `TranslucentTB.exe` |
| 外设电量显示（BatteryHub） | `BatteryHub.exe` |

要再加一个插件：点窗口里的「识别插件…」按钮 —— 程序会自动扫描「正在运行的非系统程序」和「开机启动项」，弹出候选列表；勾选你的插件后点「确定」，名单就保存到同目录的 `plugins.json`，下次启动自动读回。

也可以手动改：在任务管理器「详细信息」的“名称”列查到 exe 文件名（或在 PowerShell 里 `Get-Process`），把名字加进 `process_monitor.py` 的 `TARGET_PROCESSES` 默认名单。

> `plugins.json` 保存的是你在界面上勾选的结果：`{"targets": ["batteryhub.exe", "translucenttb.exe"]}`。
> 文件不存在或内容坏了时，程序会退回代码里写的默认名单。想恢复默认，删掉这个文件即可。

> 为什么叫“候选”：Windows 没有「插件」这个正式分类，程序只能按特征把候选列出来，最后由你勾选确认。候选范围 = 和监控器在同一个登录会话里、exe 不在 `C:\Windows` 下的运行中程序 + 开机启动项里登记的程序；Python 解释器本身会被排除。

## 运行

```sh
python -m pip install -r requirements.txt
python process_monitor.py
```

界面里每一秒自动刷新一次。窗口关闭即退出。

## 我想改点东西，改哪里？

| 想做的事 | 改哪里（都在 `process_monitor.py` 顶部「配置区」） |
|---|---|
| 换监控对象 | 界面里点「识别插件…」勾选；或改 `TARGET_PROCESSES` 默认名单（写 exe 文件名，不区分大小写） |
| 换刷新速度 | `REFRESH_INTERVAL_MS`，毫秒；1000 = 1 秒 |
| 不统计自己 | `EXCLUDE_SELF`，True / False |
| 换排序 | `collect_targets()` 最后一行 `rows.sort(...)` |
| 换列名/列宽 | `build_ui()` 里的 `tree.heading(...)` / `tree.column(...)` |

## 几个数字的口径

- **CPU（整机 %）**：psutil 原生的单进程 CPU 是“单核 = 100%”，可以超过 100%；我们除以了逻辑核心数，所以这里显示的是整机占比，和 Windows 任务管理器一致，最大 100%。
- **内存（RSS）**：进程实际占在物理内存里的那部分（常驻内存），单位 MB。
- 新进程第一次采样 CPU 一定是 0.0，下一轮才正常 —— psutil 的机制，不是 bug。

## 测试

```sh
python -m unittest v1/test_process_monitor.py v1/test_plugin_discovery.py -v
```

单测用假的进程对象替换掉真实的 `psutil.process_iter`，不弹窗、不依赖机器上真的开着什么。
