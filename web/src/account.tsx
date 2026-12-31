import { useState, useEffect } from "react";
import { KeyRound, CheckCircle2, Copy } from "lucide-react";
type Profile = {
  endpoint: string;
  configured: boolean;
  account?: string;
  public_key?: string;
  tested?: number;
  key_type?: string;
};
type Api = (path: string, body?: object) => Promise<any>;

export function Connection({ api }: { api: Api }) {
  const [p, set] = useState<Profile>(),
    [msg, say] = useState(""),
    [busy, spin] = useState(false),
    [edit, editing] = useState(false),
    [upload, toggle] = useState(false);
  async function load(body?: object) {
    spin(true);
    say("");
    try {
      const info = await api("me/gerrit", body);
      set(info);
      editing(!info.configured);
      toggle(false);
      if (body)
        say(
          info.tested
            ? "连接验证成功"
            : info.configured
              ? "公钥已就绪，请添加至 Gerrit 后测试连接"
              : "连接已移除",
        );
    } catch (e) {
      say((e as Error).message);
    } finally {
      spin(false);
    }
  }
  useEffect(() => {
    load();
  }, []);
  return (
    <>
      <header>
        <div>
          <small>账号设置</small>
          <h1>我的 Gerrit 连接</h1>
        </div>
      </header>
      <section className="panel connection">
        <h2>
          <KeyRound /> 个人 SSH 身份
        </h2>
        <p>
          新项目自动使用你的连接。项目成员不会获得你的私钥，开发者仍使用自己的
          Git 身份送审。
        </p>
        <p>
          公司 Gerrit　<code>{p?.endpoint || "未配置服务地址"}</code>
        </p>
        {p?.configured && (
          <>
            <div className="entry">
              <b>{p.account}</b>
              <span />
              {p.key_type === "local" ? "本机密钥引用" : "个人专用密钥"}　
              {p.tested ? <strong>已验证</strong> : "等待验证"}
            </div>
            <p>将下方公钥添加到 Gerrit 的 SSH Public Keys，再测试连接。</p>
            <pre>{p.public_key}</pre>
            <button
              disabled={busy}
              className="primary"
              onClick={() => load({ op: "test" })}
            >
              <CheckCircle2 />
              测试连接
            </button>
            <button
              onClick={() =>
                navigator.clipboard
                  .writeText(p.public_key!)
                  .then(() => say("已复制公钥"))
              }
            >
              <Copy />
              复制公钥
            </button>
            <button onClick={() => editing(!edit)}>更换密钥</button>
            <button
              disabled={busy}
              onClick={() =>
                confirm("移除后，你创建的所有项目都要重新验证绑定。继续？") &&
                load({ op: "remove" })
              }
            >
              移除连接
            </button>
          </>
        )}
        {edit && (
          <form
            onSubmit={async (e) => {
              e.preventDefault();
              const f = e.currentTarget;
              if (
                p?.configured &&
                !confirm("更换将使所有关联仓库暂时失效，需重新验证。继续？")
              )
                return;
              const data = new FormData(f);
              try {
                const file = data.get("file") as File;
                if (file && file.size > 16384) throw Error("文件过大");
                const key = file ? await file.text() : undefined;
                await load({
                  op: "save",
                  account: data.get("account"),
                  private_key: key,
                  replace: p?.configured,
                });
                f.reset();
              } catch (e) {
                say((e as Error).message);
              }
            }}
          >
            <label>
              Gerrit 用户名
              <input
                required
                name="account"
                autoComplete="off"
                defaultValue={p?.account}
              />
            </label>
            <label>
              <input
                type="checkbox"
                checked={upload}
                onChange={(e) => toggle(e.target.checked)}
              />{" "}
              导入仅用于平台的专用密钥
            </label>
            {upload ? (
              <label>
                未设口令的 OpenSSH 专用私钥（不超过 16 KiB）
                <input name="file" type="file" required />
              </label>
            ) : (
              <small>
                生成独立密钥并加密保存。请勿上传日常开发使用的个人私钥。
              </small>
            )}
            <button className="primary" disabled={busy || !p?.endpoint}>
              {upload ? "导入专用密钥" : "生成专用密钥"}
            </button>
          </form>
        )}
        <p role="status">{busy ? "正在连接…" : msg}</p>
      </section>
    </>
  );
}
export function RemotePicker({
  api,
  onAdd,
}: {
  api: Api;
  onAdd?: (repo: string, branch: string) => void;
}) {
  const [p, set] = useState<Profile>(),
    [repos, list] = useState<string[]>([]),
    [repo, select] = useState(""),
    [branches, heads] = useState<Record<string, string>>({}),
    [msg, say] = useState("正在读取个人连接…");
  useEffect(() => {
    let active = true;
    api("me/gerrit")
      .then(async (info) => {
        if (!active) return;
        set(info);
        if (!info.tested) {
          say("请先在「我的连接」完成验证，也可先创建空项目。");
          return;
        }
        const r = await api("me/repositories");
        if (active) {
          list(r.projects);
          say(r.projects.length ? "" : "当前连接没有可绑定的授权仓库");
        }
      })
      .catch((e) => say(e.message));
    return () => {
      active = false;
    };
  }, []);
  useEffect(() => {
    if (!repo) return;
    let active = true;
    say("查询分支…");
    api("me/repositories?repo=" + encodeURIComponent(repo))
      .then((data) => {
        if (active) {
          heads(data.branches);
          say(Object.keys(data.branches).length ? "" : "暂无分支");
        }
      })
      .catch((e) => {
        if (active) say(e.message);
      });
    return () => {
      active = false;
    };
  }, [repo]);
  const [branch, pick] = useState("");
  return (
    <div className="picker">
      <small>
        {p?.tested
          ? "自动使用我的连接 · " + p.account + " @ " + p.endpoint
          : "个人 Gerrit 连接"}
      </small>
      {repos.length > 0 && (
        <select
          aria-label="选择 Gerrit 仓库"
          name={onAdd ? undefined : "repo"}
          value={repo}
          onChange={(e) => {
            select(e.target.value);
            heads({});
            pick("");
            say("");
          }}
        >
          <option value="">选择仓库{onAdd ? "" : "（可稍后绑定）"}</option>
          {repos.map((r) => (
            <option key={r}>{r}</option>
          ))}
        </select>
      )}
      {repo && (
        <select
          name={onAdd ? undefined : "branch"}
          aria-label="选择目标分支"
          required={!onAdd}
          value={branch}
          onChange={(e) => pick(e.target.value)}
        >
          <option value="">选择目标分支</option>
          {Object.keys(branches).map((k) => (
            <option key={k}>{k}</option>
          ))}
        </select>
      )}
      {branch && <small>HEAD · {branches[branch]?.slice(0, 12)}</small>}
      {onAdd && (
        <button
          type="button"
          disabled={!branch}
          onClick={() => {
            onAdd(repo, branch);
            select("");
            pick("");
          }}
        >
          添加到项目
        </button>
      )}
      {msg && <small>{msg}</small>}
    </div>
  );
}
