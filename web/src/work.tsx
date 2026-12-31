import { useState } from "react";
import { Copy, Plus, GitBranch, Search } from "lucide-react";
type Item = { key: string; expected: string; method: string };
type Spec = {
  title: string;
  goal: string;
  excluded: string;
  criteria: Item[];
  priority: string;
};
type Task = {
  id: string;
  title: string;
  binding_id: string;
  kind: string;
  state: string;
  version: number;
  published: boolean;
  required: boolean;
  item_keys: string[];
  assignee: string;
  report?: string;
  review?: {
    number: string;
    sha: string;
    status: string;
    change_id: string;
    ps: string;
  };
};
type Req = {
  id: string;
  seq: number;
  owner: string;
  version: number;
  rev: number;
  status: string;
  draft?: Spec;
  spec?: Spec;
  tasks: Task[];
  history: { spec: Spec; rev: number }[];
  snapshot_id: string;
  votes: Record<string, { notes: string; outcome: string }>;
  events: { action: string; note: string; at: number }[];
};
type Idea = {
  id: string;
  owner: string;
  version: number;
  title: string;
  state: string;
  req_id: string;
};
export type WorkBoard = {
  requirements: Req[];
  ideas: Idea[];
  bindings: { id: string; repo: string; branch: string }[];
  items: {
    id: string;
    req_id?: string;
    intent: string;
    client: string;
    state: string;
  }[];
  members: { id: string; name: string }[];
};
const labels: Record<string, string> = {
  DRAFT: "草稿",
  READY: "待开发",
  ACTIVE: "开发中",
  REVIEW: "评审中",
  VERIFY: "待验收",
  DONE: "已完成",
  PAUSED: "已搁置",
  CANCELED: "已取消",
  TODO: "待领取",
  WORKING: "执行中",
  REPORT: "待确认交付",
  REWORK: "需返工",
  DELIVERED: "已交付",
  OPEN: "进行中",
  ENDED: "已结束",
  LOST: "失联",
};
export function Work({
  b,
  uid,
  can,
  cmd,
  refresh,
}: {
  b: WorkBoard;
  uid: string;
  can: boolean;
  cmd: (a: string, p: object, v?: number) => Promise<any>;
  refresh: () => Promise<void>;
}) {
  const [id, select] = useState(""),
    [view, mode] = useState(""),
    [err, say] = useState(""),
    [busy, spin] = useState(false),
    [q, search] = useState(""),
    [filter, status] = useState(""),
    [idea, link] = useState<Idea>();
  const d = b.requirements.find((x) => x.id === id),
    spec = d?.draft || d?.spec,
    owner = d?.owner === uid && can;
  const open = !!d && !["PAUSED", "DONE", "CANCELED"].includes(d.status);
  const name = (id: string) =>
    b.members.find((m) => m.id === id)?.name || "未领取";
  const filtered = b.requirements.filter(
    (r) =>
      (!filter || r.status === filter) &&
      (
        "REQ-" +
        r.seq +
        " " +
        (r.draft || r.spec)?.title +
        " " +
        r.tasks
          .map((t) => t.title + " " + (t.review?.change_id || ""))
          .join(" ")
      )
        .toLowerCase()
        .includes(q.trim().toLowerCase()),
  );
  async function act(fn: () => Promise<unknown>) {
    if (busy) return;
    spin(true);
    say("");
    try {
      await fn();
      mode("");
      link(undefined);
      await refresh();
    } catch (e) {
      say((e as Error).message);
      await refresh();
    } finally {
      spin(false);
    }
  }
  function transition(operation: string) {
    const reason = prompt("请记录原因");
    if (reason)
      act(() =>
        cmd("req.transition", { req_id: id, operation, reason }, d!.version),
      );
  }
  function edit(item?: Req, i?: Idea) {
    select(item?.id || "");
    mode("edit");
    link(i);
  }
  return (
    <>
      <div className="tools">
        <div className="row">
          <div className="search">
            <Search />
            <input
              placeholder="搜索编号、标题或 Change-Id"
              value={q}
              onChange={(e) => search(e.target.value)}
            />
          </div>
          <select aria-label="状态" onChange={(e) => status(e.target.value)}>
            <option value="">全部状态</option>
            {Object.keys(labels)
              .slice(0, 8)
              .map((k) => (
                <option value={k} key={k}>
                  {labels[k]}
                </option>
              ))}
          </select>
        </div>
        {can && (
          <div className="row">
            <button
              onClick={() => {
                select("");
                mode("ideas");
              }}
            >
              想法池 · {b.ideas.length}
            </button>
            <button className="primary" onClick={() => edit()}>
              <Plus />
              新建需求
            </button>
          </div>
        )}
      </div>
      {err && <p role="alert">{err}</p>}
      <div className="workgrid">
        <section className="panel reqs">
          <h2>需求列表 · {filtered.length}</h2>
          {filtered.map((r) => (
            <button
              key={r.id}
              onClick={() => {
                select(r.id);
                mode("");
                say("");
              }}
              className={id === r.id ? "chosen" : ""}
            >
              <small>
                REQ-{r.seq}　{(r.draft || r.spec)?.priority}　{labels[r.status]}
              </small>
              <b>{(r.draft || r.spec)?.title}</b>
              <small>
                {name(r.owner)} · {r.tasks.length} 个任务
              </small>
            </button>
          ))}
          {!filtered.length && <p>没有匹配的需求</p>}
        </section>
        <section className="panel detail">
          <fieldset disabled={busy}>
            {view === "ideas" ? (
              <>
                <h2>想法池</h2>
                <form
                  onSubmit={(e) => {
                    e.preventDefault();
                    const title = new FormData(e.currentTarget).get("title");
                    act(() => cmd("idea.create", { title })).then(() =>
                      mode("ideas"),
                    );
                  }}
                >
                  <input
                    name="title"
                    required
                    maxLength={120}
                    placeholder="记录一个想法"
                  />
                  <button className="primary">保存想法</button>
                </form>
                {b.ideas.map((i) => (
                  <div key={i.id} className="entry">
                    {i.title}
                    {i.req_id ? (
                      <button
                        onClick={() => {
                          select(i.req_id);
                          mode("");
                        }}
                      >
                        查看需求
                      </button>
                    ) : (
                      i.owner === uid && (
                        <>
                          {i.state === "OPEN" && (
                            <>
                              <button onClick={() => edit(undefined, i)}>
                                转需求
                              </button>
                              <select
                                aria-label="归入已有需求"
                                value=""
                                onChange={(e) =>
                                  act(() =>
                                    cmd(
                                      "idea.decide",
                                      {
                                        idea_id: i.id,
                                        operation: "link",
                                        req_id: e.target.value,
                                        reason: "归并",
                                      },
                                      i.version,
                                    ),
                                  )
                                }
                              >
                                <option value="">归入已有需求</option>
                                {b.requirements.map((r) => (
                                  <option key={r.id} value={r.id}>
                                    REQ-{r.seq} {(r.draft || r.spec)?.title}
                                  </option>
                                ))}
                              </select>
                            </>
                          )}
                          <button
                            onClick={() =>
                              act(() =>
                                cmd(
                                  "idea.decide",
                                  {
                                    idea_id: i.id,
                                    operation:
                                      i.state === "OPEN" ? "park" : "restore",
                                    reason: "用户操作",
                                  },
                                  i.version,
                                ),
                              ).then(() => mode("ideas"))
                            }
                          >
                            {i.state === "OPEN" ? "搁置" : "恢复"}
                          </button>
                        </>
                      )
                    )}
                  </div>
                ))}
              </>
            ) : view === "edit" ? (
              <form
                key={id + idea?.id}
                onSubmit={(e) => {
                  e.preventDefault();
                  const f = Object.fromEntries(new FormData(e.currentTarget));
                  const criteria = String(f.criteria)
                    .split("\n")
                    .filter((x) => x.trim())
                    .map((x, n) => {
                      const [expected, method] = x.split("|");
                      return {
                        key: "C" + (n + 1),
                        expected: expected.trim(),
                        method: method?.trim() || "人工核验",
                      };
                    });
                  act(async () => {
                    const r = await cmd("req.draft", {
                      ...f,
                      criteria,
                      ...(d
                        ? {
                            req_id: d.id,
                            draft_version: d.version,
                            base_rev: d.rev,
                          }
                        : {}),
                    });
                    select(r.req_id);
                    if (idea)
                      await cmd(
                        "idea.decide",
                        {
                          idea_id: idea.id,
                          operation: "link",
                          req_id: r.req_id,
                          reason: "采纳",
                        },
                        idea.version,
                      );
                  });
                }}
              >
                <h2>{id ? "修改草稿" : "新建需求"}</h2>
                <label>
                  标题
                  <input
                    required
                    name="title"
                    maxLength={120}
                    defaultValue={idea?.title || spec?.title}
                  />
                </label>
                <label>
                  目标
                  <textarea required name="goal" defaultValue={spec?.goal} />
                </label>
                <label>
                  不做什么
                  <input
                    required
                    name="excluded"
                    defaultValue={spec?.excluded}
                  />
                </label>
                <label>
                  优先级
                  <select name="priority" defaultValue={spec?.priority || "P2"}>
                    {["P0", "P1", "P2", "P3"].map((p) => (
                      <option key={p}>{p}</option>
                    ))}
                  </select>
                </label>
                <label>
                  验收项（每行一项，可用 | 分隔验证方法）
                  <textarea
                    required
                    name="criteria"
                    defaultValue={spec?.criteria
                      ?.map((c) => c.expected + " | " + c.method)
                      .join("\n")}
                  />
                </label>
                <div>
                  <button className="primary">保存草稿</button>
                  <button type="button" onClick={() => mode("")}>
                    取消
                  </button>
                </div>
              </form>
            ) : d && spec ? (
              <>
                <small>
                  REQ-{d.seq} · {labels[d.status]} · v{d.rev}{" "}
                  {d.draft ? "· 有草稿" : ""} · {name(d.owner)}
                </small>
                <h2>{spec.title}</h2>
                <p>{spec.goal}</p>
                <p>范围外　{spec.excluded}</p>
                {owner && (
                  <div className="actions">
                    {open ? (
                      <>
                        <button onClick={() => edit(d)}>编辑</button>
                        <button onClick={() => transition("pause")}>
                          搁置
                        </button>
                        <button onClick={() => transition("cancel")}>
                          取消需求
                        </button>
                      </>
                    ) : (
                      <button
                        onClick={() =>
                          transition(
                            d.status === "PAUSED" ? "resume" : "reopen",
                          )
                        }
                      >
                        {d.status === "PAUSED" ? "恢复" : "重新打开"}
                      </button>
                    )}
                  </div>
                )}
                <h2>验收清单</h2>
                {(d.status === "VERIFY" ? d.spec! : spec).criteria?.map((c) => (
                  <div className="criterion" key={c.key}>
                    <b>
                      {c.key}　{c.expected}
                    </b>
                    <small>{c.method}</small>
                    {d.votes[c.key] && <p>已通过 · {d.votes[c.key].notes}</p>}
                    {d.status === "VERIFY" &&
                      owner &&
                      ["pass", "fail"].map((outcome) => (
                        <button
                          key={outcome}
                          onClick={() => {
                            const notes = prompt("记录实际结果");
                            if (notes)
                              act(() =>
                                cmd(
                                  "accept.vote",
                                  {
                                    snapshot_id: d.snapshot_id,
                                    item_key: c.key,
                                    outcome,
                                    notes,
                                    evidence_ids: [],
                                    task_ids: d.tasks
                                      .filter(
                                        (t) =>
                                          t.published &&
                                          t.required &&
                                          t.item_keys.includes(c.key),
                                      )
                                      .map((t) => t.id),
                                  },
                                  d.version,
                                ),
                              );
                          }}
                        >
                          {outcome === "pass" ? "通过" : "退回返工"}
                        </button>
                      ))}
                  </div>
                ))}
                {owner && d.status === "VERIFY" && (
                  <button
                    className="primary"
                    disabled={
                      !!d.draft ||
                      !d.spec!.criteria.every(
                        (c) => d.votes[c.key]?.outcome === "pass",
                      )
                    }
                    onClick={() =>
                      act(() =>
                        cmd(
                          "accept.close",
                          { req_id: id, snapshot_id: d.snapshot_id },
                          d.version,
                        ),
                      )
                    }
                  >
                    确认关闭
                  </button>
                )}
                <h2>开发任务</h2>
                {d.tasks.map((t) => {
                  const r = b.bindings.find((x) => x.id === t.binding_id);
                  return (
                    <article key={t.id}>
                      <small>
                        <GitBranch />
                        {r?.repo} / {r?.branch} ·{" "}
                        {t.kind === "research" ? "调研" : "开发"} ·{" "}
                        {t.published ? labels[t.state] : "未发布"}
                      </small>
                      <b>{t.title}</b>
                      <small>
                        {name(t.assignee)} · {t.required ? "必需" : "选做"} ·{" "}
                        {t.item_keys.join(" / ")}
                      </small>
                      {t.report && <p>{t.report}</p>}
                      {t.review && (
                        <p>
                          #{t.review.number} · PS{t.review.ps} ·{" "}
                          {t.review.status}
                          <br />
                          {t.review.change_id}
                          <br />
                          {t.review.sha}
                        </p>
                      )}
                      {can && open && t.published && (
                        <>
                          {["TODO", "REWORK"].includes(t.state) &&
                            !t.assignee && (
                              <button
                                onClick={() =>
                                  act(() =>
                                    cmd(
                                      "task.claim",
                                      { task_id: t.id },
                                      t.version,
                                    ),
                                  )
                                }
                              >
                                领取
                              </button>
                            )}
                          {["TODO", "REWORK"].includes(t.state) && (
                            <button
                              onClick={() =>
                                navigator.clipboard
                                  .writeText(
                                    '"$COLLAB" exec --task ' +
                                      t.id +
                                      " -- codex",
                                  )
                                  .then(() =>
                                    say(
                                      "已复制命令，在目标仓库中运行。请先按 AI 接入页配置 COLLAB。",
                                    ),
                                  )
                              }
                            >
                              <Copy />
                              复制启动命令
                            </button>
                          )}
                          {owner && ["REPORT", "REVIEW"].includes(t.state) && (
                            <>
                              <button
                                onClick={() => {
                                  const number = prompt(
                                    "Gerrit 评审号",
                                    t.review?.number,
                                  );
                                  if (number)
                                    act(() =>
                                      cmd(
                                        "task.review",
                                        { task_id: t.id, number },
                                        t.version,
                                      ),
                                    );
                                }}
                              >
                                核对评审
                              </button>
                              <button
                                onClick={() => {
                                  const reason = prompt(
                                    t.kind === "code"
                                      ? "填写测试命令和通过结果"
                                      : "记录核验的调研结论",
                                  );
                                  if (!reason) return;
                                  const tested_sha =
                                    t.kind === "code"
                                      ? prompt("已验证的完整提交 SHA")
                                      : undefined;
                                  act(() =>
                                    cmd(
                                      "task.confirm",
                                      { task_id: t.id, reason, tested_sha },
                                      t.version,
                                    ),
                                  );
                                }}
                              >
                                确认交付
                              </button>
                            </>
                          )}
                        </>
                      )}
                    </article>
                  );
                })}
                {owner && open && d.draft && (
                  <>
                    <form
                      key={d.version}
                      onSubmit={(e) => {
                        e.preventDefault();
                        const f = new FormData(e.currentTarget);
                        act(() =>
                          cmd("task.propose", {
                            req_id: id,
                            title: f.get("title"),
                            kind: f.get("kind"),
                            binding_id: f.get("binding_id"),
                            required: f.has("required"),
                            deliverable: f.get("title"),
                            item_keys: f.getAll("item_keys"),
                            dependencies: f.getAll("dependencies"),
                          }),
                        );
                      }}
                    >
                      <input
                        required
                        name="title"
                        placeholder="任务标题与交付物"
                        maxLength={120}
                      />
                      <select name="binding_id" required>
                        <option value="">选择已验证的仓库</option>
                        {b.bindings.map((r) => (
                          <option key={r.id} value={r.id}>
                            {r.repo} / {r.branch}
                          </option>
                        ))}
                      </select>
                      <select name="kind">
                        <option value="code">代码开发</option>
                        <option value="research">只读调研</option>
                      </select>
                      <div>
                        <label>
                          <input
                            type="checkbox"
                            name="required"
                            defaultChecked
                          />{" "}
                          必需任务
                        </label>
                        {spec.criteria?.map((c) => (
                          <label key={c.key}>
                            <input
                              name="item_keys"
                              type="checkbox"
                              value={c.key}
                              defaultChecked
                            />{" "}
                            {c.key} {c.expected}
                          </label>
                        ))}
                        {d.tasks.map((t) => (
                          <label key={t.id}>
                            <input
                              name="dependencies"
                              type="checkbox"
                              value={t.id}
                            />{" "}
                            依赖 {t.title}
                          </label>
                        ))}
                      </div>
                      <button>＋ 添加任务</button>
                    </form>
                    <button
                      className="primary"
                      disabled={!d.tasks.length}
                      onClick={() => {
                        if (
                          confirm(
                            "确认发布这版需求？所有任务将按新版重新核验。",
                          )
                        )
                          act(() =>
                            cmd(
                              "req.publish",
                              {
                                req_id: id,
                                base_rev: d.rev,
                                spec,
                                task_ids: d.tasks.map((t) => t.id),
                              },
                              d.version,
                            ),
                          );
                      }}
                    >
                      确认并发布 v{d.rev + 1}
                    </button>
                  </>
                )}
                <h2>执行与版本记录</h2>
                {b.items
                  .filter((t) => t.req_id === id)
                  .map((t) => (
                    <p key={t.id}>
                      {t.client} · {t.intent} · {labels[t.state]}
                    </p>
                  ))}
                {d.history.map((h) => (
                  <details key={h.rev}>
                    <summary>
                      v{h.rev} · {h.spec.title}
                    </summary>
                    <p>
                      {h.spec.goal} / {h.spec.excluded}
                    </p>
                    {h.spec.criteria.map((c) => (
                      <p key={c.key}>
                        {c.expected} · {c.method}
                      </p>
                    ))}
                  </details>
                ))}
                {d.events
                  .slice()
                  .reverse()
                  .map((e, i) => (
                    <small key={i}>
                      {new Date(e.at * 1000).toLocaleString()} · {e.action}　
                      {e.note}
                    </small>
                  ))}
              </>
            ) : (
              <center>选择一条需求，查看分工、验收项和执行记录</center>
            )}
          </fieldset>
        </section>
      </div>
    </>
  );
}
