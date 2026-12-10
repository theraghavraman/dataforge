# DataForge

A visual ETL designer. You build a mapping by dragging sources, filters, joiners, lookups, routers, aggregators and SCD Type 1/2 nodes onto a canvas. DataForge compiles it to SQL and runs it.

The repo has two parts:

- **`studio/`**: the original browser app. It runs completely in the tab on DuckDB-WASM, with column-level lineage, a workflow designer, data quality rules, and export to Snowflake SQL, PySpark or dbt. This is what the live site serves: https://theraghavraman.github.io/dataforge/
- **The root**: a team server (2.1.0-rc2) written in Python/FastAPI. Several people can share projects, and jobs and schedules keep running when nobody has the browser open.

## Trying the studio

Open the live site and use **Load Sample**. The examples in `studio/samples/` come with input CSVs and the outputs they should produce.

## Running the team server

Linux, Python 3.12 or 3.13, SQLite 3.39+.

```bash
python3 -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements.txt
export DATAFORGE_DATA_DIR="$PWD/var"
export DATAFORGE_ORIGIN="http://127.0.0.1:8080"
python -m app.cli init
python -m app.cli create-admin --email you@example.com --name "Admin"
python scripts/run_local.py
```

Open http://127.0.0.1:8080. `run_local.py` starts the API, the worker and the maintenance process together, and Ctrl+C stops all three. `create-admin` asks for a password. There are no default logins.

To load the sample pipeline: `python scripts/load_example.py --email you@example.com --create-workspace "Demo"`. Then open **Projects > Run pipeline**, compile, check the SQL and queue it. You should get North = 130.0 and South = 40.0.

## What the server does

- **Accounts:** Argon2id passwords, TOTP MFA with recovery codes, optional OIDC sign-in, and owner/editor/viewer roles for each workspace.
- **Projects:** shared projects and CSV files, with the last 20 revisions kept. Restoring an old one saves it as a new revision.
- **Running jobs:** pipelines run as read-only SQLite subprocesses, with a queue, cancellation, schedules and optional approval by a second owner.
- **Backups:** encrypted (AES-GCM). They restore to a new directory, with sessions revoked and schedules paused.
- **Notifications:** email and webhooks, plus an optional S3 copy of backups.

The server's compiler handles 13 node types: CSV source, filter, expression, sorter, aggregator, joiner, union, rank, router and the CSV/JSON/preview/reject targets. SCD, lookup, Excel/Parquet and raw SQL nodes only run in the browser studio for now. Details are in [docs/PIPELINES.md](docs/PIPELINES.md).

## Tests

```bash
python -m pip install -r requirements-dev.txt
python -m playwright install chromium
python scripts/check_all.py --origin
```

The server tests need Linux. On a Mac, run them in a Docker container, or let the `release-checks` workflow run them on GitHub.

## Before you deploy it

It's a release candidate. Production startup stays blocked until the checks in [deploy/README.md](deploy/README.md) pass: TLS, trusted proxies, keys and backups. `requirements.txt` pins minimum versions, not a lockfile, so install and audit on the machine you deploy to. Operations, identity and migration notes are in `docs/`.

## License

MIT.
