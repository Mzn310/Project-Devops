# Speaker notes: Task Manager API: DevOps Project

About 10 minutes, 12 slides.

## Slide 1: Task Manager API

Hello. My project is a small REST API for managing tasks, and everything a team needs around it: a CI/CD pipeline, a Docker image, a Kubernetes deployment, observability and security scans. In about ten minutes I will show what I built, how a change travels from an issue to the cluster, how I watch and secure the running service, what I learned, and then a short live demo.

## Slide 2: A task API in 146 lines, with 99 % test coverage

The backend is one Python file of 146 lines, written with FastAPI. It has full create, read, update and delete on tasks, a health check that Kubernetes uses for its probes, and a metrics endpoint for Prometheus. Pydantic validates every input, so a bad request gets a 422 and a missing task gets a 404. There are 15 unit tests with 99 percent coverage, and the pipeline checks that the file stays under 150 lines. Tasks are kept in memory, which keeps the code small; I come back to that trade-off at the end.

## Slide 3: From pull request to a watched cluster

Here is how the parts fit. A developer pushes a branch and opens a pull request. GitHub Actions tests and scans the code, builds the image and pushes it to Docker Hub, then deploys it to a temporary Kubernetes cluster and attacks it with OWASP ZAP. Inside the namespace, the API sends traces to Jaeger, Prometheus scrapes its metrics every five seconds, Grafana shows them on a dashboard, and every request writes a JSON log line with its trace id. The same configuration files drive docker-compose and Kubernetes, so the stack behaves the same on my laptop and in the cluster.

## Slide 4: Each task went through an issue, a branch and a reviewed pull request

I split the project into seven GitHub issues, one per deliverable. For each one I opened a branch, for example feat/k8s-dockerhub for the Kubernetes work, and a pull request that says “Closes” and the issue number. The pipeline has to pass before anything is merged. Dependabot also opened about fifteen update pull requests, and each one went through the same pipeline. For the peer review, [classmate] reviewed my pull request and I reviewed theirs; my comments focused on [what you commented on].

## Slide 5: One pipeline checks and ships every change

The pipeline runs on every pull request and every push to main, and a full run takes about six minutes. First it lints and runs the tests. In parallel, the security job runs Bandit, Semgrep and pip-audit. Then it builds the image, starts it with a read-only filesystem and no privileges, and checks that it is healthy before it pushes to Docker Hub. Finally it creates a temporary Kubernetes cluster with kind, deploys the real manifests, smoke-tests the API and runs the OWASP ZAP scans against it. Every stage saves its reports as artifacts, which is my evidence.

## Slide 6: The image is small, non-root and tested before it is pushed

The Dockerfile uses a multi-stage build: one stage installs the dependencies, and the final image only copies what it needs. The result is 56 megabytes compressed. It runs as a non-root user, and in CI I start it with a read-only filesystem and no Linux capabilities, then check the health endpoint, the API and the metrics before anything is pushed. The pipeline publishes two tags on Docker Hub: latest, and one per commit so every deploy can be traced back. For local work, docker-compose starts the API together with Prometheus, Grafana and Jaeger.

## Slide 7: One command deploys the whole stack

Everything deploys with one command, kubectl apply -k, into its own namespace: the API, Prometheus, Grafana and Jaeger. Kustomize builds the configuration from the same files docker-compose uses, so there is one source of truth. The API has readiness and liveness probes, resource limits, and a rolling update that never takes the old pod down before the new one is ready. The pods run as non-root with a read-only filesystem. On my laptop this runs on Docker Desktop’s Kubernetes, which pulls the image from Docker Hub. Docker Desktop does not open NodePorts to Windows, so I wrote a small port-forward script.

## Slide 8: Three signals show what the API is doing

For observability I have three signals. Metrics: the API counts requests by route and status and measures latency, and Prometheus scrapes them every five seconds. The labels use the route template, not the real URL, so each task id does not create a new time series. Grafana loads this dashboard automatically: here you see the request rate, the latency percentiles and the status codes. Logs: every request writes one JSON line with its trace id. Traces: OpenTelemetry records each request and the data-store steps inside it, and sends them to Jaeger.

## Slide 9: One trace id links a log line to its trace

This is the part I like most. The log line on the left comes from the pod, and its trace id starts with a50f1c8a. In Jaeger, on the right, the GET /docs trace has the same id. The API also returns the id in a response header. So when a user reports a slow or failed request, I can go from the response, to the log line, to the full trace, in a few seconds. That is what makes three separate signals useful together.

## Slide 10: The latest scans found no High, Medium or Low issues

Security runs on every pull request. For static analysis, Bandit scans the Python code and Semgrep scans the whole repository, including the Dockerfile and the Kubernetes files. pip-audit checks the dependencies for known vulnerabilities. For dynamic analysis, OWASP ZAP attacks the API while it runs in Kubernetes. The latest results are zero High, Medium or Low issues everywhere. ZAP reports one informational alert: responses are not cacheable, which is on purpose because the API sends no-store. Earlier ZAP runs made me add the security headers you see at the bottom.

## Slide 11: Four lessons I will keep

Four lessons. First, pinning versions is not enough: my first versions looked recent but had nine known vulnerabilities, and only pip-audit showed it. Second, Dependabot updated the three OpenTelemetry packages separately, and all three pull requests failed because those packages must have the same version; I upgraded them together and told Dependabot to group them. Third, when I merged several pull requests quickly, older runs were cancelled, not failed. Fourth, deploying to a real cluster inside CI catches mistakes in the manifests and lets me run the security scan on every change. The main limit today is in-memory storage: with a database, the API could run several replicas.

## Slide 12: Follow one request through the whole stack

Before the presentation:
- Start Docker Desktop and check Kubernetes is running
- Run: kubectl apply -k .
- Run: powershell -ExecutionPolicy Bypass -File k8s\port-forward.ps1
- Open the four tabs: localhost:8000/docs, localhost:3000, localhost:16686, and a terminal

During the demo:
1. In Swagger, POST /tasks with a title, then show the 201 response and its x-trace-id header
2. In Grafana, Task API - Overview: the POST /tasks line and Tasks stored go up
3. In Jaeger, paste the trace id in Lookup by Trace ID and open the store.insert_task span
4. In the terminal: kubectl -n task-api logs deploy/task-api | findstr <first 8 characters of the id>

If the live demo fails, show slides 8 and 9 instead.
