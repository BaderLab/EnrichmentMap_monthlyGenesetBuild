"""Fake UniProt ID-mapping service (HTTPS) for the issue #37-#41 fixtures.

Same API shape as rest.uniprot.org/idmapping and as FakeUniprot in
GeneSetTools/tests/java/GenesetToolsTests.java: POST /idmapping/run -> jobId,
GET /idmapping/status/<id>, GET /idmapping/results/<id> (400 per page, 'link' header).
Each id maps to MAPPED_<id>. Every request is logged as one JSON line.

  fake_uniprot_https.py --port 443 --cert C --key K --mode MODE --log LOG

MODE  ok         status RUNNING once, then FINISHED
      running    status RUNNING forever (a stuck job)
      run_500    POST /run answers HTTP 500
      status_err status answers jobStatus ERROR
      run_hang   POST /run never answers (dropped connection)
"""
import argparse
import json
import ssl
import threading
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

A = None
LOCK = threading.Lock()
JOBS, CHECKS = {}, {}


def log(rec):
    rec["t"] = time.time()
    with LOCK, open(A.log, "a") as fh:
        fh.write(json.dumps(rec) + "\n")


class H(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *a):
        pass

    def send(self, code, obj, extra=None):
        b = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(b)))
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(b)

    def do_POST(self):
        body = self.rfile.read(int(self.headers.get("Content-Length", 0))).decode()
        form = {k: v[0] for k, v in urllib.parse.parse_qs(body, keep_blank_values=True).items()}
        ids = [i for i in form.get("ids", "").split(",") if i]
        log({"req": "run", "from": form.get("from"), "to": form.get("to"), "taxId": form.get("taxId"),
             "n_ids": len(ids), "ids": ids})
        if A.mode == "run_hang":
            time.sleep(3600)
            return
        if A.mode == "run_500":
            self.send(500, {"messages": ["Internal server error"]})
            return
        with LOCK:
            jid = "job%d" % (len(JOBS) + 1)
            JOBS[jid] = ids
        self.send(200, {"jobId": jid})

    def do_GET(self):
        u = urllib.parse.urlparse(self.path)
        if u.path.startswith("/idmapping/status/"):
            jid = u.path.rsplit("/", 1)[1]
            with LOCK:
                CHECKS[jid] = CHECKS.get(jid, 0) + 1
                n = CHECKS[jid]
            log({"req": "status", "job": jid, "check": n})
            if A.mode == "status_err":
                self.send(200, {"jobStatus": "ERROR", "errors": [{"code": 50, "message": "Internal server error."}]})
            elif A.mode == "running" or n == 1:
                self.send(200, {"jobStatus": "RUNNING"})
            else:
                self.send(200, {"jobStatus": "FINISHED"})
        elif u.path.startswith("/idmapping/results/"):
            jid = u.path.rsplit("/", 1)[1]
            q = urllib.parse.parse_qs(u.query)
            cur = int(q.get("cursor", ["0"])[0])
            ids = JOBS.get(jid, [])
            end = min(cur + 400, len(ids))
            log({"req": "results", "job": jid, "cursor": cur, "known_job": jid in JOBS})
            extra = {}
            if end < len(ids):
                extra["link"] = '<https://rest.uniprot.org/idmapping/results/%s?cursor=%d>; rel="next"' % (jid, end)
            self.send(200, {"results": [{"from": i, "to": "MAPPED_" + i} for i in ids[cur:end]]}, extra)
        else:
            self.send(404, {"messages": ["not found"]})


def main():
    global A
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=443)
    ap.add_argument("--cert", required=True)
    ap.add_argument("--key", required=True)
    ap.add_argument("--mode", default="ok")
    ap.add_argument("--log", required=True)
    A = ap.parse_args()
    srv = ThreadingHTTPServer(("127.0.0.1", A.port), H)
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.load_cert_chain(A.cert, A.key)
    srv.socket = ctx.wrap_socket(srv.socket, server_side=True)
    srv.serve_forever()


if __name__ == "__main__":
    main()
