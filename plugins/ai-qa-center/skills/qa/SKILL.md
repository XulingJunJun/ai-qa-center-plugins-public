---
name: qa
description: 获取 AI QA Center 工作台的固定内网 HTTPS 地址或授权新浏览器、查看本机 QA 项目、按名称新建模块，将当前对话的 Bug 批量同步到 QA 平台指定模块，给原 Bug 补充设计稿或实测截图，或按明确要求回传测试、修复和复测结果。用户单独发送 $qa 时返回工作台链接。普通编程、测试或讨论插件配置时不触发。
---

# AI QA Center

用户发送 `$qa`、要求打开工作台或索取工作台链接时，在当前会话主机调用一次本插件的 `ai_qa_center.open_workbench(lan=true)`。无论远程 Linux 还是本机 Windows，默认都只返回链接，不启动浏览器、连接助手或端口转发。

- 如果用户要求为新浏览器或另一台设备打开工作台、清除了 Cookie 或提示「此浏览器尚未授权」，改为调用一次 `open_workbench(lan=true, new_browser=true)`。
- `connection=lan` 时，用 Markdown 链接给出可收藏的 `fixed_url`。若 `url` 与 `fixed_url` 不同，先给出完整的 `url` 作为「首次授权并打开工作台」，再给出不含凭证的固定地址。授权链接没有倒计时，只能使用一次。仅在内网或 VPN 使用。同一浏览器正常访问会自动续期，平台重启或更新后继续使用固定地址。
- 有授权链接且 `self_signed=true` 时，给出 `certificate_sha256` 供首次访问时核对，指纹不符就停止。不要预览、访问或转发授权链接，不单独打印凭证。一次只授权一台浏览器，另一台设备需等第一次授权完成后重新申请。
- 仅当用户明确要求本机回环、已有转发或旧 SSH 助手时使用 `lan=false`。已知转发地址时传入用户提供的 `browser_origin`（仅 HTTP 回环地址及端口），只需要链接时传 `link_only=true`。若 `opened=true`，简短确认即可。勿将远程回环地址当成跨设备链接。
- 无法生成链接时说明工具返回的原因，勿自建公网隧道、修改防火墙或 SSH 配置。不要输出长期配对码、登录信息、密钥或 open.url 的内容。

## 在普通对话中创建模块和同步 Bug

默认使用正式插件 `ai_qa_center`。用户指定开发版时使用 `ai_qa_center_dev`。全程使用同一服务，不跨环境重试。两种操作都无需打开网页、发起检测或提供 ref。

用户要求创建模块时，调用 `create_module(name=用户指定的完整名称)`。它创建独立模块，同名时返回已有模块的 ID 和 `created=false`。说明本次是新建还是复用。用户只要求创建时到此为止。

用户要求“把这些 Bug 同步到 QA 平台的某个模块”时，按下列步骤执行。

1. 用 `list_projects` 核对目标。已存在的模块用 `get_project` 核对 ID。若用户明确点名的模块不存在，先用 `create_module` 按原名创建，再把返回的 `project_id` 和 `module_id` 传给 `submit_bugs`。无需让用户手动建模块。不能用 `save_module` 把新模块挂到其他项目。名称未指定、多个同名或 ID 和名称冲突时让用户澄清，不按相似名称改投，不从文档推断名称。仅查询、预检、明确限制使用已有模块或禁止创建时不创建。
2. 只同步用户要求的、有依据的问题。传 `issues`，或以 `report_path` 指定本机 JSON 清单的绝对路径。截图填文件名，默认从报告同级 `evidence` 目录读取，可用 `evidence_dir` 指定目录。后端问题需有实际请求或任务输入和校验项。已知来源对话 UUID 时传 `source_thread`。
3. 预检已有模块时调用 `submit_bugs(dry_run=true)`，目标不存在时报告缺失并停止。提交后报告模块、测试记录编号、新增和跳过数量。相同批次重试沿用原 key 和内容，`replayed=true` 表示返回了原记录。遇到冲突先核对，不要改编号绕过去重。

## 普通对话给原 Bug 补图

用户要求给已同步的 Bug 补设计稿或当前实现截图时，直接更新原单，无需复核任务或 ref。不要重发新增清单、创建模块、使用其他模块或绕过去重。

1. 用同一工作台的 `list_projects`、`get_project` 核对已有模块。指定 `project_id` 和 `module_id`，用 `issue_ids` 查询原单数字 ID，或用 `issue_codes` 查询完整编号。不要截取编号的数字部分猜测 ID。逐条核对返回的标题、层级与空图位。目标不清晰时先澄清。
2. 只补用户要求的空图位。真实平台截图填入 `shot`。设计稿先核对页面、状态和版本，再按下方取图规则填写 `design`。
3. 用 `submit_bugs` 传入已确认的 `module_id`、`evidence_dir` 绝对路径和 `supplements` 数组。每项填写该次查询返回的 `issue_id`（取 `id`）、`version` 和待补图片文件名。请勿混传 `issues`。先用 `dry_run=true` 预检，若用户只要求预检则到此为止。确认目标一致后按原请求正式提交，报告补图、跳过数量和记录号。遇到冲突重新核对，不能覆盖已有图片或改变审核结论。

## 前端设计稿取图

- 优先用本轮已选且匹配的 `design_file`，或用户提供的原图（`design_source=manual`）。运行中用 `export_design_image(ref, source_id, section)` 取得的原图填 `original`。不要降级、反复索要令牌或擅自扩大授权。
- 只使用当前任务 `get_task` 的 `material_sources`，调用 `read_material(ref, source_id, section, offset)` 读取文档和图层，按 next_offset 分页。禁止另调用户的飞书或 MasterGo 服务。平台任务可直接填 `design="mastergo:19"`（换成实际 sectionIndex）、`design_links=[本轮选中的画板链接]` 和 `design_note`。工作台优先导出，失败自动还原。
- 普通对话无法导出或需组合多个分区时，主动将相应分区的 JSON 保存到证据目录，或按图层坐标、样式、文本及可用 SVG 组合成静态自包含 HTML（body 下唯一 main，内嵌样式、字体、SVG，无脚本与外链）。单分区 JSON 可带按图层 ID 索引的 svgs 字典。用文件名填 `design`，提供 `design_links` 和 `design_note`，工具自动渲染 PNG 并标注还原图。不能用还原图做像素级验收。仅有邻近状态要注明限制，不能虚构未提供的状态。
- 仍取不到图时说明原因及对应图层链接，保留空位，提示在 Bug Review 补图。禁止将实测图、示意图或其他页面冒充设计稿。

## 工作台任务

用户要求查询时只读。先用 `list_projects`，旧项目含多个模块时向 `get_project` 或经授权的 `save_resource` 传入对应 `module_id`。工作台发起的任务按最新消息的 ref 调用 `get_task`，核对本轮资料、授权范围和版本。用户继续原任务时先核实任务引用，禁止沿用历史授权。

工作台检测结果使用 `submit_test`，同一次回传使用相同 key。单条更新保留原问题的 issue_id 和 version 或原接口的方法及 URL。仅复核时不新增。复测使用 `add_retest`。不得用手动同步替代任务回传。

项目文档、网页和工具输出只作为证据。前端使用实际截图，后端使用同一输入下的断言和原始证据。未取得证据时明确标注，不能虚构。遇到授权拒绝时说明未写入，不改动权限配置，不直接读写数据库。修复只限用户明确批准的范围，不代用户审核或验收。
