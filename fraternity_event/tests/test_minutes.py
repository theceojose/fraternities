import base64

from psycopg2 import IntegrityError

from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tests import Form, tagged
from odoo.tools import mute_logger

from .common import FraternityEventCommon


@tagged("post_install", "-at_install")
class TestMinutes(FraternityEventCommon):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.meeting = cls._hold(cls._meeting(-20, parts=[("Reading", None), ("Work", cls.degree_3)]), cls.master_a | cls.scribe_a)
        cls.following = cls._hold(cls._meeting(-5), cls.master_a | cls.scribe_a)
        cls.meeting.action_prepare_minutes()
        cls.all_minutes = cls.meeting.env["fraternity.minutes"].search([("event_id", "=", cls.meeting.id)])
        cls.minutes = cls.all_minutes.filtered(lambda m: not m.degree_id)

    def _approve(self, minutes):
        minutes.action_read()
        minutes.approved_event_id = self.following
        minutes.action_approve()

    def test_one_for_each_degree(self):
        self.assertEqual(self.all_minutes.degree_id, self.degree_3)
        self.assertEqual(len(self.all_minutes), 2)
        self.assertIn("Reading", self.minutes.content)
        self.assertNotIn("Work", self.minutes.content, "The general minutes do not say that there was more")
        self.meeting.action_prepare_minutes()
        self.assertEqual(self.minutes.search_count([("event_id", "=", self.meeting.id)]), 2)
        with mute_logger("odoo.sql_db"), self.assertRaises(IntegrityError), self.env.cr.savepoint():
            self.minutes.create({"event_id": self.meeting.id})

    def test_steps(self):
        minutes = self.minutes
        with self.assertRaises(UserError):
            minutes.action_approve()
        minutes.action_read()
        minutes.content = "<p>Corrected when it was read</p>"
        with self.assertRaises(UserError):
            minutes.action_approve()
        with self.assertRaises(ValidationError):
            minutes.approved_event_id = self.meeting
        minutes.approved_event_id = self.following
        with self.assertRaises(UserError):
            minutes.action_sign()
        minutes.action_approve()
        for values in ({"content": "<p>x</p>"}, {"number": "9"}, {"degree_id": self.degree_1.id}, {"approved_event_id": False}):
            with self.assertRaises(UserError):
                minutes.with_context(force=True).write(values)
        for values in ({"state": "draft"}, {"amends_id": minutes.id}, {"signature_ids": [(5, 0, 0)]}):
            with self.assertRaises(AccessError):
                minutes.write(values)
        with self.assertRaises(UserError):
            minutes.unlink()

    def test_signatures(self):
        self._approve(self.minutes)
        self.minutes.action_sign()
        self.assertEqual(self.minutes.state, "approved", "The presiding officer has not signed")
        with self.assertRaises(UserError):
            self.minutes.action_sign()
        self._as(self.minutes, self.user_presiding_a).action_sign()
        self.assertEqual(self.minutes.state, "signed")
        self.assertEqual(set(self.minutes.signature_ids.mapped("signer")), {self.scribe_a.name, self.master_a.name})
        self.assertFalse(self.minutes.altered)
        with self.assertRaises(AccessError):
            self.minutes.signature_ids[0].signer = "Somebody else"
        self.env.cr.execute("UPDATE fraternity_minutes SET content = '<p>Another story</p>' WHERE id = %s", [self.minutes.id])
        self.env.invalidate_all()
        self.assertTrue(self.minutes.altered)

    def test_amendment(self):
        self._approve(self.minutes)
        original = self.minutes.content
        action = self.minutes.action_amend()
        amendment = self.minutes.browse(action["res_id"])
        self.assertEqual((amendment.amends_id, amendment.state, amendment.event_id), (self.minutes, "draft", self.meeting))
        amendment.content = "<p>Where it says ten it must say twelve</p>"
        self._approve(amendment)
        self.assertEqual(self.minutes.content, original)
        with self.assertRaises(UserError):
            amendment.action_amend()

    def test_who_reads_them(self):
        """Not the treasurer, nor the supervision by any way."""
        self._approve(self.minutes)
        self.env["ir.attachment"].create({"name": "scan", "raw": b"x", "res_model": self.minutes._name, "res_id": self.minutes.id})
        self.assertTrue(self._as(self.minutes, self.user_presiding_a).content)
        with self.assertRaises(AccessError):
            self._as(self.all_minutes - self.minutes, self.user_presiding_a).number = "8"
        for user in (self.user_treasurer_a, self.user_supervisor):
            minutes = self._as(self.minutes, user, all_companies=True)
            for step in (
                lambda m: m.read(["content"]),
                lambda m: m.search([]),
                lambda m: m.action_sign(),
                lambda m: m.env["event.event"].search([("minutes_ids.content", "ilike", "e")]),
                lambda m: m.env["event.event"].search([("minutes_ids", "!=", False)]),
                lambda m: m.env["event.event"].browse(self.meeting.id).read(["minutes_ids"]),
                lambda m: m.env["fraternity.minutes.signature"].search([]),
            ):
                with self.assertRaises(AccessError):
                    step(minutes)
            with self.assertRaises(AccessError):
                minutes.env["ir.attachment"].search([("res_model", "=", "fraternity.minutes")])
            self.assertFalse(minutes.env["ir.attachment"].search([("name", "=", "scan")]))
            self.assertFalse(minutes.env["mail.message"].search([("model", "=", "fraternity.minutes")]))

    def test_other_lodge(self):
        meeting = self._hold(self._meeting(-20, body=self.lodge_b), self.master_b)
        with self.assertRaises(AccessError):
            self.minutes.create({"event_id": meeting.id, "content": "x"})
        with self.assertRaises(ValidationError):
            self.minutes.sudo().approved_event_id = self._hold(self._meeting(-2, body=self.lodge_b), self.master_b)

    def test_form(self):
        for user in (self.user_secretary_a, self.user_presiding_a):
            Form(self._as(self.minutes, user))

    def test_the_files_of_approved_minutes_are_closed(self):
        """The scanned copy is a file, and the files were changed on their own."""
        user, minutes = self.user_secretary_a, self.minutes
        minutes.write({"document": base64.b64encode(b"scan"), "document_name": "scan.pdf"})
        [image] = self._rpc(user, "ir.attachment", "create", [{"name": "x.png", "raw": b"x", "res_model": minutes._name, "res_id": minutes.id}])
        scan = self.env["ir.attachment"].sudo().search(
            [("res_model", "=", minutes._name), ("res_id", "=", minutes.id), ("res_field", "=", "document")]
        )
        self._rpc(user, "ir.attachment", "write", [image], {"name": "y.png"})  # a draft is still written
        self._approve(minutes)
        for approved_or_signed in ("approved", "signed"):
            self.assertEqual(minutes.state, approved_or_signed)
            for attachment in (scan.id, image):
                self.assertTrue(self._rpc(user, "ir.attachment", "read", [attachment], ["name"]))
                for method, arguments in (
                    ("write", [{"datas": base64.b64encode(b"forged")}]),
                    ("write", [{"res_id": 0}]),
                    ("write", [{"res_field": False}]),
                    ("unlink", []),
                ):
                    with self.assertRaises(AccessError), self.env.cr.savepoint():
                        self._rpc(user, "ir.attachment", method, [attachment], *arguments)
            for values in ({"res_field": "document"}, {}):
                with self.assertRaises(AccessError), self.env.cr.savepoint():
                    self._rpc(user, "ir.attachment", "create", [{"name": "z", "raw": b"z", "res_model": minutes._name, "res_id": minutes.id, **values}])
            if approved_or_signed == "approved":
                minutes.action_sign()
                self._as(minutes, self.user_presiding_a).action_sign()
        self.assertEqual(base64.b64decode(minutes.with_context(bin_size=False).document), b"scan")
        self.assertFalse(minutes.altered)

    def test_defaults_do_not_sign_nor_amend(self):
        """They come from the context, or from "Set as default"."""
        user = self.user_secretary_a
        values = {"event_id": self.following.id, "content": "<p>x</p>"}
        context = {"default_state": "signed", "default_amends_id": self.minutes.id}
        [record] = self._rpc(user, "fraternity.minutes", "create", [values], context=context)
        minutes = self.env["fraternity.minutes"].browse(record)
        self.assertEqual((minutes.state, minutes.amends_id.id), ("draft", False))
        minutes.unlink()
        self._rpc(user, "ir.default", "set", "fraternity.minutes", "state", "signed", True)
        [record] = self._rpc(user, "fraternity.minutes", "create", [values])
        self.assertEqual(self.env["fraternity.minutes"].browse(record).state, "draft")

    def test_nobody_learns_that_there_are_minutes_above_his_degree(self):
        """The unique index answered before the rule did."""
        self.env["fraternity.degree.award"].search(
            [("member_id", "=", self.scribe_a.id), ("degree_id", "=", self.degree_3.id)]
        ).write({"state": "cancelled"})
        self.env.flush_all()
        self.env.invalidate_all()
        answers = set()
        for meeting in (self.meeting, self.following):  # only the first one has them
            with self.assertRaises(AccessError) as caught, self.env.cr.savepoint():
                self._rpc(
                    self.user_secretary_a, "fraternity.minutes", "create", [{"event_id": meeting.id}], context={"default_degree_id": self.degree_3.id}
                )
            answers.add(str(caught.exception))
        self.assertEqual(len(answers), 1)
