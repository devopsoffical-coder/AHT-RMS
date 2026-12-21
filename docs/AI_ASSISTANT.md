# AHT RMS Hybrid AI Assistant

## Current implementation

- Arabic RTL floating chat panel is mounted only after a user has authenticated.
- The backend chat endpoint is session-authenticated and CSRF-protected.
- Provider mode is selected with `AI_PROVIDER_MODE`: `hybrid`, `cloud`, or `local`.
- Hybrid mode tries the configured cloud provider first, then the local provider when cloud is unavailable.
- Both providers use an OpenAI-compatible `/chat/completions` endpoint. No provider SDK or database migration is required.
- The assistant does not execute SQL, call business APIs, post documents, change balances, or access customer/company records in this first phase.
- Conversation content is held in the browser and request only; this implementation does not persist chat history in PostgreSQL.
- The cloud API key is read only by the backend from the private `.env` file.

## Environment configuration

Add these settings to the local `.env` file on the application server. Do not commit real API keys.

```dotenv
AI_PROVIDER_MODE=hybrid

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

Do not enter passwords, API keys, bank details, or unnecessary personal customer data into the assistant. In hybrid mode, messages typed into the chat may be sent to the configured cloud provider when it is available. Do not configure cloud access until the company's data-processing and privacy requirements have been approved.

The next development phase is a controlled read-only tool layer. It will expose only approved aggregate/report queries, enforce the same user/branch permissions as the application, and return bounded results to the model. Mutating actions will remain unavailable until a separate confirmation-and-audit workflow is implemented and tested.

## Planned phases

1. **Foundation (current):** authenticated Arabic chat UI, provider abstraction, cloud-to-local failover, bounded request validation, and provider tests.
2. **Read-only business context:** dashboard totals, return queues, stock summaries, party balances, and invoice/return lookups through fixed server-side functions; no model-generated SQL.
3. **Operational guidance:** guided navigation, explanations of validation errors, report summaries, and suggested next steps.
4. **Confirmed actions:** draft creation only at first; posting, approval, reversal, and financial/inventory effects require explicit confirmation, server-side permission checks, idempotency, and audit records.
5. **Administration and observability:** provider status, latency/error reporting, usage limits, and configurable privacy mode.

