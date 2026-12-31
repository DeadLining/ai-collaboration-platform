from alembic import op

revision = "001"
down_revision = None


def upgrade():
    for sql in [
        "\ncreate table users(id text primary key, login text unique not null, name text not null, password_hash text not null, created bigint not null)",
        "\ncreate table sessions(digest text primary key, uid text references users(id), csrf text not null, created bigint not null, seen bigint not null)",
        "\ncreate table projects(id text primary key, slug text unique not null, name text not null, enabled int not null default 1, version int not null default 1, created bigint not null)",
        "\ncreate table members(pid text references projects(id), uid text references users(id), grants text not null, primary key(pid,uid))",
        "\ncreate table bindings(id text primary key, pid text references projects(id), repo text not null, branch text not null, enabled int not null default 1, unique(pid,repo,branch),unique(pid,id))",
        "\ncreate table devices(id text primary key, digest text unique not null, uid text references users(id), pid text references projects(id), label text not null, actions text not null, expires bigint not null, revoked bigint, created bigint not null)",
        "\ncreate table requests(actor text, pid text, action text, request_key text, body_hash text not null, result text not null, created bigint not null, primary key(actor,pid,action,request_key))",
        "\ncreate table audit(id text primary key, pid text references projects(id), uid text references users(id), action text not null, target text not null, request_id text not null, created bigint not null)",
        "\ncreate index audit_time on audit(pid,created)",
        "\ncreate table runs(id text primary key,pid text not null, binding_id text not null, uid text references users(id), device_id text references devices(id), client text not null, session_key text not null,intent_key text not null,intent text not null,mode text not null,state text not null, summary text not null, seq int not null default 0, version int not null default 1, created bigint not null, seen bigint not null, ended bigint, foreign key(pid,binding_id) references bindings(pid,id))",
        "\ncreate unique index active_intent on runs(pid,uid,session_key,intent_key) where state='OPEN'",
        "\ncreate index board_time on runs(pid,seen)",
        "\ncreate table progress(run_id text references runs(id),seq int, summary text not null, created bigint not null, primary key(run_id,seq))",
        "\n",
    ]:
        if sql.strip():
            op.execute(sql.strip())
