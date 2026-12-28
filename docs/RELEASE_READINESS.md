# AHT RMS — Release Readiness

Last reviewed: 2026-12-29

This document separates repository/CI evidence from checks that still require a real Windows server, LAN clients, and representative business data.

## Implemented and covered by automated tests

- Transactional sales and purchase return workflows, including partial inspection, accepted/rejected quantities, consumption calculations, approvals, posting, and balance settlement.
- Historical snapshots and correction paths for posted returns and invoices, with compensating stock/ledger entries and audit history.
- Goods-and-cash invoice exchanges for sales and purchases, including reversal safeguards.
- Detailed reports for return inspection, consumption, settlement, supplier origin, and invoice exchanges, with permission checks and CSV formula-injection protection.
- PostgreSQL integrity controls, migration history, and authenticated Django APIs.
- Arabic RTL React frontend, Docker Compose deployment, and Windows scripts for start/stop, operator creation, image import/export, backup, and restore.
- Backup/restore locking, timestamp-matched manifests, database SHA-256 verification, media integrity verification, automatic pre-restore safety backup, and rollback after a failed restore.
- Offline bundle contains the application build contexts, Docker images, Compose configuration, scripts, and documentation; it excludes local .env secrets, database volumes, and uploaded business files.

## Latest CI evidence

Reviewed commit: `a60f78dbebfe78c0f39e8af0bc9d96e4c828b1d1` on `integration/complete-development-plan-20261227` (PR #42).

- [AHT RMS backend tests — run 954](https://github.com/devopsoffical-coder/AHT-RMS/actions/runs/52410326972): passed. PostgreSQL-backed Django tests, Arabic RTL frontend build, PowerShell validation, Compose validation, Docker image build, offline bundle generation, bundle-content verification, and artifact upload all completed successfully.
- [RMS validation — run 643](https://github.com/devopsoffical-coder/AHT-RMS/actions/runs/52410326953): passed, including Django tests with PostgreSQL and migration consistency.
- [Backup restore integration — run 90](https://github.com/devopsoffical-coder/AHT-RMS/actions/runs/52410327025): passed, including database/media restoration and automatic rollback after an injected restore failure.
- [Frontend theme validation — run 575](https://github.com/devopsoffical-coder/AHT-RMS/actions/runs/52410326954): still running at the last check; Chromium installation had not completed and the theme smoke test had not started. Do not treat this check as passed until GitHub reports a successful conclusion.
- Offline artifact `aht-rms-offline-bundle` was uploaded. Its ZIP was downloaded and its archive integrity test completed without errors. This verifies the artifact archive, not a physical Windows installation.

## Remaining release blockers

1. Complete the Playwright theme smoke test and resolve any failure.
2. Install the bundle on a clean supported Windows machine and verify first start, health endpoint, operator creation, and restart.
3. Verify access from a second workstation on the trusted LAN, with PostgreSQL remaining unpublished to the LAN.
4. Disconnect internet access and verify normal application operation and restart.
5. Rehearse backup and restore on the target Windows environment, including uploaded media.
6. Run complete sales and purchase workflows with representative business data; reconcile stock, balances, settlements, invoice corrections, and detailed report totals.
7. Verify and backfill trustworthy historical inventory costs where required before posting accepted returns against older sales invoices.

## Acceptance checklist

- [x] PostgreSQL-backed Django test suite passed in the latest CI run.
- [x] Migration consistency check passed.
- [x] Arabic RTL frontend build passed.
- [x] PowerShell syntax validation passed.
- [x] Docker Compose validation and offline image build passed.
- [x] Offline bundle generation, content verification, and artifact upload passed.
- [x] Backup, database/media restore, and automatic rollback integration test passed.
- [ ] Playwright theme smoke test passed.
- [ ] Clean Windows installation and first-run checks passed.
- [ ] Second-workstation LAN access passed.
- [ ] Offline restart passed.
- [ ] Backup/restore rehearsal on the target Windows environment passed.
- [ ] Representative business-data reconciliation and historical-cost backfill completed.

## Release decision

PR #42 is a Draft and has not been merged. The current CI evidence is strong, but it is not a production release: physical Windows/LAN verification and representative-data acceptance checks remain outstanding. Do not import live company data into an unverified installation.
