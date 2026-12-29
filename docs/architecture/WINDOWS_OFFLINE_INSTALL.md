# Windows Offline Installation

## Server requirements

- A supported 64-bit Windows machine.
- Docker Desktop with the WSL 2 backend enabled.
- Enough local disk space for PostgreSQL, attachments, and backups.
- A fixed LAN IP address or a stable local DNS name.
- Windows Firewall rule allowing inbound TCP on the configured application port only from the trusted office network. The supplied `.env.example` sets `APP_PORT=8081`; if `APP_PORT` is omitted, the Compose fallback is `8080`.

## Build the offline bundle (connected build machine)

1. Install Docker Desktop and Git on the build machine.
2. Clone this repository and open PowerShell in the repository root.
3. Run `./scripts/export-images-windows.ps1`.
4. Copy the entire generated `offline-bundle` folder to removable storage. It includes the three Docker images, application source/build contexts, Compose file, scripts, and documentation. It deliberately excludes `.env`, live database data, and uploaded business files.

The first image build downloads base images and Python/JavaScript dependencies. Run the export step while internet access is available. The latest post-merge CI bundle was generated from `main` commit `a6ddc2ac0c5a5a479b10652d21b72711a191f242` in [GitHub Actions run 52414665138](https://github.com/devopsoffical-coder/AHT-RMS/actions/runs/52414665138). Its artifact is named `aht-rms-offline-bundle` (artifact ID `18100452226`) and expires on 2027-01-12. The GitHub artifact SHA-256 digest is `976005a23336ff22ff5f9ed6b17060b0ca710043c4d151087f00defc6341cc16`. Verify the downloaded archive against this digest before extracting it. Verify the downloaded archive against this digest before extracting it. Extract the artifact ZIP; its root must contain `.env.example`, `docker-compose.yml`, `aht-rms-images.tar`, and the `scripts` folder. This CI artifact is a time-limited build output, not a permanent release download.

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
10. Open `http://localhost:8081/api/health/` on the server, then `http://SERVER-IP:8081` from a second workstation when using the supplied `.env.example`. If you changed `APP_PORT`, use that port in both URLs and the firewall rule.

The PostgreSQL service is not published to the host or LAN. Workstations connect only to the web application port.

## Running without internet

After image import and successful first start, normal operation and restart do not need internet access. Do not run `docker compose pull` while offline. Verify offline readiness by disconnecting the WAN connection and testing the full workflow.

## Daily operation

- Start: `./scripts/start-windows.ps1`
- Stop: `./scripts/stop-windows.ps1`
- Create operator: `./scripts/create-admin-windows.ps1` (first setup only)
- Backup: `./scripts/backup-windows.ps1`
- Restore (destructive; verifies matching timestamp, database name, SHA-256, media file count, and PostgreSQL archive before requiring explicit `RESTORE` confirmation): `./scripts/restore-windows.ps1 -DumpFile 'E:\المرتجعات\AHT-RMS-BACKUP\aht-rms-YYYYMMDD-HHMMSS-fff.dump' -MediaFolder 'E:\المرتجعات\AHT-RMS-BACKUP\media-YYYYMMDD-HHMMSS-fff' -Confirmation RESTORE`

## Backup and restore caution

The backup script requires the application and database to be running. By default, it writes backups outside the project to `E:\المرتجعات\AHT-RMS-BACKUP`; set `AHT_RMS_BACKUP_ROOT` only when intentionally choosing a different backup root. It temporarily stops frontend/backend traffic while taking the PostgreSQL custom-format dump and media copy, then attempts to restart the services that were running before backup. It writes a timestamped manifest containing the dump SHA-256 and media file count. Keep the dump, matching media folder, and manifest together, and keep a second copy on a separate physical disk. If the script reports a restart failure, inspect `docker compose ps` and logs before resuming work. The restore script first verifies the matching backup timestamp, database name, dump SHA-256, media file count, and PostgreSQL archive. After you type `RESTORE`, it creates a separate safety backup of the current installation, drops and recreates the configured application database, restores the dump in a single transaction, then clears/replaces `/app/media`. Keep that safety backup until the restored system has been checked. First rehearse restore on a disposable installation. Verify login, return history, customer/supplier balances, stock balances, and attachments before returning the system to service.
