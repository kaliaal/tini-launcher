#!/usr/bin/env python3
"""Run the compatibility API on your own machine, with no AWS account.

The real Lambda handlers run behind a tiny HTTP server, and moto stands in
for DynamoDB and S3 in memory. Point the launcher at it to try the whole
loop (launch -> report -> diagnosis -> community preset) before deploying:

    pip install -r cloud/requirements-dev.txt
    python3 cloud/local_server.py            # http://127.0.0.1:8787
    # Settings: API URL = http://127.0.0.1:8787, both sharing boxes ticked

Data disappears when the server stops.
"""

from __future__ import annotations

import json
import os
import re
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

sys.path.insert(0, str(Path(__file__).resolve().parent / "lambda"))

PRESET_RE = re.compile(r"^/v1/presets/([^/]+)$")
DIAG_RE = re.compile(r"^/v1/diagnoses/([^/]+)$")


def _make_handler():
    from compat import handlers

    class Handler(BaseHTTPRequestHandler):
        def _reply(self, res: dict) -> None:
            body = res["body"].encode()
            self.send_response(res["statusCode"])
            self.send_header("content-type", "application/json")
            self.send_header("content-length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_POST(self):
            if urlparse(self.path).path != "/v1/reports":
                return self._reply({"statusCode": 404, "body": '{"error":"not found"}'})
            length = int(self.headers.get("content-length") or 0)
            raw = self.rfile.read(min(length, 1_000_000)).decode("utf-8", errors="replace")
            self._reply(handlers.ingest({"body": raw}))

        def do_GET(self):
            url = urlparse(self.path)
            d = DIAG_RE.match(url.path)
            if d:  # AI diagnosis is off locally, so this is always a 404
                return self._reply(handlers.get_diagnosis({"pathParameters": {"signature": d.group(1)}}))
            m = PRESET_RE.match(url.path)
            if not m:
                return self._reply({"statusCode": 404, "body": '{"error":"not found"}'})
            qs = {k: v[0] for k, v in parse_qs(url.query).items()}
            self._reply(handlers.presets({"pathParameters": {"game": m.group(1)},
                                          "queryStringParameters": qs}))

        def log_message(self, fmt, *args):
            if os.environ.get("LOCAL_SERVER_QUIET") != "1":
                super().log_message(fmt, *args)

    return Handler


def create_resources() -> None:
    import boto3

    boto3.client("dynamodb").create_table(
        TableName=os.environ["TABLE_NAME"],
        KeySchema=[{"AttributeName": "pk", "KeyType": "HASH"},
                   {"AttributeName": "sk", "KeyType": "RANGE"}],
        AttributeDefinitions=[{"AttributeName": "pk", "AttributeType": "S"},
                              {"AttributeName": "sk", "AttributeType": "S"}],
        BillingMode="PAY_PER_REQUEST",
    )
    boto3.client("s3").create_bucket(Bucket=os.environ["BUCKET_NAME"])


def serve(port: int = 8787) -> ThreadingHTTPServer:
    """Start the server on a background thread (inside an active mock_aws)."""
    server = ThreadingHTTPServer(("127.0.0.1", port), _make_handler())
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


def main() -> None:
    from moto import mock_aws

    for key, val in {"AWS_ACCESS_KEY_ID": "local", "AWS_SECRET_ACCESS_KEY": "local",
                     "AWS_DEFAULT_REGION": "us-east-1", "TABLE_NAME": "compat",
                     "BUCKET_NAME": "reports"}.items():
        os.environ[key] = val  # always fake: this server never talks to AWS
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8787
    with mock_aws():
        create_resources()
        server = serve(port)
        print(f"tini compat API (local, in-memory) on http://127.0.0.1:{port}  Ctrl+C to stop")
        try:
            threading.Event().wait()
        except KeyboardInterrupt:
            server.shutdown()


if __name__ == "__main__":
    main()
