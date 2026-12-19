# AHT RMS — AHT Returns Management System

A standalone web application for managing sales returns, purchase returns, inspections, item-level consumption policies, customer credit balances, refunds, and related inventory movements.

## Product decisions

- Independent product; not part of AHT ERP or AHT POS.
- Web application backed by PostgreSQL.
- Single administrator/operator; no multi-user roles or permission-management module.
- Arabic-first interface, with extensibility for English.
- Sales and purchase returns.
- Partial acceptance and rejection, including partial quantities within a return line.
- Item-specific consumption policy with 12 monthly tiers.
- Each tier supports either a percentage or a fixed amount per accepted unit.
- After month 12, consumption is entered manually with a reason.
- Customer credit can be applied partially to future purchases or refunded in cash.
- Return calculations are snapshotted so later policy edits do not alter historical returns.
- Financial rounding: 2 decimal places.

## Repository status

The repository has been initialized. The first database schema draft is being prepared for review and PostgreSQL execution testing. Do not treat the schema as production-ready until it has been executed against PostgreSQL and its constraints, transactions, and acceptance tests have been verified.

## Planned structure

```
AHT-RMS/
├── database/
│   ├── migrations/
│   ├── schema/
│   └── seeds/
├── docs/
│   ├── requirements/
│   ├── architecture/
│   └── decisions/
├── backend/
├── frontend/
└── tests/
```

## Development principles

- Preserve the agreed standalone scope.
- Keep business rules enforced on the server and in database transactions.
- Prevent duplicate posting of return, stock, credit, and refund operations.
- Keep an auditable history of changes and posting actions.
- Never modify historical return snapshots when item policies change.
- Do not claim a feature or test is complete without verification.
