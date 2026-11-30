"""Cola de trabajos: progreso, cancelación, errores, recursos y recuperación."""

import subprocess
import sys
import threading
import time

import pytest

from vedit_backend.jobs.queue import JobQueue, JobType
from vedit_core.errors import VeditError
from vedit_core.schemas import validate


def _quick(ctx, params):
    for i in range(5):
        ctx.progress((i + 1) / 5, f"paso {i + 1}")
    return {"value": params["x"] * 2}


def _slow(ctx, params):
    for i in range(200):
        time.sleep(0.02)
        ctx.progress(i / 200)
    return {}


def _subprocess(ctx, params):
    proc = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"])
    ctx.on_process(proc)
    proc.wait()
    ctx.check()
    return {}


def _fails(ctx, params):
    raise VeditError("x.bad", "Mensaje para el usuario", "detalle técnico")


def _crashes(ctx, params):
    raise RuntimeError("bug interno")


TYPES = {
    "quick": JobType(_quick),
    "slow": JobType(_slow, resumable=True),
    "proc": JobType(_subprocess),
    "fails": JobType(_fails),
    "crashes": JobType(_crashes),
}


@pytest.fixture
def queue(tmp_path):
    events = []
    q = JobQueue(tmp_path / "jobs.db", TYPES, listener=events.append)
    q.events = events
    yield q
    q.shutdown()


def test_job_completes_with_progress_and_result(queue):
    job = queue.submit("quick", {"x": 21})
    done = queue.wait(job["id"])
    assert done["status"] == "done" and done["result"] == {"value": 42} and done["progress"] == 1.0
    validate("job", done)
    progresses = [e["progress"] for e in queue.events if e["id"] == job["id"]]
    assert progresses == sorted(progresses)
    assert {"queued", "running", "done"} <= {e["status"] for e in queue.events}


def test_failure_has_user_message(queue):
    failed = queue.wait(queue.submit("fails", {})["id"])
    assert failed["status"] == "failed"
    assert failed["error"] == {"code": "x.bad", "user_message": "Mensaje para el usuario", "detail": "detalle técnico"}
    crashed = queue.wait(queue.submit("crashes", {})["id"])
    assert crashed["error"]["code"] == "job.crashed" and "bug interno" in crashed["error"]["detail"]


def test_cancel_running_kills_subprocess(queue):
    job = queue.submit("proc", {})
    deadline = time.monotonic() + 10
    while queue.get(job["id"])["status"] != "running" and time.monotonic() < deadline:
        time.sleep(0.05)
    t0 = time.monotonic()
    queue.cancel(job["id"])
    done = queue.wait(job["id"], timeout=10)
    assert done["status"] == "cancelled"
    assert time.monotonic() - t0 < 5, "la cancelación debe ser inmediata, no esperar al subproceso"


def test_cancel_queued(tmp_path):
    q = JobQueue(tmp_path / "j.db", TYPES, capacity={"cpu_heavy": 1}, workers=1)
    try:
        first = q.submit("slow", {}, resources={"cpu_heavy": 1})
        second = q.submit("slow", {}, resources={"cpu_heavy": 1})
        assert q.cancel(second["id"])["status"] == "cancelled"
        q.cancel(first["id"])
        assert q.wait(first["id"])["status"] == "cancelled"
    finally:
        q.shutdown()


def test_resource_limit_serializes_jobs(tmp_path):
    active, peak = [0], [0]
    lock = threading.Lock()

    def tracked(ctx, params):
        with lock:
            active[0] += 1
            peak[0] = max(peak[0], active[0])
        time.sleep(0.2)
        with lock:
            active[0] -= 1
        return {}

    q = JobQueue(tmp_path / "j.db", {"t": JobType(tracked)}, capacity={"gpu": 1}, workers=4)
    try:
        ids = [q.submit("t", {}, resources={"gpu": 1})["id"] for _ in range(4)]
        for i in ids:
            assert q.wait(i)["status"] == "done"
        assert peak[0] == 1
    finally:
        q.shutdown()


def test_duplicate_cache_key_not_resubmitted(queue):
    a = queue.submit("slow", {}, cache_key="same")
    b = queue.submit("slow", {}, cache_key="same")
    assert a["id"] == b["id"]
    queue.cancel(a["id"])


def test_recovery_after_crash(tmp_path):
    db = tmp_path / "j.db"
    q = JobQueue(db, TYPES, workers=0)  # sin workers: los trabajos se quedan como estaban
    resumable = q.submit("slow", {})
    not_resumable = q.submit("quick", {"x": 1})
    queued = q.submit("quick", {"x": 2})
    queued_resumable = q.submit("slow", {"n": 2})
    # Simula un cierre brusco con dos trabajos en ejecución.
    for job in (resumable, not_resumable):
        job["status"] = "running"
        q._save(job)
    q._db.close()

    q2 = JobQueue(db, TYPES, workers=2)
    try:
        assert q2.wait(resumable["id"], timeout=20)["status"] == "done"
        interrupted = q2.get(not_resumable["id"])
        assert interrupted["status"] == "failed" and interrupted["error"]["code"] == "job.interrupted"
        # Lo que esperaba en la cola no se lanza solo al abrir la app (una exportación de horas, p. ej.), salvo lo
        # reanudable (miniaturas, formas de onda, proxys, descargas).
        stale = q2.get(queued["id"])
        assert stale["status"] == "cancelled" and "se cerró antes" in stale["message"] and stale["result"] is None
        assert q2.wait(queued_resumable["id"], timeout=20)["status"] == "done"
    finally:
        q2.shutdown()


def test_unknown_type_rejected(queue):
    with pytest.raises(VeditError):
        queue.submit("nope", {})


# ---- Reintentar (etapa 1 del plan A–H) ------------------------------------------------------------------------------
def _retry_queue(tmp_path, calls: list, *, guard_ok=True):
    """Cola con un tipo reintentable que, como los servicios, vuelve a pedir el trabajo por `submit`."""
    holder: dict = {}

    def again(job):
        calls.append(job["id"])
        return holder["q"].submit("retryable", job["params"], resources=job["resources"], label=job["params"].get("label"))

    types = {**TYPES, "retryable": JobType(_fails, retry=again)}
    events: list = []
    q = JobQueue(tmp_path / "r.db", types, listener=events.append)
    q.events = events
    holder["q"] = q
    return q


def test_submitted_jobs_say_if_they_can_be_retried(tmp_path):
    q = _retry_queue(tmp_path, [])
    try:
        assert q.submit("retryable", {})["retryable"] is True
        assert q.submit("quick", {"x": 1})["retryable"] is False
    finally:
        q.shutdown()


def test_retry_creates_a_new_job_and_links_both(tmp_path):
    calls: list = []
    q = _retry_queue(tmp_path, calls)
    try:
        failed = q.wait(q.submit("retryable", {"n": 7}, resources={"cpu_heavy": 1}, label="Mi tarea")["id"])
        assert failed["status"] == "failed"
        new = q.retry(failed["id"])
        assert new["id"] != failed["id"] and new["retry_of"] == failed["id"]
        assert new["params"]["n"] == 7 and new["resources"] == {"cpu_heavy": 1} and new["params"]["label"] == "Mi tarea"
        old = q.get(failed["id"])
        assert old["retried_by"] == new["id"]
        # el original solo gana el enlace: estado, error y fechas siguen igual
        assert {k: v for k, v in old.items() if k != "retried_by"} == failed
        validate("job", q.wait(new["id"]))
        validate("job", old)
        # se avisa a la interfaz de los dos cambios
        linked = {e["id"] for e in q.events if e.get("retry_of") or e.get("retried_by")}
        assert {new["id"], old["id"]} <= linked
        with pytest.raises(VeditError) as again:
            q.retry(failed["id"])
        assert again.value.code == "job.already_retried"
        assert calls == [failed["id"]]
    finally:
        q.shutdown()


def test_retry_rules(tmp_path):
    calls: list = []
    q = _retry_queue(tmp_path, calls)
    try:
        with pytest.raises(VeditError) as e:
            q.retry("no-existe")
        assert e.value.code == "job.unknown"
        not_retryable = q.wait(q.submit("fails", {})["id"])
        with pytest.raises(VeditError) as e:
            q.retry(not_retryable["id"])
        assert e.value.code == "job.not_retryable"
        done = q.wait(q.submit("quick", {"x": 1})["id"])
        with pytest.raises(VeditError) as e:
            q.retry(done["id"])
        assert e.value.code == "job.not_retryable"
        assert calls == []
    finally:
        q.shutdown()


def test_retry_only_failed_or_cancelled(tmp_path):
    """Una tarea en cola, en marcha o terminada bien no se reintenta."""
    calls: list = []
    types = {"slow_retry": JobType(_slow, retry=lambda job: calls.append(job) or {})}
    q = JobQueue(tmp_path / "s.db", types, capacity={"cpu_heavy": 1}, workers=1)
    try:
        running = q.submit("slow_retry", {}, resources={"cpu_heavy": 1})
        queued = q.submit("slow_retry", {}, resources={"cpu_heavy": 1})
        for job in (running, queued):
            with pytest.raises(VeditError) as e:
                q.retry(job["id"])
            assert e.value.code == "job.not_finished"
        q.cancel(queued["id"])
        q.cancel(running["id"])
        assert q.wait(running["id"])["status"] == "cancelled"
        assert calls == []
    finally:
        q.shutdown()


def test_retry_guard_and_service_errors_leave_everything_as_it_was(tmp_path):
    def refuse(_job):
        raise VeditError("job.other_project", "Esa tarea es de otro proyecto.")

    def broken(_job):
        raise VeditError("media.changed", "El archivo cambió.")

    q = JobQueue(tmp_path / "g.db", {"a": JobType(_fails, retry=broken)})
    try:
        failed = q.wait(q.submit("a", {})["id"])
        before = len(q.list())
        for guard, code in ((refuse, "job.other_project"), (None, "media.changed")):
            with pytest.raises(VeditError) as e:
                q.retry(failed["id"], guard=guard)
            assert e.value.code == code
        assert len(q.list()) == before and "retried_by" not in q.get(failed["id"])
    finally:
        q.shutdown()


def test_two_retries_at_once_create_a_single_job(tmp_path):
    """Dos clics seguidos (o dos ventanas) no crean dos trabajos."""
    gate = threading.Event()
    holder: dict = {}

    def again(job):
        gate.wait(2)  # el primero espera dentro del reintento mientras llega el segundo
        return holder["q"].submit("a", {})

    q = JobQueue(tmp_path / "c.db", {"a": JobType(_fails, retry=again)})
    holder["q"] = q
    try:
        failed = q.wait(q.submit("a", {})["id"])
        results: list = []

        def click():
            try:
                results.append(q.retry(failed["id"])["id"])
            except VeditError as exc:
                results.append(exc.code)

        threads = [threading.Thread(target=click) for _ in range(2)]
        for t in threads:
            t.start()
        time.sleep(0.2)
        gate.set()
        for t in threads:
            t.join(5)
        assert len(results) == 2 and results.count("job.already_retried") == 1
        assert sum(1 for j in q.list() if j.get("retry_of") == failed["id"]) == 1
    finally:
        q.shutdown()


def test_retry_does_not_tag_a_duplicate_that_was_already_pending(tmp_path):
    """Si el servicio devuelve un trabajo igual que ya estaba en cola (misma clave de caché), no se marca como
    reintento ni se enlaza: no es una tarea nueva."""
    holder: dict = {}
    q = JobQueue(
        tmp_path / "d.db",
        {"a": JobType(_fails, retry=lambda job: holder["q"].submit("s", {}, cache_key="k")), "s": JobType(_slow)},
        capacity={"cpu_heavy": 1},
        workers=1,
    )
    holder["q"] = q
    try:
        failed = q.wait(q.submit("a", {})["id"])
        pending = q.submit("s", {}, cache_key="k")
        same = q.retry(failed["id"])
        assert same["id"] == pending["id"] and "retry_of" not in q.get(pending["id"])
        assert "retried_by" not in q.get(failed["id"])
        q.cancel(pending["id"])
    finally:
        q.shutdown()
