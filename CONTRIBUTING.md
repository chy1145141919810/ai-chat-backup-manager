# Contributing

**English** | [简体中文](CONTRIBUTING.zh-CN.md)

Issues and pull requests are welcome, in English or Chinese.

## Privacy rules

This project handles private conversations. These rules have no exceptions:

- Never commit real chat data, not even edited. Test data must be invented and belongs in
  `backend/tests/fixtures/`.
- Never write personal paths, user names or keys into code, configuration or tests.
- Remove paths and conversation text from logs before you post them in an issue.

## Development

Install the project as described in the [README](README.md#build-from-source). For the backend, also run
`pip install -e ".[dev]"` in `backend/`. For the frontend, keep the backend running, start
`npm run dev` in `frontend/` and open <http://127.0.0.1:5173>.

Run what CI runs before you open a pull request:

```bash
cd backend
ruff check . ../scripts --config pyproject.toml
ruff format --check . ../scripts --config pyproject.toml
pytest

cd ../frontend
npm run lint
npm run typecheck
npm run build
```

## Conventions

- **History is never deleted.** A sync must not delete conversations, messages or attachments. When
  something disappears at the source, it may only set `source_missing`.
- **Database changes are new migration scripts** in `backend/app/db/migrations/`, named like
  `0002_description.sql`. Do not change a script that has been released.
- **API models exist twice.** Change `frontend/src/api/types.ts` along with the backend.
  `backend/tests/test_contract.py` compares the field names.
- **Interface texts exist in Chinese and English**, in `frontend/src/lib/messages.ts`. The build fails
  when one is missing.

## Writing an adapter

1. Subclass `BaseProviderAdapter` from `backend/app/adapters/base.py` and register it in
   `backend/app/adapters/__init__.py`.
2. Only read from the source folder, and call `is_sensitive_path()` before opening any file.
3. `scan_incremental()` must report every conversation that exists at the source. Use
   `UnchangedConversation` if it has not changed and `ScanWarning` if it cannot be read. What is not
   reported gets marked as missing. After a `ScanWarning`, that sync marks nothing.
4. An `UnchangedConversation` needs the same `external_id` that a full parse would give. Otherwise
   every sync becomes a full scan.
5. Read local files with the functions in `backend/app/adapters/local_files.py`. They deal with
   broken lines, compressed files and read-only access to SQLite. Warnings must not contain
   conversation text.
6. The `external_id` must be stable. Otherwise repeated syncs store everything twice.
7. Read exports with `ExportFile` from `backend/app/adapters/exports.py`, and never unpack them to
   disk.

## Scheduled jobs

Tests must not touch the scheduler of the system. `tests/conftest.py` blocks
`schedule.run_command()`. Replace it with a fake in tests that need it.
