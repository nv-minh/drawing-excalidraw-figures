import functools
import http.server
import pathlib
import sys
import threading

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]
# ve.py tự thêm engine/ vào sys.path khi import, nhưng import theme trực tiếp
# (không qua ve) cũng cần đường dẫn này.
for p in (str(ROOT / 'scripts'), str(ROOT / 'engine')):
    if p not in sys.path:
        sys.path.insert(0, p)


@pytest.fixture(scope='session')
def docs_url():
    """The landing page on a local server. The default queue of 5 connections resets some of the requests of one page load."""
    quiet = type('Quiet', (http.server.SimpleHTTPRequestHandler,), {'log_message': lambda *a: None})
    server_class = type('Server', (http.server.ThreadingHTTPServer,), {'request_queue_size': 128})
    with server_class(('127.0.0.1', 0), functools.partial(quiet, directory=str(ROOT / 'docs'))) as server:
        threading.Thread(target=server.serve_forever, daemon=True).start()
        yield f'http://127.0.0.1:{server.server_port}/index.html'
        server.shutdown()
