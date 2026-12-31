import copy
import uuid

from odoo.exceptions import ValidationError
from odoo.tests import tagged

from ..models.exchange_document import ExchangeSchemaError
from .common import ReturnCommon


@tagged("post_install", "-at_install")
class TestSchema(ReturnCommon):
    def setUp(self):
        super().setUp()
        self.registry_model = self.env["fraternity.exchange.registry"]

    def test_what_is_sent_matches_its_own_list(self):
        for kind in ("movements", "officers", "annual"):
            record = self._send_return(kind)
            self.registry_model._validate("return", record._to_payload())
            self._as(record, self.user_grand).action_accept()
            self.registry_model._validate("return.answer", record._to_answer())
        candidate = self._create_candidate(self.lodge_a)
        request = candidate._open_requests(send=True)
        payload = request._to_payload()
        self.registry_model._validate("request", payload)
        self.assertNotIn("600 000 001", str(payload))  # the phone stays in the file
        request._refuse("No")
        self.registry_model._validate("request.answer", request._to_answer())

    def test_anything_else_is_refused(self):
        payload = self._send_return("officers")._to_payload()
        line = payload["officer"][0]
        for change in (
            {"password": "x"},
            {"type": "everything"},
            {"revision": True},
            {"revision": "1"},
            {"date_from": "2020-02-31"},
            {"date_from": "2020-02-01 10:00:00"},
            {"uuid": "1"},
            {"reference": ""},
            {"reference": "a" * 251},
            {"reference": "a\nb"},
            {"reference": {"a": 1}},
            {"note": "a\x00b"},
            {"officer": "x"},
            {"officer": [1]},
            {"officer": [{**line, "vote": "yes"}]},
            {"officer": [{**line, "member_name": None}]},
            {"officer": [{**line, "office": "a'; DROP"}]},
            {"approved_by": None},
        ):
            with self.assertRaises(ExchangeSchemaError, msg=str(change)):
                self.registry_model._validate("return", {**payload, **change})
        for value in (None, [], "x", 3):
            with self.assertRaises(ExchangeSchemaError):
                self.registry_model._validate("return", value)
        with self.assertRaises(ExchangeSchemaError):
            self.registry_model._validate("res.users", payload)

    def test_the_lodge_reads_which_fields_leave(self):
        lines = self.registry_model._describe("up")
        self.assertIn(("return", "member_name", "Officers · Name"), lines)
        self.assertNotIn("request.answer", {kind for kind, _name, _label in lines})

    def _travel(self, record):
        """The payload with the identifiers of another system."""
        payload = copy.deepcopy(record._to_payload())
        payload.update(uuid=str(uuid.uuid4()), series=str(uuid.uuid4()))
        return payload

    def test_return_from_another_system(self):
        Return = self.env["fraternity.return"]
        payload = self._travel(self._send_return("officers"))
        received = Return._from_payload(payload, self.lodge_b)
        self.assertEqual((received.state, received.body_id, received.superior_body_id), ("sent", self.lodge_b, self.grand))
        self.assertEqual(received._to_payload(), payload)
        self.assertEqual(Return._from_payload(payload, self.lodge_b), received, "the same document changes nothing")
        with self.assertRaises(ValidationError):
            Return._from_payload(payload, self.lodge_a)
        following = {**payload, "uuid": str(uuid.uuid4()), "revision": 2}
        with self.assertRaises(ValidationError):
            Return._from_payload(following, self.lodge_b)
        received._return("Look at it", {received.line_ids[1].id: "Wrong date"})
        self.assertEqual(received._to_answer()["errors"], [{"line": 2, "error": "Wrong date"}])
        with self.assertRaises(ValidationError):
            Return._from_payload({**following, "revision": 0}, self.lodge_b)
        with self.assertRaises(ValidationError):
            Return._from_payload({**payload, "uuid": str(uuid.uuid4())}, self.lodge_b)
        second = Return._from_payload(following, self.lodge_b)
        self.assertEqual(second.previous_revision_id, received)
        with self.assertRaises(ValidationError):
            Return._from_payload({**self._travel(second), "type": "annual"}, self.lodge_b)
        with self.assertRaises(ValidationError):
            Return._from_payload({**self._travel(second), "rectifies": str(uuid.uuid4())}, self.lodge_b)

    def test_answer_from_another_system(self):
        record = self._send_return("officers")
        answer = {"uuid": record.uuid, "state": "returned", "date": "2026-01-02", "note": None, "errors": [{"line": 3, "error": "No"}, {"line": 99, "error": "x"}]}
        self.env["fraternity.return"]._from_answer(answer, self.lodge_a)
        self.assertEqual((record.state, record.line_ids[2].error), ("returned", "No"))
        self.env["fraternity.return"]._from_answer({**answer, "state": "accepted"}, self.lodge_a)
        self.assertEqual(record.state, "returned", "an answer is final")

    def test_request_there_and_back(self):
        Request = self.env["fraternity.request"]
        candidate = self._create_candidate(self.lodge_a)
        request = candidate._open_requests(send=True)
        payload = request._to_payload()
        remote_uuid = str(uuid.uuid4())
        self.grand.member_number_mode = "auto"
        received = Request._from_payload({**payload, "uuid": remote_uuid}, self.lodge_b)
        self.assertEqual(Request._from_payload({**payload, "uuid": remote_uuid}, self.lodge_b), received)
        self.assertEqual((received.subject_name, received.degree_id, received.name), (candidate.name, self.degree_1, request.name))
        received._grant()
        answer = received._to_answer()
        self.assertTrue(answer["number"])
        received.number_given = False  # both systems are the same database here
        Request._from_answer({**answer, "uuid": request.uuid}, self.lodge_a)
        self.assertEqual((request.state, candidate.number), ("granted", answer["number"]))
        with self.assertRaises(ValidationError):
            Request._from_answer({**answer, "uuid": str(uuid.uuid4())}, self.lodge_a)

    def test_cancellation_from_another_system(self):
        Request = self.env["fraternity.request"]
        request = self._create_candidate(self.lodge_a)._open_requests(send=True)
        Request._from_cancellation({"uuid": request.uuid}, self.lodge_b)
        self.assertEqual(request.state, "sent", "another body cannot cancel it")
        Request._from_cancellation({"uuid": request.uuid}, self.lodge_a)
        self.assertEqual((request.state, request.birth_date), ("cancelled", False))
