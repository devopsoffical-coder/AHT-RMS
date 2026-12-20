# Windows Offline Installation

## Server requirements

- A supported 64-bit Windows machine.
- Docker Desktop with the WSL 2 backend enabled.
- Enough local disk space for PostgreSQL, attachments, and backups.
- A fixed LAN IP address or a stable local DNS name.
- Windows Firewall rule allowing inbound TCP on the configured application port (8080 by default) only from the trusted office network.

## Build the offline bundle (connected build machine)

1. Install Docker Desktop and Git on the build machine.
2. Clone this repository and open PowerShell in the repository root.
3. Run `./scripts/export-images-windows.ps1`.
4. Copy the entire generated `offline-bundle` folder to removable storage. It includes the three Docker images, application source/build contexts, Compose file, scripts, and documentation. It deliberately excludes `.env`, live database data, and uploaded business files.

The first image build downloads base images and Python/JavaScript dependencies. Run the export step while internet access is available. The latest verified bundle can also be downloaded from the `aht-rms-offline-bundle` Artifact in [GitHub Actions run 142](https://github.com/devopsoffical-coder/AHT-RMS/actions/runs/50560265845). Extract the artifact ZIP; its root must contain `.env.example`, `docker-compose.yml`, `aht-rms-images.tar`, and the `scripts` folder.

## Install on the offline Windows server

1. Install and start Docker Desktop with WSL 2 enabled.
2. Copy the `offline-bundle` folder to a local path on the server.
3. Open PowerShell in that folder.
4. Run `./scripts/import-images-windows.ps1` to load the saved images.
5. Copy `.env.example` to `.env`.
6. Set a unique `DJANGO_SECRET_KEY` (at least 50 random characters) and `POSTGRES_PASSWORD` (at least 20 characters). The local operator password must be at least 14 characters and must not be common or numeric-only. Never reuse the example placeholders.
7. Set `DJANGO_ALLOWED_HOSTS` to `localhost,127.0.0.1` plus the server's fixed LAN IP or DNS name. Do not use `*`.
8. Configure a fixed server IP/DNS and a Windows Firewall inbound rule for the application port, restricted to the trusted office subnet.
9. Run `./scripts/start-windows.ps1`.
10. Open `http://localhost:8080/api/health/` on the server, then `http://SERVER-IP:8080` from a second workstation.

The PostgreSQL service is not published to the host or LAN. Workstations connect only to the web application port.

## Running without internet

After image import and successful first start, normal operation and restart do not need internet access. Do not run `docker compose pull` while offline. Verify offline readiness by disconnecting the WAN connection and testing the full workflow.

## Daily operation

- Start: `./scripts/start-windows.ps1`
- Stop: `./scripts/stop-windows.ps1`
- Create operator: `./scripts/create-admin-windows.ps1` (first setup only)
- Backup: `./scripts/backup-windows.ps1`
- Restore (destructive; verifies matching timestamp, database name, SHA-256, media file count, and PostgreSQL archive before requiring explicit `RESTORE` confirmation): `./scripts/restore-windows.ps1 -DumpFile .\\backups\\aht-rms-YYYYMMDD-HHMMSS-fff.dump -MediaFolder .\\backups\\media-YYYYMMDD-HHMMSS-fff`

## Backup and restore caution

The backup script requires the application and database to be running. It temporarily stops frontend/backend traffic while taking the PostgreSQL custom-format dump and media copy, then attempts to restart the services that were running before backup. It writes a timestamped manifest containing the dump SHA-256 and media file count. Keep the dump, matching media folder, and manifest together, and keep a second copy on a separate physical disk. If the script reports a restart failure, inspect `docker compose ps` and logs before resuming work. The restore script first verifies the matching backup timestamp, database name, dump SHA-256, media file count, and PostgreSQL archive. After you type `RESTORE`, it creates a separate safety backup of the current installation, drops and recreates the configured application database, restores the dump in a single transaction, then clears/replaces `/app/media`. Keep that safety backup until the restored system has been checked. First rehearse restore on a disposable installation. Verify login, return history, customer/supplier balances, stock balances, and attachments before returning the system to service.
