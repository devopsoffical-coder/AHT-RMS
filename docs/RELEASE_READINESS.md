# AHT RMS — Release Readiness

Last reviewed: 2026-12-29

This document separates evidence verified on the merged source and generated bundle from checks that still require a real Windows server, LAN clients, and representative business data.

## Merged source

- Pull request [#42](https://github.com/devopsoffical-coder/AHT-RMS/pull/42) (application changes) and [#43](https://github.com/devopsoffical-coder/AHT-RMS/pull/43) (readiness documentation) are merged into `main`.
- Current `main` commit: `d2af5d786a2cdcfccda1739bc7a8e5282b8c96ad`.
- The latest offline bundle reviewed here was generated from that exact `main` commit.

## Implemented and covered by automated tests

- Transactional sales and purchase return workflows, including partial inspection, accepted/rejected quantities, consumption calculations, approvals, posting, and balance settlement.
- Historical snapshots and correction paths for posted returns and invoices, with compensating stock/ledger entries and audit history.
- Goods-and-cash invoice exchanges for sales and purchases, including reversal safeguards.
- Detailed reports for return inspection, consumption, settlement, supplier origin, and invoice exchanges, with permission checks and CSV formula-injection protection.
- PostgreSQL integrity controls, migration history, and authenticated Django APIs.
- Arabic RTL React frontend, Docker Compose deployment, and Windows scripts for start/stop, operator creation, image import/export, backup, and restore.
- Backup/restore locking, timestamp-matched manifests, database SHA-256 verification, media integrity verification, automatic pre-restore safety backup, and rollback after a failed restore.
- Offline bundle contains the application build contexts, Docker images, Compose configuration, scripts, and documentation; it excludes local .env secrets, database volumes, and uploaded business files.

## CI evidence on the merged commit

- Workflow: [AHT RMS backend tests — run 52415490961](https://github.com/devopsoffical-coder/AHT-RMS/actions/runs/52415490961).
- Commit: `a6ddc2ac0c5a5a479b10652d21b72711a191f242`.
- Result: **completed / success**.
- The PostgreSQL-backed Django test step, Arabic RTL frontend build, Windows PowerShell script validation, Compose validation, offline Docker image build, bundle generation, bundle-content verification, and artifact upload all completed successfully.
- Artifact: `aht-rms-offline-bundle`, ID `18100057081`, approximately 273 MiB.
- SHA-256: `d1a2e3131624993aa3a7912130af0e1a2fb957c97d54166fb2f3f581a5326d72`.
- GitHub reports the artifact SHA-256 digest shown above; the workflow's bundle-content verification and artifact upload steps both passed.

These checks establish source/CI and archive integrity. They do not establish that the bundle has been installed or operated successfully on a physical Windows server.

## Remaining release blockers

1. Install the bundle on a clean supported Windows machine and verify first start, health endpoint, operator creation, and restart.
2. Verify access from a second workstation on the trusted LAN, with PostgreSQL remaining unpublished to the LAN.
3. Disconnect internet access and verify normal application operation and restart.
4. Rehearse backup and restore on the target Windows environment, including uploaded media.
5. Run complete sales and purchase workflows with representative business data; reconcile stock, balances, settlements, invoice corrections, and detailed report totals.
6. Verify and backfill trustworthy historical inventory costs where required before posting accepted returns against older sales invoices.

## Acceptance checklist

- [x] PR #42 merged into main.
- [x] PostgreSQL-backed Django tests passed on the merge commit.
- [x] Arabic RTL frontend build passed on the merge commit.
- [x] PowerShell script validation passed on the merge commit.
- [x] Docker Compose validation and offline image build passed on the merge commit.
- [x] Offline bundle generation, content verification, upload, bundle-content verification and SHA-256 digest recorded.
- [ ] Clean Windows installation and first-run checks passed.
- [ ] Second-workstation LAN access passed.
- [ ] Offline restart passed.
- [ ] Backup/restore rehearsal on the target Windows environment passed.
- [ ] Representative business-data reconciliation and historical-cost backfill completed.

## Release decision

The source changes are merged and the post-merge CI build and offline archive are verified. **The application is not yet approved for production installation** because physical Windows/LAN checks, a target-environment backup/restore rehearsal, and representative-data reconciliation remain outstanding. Do not import live company data into an unverified installation.
