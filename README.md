# DSH Windows 套件

DeepSeek Harness 的 Windows 能力合集：**一个 bundle，多个组件**，每个组件把一件 Windows 上的事包装成一个 Agent 可直接调用的工具。

## 设计取舍

| 决定 | 理由 |
|---|---|
| PowerShell 作为执行层 | 不引入原生模块、不需要编译，从 Win10 到 Win11 自带 PowerShell 5.1 |
| 每个组件一个 `.ps1` + 一个工具 | 加组件 = 加一个脚本 + 一个包装，互不影响 |
| `config.components` 控制加载 | 合集变长时，单个会话不必为所有组件付代价 |
| 组件加载失败只跳过，不致命 | 一个组件坏了，整包仍然可用 |

## 现有组件

| 组件 | 工具 | 作用 | 是否改动系统 |
|---|---|---|---|
| `screenshot` | `windows_screenshot` | 截图到 PNG，返回路径、像素尺寸、字节数 | 否 |

## 安装

```sh
dsh plugin --profile desktop add link:D:\Gitwarehouse\my-dsh-windows-suite
```

开发期用 `link:` 指向本目录，改动重启即生效。

## 配置

在 profile 的 patch 层给这一行加 `config`，只启用想要的组件：

```yaml
- id: dsh-windows-suite
  config:
    components: [screenshot]
```

留空或不写则启用全部组件。

## 目录

```
index.js             # 组件注册表 + 插件入口
lib/powershell.js    # powershell.exe 子进程封装，stdout 约定为 JSON
scripts/*.ps1        # 每个组件一个脚本
v1/                  # 我的专属任务管理器（独立 Python 程序，V1.0 → V1.1）
```

## v1：我的专属任务管理器（独立 Python 程序）

一个独立于 DSH 的 tkinter 小工具：每秒刷新你装的 Windows 插件（默认 TranslucentTB、BatteryHub）的 CPU 与内存占用。V1.1 起可以用「识别插件…」按钮自动发现候选并勾选，名单记在 `v1/plugins.json`。

- 使用说明：[v1/README.md](v1/README.md)
- 更新日志（V1.0 做了什么、V1.1 更新了什么）：[v1/CHANGELOG.md](v1/CHANGELOG.md)
