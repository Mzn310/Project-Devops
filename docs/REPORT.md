# Final Report: Task Manager API, an end-to-end DevOps project

**Repository:** github.com/Mzn310/Project-Devops · **Image:** `docker.io/mazen0740/task-api`

## 1. Architecture
The service is a **Task Manager REST API** written in Python 3.13 with FastAPI. It offers CRUD on `/tasks`, a `/health` check and a `/metrics` endpoint. The backend is one 146-line module, and Pydantic validates every input. Tasks are stored in memory to keep the code small.

At runtime four components work together, the same way in docker-compose and in Kubernetes:

- **task-api**: the API. It writes JSON logs to stdout and sends traces over OTLP/HTTP.
- **Prometheus**: scrapes `/metrics` every 5 seconds.
- **Grafana**: shows a dashboard that is provisioned automatically.
- **Jaeger**: receives and displays the traces.

The configuration in `observability/` is shared by compose and by kustomize, so both setups behave the same.

## 2. Tools
| Concern | Tools |
|---|---|
| Code and tests | FastAPI, pytest + coverage (15 tests, 99 %), flake8 |
| Version control | Git/GitHub: issues, one branch and PR per task, peer review, Dependabot PRs |
| Containers | Docker multi-stage build, docker-compose, hadolint, Docker Hub |
| CI/CD | GitHub Actions, Buildx with GHA cache, kind, kustomize |
| Observability | prometheus-client, OpenTelemetry SDK, Prometheus, Grafana, Jaeger |
| Security | Bandit, Semgrep, pip-audit, Dependabot, OWASP ZAP |

## 3. CI/CD pipeline
The pipeline runs on every pull request and on every push to `main`, in four stages:

1. **Test**: flake8, a guard that keeps the backend under 150 lines, and pytest with coverage.
2. **SAST**: Bandit (blocks on medium/high findings), Semgrep and pip-audit.
3. **Build**:
   - hadolint checks the Dockerfile
   - the image is started read-only with no capabilities, and the pipeline checks the non-root user, the `healthy` status, the CRUD endpoints and the hidden `Server` banner
   - on `main`, the image is pushed to Docker Hub as `latest` and `sha-<commit>`
4. **Deploy & DAST**:
   - creates an ephemeral kind cluster and deploys with `kubectl apply -k .`
   - waits for the four rollouts and smoke-tests the API
   - checks that Prometheus scraped metrics and Jaeger received traces
   - runs the ZAP API scan and the ZAP baseline scan against the deployed service

Every stage uploads its reports as artifacts. A full run takes about 6 minutes.

## 4. Observability
- **Metrics**:
  - request count by method, route and status
  - latency histogram (p50/p95/p99)
  - in-flight requests
  - number of stored tasks

  The route template (`/tasks/{task_id}`) is used as the label, not the raw URL, so the number of time series stays bounded.
- **Logs**: one JSON line per request (method, path, status, duration_ms, trace_id), plus business events such as created, updated, deleted and not found. Unhandled errors are logged at ERROR level with the stack trace.
- **Tracing**: OpenTelemetry creates a span for each request. Child spans (`store.insert_task`, `store.get_task`, `store.list_tasks`) show the time spent in the data layer.

The trace id appears in the logs, in the `X-Trace-Id` response header and in Jaeger. For example, the log line for `GET /docs` has trace id `a50f1c8a…`, which is the same trace shown in the Jaeger screenshot.

## 5. Security
- **SAST**: on every PR, **Bandit** scans `app/` and **Semgrep** scans the whole repository with four rule packs (python, security-audit, dockerfile, secrets). That covers code, the Dockerfile, the Kubernetes and compose YAML, and the workflow. **Latest result: 0 Bandit issues (108 lines of code scanned) and 0 Semgrep findings (23 files scanned).** Reports: `docs/evidence/sast/`.
- **Dependency scanning**:
  - the first audit found **9 known CVEs** in the starlette and opentelemetry-api versions I had pinned; I upgraded them, and pip-audit is now clean
  - Dependabot has opened about 15 update PRs so far, and each one is checked by the full pipeline before merging
- **DAST**: ZAP scans the API running in Kubernetes. The baseline scan led me to add these headers:
  - `X-Content-Type-Options`
  - `X-Frame-Options` and CSP `frame-ancestors`
  - a restrictive `Content-Security-Policy`
  - `Cross-Origin-Resource-Policy`
  - `Cache-Control: no-store`
  - removal of the `Server` banner

  The two informational rules that remain are documented in `.zap/rules.tsv`.
  **Latest ZAP baseline result (ZAP 2.17.1, against the deployed API): 0 High, 0 Medium, 0 Low, 1 Informational.** The informational alert is *Non-Storable Content* (3 instances). It comes from the `Cache-Control: no-store` header, which is intentional, so the alert is accepted. Full report: `docs/evidence/zap-baseline/`.
- **Hardening**: non-root container (UID 10001), read-only root filesystem, all Linux capabilities dropped, seccomp `RuntimeDefault`, no service-account token, resource limits, secrets only in GitHub Actions secrets.

## 6. Kubernetes setup
All resources live in the namespace `task-api`:

- the API Deployment with a ConfigMap for its environment
- readiness and liveness probes on `/health`
- a RollingUpdate strategy with `maxUnavailable: 0`, so deploys cause no downtime
- Prometheus, Grafana and Jaeger, each with its own Deployment and Service

Kustomize generates the ConfigMaps from the shared files and sets the image. CI uses that to deploy the image it has just built.

Locally, the stack runs on Docker Desktop's Kubernetes and uses the image pulled from Docker Hub. The services are reached with `k8s/port-forward.ps1`.

## 7. Lessons learned
- **Pinning without scanning is false safety.** Versions that looked recent carried 9 CVEs.
- **Some packages must move together.** Dependabot bumped the OpenTelemetry packages one at a time, and pip could not resolve them, so the three PRs failed. I upgraded them in one PR and added a Dependabot `groups` rule so it does not happen again.
- **"Cancelled" is not "failed".** With `cancel-in-progress`, merging several PRs quickly cancels the older runs on `main`. Only the last run matters.
- **NodePorts are not always on localhost.** Docker Desktop in kind mode does not publish them, so I added a port-forward script.
- **Correlation is the real value of observability.** A shared trace id turns metrics, logs and traces into one debugging workflow.
- **Ephemeral clusters make CD testable.** Deploying to kind inside CI tests the real manifests and allows DAST on every PR, at no cost.
- **Trade-off: in-memory storage.** It keeps the code small, but it prevents scaling to several replicas and loses data on restart.
- **Next steps:**
  - add PostgreSQL or Redis, then several replicas and an HPA
  - deploy to a managed cloud cluster
  - sign the image (cosign) and scan it (Trivy)
  - add Prometheus alerting rules
