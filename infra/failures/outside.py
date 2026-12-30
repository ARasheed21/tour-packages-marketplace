"""Everything outside of the API, for the failure tests: Paymob, two email services, the AI, the
exchange rate and the photo storage. It keeps a record of what it was asked, which is the only
proof of what really happened on the other side.

HTTPS on 443 for the API, under each service's own name. On 8080 the tests read the record and
decide what goes wrong next (`/lab/...`)."""

import hashlib
import hmac
import json
import ssl
import threading
import time
from collections import defaultdict
from email import message_from_bytes
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit

HMAC_SECRET = b"the-signature-of-the-lab"
LOCK = threading.RLock()
ORDERS: dict[int, dict] = {}
TRANSACTIONS: dict[int, dict] = {}
EMAILS: list[dict] = []
FILES: dict[str, tuple[bytes, str]] = {}
ASKED: dict[str, int] = defaultdict(int)  # how often, for each call
# What happens after the next such call has done its work: the answer comes late, or never.
NEXT: dict[str, float] = {}
NUMBERS = iter(range(1_000_001, 9_999_999))

SIGNED = (
    "amount_cents", "created_at", "currency", "error_occured", "has_parent_transaction", "id",
    "integration_id", "is_3d_secure", "is_auth", "is_capture", "is_refunded",
    "is_standalone_payment", "is_voided", "order", "owner", "pending",
)  # fmt: skip


def transaction(order: int, amount: int, **more: object) -> dict:
    made = {
        "id": next(NUMBERS), "order": order, "amount_cents": amount, "currency": "EGP",
        "integration_id": 6741, "success": True, "pending": False, "error_occured": False,
        "has_parent_transaction": False, "is_3d_secure": True, "is_auth": False,
        "is_capture": False, "is_refunded": False, "is_standalone_payment": True,
        "is_voided": False, "owner": 1, "created_at": "2026-12-30T10:00:00.000000",
        "is_live": False, "refunded_amount_cents": 0,
        "source_data": {"pan": "2346", "sub_type": "MasterCard", "type": "card"},
    } | more  # fmt: skip
    TRANSACTIONS[made["id"]] = made
    return made


def message(paid: dict) -> dict:
    """What Paymob sends for a transaction, and its signature."""

    def text(value: object) -> str:
        return str(value).lower() if isinstance(value, bool) else str(value)

    source = paid["source_data"]
    signed = "".join(text(paid[name]) for name in SIGNED)
    signed += source["pan"] + source["sub_type"] + source["type"] + text(paid["success"])
    signature = hmac.new(HMAC_SECRET, signed.encode(), hashlib.sha512).hexdigest()
    body = {"type": "TRANSACTION", "obj": paid | {"order": {"id": paid["order"]}}}
    return {"body": body, "hmac": signature, "transaction": paid["id"]}


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def handle_one_request(self) -> None:
        try:
            super().handle_one_request()
        except (ConnectionError, ssl.SSLError):
            self.close_connection = True

    def body(self) -> bytes:
        return self.rfile.read(int(self.headers.get("Content-Length") or 0))

    def answer(self, content: object, status: int = 200) -> None:
        self.send(json.dumps(content).encode(), status, "application/json")

    def send(self, body: bytes, status: int, kind: str, length: int | None = None) -> None:
        self.send_response(status)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body) if length is None else length))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *_: object) -> None: ...


class Outside(Handler):
    def do(self) -> None:
        host = (self.headers.get("Host") or "").split(":")[0]
        path, body = urlsplit(self.path).path, self.body()
        services = {
            "accept.paymob.com": self.paymob, "script.google.com": self.email,
            "api.mailjet.com": self.email, "api.cloudflare.com": self.ai,
            "open.er-api.com": self.rate, "storage.lab": self.storage,
        }  # fmt: skip
        services[host](path, body)

    do_GET = do_POST = do_PUT = do_DELETE = do_HEAD = do

    def done(self, call: str) -> bool:
        """After the work. Whether to answer: a test may have asked for silence instead."""
        with LOCK:
            ASKED[call] += 1
            seconds = NEXT.pop(call, None)
        if seconds is None:
            return True
        time.sleep(seconds)
        self.close_connection = True
        return False

    def paymob(self, path: str, body: bytes) -> None:
        given = json.loads(body) if body else {}
        if path == "/api/auth/tokens":
            return self.answer({"token": "lab"})
        if path == "/v1/intention/":
            with LOCK:
                order = next(NUMBERS)
                ORDERS[order] = {
                    "amount": given["amount"],
                    "reference": given["special_reference"],
                }
            if self.done("intention"):
                self.answer({"intention_order_id": order, "client_secret": f"secret-{order}"})
        elif path == "/api/ecommerce/orders/transaction_inquiry":
            with LOCK:
                order = int(given["order_id"])
                found = [t for t in TRANSACTIONS.values() if t["order"] == order]
                payments = [t for t in found if not t["has_parent_transaction"]]
            if self.done("inquiry"):
                self.answer(payments[-1]) if payments else self.answer({"detail": "no"}, 404)
        elif path == "/api/acceptance/void_refund/refund":
            with LOCK:
                paid = TRANSACTIONS[int(given["transaction_id"])]
                amount = int(given["amount_cents"])
                if paid["refunded_amount_cents"] + amount > paid["amount_cents"]:
                    return self.answer({"message": "more than was paid"}, 400)
                paid["refunded_amount_cents"] += amount
                paid["is_refunded"] = True
                back = transaction(paid["order"], amount, has_parent_transaction=True)
            if self.done("refund"):
                self.answer(back)
        else:
            with LOCK:
                found = TRANSACTIONS.get(int(path.rsplit("/", 1)[1]))
            if self.done("transaction"):
                self.answer(found) if found else self.answer({"detail": "no"}, 404)

    def email(self, path: str, body: bytes) -> None:
        given = json.loads(body)
        if "Messages" in given:
            sent = given["Messages"][0]
            entry = {"to": sent["To"][0]["Email"], "subject": sent["Subject"]}
            entry |= {"body": sent["TextPart"], "by": "mailjet"}
            reply: dict = {"Messages": [{"Status": "success", "To": [{"MessageID": 1}]}]}
        else:
            entry = {name: given[name] for name in ("to", "subject", "body")} | {"by": "gmail"}
            reply = {"ok": True}
        with LOCK:
            EMAILS.append(entry)
        if self.done("email"):
            self.answer(reply)

    def ai(self, path: str, body: bytes) -> None:
        given = json.loads(body)
        if "embed" in path:
            vectors = [[1.0] + [0.0] * 767 for _ in given["input"]]
            result: dict = {"data": vectors}
        else:
            result = {"choices": [{"message": {"content": json.dumps({"words": "boat"})}}]}
        if self.done("ai"):
            self.answer({"result": result})

    def rate(self, path: str, body: bytes) -> None:
        self.answer(
            {"result": "success", "base_code": "USD", "rates": {"EGP": 50.0},
             "time_last_update_unix": int(time.time())}
        )  # fmt: skip

    def storage(self, path: str, body: bytes) -> None:
        method = self.command
        if method == "POST":  # a browser's form: /bucket, with the key and the file inside
            kind = f"Content-Type: {self.headers['Content-Type']}\r\n\r\n".encode()
            parts = {
                part.get_param("name", header="content-disposition"): part.get_payload(decode=True)
                for part in message_from_bytes(kind + body).get_payload()
            }
            key = f"{path.rstrip('/')}/{parts['key'].decode()}"
            FILES[key] = (parts["file"], parts["Content-Type"].decode())
            return self.send(b"", 204, "text/plain")
        if method == "PUT":
            FILES[path] = (body, self.headers.get("Content-Type", ""))
            return self.send(b"", 200, "text/plain")
        if method == "DELETE":
            FILES.pop(path, None)
            return self.send(b"", 204, "text/plain")
        if "list-type=2" in self.path:
            return self.send(listing(path, self.path), 200, "application/xml")
        if path not in FILES:
            return self.send(b"", 404, "application/xml")
        data, kind_of = FILES[path]
        self.send(b"" if method == "HEAD" else data, 200, kind_of, len(data))


def listing(bucket: str, asked: str) -> bytes:
    """The files of a bucket, all as new as can be: the clean-up leaves those alone."""
    prefix = parse_qs(urlsplit(asked).query).get("prefix", [""])[0]
    start = f"{bucket.rstrip('/')}/"
    now = time.strftime("%Y-%m-%dT%H:%M:%S.000Z", time.gmtime())
    found = "".join(
        f"<Contents><Key>{name.removeprefix(start)}</Key><LastModified>{now}</LastModified>"
        f"<Size>{len(data)}</Size></Contents>"
        for name, (data, _) in FILES.items() if name.startswith(start + prefix)
    )  # fmt: skip
    space = 'xmlns="http://s3.amazonaws.com/doc/2006-03-01/"'
    return (
        f"<ListBucketResult {space}><IsTruncated>false</IsTruncated>{found}</ListBucketResult>"
    ).encode()


class Tests(Handler):
    def do_GET(self) -> None:
        with LOCK:
            self.answer(
                {"orders": ORDERS, "transactions": list(TRANSACTIONS.values()), "emails": EMAILS,
                 "asked": ASKED, "files": list(FILES)}
            )  # fmt: skip

    def do_POST(self) -> None:
        given = json.loads(self.body() or b"{}")
        path = urlsplit(self.path)
        with LOCK:
            if path.path == "/lab/pay":  # somebody pays on Paymob's page
                order = int(given["order"])
                paid = transaction(order, ORDERS[order]["amount"], success=given["success"])
                return self.answer(message(paid))
            if path.path == "/lab/next":  # the answer of this call comes after `seconds`, cut off
                NEXT[given["call"]] = given["seconds"]
                return self.answer({})
            if path.path == "/lab/calm":
                NEXT.clear()
                return self.answer({})
        self.answer({"no such path": parse_qs(path.query)}, 404)


class Server(ThreadingHTTPServer):
    daemon_threads = True
    request_queue_size = 128


outside = Server(("", 443), Outside)
context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
context.load_cert_chain("/tls/lab.crt", "/tls/lab.key")
outside.socket = context.wrap_socket(
    outside.socket, server_side=True, do_handshake_on_connect=False
)
threading.Thread(target=outside.serve_forever, daemon=True).start()
Server(("", 8080), Tests).serve_forever()
