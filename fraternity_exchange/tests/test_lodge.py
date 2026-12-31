import base64
import json
import uuid
from unittest.mock import patch

import requests

from odoo import fields
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tests import tagged
from odoo.tools import mute_logger

from .. import envelope
from .common import ExchangeCommon

LOGGER = "odoo.addons.fraternity_exchange.models.fraternity_peer"


@tagged("post_install", "-at_install")
class TestLodge(ExchangeCommon):
    """The side of a lodge with its own Odoo, with a Grand Lodge that is invented."""

    def setUp(self):
        super().setUp()
        self.peer, self.other = self._open_peer("superior", self.lodge_a)
        self.verdicts, self.letters, self.received = {}, [], []
        self.down = False
        self.patch(type(self.peer), "_post", lambda peer, document: self._answer(peer._sign_letter(document)))
        # They are tested apart, and here they would be in each exchange.
        self.patch(type(self.env["fraternity.peer.snapshot"]), "_collect", lambda model, peer: None)

    def _answer(self, letter):
        if self.down:
            raise UserError("The other system cannot be reached now.")
        data = self.other.open(letter)
        self.received.append(data)
        if data["type"] == "poll":
            letters, self.letters = self.letters, []
            return self.other.answer(letter, {"confirmed": True, "letters": letters, "more": False})
        error = self.verdicts.get(data["type"])
        content = envelope.digest(envelope.canonical(data["payload"]))
        return self.other.answer(
            letter, {"answer": {"uuid": data["uuid"], "state": "rejected" if error else "acknowledged", "sha256": content, "error": error}}
        )

    def _exchange(self):
        self._as(self.peer, self.user_secretary_a).action_synchronise()
        self.env.invalidate_all()

    def _messages(self, kind, direction="out"):
        return self.peer.message_ids.filtered(lambda m: m.type == kind and m.direction == direction)

    # Leaving ----------------------------------------------------------------------------

    def test_a_return_is_pending_until_it_is_acknowledged(self):
        self.down = True
        record = self._send_return("officers")
        self.assertEqual((record.state, record.exchange_state), ("queued", "Pending"))
        self._exchange()
        self.assertEqual(record.state, "queued")
        self.assertEqual(self.peer.last_error, "The other system cannot be reached now.")
        message = self._messages("return")
        self.assertEqual((message.state, message.attempts), ("pending", 1))
        self.assertGreater(message.next_attempt, fields.Datetime.now())
        self.down = False
        self.peer._synchronise()
        self.assertEqual(record.state, "queued", "the cron waits for its time")
        self._exchange()
        self.assertEqual((record.state, message.state, message.sudo().content), ("sent", "acknowledged", False))
        self.assertFalse(self.peer.last_error)

    def test_after_many_failures_somebody_is_told(self):
        self._send_return("officers")
        message = self._messages("return")
        for _attempt in range(30):
            message._register_failure("Down")
        self.assertEqual(message.state, "failed")
        self._as(message, self.user_secretary_a).action_retry()
        self.assertEqual(message.state, "pending")

    def test_rejected_by_the_other_system(self):
        record = self._send_return("officers")
        request = self.env["fraternity.request"].create({"body_id": self.lodge_a.id, "kind": "other", "reason": "The hall"})
        request.action_send()
        self.verdicts = {"return": "The period ends before it starts.", "request": "Not now"}
        self._exchange()
        self.assertEqual(record.state, "returned")
        self.assertIn("The period ends", record.answer)
        self.assertTrue(self._as(record, self.user_secretary_a).action_correct()["res_id"])
        self.assertEqual((request.state, request.answer), ("draft", "Not now"))

    def test_order_is_kept(self):
        self._send_return("officers")
        self.env["fraternity.request"].create({"body_id": self.lodge_a.id, "kind": "other", "reason": "The hall"}).action_send()
        self._exchange()
        self.assertEqual([data["type"] for data in self.received[:2]], ["return", "request"])

    def test_a_request_cancelled_before_it_leaves(self):
        candidate = self._create_candidate(self.lodge_a)
        candidate._open_requests(send=True)
        self._as(candidate, self.user_secretary_a).action_withdraw()
        self._exchange()
        self.assertEqual([data["type"] for data in self.received if data["type"] != "poll"], ["request.cancel"])
        self.assertNotIn(candidate.name, json.dumps(self.received))

    def test_only_declared_fields_leave(self):
        request = self.env["fraternity.request"].create({"body_id": self.lodge_a.id, "kind": "other", "reason": "The hall"})
        payload = {**request._to_payload(), "sent_date": "2026-01-02 10:00:00", "phone": "600 000 000"}
        with self.assertRaises(ValidationError):
            self.Message._queue(self.peer, "request", payload)
        self.assertIn("Name of the person", self.peer.sent_fields)
        self.assertNotIn("Amount per member", self.peer.sent_fields)

    def test_the_crons(self):
        record = self._send_return("officers")
        with self.enter_registry_test_mode():
            self.env.ref("fraternity_exchange.ir_cron_exchange").method_direct_trigger()
            self.assertEqual(record.state, "sent")
            peer, _other = self._open_peer()
            received = self.env["fraternity.return"]._from_payload(self._return_payload("officers"), peer.body_id)
            self.assertTrue(received.check_pending)
            self.env.ref("fraternity_exchange.ir_cron_check").method_direct_trigger()
            self.assertFalse(received.check_pending)

    # Arriving ----------------------------------------------------------------------------------

    def _down(self, kind, payload, **options):
        self.letters.append(self.other.letter(kind, payload, **options))
        self._exchange()
        return self._messages(kind, "in")[:1]

    def test_number_of_a_candidate(self):
        candidate = self._create_candidate(self.lodge_a)
        request = candidate._open_requests(send=True)
        self.assertEqual(request.state, "queued")
        # The answer may arrive before the acknowledgement: then it proves it.
        answer = {"uuid": request.uuid, "state": "granted", "reference": "GL-3", "date": "2026-01-02", "note": None, "number": "7007"}
        message = self._down("request.answer", answer)
        self.assertEqual((message.state, message.answered), ("acknowledged", False))
        self.assertEqual((request.state, candidate.number, candidate.registration_ref), ("granted", "7007", "GL-3"))
        self._exchange()
        self.assertTrue(message.answered)
        polls = [data for data in self.received if data["type"] == "poll"]
        self.assertEqual(polls[-1]["payload"]["answers"][0]["state"], "acknowledged", "and the Grand Lodge is told")

    def test_the_register_of_the_grand_lodge_prevails(self):
        membership = self._membership(self.novice_a, self.lodge_a)
        line = {"membership_uuid": membership.uuid, "number": "1444", "standing": "restricted"}
        self._down("register", {"members": [line]})
        self.assertEqual((membership.number, membership.can_attend, membership.public_state), ("1444", False, "restricted"))
        self._down("register", {"members": [{**line, "standing": "active"}]})
        self.assertTrue(membership.can_attend)
        message = self._down("register", {"members": [{**line, "number": "1001", "standing": "active"}]})
        self.assertEqual((message.state, membership.number), ("rejected", "1444"))
        foreign = self._membership(self.master_b, self.lodge_b)
        self._down("register", {"members": [{**line, "membership_uuid": foreign.uuid, "number": "1555", "standing": "active"}]})
        self.assertEqual(foreign.number, "2001", "only its own members")

    def test_a_suspended_officer_loses_the_access(self):
        membership = self._membership(self.scribe_a, self.lodge_a)
        self.letters.append(self.other.letter("register", {"members": [{"membership_uuid": membership.uuid, "number": None, "standing": "restricted"}]}))
        self.peer._synchronise(force=True)
        self.assertEqual(self.access_secretary_a.state, "paused")

    @mute_logger(LOGGER)
    def test_letters_of_somebody_else(self):
        thief = type(self.other)()
        payload = {"members": []}
        self.letters = [
            self.other.letter("register", payload, key=thief.key),
            self.other.letter("register", payload, change={"date": "2020-01-01T00:00:00Z"}),
            self.other.letter("register", payload, change={"recipient": thief.uuid}),
            {"x": 1},
        ]
        self._exchange()
        self.assertFalse(self._messages("register", "in"))
        self.assertEqual(len(self._messages("refused", "in")), 4)

    @mute_logger(LOGGER)
    def test_an_answer_that_is_not_the_answer(self):
        record = self._send_return("officers")
        thief = type(self.other)()
        for wrong in (
            lambda letter: self.other.sign(self.other.answer(letter, {"answer": {}})["document"], key=thief.key),
            lambda letter: self.other.letter("answer", {"answer": {}}, reply_to=str(uuid.uuid4())),
            lambda letter: self.other.answer(letter, {}),
            lambda letter: self.other.answer(letter, {"answer": {"uuid": str(uuid.uuid4()), "state": "acknowledged", "sha256": "a", "error": None}}),
            lambda letter: letter,
        ):
            self.patch(type(self.peer), "_post", lambda peer, document, wrong=wrong: wrong(peer._sign_letter(document)))
            self._exchange()
            self.assertEqual(record.state, "queued")
            self.assertIn("recognised", self.peer.last_error)

    def test_a_file_is_only_sent_by_hand(self):
        question = {"uuid": str(uuid.uuid4()), "kind": "minutes", "about": "Minutes 3", "reason": "A complaint", "requested_by": "Great Scribe"}
        self._down("file.request", question)
        record = self._as(self.env["fraternity.peer.file"], self.user_secretary_a).search([])
        self.assertEqual((record.state, record.reason, record.is_ours), ("requested", "A complaint", False))
        with self.assertRaises(UserError):
            record.action_answer()
        with self.assertRaises(UserError):
            record.reason = "Another"
        record.write({"file": base64.b64encode(b"text"), "file_name": "3.txt"})
        record.action_answer()
        self._exchange()
        sent = [data for data in self.received if data["type"] == "file.answer"]
        self.assertEqual(sent[0]["payload"]["file"], base64.b64encode(b"text").decode())
        self.assertFalse(record.file, "the copy to send it is not kept")
        with self.assertRaises(UserError):
            self._as(self.env["fraternity.peer.file"], self.user_secretary_a).create({"peer_id": self.peer.id, "about": "x", "reason": "x"})

    def test_capitation(self):
        payload = {
            "uuid": str(uuid.uuid4()), "reference": "CAP/7", "date": "2026-01-01", "date_due": None, "currency": self.env.company.currency_id.name, "note": None,
            "lines": [{"category": "Active", "quantity": 3, "price": 10.5}], "file_name": "a.html", "file": base64.b64encode(b"<html><script>1</script></html>").decode(),
        }
        self._down("invoice", payload)
        notice = self._as(self.env["fraternity.peer.invoice"], self.user_treasurer_a).search([])
        self.assertEqual((notice.name, notice.amount, notice.state), ("CAP/7", 31.5, "received"))
        attachment = self.env["ir.attachment"].search([("res_model", "=", notice._name), ("res_id", "=", notice.id), ("res_field", "=", "file")])
        self.assertEqual(attachment.mimetype, "text/plain")
        with self.assertRaises(UserError):
            notice.note = "x"
        self.assertEqual(self._down("invoice", {**payload, "currency": "ZZZ", "uuid": str(uuid.uuid4())}).state, "rejected")

    def test_consultation_copy(self):
        members = [self.env["fraternity.peer.snapshot"]._prepare_member(self._membership(self.novice_a, self.lodge_a))]
        self.env["fraternity.exchange.registry"]._validate("copy", {"date": "2026-01-02 02:00:00", "members": members})
        self.assertEqual(members[0]["email"], "diego1004@example.com")

    # Address ---------------------------------------------------------------------------------------

    def test_the_connection_only_calls_its_address(self):
        calls = []

        class Response:
            status_code, headers = 302, {"Location": "http://169.254.169.254/"}

            def __enter__(self):
                return self

            def __exit__(self, *_args):
                return False

        def post(_session, url, **options):
            calls.append((url, options["allow_redirects"], options["timeout"]))
            return Response()

        from ..models.fraternity_peer import FraternityPeer  # noqa: PLC0415

        with patch.object(requests.Session, "post", post), self.assertRaises(UserError), mute_logger(LOGGER):
            FraternityPeer._post(self.peer, "{}")
        self.assertEqual(calls, [("http://localhost:1/fraternity/exchange/v1", False, (10, 60))])

    def test_the_address_is_checked(self):
        for url in ("http://odoo.example.com", "https://odoo.example.com/web", "https://a:b@odoo.example.com"):
            with self.assertRaises(ValidationError):
                self.peer.url = url
        with self.assertRaises(UserError):
            self._as(self.peer, self.user_secretary_a).url = "https://odoo.example.com"

    def test_who_manages_the_connection(self):
        for user in (self.user_treasurer_a, self.user_presiding_a, self.user_secretary_b, self.user_grand):
            with self.assertRaises(AccessError):
                self._rpc(user, "fraternity.peer", "action_suspend", self.peer.ids)
        with self.assertRaises(AccessError):
            self._as(self.env["fraternity.peer"], self.user_secretary_a).create({"role": "subordinate", "body_id": self.lodge_a.id})
        with self.assertRaises(AccessError):
            self._as(self.env["fraternity.peer"], self.user_secretary_b).create({"role": "superior", "body_id": self.lodge_b.id, "state": "confirmed"})
        Peer = self._as(self.env["fraternity.peer"], self.user_secretary_b).with_context(default_state="confirmed")
        self.assertEqual(Peer.create({"role": "superior", "body_id": self.lodge_b.id}).state, "draft")

    def test_annual_return_after_the_movements(self):
        annual = self._new_return("annual")
        with self.assertRaises(ValidationError):
            self._as(annual, self.user_presiding_a).action_approve()
