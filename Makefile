.PHONY: bootstrap dev db build check integration down seed
bootstrap:
	uv sync --frozen
	cd web && npm ci
	.venv/bin/python ops/init_env.py
db:
	.venv/bin/python ops/init_env.py
	docker compose up -d --wait db
	set -a; . ./.env; .venv/bin/alembic upgrade head
build:
	cd web && npm run build
dev: db build
	set -a; . ./.env; exec .venv/bin/uvicorn server.api:app --host 127.0.0.1 --port "$${COLLAB_PORT:-8100}" --no-access-log
check: build
	.venv/bin/python docs/dev-spec/check.py
	.venv/bin/ruff check server client migrations tests ops
	.venv/bin/python -m pytest -q -k 'not real_launcher'
integration: db
	. ./.env; TEST_DATABASE_URL="$$DATABASE_URL" .venv/bin/python -m pytest -q
seed:
	mkdir -p .local
	DATABASE_URL=sqlite:///.local/demo.db .venv/bin/alembic upgrade head
	DATABASE_URL=sqlite:///.local/demo.db .venv/bin/python -m server.seed
down:
	docker compose down
