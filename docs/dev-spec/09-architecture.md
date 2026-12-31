# 09　技术架构与运行边界

以下是可直接开工的参考实现选择，未假设公司已有特定框架。独立代码库，禁止写入业务仓库。首期单体服务、同库后台进程、浏览器工作台和本地工具，避免引入无必要的分布式依赖。

~~~text
浏览器工作台 ─────────────┐
我的 AI → MCP / CLI / Hook ├→ HTTP API → 权限 / 命令处理 → PostgreSQL
                         │                         ↑
                         └→ 按用户权限读 diff      同步进程 → Gerrit GET
我的 AI → 本地 Git ─────────────────────────────────────→ Gerrit 送审
代码评审人 ────────────────────────────────────────────→ Gerrit 审查
~~~

## 参考目录与依赖

| 目录 | 技术及职责 |
|---|---|
| server/domain | Python 3.12，纯状态转换、规则、冲突、验收计算，不访问网络 |
| server/api | FastAPI、Pydantic，认证、命令分发、字段校验、错误投影 |
| server/store、migrations | SQLAlchemy 2、Alembic、PostgreSQL 16。所有关键事务在同一数据库完成 |
| server/integrations、worker | httpx 只读 Gerrit 适配器；同一代码包的独立进程轮询、处理 outbox、回收租约 |
| client | Python 共享客户端、CLI、MCP stdio、可选钩子。只从本地读取必要 Git 元数据 |
| web | React、TypeScript、Vite，按页面模块组织，同源 /api 反代 |
| tests、ops | pytest、真实 PostgreSQL、模拟 Gerrit、浏览器端到端用例；Compose 与数据库恢复脚本 |

首个提交锁定运行和开发依赖版本，提交锁文件。开发端口建议 Web 5173、API 8100、模拟 Gerrit 8101，仅绑定回环地址。使用单个应用域名部署，数据库不直接暴露。首期无需 Redis、向量数据库、外部身份系统或平台模型密钥。

## 身份与配置

- 自建本地账号，部署时通过受控终端交互创建第一个用户，禁用公共注册。后续账号由部署命令创建，配置用户在已有账号中授权。密码由成熟库 Argon2id 存储，登录限速。网页会话服务端保存，生产 Cookie Secure、HttpOnly、SameSite，写请求附 CSRF 校验。建议空闲 30 分钟、最长 8 小时。
- 设备令牌随机生成，数据库保存摘要，绑定项目、用户、动作白名单及过期时间，默认 7 天，最长 30 天。成员撤销立即失效并释放占用。AI 设备没有更改授权的能力。配置用户也不能替其他用户验收。
- 环境配置 APP_ENV、DATABASE_URL、PUBLIC_ORIGIN、SESSION_SECRET_FILE、GERRIT_MODE、GERRIT_BASE_URL、GERRIT_SYNC_SECRET_FILE、GERRIT_USER_SECRET_DIR、POLL_SECONDS、LEASE_SECONDS、HEARTBEAT_SECONDS。示例文件只放占位值。真实凭据通过只读挂载或系统密钥库，日志和错误不回传。mock 与 live 使用不同数据库与显眼环境标识。生产拒绝 mock、默认口令或无 TLS 配置。
- 项目配置 bindings 为以绑定标识为键的映射，值含 instance_key、gerrit_path、branch、aliases、enabled；只允许部署批准的实例。rules 只接受测试检查 ID、目录、默认值和启用标志。删除绑定改为停用，有未完任务须先迁移。停用前列出影响。

## 操作与恢复

每次写操作同事务提交业务、审计和 outbox。worker 通过 FOR UPDATE SKIP LOCKED 领取到期作业，记录执行期限；进程崩溃后重领，消费者按事件键去重。远端慢请求不占业务事务。先运行迁移再启动 API 和 worker。升级先新增可空字段、回填再收紧，保留上一版读取能力。失败先停写，回滚应用至兼容版本，数据变动依靠已验证的备份恢复，不自动删除表。

日志只记录 request_id、匿名对象标识、action、耗时、结果码和重试次数。不记录正文、路径列表、凭据、diff 或测试输出。监控写前延迟、活跃租约、超时率、冲突分类、Gerrit 水位、任务积压和失败数。连续 5 分钟水位落后或 outbox 超过 5 分钟未处理，在项目设置显示异常。建议每日加密备份、保留 14 天，试点前在隔离库完成一次还原，记录耗时和数据范围。保留周期为待公司确认的部署默认值。

## 工程命令约定

开发 AI 需在首批实现 Makefile，以下为未来仓库的验收接口，当前文档包不包含运行服务。

| 命令 | 应有结果 |
|---|---|
| make bootstrap | 检查解释器、包管理器、容器依赖，按锁文件建立环境，不污染系统 Python |
| make dev | 启动本地数据库、迁移、mock、API、worker、Web，输出健康检查地址 |
| make seed | 仅限本地 mock 环境，幂等写入两项目、两用户、三仓库和评审样本 |
| make check | 格式、类型、契约一致性、单测 |
| make integration | 独立测试库验证事务、并发、同步和权限 |
| make e2e | 两个用户会话、CLI 与 MCP 完成主流程，输出脱敏截图和测试报告 |
| make down | 关闭本项目启动的本地进程，保留卷和用户数据 |
