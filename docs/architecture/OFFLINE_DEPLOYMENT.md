# AHT RMS — Offline Deployment Architecture

## Decision

AHT RMS will be delivered as a self-hosted, LAN-accessible web application. The application server and PostgreSQL database run on one Windows office server (or a dedicated Linux server). Workstations access the application through a browser over the local network.

Internet access is not required for normal operation after installation. Internet is only needed when initially obtaining installers/container images, installing updates, or using optional external integrations.

## Runtime architecture

```
Office PCs / laptops
        |
        | HTTP over office LAN
        v
Local application server
  - Reverse proxy / web server
  - AHT RMS frontend
  - AHT RMS backend API
  - PostgreSQL database
  - Local file/attachment storage
```

## Proposed technology

- Frontend: React + TypeScript, Arabic RTL first.
- Backend: Python + Django REST Framework.
- Database: PostgreSQL.
- Packaging: Docker Compose for reproducible local deployment; provide a Windows setup/start/stop/backup guide.
- Reverse proxy: Nginx (or an equivalent local web server).
- Files: attachments stored on the local server, not a cloud bucket.

These are implementation choices for the offline edition and must be reflected consistently in the application code and deployment files.

## Offline requirements

1. No runtime dependency on Vercel, Supabase, cloud APIs, CDN-hosted scripts, remote fonts, or remote authentication.
2. Bundle frontend assets, fonts, and icons locally.
3. Keep all business operations and calculations on the local backend.
4. Persist data in the local PostgreSQL instance.
5. Store uploaded return documents and attachments on local disk with database metadata.
6. The application must remain usable when the WAN/Internet cable is disconnected.
7. LAN access must be configurable through a stable local hostname or server IP.
8. Restrict database access to the server; workstations connect only to the application.
9. Configure automatic service restart and documented health checks.
10. Backups must include PostgreSQL data and uploaded files, with a tested restore procedure.

## Installation and operation

The deliverable must include:
- A one-time installation guide for Windows.
- A configuration file for local server address, ports, and database credentials (secrets excluded from Git).
- Start and stop scripts.
- Database initialization/migration commands.
- Backup and restore scripts.
- A LAN access guide and Windows Firewall instructions.
- An update procedure that does not erase business data.

## Acceptance tests for offline readiness

- Start the complete system on a clean supported machine using the documented steps.
- Open the application from a second PC on the same LAN.
- Disconnect Internet access and verify the authenticated single-operator workflow, return intake, partial acceptance/rejection, consumption calculation, customer credit, partial credit use/refund, and stock operations.
- Restart the server and verify all records and attachments remain available.
- Back up, restore to a clean environment, and verify records and attachments.
- Verify no required browser asset or API request points to a public Internet host.

## Important distinction

GitHub is the source-code repository only. It is not required by the running system. Vercel and Supabase are not runtime dependencies for the offline edition.
