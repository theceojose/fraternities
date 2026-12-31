"""The circuit between two systems, as their secretaries would do it."""

import base64
import json
import os
import re
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from webclient import Client, Problem

HERE = os.path.dirname(os.path.abspath(__file__))
WORK, PASSWORD = os.environ["WORK"], os.environ["E2E_PASSWORD"]
PATH = "/fraternity/exchange/v1"
TODAY = date.today()
START = time.monotonic()


def step(text):
    print(f"[{time.monotonic() - START:5.1f} s] {text}", flush=True)


def check(condition, text):
    if not condition:
        raise SystemExit(f"FAILED: {text}")
    print(f"          ok: {text}", flush=True)


def same(found, expected, text):
    check(found == expected, text if found == expected else f"{text}: {found!r} instead of {expected!r}")


class RpcError(Exception):
    pass


class System:
    """One of the two servers, used by RPC with the users of its officers."""

    def __init__(self, side):
        self.side = side
        self.database = os.environ[f"DB_{side.upper()}"]
        self.port = int(os.environ[f"PORT_{side.upper()}"])
        self.users = {}
        self.process = None

    def start(self):
        with open(f"{WORK}/server_{self.side}.log", "ab") as log:
            self.process = subprocess.Popen(
                [
                    os.environ["ODOO_PYTHON"], f"{os.environ['ODOO_DIR']}/odoo-bin", "-d", self.database,
                    f"--addons-path={os.environ['ADDONS']}", f"--data-dir={WORK}/data", "--max-cron-threads=0",
                    "--http-interface=127.0.0.1", f"--http-port={self.port}", "--no-database-list",
                ],
                stdout=log, stderr=log,
            )
        with open(f"{WORK}/pids", "a") as pids:
            pids.write(f"{self.process.pid}\n")
        for _attempt in range(120):
            try:
                urllib.request.urlopen(f"http://127.0.0.1:{self.port}/web/health", timeout=2)
                return
            except OSError:
                time.sleep(0.5)
        raise SystemExit(f"The server of the {self.side} did not start")

    def stop(self):
        self.process.terminate()
        self.process.wait(30)

    def rpc(self, service, method, *args):
        body = json.dumps({"jsonrpc": "2.0", "method": "call", "params": {"service": service, "method": method, "args": args}}).encode()
        request = urllib.request.Request(f"http://127.0.0.1:{self.port}/jsonrpc", body, {"Content-Type": "application/json"})
        with urllib.request.urlopen(request, timeout=180) as response:
            answer = json.load(response)
        if "error" in answer:
            raise RpcError(answer["error"]["data"]["message"])
        return answer.get("result")

    def call(self, model, method, *args, user="secretary", **kwargs):
        if user not in self.users:
            self.users[user] = self.rpc("common", "login", self.database, user, PASSWORD)
        return self.rpc("object", "execute_kw", self.database, self.users[user], PASSWORD, model, method, list(args), kwargs)

    def one(self, model, domain, *names, **options):
        found = self.call(model, "search_read", domain, list(names or ("id",)), order="id desc", limit=1, **options)
        return found[0] if found else None

    def person(self, user="secretary"):
        """Somebody in front of the screen, who only uses what is on it."""
        client = Client(f"http://127.0.0.1:{self.port}")
        client.sign_in(user, PASSWORD)
        return client

    def connections(self):
        """The menu of the secretary, in whatever language."""
        client = self.person()
        action = client.open("fraternity_exchange.peer_action")
        check(action.action["id"] in client.load_menus().values(), f"the secretary of the {self.side} has the menu of the connections")
        return action

    def press(self, model, ids, button, user="secretary"):
        return self.call(model, button, [ids] if isinstance(ids, int) else ids, user=user)

    def sql(self, query):
        return subprocess.run(["psql", "-At", "-d", self.database, "-c", query], check=True, capture_output=True, text=True).stdout.strip()

    def register(self):
        """A mark that changes if anything of the register does."""
        tables = ("member", "membership", "standing", "movement", "degree_award", "office_term", "request", "return", "return_line")
        parts = [self.sql(f"SELECT count(*), max(id), max(write_date) FROM fraternity_{table}") for table in tables]
        return "/".join(parts)

    def shell(self, script):
        with open(f"{HERE}/{script}") as code:
            subprocess.run(
                [
                    os.environ["ODOO_PYTHON"], f"{os.environ['ODOO_DIR']}/odoo-bin", "shell", "-d", self.database,
                    f"--addons-path={os.environ['ADDONS']}", f"--data-dir={WORK}/data", "--no-http", f"--logfile={WORK}/shell.log",
                ],
                stdin=code, check=True, stdout=subprocess.DEVNULL,
            )


class Middle:
    """Whoever is between both systems: reads, cuts and changes what passes."""

    def __init__(self, target):
        self.letters, self.lose_answer, self.change = [], False, None
        middle = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                raw = self.rfile.read(int(self.headers["Content-Length"]))
                middle.letters.append(raw)
                if middle.change:
                    raw = middle.change(raw)
                status, answer = middle.deliver(raw, target.port)
                if middle.lose_answer or status is None:
                    self.connection.close()
                    return
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(answer)))
                self.end_headers()
                self.wfile.write(answer)

            def log_message(self, *_args):
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", int(os.environ["PORT_PROXY"])), Handler)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{self.server.server_port}"

    @staticmethod
    def deliver(raw, port):
        request = urllib.request.Request(f"http://127.0.0.1:{port}{PATH}", raw, {"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(request, timeout=120) as response:
                return response.status, response.read()
        except urllib.error.HTTPError as error:
            return error.code, error.read()
        except OSError:
            return None, b""


def main():
    grand, lodge = System("grand"), System("lodge")
    grand.start()
    lodge.start()
    step("Both servers are running")
    middle = Middle(grand)

    def exchange():
        lodge.press("fraternity.peer", peer_lodge, "action_synchronise")
        return lodge.one("fraternity.peer", [("id", "=", peer_lodge)], "state", "last_error", "pending_count")

    def declare(kind, record=None, **values):
        """Fill in, approve and send a return of the lodge."""
        if not record:
            record = lodge.call(
                "fraternity.return", "create", {"type": kind, "date_from": "2010-01-01", "date_to": str(TODAY), **values}
            )
            lodge.press("fraternity.return", record, "action_collect")
        lodge.press("fraternity.return", record, "action_approve", user="master")
        lodge.press("fraternity.return", record, "action_send")
        same(lodge.call("fraternity.return", "read", [record], ["state"])[0]["state"], "queued", f"{kind}: the lodge sees it pending, not sent")
        exchange()
        same(lodge.call("fraternity.return", "read", [record], ["state"])[0]["state"], "sent", f"{kind}: acknowledged by the Grand Lodge")
        return record

    def received():
        arrived = grand.one("fraternity.return", [("state", "=", "sent")])["id"]
        grand.press("fraternity.return", arrived, "action_check_register")  # the cron does it in a moment
        return grand.call("fraternity.return", "read", [arrived], ["revision", "register_note"])[0]

    # Pairing ----------------------------------------------------------------------
    body = grand.one("fraternity.body", [("number", "=", "12")])["id"]
    peer_grand = grand.call("fraternity.peer", "create", {"role": "subordinate", "body_id": body})
    lodge_body = lodge.one("fraternity.body", [("number", "=", "12")])["id"]
    peer_lodge = lodge.call("fraternity.peer", "create", {"role": "superior", "body_id": lodge_body, "url": middle.url})

    def connect(code):
        wizard = lodge.call("fraternity.peer.connect", "create", {"peer_id": peer_lodge, "has_read": True, "code": code})
        lodge.press("fraternity.peer.connect", wizard, "action_connect")

    def new_code():
        return grand.press("fraternity.peer", peer_grand, "action_new_code")["params"]["title"].split(": ")[1]

    def pair():
        connect(new_code())
        prints = [system.one("fraternity.peer", [], "fingerprint", "state") for system in (grand, lodge)]
        same(prints[0]["fingerprint"], prints[1]["fingerprint"], "both secretaries read the same fingerprint")
        same({p["state"] for p in prints}, {"pairing"}, "nothing is connected yet")
        return prints[0]["fingerprint"]

    code = new_code()
    check(re.fullmatch(r"([A-Z2-9]{5}-){3}[A-Z2-9]{5}", code), "the Grand Lodge gives a one-time code")
    check(code.replace("-", "") not in grand.sql("SELECT code_hash FROM fraternity_peer").upper(), "only its hash is stored")
    try:
        connect("AAAAA-BBBBB-CCCCC-DDDDD")
        raise SystemExit("FAILED: a wrong code was accepted")
    except RpcError:
        check(True, "a wrong code is refused")
    connect(code)
    try:
        connect(code)
        raise SystemExit("FAILED: a code worked twice")
    except RpcError:
        check(True, "the code works once")
    pair()
    lodge.press("fraternity.peer", peer_lodge, "action_confirm_fingerprint")
    candidates = lodge.call("fraternity.candidate", "search", [("state", "=", "accepted")], order="id")

    def ask(candidate):
        request = lodge.press("fraternity.candidate", candidate, "action_request_registration")["res_id"]
        lodge.call("fraternity.request", "write", [request], {"reason": "The ballot was unanimous"})
        lodge.press("fraternity.request", request, "action_send")
        return request

    request = ask(candidates[0])
    exchange()
    same(grand.call("fraternity.request", "search_count", []), 0, "nothing is accepted until both have confirmed")
    grand.press("fraternity.peer", peer_grand, "action_confirm_fingerprint")
    same(grand.one("fraternity.peer", [], "state")["state"], "confirmed", "the Grand Lodge is connected")
    same(exchange()["state"], "confirmed", "the lodge is connected")
    step("Connected")

    # Registration ---------------------------------------------------------------------
    same(exchange()["last_error"], False, "the exchange works")
    same(lodge.call("fraternity.request", "read", [request], ["state"])[0]["state"], "sent", "the request has been acknowledged")
    arrived = grand.one("fraternity.request", [("state", "=", "sent")], "subject_name", "reason", "candidate_id")
    same((arrived["subject_name"], arrived["candidate_id"]), ("Elena Norte Paz", False), "the Grand Lodge reads the summary, and not the file")
    same(grand.call("fraternity.candidate", "search_count", []), 0, "the file of the candidate has not travelled")
    wizard = grand.call("fraternity.request.answer.wizard", "create", {"request_id": arrived["id"], "decision": "grant", "reference": "GL-1"})
    grand.press("fraternity.request.answer.wizard", wizard, "action_answer")
    exchange()
    number = lodge.call("fraternity.candidate", "read", [candidates[0]], ["number", "registration_ref"])[0]
    check(re.fullmatch(r"\d{5}", number["number"] or ""), f"the candidate has the number {number['number']}")
    same(number["registration_ref"], "GL-1", "with the reference of the Grand Lodge")
    lodge.press("fraternity.candidate", candidates[0], "action_admit")
    step("Registration: request and number")

    # Movements: given back with reasons, corrected, accepted ---------------------------------
    diego = lodge.one("fraternity.membership", [("number", "=", "903")])["id"]
    leave = lodge.one("fraternity.movement.type", [("kind", "=", "leave"), ("order_id", "!=", False)])["id"]
    movement = lodge.call(
        "fraternity.movement", "create",
        {"membership_id": diego, "type_id": leave, "date_effective": str(TODAY - timedelta(days=20)), "date_end": str(TODAY + timedelta(days=30)), "reason": "Private words"},
    )
    lodge.press("fraternity.movement", movement, "action_confirm")
    first = declare("movements")
    arrived = received()
    lines = grand.call("fraternity.return.line", "search_read", [("return_id", "=", arrived["id"])], ["sequence", "member_number", "description", "error"])
    same([line for line in lines if line["error"]], [], "the check of the register finds nothing wrong")
    check("Private words" not in json.dumps(lines), "the reason of a movement stays in the lodge")
    same(grand.call("fraternity.member", "search_count", []), 0, "nothing enters the register before it is accepted")
    wizard = grand.call("fraternity.return.answer.wizard", "create", {"return_id": arrived["id"], "note": "One date"})
    wrong = next(line for line in lines if line["member_number"] == "903" and "etirada" in line["description"])
    line = grand.one("fraternity.return.answer.wizard.line", [("wizard_id", "=", wizard), ("line_id", "=", wrong["id"])])["id"]
    grand.call("fraternity.return.answer.wizard.line", "write", [line], {"error": "He was at the meeting that day"})
    grand.press("fraternity.return.answer.wizard", wizard, "action_return")
    exchange()
    back = lodge.call("fraternity.return", "read", [first], ["state", "answer"])[0]
    same((back["state"], back["answer"]), ("returned", "One date"), "it comes back whole")
    reasons = lodge.call("fraternity.return.line", "search_read", [("return_id", "=", first), ("error", "!=", False)], ["member_number", "error"])
    same([(r["member_number"], r["error"]) for r in reasons], [("903", "He was at the meeting that day")], "with the reason in its line")
    lodge.press("fraternity.movement", movement, "action_cancel")
    movement = lodge.call(
        "fraternity.movement", "create",
        {"membership_id": diego, "type_id": leave, "date_effective": str(TODAY - timedelta(days=10)), "date_end": str(TODAY + timedelta(days=30)), "reason": "Work"},
    )
    lodge.press("fraternity.movement", movement, "action_confirm")
    second = lodge.press("fraternity.return", first, "action_correct")["res_id"]
    declare("movements", second)
    arrived = received()
    same(arrived["revision"], 2, "the second revision arrives")
    grand.press("fraternity.return", arrived["id"], "action_accept")
    exchange()
    same(lodge.call("fraternity.return", "read", [second], ["state"])[0]["state"], "accepted", "the lodge knows that it has been accepted")
    # The officers of the Grand Lodge do not have the company of the lodge: its register is looked at from outside.
    members = grand.sql("SELECT number, state FROM fraternity_membership ORDER BY number")
    same(
        members.splitlines(),
        [f"{number['number']}|active", "900|active", "901|active", "902|active", "903|leave"],
        "the register of the Grand Lodge has the five members",
    )
    same(grand.sql("SELECT count(*) FROM fraternity_degree_award WHERE state = 'done'"), "11", "and their degrees")
    step("Movements: given back, corrected and accepted")

    # Officers and annual return ------------------------------------------------------------------
    declare("officers")
    grand.press("fraternity.return", received()["id"], "action_accept")
    same(grand.sql("SELECT count(*) FROM fraternity_office_term WHERE state = 'active'"), "3", "the roll of officers is in the register")
    exchange()
    annual = declare("annual", date_from=str(TODAY.replace(month=1, day=1)))
    arrived = received()
    same(arrived["register_note"], False, "the annual return agrees with the register")
    grand.press("fraternity.return", arrived["id"], "action_accept")
    exchange()
    same(lodge.call("fraternity.return", "read", [annual], ["state"])[0]["state"], "accepted", "the annual return is accepted")
    step("Officers and annual return")

    # A publication comes down, and who has read it goes back up -------------------------------------
    category = grand.one("fraternity.document.category", [], user="secretary")["id"]
    document = grand.call(
        "fraternity.document", "create",
        {"name": "Circular 7", "category_id": category, "audience": "below", "needs_ack": True, "summary": "Read it",
         "attachment_ids": [(0, 0, {"name": "circular.html", "datas": base64.b64encode(b"<script>alert(1)</script>").decode()})]},
    )
    grand.press("fraternity.document", document, "action_publish")
    exchange()
    copy = lodge.one("fraternity.document", [("name", "=", "Circular 7")], "state", "attachment_ids", "body_id")
    check(copy and copy["state"] == "published", "the publication is in the library of the lodge")
    same(
        lodge.call("ir.attachment", "read", copy["attachment_ids"], ["mimetype"])[0]["mimetype"], "text/plain", "its file is not run by the browser"
    )
    lodge.press("fraternity.document", copy["id"], "action_open_receipts")
    reader = lodge.one("fraternity.document.receipt", [("document_id", "=", copy["id"]), ("member_name", "=", "Arturo Norte Vega")])["id"]
    lodge.press("fraternity.document.receipt", reader, "action_read_in_meeting")
    lodge.press("fraternity.document", copy["id"], "action_acknowledge")
    exchange()
    receipts = grand.sql("SELECT coalesce(member_name, 'the body'), state FROM fraternity_document_receipt WHERE state IN ('read', 'acknowledged')")
    same(set(receipts.splitlines()), {"the body|acknowledged", "Arturo Norte Vega|read"}, "the Grand Lodge knows who has read it")
    grand.press("fraternity.document", document, "action_withdraw")
    exchange()
    same(lodge.sql(f"SELECT state FROM fraternity_document WHERE id = {copy['id']}"), "withdrawn", "withdrawn in both")
    step("Publication and its receipts")

    # Consultation copy, file asked for, capitation ------------------------------------------------------
    copies = grand.call("fraternity.peer.snapshot", "search_read", [], ["name", "email", "number"])
    check({"m0@example.com", "m1@example.com"} <= {c["email"] for c in copies}, "the consultation copy has the contacts")
    same(grand.sql("SELECT count(*) FROM res_partner WHERE email LIKE 'm_@example.com'"), "0", "and they are apart from the register")
    asked = grand.call("fraternity.peer.file", "create", {"peer_id": peer_grand, "kind": "minutes", "about": "Minutes 14", "reason": "A complaint"})
    grand.press("fraternity.peer.file", asked, "action_request")
    exchange()
    seen = lodge.one("fraternity.peer.file", [], "reason", "requested_by", "state")
    same((seen["state"], seen["reason"]), ("requested", "A complaint"), "the lodge reads who asks for the minutes, and why")
    lodge.call("fraternity.peer.file", "write", [seen["id"]], {"file": base64.b64encode(b"Minutes 14").decode(), "file_name": "14.txt"})
    lodge.press("fraternity.peer.file", seen["id"], "action_answer")
    exchange()
    same(base64.b64decode(grand.call("fraternity.peer.file", "read", [asked], ["file"])[0]["file"]), b"Minutes 14", "and sends them")
    notice = grand.call(
        "fraternity.peer.invoice", "create",
        {"peer_id": peer_grand, "name": "CAP/1", "line_ids": [(0, 0, {"name": "Active", "quantity": 4, "price": 12.5})]}, user="treasurer",
    )
    grand.press("fraternity.peer.invoice", notice, "action_send", user="treasurer")
    exchange()
    same(lodge.one("fraternity.peer.invoice", [], "amount", user="treasurer")["amount"], 50.0, "the treasurer of the lodge has the capitation")
    step("Copy, minutes and capitation")

    # Attacks and faults: nothing of this changes the register -------------------------------------------------
    second_request = ask(candidates[1])
    before = grand.register()
    middle.letters.clear()

    def tamper(raw):
        letter = json.loads(raw)
        letter["document"] = letter["document"].replace("Fausto", "Fidel")
        return json.dumps(letter).encode()

    middle.change = tamper
    check(exchange()["last_error"], "a letter changed on the way is refused")
    middle.change = None
    same(lodge.call("fraternity.request", "read", [second_request], ["state"])[0]["state"], "queued", "and the lodge sees it pending")
    same(grand.register(), before, "the register is the same")

    middle.lose_answer = True
    exchange()
    middle.lose_answer = False
    same(grand.call("fraternity.request", "search_count", [("subject_name", "=", "Fausto Norte Ros")]), 1, "the answer is lost after it arrived")
    same(lodge.call("fraternity.request", "read", [second_request], ["state"])[0]["state"], "queued", "the lodge still sees it pending")
    middle.letters.clear()
    exchange()
    same(lodge.call("fraternity.request", "read", [second_request], ["state"])[0]["state"], "sent", "sent again, it gets its acknowledgement")
    same(grand.call("fraternity.request", "search_count", [("subject_name", "=", "Fausto Norte Ros")]), 1, "and is not repeated")

    before = grand.register()
    lodge.shell("letters.py")
    with open(f"{WORK}/letters.json") as source:
        letters = json.load(source)
    refused = b'{"error": "refused"}'
    genuine = json.loads(middle.letters[0])
    forged = {**genuine, "signature": base64.b64encode(os.urandom(64)).decode()}
    unknown = {**genuine, "sender": "00000000-0000-4000-8000-000000000000"}
    for name, letter in (
        ("the same letter again", genuine),
        ("a forged signature", forged),
        ("an unknown sender", unknown),
        *((name, letters[name]) for name in ("expired", "future", "wrong recipient", "another sender inside")),
    ):
        status, answer = Middle.deliver(json.dumps(letter).encode(), grand.port)
        same((status, answer), (403, refused), f"refused, always in the same way: {name}")
    for name in ("a document that only comes down", "an unknown document", "fields that were not asked for", "a list of another type"):
        status, answer = Middle.deliver(json.dumps(letters[name]).encode(), grand.port)
        verdict = json.loads(json.loads(answer)["document"])["payload"]["answer"]["state"]
        same((status, verdict), (200, "rejected"), f"rejected and signed: {name}")
    same(grand.register(), before, "none of them changes the register")
    facts = grand.sql("SELECT count(*), max(id) FROM fraternity_movement")
    status, answer = Middle.deliver(json.dumps(letters["a movement twice"]).encode(), grand.port)
    same(status, 200, "facts that were already declared, in another return")
    grand.press("fraternity.return", received()["id"], "action_accept")
    same(grand.sql("SELECT count(*), max(id) FROM fraternity_movement"), facts, "are not recorded again")
    # The refusals of this minute would already make it wait, in a fast machine. It counts them in memory.
    grand.stop()
    grand.start()
    pool = ThreadPoolExecutor(10)
    for name, sent in (("one letter", [letters["parallel"][0]] * 10), ("one document in ten letters", letters["parallel"])):
        statuses = [status for status, _ in pool.map(lambda letter: Middle.deliver(json.dumps(letter).encode(), grand.port), sent)]
        check(statuses.count(200) >= 1 and (statuses.count(200) == 1 or name != "one letter"), f"{name} at the same time: {sorted(statuses)}")
        same(grand.call("fraternity.request", "search_count", [("reason", "=", "Ten times")]), 1, "enters once")
    kept = int(grand.sql("SELECT count(*) FROM fraternity_exchange_message WHERE direction = 'in' AND state = 'rejected'"))
    check(kept >= 9, f"{kept} refusals are recorded")
    grand.stop()  # and so the count of refusals begins again
    grand.start()
    for name, raw in (("not JSON", b"x" * 100), ("a list", b"[]"), ("deep", b"[" * 100000), ("no fields", b"{}")):
        same(Middle.deliver(raw, grand.port)[0], 403, f"refused: {name}")
    status, _answer = Middle.deliver(b"0" * (12 * 1024 * 1024 + 10), grand.port)
    check(status in (413, None), "a letter that is too big is not read")
    status, _answer = Middle.deliver(json.dumps(genuine).encode(), lodge.port)
    same(status, 403, "the address of the lodge, which receives nothing, refuses too")
    time.sleep(1)
    for _attempt in range(20):
        status, _answer = Middle.deliver(b"{}", grand.port)
    same(status, 429, "whoever insists has to wait")
    grand.stop()
    step("Forged, changed, repeated and expired letters")

    # Network cut ------------------------------------------------------------------------------------------------
    declared = lodge.call("fraternity.return", "create", {"type": "officers", "date_from": str(TODAY), "date_to": str(TODAY)})
    lodge.press("fraternity.return", declared, "action_collect")
    lodge.press("fraternity.return", declared, "action_approve", user="master")
    lodge.press("fraternity.return", declared, "action_send")
    state = exchange()
    check(state["last_error"] and state["pending_count"] == 1, "with the other server down it waits in the queue")
    same(lodge.call("fraternity.return", "read", [declared], ["state"])[0]["state"], "queued", "and the lodge sees it pending")
    grand.start()
    same(exchange()["pending_count"], 0, "when it comes back, it is delivered")
    same(grand.call("fraternity.return", "search_count", [("state", "=", "sent")]), 1, "once")
    grand.press("fraternity.return", received()["id"], "action_accept")
    exchange()
    step("Network cut")

    # Suspended ------------------------------------------------------------------------------------------------------
    grand.press("fraternity.peer", peer_grand, "action_suspend")
    declared = lodge.call("fraternity.request", "create", {"kind": "other", "reason": "Another hall"})
    lodge.press("fraternity.request", declared, "action_send")
    before = grand.register()
    moment = grand.sql("SELECT to_char(now() AT TIME ZONE 'UTC' - interval '1 second', 'YYYY-MM-DD HH24:MI:SS')")
    check(exchange()["last_error"], "a suspended lodge is refused")
    same(grand.register(), before, "and nothing enters")
    check(grand.one("fraternity.exchange.message", [("type", "=", "refused"), ("create_date", ">=", moment)]), "the attempt is recorded")
    lodge.press("fraternity.peer", peer_lodge, "action_suspend")
    # This time each secretary does it on the screen.
    above, below = grand.connections().open(peer_grand), lodge.connections().open(peer_lodge)
    code = above.press("action_new_code")["params"]["title"].split(": ")[1]
    wizard = below.press(next(button.get("name") for button in below.arch.iter("button") if button.get("type") == "action"))
    check(not wizard.shows("code"), "the code cannot be typed without reading what will leave")
    wizard.set(has_read=True)
    wizard.set(code=code)
    wizard.press("action_connect")
    for screen in (above, below):
        screen.load(screen.id)
    same(above.values["fingerprint"], below.values["fingerprint"], "both read the same numbers on their screens")
    below.press("action_confirm_fingerprint")
    above.press("action_confirm_fingerprint")
    exchange()
    same(exchange()["pending_count"], 0, "after a new pairing, what waited is delivered")
    same(grand.call("fraternity.request", "search_count", [("reason", "=", "Another hall")]), 1, "once")
    step("Suspension and new pairing")

    # Screens --------------------------------------------------------------------------------------------------------
    fresh = grand.connections().new().set(role="subordinate")
    check(any(button.get("name") == "action_new_code" and fresh._is_shown(button, fresh.names()) for button in fresh.arch.iter("button")), "a new connection has its button from the start")
    problems = []
    for system in (grand, lodge):
        for user in ("secretary", "master", "treasurer"):
            client = system.person(user)
            for path, action in client.load_menus().items():
                try:
                    client.check_menu(path, action)
                except Problem as error:
                    problems.append(f"{system.side}, {user}: {path}: {error}")
    same(problems, [], "every menu of both opens")
    step("Screens")
    print("Two systems: everything as expected")


if __name__ == "__main__":
    try:
        main()
    except RpcError as error:
        print(f"FAILED: {error}", file=sys.stderr)
        raise
