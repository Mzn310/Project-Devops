import pytest
from fastapi.testclient import TestClient

from app.main import app, tasks

client = TestClient(app)


@pytest.fixture(autouse=True)
def clear_store():
    tasks.clear()
    yield
    tasks.clear()


def test_health():
    r = client.get("/health")
    assert r.status_code == 200
    assert r.json()["status"] == "ok"


def test_create_and_get_task():
    r = client.post("/tasks", json={"title": "Write README"})
    assert r.status_code == 201
    task = r.json()
    assert task["title"] == "Write README" and task["done"] is False
    r = client.get(f"/tasks/{task['id']}")
    assert r.status_code == 200
    assert r.json() == task


def test_list_and_filter_tasks():
    client.post("/tasks", json={"title": "a", "done": True})
    client.post("/tasks", json={"title": "b"})
    assert len(client.get("/tasks").json()) == 2
    done = client.get("/tasks", params={"done": "true"}).json()
    assert [t["title"] for t in done] == ["a"]


def test_update_task():
    task_id = client.post("/tasks", json={"title": "old"}).json()["id"]
    r = client.put(f"/tasks/{task_id}", json={"title": "new", "done": True})
    assert r.status_code == 200
    assert r.json() == {"id": task_id, "title": "new", "description": None, "done": True}


def test_delete_task():
    task_id = client.post("/tasks", json={"title": "tmp"}).json()["id"]
    assert client.delete(f"/tasks/{task_id}").status_code == 204
    assert client.get(f"/tasks/{task_id}").status_code == 404


def test_unknown_task_returns_404():
    assert client.get("/tasks/does-not-exist").status_code == 404
    assert client.put("/tasks/nope", json={"title": "x"}).status_code == 404
    assert client.delete("/tasks/nope").status_code == 404


@pytest.mark.parametrize("payload", [{}, {"title": ""}, {"title": "x" * 201}, {"title": "ok", "done": "maybe"}])
def test_validation_errors(payload):
    assert client.post("/tasks", json=payload).status_code == 422


def test_metrics_endpoint_exposes_request_metrics():
    client.get("/health")
    r = client.get("/metrics")
    assert r.status_code == 200
    assert "http_requests_total" in r.text
    assert "http_request_duration_seconds_bucket" in r.text
    assert 'path="/health"' in r.text


def test_security_headers_and_trace_id():
    r = client.get("/tasks")
    assert r.headers["X-Content-Type-Options"] == "nosniff"
    assert r.headers["X-Frame-Options"] == "DENY"
    assert "default-src 'none'" in r.headers["Content-Security-Policy"]
    assert len(r.headers["X-Trace-Id"]) == 32


def test_structured_log_is_json():
    import io
    import json

    from app.main import _handler
    buf = io.StringIO()
    old = _handler.setStream(buf)
    try:
        client.post("/tasks", json={"title": "log me"})
    finally:
        _handler.setStream(old)
    lines = [json.loads(line) for line in buf.getvalue().strip().splitlines()]
    req = [entry for entry in lines if entry["message"] == "request completed"][-1]
    assert req["method"] == "POST" and req["status"] == 201 and req["trace_id"]


def test_unhandled_error_is_logged_and_counted():
    import io
    import json

    from app.main import _handler

    @app.get("/boom")
    async def boom():
        raise RuntimeError("kaboom")

    buf = io.StringIO()
    old = _handler.setStream(buf)
    try:
        r = TestClient(app, raise_server_exceptions=False).get("/boom")
    finally:
        _handler.setStream(old)
    assert r.status_code == 500
    entry = [json.loads(line) for line in buf.getvalue().splitlines() if '"request completed"' in line][-1]
    assert entry["level"] == "ERROR" and "kaboom" in entry["exception"]
    assert 'path="/boom",status="500"' in client.get("/metrics").text


def test_tasks_stored_gauge():
    client.post("/tasks", json={"title": "count me"})
    assert "tasks_stored 1.0" in client.get("/metrics").text
