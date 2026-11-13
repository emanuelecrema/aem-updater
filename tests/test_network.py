"""Tests against real local sockets (no external network)."""

from __future__ import annotations

import socket
import subprocess
import sys
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from aem_updater.services import process_utils
from aem_updater.services.aem_process import is_aem_ready


def _serve(handler_class) -> tuple[HTTPServer, int]:
    server = HTTPServer(("127.0.0.1", 0), handler_class)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server, server.server_address[1]


class ReadyHandler(BaseHTTPRequestHandler):
    def do_GET(self):  # noqa: N802 - http.server API
        body = b'<crx><response><status code="200">ok</status></response></crx>'
        self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


class StartingHandler(ReadyHandler):
    def do_GET(self):  # noqa: N802
        self.send_response(503)
        self.end_headers()


class ResettingHandler(ReadyHandler):
    """Closes the connection without answering, like AEM while it restarts bundles."""

    def do_GET(self):  # noqa: N802
        self.close_connection = True
        self.connection.shutdown(socket.SHUT_RDWR)


@pytest.mark.parametrize(("handler", "expected"), [(ReadyHandler, True), (StartingHandler, False)])
def test_is_aem_ready(handler, expected):
    server, port = _serve(handler)
    try:
        assert is_aem_ready("127.0.0.1", port) is expected
    finally:
        server.shutdown()


def test_is_aem_ready_tolerates_dropped_connections():
    server, port = _serve(ResettingHandler)
    try:
        assert is_aem_ready("127.0.0.1", port) is False
    finally:
        server.shutdown()


def test_is_aem_ready_when_nothing_listens():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    assert is_aem_ready("127.0.0.1", port) is False
    assert process_utils.is_port_open(port) is False


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX process groups")
def test_find_and_stop_listening_process():
    child = subprocess.Popen(
        [
            sys.executable,
            "-c",
            "import socket,time;s=socket.socket();s.bind(('127.0.0.1',0));s.listen();"
            "print(s.getsockname()[1],flush=True);time.sleep(60)",
        ],
        stdout=subprocess.PIPE,
        text=True,
        start_new_session=True,
    )
    try:
        port = int(child.stdout.readline())
        assert process_utils.is_port_open(port)

        # A *client* connected to the port must never be selected for termination.
        with socket.create_connection(("127.0.0.1", port)):
            pids = process_utils.find_listening_pids(port)
        if not pids:
            pytest.skip("neither lsof nor fuser is available")
        assert pids == [child.pid]

        process_utils.free_port(port, timeout_seconds=10)
        assert child.wait(timeout=10) is not None
        assert not process_utils.is_port_open(port)
    finally:
        if child.poll() is None:
            child.kill()


def test_find_java_reports_a_clear_error(monkeypatch):
    monkeypatch.setattr(process_utils.shutil, "which", lambda name: None)
    monkeypatch.delenv("JAVA_HOME", raising=False)
    with pytest.raises(process_utils.JavaNotFoundError, match="JAVA_HOME"):
        process_utils.find_java()
