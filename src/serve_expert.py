"""Serve read-only expert retrieval to local RAG and LLM clients."""

import argparse
from contextlib import closing
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import sqlite3

from retrieve_evidence import expert_request

DEFAULT_DB = Path(__file__).resolve().parents[1] / "output/db/fertilizer_handbook.sqlite"
MAX_REQUEST_BYTES = 65536


def make_server(path, port):
    database_uri = path.resolve().as_uri() + "?mode=ro"
    with closing(sqlite3.connect(database_uri, uri=True)) as db:
        db.execute("SELECT corpus_revision FROM rag_metadata").fetchone()

    class Handler(BaseHTTPRequestHandler):
        def send_json(self, status, payload):
            body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def do_POST(self):
            if self.path != "/v1/retrieve":
                return self.send_json(404, {"error": "unknown endpoint"})
            if self.headers.get_content_type() != "application/json":
                return self.send_json(415, {"error": "expected application/json"})
            try:
                length = int(self.headers.get("Content-Length", "0"))
            except ValueError:
                return self.send_json(400, {"error": "invalid Content-Length"})
            if not 0 < length <= MAX_REQUEST_BYTES:
                return self.send_json(413, {"error": "request size outside allowed range"})
            self.connection.settimeout(10)
            try:
                request = json.loads(self.rfile.read(length))
                with closing(sqlite3.connect(database_uri, uri=True)) as db:
                    result = expert_request(db, request)
            except TimeoutError:
                return self.send_json(408, {"error": "request timed out"})
            except (ValueError, OverflowError) as exc:
                return self.send_json(400, {"error": str(exc)})
            except sqlite3.Error:
                return self.send_json(503, {"error": "database unavailable"})
            return self.send_json(200, result)

    return ThreadingHTTPServer(("127.0.0.1", port), Handler)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path, default=DEFAULT_DB)
    parser.add_argument("--port", type=int, default=8765)
    args = parser.parse_args()
    with make_server(args.db, args.port) as server:
        print(f"Expert retrieval: http://127.0.0.1:{server.server_port}/v1/retrieve", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
