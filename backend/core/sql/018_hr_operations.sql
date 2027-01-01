-- HR operations: payroll periods, advances, penalties, leave requests and immutable audit trail.
CREATE TABLE hr_payroll_periods (
 id bigserial PRIMARY KEY,
 period_code varchar(20) NOT NULL UNIQUE,
 period_start date NOT NULL,
 period_end date NOT NULL,
 status varchar(16) NOT NULL DEFAULT 'draft' CHECK (status IN ('draft','approved','posted','cancelled')),
 notes text,
 created_by_id bigint,
 approved_by_id bigint,
 approved_at timestamptz,
 posted_by_id bigint,
 posted_at timestamptz,
 created_at timestamptz NOT NULL DEFAULT now(),
 updated_at timestamptz NOT NULL DEFAULT now(),
 CHECK (period_end >= period_start),
 CHECK ((status NOT IN ('approved','posted') OR approved_at IS NOT NULL)),
 CHECK ((status <> 'posted' OR posted_at IS NOT NULL))
);
CREATE TABLE hr_payroll_entries (
 id bigserial PRIMARY KEY,
 period_id bigint NOT NULL REFERENCES hr_payroll_periods(id) ON DELETE RESTRICT,
 employee_id bigint NOT NULL REFERENCES hr_employees(id) ON DELETE RESTRICT,
 base_salary numeric(14,2) NOT NULL CHECK (base_salary >= 0),
 allowances numeric(14,2) NOT NULL DEFAULT 0 CHECK (allowances >= 0),
 bonuses numeric(14,2) NOT NULL DEFAULT 0 CHECK (bonuses >= 0),
 attendance_deduction numeric(14,2) NOT NULL DEFAULT 0 CHECK (attendance_deduction >= 0),
 advance_deduction numeric(14,2) NOT NULL DEFAULT 0 CHECK (advance_deduction >= 0),
 penalty_deduction numeric(14,2) NOT NULL DEFAULT 0 CHECK (penalty_deduction >= 0),
 other_deductions numeric(14,2) NOT NULL DEFAULT 0 CHECK (other_deductions >= 0),
 net_salary numeric(14,2) NOT NULL CHECK (net_salary >= 0),
 payment_status varchar(16) NOT NULL DEFAULT 'unpaid' CHECK (payment_status IN ('unpaid','paid','partially_paid','cancelled')),
 paid_amount numeric(14,2) NOT NULL DEFAULT 0 CHECK (paid_amount >= 0 AND paid_amount <= net_salary),
 notes text,
 created_at timestamptz NOT NULL DEFAULT now(),
 updated_at timestamptz NOT NULL DEFAULT now(),
 UNIQUE(period_id, employee_id)
);
CREATE TABLE hr_advances (
 id bigserial PRIMARY KEY,
 employee_id bigint NOT NULL REFERENCES hr_employees(id) ON DELETE RESTRICT,
 request_date date NOT NULL,
 amount numeric(14,2) NOT NULL CHECK (amount > 0),
 reason text NOT NULL CHECK (length(trim(reason)) > 0),
 installments smallint NOT NULL DEFAULT 1 CHECK (installments BETWEEN 1 AND 36),
 status varchar(16) NOT NULL DEFAULT 'requested' CHECK (status IN ('requested','approved','paid','rejected','closed')),
 approved_by_id bigint,
 approved_at timestamptz,
 paid_by_id bigint,
 paid_at timestamptz,
 repaid_amount numeric(14,2) NOT NULL DEFAULT 0 CHECK (repaid_amount >= 0 AND repaid_amount <= amount),
 notes text,
 created_at timestamptz NOT NULL DEFAULT now(),
 updated_at timestamptz NOT NULL DEFAULT now(),
 CHECK ((status NOT IN ('approved','paid','closed') OR approved_at IS NOT NULL)),
 CHECK ((status <> 'paid' OR paid_at IS NOT NULL))
);
CREATE INDEX ix_hr_advances_employee_status ON hr_advances(employee_id, status);
CREATE TABLE hr_penalties (
 id bigserial PRIMARY KEY,
 employee_id bigint NOT NULL REFERENCES hr_employees(id) ON DELETE RESTRICT,
 penalty_date date NOT NULL,
 penalty_type varchar(20) NOT NULL CHECK (penalty_type IN ('warning','deduction','suspension','other')),
 reason text NOT NULL CHECK (length(trim(reason)) > 0),
 amount numeric(14,2) NOT NULL DEFAULT 0 CHECK (amount >= 0),
 status varchar(16) NOT NULL DEFAULT 'pending' CHECK (status IN ('pending','approved','rejected','applied','cancelled')),
 approved_by_id bigint,
 approved_at timestamptz,
 applied_period_id bigint REFERENCES hr_payroll_periods(id) ON DELETE RESTRICT,
 notes text,
 created_at timestamptz NOT NULL DEFAULT now(),
 updated_at timestamptz NOT NULL DEFAULT now(),
 CHECK ((status NOT IN ('approved','applied') OR approved_at IS NOT NULL))
);
CREATE INDEX ix_hr_penalties_employee_date ON hr_penalties(employee_id, penalty_date);
CREATE TABLE hr_leave_requests (
 id bigserial PRIMARY KEY,
 employee_id bigint NOT NULL REFERENCES hr_employees(id) ON DELETE RESTRICT,
 leave_type varchar(20) NOT NULL CHECK (leave_type IN ('annual','sick','unpaid','emergency','other')),
 start_date date NOT NULL,
 end_date date NOT NULL,
 paid boolean NOT NULL DEFAULT true,
 reason text,
 status varchar(16) NOT NULL DEFAULT 'requested' CHECK (status IN ('requested','approved','rejected','cancelled')),
 approved_by_id bigint,
 approved_at timestamptz,
 notes text,
 created_at timestamptz NOT NULL DEFAULT now(),
 updated_at timestamptz NOT NULL DEFAULT now(),
 CHECK (end_date >= start_date),
 CHECK ((status <> 'approved' OR approved_at IS NOT NULL))
);
CREATE INDEX ix_hr_leave_employee_dates ON hr_leave_requests(employee_id, start_date, end_date);
CREATE TABLE hr_audit_events (
 id bigserial PRIMARY KEY,
 actor_user_id bigint,
 entity_type varchar(40) NOT NULL,
 entity_id bigint NOT NULL,
 action varchar(40) NOT NULL,
 before_data jsonb,
 after_data jsonb,
 reason text,
 created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX ix_hr_audit_entity ON hr_audit_events(entity_type, entity_id, created_at DESC);
CREATE INDEX ix_hr_audit_created_at ON hr_audit_events(created_at DESC);

-- Audit history is append-only; corrections must be recorded as new events.
CREATE OR REPLACE FUNCTION prevent_hr_audit_mutation() RETURNS trigger AS $$
BEGIN
 RAISE EXCEPTION 'HR audit events are immutable';
END;
$$ LANGUAGE plpgsql;
CREATE TRIGGER trg_hr_audit_immutable
 BEFORE UPDATE OR DELETE ON hr_audit_events
 FOR EACH ROW EXECUTE FUNCTION prevent_hr_audit_mutation();
