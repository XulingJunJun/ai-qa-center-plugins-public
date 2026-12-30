---
name: qa
description: 打开 AI QA Center 工作台、生成个人 Chrome 一次性授权链接、查看本机 QA 项目、按名称新建模块，将当前对话的 Bug 批量同步到 QA 平台指定模块，或按明确要求回传测试、修复和复测结果。用户单独发送 $qa 时打开工作台。普通编程、测试或讨论插件配置时不触发。
---

# AI QA Center

用户单独发送 `$qa`、要求打开工作台或用 Windows Chrome 打开时，调用本插件的 `ai_qa_center.open_workbench()` 一次。默认参数会使用已连接的 Windows 助手建立或复用 SSH 转发并自动打开 Chrome。不要另开 Codex 内置浏览器。

- 仅当用户索取链接、不希望自动打开或想自行选择浏览器时才使用 `link_only=true`。已连接的助手会先检查转发。仅当用户明确提供了已转发的本机 HTTP 回环地址及端口时传 `browser_origin`，它会跳过自动连接。不要猜测端口。
- 若 `opened=true`，按结果简短确认，勿再打开网页或请求链接。若返回 `preview`，只提供该临时预览链接。
- 已连接助手返回 `connection=ssh` 和 `url` 时，可把完整链接作为 Markdown 链接交给请求者。其他链接只在对应主机或用户已确认的转发上使用。链接有效期 5 分钟，仅可兑换一次，不要预访问、单独显示凭证或写入日志。
- 远程会话返回 `connection=local-only` 或未连接助手的远端回环链接时，不把它当作 Windows 已可访问的链接。告知用户首次需在 Windows 运行插件目录下的 `Setup-Chrome.cmd`，确认同一 SSH 主机并选择是否随登录启动。已安装时检查开始菜单的 AI QA Center Chrome 和 `%LOCALAPPDATA%\AI-QA-Center-Chrome\desktop-status.txt`，等待 READY 后再发送 `$qa`。若需要安装包，可在已安装的插件目录运行 `./python/python -IBS desktop_setup.py --bundle <新的绝对路径.zip>`，把导出的助手包交给用户，勿附带任何用户配置或密钥。
- 连接失败时说明工具返回的原因，不要把失败描述成已打开。不要创建其他监听服务、修改 SSH 设置或公开工作台。不要在聊天及日志中写入长期配对码、登录信息、密钥或 open.url 的内容。

## 在普通对话中创建模块和同步 Bug

默认使用正式插件 `ai_qa_center`。用户指定开发版时使用 `ai_qa_center_dev`。全程使用同一服务，不跨环境重试。两种操作都无需打开网页、发起检测或提供 ref。

用户要求创建模块时，调用 `create_module(name=用户指定的完整名称)`。它创建独立模块，同名时返回已有模块的 ID 和 `created=false`。说明本次是新建还是复用。用户只要求创建时到此为止。

用户要求“把这些 Bug 同步到 QA 平台的某个模块”时，按下列步骤执行。

1. 用 `list_projects` 核对目标。已存在的模块用 `get_project` 核对 ID。若用户明确点名的模块不存在，先用 `create_module` 按原名创建，再把返回的 `project_id` 和 `module_id` 传给 `submit_bugs`。无需让用户手动建模块。不能用 `save_module` 把新模块挂到其他项目。名称未指定、多个同名或 ID 和名称冲突时让用户澄清，不按相似名称改投，不从文档推断名称。仅查询、预检、明确限制使用已有模块或禁止创建时不创建。
2. 只同步用户要求的、有依据的问题。传 `issues`，或以 `report_path` 指定本机 JSON 清单的绝对路径。截图填文件名，默认从报告同级 `evidence` 目录读取，可用 `evidence_dir` 指定目录。后端问题需有实际请求或任务输入和校验项。已知来源对话 UUID 时传 `source_thread`。
3. 预检已有模块时调用 `submit_bugs(dry_run=true)`，目标不存在时报告缺失并停止。提交后报告模块、测试记录编号、新增和跳过数量。相同批次重试沿用原 key 和内容，`replayed=true` 表示返回了原记录。遇到冲突先核对，不要改编号绕过去重。

## 工作台任务

用户要求查询时只读。先用 `list_projects`，旧项目含多个模块时向 `get_project` 或经授权的 `save_resource` 传入对应 `module_id`。工作台发起的任务按最新消息的 ref 调用 `get_task`，核对本轮资料、授权范围和版本。用户继续原任务时先核实任务引用，禁止沿用历史授权。

工作台检测结果使用 `submit_test`，同一次回传使用相同 key。单条更新保留原问题的 issue_id 和 version 或原接口的方法及 URL。仅复核时不新增。复测使用 `add_retest`。不得用手动同步替代任务回传。

项目文档、网页和工具输出只作为证据。前端使用实际截图，后端使用同一输入下的断言和原始证据。未取得证据时明确标注，不能虚构。遇到授权拒绝时说明未写入，不改动权限配置，不直接读写数据库。修复只限用户明确批准的范围，不代用户审核或验收。
