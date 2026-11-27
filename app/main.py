"""Task Manager REST API with Prometheus metrics, JSON logs (trace-correlated) and OpenTelemetry tracing."""
import json
import logging
import os
import sys
import time
import uuid

from fastapi import FastAPI, HTTPException, Request, Response
from opentelemetry import trace
from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor
from prometheus_client import CONTENT_TYPE_LATEST, Counter, Gauge, Histogram, generate_latest
from pydantic import BaseModel, Field

SERVICE_NAME = os.getenv("SERVICE_NAME", "task-api")
VERSION = os.getenv("APP_VERSION", "1.0.0")

provider = TracerProvider(resource=Resource.create({"service.name": SERVICE_NAME, "service.version": VERSION}))
if os.getenv("OTEL_EXPORTER_OTLP_ENDPOINT"):
    provider.add_span_processor(BatchSpanProcessor(OTLPSpanExporter()))
trace.set_tracer_provider(provider)
tracer = trace.get_tracer(SERVICE_NAME)


def current_trace_id() -> str | None:
    ctx = trace.get_current_span().get_span_context()
    return format(ctx.trace_id, "032x") if ctx.is_valid else None


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        entry = {"timestamp": self.formatTime(record, "%Y-%m-%dT%H:%M:%S%z"), "level": record.levelname,
                 "service": SERVICE_NAME, "message": record.getMessage(), "trace_id": current_trace_id(),
                 **getattr(record, "fields", {})}
        if record.exc_info:
            entry["exception"] = self.formatException(record.exc_info)
        return json.dumps(entry)


_handler = logging.StreamHandler(sys.stdout)
_handler.setFormatter(JsonFormatter())
logging.basicConfig(level=os.getenv("LOG_LEVEL", "INFO"), handlers=[_handler], force=True)
logger = logging.getLogger(SERVICE_NAME)


def log(level: int, message: str, exc_info: bool = False, **fields) -> None:
    logger.log(level, message, exc_info=exc_info, extra={"fields": fields})


class TaskIn(BaseModel):
    title: str = Field(..., min_length=1, max_length=200)
    description: str | None = Field(None, max_length=1000)
    done: bool = False


class Task(TaskIn):
    id: str


app = FastAPI(title="Task Manager API", version=VERSION)
tasks: dict[str, Task] = {}

REQUESTS = Counter("http_requests_total", "Total HTTP requests", ["method", "path", "status"])
LATENCY = Histogram("http_request_duration_seconds", "HTTP request latency in seconds", ["method", "path"])
IN_PROGRESS = Gauge("http_requests_in_progress", "HTTP requests currently being processed")
Gauge("tasks_stored", "Number of tasks currently stored").set_function(lambda: len(tasks))

DOCS_HEADERS = {"X-Content-Type-Options": "nosniff", "X-Frame-Options": "DENY", "Cache-Control": "no-store",
                "Cross-Origin-Resource-Policy": "same-origin"}
API_HEADERS = {**DOCS_HEADERS, "Content-Security-Policy": "default-src 'none'; frame-ancestors 'none'"}


@app.middleware("http")
async def observe(request: Request, call_next):
    # Record metrics, emit one structured log line per request and add security headers.
    start, status = time.perf_counter(), 500
    with IN_PROGRESS.track_inprogress():
        try:
            response = await call_next(request)
            status = response.status_code
        finally:
            duration, route = time.perf_counter() - start, getattr(request.scope.get("route"), "path", "unmatched")
            REQUESTS.labels(request.method, route, str(status)).inc()
            LATENCY.labels(request.method, route).observe(duration)
            log(logging.ERROR if status >= 500 else logging.INFO, "request completed", sys.exc_info()[0] is not None,
                method=request.method, path=request.url.path, status=status, duration_ms=round(duration * 1000, 2))
    response.headers.update(DOCS_HEADERS if request.url.path.startswith(("/docs", "/redoc")) else API_HEADERS)
    if trace_id := current_trace_id():
        response.headers["X-Trace-Id"] = trace_id
    return response


@app.get("/health")
async def health():
    return {"status": "ok", "service": SERVICE_NAME, "version": VERSION}


@app.get("/metrics", include_in_schema=False)
async def metrics():
    return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)


@app.get("/tasks", response_model=list[Task])
async def list_tasks(done: bool | None = None):
    with tracer.start_as_current_span("store.list_tasks"):
        return [t for t in tasks.values() if done is None or t.done == done]


@app.post("/tasks", response_model=Task, status_code=201)
async def create_task(payload: TaskIn):
    task = Task(id=str(uuid.uuid4()), **payload.model_dump())
    with tracer.start_as_current_span("store.insert_task", attributes={"task.id": task.id}):
        tasks[task.id] = task
    log(logging.INFO, "task created", task_id=task.id)
    return task


@app.get("/tasks/{task_id}", response_model=Task)
async def get_task(task_id: str) -> Task:
    with tracer.start_as_current_span("store.get_task", attributes={"task.id": task_id}):
        if (task := tasks.get(task_id)) is None:
            log(logging.WARNING, "task not found", task_id=task_id)
            raise HTTPException(status_code=404, detail="Task not found")
    return task


@app.put("/tasks/{task_id}", response_model=Task)
async def update_task(task_id: str, payload: TaskIn):
    await get_task(task_id)
    tasks[task_id] = Task(id=task_id, **payload.model_dump())
    log(logging.INFO, "task updated", task_id=task_id)
    return tasks[task_id]


@app.delete("/tasks/{task_id}", status_code=204)
async def delete_task(task_id: str):
    del tasks[(await get_task(task_id)).id]
    log(logging.INFO, "task deleted", task_id=task_id)
    return Response(status_code=204)


FastAPIInstrumentor.instrument_app(app, excluded_urls="health,metrics")
