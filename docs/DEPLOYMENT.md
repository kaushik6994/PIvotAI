# Deployment and operating notes

## Deployment shape

PIvotAI ships as one FastAPI service serving the built React application and API. SQLite stores one shared workspace in a persistent local directory. FTS5 supplies ranked keyword retrieval. Use one application replica on one host; do not put the SQLite file on a network filesystem or deploy several independently writable replicas.

`docker compose up --build -d` builds and starts the app. The supplied Compose file binds port 8000 to the host's loopback interface; expose it through a reverse proxy with HTTPS. Supply two distinct random access keys, each at least 32 characters, in `.env` or your deployment secret store. Docker enforces `PIVOT_ENV=production`, which refuses to start without those keys. The manager key can change rules; the reviewer key can manage documents and search. Both represent shared roles, not individual accounts.

The container runs non-root with a read-only root filesystem, dropped capabilities, a temporary `/tmp`, and a persistent `pivot-data` volume. The image defaults to production mode. Avoid `docker compose down -v` unless you intend to delete the database volume.

For a non-Docker host, run `npm ci`, `npm run setup`, and `npm run build`; configure production variables; then start `.venv/bin/python -m uvicorn backend.app.main:app --host 127.0.0.1 --port 8000` under a process supervisor. On Windows use `.venv\Scripts\python.exe`. Serve this port through your reverse proxy. Do not expose the Vite development server publicly.

## Configuration

| Variable | Purpose |
| --- | --- |
| `PIVOT_ENV` | `development` for local use; `production` requires access keys |
| `PIVOT_DATA_DIR` | Persistent directory for SQLite, default `./data` relative to repository |
| `PIVOT_API_KEY` | Reviewer access key |
| `PIVOT_MANAGER_KEY` | Separate manager access key |
| `AI_API_KEY` | Optional server-side model provider credential |
| `AI_BASE_URL` | OpenAI-compatible HTTPS API base URL |
| `AI_MODEL` | Model name supported by your provider |

Process variables take precedence over the root `.env` file. Changes require an API restart. The browser's access key is kept in session storage for the current tab/session. Use a managed HTTPS reverse proxy, restrict who receives keys, rotate them as needed, and clear the browser session on shared computers. AI keys never go to the browser.

When running behind a managed network proxy, preserve the environment's proxy and CA trust. The Dockerfile supports a build secret named `proxy_ca`; pass the system CA bundle via `docker build --secret id=proxy_ca,src=/path/to/combined-ca.pem -t pivotai .` when needed. Do not disable certificate verification. Runtime model calls also need trusted CA configuration and permitted outbound access to the selected provider. Never embed credentials or session certificates in image layers.

## Backups and restore

Use SQLite's online backup API rather than copying a live database file without its WAL state. For a local installation:

```python
import sqlite3
with sqlite3.connect('data/pivotai.sqlite3') as source:
    with sqlite3.connect('pivotai-backup.sqlite3') as destination:
        source.backup(destination)
```

Store backups privately outside the repository. Test restore regularly: stop the API, preserve the existing data directory, restore the backup as `pivotai.sqlite3` in a fresh directory, give the application user read/write permissions, and start the API with that directory. Do not combine a restored database with stale `-wal` or `-shm` files. Protect and retain backups according to your document policy.

## Privacy and correctness

Uploaded originals are not retained. Normalized document text, evaluations, search chunks, and audit events are persisted. Audit events may retain document titles after deletion. SQLite is not encrypted by the application: use encrypted storage and restricted host access. Application deletion does not erase external backups or provide forensic secure erasure.

AI is optional. Enabling it sends document content or retrieved passages to the configured model service. Obtain permission appropriate to the data, choose a suitable provider, and account for its retention and billing. Content is placed in untrusted-data prompts; models have no ingestion tools. Nevertheless, semantic assessments and generated revisions can be wrong or influenced by document text. The application enforces structural gates and revisions; people remain responsible for factual and policy judgments.

Scoring measures the configured rule checks only. Critical rules cannot be outweighed by other passes, and unverified AI assessments block ingestion. Editing content or activating a new rules document removes affected search chunks until fresh review and ingestion. There is one active rulebook for the workspace, so replacing the rules document affects every document, not only the selected file. Uploading or writing a preview alone does not change the active standard. Rules-document text and pending previews are stored in SQLite; unused previews expire after 24 hours and are pruned when new previews are created, with at most 20 retained.

## Before a wider company rollout

The included deployment is appropriate as a starting point for a small trusted team. A broader product should add individual accounts and SSO, workspace isolation, scoped document access, tamper-resistant audit retention, quotas and background jobs, external storage policies, centralized monitoring, and a managed database/search backend. Review extraction workloads against hostile files and add isolated workers and malware scanning when accepting untrusted public uploads. Configure a reverse-proxy body limit and rate limits appropriate to the installation.

The API includes bounded file/text sizes, safe archive checks, limited regex evaluation, parameterized SQL, stale-review protection, and credential separation. These controls are not a claim of regulatory certification or a substitute for a deployment security review. No public deployment or live paid AI validation is performed automatically by building this repository.
