# 在 Windows 使用 AI QA Center

先确认 Codex 会话运行在哪台电脑上。工作台会在同一台主机上运行，浏览器可以在 Windows 本机使用。

| Codex 会话 | 安装位置 | 打开方式 |
| --- | --- | --- |
| Windows 本机会话 | 在 Windows 安装插件 | 发送 `$qa`，使用默认浏览器 |
| 远程 Linux SSH 会话 | 在 Linux 安装插件，在 Windows 设置连接助手 | 在远程会话发送 `$qa`，助手自动打开 Windows Chrome |

## 在 Windows 本机安装

1. 使用 Windows x64 登录 Codex 桌面版，选择本机工作区。
2. 在插件市场管理中选择「添加市场」，粘贴以下地址。需要选择分支时使用 `main`。

   ```text
   https://github.com/XulingJunJun/ai-qa-center-plugins-public.git
   ```

3. 选择 **AI QA Center**，安装并启用。在本机新建对话，发送 `$qa`，首次使用时按提示确认工具权限。

也可按 [命令行安装步骤](README.md#也可以用命令行安装) 操作。桌面版和命令行任选一种即可。

首次启动需要联网。启动器按需从 [GitHub Releases v0.9.2](https://github.com/XulingJunJun/ai-qa-center-plugins-public/releases/tag/v0.9.2) 通过 HTTPS 下载运行组件，校验 SHA-256 后缓存。仓库 ZIP 可能不包含所有离线依赖。若安装成功但工作台没有启动，请先确认这台电脑能访问 GitHub 发布文件。

工作台默认打开系统浏览器。若希望自行选择浏览器，发送「只给我 QA 工作台链接」，在 5 分钟内用目标浏览器打开返回的一次性链接即可。请勿分享链接。

## 从 Windows Chrome 自动连接远程 Linux 工作台

第一次在 Windows 设置连接助手，之后直接在远程会话发送 `$qa`。工作台、仓库和测试记录留在 Linux 上。Windows 仅用来打开页面时无需再安装一套工作台。

### 准备

- 在目标 Linux 用户的默认 `~/.codex` 中安装并启用 [AI QA Center](README.md#在-codex-桌面版安装)，确保该主机能下载运行组件。
- Windows 需要 Google Chrome 和系统 OpenSSH 客户端。请确认可以用 SSH 密钥或 `ssh-agent` 登录同一 Linux 账号。只支持交互式密码的连接无法在后台自动恢复。
- 如果使用自定义端口、密钥路径或跳板机，请先在 Windows OpenSSH 中配置主机别名。为助手选择不带其他端口转发规则的主机配置。

### 首次设置

1. 在 Windows 下载 [AI-QA-Center-Chrome-0.9.2-Windows.zip](https://github.com/XulingJunJun/ai-qa-center-plugins-public/releases/download/v0.9.2/AI-QA-Center-Chrome-0.9.2-Windows.zip)，完整解压后双击 `Setup-Chrome.cmd`。
2. 选 **1** 安装并连接。公开版没有预填主机，请输入自己的 SSH 别名或 `用户名@主机`。确认目标并核对首次连接显示的 SSH 主机指纹。助手不会保存 SSH 密码或私钥。
3. 若希望每次登录 Windows 后自动连接，选择 **Y**。默认关闭此选项。也可从 Windows 开始菜单手动启动 **AI QA Center Chrome**。
4. 提示「助手已连接」后即可关闭设置窗口。在对应的 Linux SSH 会话中发送 **`$qa`**。助手会建立或复用本机端口转发，核对工作台实例，再用 Chrome 打开一次性授权链接。

发送「只给我 QA 工作台链接」时，助手会检查连接并返回链接，不会另开标签页。工作台及转发都只监听回环地址，请勿将工作台端口公开到网络。

助手仅连接你确认的主机。同一 Linux 系统账号一次只接受一台电脑的助手连接。多人共用同一 Linux 账号和 Codex 配置时会共用工作台，请各自使用独立系统账号。

### 断线、切换主机和卸载

网络恢复后，助手会尝试恢复同一工作台的转发，不会重复打开 Chrome。若旧端口已被占用或服务重启，请再发一次 `$qa` 获取可用地址。

在 Windows 资源管理器地址栏输入 `%LOCALAPPDATA%\AI-QA-Center-Chrome`，打开 `desktop-status.txt` 查看状态。

| 状态 | 处理方式 |
| --- | --- |
| `READY` | 在同一主机的 Codex 会话发送 `$qa`。 |
| `RETRY` | 正在重连。检查网络、SSH 密钥或代理、Chrome 和远程插件。 |
| `BUSY` | 该账号已有助手连接。先在原电脑停止助手，再从开始菜单启动。 |
| `STOPPED` | 如需使用，从开始菜单重新启动助手。 |

再次运行 `Setup-Chrome.cmd`，选 **1** 更新助手或切换主机，选 **2** 停止并关闭登录启动，选 **3** 卸载助手。远程插件与 Windows 助手分别更新。停止或卸载助手不会删除远端项目或更改 SSH 配置。

## 使用和维护

- 工作台启动后，在「模块配置」添加资料和获准测试的环境。飞书、MasterGo、浏览器取证和测试回传按需授权。详细流程见 [第一次检测](README.md#第一次检测)。
- Windows 本机工作台的默认数据目录为 `%LOCALAPPDATA%\AI-QA-Center\studio`。使用自定义 `CODEX_HOME` 时可能另设子目录。切换 Codex 账号不会自动切换同一系统配置下的数据库。
- 无法打开本机工作台时，请检查会话所属主机、插件启用状态、Codex 登录和默认浏览器。排查问题时可以查看运行目录中的 `service.log`，不要公开原始日志或授权链接。
- 等任务结束后再[升级或卸载插件](README.md#更新停用和卸载)。卸载插件会保留个人工作台数据。单独配置过外部工具的成员还应复核连接和授权。
