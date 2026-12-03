"""Private, pinned Laya checkpoint serving typed payment decisions on CPU."""

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
import re
from threading import BoundedSemaphore, Lock

import laya
import torch

MODEL = "convaiinnovations/laya"
REVISION = "e333cb7c823cd1787276228260f56d02fbf5180b"
QUESTIONS = {
    "screen": {
        "type": "choice",
        "instructions": "Choose clear for an ordinary payment. Choose hold for a material risk signal. A low-value or smaller-than-usual payment to a familiar recipient is normal when activity is quiet. First-time recipients alone do not prove fraud; consider the amount and activity together.",
        "criteria": {
            "clear": "An ordinary payment within the established spending range, or a low-value first payment without unusual activity.",
            "hold": "A materially unusual payment, such as a large departure from payment history, a large first payment, or a burst of unusual activity.",
        },
    },
    "final": {
        "type": "choice",
        "instructions": "Decide whether to release the reserved payment or return it to the sender. Use the recorded facts, screening signals, and typed reviewer recommendations. Agreement among reviewers and ledger balance are not independent verification of sender intent.",
        "criteria": {
            "settle": "Recorded payment behaviour provides a credible basis for this debit and resolves any material warning. All six reviews are available and a majority supports release.",
            "reverse": "Fraud concerns or unexplained anomalies remain, reviewers recommend refund, verification is missing, or any required review is unavailable.",
        },
    },
}


def serve():
    torch.set_num_threads(int(os.getenv("LAYA_THREADS", "4")))
    agent = laya.Agent(MODEL, revision=REVISION, device="cpu", compile=False)
    lock = Lock()
    slots = {stage: BoundedSemaphore() for stage in QUESTIONS}

    class Handler(BaseHTTPRequestHandler):
        timeout = 10

        def reply(self, status, value):
            payload = json.dumps(value, allow_nan=False).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

        def do_GET(self):
            if self.path != "/health":
                return self.reply(404, {"error": "Unknown endpoint"})
            self.reply(200, {"status": "ok", "model": MODEL, "revision": REVISION,
                             "engine": "laya", "version": "0.4.35", "device": "cpu"})

        def do_POST(self):
            if self.path != "/v1/decision":
                return self.reply(404, {"error": "Unknown endpoint"})
            try:
                lengths = self.headers.get_all("Content-Length", [])
                if (len(lengths) != 1 or not re.fullmatch(r"[0-9]{1,5}", lengths[0])
                        or self.headers.get("Transfer-Encoding") is not None
                        or self.headers.get_content_type() != "application/json"):
                    raise ValueError("Invalid request framing")
                size = int(lengths[0])
                if not 0 < size <= 16000:
                    raise ValueError("Invalid request length")
                data = self.rfile.read(size)
                if len(data) != size:
                    raise ValueError("Incomplete request body")
                body = json.loads(data.decode("utf-8"))
                stage, state = body["stage"], body["state"]
                if stage not in QUESTIONS or not isinstance(state, str) or not 0 < len(state) <= 10000:
                    raise ValueError("Invalid decision input")
            except TimeoutError:
                return self.reply(408, {"error": "Decision request timed out"})
            except (ValueError, KeyError, TypeError, RecursionError):
                return self.reply(400, {"error": "Invalid decision request"})
            slot = slots[stage]
            if not slot.acquire(blocking=False):
                return self.reply(503, {"error": "Decision engine busy"})
            try:
                with lock:
                    result = agent.predict(state, {"payment": QUESTIONS[stage]}, max_len=2048)
                self.reply(200, {"model": MODEL, "revision": REVISION,
                                 "answer": result["answers"]["payment"], "usage": result.get("usage", {})})
            except Exception as error:
                print("Laya inference failed:", type(error).__name__, flush=True)
                self.reply(503, {"error": "Decision inference unavailable"})
            finally:
                slot.release()

    ThreadingHTTPServer(("0.0.0.0", 8090), Handler).serve_forever()


if __name__ == "__main__":
    serve()
