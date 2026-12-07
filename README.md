# CIVICFLOW

**Evidence-guided reconstruction of stateful API workflows from observed browser traffic.**

CIVICFLOW drives a synthetic court portal in headless Chromium, captures the
`fetch`/XHR traffic it produces, infers which response values feed later requests,
builds a workflow graph, and generates a runnable HTTPX client. It can replay that
client against the portal and compare response schemas over time.

Everything runs locally. The included portal is **synthetic** and no real court,
government, or third-party service is contacted.

## What it does

| Stage | Module | Output |
| --- | --- | --- |
| Capture | `app/capture/` | Paired request/response `Trace` records, secrets redacted |
| Templating | `app/inference/lineage.py` | `METHOD /path/{field}` operation ids |
| Inference | `app/inference/dependency.py` | Value lineage with OBSERVED / INFERRED / AMBIGUOUS / UNCONFIRMED confidence |
| Graph | `app/inference/workflow_graph.py` | Topologically ordered, cycle-free workflow graph |
| Compile | `app/compiler/httpx_generator.py` | Executable HTTPX client + README with evidence table |
| Replay | `app/replay/validator.py` | Per-step status, latency, schema and extraction results |
| Drift | `app/drift/` | Schema changes, replacement candidates, downstream impact |
| Evaluate | `evaluation/` | Deterministic benchmark against a naive baseline |

Ambiguous provenance is never guessed: any operation that would require an
AMBIGUOUS binding is skipped and reported in `SKIPPED_OPERATIONS`.

## Requirements

- Python 3.11+
- Chromium for Playwright

## Setup

```powershell
git clone https://github.com/smily2704/CivicFlow.git
cd CivicFlow
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
python -m playwright install chromium
```

On macOS/Linux use `python3 -m venv .venv` and `source .venv/bin/activate`.

## Run

```powershell
uvicorn app.main:app --reload
```

| URL | Purpose |
| --- | --- |
| <http://127.0.0.1:8000/> | Dashboard (capture → workflow → client → replay → drift) |
| <http://127.0.0.1:8000/docs> | OpenAPI documentation |
| <http://127.0.0.1:8000/portal> | Synthetic demo court portal |

Click **Run discovery** on the dashboard, then generate a client and replay it.
The captured demo flow produces six API calls: session issue, case search, case
details, hearing history, latest order, and a POST that files a note.

## API

| Method | Route | Description |
| --- | --- | --- |
| `GET` | `/api/health` | Liveness and version |
| `POST` | `/api/discover` | Capture traffic from the loopback demo portal |
| `GET` | `/api/traces` | Captured traces for a session |
| `GET` | `/api/endpoints` | Endpoint inventory |
| `GET` | `/api/dependencies` | Dependency instances and aggregated operations |
| `GET` | `/api/workflow` | Workflow graph, order, cycles, rejected edges |
| `POST` | `/api/generate-client` | Generate an HTTPX client + README |
| `GET` | `/api/client` | Current generated client |
| `GET` | `/api/client/download` | Download the generated `.py` |
| `POST` | `/api/replay` | Execute the generated client |
| `POST` | `/api/analyze-drift` | Compare baseline/current JSON, compute impact |
| `GET` | `/api/metrics` | Benchmark metrics + replay summary |
| `GET` | `/api/reports` | Recent drift and replay reports |

## Configuration

Copy `.env.example` to `.env`. All settings are optional.

| Variable | Default | Purpose |
| --- | --- | --- |
| `CIVICFLOW_BASE_URL` | `http://127.0.0.1:8000` | Default loopback origin |
| `CIVICFLOW_DB` | `data/civicflow.db` | SQLite location |
| `CIVICFLOW_ALLOWED_PREFIX` | `/demo-api/` | Only this path prefix is captured |
| `CIVICFLOW_HEADLESS` | `true` | Default Chromium headless mode |

## Test

```powershell
python -m pytest -q
```

The suite starts a real FastAPI server on an ephemeral loopback port, performs a
full Playwright capture, runs inference, compiles a client, and replays it. It
also unit-tests redaction, dependency confidence, schema drift, and compilation.

## Safety model

- Capture and replay are restricted to loopback origins.
- Only `/demo-api/` traffic is captured.
- Sensitive headers and secret-like payload fields are redacted before storage.
- Ambiguous provenance is reported, not silently resolved.
- The demo portal is synthetic; CAPTCHA, MFA, rate limits, and authorization are
  never bypassed.

## Limitations

- Synthetic workflows only; the benchmark is not evidence of real-world accuracy.
- Browser capture requires Chromium to be installed for Playwright.
- SQLite is local-only and not intended for multi-instance deployment.
- Schema drift compares JSON shapes; semantic equivalence always needs review.

## License

MIT. See [LICENSE](LICENSE).
