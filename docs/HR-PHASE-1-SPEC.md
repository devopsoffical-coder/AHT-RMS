# AHT RMS — Phase 1: Human Resources

Status: implementation scope and acceptance criteria. This document does not represent completed software functionality.

## Delivery boundary
Implement on `feature/hr-foundation`, based on `main` at `70de9311b21a44f5f1104f136a4b7aa3354393a4`. Do not merge to main, deploy, or instruct local installation until Ali explicitly requests the update. Keep the existing RMS modules and database records intact.

## Modules

### 1. Employee registry
- Employee number (unique, generated), full name, national/contact details, address, emergency contact.
- Hire date, employment status (active, leave, suspended, terminated), department, job title, branch, manager, work location.
- Contract type and dates, probation end, salary basis, bank/payment details, and attached-document metadata.
- Effective-dated employment changes; termination must preserve history and must not delete payroll/attendance records.
- Search, filters, employee profile, activation/deactivation, and permission-controlled edits.

### 2. Attendance and leave
- Configurable shifts and weekly schedules, grace period, late arrival, early departure, overtime rules.
- Daily attendance with source (manual/import/device), check-in/out timestamps, reviewed/approved state, notes, and audit trail.
- Missing punch, absence, lateness, early departure, overtime and holiday handling.
- Leave types, balances, requests, approval/rejection, date overlap checks, and approved leave reflected in attendance.
- Device/fingerprint integration is a later connector; initial implementation must support manual entry and structured import without pretending a device is connected.

### 3. Payroll
- Configurable pay components: fixed salary, allowances, incentives, overtime, deductions and statutory/other deductions.
- Monthly payroll periods, employee eligibility snapshot, attendance/leave inputs, calculation preview, validation, approval, posting and payment status.
- Store calculation snapshots so later changes to employee settings do not rewrite closed payroll.
- Prevent duplicate payroll runs and edits to posted payroll; corrections must be auditable.
- Show gross, deductions, net pay and itemized payslip.

### 4. Advances
- Request, approval, disbursement, installment schedule, payroll deductions, outstanding balance and settlement.
- Validate that installments do not exceed remaining balance; prevent duplicate deduction or disbursement.
- Full history and reversal/correction trail.

### 5. Penalties and disciplinary actions
- Record incident date, category, reason, evidence/document metadata, amount or non-financial action, decision, approver and employee acknowledgement.
- Draft / pending approval / approved / rejected / applied / reversed lifecycle.
- Approved financial penalties become payroll deductions only once, with source references and audit trail.
- Do not allow arbitrary direct edits to posted payroll.

## Shared controls and data integrity
- Arabic RTL UI consistent with AHT RMS; EGP currency and Egypt/Cairo timezone conventions.
- Role permissions for HR viewing, employee editing, attendance review, payroll preparation/approval/payment, advances and penalties. Separate preparation and approval privileges where possible.
- Audit actor, timestamp, action, before/after values, source reference and reason for sensitive changes.
- Database constraints and transactional service layer; idempotency for posting/payment operations.
- No hard deletion of employees or posted financial records.
- Employee/attendance/payroll data must be isolated from customer/supplier ledgers until the accounting module is designed. Define stable posting references so the later accounting module can integrate without double posting.

## Delivery sequence
1. Employee registry and department/job/shift master data.
2. Attendance, schedules, leave and review workflow.
3. Payroll components, periods, calculation, approval and payslips.
4. Advances and installment deductions.
5. Penalties and payroll linkage.
6. End-to-end tests, permission tests, migration/backup-restore checks and UI review.

## Acceptance gates
- Each module has backend API tests, database constraint tests and frontend build/type checks.
- Verify date boundaries, overlapping periods, rounding, negative/over-limit values, duplicate requests, permission denial, audit history, reversal and posted-record immutability.
- Run the complete existing RMS test suite after each integration milestone.
- Report what is actually tested; do not describe browser/device or production checks as passed unless executed.
- Keep all work on this feature branch until the user explicitly authorizes an update.
