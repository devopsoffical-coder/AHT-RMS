-- HR foundation: employee master data and explicit overnight shift definition.
CREATE TABLE hr_departments (
 id bigserial PRIMARY KEY,
 code varchar(30) NOT NULL UNIQUE,
 name varchar(160) NOT NULL,
 is_active boolean NOT NULL DEFAULT true,
 created_at timestamptz NOT NULL DEFAULT now(),
 updated_at timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE hr_job_titles (
 id bigserial PRIMARY KEY,
 code varchar(30) NOT NULL UNIQUE,
 name varchar(160) NOT NULL,
 is_active boolean NOT NULL DEFAULT true,
 created_at timestamptz NOT NULL DEFAULT now(),
 updated_at timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE hr_employees (
 id bigserial PRIMARY KEY,
 employee_no varchar(30) NOT NULL UNIQUE,
 full_name varchar(200) NOT NULL CHECK (length(trim(full_name)) > 0),
 national_id varchar(30) UNIQUE,
 phone varchar(40),
 email varchar(254),
 address text,
 hire_date date NOT NULL,
 employment_status varchar(20) NOT NULL DEFAULT 'active'
   CHECK (employment_status IN ('active','on_leave','suspended','terminated')),
 department_id bigint REFERENCES hr_departments(id) ON DELETE RESTRICT,
 job_title_id bigint REFERENCES hr_job_titles(id) ON DELETE RESTRICT,
 branch_id bigint REFERENCES branches(id) ON DELETE RESTRICT,
 manager_id bigint REFERENCES hr_employees(id) ON DELETE RESTRICT,
 contract_type varchar(20) NOT NULL DEFAULT 'permanent'
   CHECK (contract_type IN ('permanent','temporary','daily','other')),
 contract_start date,
 contract_end date,
 basic_salary numeric(14,2) NOT NULL DEFAULT 0 CHECK (basic_salary >= 0),
 notes text,
 created_at timestamptz NOT NULL DEFAULT now(),
 updated_at timestamptz NOT NULL DEFAULT now(),
 CHECK (contract_end IS NULL OR contract_start IS NULL OR contract_end >= contract_start),
 CHECK (manager_id IS NULL OR manager_id <> id)
);
CREATE INDEX ix_hr_employees_name ON hr_employees (full_name);
CREATE INDEX ix_hr_employees_status ON hr_employees (employment_status);
CREATE TABLE hr_work_shifts (
 id bigserial PRIMARY KEY,
 code varchar(30) NOT NULL UNIQUE,
 name varchar(160) NOT NULL,
 start_time time NOT NULL,
 end_time time NOT NULL,
 -- Explicit flag: a shift can cross midnight and still belongs to its start-date work day.
 ends_next_day boolean NOT NULL DEFAULT false,
 grace_minutes integer NOT NULL DEFAULT 0 CHECK (grace_minutes BETWEEN 0 AND 360),
 is_active boolean NOT NULL DEFAULT true,
 created_at timestamptz NOT NULL DEFAULT now(),
 updated_at timestamptz NOT NULL DEFAULT now(),
 CHECK ((ends_next_day AND end_time <= start_time) OR (NOT ends_next_day AND end_time > start_time))
);

-- work_date is the business/workday date (the date on which the shift starts).
-- check_out_at is an absolute timestamp and may fall on the following calendar date.
CREATE TABLE hr_attendance_records (
 id bigserial PRIMARY KEY,
 employee_id bigint NOT NULL REFERENCES hr_employees(id) ON DELETE RESTRICT,
 shift_id bigint NOT NULL REFERENCES hr_work_shifts(id) ON DELETE RESTRICT,
 work_date date NOT NULL,
 check_in_at timestamptz,
 check_out_at timestamptz,
 attendance_status varchar(20) NOT NULL DEFAULT 'present'
   CHECK (attendance_status IN ('present','absent','leave','holiday','incomplete')),
 source varchar(20) NOT NULL DEFAULT 'manual'
   CHECK (source IN ('manual','import','device')),
 notes text,
 -- Keep reviewer identity as an application-managed reference. A hard FK to auth_user
 -- prevents Django's test database flush from truncating auth_user between test cases.
 reviewed_by_id bigint,
 reviewed_at timestamptz,
 created_at timestamptz NOT NULL DEFAULT now(),
 updated_at timestamptz NOT NULL DEFAULT now(),
 UNIQUE(employee_id, shift_id, work_date),
 CHECK (check_in_at IS NULL OR check_out_at IS NULL OR check_out_at > check_in_at),
 CHECK ((attendance_status = 'present' AND (check_in_at IS NOT NULL OR check_out_at IS NOT NULL))
     OR attendance_status <> 'present')
);
CREATE INDEX ix_hr_attendance_work_date ON hr_attendance_records(work_date);
CREATE INDEX ix_hr_attendance_employee_date ON hr_attendance_records(employee_id, work_date);
