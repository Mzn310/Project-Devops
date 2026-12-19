# Task Manager API: an end-to-end DevOps project

[![CI/CD](https://github.com/Mzn310/Project-Devops/actions/workflows/ci-cd.yml/badge.svg)](https://github.com/Mzn310/Project-Devops/actions/workflows/ci-cd.yml)
Docker image: [`mazen0740/task-api`](https://hub.docker.com/r/mazen0740/task-api)

A small **REST API for managing tasks** (FastAPI, 146 lines). It comes with a full DevOps toolchain:

| Area | Tooling |
|---|---|
| Backend | Python 3.13, FastAPI, Pydantic |
| Tests | pytest + coverage (99 %), flake8 |
| Containerization | Multi-stage `Dockerfile` (non-root), `docker-compose.yml`, hadolint |
| CI/CD | GitHub Actions: lint → test → SAST → build/validate/push → deploy to Kubernetes (kind) → DAST |
| Observability | **Metrics**: Prometheus + Grafana · **Logs**: structured JSON · **Tracing**: OpenTelemetry → Jaeger |
| Security | **SAST**: Bandit + Semgrep · **SCA**: pip-audit + Dependabot · **DAST**: OWASP ZAP (API + baseline scans) |
| Kubernetes | kustomize, Deployments, Services, ConfigMaps, probes, resource limits, hardened `securityContext` |

```
                 ┌──────────────── GitHub Actions ─────────────────┐
 git push ──────►│ lint+test │ SAST │ build+validate+push │ kind+ZAP │──► Docker Hub
                 └─────────────────────────────────────────────────┘     mazen0740/task-api
                                                       │
   Kubernetes namespace "task-api"                     ▼
   ┌──────────────────────────────────────────────────────────┐
   │  task-api (FastAPI) ──OTLP/HTTP──► jaeger (traces UI)     │
   │      ▲  /metrics                                          │
   │      └──── scraped by prometheus ◄──── grafana (dashboard)│
   │  stdout: JSON logs (with trace_id) → kubectl logs         │
   └──────────────────────────────────────────────────────────┘
```

---

## 1. API

| Method | Path | Description | Codes |
|---|---|---|---|
| GET | `/health` | Liveness/readiness check | 200 |
| GET | `/tasks?done=true\|false` | List tasks (optional filter) | 200 |
| POST | `/tasks` | Create a task | 201, 422 |
| GET | `/tasks/{id}` | Get a task | 200, 404 |
| PUT | `/tasks/{id}` | Replace a task | 200, 404, 422 |
| DELETE | `/tasks/{id}` | Delete a task | 204, 404 |
| GET | `/metrics` | Prometheus metrics | 200 |
| GET | `/docs` | Swagger UI (interactive docs) | 200 |

Task body: `{"title": "string, 1-200 chars", "description": "string or null, max 1000", "done": false}`.

### Examples (curl)

```bash
# create
curl -X POST http://localhost:8000/tasks -H "Content-Type: application/json" \
     -d '{"title": "Deploy Task API with Kubernetes", "description": "Configure Docker and Kubernetes"}'
# -> 201 {"title":"Deploy Task API with Kubernetes","description":"Configure Docker and Kubernetes","done":false,"id":"4043df23-..."}

# list / filter
curl http://localhost:8000/tasks
curl "http://localhost:8000/tasks?done=false"

# get / update / delete
curl http://localhost:8000/tasks/<id>
curl -X PUT http://localhost:8000/tasks/<id> -H "Content-Type: application/json" \
     -d '{"title": "Deploy Task API with Kubernetes", "done": true}'
curl -X DELETE http://localhost:8000/tasks/<id>          # -> 204

# errors
curl http://localhost:8000/tasks/unknown                 # -> 404 {"detail":"Task not found"}
curl -X POST http://localhost:8000/tasks -H "Content-Type: application/json" -d '{"title": ""}'   # -> 422

# observability
curl http://localhost:8000/metrics
curl -i http://localhost:8000/tasks                      # X-Trace-Id response header
```

PowerShell:
```powershell
Invoke-RestMethod -Method Post -Uri http://localhost:8000/tasks -ContentType "application/json" -Body '{"title":"Prepare presentation"}'
Invoke-RestMethod http://localhost:8000/tasks
```

> Tasks are stored **in memory**: restarting the pod clears them. This keeps the backend under 150 lines.
> The trade-off is discussed in the [report](docs/REPORT.md).

---

## 2. Run locally (without Docker)

Requires **Python 3.11 or newer** (3.13 recommended, same as the Docker image).

```powershell
py -3.13 -m venv .venv
.venv\Scripts\activate                       # Linux/macOS: source .venv/bin/activate
pip install -r requirements-dev.txt

uvicorn app.main:app --reload --port 8000    # → http://localhost:8000/docs
pytest --cov=app                             # unit tests + coverage
flake8 app tests --max-line-length 120       # lint
bandit -r app                                # SAST
pip-audit -r requirements.txt                # dependency vulnerabilities
```

| Env variable | Default | Purpose |
|---|---|---|
| `SERVICE_NAME` | `task-api` | Name in logs and traces |
| `APP_VERSION` | `1.0.0` | Returned by `/health`, added to traces |
| `LOG_LEVEL` | `INFO` | Log level |
| `OTEL_EXPORTER_OTLP_ENDPOINT` | *(unset: traces are not exported)* | OTLP/HTTP collector, e.g. `http://jaeger:4318` |

---

## 3. Docker

```bash
# pull the published image and run it
docker run --rm -p 8000:8000 mazen0740/task-api:latest

# or build it yourself
docker build -t task-api .
docker run --rm -p 8000:8000 --read-only --cap-drop ALL task-api

# full stack: API + Prometheus + Grafana + Jaeger
docker compose up -d --build
docker compose logs -f task-api              # structured JSON logs
docker compose down
```

| Service | URL |
|---|---|
| API / Swagger | http://localhost:8000/docs |
| Prometheus | http://localhost:9090 |
| Grafana | http://localhost:3000 → Dashboards → **Task API - Overview** |
| Jaeger | http://localhost:16686 → service `task-api` |

**Image hardening:**
- multi-stage build on `python:3.13-slim`
- runs as non-root UID 10001
- `HEALTHCHECK`, no `Server` banner
- tests and docs excluded from the image (`.dockerignore`)

In CI the image is linted with hadolint, then run with a read-only filesystem and no capabilities, and checked: it must run as UID 10001, become `healthy` and serve CRUD and `/metrics`. Only after that is it pushed.

**Publishing.** The pipeline pushes `mazen0740/task-api:latest` and `:sha-<commit>` on every push to `main`. It needs the `DOCKERHUB_USERNAME` and `DOCKERHUB_TOKEN` repository secrets.

---

## 4. Kubernetes

The manifests are in [`k8s/`](k8s/). They are assembled by [`kustomization.yaml`](kustomization.yaml), which:
- generates the Prometheus and Grafana ConfigMaps from [`observability/`](observability/), the same files docker-compose uses
- sets the image to `docker.io/mazen0740/task-api:latest`

### Deploy (Docker Desktop Kubernetes, kind or minikube)
```bash
kubectl config use-context docker-desktop        # or kind-task-api / minikube
kubectl apply -k .
kubectl -n task-api get pods                     # 4 pods Running
```

### Access the services
NodePorts are published to localhost only on a kind cluster created with [`k8s/kind-cluster.yaml`](k8s/kind-cluster.yaml). Docker Desktop (kind mode) and minikube don't publish them, so use port-forwarding:

```powershell
powershell -ExecutionPolicy Bypass -File k8s\port-forward.ps1
```

| Service | Port-forward | NodePort (kind) |
|---|---|---|
| API / Swagger | http://localhost:8000/docs | http://localhost:30080/docs |
| Prometheus | http://localhost:9090 | http://localhost:30090 |
| Grafana | http://localhost:3000 | http://localhost:30030 |
| Jaeger UI | http://localhost:16686 | http://localhost:30686 |

```bash
kubectl -n task-api logs deploy/task-api -f      # JSON logs
kubectl -n task-api rollout restart deploy/task-api
kubectl delete -k .                              # remove everything
```

The API Deployment has:
- readiness and liveness probes on `/health`
- CPU and memory requests and limits
- `runAsNonRoot`, `readOnlyRootFilesystem`, all capabilities dropped, seccomp `RuntimeDefault`, no service-account token
- a RollingUpdate strategy with `maxUnavailable: 0`, so deploys cause no downtime

---

## 5. CI/CD pipeline

File: [`.github/workflows/ci-cd.yml`](.github/workflows/ci-cd.yml). It runs on every pull request and on every push to `main`.

1. **Lint & unit tests**: flake8, a check that `app/main.py` stays under 150 lines, pytest with coverage. Uploads JUnit and coverage reports.
2. **SAST & dependency audit**: Bandit (fails on medium/high findings), Semgrep (python, security-audit, dockerfile and secrets rule packs), pip-audit.
3. **Build & publish**: hadolint, build, container validation, then push to Docker Hub (on `main` only).
4. **Deploy & DAST**:
   - creates a kind cluster and runs `kubectl apply -k .`
   - waits for every rollout, smoke-tests the CRUD flow
   - checks that Prometheus scraped metrics and Jaeger received traces
   - runs the **OWASP ZAP API scan** (driven by `/openapi.json`) and the **ZAP baseline scan**

The reports are under **Actions → run → Artifacts**:
- `test-reports`
- `sast-reports`
- `zap-api-scan-report`
- `zap-baseline-report`
- `deployment-evidence`

Dependabot opens weekly PRs for pip, Docker and GitHub Actions dependencies. OpenTelemetry packages are grouped into one PR, because they must be upgraded together.

---

## 6. Observability

- **Metrics** (`/metrics`):
  - `http_requests_total{method,path,status}`
  - `http_request_duration_seconds` (histogram → p50/p95/p99)
  - `http_requests_in_progress`
  - `tasks_stored`
  - Python process metrics

  The `path` label is the route template (`/tasks/{task_id}`), so the number of time series stays bounded. The Grafana dashboard ([observability/task-api-dashboard.json](observability/task-api-dashboard.json)) is provisioned automatically.
- **Logs**: one JSON object per line on stdout, with `trace_id`, `method`, `path`, `status` and `duration_ms`. Errors also include the stack trace.
  ```json
  {"timestamp": "2026-12-19T13:12:16+0000", "level": "INFO", "service": "task-api", "message": "request completed", "trace_id": "2f17edaf271e4011c6bff724154ee850", "method": "POST", "path": "/tasks", "status": 201, "duration_ms": 18.86}
  ```
- **Tracing**: OpenTelemetry instruments every request. Custom child spans (`store.insert_task`, `store.get_task`, `store.list_tasks`) cover the data layer. Spans are exported over OTLP/HTTP to Jaeger. Every response has an `X-Trace-Id` header, and the same id is in the logs.

## 7. Security

| Check | Tool | Where |
|---|---|---|
| SAST | Bandit, Semgrep | CI job `sast` → artifact `sast-reports` |
| Dependency scan (SCA) | pip-audit, Dependabot | CI job `sast`, [`.github/dependabot.yml`](.github/dependabot.yml) |
| Dockerfile lint | hadolint | CI job `build` |
| DAST | OWASP ZAP API scan + baseline scan | CI job `deploy-and-dast` → ZAP artifacts |
| Hardening | security headers, Pydantic input validation, non-root read-only container | code, Dockerfile, k8s |

The security headers are CSP, `nosniff`, `X-Frame-Options`, CORP and `no-store`. ZAP rule configuration is in [`.zap/rules.tsv`](.zap/rules.tsv).

## 8. Evidence

All files are in [`docs/evidence/`](docs/evidence/):

| What | File |
|---|---|
| Green CI/CD pipeline (test, SAST, build, deploy, DAST) | [ci-pipeline-success.png](docs/evidence/ci-pipeline-success.png) |
| Published Docker image | [dockerhub-image.png](docs/evidence/dockerhub-image.png) |
| API running in Kubernetes (Swagger) | [swagger-create-task.png](docs/evidence/swagger-create-task.png), [swagger-list-tasks.png](docs/evidence/swagger-list-tasks.png) |
| Kubernetes resources | [k8s-resources.txt](docs/evidence/k8s-resources.txt) |
| Grafana dashboard | [grafana-dashboard.png](docs/evidence/grafana-dashboard.png) |
| Jaeger traces | [jaeger-traces.png](docs/evidence/jaeger-traces.png) |
| Metrics endpoint output | [metrics-sample.txt](docs/evidence/metrics-sample.txt) |
| Structured logs from the pod | [k8s-task-api-logs.jsonl](docs/evidence/k8s-task-api-logs.jsonl) |
| DAST: ZAP baseline scan (0 High / 0 Medium / 0 Low / 1 Info) | [zap-baseline/report.html](docs/evidence/zap-baseline/report.html), [report.md](docs/evidence/zap-baseline/report.md) |
| SAST: Bandit (0 issues), Semgrep (0 findings, 23 files) | [sast/bandit.txt](docs/evidence/sast/bandit.txt), [sast/semgrep.json](docs/evidence/sast/semgrep.json) |

## 9. Project structure

```
app/main.py                  REST API (146 lines)
tests/test_main.py           unit tests
Dockerfile, .dockerignore    container image
docker-compose.yml           local stack (API + Prometheus + Grafana + Jaeger)
observability/               Prometheus config, Grafana datasources + dashboard
k8s/                         Kubernetes manifests, kind config, port-forward script
kustomization.yaml           kustomize entry point: kubectl apply -k .
.github/workflows/ci-cd.yml  CI/CD pipeline
.github/                     Dependabot, PR template, issue template
.zap/rules.tsv               ZAP DAST rule configuration
docs/REPORT.md               final report
docs/evidence/               screenshots, logs, metrics
```
