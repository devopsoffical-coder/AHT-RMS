# Django ORM and schema migration strategy

## Source of truth

The versioned SQL files under `database/schema/` are the authoritative PostgreSQL DDL. The backend carries deployment copies under `backend/core/sql/` so migrations work inside the backend image, which does not mount the repository root.

Django models in `backend/core/models.py` are ORM mappings to these existing tables. They are deliberately `managed = False`: Django must not generate competing CREATE TABLE statements for the same schema.

## Applying the schema

The initial Django migration `core.0001_apply_postgresql_schema` applies, in order:

1. `001_initial_schema.sql`
2. `002_integrity_and_balances.sql`

The migration is non-atomic because each SQL file contains its own transaction boundaries. The migration is forward-only; reverse operations are intentionally no-ops because dropping business data during a rollback is unsafe.

The existing backend container startup runs `python manage.py migrate`, so a fresh database receives the schema before Gunicorn starts.

## Change procedure

For every future database change:

1. Add the next numbered SQL migration under `database/schema/`.
2. Add the identical deployment copy under `backend/core/sql/`.
3. Add a new Django migration that runs that SQL file.
4. Add or update ORM mappings and PostgreSQL integration tests.
5. Verify both SQL copies are byte-for-byte identical.
6. Apply against a disposable PostgreSQL 16 database before merging/deployment.

Do not edit an already released SQL migration. Create a new numbered migration instead.

## Automated test suite\n\nInitial PostgreSQL integration smoke tests are in `backend/core/tests.py`. They check the expected tables/views, reject a warehouse from another branch, reject return quantities above the source invoice line, and reject a mismatched original price snapshot. Run them after starting the stack with:\n\n```powershell\ndocker compose exec backend python manage.py test core --verbosity 2\n```\n\nThe tests require PostgreSQL; SQLite is not a supported substitute for these trigger and constraint tests.\n\n## Current limitations

- The ORM mappings cover the current base schema; additional constraints and trigger behavior remain enforced by PostgreSQL SQL migrations.
- The schema migration and ORM mappings have been committed, but have not yet been executed against PostgreSQL in this environment.
- Automated PostgreSQL integration tests are the next task. A successful GitHub commit is not evidence of a successful migration run.
