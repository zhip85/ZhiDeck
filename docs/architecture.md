# ZhiDeck architecture and engineering conventions

These conventions apply to contributions from engineers and coding agents. Use the [technical plan](./technical-plan.md) and [task board](./tasks/README.md) for scope and priorities, and the [development status](./development-status.md) for implementation and verification records. Code that violates these conventions is defective.

## 1. System overview

```mermaid
flowchart LR
  subgraph Users["Clients"]
    CON["Tenant and platform consoles<br/>React + Vite"]
    EXT["Public API and website channels<br/>End users"]
  end
  subgraph ZD["ZhiDeck"]
    API["Control plane API<br/>FastAPI modular monolith"]
    WK["Worker<br/>Job queue and LangGraph runtime"]
    PG[("PostgreSQL<br/>System of record and job table")]
    VK[("Valkey<br/>Cache, rate limits, and run event pub/sub")]
  end
  subgraph ENG["External engines via HTTP APIs"]
    LL["LiteLLM Proxy<br/>Model gateway"]
    DF["Dify<br/>Knowledge engine"]
    LF["Langfuse<br/>Tracing"]
  end
  CON --> API
  EXT --> API
  API --> PG
  API --> VK
  API -- Enqueue --> PG
  WK -- Claim jobs --> PG
  WK --> VK
  WK -- "Model calls with tenant virtual keys" --> LL
  WK -- Retrieve --> DF
  WK -- Trace --> LF
  API -- "Sync model catalog, teams, and keys" --> LL
  API -- "Sync datasets and documents" --> DF
  DF -. "Embeddings via gateway for self-hosted knowledge engine" .-> LL
```

1. ZhiDeck implements the control plane and LangGraph runtime. Use LiteLLM for model access, Dify for parsing and retrieval, and Langfuse for tracing. Access engines through their HTTP APIs and leave their internal storage under their control.
2. PostgreSQL is the system of record. Engine objects such as LiteLLM deployments, teams and keys, knowledge datasets and documents, and Langfuse traces are projections of ZhiDeck data.
3. ZhiDeck enforces tenant isolation. Integrations use platform service credentials and receive only the object IDs that belong to the current tenant and environment.
4. The worker handles long-running work such as model calls, document synchronization, usage aggregation, webhooks, and scheduled transitions.
5. Live runs execute immutable published versions. Drafts and debugging are isolated from live traffic.

## 2. Code layout

```text
backend/
  src/zhideck/
    api/                  # One HTTP route module per domain, mounted at /api/v1 in __init__.py
      common.py           # Shared helpers for tenant locks, current user responses, and sessions
    models/__init__.py    # Existing ORM models and registration imports
    models/<domain>.py    # New ORM models, registered at the end of models/__init__.py
    schemas/__init__.py   # Existing Pydantic models
    schemas/<domain>.py   # Domain request and response models
    integrations/         # LiteLLM, knowledge engine interface, Dify, optional RAGFlow, and Langfuse
    runtime/              # LangGraph DSL, compiler, and node implementations
    worker/               # Job queue and worker entry point (T-002)
    <domain service>.py   # Domain services such as tenant_lifecycle.py and gateway_sync.py
    rbac.py auth.py tenant_access.py config.py db.py
  migrations/versions/    # Alembic, NNNN_short_name.py, revision IDs of at most 32 characters
  tests/                  # unittest, with TEST_DATABASE_URL gating PostgreSQL-only tests
frontend/src/
  App.tsx                 # Tenant console shell and routes
  api.ts                  # apiRequest handles session cookies, CSRF, and X-Tenant-ID
  types.ts constants.ts   # Existing shared types and constants
  pages/<domain>/         # Domain pages, components, and private types.ts
  components/             # Components shared across domains
  i18n/                   # Chinese and English dictionaries (T-003)
config/litellm/           # LiteLLM configuration. ZhiDeck registers models through the API.
scripts/                  # test-postgres.sh, check_gateway_e2e.py, and related commands
```

Put domain code in its own files. Keep changes to shared files such as `models/__init__.py`, `api/__init__.py`, `App.tsx`, and `rbac.py` to the registration needed for the feature.

## 3. Backend conventions

### 3.1 Data and migrations

- Use UUID primary keys, `DateTime(timezone=True)` for timestamps, and `utc_now` for defaults.
- Every tenant-owned table has an indexed `tenant_id` foreign key to `tenants`. Organization-owned resources also carry `organization_id` and use a composite `(organization_id, tenant_id)` foreign key to block cross-tenant references. See `TenantRole`.
- Editable resources have an integer `row_version`. Require it on updates. A mismatch returns 409 and identifies who updated the object so the caller can refresh and retry (RUL-005).
- Use `deleted_at` for resources that support the recycle bin. Audit and ticket records are retained.
- Name migrations `NNNN_short_name.py`. Keep revision IDs at 32 characters or fewer and implement a downgrade for every migration. Run `./scripts/test-postgres.sh` before submitting. It upgrades, runs `alembic check`, downgrades, and upgrades again.
- Apply schema changes in new migrations and keep released migrations intact.

### 3.2 API

- Use the `/api/v1` prefix and put platform endpoints under `/api/v1/platform/*`. Tenant endpoints select a tenant through `X-Tenant-ID`.
- Require `require_csrf` for writes. Use `require_tenant_permission("module:action")` for tenant endpoints, `require_tenant_roles("tenant_admin")` for tenant-admin-only operations, and `Depends(require_platform_admin)` from `api/conventions.py` for platform endpoints.
- Add new modules and actions to `rbac.PERMISSION_CATALOG` and configure the five built-in roles according to PRD section 6.1. Test that a role lacking the permission gets 403.
- For reads and writes of individual resources, call `ensure_resource_in_scope(membership, resource, db)`. Resources outside the tenant or organization scope return **404** to avoid disclosing their existence. Apply `scope_filter(statement, Model, membership, db)` to lists. Enforce authorization on the server for every endpoint.
- Reuse the conventions in `zhideck.api.conventions`.

| Convention | Usage |
|---|---|
| Errors | `raise ApiError(409, "assistant.name_taken", "Name already exists")` returns `{"detail": "...", "code": "assistant.name_taken"}`. Legacy `HTTPException` responses receive `code: "error"`. Validation failures return 422 with `{"detail": "field and reason", "code": "validation.invalid", "errors": [...]}`. |
| Pagination | Use `pagination: Pagination = Depends(get_pagination)`, `items, total = paginate(db, statement.order_by(...), pagination)`, and `Page[XResponse]`. The response has `items`, `total`, `limit`, and `offset`. Use a stable sort. The default query is `?limit=20&offset=0` and the maximum limit is 100. |
| Optimistic locking | Use `VersionedMixin` for `row_version` and `updated_by`. Call `check_row_version(obj, payload.row_version, db)` before writing. A mismatch returns 409 `conflict.stale`. Increment `row_version` and record the editor's name in `updated_by` on success. |
| Common columns | Use `TenantOwnedMixin` for the indexed tenant ID, plus `TimestampMixin` and `SoftDeleteMixin` as appropriate. |
| Names | Normalize with `normalize_name(payload.name, 80)` and enforce case-insensitive uniqueness within the tenant with `ensure_unique_name(db, Model, tenant_id, name, exclude_id)` (PRD 5.7). |
| Outbound URLs | Validate user-configured URLs in the schema with `validate_public_https_url` (NFR-009). Require HTTPS and a hostname containing a dot. Reject private, loopback, link-local, and reserved DNS results. Use `tests/isolation.stub_public_dns()` to keep unit tests independent of DNS. |

Follow the state machines in PRD chapter 5 and return 409 for illegal transitions. Route tenant writes through `get_tenant_membership`, which enforces read-only and suspended states.

#### New domain example

```python
# backend/src/zhideck/models/note.py (register at the end of models/__init__.py)
class Note(TenantOwnedMixin, TimestampMixin, VersionedMixin, SoftDeleteMixin, Base):
    __tablename__ = "notes"
    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    name: Mapped[str] = mapped_column(String(80), nullable=False)
    organization_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)

# backend/src/zhideck/schemas/note.py
class NoteWriteRequest(BaseModel):
    name: str
    row_version: int | None = None          # Required for updates

class NoteResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    name: str
    row_version: int

# backend/src/zhideck/api/note.py (register in api/__init__.py)
@router.get("/notes", response_model=Page[NoteResponse])
def list_notes(pagination: Pagination = Depends(get_pagination),
               membership: Membership = Depends(require_tenant_permission("note:read")),
               db: Session = Depends(get_db)):
    statement = select(Note).where(Note.tenant_id == membership.tenant_id, Note.deleted_at.is_(None))
    statement = scope_filter(statement, Note, membership, db).order_by(Note.created_at.desc(), Note.id)
    items, total = paginate(db, statement, pagination)
    return Page[NoteResponse](items=items, total=total, limit=pagination.limit, offset=pagination.offset)

@router.put("/notes/{note_id}", response_model=NoteResponse)
def update_note(note_id: UUID, payload: NoteWriteRequest,
                membership: Membership = Depends(require_tenant_permission("note:write")),
                _: None = Depends(require_csrf), db: Session = Depends(get_db)):
    note = db.get(Note, note_id)
    if note is None:
        raise ApiError(404, "not_found", "Resource not found")
    ensure_resource_in_scope(membership, note, db)       # Out of tenant or organization scope returns 404
    check_row_version(note, payload.row_version, db)      # Stale versions return 409 conflict.stale
    name = normalize_name(payload.name, 80)
    ensure_unique_name(db, Note, membership.tenant_id, name, exclude_id=note.id)
    note.name, note.row_version, note.updated_by = name, note.row_version + 1, membership.user.name
    db.add(AuditEvent(tenant_id=membership.tenant_id, actor_user_id=membership.user_id,
                      action="note.update", details={"note_id": str(note.id)}))
    db.commit()
    return note
```

For `backend/tests/test_note.py`, cover a successful write with an audit event, blank and duplicate names (400 and 409), missing permission (403), cross-tenant or out-of-organization access (404), and a stale `row_version` (409 `conflict.stale`). For lists, verify that `limit=101` returns 422 and an offset past the end returns empty `items` and the correct `total`. See the SQLite fixtures in `tests/test_conventions.py` and `tests/test_tenant_auth.py`.

#### User-facing terminology and internal identifiers

Use **Agent** in English UI copy and the corresponding Agent translation in the Chinese dictionary. The internal identifiers `assistants` (table), `/assistants` (route), `assistants:*` (permissions), `assistant.*` (audit actions), and `assistants.*` (translation keys) continue to identify agents. Preserve existing LLM prompts, migration files, and historical audit descriptions when updating terminology.

T-169 removed the built-in Chatflow and Workflow canvas and the `agents` and `flow_versions` tables on 2026-11-12. The deprecated `agents:*` grants remain valid stored data and need no migration. Endpoints and the role matrix no longer use them. Workflows use Dify. See [runtime architecture](./architecture-runtime-v2.md).

#### Capability catalog and references (T-070)

- Register mount types through `capabilities.MOUNT_RESOLVERS` and `CANDIDATE_LISTERS`. The resolver reports whether a resource is available, disabled, or deleted. The candidate picker lists available resources visible to the caller. A new type registers both in its domain module. The `chatflow` and `flow` keys in `mounts` identify external flow connections (T-075).
- `resource_references` is derived data. When a draft, published version, or deletion status changes, a SQLAlchemy `after_flush` listener replaces the draft and live rows in the same transaction. See `capability_catalog.py`. This covers API writes, restores, rollbacks, and copies. Query via `references_to` for dependency views and pre-delete or pre-disable counts, and via `invalid_references` for configuration checks. For new referencing types such as flow connections (T-075) and portal apps (T-140), populate this table or register `REFERENCE_PROVIDERS` and `DEPENDENCY_PROVIDERS`.
- Under CAP-053, changes to skills, MCP connections, and API plugins take effect immediately in referencing agents. Snapshots freeze mount IDs, allowed tools, and delegation descriptions in `mounts` and `mount_settings`. The runtime resolves each capability against its current tenant row. Knowledge bases follow the same rule (T-033).

### 3.3 Auditing

- Audit every write under PRD GLB-088. Add `AuditEvent(tenant_id=..., actor_user_id=..., action="domain.verb", details={...})` in the transaction that writes the business data.
- Add a Chinese description for new actions in `AUDIT_ACTION_DESCRIPTIONS`. Keep `details` to short strings and exclude credentials.
- Platform operations on a tenant write both a platform event with `tenant_id=None` and a tenant event. See `platform_tenants._record_lifecycle_audit`.
- The audit table is an append-only hash chain. Database triggers reject UPDATE and DELETE. Use separately controlled immutable storage when required for production evidence retention.

### 3.4 Concurrency

- Use `api.common.lock_tenant` for tenant-level seat, quota, and lifecycle checks that must be serialized. It uses `SELECT ... FOR NO KEY UPDATE`. Calling `with_for_update()` directly on `tenants` can conflict with the foreign key lock acquired when writing audit events.
- Verify concurrency guarantees against PostgreSQL. SQLite lacks row locks and advisory locks.

### 3.5 Credentials

- Encrypt upstream and engine credentials with `model_secrets.encrypt_model_api_key`. Return masked values and keep plaintext out of logs, audit records, and errors.
- Store only hashes of API keys issued to customers (SET-090).

### 3.6 Asynchronous jobs (T-002)

- Store jobs in PostgreSQL. Write business data and enqueue related jobs in the same transaction. The worker claims jobs with `FOR UPDATE SKIP LOCKED`.
- Each job has `kind`, `payload`, `idempotency_key`, `attempts`, `run_after`, and `last_error`. Use idempotent handlers and exponential backoff, and expose progress and failure reasons in the UI (NFR-020).
- Register handlers with `@job_handler("domain.verb")` and signature `(db, payload) -> None`. An exception triggers a retry with a 30-second base delay, doubling up to one hour. When attempts are exhausted (five by default), the job becomes `dead` and can be retried from the platform Jobs page.
- Call `enqueue(db, "domain.verb", {...}, tenant_id=..., idempotency_key="domain.verb:<business-key>")`. The caller owns the transaction and commits it. Duplicate keys return the existing job. Concurrent insertion conflicts recover inside a savepoint.
- Enqueue periodic jobs in `worker/scheduler.py` through `enqueue_scheduled_jobs`. Use `kind:<time-window>` as the key. The worker checks approximately every 60 seconds.
- The loop in `worker/runner.py` backs off and retries after database errors. Jobs locked in `running` for more than 15 minutes are requeued. Keep each attempt within 15 minutes and make handlers safe to rerun.

For live run events, `publish_run_event(db, run_id, type, data, tenant_id=...)` writes and commits `run_events` before publishing to `run:{run_id}` in Valkey. A PostgreSQL advisory lock serializes each run's increasing `seq`. Valkey failures are logged and persisted events remain available.

`stream_run_events` subscribes to Valkey before reading history from PostgreSQL. Valkey notifications wake the reader, and polling covers missed notifications. The stream closes on `done`, `error`, or `cancelled`.

`GET /api/v1/runs/{run_id}/events?after_seq=` serves SSE to tenant members using `X-Tenant-ID`. Creating a run includes its first `queued` event in the same transaction. The endpoint checks the `runs` table (T-025) and returns 404 for a run outside the tenant, an agent outside the caller's visibility (`assistants:view`), or a run with no events.

### 3.7 Engine synchronization

See `gateway_sync.py`. Commit business data and the queued sync job, then use the worker to call the engine (T-005). Write the result to the row's `*_sync_status` (`not_configured`, `synced`, or `failed`) and `*_error`. Expose a retry endpoint. An unconfigured engine reports `not_configured` and the control plane remains usable. Keep clients in `integrations/` and return concise Chinese error messages with credentials removed.

| ZhiDeck object | Engine object | Rule |
|---|---|---|
| Platform model | LiteLLM deployment alias `bw-{model_id}` | Disabling the model removes it from the gateway. |
| Tenant and environment | LiteLLM team `beework:{tenant}:{env}` and virtual key | The team allows only models enabled for the environment. Encrypt the key in `tenant_model_environments`. |
| Usage and credits | LiteLLM spend logs grouped by team | The worker aggregates usage into credits (T-011). |
| Knowledge base | Dify knowledge base or RAGFlow dataset | A regular base has document and FAQ datasets. An FAQ base has only the FAQ dataset. Store IDs in `knowledge_bases.engine_dataset_id` and `engine_faq_dataset_id`. Use `bw-{tenant}-{kb_id}` for the dataset name. |
| Document | Knowledge engine document | Parse after upload and poll status from the worker. |
| FAQ | Question and answer in the FAQ dataset using `qa` | ZhiDeck is the source of record and syncs only published entries. |
| Run | Langfuse trace derived from the run ID | The operations view uses the run ID to open the trace. |

### 3.8 LangGraph runtime

- Store agent configuration as versioned JSON DSL with `dsl_version`. Publishing freezes an immutable snapshot for execution. The compiler turns it into a `StateGraph` using controlled implementations such as model calls, knowledge retrieval, conditions, variables, trusted tools, approvals, and follow-up questions. Reject arbitrary code in the DSL.
- Use LangChain's `ChatOpenAI` from `langchain-openai` with the LiteLLM `/v1` base URL, the tenant environment's virtual key, and `model="bw-{model_id}"`. The gateway enforces permissions, rate limits, and billing.
- `POST /assistants/{id}/runs` requires `assistants:test`. It creates a `runs` row with a frozen `AssistantDSLv1` snapshot, enqueues `runtime.execute`, and publishes `queued` in the same transaction. The worker runs `runtime/executor.py` and emits `queued → running → step* / token* → done | error | cancelled`. Cancel through `POST /runs/{id}/cancel`. The fixed graph is `input_guard → retrieve → generate → output`, with nodes registered in `runtime/compiler.py` under `NODE_FACTORIES`.
- Retrieval goes through the `Retriever` protocol in `runtime/retrieval.py`. `EngineRetriever` uses `integrations/knowledge_engine.py` to search Dify or RAGFlow. Search FAQ first and use a result that meets the threshold as the standard answer. Search the document dataset when no FAQ qualifies.
- Resolve `mounts.kb` against current tenant knowledge base rows via `knowledge_mounts.resolve_knowledge_bases`. Dataset IDs in snapshots are historical metadata. `retrieval.mode` is `none` for no mounts, `dify` or `ragflow` for engine retrieval, or `stub` for the test-only `StubRetriever`. Store citations in the `done` event, `runs.output`, and `messages.citations`. An engine failure ends the run with `runtime.knowledge_error` at stage `execute`.
- Use the Langfuse v3 OpenTelemetry callback for LangChain, pinned to `langfuse==3.15.0` with `langchain`. Include `tenant_id`, `assistant_id`, `version`, and `run_id` metadata, and redact sensitive content (SET-070). Derive the trace ID with `Langfuse.create_trace_id(seed=run_id)`.
- Write traces to `/api/public/otel/v1/traces` using `x-langfuse-ingestion-version: 4` so they are readable through the v2 API. Read through `GET /api/public/v2/observations` and `/api/public/v2/metrics` and use `fields=core,basic,io,metadata` to retrieve metadata. Use LiteLLM's `langfuse_otel` callback. Legacy Langfuse ingestion and trace endpoints, the v2 SDK, and the older LiteLLM `langfuse` callback are unsupported for this integration.
- The worker shares `MODEL_CREDENTIALS_SECRET`, `LITELLM_*`, and `LANGFUSE_*` with the API to decrypt gateway keys and call models.
- Graphs that need to pause and resume, such as follow-up questions or approvals, use a PostgreSQL checkpointer in a separate schema on the business database instance.

## 4. Frontend conventions

- Organize pages and private types under `src/pages/<domain>/`. Register each route in `App.tsx`.
- Use `apiRequest(path, options, tenantId)` for HTTP calls. It handles CSRF and tenant headers.
- Provide loading, empty, error, and access-denied states. Disable write controls while submitting (GLB-040). Use the application's confirmation dialog for destructive actions (GLB-044).
- Display menus and controls according to the permissions from `/auth/me` (PER-003). Hide writes when `access_mode === 'read_only'`.
- Put new copy in the `i18next` and `react-i18next` dictionaries. Chinese is the default and every Chinese key requires an English value.
  1. Add matching keys in `frontend/src/i18n/zh-CN/<ns>.json` and `frontend/src/i18n/en/<ns>.json`. Existing namespaces include `common`, `nav`, `auth`, `members`, `platform`, `settings`, `audit`, and `enums`. Register new namespaces in `i18n/index.ts` under `resources` and `ns`.
  2. Use `const { t } = useTranslation('<ns>')` and `t('key')`. For variables use `t('key', { name })` and `{{name}}` in the dictionary. Render line breaks from `\n` in the component.
  3. Store backend enum labels in `enums`. Use `enumLabel('group', value)` for display and `enumOptions('group')` for dropdowns. Show unknown values as received.
  4. Use `i18n/format.ts` for dates and numbers. It provides `formatRelativeTime`, `formatDateTime(value, tenantTimeZone)`, `formatCompactNumber`, and `formatPercent` (one decimal place).
  5. Run `npm run i18n:check` before submitting. Both languages must have the same namespaces and keys.
  6. Resolve the locale from the user's `locale` in `/auth/me` (saved via `PATCH /auth/me/preferences`), then `zhideck.locale` in `localStorage`, then `zh-CN`. Backend error messages currently come from the API. Translation by error `code` is planned.
- Follow the [design system](./design-system.md) and existing `App.css` classes. Append new styles with a domain prefix.
- Keep business state on the server. The console reads `zhideck.activeTenant` and `zhideck.locale` from `localStorage`. Environment selection belongs to the page that uses it. Daily tenant console operations default to production. APIs that take an environment continue to accept it as specified by their contracts. A read copies an existing `beework.*` value when the new key is absent and removes the old key after a successful copy. Widget and H5 use the same policy for `bw_visitor_*` and `bw_conversation_*`, moving them to `zhideck_visitor_*` and `zhideck_conversation_*` for the same site key or H5 path.
- The session cookies are `zhideck_session` and `zhideck_csrf`. A successful authenticated request with the legacy `beework_session` and `beework_csrf` pair reissues the same values under the new names within the existing session lifetime. The API prefers the new pair when both are present and clears both pairs on logout.

## 5. Tests and definition of done

1. Deliver working data models, migrations, API, permissions, audit, and UI for the task.
2. Cover success, validation failure, 403 for insufficient permissions, rejection of cross-tenant access, and illegal state transitions. Use PostgreSQL tests for concurrency guarantees.
3. For engine integrations, write client contract tests with `httpx.MockTransport` and state in the task record whether the feature was verified with a real engine.
4. Run and pass the checks below before submitting.

   ```bash
   docker compose up -d
   (cd backend && uvx ruff@0.14.0 check .)
   ./scripts/test-postgres.sh
   docker compose exec web sh -c "npx tsc -b && npm run lint && npm run build"
   ```

5. Update the [task board](./tasks/README.md) and record changes, verification, and outstanding issues in [development status](./development-status.md).

## 6. Security requirements

- Keep real credentials and `.env` out of Git.
- Require HTTPS and block private addresses for user-controlled model, MCP, API plugin, webhook, and document URLs. Use the shared SSRF validation from T-001 (NFR-009).
- Validate upload types and sizes before forwarding files to the knowledge engine.
- Render user content through React's escaping. Avoid `dangerouslySetInnerHTML`.

Copyright (c) 2026 LiZhi
