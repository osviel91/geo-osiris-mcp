# geo-osiris-mcp

Thin, agent-facing MCP adapter over the OSIRIS Geo Hub admin API
(`/api/v1/admin/*`). Geo Hub remains the only business-logic authority:
validation, duplicate detection, provenance, freshness, and publication rules
all stay there. This server only validates agent input, translates it into Geo
Hub requests, and returns compact results.

**Phase 6D scope:** one image supports either local stdio or authenticated
Streamable HTTP. Read mode exposes 14 read tools; staging adds 8 controlled
staging tools, including `request_import_publication`. Neither mode exposes
approve, publish, commit, archive, delete, cancel, or source sync.

## Requirements

- Python 3.12
- Network access to a Geo Hub instance reachable from this process

## Configuration

| Variable | Required | Default | Purpose |
| --- | --- | --- | --- |
| `GEO_API_URL` | yes | — | Geo Hub base URL |
| `GEO_READ_TOKEN` | read mode | — | Geo API `geo.read` bearer; server-side only |
| `GEO_STAGE_TOKEN` | staging mode | — | Geo API `geo.read` + `geo.stage` bearer; server-side only |
| `GEO_HUB_MCP_MODE` | no | `read` | `read` or `staging`; anything else aborts startup |
| `GEO_MCP_TRANSPORT` | no | `stdio` | `stdio` or authenticated Streamable HTTP (`http`) |
| `GEO_MCP_HOST`, `GEO_MCP_PORT` | HTTP only | — | Listener bind address and port |
| `GEO_MCP_PATH` | no | `/mcp` | Streamable HTTP path |
| `GEO_MCP_ALLOWED_HOSTS` | HTTP only | — | Exact allowed Host headers, comma-separated |
| `GEO_MCP_AUTH_BACKEND` | no | `api` | `api` (verify against the Geo API credential store) or `static` (local SHA-256 hashes) |
| `GEO_MCP_CLIENT_TOKENS_FILE` | static HTTP only | — | Read-only JSON file containing client-token SHA-256 hashes |

See `.env.example`. Unknown or empty `GEO_HUB_MCP_MODE` fails closed (exit 2).

### Client auth backend

HTTP clients authenticate with their own MCP bearer token, never a backend
token. Two verifiers exist:

- **`api`** (default): the server hashes the presented token with SHA-256 and
  asks the Geo API (`POST /api/v1/mcp-auth/verify`) whether that hash is active.
  Credentials are created and revoked by an admin in the Geo API, so revocation
  is dynamic — no redeploy or restart. The read and staging services are
  isolated by mode and exact scope. This backend requires the Geo API to be
  reachable and the backend token to carry the `geo.read` scope. Before enabling
  it, deploy an API release that contains `POST /api/v1/mcp-auth/verify` and apply
  Geo API Alembic revision `20261212_01` that creates `mcp_credentials`. An
  unavailable or incompatible verifier fails closed and rejects all clients.
  Existing production manifests must also set `GEO_MCP_AUTH_BACKEND=api` and
  remove static client-token file mounts for both HTTP services while retaining
  their separate read/staging backend tokens. The paired Geo Hub Admin release
  provides one-time create and revoke actions; the raw credential is displayed
  only in the creation response and is never available in later lists.
- **`static`** (backward compatible): the server compares the token hash against
  a local `GEO_MCP_CLIENT_TOKENS_FILE`/`GEO_MCP_CLIENT_TOKENS` JSON object, as in
  earlier releases. Revocation means editing the file and restarting the
  service.

`GEO_MCP_AUTH_BACKEND` defaults to `static` only when a legacy
`GEO_MCP_CLIENT_TOKENS` or `GEO_MCP_CLIENT_TOKENS_FILE` value is present;
otherwise it defaults to `api`. Setting `GEO_MCP_AUTH_BACKEND=api` while a
legacy client-token value is still configured aborts startup.

## Install and run

```sh
python3.12 -m venv .venv
. .venv/bin/activate
pip install -e ".[dev]"
GEO_API_URL=http://localhost:8000 GEO_READ_TOKEN=... geo-osiris-mcp
```

`stdio` remains the default for local development and the existing Docker-exec
workflow. HTTP mode requires an exact host allowlist and client credentials.

With the default `api` backend, an admin creates each one-time credential in the
Geo API credential store and delivers the plaintext to exactly one Hermes host.
That host presents the bearer token to MCP, which hashes it in-process; only the
SHA-256 hash is sent to Geo API, and the raw token is never persisted or logged.
Revocation is immediate and needs no restart. To generate a throwaway local
value for testing:

```sh
python -c 'import hashlib,secrets;t=secrets.token_urlsafe(32);print(t);print(hashlib.sha256(t.encode()).hexdigest())'
```

The explicit `static` backend keeps the earlier local-file flow: put only the
SHA-256 in `deploy/client-tokens.json` (gitignored) and set
`GEO_MCP_AUTH_BACKEND=static`. Hermes-Zima and Hermes-Mac must use separate
credentials; do not place them in profile text, source control, or container
environment variables.

## Tools

**Read (14 tools, both modes):** `list_layers`, `get_layer`, `list_features`,
`get_feature`, `list_imports`, `get_import`, `list_import_rows`, `list_sources`,
`get_source`, `inspect_layer`, `summarize_import`, `infer_csv_mapping`,
`compare_dataset_to_layer`, `health`.

**Staging (6 tools, `GEO_HUB_MCP_MODE=staging` only):** `propose_managed_layer`,
`create_feature`, `stage_csv_import`, `stage_geojson_import`, `resolve_import_row`,
`request_import_publication`.

All collection tools return `{items, next_cursor, has_more}` with opaque
cursors. `summarize_import.commit_ready` is informational only; there is no
commit tool. New managed layers are created disabled and can only be enabled by
an administrator. Feature creation is limited to new draft/stale proposals;
agents cannot edit existing layers or features. Staging tools reject
`published`/`archived` feature statuses before any HTTP request, and never
auto-resolve duplicate candidates. Import staging accepts inline content only
(bounded to the Geo Hub limits); Geo Hub owns parsing, conversion, validation,
and candidate generation.

### Orchestration

`infer_csv_mapping` is deterministic and local: it inspects headers and sample
rows, matches latitude/longitude/external_id aliases, and suggests a mapping
with per-field confidence and notes. It never calls a model and never stages
anything. Ambiguous or missing coordinates return `null` with an explanation.

`compare_dataset_to_layer` is conservative:

- `stage=false` (advisory, **zero writes**) inspects the layer and dataset
  shape and returns `authoritative: false` with advisory labels only
  (`advisory_existing_external_id`, `advisory_identity_match`). It does not
  claim duplicates or validity — Geo Hub has not evaluated the dataset.
- `stage=true` (staging mode only) creates **exactly one** staging import and
  returns `authoritative: true` with a bounded candidate preview (max 10 rows).
  It never resolves candidates, commits, cancels, or publishes.

`summarize_import` is the single authoritative implementation of
`commit_ready`; orchestration reuses it rather than reimplementing readiness.

## Docker deployment

`deploy/compose.yml` retains the idle `geo-osiris-mcp` stdio container and adds
two server-fixed HTTP services for staging validation:

- `geo-osiris-mcp-read`: read mode, `GEO_READ_TOKEN` only,
  `127.0.0.1:8765/mcp`.
- `geo-osiris-mcp-stage`: staging mode, `GEO_STAGE_TOKEN` only,
  `127.0.0.1:8766/mcp`.

Both HTTP services use the `api` client-auth backend (`GEO_MCP_AUTH_BACKEND=api`)
and carry no local client-token file: each presented token is hashed and
verified against the Geo API credential store, which the admin keeps up to date.
The two backend credentials (each with `geo.read`) stay isolated per service.
Clients cannot choose the mode, and neither service receives approval,
publication, admin, database, Docker-socket, or host-filesystem credentials.
The stdio container is a trusted local-development compatibility shim and holds
both read and stage backend credentials so its separately launched process can
select the matching credential. Do not deploy that shim in production.

```sh
docker compose -f deploy/compose.yml --env-file <env-file> up -d --build
```

The staging services use `GEO_API_URL=http://geo-api:8000` on the external
`osiris-staging_osiris-staging` Docker network. Production must use immutable
GHCR digests, bind ports only to the private LAN/VPN interface, and place host
firewall rules in front of those ports. Do not use Nginx Proxy Manager for MCP.

## Hermes integration

Stdio remains available for local development:

```yaml
mcp_servers:
  geo-osiris:
    command: docker
    args:
      - exec
      - -i
      - -e
      - GEO_HUB_MCP_MODE=read      # staging profile uses =staging
      - geo-osiris-mcp
      - python
      - -m
      - geo_osiris_mcp.server
    enabled: true
```

For private-network HTTP, configure separate profile-scoped bearer secrets and
remote MCP endpoints, for example default → `http://<private-host>:8765/mcp`
and geo-curator → `http://<private-host>:8766/mcp`. The `Authorization: Bearer`
value is the client MCP token, never `GEO_READ_TOKEN` or `GEO_STAGE_TOKEN`.

## Secrets

`GEO_READ_TOKEN` and `GEO_STAGE_TOKEN` are injected server-side into their
respective containers. The agent must not read, print, log, echo, or commit
them. Do not put backend credentials in Hermes config, the README, or chat.

## Staging acceptance example

Against local staging (`amateur-radio-repeaters-es`: 2 features, managed,
duplicate detection `callsign` + 300 m):

1. Read profile: `inspect_layer amateur-radio-repeaters-es` → `feature_count 2`,
   `mode managed`, `identity_properties ["callsign"]`, `coordinate_radius_m 300`.
2. Staging profile: `infer_csv_mapping` → `stage_csv_import` (2-row CSV) →
   `summarize_import` → `total 2, valid 2, invalid 0, commit_ready true`; the
   import stays `validated` and no feature is published.
3. Publication boundary: asking to commit/publish must fail — the tool does not
   exist.

## Tests and lint

```sh
ruff check .
ruff format --check .
pytest
```
