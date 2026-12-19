# Django ORM and schema migration strategy

## Source of truth

The versioned SQL files under `database/schema/` are the authoritative PostgreSQL DDL. The backend carries deployment copies under `backend/core/sql/` so migrations work inside the backend image, which does not mount the repository root.

Django models in `backend/core/models.py` are ORM mappings to these existing tables. They are deliberately `managed = False`: Django must not generate competing CREATE TABLE statements for the same schema.

## Applying the schema

The initial Django migration `core.0001_apply_postgresql_schema` applies, in order:

1. `001_initial_schema.sql`
2. `002_integrity_and_balances.sql`

The follow-up migrations apply:

3. `core.0002_posted_return_quantity_reservation` → `003_posted_return_quantity_reservation.sql`
4. `core.0003_supplier_credit_ledger` → `004_supplier_credit_ledger.sql`

Migrations are forward-only; reverse operations are intentionally no-ops because dropping business data during a rollback is unsafe. Migrations 0001 and 0003 are non-atomic because their SQL files contain their own transaction boundaries.

The backend container startup runs `python manage.py migrate`, so a fresh database receives the schema before Gunicorn starts.

## Change procedure

For every future database change:

1. Add the next numbered SQL migration under `database/schema/`.
2. Add the identical deployment copy under `backend/core/sql/`.
3. Add a new Django migration that runs that SQL file.
4. Add or update ORM mappings and PostgreSQL integration tests.
5. Verify both SQL copies are byte-for-byte identical.
6. Apply against a disposable PostgreSQL 16 database before deployment.

Do not edit an already released SQL migration. Create a new numbered migration instead.

## Automated test suite

PostgreSQL integration tests are in `backend/core/tests.py`. They check the expected tables/views, branch and source-invoice integrity, return calculations, idempotent posting, customer and supplier credit settlement/refund, and API intake. A test also verifies that rejected quantities from a posted return remain returnable.

Run from the `backend` directory:

```powershell
python manage.py test core --verbosity 2
```

The tests require PostgreSQL; SQLite is not a supported substitute for trigger and constraint tests.

## Current limitations

- The ORM mappings cover the current base schema; additional constraints and trigger behavior remain enforced by PostgreSQL SQL migrations.
- GitHub Actions has verified the original schema smoke tests on PostgreSQL 16. The newest service/API tests and frontend/Docker build must pass in the latest workflow before being considered verified.
- A successful GitHub commit is not evidence that Windows installation, LAN operation, or backup restoration has passed.
