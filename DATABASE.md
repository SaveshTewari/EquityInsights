# Equity Insights database: schema, backup, retention, recovery

v0.2.0 (Agent 3 — Database Architecture and Data Protection).
Implementation: `equity_insights/app/db.py` (schema/persistence) and
`equity_insights/app/backup.py` (backup/verify/restore).

## Storage locations

| What | Where |
| --- | --- |
| Live database (default) | `<project_root>/data/equity_insights.db` (plus SQLite `-wal`/`-shm` sidecars in WAL mode) |
| Live database (override) | Path in the `EQUITY_INSIGHTS_DB` environment variable, read on **every** call (tests set it per-test) |
| Backups | Caller-chosen destination; relative destinations are resolved against the cwd/project root, absolute ones may also be under the system temp dir. `EQUITY_INSIGHTS_BACKUP_DIR`, when set, adds an allowed root for safe resolution |
| Pre-restore snapshot | Auto-created next to the live DB as `<db>.pre-restore-<timestamp>.bak` (see Restore) |

The real `data/equity_insights.db` is never a test fixture: tests always
point `EQUITY_INSIGHTS_DB` (or explicit `db_path` arguments) at a temporary
directory.

If `EQUITY_INSIGHTS_DB` is unset and `data/equity_insights.db` does not yet
exist while a legacy `data/equitylens.db` is present, `_connect()` copies the
legacy database non-destructively via the SQLite online backup API, verifies
`PRAGMA quick_check == "ok"`, and leaves `data/equitylens.db` intact. Existing
backup files remain verifiable and restorable regardless of filename prefix;
only `prune_backups()` targets the new `equity-insights-*.db` prefix.

## Schema

`SCHEMA_VERSION = 2`, stored as `PRAGMA user_version = 2`.
`init_db()` is idempotent and doubles as the migration runner; every
public function in `db.py` also runs the same migration-friendly
`_ensure_schema()` before touching data (the v0.1 pattern).

| Table | Columns (v2) | Notes |
| --- | --- | --- |
| `scenarios` | `name TEXT PRIMARY KEY`, `payload_json TEXT NOT NULL`, `created_at TEXT NOT NULL`, `archived_at TEXT` (nullable) | v1 shape plus `archived_at`; `archived_at IS NULL` = active |
| `regulatory_audit` | `id INTEGER PRIMARY KEY AUTOINCREMENT`, `action TEXT NOT NULL`, `package_id TEXT`, `created_at TEXT NOT NULL` | unchanged from v1 |
| `datasets` | `id INTEGER PRIMARY KEY AUTOINCREMENT`, `name TEXT NOT NULL UNIQUE`, `kind TEXT`, `payload_json TEXT NOT NULL`, `source TEXT`, `created_at TEXT NOT NULL` | new in v2; `source` defaults to `"api"` on save |
| `snapshots` | `id INTEGER PRIMARY KEY AUTOINCREMENT`, `name TEXT NOT NULL UNIQUE`, `payload_json TEXT NOT NULL`, `created_at TEXT NOT NULL` | new in v2 |

Indexes: `idx_scenarios_name`, `idx_scenarios_created_at`,
`idx_scenarios_archived_at`, `idx_regulatory_audit_created_at`,
`idx_datasets_name`, `idx_datasets_created_at`, `idx_datasets_kind`,
`idx_snapshots_name`, `idx_snapshots_created_at` (all
`CREATE INDEX IF NOT EXISTS`).

Invariants carried over from v0.1: WAL journal mode;
**saves never overwrite** — `save_scenario`/`save_dataset`/
`save_snapshot` return `False` when the name already exists; payloads
are stored as JSON text (`json.dumps(..., default=str)`) and parsed
back on read.

### Migration story (v1 → v2)

v0.1 never set `user_version` (v1 databases report `0`). Migrating is
in-place — no rows are dropped, moved or rewritten:

1. `CREATE TABLE IF NOT EXISTS` creates the v2-only tables
   (`datasets`, `snapshots`) and is a no-op for the pre-existing v1
   `scenarios`/`regulatory_audit` tables.
2. If `PRAGMA table_info(scenarios)` lacks `archived_at`,
   `ALTER TABLE scenarios ADD COLUMN archived_at TEXT` adds it
   (the column is created directly for fresh v2 databases).
3. Indexes are created (after step 2, so the `archived_at` index
   cannot fail on a v1 table).
4. `PRAGMA user_version` is set to `2`.

Calling `init_db()` repeatedly, or on an already-v2 database, is a
no-op beyond re-asserting the same schema. This is covered by
`test_v1_to_v2_migration_preserves_scenarios`, which builds the exact
v1 schema by hand (including a legacy scenario row and audit row)
and asserts both survive migration intact.

### Introspection API (`db.py`)

```python
from equity_insights.app import db

db.SCHEMA_VERSION            # 2
db.init_db()                 # -> Path of the DB; creates/migrates schema
db.schema_version()          # PRAGMA user_version (0 if missing/corrupt; never creates the file)
db.integrity_check()         # True iff PRAGMA quick_check == "ok"; False (no exception) if missing/corrupt
db.database_status()         # {"path", "schema_version", "integrity_ok", "size_bytes", "tables"}
# db_path=... may be passed to schema_version / integrity_check / database_status
```

## Datasets, snapshots, archiving, retention

```python
db.save_dataset(name, kind, payload, source="api")  # False if name exists — never overwrites
db.get_dataset(name)        # {"id","name","kind","payload","source","created_at"} or None
db.list_datasets()          # metadata (no payload), ordered by name
db.delete_dataset(name)     # -> bool

db.save_snapshot(name, payload)  # False if name exists
db.get_snapshot(name)            # {"id","name","payload","created_at"} or None
db.list_snapshots()              # metadata (no payload), ordered by name

db.archive_scenario(name)        # sets archived_at; -> bool (False if missing/already archived)
db.list_scenarios()              # active only (v0.1 default)
db.list_scenarios(include_archived=True)
db.purge_archived(30)            # -> int, rows deleted (explicit call only)
db.purge_archived(30, now=some_datetime_or_iso_string)
```

Archiving never deletes data: an archived scenario is hidden from
`list_scenarios()` but `get_scenario()` still returns it (with its
`archived_at`). Retention is **explicit-call only** — there is no
background job. `purge_archived(older_than_days, now=None)` deletes
only rows whose `archived_at` parses and is strictly older than
`now - older_than_days` days; active rows, recently archived rows
and rows with unparseable timestamps are always kept. It raises
`ValueError` for a negative/non-integer `older_than_days` or an
unparseable `now`.

## Backup / verify / restore (`backup.py`)

Backups use the SQLite **online backup API** (`Connection.backup()`),
so a WAL-mode live database is copied as one transactionally
consistent snapshot — never a torn raw-file copy taken while
`-wal`/`-shm` sidecars are pending.

```python
from equity_insights.app import backup

info = backup.backup_database("data/backups/equity-insights-2026-12-14.db")
# -> {"path", "sha256", "size_bytes", "integrity_ok", "schema_version", "created_at"}

check = backup.verify_backup("data/backups/equity-insights-2026-12-14.db")
# -> {"exists", "integrity_ok", "sha256", "size_bytes", "schema_version", "valid"}

result = backup.restore_database("data/backups/equity-insights-2026-12-14.db")
# -> {"restored_from", "pre_restore_backup", "integrity_ok"}
```

Command-line equivalents (same API, one-liners):

```bash
.venv/bin/python -c "from equity_insights.app.backup import backup_database; print(backup_database('data/backups/equity-insights-backup.db'))"
.venv/bin/python -c "from equity_insights.app.backup import verify_backup; print(verify_backup('data/backups/equity-insights-backup.db'))"
.venv/bin/python -c "from equity_insights.app.backup import restore_database; print(restore_database('data/backups/equity-insights-backup.db'))"
.venv/bin/python -c "from equity_insights.app.db import database_status; print(database_status())"
```

Semantics:

- `backup_database(dest_path, db_path=None)` — `db_path=None` means
  the configured database (`EQUITY_INSIGHTS_DB` or the default path). It
  refuses (`ValueError`) a missing source DB, a destination equal to
  the source, an unsafe destination, or a failed copy. The result
  describes the backup **after** writing it, with `sha256` recomputed
  from the file on disk, so it can be compared with
  `hashlib.sha256(Path(dest).read_bytes()).hexdigest()`.
- `verify_backup(path)` — `valid` requires: file exists, non-empty,
  `PRAGMA quick_check == "ok"`, and `user_version >= 1` (a real
  Equity Insights database, not an empty/garbage file — note a 0-byte file
  passes SQLite's own `quick_check`, hence the extra checks).
  Missing files return `exists=False, sha256=None, valid=False`
  rather than raising.
- `restore_database(src_path, db_path=None)`:
  1. **Refuses** (`ValueError`, current DB untouched) when the source
     is missing, corrupt, not a SQLite/Equity Insights database, or its
     path escapes the allowed roots.
  2. If a current database exists, snapshots it first to
     `<db>.pre-restore-<timestamp>.bak` (online backup API; raw byte
     copy fallback if the current file is too corrupt for the API)
     and reports it as `pre_restore_backup` (`None` when there was no
     current DB).
  3. Copies the backup over the target, then re-runs
     `integrity_check`. On copy failure or a failed integrity check
     it attempts rollback from the pre-restore snapshot and raises
     `RuntimeError` (with no prior DB, a corrupt restored file is
     removed instead).
  4. The restored file is deliberately **not** auto-migrated; call
     `db.init_db()` afterwards to bring a v1 backup to v2 (the web app
     already does this lazily on every scenario/regulatory path).

### Path safety

`safe_resolve(p) -> Path` resolves `p` (`..`, symlinks, `~`) and
raises `ValueError` if the result escapes the allowed roots:
relative paths must stay inside the cwd, the project root, or
`EQUITY_INSIGHTS_BACKUP_DIR`; absolute paths may additionally be under the
system temp directory (where pytest `tmp_path` and `/tmp/opencode`
live). All `backup.py` path arguments go through it — except the
*default* configured database path when `db_path` is omitted, which
is trusted operator configuration (`EQUITY_INSIGHTS_DB`); an explicitly
passed `db_path` is gated. This is intentionally simple, local-app
protection against `../` traversal (to be audited by Agent 8), not a
sandbox.

## Corruption recovery

1. **Detect:** `db.database_status()` / `db.integrity_check()` /
   `backup.verify_backup(...)`. `integrity_check` never raises — a
   corrupt or non-SQLite file simply returns `False`
   (`schema_version` likewise returns `0` for such files).
2. **Quarantine:** stop the app; copy the suspect files aside
   (`equity_insights.db`, `-wal`, `-shm`) before doing anything else.
   Do **not** run `init_db()` against a corrupt file hoping to fix
   it — schema creation cannot repair broken pages, and
   `save_*` calls would fail against it anyway.
3. **Restore:** `restore_database(<known-good-backup>)`. The corrupt
   live file is first snapshotted to
   `<db>.pre-restore-<timestamp>.bak` (raw copy if the backup API
   cannot read it), so even the corrupt state is preserved.
4. **Verify:** the restore result's `integrity_ok`, plus
   `verify_backup()` on the snapshot you restored from, plus a
   spot-check of `db.list_scenarios()`/`db.database_status()`.
5. **No usable backup?** If the file is a genuine SQLite database
   with damage localised to some pages, `sqlite3 .recover`
   (CLI) can salvage rows into a fresh file; then point
   `EQUITY_INSIGHTS_DB` at the salvaged file, run `db.init_db()` to
   migrate it to v2, and re-check `integrity_check()`. Data not in
   any backup and not salvageable is lost — that is why backups
   should be taken regularly and verified with their SHA-256.

## Tests

`tests/test_db_backup.py` (all under `tmp_path`): v1→v2 migration
preserves rows; backup + SHA-256 recompute match; garbage backup →
`valid is False` and restore refuses without mutating the live DB;
backup → mutate → restore returns the original data and creates a
valid pre-restore snapshot; duplicate scenario/dataset/snapshot saves
return `False` unchanged; snapshot save/get/list; `purge_archived`
removes only old archived rows; traversal paths rejected;
`database_status` keys. The preserved v0.1 API used by
`equity_insights/app/main.py` (`init_db`, `save_scenario`, `get_scenario`,
`list_scenarios`, `delete_scenario`, `log_regulatory_audit`, WAL,
env-driven path) is unchanged and covered by `tests/test_api.py`.
