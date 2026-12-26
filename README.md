# eval-service-gcp

A small evaluation API service, built as a **portfolio demo** — not production.

It exposes a deterministic, offline rubric judge over a synthetic eval set
(fictional online-bookstore domain, all data invented). The point of this
repo is to demonstrate **packaging a small eval service for GCP Cloud Run**:
a FastAPI app with a pass/fail quality gate, a Dockerfile, and a deployment
script. Cloud deployment has not been performed.

## What it does

| Endpoint | Description |
| --- | --- |
| `GET /` | Service info (version, endpoints, built-in case count) |
| `GET /health` | Health check (`{"status": "ok"}`) |
| `POST /evaluate` | Score answers and return a pass/fail verdict |

`POST /evaluate` accepts either:

- a list of items — `{"items": [{"question": "...", "answer": "...", "expected": "..."}]}` — or
- no body, `{}`, or `{"items": []}`, which runs the built-in synthetic set (15 cases).

Custom items require a nonblank `question` and `expected`, plus an `answer`
string (an empty answer is valid and scores zero). Unknown fields are rejected
with HTTP 422 so a misspelled `items` cannot silently run the built-in set.
Thresholds must be finite JSON numbers in `[0, 1]`; strings and booleans are
rejected. An invalid environment threshold prevents startup.

Each case is scored 0–2 on three rubrics — **groundedness**, **relevance**,
**accuracy** — and passes when it scores at least 4/6 with no rubric at 0.
The response reports per-case scores plus an aggregate pass rate and a
`pass`/`fail` verdict against a configurable threshold (default `0.8`,
overridable per request or via `EVAL_PASS_RATE_THRESHOLD`).
The gate compares the unrounded pass rate; the reported rate is rounded to
four decimals. For example, 13/15 fails a threshold of `0.8667` despite the
displayed pass rate also being `0.8667`.

The judge is **deterministic and works offline** (token-overlap scoring,
no API key, no network). It is intentionally simple: a stand-in for a real
LLM judge for the synthetic English bookstore cases.

Groundedness measures reference coverage. Relevance measures coverage of the
combined question and reference vocabulary, with full credit for matching the
reference token set. Accuracy uses token F1, with zero credit for echoes of the
question, missing reference numbers or conflicting explicit cues (initial
yes/no, stock status and simple auxiliary negation). Dollar and percent markers
matter. For example, `$6.00` matches `$6`, while `300 days` fails against `30 days`.
These checks cannot reliably interpret complex negation, numbers written as
words, or which product each number describes.

## Run locally

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
uvicorn app.main:app --reload --port 8080
```

On Windows PowerShell:

```powershell
python -m venv .venv
.\.venv\Scripts\python -m pip install -r requirements.txt
.\.venv\Scripts\python -m uvicorn app.main:app --port 8080
```

Then:

```bash
curl localhost:8080/health
curl -X POST localhost:8080/evaluate
curl -X POST localhost:8080/evaluate -H 'Content-Type: application/json' -d '{}'
```

## Run the tests

```bash
pip install -r requirements.txt
pytest -q
python tests/smoke_http.py
bash -n deploy.sh
bash tests/test_deploy.sh
```

The HTTP smoke launches a temporary Uvicorn process bound to loopback, tests
real HTTP requests, then stops it. The shell test replaces `gcloud` with a
function that records arguments; it never invokes Google Cloud.

## Docker

```bash
docker build -t eval-service-gcp .
docker run -p 8080:8080 eval-service-gcp
```

The container runs as a nonroot user, honors `PORT`, and uses `exec` so
Uvicorn receives termination signals. `.github/workflows/verify.yml` runs
the tests, builds the image, and checks `/health` and a bodyless `/evaluate`
inside the container on a nondefault port. It runs on pull requests, pushes
to `main`, and manual dispatch. This workflow makes no cloud calls.

## Verification status

Local verification on 2026-11-15 (Windows, Python 3.13; Bash via Ubuntu WSL):

- **Passed:** 30 pytest cases, real Uvicorn HTTP smoke, `pip check`, Bash syntax,
  and offline mocked `gcloud` command checks.
- The built-in synthetic set remains **13/15 passed**, with the default
  gate unchanged at **0.8**.
- Pytest reports one upstream Starlette/AnyIO deprecation warning.
- **Passed on GitHub-hosted Linux:** Docker image build, nonroot runtime,
  `PORT=9090`, `/health`, and a bodyless `/evaluate`
  ([verified run](https://github.com/shazamlll/eval-service-gcp/actions/runs/43692320763)).
  The first run exposed a startup-probe connection reset; readiness now uses
  bounded polling. Local Windows/WSL still has no Docker/Podman CLI.

## Honest limits

- The judge is a keyword-overlap heuristic, not an LLM judge; it cannot catch subtle hallucinations or reasoning errors.
- Token overlap does not reliably understand negation or contradictory numbers; high overlap can still produce a false pass.
- All eval data is synthetic. Nothing here has been validated on real traffic.
- No auth, no rate limiting, no persistence — this is a demo, not a service you would put in front of users.
- The app has no request-size or item-count limits. Keep access private for controlled demonstrations.
