# 07　数据模型与服务契约

## 建表约定

PostgreSQL。除特别说明，主键 id UUID，时间 timestamptz UTC，created_at、updated_at、整数 version 从 1 起。外键默认 RESTRICT，历史表追加写，禁止级联删除评审、证据或审计。项目内表须带 project_id，用复合外键 (project_id,id) 防串项。下表为逻辑迁移清单，可增加物理索引和关联表，不可丢掉约束。

| 迁移 | 表与核心字段 | 不变量 |
|---|---|---|
| 001 | users(login,display_name,disabled_at), credentials(user_id,token_digest,kind,expires_at,revoked_at), projects(slug,name,config,permission_epoch), memberships(project_id,user_id,grants) | login、slug、token_digest 各唯一。成员对唯一。token 明文只在签发时显示 |
| 001 | repositories(instance_key,gerrit_path,aliases,case_mode), bindings(project_id,repo_id,branch,enabled) | 物理仓库按实例与路径唯一。绑定按项目、仓库、目标分支唯一 |
| 001 | request_keys(actor_id,project_id,action,key,body_hash,result_ref,expires_at), audit_events(actor,action,target,reason,before_version,after_version,request_id,at), outbox(event_key,payload,attempts,next_at), inbox(user_id,event_key,read_at) | 请求四元唯一，事件键唯一，收件人和事件唯一，正文脱敏 |
| 002 | ideas(title,body,owner_id,state,req_id), requirements(seq,owner_id,status,rev,cycle,draft,reason), req_revisions(req_id,rev,title,goal,excluded,priority,approved_by), criteria(req_id,rev,item_key,expected,method) | 项目内序号唯一，用事务计数器。每版验收项 key 唯一。旧版本不可编辑 |
| 002 | tasks(req_id,binding_id,kind,title,deliverable,assignee_id,required,state,epoch,declared_complete,needs_review,origin_task), revision_tasks(req_id,rev,task_id,item_keys,spec), dependencies(task_id,depends_on,kind) | 验收项引用校验。依赖边唯一且无环。修订保留任务定义快照 |
| 003 | runs(task_id?,binding_id,user_id,session,intent_key,mode,state,head_sha,base_sha,req_rev,rule_version,last_seen,summary), progress(run_id,seq,files,done,remaining,risks) | 活动意图唯一。run_id+seq 唯一。结束摘要不可被迟到心跳改写 |
| 003 | coordination_lock(id), leases(run_id,task_id,epoch,generation,scope,expires_at,state), resources(lease_id,repo_id,branch,kind,key), decisions(run_id,input_hash,conflict_refs,reasons,expires_at), consents(decision_id,user_id,choice,note) | 锁表固定一行。部分唯一索引约束每任务一个 ACTIVE 或 SUSPENDED 租约。按资源类型、key、过期时间查找。每决策每用户一票 |
| 004 | knowledge(kind,scope,key,current_version), knowledge_versions(knowledge_id,rev,content,source,status,author_id,published_by), context_reads(run_id,snapshot_id,page,rule_version) | 已发布版本不可变。按仓库、范围和类型索引 |
| 005 | commits(run_id,binding_id,sha,change_id,submitted_at,superseded_by), changes(instance_key,number,repo_id,branch,change_id,status,current_sha,remote_updated,merged_sha), patches(change_pk,ps,sha,parent_sha,files), sync_state(repo_id,branch,cursor,success_at,health,last_error) | 提交按 RUN 和 SHA 去重。变更按实例和评审号唯一，仓库+分支+Change-Id 建非唯一候选索引。change_pk+ps 唯一 |
| 005 | task_changes(task_id,change_pk,kind,source,active,reason), evidence(task_id,run_id,check_id,sha,clean,result,method,summary,verified_at,reporter_id) | 多对多，有效边唯一。无 clean 或 SHA 不一致不能自动计通过。证据不可覆写 |
| 006 | snapshots(req_id,rev,cycle,manifest,digest,state), verdicts(snapshot_id,item_key,outcome,notes,evidence_ids,user_id), closures(snapshot_id,actor,closed_at) | 每轮只允许一个当前快照，每项最新结论由事件序号确定，一个快照只关闭一次 |

空值约定：仅生命周期尚未发生的时间、可选原因、来源关系、草稿关联、未领取用户、只读 RUN 的任务及未获知的远端 SHA 可空。状态值见 02、04、05。RUN 状态 OPEN、ENDED、LOST；租约 ACTIVE、SUSPENDED、RELEASED、EXPIRED。范围、快照和进度数组用 JSONB 并按契约校验，不用 JSON 数组替代需外键的实体关系。索引覆盖项目+状态+更新时间、任务+最近执行、仓库+分支+状态、change_id、patch SHA、待处理事件时间。审计按项目和时间分页。

## HTTP 命令

统一 POST /api/v1/projects/{project_id}/commands，读取也走此路径，缓存关闭。Authorization 使用 Bearer 或同站网页会话。请求体为 action、payload，修改已有对象须在外层传 expected_version（命令目录标记 cas 的主对象），所有变更带 Idempotency-Key。创建无行版本，执行心跳、进度和 scope 操作使用 generation、seq 或上下文快照校验。X-Request-Id 可由服务生成。请求体不超过 256 KiB。返回 application/json。

- [命令目录](contracts/commands.json) 列出 action、调用权限、变更标志、CAS 主对象、输入及成功返回必需字段。[JSON Schema](contracts/request.schema.json) 可直接验证请求体结构。权限、真实对象关系与状态约束由服务校验。
- 成功 HTTP 200，返回 {ok:true,request_id,data,version}。version 为主要资源当前行版本，无主对象时为 null。data 至少有目录所列字段，列表返回 items、next_cursor（末页 null）。游标绑定用户、项目、筛选和排序；默认 20，最大 100。对象详情按本章表字段和权限投影，禁止返回凭据、内部锁、原始审计负载。
- 失败 {ok:false,request_id,error:{code,message,retryable,fields,links}}。400 INVALID_INPUT；401 AUTH_REQUIRED；403 FORBIDDEN；404 NOT_FOUND 含不可见对象；409 VERSION_CONFLICT、IDEMPOTENCY_CONFLICT、LEASE_STALE、CONTEXT_STALE、STATE_CONFLICT；422 INVALID_TRANSITION 或 EVIDENCE_MISMATCH；429 RATE_LIMITED；503 SYNC_UNAVAILABLE、LOCK_TIMEOUT。冲突判定 ALLOW、CONFIRM、BLOCK 都是 200，只有 ALLOW 带可用租约。
- 同一身份、项目、动作、请求键的规范化请求摘要一致则重放资源引用，重新授权后投影；不一致返回 409。首次事务失败全部回滚。保留请求键 7 天，关闭、提交和事件另有永久唯一约束。用户令牌和 AI 令牌不共享去重空间。
- 所有 action 先验证项目成员，再校验能力和归属。read 可查看授权数据，execute 可管理自己的 RUN 和任务，owner 只允许需求或想法所属用户，human 仅网页用户本人且有目标操作权，configure 仅有配置权限的网页用户。任意 AI 凭据拒绝后三类。task.claim 仅已确认未领取任务或本人，其他人需要移交。task.propose 只修改候选集合。scope.decide 仅决策涉及的用户。change.link 要求相关需求所有权与 Gerrit 可见性。禁止跨项目直接引用任务。
- 统一搜索 list 的 resource 取 idea、req、task、run、decision、change、knowledge、notification、audit、sync。filter 只白名单等值过滤 status、binding_id、owner_id、req_id、task_id、module、unread。get 按相同权限返回详情。对象标识线上使用 UUID，评审号与展示序号另存。示例中的短 ID 是测试别名。

## 项目外端点

| HTTP | 输入 | 结果与约束 |
|---|---|---|
| POST /api/v1/session | login,password | 本地部署用户登录，返回本人和 CSRF token，设置会话 Cookie。失败统一 401 |
| DELETE /api/v1/session | 无 | 当前会话失效，204 |
| GET /api/v1/projects | 无 | 本人项目、授权仓库别名、分支和能力。设备令牌仅限绑定项目 |
| POST /api/v1/projects | slug,name | 有创建能力的我成为首个配置用户。支持请求键 |
| GET /health/live、/health/ready | 无 | 进程存活；数据库和迁移就绪分别返回 200，否则 503，不暴露配置 |

所有时间采用 RFC3339 UTC。判定、交接和关闭按数据库时钟。未知 action 和未知字段默认拒绝。详情与列表的对象投影使用同一序列化器。接口先增可选字段，删除或改语义需升版本。

## 关键字段的响应样例

以下省略统一信封。未授权的关联对象用受限摘要，不能直接序列化数据库行。

~~~json
{
  "decision": "CONFIRM",
  "decision_id": "D1",
  "reasons": [{"code":"FILE_OVERLAP","resource":"web/export.ts","task_id":"T2"}],
  "warnings": [],
  "lease": null,
  "links": ["/p/P/decisions/D1"]
}
~~~

允许时 decision 为 ALLOW，lease 为含 run_id、generation、expires_at、scope 的对象；无冲突时 decision_id 仍指向判定记录。BLOCK 返回缺失条件，links 只含同源相对地址。scope.get 返回 valid=false 时不能继续写入，客户端必须刷新。首次申请不带 generation，已有租约的范围变更必须带原代次。

~~~json
{
  "snapshot": {"id":"V","rev":1,"cycle":1,"version":1},
  "items": [{"key":"C1","expected":"重试不重复创建任务","result":"pending","evidence_ids":["E"]}],
  "blockers": [{"code":"ITEM_PENDING","item_key":"C1"}]
}
~~~

尚未达到 VERIFY 时 snapshot=null。阻塞码至少含 TASK_PENDING、CHANGE_OPEN、CHANGE_ABANDONED、SYNC_STALE、EVIDENCE_MISSING、VERSION_CHANGED、ITEM_PENDING、ITEM_FAILED。每一项包含可见范围内的对象 ID 和处理入口。通过 vote 后返回新的 snapshot 行版本。关闭按需求行版本和当前快照共同校验。

### 条件校验补充

- 命令目录中的 w 为非 CAS 写入，现存草稿修改另要求 base_rev 和当前草稿版本，以 draft_version 传入。draft 仅用户本人或本人 AI 可编辑。发布采用完整 spec，task_ids 必须来自同需求草案。
- run.start 的 task_id 存在时先验证归属，未领取前不能签发写授权。run.heartbeat 对未授权只读或规划阶段允许 generation=0，只更新 last_seen。run.end 的 commits 为本次提交记录 ID，非送审结束可为空。submit 后同任务后续修订可显式 supersedes 旧记录。记录测试时 task_id 必须等于 run 绑定，证据仅能由该执行用户为相关提交上报。
- task.confirm 仅用于调研交付和复核已有交付，不得跳过合入与测试。task.rework 仅本人任务。scope.exception 仅 configure 授权且在有效期内，最长 30 分钟，不得覆盖 04 的 1–3 级判断。decision 过期重新检查。
- 修改或撤销成员不能删除最后一个可配置用户。device.issue 的 actions 必须为 03 动作白名单与本人权限交集。req.transition 的 reopen 操作 另须指定返工任务或待复核任务。accept.vote 失败时 task_ids 非空，notes 为实际结果。更改原任务归属或撤销绑定都写原因。
