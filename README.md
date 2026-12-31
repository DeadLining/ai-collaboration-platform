# 协作台 · 第二阶段

个人 Gerrit 连接、需求与任务、AI 自动登记和开发看板。默认服务地址 [http://127.0.0.1:8100](http://127.0.0.1:8100)。本机开发版，仅监听回环地址。已支持真实 Gerrit SSH 只读查询，尚无后台全量同步。

[需求文档](docs/企业级需求与AI研发协作平台-PRD.md) · [开发规格](docs/dev-spec/README.md) · [配置示例](.env.example)

首次启动前可用 `COLLAB_DB_PORT=55484 make bootstrap` 指定数据库端口。已有环境调整时同步修改 .env 中的 COLLAB_DB_PORT 和 DATABASE_URL。工作台端口由 COLLAB_PORT 配置，客户端通过 login --url 或 COLLAB_URL 指向对应地址。Git 远端名默认为 origin，可通过 COLLAB_REMOTE 指定。本机运维引用的密钥路径由 GERRIT_LOCAL_KEY 设置，默认 ~/.ssh/id_rsa，同目录应有对应的 .pub 文件。个人网页配置不受此路径影响。

![两个执行记录的测试看板](docs/board.png)

## 使用

1. 在本机浏览器打开服务。数据库为空时创建首个账号，登录名为 3–40 位小写英文、数字、点、下划线或短横线，密码至少 12 字符。初始化后登录页不开放注册。请在可信本机上初始化，不要转发未初始化的端口。
2. 在「我的连接」填写个人 Gerrit 用户名，生成专用密钥或导入无口令 OpenSSH 专用密钥。把公钥添加到自己的 Gerrit 账号，再点测试连接。新建项目时自动使用当前用户的已验证连接，选择仓库、分支即可保存。未配置时只能先创建空项目。项目支持改名、修改绑定、归档和重新启用。进行中的工作须先结束才能移除对应绑定或归档项目。
3. 在平台目录执行下列命令创建另一位用户。密码交互输入。进入项目成员页，添加其登录账号，设置只读、可执行或可配置权限。不能移除最后一位有配置权限的用户。

~~~sh
./ops/manage user2 小周
~~~

4. 在开发看板点击登记工作，可手工填写摘要、客户端与工作类型。点击自己的卡片可以填写结果并结束。手动登记没有心跳，需手工结束。项目全貌和我的工作可按仓库、用户、摘要、AI 和上报文件搜索。列表 15 秒刷新，后台页暂停。
5. 在 AI 接入页签发 7 天设备令牌。只显示一次，丢失时撤销重发。不要复制到聊天、项目文件或命令行参数。使用系统钥匙串保存；同一地址再次登录会替换当地凭据。每个设备令牌仅绑定一个用户和一个项目，切换项目需切换令牌。

## 通过启动器自动登记

在本项目根目录执行前 3 行，最后两行在要开发的仓库执行。可将 codex 换成其他前台 AI 命令。启动器不读取原始聊天和终端输出，摘要由你提供，项目成员可见。

~~~sh
COLLAB="$PWD/collab"
"$COLLAB" login --url http://127.0.0.1:8100
"$COLLAB" doctor
cd /path/to/your/repository
"$COLLAB" exec --intent "修复导出任务重试" -- codex
~~~

- 按 origin 的主机、SSH 端口和仓库路径匹配当前令牌的有效绑定。多个目标分支时传 --binding 和 doctor 输出的绑定 ID。显式选择也不能绕过仓库匹配。无匹配或多匹配时自动选择失败，命令不会启动。
- 每次 exec 代表一项独立意图，先登记并打印其他进行中记录，再启动子进程。每 60 秒续心跳，超过 180 秒无心跳或设备被撤销标为失联。子进程退出码写入卡片，退出并不代表代码通过评审。已启动的子进程不会因平台掉线被强制终止。
- 如果客户端有可配置钩子，可以分别运行下列命令。相同设备、session、key 和相同内容在活动期间复用 RUN。把稳定会话和独立任务 ID 替换到示例中。钩子须从 start 返回的 JSON 捕获 run_id，定时执行 heartbeat，结束后执行 end。平台不会自动修改机器上的任何 AI 配置。命令行机器也可通过进程环境 COLLAB_URL 和 COLLAB_TOKEN 指定连接，启动器会移除传给被启动进程的 COLLAB_TOKEN。
- 目前没有自动拦截编辑动作。未通过启动器或钩子接入的会话不可见，同一个长会话内部的新提示也不会自动拆成多个任务。文件路径仅在明确调用 progress 时上报。不要上报密钥、敏感路径或源码。

~~~sh
"$COLLAB" start --session session-id --key intent-id --client "我的 AI" --intent "检查导出失败"
"$COLLAB" heartbeat RUN_ID
"$COLLAB" progress RUN_ID --done "完成接口检查" --file src/export.ts
"$COLLAB" end RUN_ID --done "已交接"
~~~

## 构建、测试和恢复

依赖 Python 3.12、uv、Node.js 22.12+、npm、Docker Compose、make。运行目录固定为本项目根目录。首次运行 make bootstrap，然后 make dev。后续启动直接 make dev。端口 8100（工作台）和 55483（项目专用 PostgreSQL 16）。Ctrl+C 停止前台应用，然后 make down 停止数据库，保留数据卷。请一同保管 .env 和数据库卷，勿把 .env 纳入版本控制。首次生成的凭据随卷使用，不要在已有卷时重新生成。

- make check 构建 Web、检查类型和 Python 代码，运行隔离 SQLite 测试。make integration 使用专属 PostgreSQL 数据库中的随机测试 schema 和临时回环端口，运行含真实子进程的测试，结束后移除本次创建的测试 schema。
- make seed 可选，仅初始化隔离演示库 .local/demo.db，两用户 user1 / user2 的本地演示密码保存在 .local/demo-login。执行两次不重复创建。要体验演示库，构建后执行 DATABASE_URL=sqlite:///.local/demo.db .venv/bin/uvicorn server.api:app --port 8101。请勿在此模式下用默认 ops/manage 操作正式数据库。
- 手动运行 uvicorn、alembic 或 server.manage 不会自动加载 .env。未指定 DATABASE_URL 时默认 SQLite。日常使用 make dev 和 ./ops/manage 保持连接一致。

## 从想法到关闭

1. 需求管理 → 想法池，记录、搁置或归入需求。也可直接新建需求，填目标、边界、优先级，每行一条验收项，竖线后写核验方法。
2. 添加开发或调研任务，选择仓库和覆盖的验收项，依赖只能引用当前需求中的已有任务。发布时检查所有验收项都有必需任务覆盖。修改时保留历史版本，发布新版会要求重新核验。
3. 领取后复制启动命令。在 AI 接入页完成令牌设置，在目标仓库中运行。新令牌包含 work.list 等权限，第一阶段的令牌不会自动扩权。可执行 "$COLLAB" work 查看已授权的需求和任务。执行 "$COLLAB" exec --task 任务ID -- codex 时平台自动带入标题、工作类型、仓库绑定，重查远端分支并在启动前登记。启动后工作进程可读 COLLAB_RUN_ID 和 COLLAB_TASK_ID，退出不自动验收。不同任务独立启动。
4. MCP 使用本地 stdio。命令为平台目录下 collab 的绝对路径，参数为 mcp。工作目录须为目标 Git 仓库。登录后使用系统钥匙串，禁止把令牌直接写进客户端配置。start 接受 intent、session、intent_key、read、task_id、binding_id，后三项可选。work 接受 action、payload 和可选 expected_version，支持 work.list、run.get、run.heartbeat、run.end、progress.report 等。AI 不可发布、配置密钥或验收。启动器自动登记，MCP 需要客户端主动调用，不要对同一任务同时使用两种入口。
5. 在需求详情查看报告。代码任务输入 Gerrit 评审号按需核对，验证最新版本已合入后填写测试结果和对应的完整 SHA。当前测试结果是用户人工声明。调研任务可确认报告，无需伪造代码变更。退回时按失败项生成返工任务，全部通过后单独关闭。支持搁置、恢复、取消和重开。
6. 当前版本按任务单个评审核对，保留操作和版本记录。后续需补多变更关联、全量 diff、自动测试证据、跨任务范围锁和真实客户端编辑拦截。

## SSH 配置与隔离

部署时在 .env 设置 GERRIT_ENDPOINT（公司域名:端口）和 GERRIT_PROJECTS（允许的仓库路径，以逗号分隔），宿主机必须已信任该主机的 SSH 指纹。不得配置全局 SSH 用户或回退身份。仓库下拉列表取允许范围与个人 Gerrit 可见项目的交集。新用户不会继承现有用户的连接。公司实例由部署统一配置，个人配置保存用户名、密钥引用或加密专用密钥。

用 make bootstrap 生成 .local/profile.key，权限 0600，与数据库分开保管和备份。专用密钥使用 Fernet 加密后入库，调用时写入临时私有目录，正常结束清理。只有本机运维入口可预置本机 SSH 引用，网页无法指定文件路径。删除或替换个人连接后，其创建的项目保留历史，原校验失效，需测试新连接并在项目管理重新校验。项目由创建者维护仓库绑定；成员只可在授权项目内使用已绑定范围。当前没有远端代码正文读取功能，不能将此连接用于成员任意 SSH 操作。

[本阶段验收记录](docs/phase2-acceptance.md)
