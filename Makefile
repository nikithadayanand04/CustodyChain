# CustodyChain — one-command workflows (Windows: use make.ps1 with the same target names)
# DB_MODE=docker (default when docker is installed) or local (no-Docker fallback).
PY      := .venv/bin/python
DB_MODE ?= $(shell grep -E '^DB_MODE=' .env 2>/dev/null | cut -d= -f2 || echo docker)

.PHONY: setup venv env db-up db-down seed run worker test test-fast demo-race demo-deadlock \
        demo-append-only demo-tamper demo-tamper-full demo-failover demo-mapreduce demo-gps \
        demo-all screenshots clean

setup: venv env db-up
	$(PY) scripts/setup.py

venv:
	@test -d .venv || python3 -m venv .venv
	@.venv/bin/pip install -q -r requirements.txt

env:
	@test -f .env || cp .env.example .env
	@mkdir -p docker/mongo anchors evidence_store
	@test -f docker/mongo/keyfile || (openssl rand -base64 756 > docker/mongo/keyfile && chmod 400 docker/mongo/keyfile)

db-up:
ifeq ($(DB_MODE),local)
	scripts/local_db.sh start
else
	docker compose up -d
	@echo "waiting for replica-set init..." && docker wait coc-mongo-init >/dev/null && docker logs coc-mongo-init | tail -3
endif

db-down:
ifeq ($(DB_MODE),local)
	scripts/local_db.sh stop
else
	docker compose down
endif

seed:
	$(PY) scripts/seed.py

run:
	$(PY) -m flask --app app:create_app run --port 5050

worker:
	$(PY) worker/ledger_worker.py

test:
	$(PY) -m pytest -q tests

test-fast:
	$(PY) -m pytest -q tests -m "not browser"

demo-race:
	$(PY) demos/demo_race.py
demo-deadlock:
	$(PY) demos/demo_deadlock.py
demo-append-only:
	$(PY) demos/run_sql_demo.py demos/demo_append_only.sql
demo-tamper:
	$(PY) demos/demo_tamper.py
demo-tamper-full:
	$(PY) demos/demo_tamper_full.py
demo-failover:
	$(PY) demos/demo_failover.py
demo-mapreduce:
	$(PY) demos/demo_mapreduce.py
demo-gps:
	$(PY) demos/gps_simulator.py --seal-break
demo-all:
	$(PY) demos/run_all.py

screenshots:
	$(PY) tests/take_screenshots.py

clean:
	rm -rf .pytest_cache __pycache__ */__pycache__
