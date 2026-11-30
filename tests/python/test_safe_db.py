"""`database/app.db` usado a la vez desde varios hilos (peticiones de la interfaz, copias automáticas, trabajos).

Con una conexión `sqlite3` normal compartida, 8 hilos dan cientos de «InterfaceError: bad parameter or other API misuse»
y commits perdidos (lo que vio el usuario el 2026-11-03 al consultar `/api/autosave` varias veces a la vez). Con el
candado de `SafeConnection`, ninguno, y cada ajuste queda guardado."""

import threading

from vedit_backend.events import EventHub
from vedit_backend.safe_db import SafeConnection
from vedit_backend.workspace import Workspace


def _run(threads: int, work) -> list[str]:
    errors: list[str] = []

    def guarded(i: int) -> None:
        try:
            work(i)
        except Exception as exc:  # noqa: BLE001 - se cuentan, no se ignoran
            errors.append(f"{type(exc).__name__}: {exc}")

    ts = [threading.Thread(target=guarded, args=(i,)) for i in range(threads)]
    for t in ts:
        t.start()
    for t in ts:
        t.join()
    return errors


def test_settings_and_autosave_status_from_many_threads_at_once(tmp_path):
    ws = Workspace(tmp_path / "data", EventHub(), workers=0)
    try:

        def work(i: int) -> None:
            for n in range(150):
                if n % 3 == 0:
                    ws.set_setting(f"prueba.{i}", str(n))
                elif n % 3 == 1:
                    ws.autosave.status()  # lo que pide la interfaz a menudo
                else:
                    ws.get_setting("hardware.profile")

        assert _run(8, work) == []
        assert [ws.get_setting(f"prueba.{i}") for i in range(8)] == ["147"] * 8  # ningún commit perdido
        assert isinstance(ws._index, SafeConnection)
    finally:
        ws.shutdown()


def test_a_failed_transaction_rolls_back_and_releases_the_lock(tmp_path):
    db = SafeConnection(tmp_path / "x.db")
    with db:
        db.execute("CREATE TABLE t (k TEXT PRIMARY KEY)")
    try:
        with db:
            db.execute("INSERT INTO t VALUES ('a')")
            raise RuntimeError("falla a mitad")
    except RuntimeError:
        pass
    assert db.execute("SELECT count(*) FROM t").fetchone() == (0,)  # deshecho
    # El candado quedó libre: otro hilo puede escribir.
    assert _run(1, lambda _i: db.execute("INSERT INTO t VALUES ('b')")) == []
    assert db.execute("SELECT k FROM t").fetchall() == [("b",)]
    db.close()
