"""Playwright smoke test: seed the test database, serve the app, log in as each role,
open every page and fail on any console error, page error, HTTP error or mobile overflow."""
import os
import threading

import pytest

os.environ.setdefault("LEDGER_GAP_GRACE", "0.5")

pytest.importorskip("playwright")

from werkzeug.serving import make_server  # noqa: E402

from app import create_app, db  # noqa: E402
from tests.conftest import rebuild  # noqa: E402

pytestmark = pytest.mark.browser


@pytest.fixture(scope="module")
def live_server():
    rebuild()
    from scripts import seed
    seed.main()
    from scripts.lab import ensure_sandbox
    ensure_sandbox(say=lambda *a, **k: None)
    db.reset_clients()
    server = make_server("127.0.0.1", 0, create_app(), threaded=True)
    t = threading.Thread(target=server.serve_forever, daemon=True)
    t.start()
    yield f"http://127.0.0.1:{server.server_port}"
    server.shutdown()


def test_every_role_every_page(live_server):
    from tests.browser_tour import tour
    problems = tour(live_server, shots=None, log=lambda *a: None)
    assert problems == []
