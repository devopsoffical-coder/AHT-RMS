# AHT RMS — AHT Returns Management System

AHT RMS is a standalone returns-management application. The target deployment is an on-premises Windows or Linux server with PostgreSQL, accessible to office workstations over the local network.

## Offline edition architecture

- Frontend: React + TypeScript, Arabic RTL.
- Backend: Python + Django REST Framework.
- Database: PostgreSQL 16.
- Local web server / reverse proxy: Nginx.
- Packaging: Docker Compose.
- Attachments and database data: persistent local Docker volumes.
- GitHub stores source code; it is not required by the running application.
- No Vercel or Supabase runtime dependency.

Normal operation is intended to work without internet after the server images and dependencies have been installed. The initial build currently requires internet to obtain container base images and package dependencies. A portable image export/import package and verified restore procedure are still pending.

## Product decisions

- Independent product; not part of AHT ERP or AHT POS.
- Single administrator/operator; no multi-user roles or permission-management module.
- Sales and purchase returns.
- Partial acceptance and rejection, including partial quantities within a return line.
- Item-specific consumption policy with 12 monthly tiers.
- Each tier supports either a percentage or a fixed amount per accepted unit.
- After month 12, consumption is entered manually with a reason.
- Customer credit can be applied partially to future purchases or refunded in cash.
- Return calculations are snapshotted so later policy edits do not alter historical returns.
- Financial rounding: 2 decimal places.

## Current repository status

The initial local deployment scaffold is committed:
- Docker Compose services for PostgreSQL, Django API, and Nginx-served React frontend.
- Local environment template and Git ignore rules.
- Initial Arabic RTL dashboard shell.
- API/database health endpoint.
- Initial PostgreSQL schema at `database/schema/001_initial_schema.sql`.
- Database hardening migration `database/schema/002_integrity_and_balances.sql` for return-source validation, lifecycle checks, idempotency indexes, and ledger-derived balance views.
- Database migration notes and validation checklist at `docs/database/SCHEMA_002_NOTES.md`.
- Django ORM mappings in `backend/core/models.py` and SQL-authoritative migration `backend/core/migrations/0001_apply_postgresql_schema.py`.
- Initial PostgreSQL integration tests in `backend/core/tests.py`.
- Django schema ownership and migration procedure at `docs/database/DJANGO_SCHEMA_STRATEGY.md`.
- Windows Docker image export/import scripts for transferring the application to an offline server.
- Windows start, stop, and initial backup scripts.
- Windows LAN/offline installation notes.

The dashboard is currently a visual shell. SQL schema files 001 and 002 are committed but have not yet been executed or validated against PostgreSQL. Business APIs and workflow services, authentication policy, financial posting, inventory movements, backup restoration, and automated PostgreSQL integration tests have been added but have not yet been executed. Django ORM mappings and the initial SQL-backed migration have been committed but remain unexecuted/unverified. Do not use this scaffold as a production system.

## Start on Windows (development / first build)

1. Install Docker Desktop with WSL 2.
2. Copy `.env.example` to `.env` and change the secrets.
3. Run `./scripts/start-windows.ps1` in PowerShell.
4. Open `http://localhost:8080`.
5. Check `http://localhost:8080/api/health/`.

From another PC on the same LAN, use `http://SERVER-IP:8080`. Configure Windows Firewall to allow the application port only from the trusted office network. Do not expose PostgreSQL port 5432 to workstations.

See [Windows offline installation](docs/architecture/WINDOWS_OFFLINE_INSTALL.md) and [offline deployment architecture](docs/architecture/OFFLINE_DEPLOYMENT.md).

## Planned structure

```
AHT-RMS/
├── backend/
├── frontend/
├── database/
│   ├── migrations/
│   ├── schema/
│   └── seeds/
├── docs/
├── scripts/
└── tests/
```

## Development principles

- Enforce business rules on the server and inside database transactions.
- Prevent duplicate posting of return, stock, credit, and refund operations.
- Keep an auditable history of changes and posting actions.
- Never modify historical return snapshots when item policies change.
- Never claim a feature or test is complete without verification.
