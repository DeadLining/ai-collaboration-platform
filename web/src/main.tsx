import { Connection, RemotePicker } from "./account";
import { Work, type WorkBoard } from "./work";
import { ListChecks, UserRound } from "lucide-react";
import React, { useState, useEffect, useRef, FormEvent } from "react";
import { createRoot } from "react-dom/client";
import {
  Layers3,
  Columns3,
  FolderGit2,
  Users,
  KeyRound,
  Activity,
  LogOut,
  Plus,
  GitBranch,
  Search,
  RefreshCw,
  Clock3,
  Monitor,
  ChevronDown,
  ArrowUpRight,
  X,
  Copy,
  Terminal,
  WifiOff,
  CheckCircle2,
  Radio,
} from "lucide-react";
import "./style.css";
type User = { id: string; login: string; name: string; grants: string[] };
type Repo = {
  verified?: number;
  head?: string;
  id: string;
  repo: string;
  branch: string;
};
type Project = {
  creator: string;
  id: string;
  slug: string;
  name: string;
  enabled: number;
  version: number;
  bindings: Repo[];
  grants: string[];
};
type Run = {
  req_id?: string;
  task_id?: string;
  id: string;
  uid: string;
  client: string;
  name: string;
  login: string;
  intent: string;
  repo: string;
  branch: string;
  source: string;
  binding_id: string;
  state: string;
  mode: string;
  seen: number;
  created: number;
  version: number;
  summary: {
    done?: string;
    remaining?: string;
    risks?: string;
    next?: string;
    outcome?: string;
    files?: { path: string }[];
  };
};
type Board = Pick<WorkBoard, "ideas" | "requirements"> & {
  project: Project;
  items: Run[];
  bindings: Repo[];
  members: User[];
  devices: { id: string; label: string; expires: number; revoked: number }[];
  audit: { action: string; name: string; created: number; target: string }[];
  time: number;
};
let csrf = "";
const messages: Record<string, string> = {
  GERRIT_CONFIG: "服务尚未配置公司 Gerrit 地址",
  GERRIT_DENIED: "Gerrit 拒绝连接，请核对用户名和授权公钥",
  GERRIT_UNAVAILABLE: "Gerrit 连接失败，请检查网络与主机信任",
  OWNER_UNAVAILABLE: "创建者已离开项目",
  PROFILE_REQUIRED: "请项目创建者在我的连接中验证 Gerrit",
  VERIFY_REPO_FIRST: "请先验证仓库和分支",
  BRANCH_UNKNOWN: "远端不存在该分支",
  REPO_NOT_ALLOWED: "仓库不在平台授权范围内",
  KEY_FORMAT: "请选择未设口令的 OpenSSH 专用私钥",
  ACTIVE_TASK: "该仓库仍有未完成的需求",
  INVALID_TRANSITION: "当前状态不允许此操作，请核对任务和验收项",
  CRITERIA_UNCOVERED: "必需任务应覆盖全部验收项",
  CHANGE_REQUIRED: "请先关联评审号",
  CHANGE_UNKNOWN: "未找到该仓库和分支下的评审",
  EVIDENCE_MISMATCH: "请核实评审已合入且测试对应最新 SHA",
  TASK_BUSY: "任务已有执行记录或被他人领取",
  INVALID_INPUT: "请检查输入格式、重复仓库或分支名",
  INVALID_LOGIN: "账号或密码不正确",
  AUTH_REQUIRED: "登录已过期，请重新登录",
  FORBIDDEN: "没有操作权限",
  USER_UNKNOWN: "账号不存在，请先创建本地账号",
  LAST_CONFIGURER: "请保留至少一位有配置权限的用户",
  ACTIVE_RUN: "请先结束关联的执行记录",
  ALREADY_EXISTS: "标识已被使用",
  VERSION_CONFLICT: "记录已更新，请刷新后重新操作",
  RATE_LIMITED: "请求过于频繁，请稍后重试",
  SETUP_COMPLETE: "首个账号已创建，请刷新后登录",
  NOT_FOUND: "项目不存在或已移除你的权限",
  RUN_INACTIVE: "该记录已结束或失联",
};
async function api(
  path: string,
  body?: object,
  method = body ? "POST" : "GET",
) {
  const r = await fetch("/api/v1/" + path, {
    method,
    headers: {
      "Content-Type": "application/json",
      "X-CSRF-Token": csrf,
      "Idempotency-Key": crypto.randomUUID(),
    },
    body: body ? JSON.stringify(body) : undefined,
  });
  const j = await r.json();
  if (!r.ok) {
    if (r.status === 401 && path !== "session") location.reload();
    throw Error(messages[j.error?.code] || "操作失败，请重试");
  }
  return j.data;
}
function cmd(
  pid: string,
  action: string,
  payload: object = {},
  expected_version?: number,
) {
  return api("projects/" + pid + "/commands", {
    action,
    payload,
    expected_version,
  });
}
const when = (v: number) =>
  new Date(v * 1000).toLocaleString("zh-CN", {
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
  });
const ago = (v: number) => {
  const m = Math.max(0, Math.floor(Date.now() / 60000 - v / 60));
  return m < 1
    ? "刚刚"
    : m < 60
      ? m + " 分钟前"
      : m < 1440
        ? Math.floor(m / 60) + " 小时前"
        : when(v);
};
function Brand() {
  return (
    <div className="brand">
      <Layers3 />
      协作台
    </div>
  );
}
function Form({
  children,
  submit,
  label,
}: {
  children: React.ReactNode;
  submit: (f: FormData) => Promise<void>;
  label: string;
}) {
  const [err, error] = useState(""),
    [busy, set] = useState(false);
  async function save(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    set(true);
    error("");
    try {
      await submit(new FormData(e.currentTarget));
    } catch (e) {
      error((e as Error).message);
    } finally {
      set(false);
    }
  }
  return (
    <form onSubmit={save}>
      {children}
      {err && <p role="alert">{err}</p>}
      <button className="primary" disabled={busy}>
        {busy ? "处理中…" : label}
      </button>
    </form>
  );
}
function App() {
  const [me, set] = useState<{ user?: User; setup?: boolean; csrf?: string }>(),
    [err, error] = useState("");
  useEffect(() => {
    api("session")
      .then(set)
      .catch((e) =>
        e.message === messages.AUTH_REQUIRED ? set({}) : error(e.message),
      );
  }, []);
  if (!me) return <center>{err || "正在连接协作台…"}</center>;
  csrf = me.csrf || "";
  if (me.user) return <Workspace user={me.user} />;
  const setup = me.setup;
  return (
    <main className="login">
      <section>
        <Brand />
        <h1>{setup ? "创建首个账号" : "登录协作台"}</h1>
        <p>
          {setup
            ? "初始化本地工作空间，开始与 AI 协作。"
            : "查看项目进度与 AI 开发记录。"}
        </p>
        <Form
          label={setup ? "创建并进入" : "登录"}
          submit={async (f) =>
            set(await api("session", { ...Object.fromEntries(f), setup }))
          }
        >
          {setup && (
            <label>
              显示名称
              <input
                name="name"
                required
                maxLength={40}
                placeholder="你的名字"
              />
            </label>
          )}
          <label>
            登录账号
            <input
              required
              name="login"
              pattern="[a-z0-9._\-]{3,40}"
              placeholder="3–40 位小写字母、数字或 . _ -"
              autoComplete="username"
            />
          </label>
          <label>
            密码
            <input
              name="password"
              type="password"
              required
              minLength={12}
              maxLength={128}
              placeholder="至少 12 个字符"
              autoComplete={setup ? "new-password" : "current-password"}
            />
          </label>
        </Form>
      </section>
    </main>
  );
}
const nav = [
  ["开发看板", Columns3],
  ["项目管理", FolderGit2],
  ["项目成员", Users],
  ["AI 接入", KeyRound],
  ["操作记录", Activity],
  ["需求管理", ListChecks],
  ["我的连接", UserRound],
] as const;
function Workspace({ user }: { user: User }) {
  const [ps, set] = useState<Project[]>([]),
    [pid, select] = useState(""),
    [page, go] = useState(0),
    [add, toggle] = useState(false),
    [error, err] = useState(""),
    [loaded, ready] = useState(false);
  async function load(id?: string) {
    try {
      const { items } = await api("projects");
      set(items);
      select(
        items.find((p: Project) => p.id === (id || location.hash.slice(1)))
          ?.id ||
          items[0]?.id ||
          "",
      );
      ready(true);
      err("");
    } catch (e) {
      err((e as Error).message);
    }
  }
  useEffect(() => {
    load();
  }, []);
  const p = ps.find((p) => p.id === pid);
  function change(id: string) {
    select(id);
    location.hash = id;
    go(0);
  }
  return (
    <div className="shell">
      <aside>
        <Brand />
        <div className="switch">
          <FolderGit2 size={18} />
          <select
            aria-label="切换项目"
            value={pid}
            onChange={(e) => change(e.target.value)}
          >
            {!p && <option>暂无项目</option>}
            {ps.map((t) => (
              <option key={t.id} value={t.id}>
                {t.name}
                {t.enabled ? "" : " · 已归档"}
              </option>
            ))}
          </select>
          <ChevronDown size={15} />
        </div>
        <button onClick={() => toggle(true)}>
          <Plus />
          新建项目
        </button>
        <hr />
        {nav.map(([n, I], i) =>
          i === 4 && !p?.grants.includes("configure") ? null : (
            <button
              key={i}
              disabled={!p && i !== 6}
              onClick={() => go(i)}
              className={page === i ? "selected" : ""}
            >
              <I />
              {n}
            </button>
          ),
        )}
        <footer>
          <i>{user.name[0]}</i>
          <div>
            {user.name}
            <small>@{user.login}</small>
          </div>
          <button
            title="退出登录"
            onClick={async () => {
              await api("session", undefined, "DELETE");
              location.reload();
            }}
          >
            <LogOut />
          </button>
        </footer>
      </aside>
      <main>
        {error && <p role="alert">{error}</p>}
        {page === 6 ? (
          <Connection api={api} />
        ) : p ? (
          <Dashboard
            key={pid}
            {...{ user, p, page, go }}
            reload={() => load(pid)}
          />
        ) : loaded ? (
          <div className="welcome">
            <FolderGit2 size={44} />
            <h1>从第一个项目开始</h1>
            <p>绑定仓库和目标分支，接入你的 AI，再查看团队正在做什么。</p>
            <button className="primary" onClick={() => toggle(true)}>
              <Plus />
              新建项目
            </button>
          </div>
        ) : null}
      </main>
      {add && (
        <Modal title="新建项目" close={() => toggle(false)}>
          <Form
            label="创建项目"
            submit={async (f) => {
              const t = await api("projects", Object.fromEntries(f));
              await load(t.id);
              change(t.id);
              go(1);
              toggle(false);
            }}
          >
            <label>
              项目名称
              <input
                required
                name="name"
                maxLength={60}
                placeholder="例如：报表服务"
              />
            </label>
            <label>
              唯一标识
              <input
                required
                name="slug"
                pattern="[a-z0-9][a-z0-9_\-]{1,49}"
                placeholder="例如：report-service"
              />
            </label>
            <RemotePicker api={api} />
          </Form>
        </Modal>
      )}
    </div>
  );
}
function Modal({
  title,
  close,
  children,
}: {
  title: string;
  close: () => void;
  children: React.ReactNode;
}) {
  const ref = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    ref.current?.showModal();
  }, []);
  return (
    <dialog ref={ref} onCancel={close}>
      <header>
        <h2>{title}</h2>
        <button aria-label="关闭" onClick={close}>
          <X />
        </button>
      </header>
      {children}
    </dialog>
  );
}
function Dashboard({
  user,
  p,
  page,
  go,
  reload,
}: {
  user: User;
  p: Project;
  page: number;
  go: (i: number) => void;
  reload: () => Promise<void>;
}) {
  const [board, set] = useState<Board>(),
    [err, error] = useState(""),
    [modal, show] = useState(""),
    [q, search] = useState(""),
    [mine, scope] = useState(false),
    [repo, filter] = useState(""),
    [token, save] = useState(""),
    [loading, spin] = useState(false);
  const seq = useRef(0);
  const [notice, setNotice] = useState("");
  useEffect(() => {
    let id: number;
    const notify = () => {
      setNotice("项目已保存");
      clearTimeout(id);
      id = window.setTimeout(() => setNotice(""), 3000);
    };
    window.addEventListener("project-saved", notify);
    return () => {
      clearTimeout(id);
      window.removeEventListener("project-saved", notify);
    };
  }, []);
  async function load() {
    const n = ++seq.current;
    spin(true);
    try {
      const data = await api("projects/" + p.id + "/board");
      if (n === seq.current) {
        set(data);
        error("");
      }
    } catch (e) {
      if (n === seq.current) {
        error((e as Error).message);
        set(undefined);
      }
    } finally {
      if (n === seq.current) spin(false);
    }
  }
  useEffect(() => {
    load();
    const tick = () => {
      if (!document.hidden) load();
    };
    const timer = setInterval(tick, 15000);
    document.addEventListener("visibilitychange", tick);
    return () => {
      clearInterval(timer);
      document.removeEventListener("visibilitychange", tick);
    };
  }, []);
  useEffect(() => {
    show("");
    save("");
  }, [page]);
  const refresh = async () => {
    show("");
    await load();
    await reload();
  };
  async function act(fn: () => Promise<unknown>) {
    try {
      await fn();
      await refresh();
    } catch (e) {
      error((e as Error).message);
    }
  }
  if (!board)
    return (
      <p>
        {err || "正在加载项目…"} <button onClick={load}>刷新</button>
      </p>
    );
  const bindings: Repo[] = board.bindings.filter((b: Repo) => b.verified);
  const { project, items, members, devices } = board,
    admin = project.grants.includes("configure"),
    can = project.grants.includes("execute") && !!project.enabled;
  const list = items.filter(
    (t) =>
      (!mine || t.uid === user.id) &&
      (!repo || t.binding_id === repo) &&
      [
        t.intent,
        t.client,
        t.repo,
        t.branch,
        t.name,
        t.login,
        ...(t.summary.files || []).map((f) => f.path),
      ]
        .join(" ")
        .toLowerCase()
        .includes(q.trim().toLowerCase()),
  );
  const run = items.find((t) => t.id === modal);
  const addMember = (id: string, g: string[]) =>
    cmd(p.id, "member.set", { user_id: id, grants: g }, project.version);
  const groups = [
    ["OPEN", "进行中", Radio],
    ["LOST", "已失联", WifiOff],
    ["ENDED", "已结束", CheckCircle2],
  ] as const;
  return (
    <>
      <header>
        <div>
          <small>
            {project.name}　/　{project.slug}
            {!project.enabled ? " · 已归档" : ""}
          </small>
          <h1>{nav[page][0]}</h1>
        </div>
        <div className="row">
          <button className="ghost" onClick={load} title="刷新">
            <RefreshCw className={loading ? "spin" : ""} />
            {when(board.time)}
          </button>
          {!page && can && (
            <button
              className="primary"
              onClick={() => (bindings.length ? show("new") : go(1))}
            >
              <Plus />
              {bindings.length ? "登记工作" : "绑定仓库"}
            </button>
          )}
        </div>
      </header>
      {err && <p role="alert">{err}</p>}
      {!page && (
        <>
          <section className="stats">
            {[
              [
                "活跃用户",
                new Set(
                  items.filter((t) => t.state === "OPEN").map((t) => t.uid),
                ).size,
                Users,
              ],
              [
                "自动登记",
                items.filter((t) => t.source === "device").length,
                Terminal,
              ],
              [
                "接入仓库",
                new Set(bindings.map((b) => b.repo)).size,
                FolderGit2,
              ],
              ["执行记录", items.length, Activity],
            ].map(([name, value, Icon]: any) => (
              <div key={name}>
                <Icon />
                <span>{name}</span>
                <b>{value}</b>
              </div>
            ))}
          </section>
          <div className="tools">
            <div className="tabs">
              {["项目全貌", "我的工作"].map((name, i) => (
                <button
                  key={i}
                  className={+mine === i ? "active" : ""}
                  onClick={() => scope(!!i)}
                >
                  {name}
                </button>
              ))}
            </div>
            <div className="row">
              <div className="search">
                <Search />
                <input
                  placeholder="搜索工作、用户或文件"
                  value={q}
                  onChange={(e) => search(e.target.value)}
                />
              </div>
              <select
                aria-label="仓库筛选"
                value={repo}
                onChange={(e) => filter(e.target.value)}
              >
                <option value="">全部仓库</option>
                {bindings.map((b) => (
                  <option key={b.id} value={b.id}>
                    {b.repo} · {b.branch}
                  </option>
                ))}
              </select>
            </div>
          </div>
          {!items.length && (
            <section className="hint">
              <Terminal />{" "}
              {bindings.length
                ? "通过启动器自动登记 AI 任务，或手动添加工作。"
                : "先在项目管理中绑定仓库与分支。"}
              <button onClick={() => go(bindings.length ? 3 : 1)}>
                {bindings.length ? "接入 AI" : "配置项目"} <ArrowUpRight />
              </button>
            </section>
          )}
          <div className="columns">
            {groups.map(([key, title, Icon]) => {
              const tasks = list.filter((t) => t.state === key);
              return (
                <section key={key} className={"lane " + key}>
                  <div className="laneTitle">
                    <Icon />
                    {title}
                    <b>{tasks.length}</b>
                  </div>
                  {tasks.map((t) => (
                    <button
                      key={t.id}
                      className="card"
                      onClick={() => show(t.id)}
                    >
                      <div className="row">
                        <em>{t.client}</em>
                        <small>
                          {t.source === "device" ? "自动" : "手动"} ·{" "}
                          {t.mode === "read" ? "调研" : "开发"}
                        </small>
                      </div>
                      <h3>{t.intent}</h3>
                      {t.req_id && (
                        <small>
                          REQ-
                          {
                            board.requirements.find((r) => r.id === t.req_id)
                              ?.seq
                          }
                        </small>
                      )}
                      {t.summary.done && <p>{t.summary.done}</p>}
                      <small>
                        <GitBranch />
                        {t.repo} / {t.branch}
                      </small>
                      <footer>
                        <i>{t.name[0]}</i>
                        {t.name}
                        <small>
                          <Clock3 />
                          {ago(t.seen)}
                        </small>
                      </footer>
                    </button>
                  ))}
                  {!tasks.length && (
                    <center>
                      {q || mine || repo ? "没有匹配的工作" : "暂无记录"}
                    </center>
                  )}
                </section>
              );
            })}
          </div>
          <p className="note">
            每 15 秒刷新 · 自动登记超过 3 分钟无心跳将标为失联 · Gerrit 按需校验
          </p>
        </>
      )}
      {notice && <p role="status">{notice}</p>}
      {page === 5 && (
        <Work
          b={{ ...board, bindings }}
          uid={user.id}
          can={can}
          cmd={(a, b, v) => cmd(p.id, a, b, v)}
          refresh={refresh}
        />
      )}
      {page === 1 && (
        <Settings
          key={project.version}
          {...{
            project,
            bindings: board.bindings,
            admin: admin && project.creator === user.id,
            refresh,
          }}
        />
      )}
      {page === 2 && (
        <section className="panel">
          <h2>项目成员 · {members.length}</h2>
          {members.map((m) => (
            <div className="entry" key={m.id}>
              <i>{m.name[0]}</i>
              {m.name}
              <small>@{m.login}</small>
              <span />
              {admin ? (
                <select
                  aria-label={"权限 " + m.login}
                  value={
                    m.grants.includes("configure")
                      ? "configure"
                      : m.grants.includes("execute")
                        ? "execute"
                        : "read"
                  }
                  onChange={(e) => {
                    const v = e.target.value;
                    if (confirm("确认更改该账号权限？"))
                      act(() =>
                        addMember(m.id, v === "remove" ? [] : grants(v)),
                      );
                  }}
                >
                  <option value="read">只读</option>
                  <option value="execute">可执行</option>
                  <option value="configure">可配置</option>
                  <option value="remove">移除</option>
                </select>
              ) : (
                m.grants.join(" / ")
              )}
            </div>
          ))}
          {admin && (
            <Form
              label="添加成员"
              submit={async (f) => {
                await addMember(String(f.get("login")), grants("execute"));
                await refresh();
              }}
            >
              <label>
                已有账号
                <input required name="login" placeholder="输入登录账号" />
              </label>
              <small>
                新增本地账号请在平台目录运行 ./ops/manage 账号 显示名
              </small>
            </Form>
          )}
        </section>
      )}
      {page === 3 && (
        <section className="panel">
          <h2>自动登记</h2>
          <p>
            用项目令牌连接本地启动器。它会在 AI
            启动前登记你的工作，定时上报心跳，并记录退出结果。
          </p>
          {!bindings.length ? (
            <button onClick={() => go(1)}>请先验证仓库</button>
          ) : (
            <>
              <p>
                先在平台目录登录，再进入要修改的仓库运行启动器。请替换示例路径和任务摘要，摘要会在项目内共享。
              </p>
              <pre>
                {'COLLAB="$PWD/collab"\n"$COLLAB" login --url ' +
                  location.origin +
                  '\ncd /path/to/your/repo\n"$COLLAB" exec --binding ' +
                  bindings[0].id +
                  ' --intent "优化导出进度" -- codex'}
              </pre>
              <p>
                需求管理中可复制任务启动命令，自动带入任务、仓库和类型。MCP
                客户端可用 collab 的绝对路径作为命令，参数为 mcp。连接后先调用
                start 登记，再用 work 查询与上报。
              </p>
              {bindings.map((b) => (
                <p key={b.id}>
                  {b.repo} · {b.branch}　<code>{b.id}</code>
                </p>
              ))}
              {can && (
                <Form
                  label="生成 7 天令牌"
                  submit={async (f) => {
                    const d = await cmd(p.id, "device.issue", {
                      label: f.get("label"),
                      expires_at: new Date(
                        Date.now() + 604800000,
                      ).toISOString(),
                      actions: [
                        "project.get",
                        "work.list",
                        "req.draft",
                        "idea.create",
                        "task.propose",
                        "task.claim",
                        "task.rework",
                        "run.bind",
                        "run.start",
                        "run.get",
                        "run.heartbeat",
                        "progress.report",
                        "run.end",
                      ],
                    });
                    save(d.token);
                    await load();
                  }}
                >
                  <label>
                    设备名称
                    <input
                      name="label"
                      required
                      maxLength={60}
                      placeholder="例如：我的 Mac"
                    />
                  </label>
                </Form>
              )}
            </>
          )}
          {devices.map((d) => (
            <div key={d.id} className="entry">
              {d.label}
              <small>{when(d.expires)} 到期</small>
              <span />
              {d.revoked ? (
                "已撤销"
              ) : d.expires * 1000 < Date.now() ? (
                "已过期"
              ) : (
                <button
                  onClick={() =>
                    confirm("撤销令牌并中止该设备的登记？") &&
                    act(() => cmd(p.id, "device.revoke", { device_id: d.id }))
                  }
                >
                  撤销
                </button>
              )}
            </div>
          ))}
        </section>
      )}
      {page === 4 && admin && (
        <section className="panel">
          <h2>最近 50 次变更</h2>
          {board.audit.map((a, i) => (
            <div key={i} className="entry">
              {a.name}
              <code>{a.action}</code>
              <small>{a.target}</small>
              <span />
              {when(a.created)}
            </div>
          ))}
        </section>
      )}
      {token && (
        <Modal title="保存设备令牌" close={() => save("")}>
          <p>仅显示这一次，请勿发到聊天或提交到仓库。</p>
          <pre>{token}</pre>
          <button onClick={() => navigator.clipboard.writeText(token)}>
            <Copy />
            复制令牌
          </button>
        </Modal>
      )}
      {modal === "new" && (
        <Modal title="登记工作" close={() => show("")}>
          <Form
            label="开始登记"
            submit={async (f) => {
              await cmd(p.id, "run.start", {
                ...Object.fromEntries(f),
                session: crypto.randomUUID(),
                intent_key: crypto.randomUUID(),
              });
              await refresh();
            }}
          >
            <label>
              工作摘要
              <input
                name="intent"
                required
                maxLength={240}
                placeholder="准备做什么？"
              />
            </label>
            <label>
              仓库与分支
              <select name="binding_id">
                {bindings.map((b) => (
                  <option key={b.id} value={b.id}>
                    {b.repo} / {b.branch}
                  </option>
                ))}
              </select>
            </label>
            <label>
              使用的 AI
              <input
                name="client"
                required
                maxLength={40}
                defaultValue="Codex"
              />
            </label>
            <label>
              类型
              <select name="mode">
                <option value="work">开发</option>
                <option value="read">调研</option>
              </select>
            </label>
          </Form>
        </Modal>
      )}
      {run && (
        <Modal title="执行详情" close={() => show("")}>
          <h3>{run.intent}</h3>
          <p>
            {run.name} · {run.client} · {run.repo} / {run.branch}
          </p>
          <p>
            开始 {when(run.created)}　最后活动 {when(run.seen)}
          </p>
          {Object.entries(run.summary)
            .filter(([k]) =>
              ["done", "remaining", "risks", "next", "outcome"].includes(k),
            )
            .map(([k, v]) => (
              <p key={k}>
                {
                  (
                    {
                      done: "已做",
                      remaining: "剩余",
                      risks: "风险",
                      next: "下一步",
                      outcome: "结果",
                    } as Record<string, string>
                  )[k]
                }
                　{String(v)}
              </p>
            ))}
          {run.summary.files?.map((f) => (
            <p key={f.path}>{f.path}</p>
          ))}
          {run.uid === user.id && run.state === "OPEN" && (
            <Form
              label="结束登记"
              submit={async (f) => {
                await cmd(
                  p.id,
                  "run.end",
                  {
                    run_id: run.id,
                    outcome: "completed",
                    done: f.get("done"),
                    remaining: "无",
                    risks: "无",
                    next: "无",
                    commits: [],
                  },
                  run.version,
                );
                await refresh();
              }}
            >
              <label>
                工作结果
                <input required name="done" placeholder="简述结果" />
              </label>
            </Form>
          )}
        </Modal>
      )}
    </>
  );
}
function grants(v: string) {
  return ["read", "execute", "configure"].slice(
    0,
    ["read", "execute", "configure"].indexOf(v) + 1,
  );
}
function Settings({
  project: p,
  bindings,
  admin,
  refresh,
}: {
  project: Project;
  bindings: Repo[];
  admin: boolean;
  refresh: () => Promise<void>;
}) {
  const [repos, set] = useState(bindings);
  return (
    <section className="panel">
      <h2>基本信息</h2>
      <Form
        label="校验并保存项目"
        submit={async (f) => {
          await cmd(
            p.id,
            "project.configure",
            {
              name: f.get("name"),
              enabled: f.has("enabled"),
              bindings: Object.fromEntries(
                repos.map((b, i) => [i, { repo: b.repo, branch: b.branch }]),
              ),
            },
            p.version,
          );
          await refresh();
          window.dispatchEvent(new Event("project-saved"));
        }}
      >
        <fieldset disabled={!admin}>
          <label>
            项目名称
            <input name="name" defaultValue={p.name} required maxLength={60} />
          </label>
          <p>项目标识　{p.slug}</p>
          <label>
            <input
              name="enabled"
              type="checkbox"
              defaultChecked={!!p.enabled}
            />{" "}
            启用项目（取消勾选后归档）
          </label>
          <h2>仓库与目标分支</h2>
          <p>
            自动使用项目创建者的个人连接。保存时逐一核对仓库、分支和远端 HEAD。
          </p>
          {admin ? (
            <RemotePicker
              api={api}
              onAdd={(repo, branch) =>
                set([...repos, { repo, branch, id: crypto.randomUUID() }])
              }
            />
          ) : (
            <small>仅项目创建者可修改绑定。</small>
          )}
          {repos.map((b, i) => (
            <div key={b.id} className="entry">
              <small>
                {b.verified ? "已验证 · " + b.head?.slice(0, 9) : "待验证"}
              </small>
              {(["repo", "branch"] as const).map((k) => (
                <input
                  key={k}
                  aria-label={k}
                  placeholder={k === "repo" ? "仓库路径" : "目标分支"}
                  required
                  value={b[k]}
                  onChange={(e) =>
                    set(
                      repos.map((r, j) =>
                        i === j
                          ? { ...r, verified: undefined, [k]: e.target.value }
                          : r,
                      ),
                    )
                  }
                />
              ))}
              <button
                type="button"
                aria-label="解除绑定"
                onClick={() => set(repos.filter((r) => r !== b))}
              >
                <X />
              </button>
            </div>
          ))}
          <button
            type="button"
            onClick={() =>
              set([
                ...repos,
                { repo: "", branch: "", id: crypto.randomUUID() },
              ])
            }
          >
            <Plus />
            添加仓库
          </button>
        </fieldset>
      </Form>
    </section>
  );
}
createRoot(document.getElementById("root")!).render(<App />);
