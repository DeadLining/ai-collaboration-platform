from alembic import op

revision = "003"
down_revision = "002"


def upgrade():
    op.execute("alter table projects add column creator text references users(id)")
    op.execute(
        "update projects set creator=(select uid from audit where pid=projects.id and action='project.create' order by created,id limit 1)"
    )
    op.execute("""create table connections(
    uid text primary key references users(id), account text not null, endpoint text not null,
    key_type text not null, public_key text not null, secret text not null,
    generation text not null, tested bigint)""")
