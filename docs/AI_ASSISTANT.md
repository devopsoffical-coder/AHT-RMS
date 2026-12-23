# AHT RMS Hybrid AI Assistant

## Current implementation

- Arabic RTL floating chat panel is mounted only after a user has authenticated.
- The assistant greets the authenticated user by the name stored on the account; it does not trust a name typed into chat.
- The backend chat endpoint is session-authenticated and CSRF-protected.
- Provider mode is selected with `AI_PROVIDER_MODE`: `hybrid`, `cloud`, or `local`.
- Hybrid mode tries the configured cloud provider first, then the local provider when cloud is unavailable, for general help.
- The assistant has a fixed, server-side read-only tool allow-list for dashboard indicators, returns, invoices, and stock. It does not accept model-generated SQL or arbitrary tool names.
- Each business-data tool has a separate Django permission: `core.view_ai_dashboard`, `core.view_ai_returns`, `core.view_ai_invoices`, and `core.view_ai_stock`. Superusers can use all tools; other users need the matching permission assigned directly or through a group.
- Tool results are bounded (latest 10 returns/invoices, or 20 nonzero stock rows) and are queried on the server. The model cannot write to the database or call operational endpoints.
- Business records are sent to the local model by default. Set `AI_ALLOW_BUSINESS_DATA_TO_CLOUD=1` only after the company explicitly approves sending business context to its cloud provider.
- Conversation content is held in the browser and request only; chat history is not persisted in PostgreSQL.
- The cloud API key is read only by the backend from the private `.env` file.

## Environment configuration

Add these settings to the local `.env` file on the application server. Do not commit real API keys.

```dotenv
AI_PROVIDER_MODE=hybrid
AI_ALLOW_BUSINESS_DATA_TO_CLOUD=0

# Optional cloud provider; leave empty to use local only.
AI_CLOUD_BASE_URL=
AI_CLOUD_API_KEY=
AI_CLOUD_MODEL=

# Local Ollama running on the Windows host.
AI_LOCAL_BASE_URL=http://host.docker.internal:11434/v1
AI_LOCAL_API_KEY=ollama
AI_LOCAL_MODEL=qwen2.5:7b
```

The local model name must match a model installed in Ollama. For example, after installing Ollama on the Windows host, download a model suitable for the server's RAM/CPU/GPU, then use the exact installed model tag in `AI_LOCAL_MODEL`.

## Privacy and safety boundary

Do not enter passwords, API keys, bank details, or unnecessary personal customer data into the assistant. General chat messages may be sent to the configured cloud provider in hybrid mode when it is available. If an approved read-only tool returns business records, those records remain on the local model unless `AI_ALLOW_BUSINESS_DATA_TO_CLOUD=1` is explicitly enabled.

The read-only tool layer enforces Django permissions on the server. Hiding a button or asking the model not to show data is not an authorization control. The model receives only bounded results returned by the fixed tools. It cannot create or modify records, post documents, change balances, or reverse transactions.

The next development phases are operational guidance and, later, confirmed actions. Any write action must be a separate server endpoint with permission checks, explicit user confirmation, idempotency, and audit logging. User/role administration will provide the UI for assigning the AI read permissions; until then, non-superusers have no AI business-data access unless an administrator assigns the corresponding Django permission.

## Planned phases

1. **Foundation:** authenticated Arabic chat UI, personalized greeting, provider abstraction, cloud-to-local failover, and bounded request validation.
2. **Read-only business context (implemented in this branch):** dashboard indicators, return queues/lookups, invoice lookups, and stock balances through fixed server-side functions; granular permission checks; business-data local-only default.
3. **Operational guidance:** guided navigation, explanations of validation errors, report summaries, and suggested next steps.
4. **Confirmed actions:** draft creation only at first; posting, approval, reversal, and financial/inventory effects require explicit confirmation, server-side permission checks, idempotency, and audit records.
5. **Administration and observability:** user/role management for assigning permissions, provider status, latency/error reporting, usage limits, and configurable privacy mode.
