from alembic import op

revision = "002"
down_revision = "001"


def upgrade():
    for sql in [
        "alter table bindings add column verified bigint",
        "alter table bindings add column head text",
        "alter table bindings add column authority text",
        "create table requirements(id text primary key,pid text not null references projects(id),seq int not null,owner text references users(id),version int not null,doc text not null,updated bigint not null,unique(pid,seq))",
        "create table ideas(id text primary key,pid text references projects(id),owner text references users(id),title text,body text,state text,req_id text references requirements(id),version int,reason text,created bigint)",
        "alter table runs add column task_id text",
        "alter table runs add column req_id text references requirements(id)",
        "alter table runs add column base_sha text",
        "create index task_run on runs(pid,task_id,state)",
        "create unique index task_writer on runs(pid,task_id) where state='OPEN' and task_id is not null",
    ]:
        op.execute(sql)
