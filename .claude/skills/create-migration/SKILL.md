---
name: create-migration
description: Create and verify a Django migration for Finance-Tracker after a model change in core/ or sanctum/.
disable-model-invocation: true
---
# create-migration

1. Confirm the model change in `core/models.py` or `sanctum/` models is complete.
2. `python manage.py makemigrations <core|sanctum> --name <short_snake_case_reason>`
3. Read the generated file. Stop and tell the user if it drops or renames a column holding money or ledger data, or makes a populated column non-nullable without a default: those need a data migration first.
4. Money fields must stay `DecimalField` (see `core/fields.py` / `core/money.py`), never `FloatField`.
5. `python manage.py makemigrations --check --dry-run` must report no changes.
6. `python -m pytest -q tests/test_schema.py` and then the full suite; report real results.
7. Do not run `migrate` against `DATABASE_URL` (Neon production). Local DB only, unless the user says otherwise.
