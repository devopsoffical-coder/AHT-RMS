# Windows Offline Installation

## Server requirements

- A supported 64-bit Windows machine.
- Docker Desktop with the WSL 2 backend enabled.
- Enough local disk space for PostgreSQL, attachments, and backups.
- A fixed LAN IP address or a stable local DNS name.
- Windows Firewall rule allowing inbound TCP on the configured application port (8080 by default) only from the trusted office network.

## First installation (internet available)

1. Install and start Docker Desktop.
2. Clone or download this repository onto the server.
3. Copy `.env.example` to `.env`.
4. Change `POSTGRES_PASSWORD` and `DJANGO_SECRET_KEY` to unique private values.
5. Run PowerShell as an administrator only when required for firewall configuration.
6. From the repository folder, run `./scripts/start-windows.ps1`.
7. Open `http://localhost:8080/api/health/` to verify the API and database health endpoint.
8. Open `http://localhost:8080` from the server, then from another PC on the same LAN using the server IP.

The first image build downloads base images and JavaScript/Python dependencies. Therefore, perform this initial build while internet access is available. To move the finished images to a machine with no internet, run `./scripts/export-images-windows.ps1` on the connected build machine, copy the `offline-bundle` folder and project files to the offline server, then run `./scripts/import-images-windows.ps1` there. Create the server's private `.env` file and start the application.

## Running without internet

After all images have been built and dependencies are present locally, normal start/stop and application use do not need internet access. Do not run `docker compose pull` while offline. Verify offline readiness by disconnecting the WAN connection and testing all workflows.

For moving the installation to another computer with no internet, use the image export/import scripts. The exported bundle contains application images and the PostgreSQL image; it does not contain business data or private secrets. Copy backups separately when migrating an existing installation.

## Daily operation

- Start: `./scripts/start-windows.ps1`
- Stop: `./scripts/stop-windows.ps1`
- Create operator: `./scripts/create-admin-windows.ps1` (first setup only)\n- Backup: `./scripts/backup-windows.ps1`
- Restore (destructive; requires explicit `RESTORE` confirmation): `./scripts/restore-windows.ps1 -DumpFile .\\backups\\aht-rms-YYYYMMDD-HHMMSS.dump -MediaFolder .\\backups\\media-YYYYMMDD-HHMMSS`
- Access from LAN: `http://SERVER-IP:8080`

Do not expose PostgreSQL port 5432 to the office LAN. Only the web application port should be reachable by workstations.

## Backup caution

The backup script creates a PostgreSQL custom-format dump and a media copy. The restore script replaces the current database and clears/replaces `/app/media`, so run it only after confirming the exact backup paths and typing `RESTORE`. First test restore on a disposable server/database. Verify login, return history, customer/supplier balances, stock balances, and attachments before production use. Keep backups on a separate physical disk.
