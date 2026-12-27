# M8 backend: safety, control and trust

The first M8 backend slice is implemented in `services/safety.py` and migration `0009_m8_safety.py`.

The service stores allow, ask and deny rules for an actor/action pair. Every decision is audited. `ask` creates a 15-minute approval request; approving or denying it records the result, and an expired request is denied automatically. `dry_run: true` produces a durable `dry_run` decision without executing an operation. Background job enqueue is routed through this decision boundary and returns an approval response instead of running when approval is required.

Endpoints:

- `POST /api/v1/safety/rules`
- `POST /api/v1/safety/decide`
- `POST /api/v1/safety/approvals/{approval_id}`
- `GET /api/v1/safety/audit`
- `POST /api/v1/safety/export` with `scope: ["tasks", "notes", "memory"]`
- `POST /api/v1/safety/erase` first without a token for a preview, then with the returned `confirmation_token`

Audit records form a SHA-256 hash chain with sequence numbers. The audit endpoint recomputes the chain and returns `valid: false` if a record, sequence link or payload has been altered.

Rules support folder prefixes and maximum spend amounts. Out-of-scope paths and over-budget actions are denied and appear in `/safety/alerts`. `private_data:reveal` can be governed by the same actor/action rule contract. Repository writes and background-job execution now call the same decision boundary, so direct service calls are protected as well as HTTP requests. An approved action is bound to its exact actor, action and payload and is consumed once.

Verify with the M8 test:

```powershell
.\.venv\Scripts\python.exe -m pytest -q tests/integration/test_m8_safety.py --basetemp .pytest_cache\m8-safety
```
