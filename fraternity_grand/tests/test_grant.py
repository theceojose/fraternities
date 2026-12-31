from datetime import date, datetime, time, timedelta
from unittest.mock import patch

from odoo import fields
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tests import tagged

from .common import FraternityGrandCommon


@tagged("post_install", "-at_install")
class TestAccessGrant(FraternityGrandCommon):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.candidate = cls.env["fraternity.candidate"].create({"name": "Lucas Nuevo Rio", "email": "lucas@example.com", "body_id": cls.lodge_c.id})
        cls.report = cls.env["fraternity.candidate.report"].create({"candidate_id": cls.candidate.id, "content": "Text"})
        cls.other = cls.env["fraternity.candidate"].create({"name": "Marcos Nuevo Mar", "body_id": cls.lodge_a.id})
        event = cls.env["event.event"].create(
            {"body_id": cls.lodge_c.id, "meeting_type_id": cls.meeting_type.id, "date_begin": datetime.combine(cls.today, time(19)), "date_tz": "UTC"}
        )
        cls.minutes = cls.env["fraternity.minutes"].create({"event_id": event.id, "content": "<p>Text</p>", "number": "7"})
        cls.signature = cls.env["fraternity.minutes.signature"].create(
            {"minutes_id": cls.minutes.id, "user_id": cls.user_secretary_c.id, "signer": "Gaspar", "office": "Secretary", "content_hash": "0"}
        )
        cls.supervisor = cls.user_provincial_supervision

    def _read(self, record, user=None):
        """As a new request: without the cache of the previous one."""
        self.env.flush_all()
        self.env.invalidate_all()
        return self._as(self.env[record._name], user or self.supervisor, all_companies=True).search([("id", "=", record.id)])

    def _at(self, moment):
        return patch.object(fields.Datetime, "now", lambda *args: moment.replace(microsecond=0))

    def test_closed_without_a_reason(self):
        for record in (self.candidate, self.report, self.minutes):
            self.assertFalse(self._read(record))
            with self.assertRaises(AccessError):
                self._as(record, self.supervisor, all_companies=True).read(["display_name"])

    def test_opening(self):
        grant = self._grant(self.supervisor, self.lodge_c)
        self.assertEqual(self._read(self.candidate).name, "Lucas Nuevo Rio")
        self.assertTrue(self._read(self.report))
        for record in (self.minutes, self.signature):
            self.assertFalse(self._read(record), "The minutes need their own reason")
        self.assertFalse(self._read(self.other), "Nor the candidates of another lodge")
        for record in (self.candidate, self.report):
            self.assertFalse(self._read(record, self.user_grand_secretary_supervision), "It is for whoever wrote the reason")
        with self.assertRaises(AccessError):
            self._as(self.candidate, self.supervisor, all_companies=True).write({"name": "x"})
        self.assertEqual(grant.date_end - grant.date_start, timedelta(days=7))

    def test_minutes(self):
        grant = self._grant(self.supervisor, self.lodge_c, "minutes")
        self.assertEqual(self._read(self.minutes).number, "7")
        self.assertEqual(grant.log_ids.res_id, self.minutes.id)
        self.assertTrue(self._read(self.signature))
        for record in (self.candidate, self.report):
            self.assertFalse(self._read(record))
        for record in (self.minutes, self.signature):
            self.assertFalse(self._read(record, self.user_grand_secretary_supervision))

    def test_it_expires_to_the_second_without_a_restart(self):
        """Odoo caches the domain of a rule. The time must not be in that cache."""
        grant = self._grant(self.supervisor, self.lodge_c)
        self.assertTrue(self._read(self.candidate))
        with self._at(grant.date_end - timedelta(seconds=1)):
            self.assertTrue(self._read(self.candidate))
        with self._at(grant.date_end + timedelta(seconds=1)):
            self.assertFalse(self._read(self.candidate))
            self.assertFalse(self._as(self.candidate, self.supervisor, all_companies=True).has_access("read"))
            self.assertFalse(grant.with_context(x=1).is_open)
        self.assertTrue(self._read(self.candidate), "The cache does not keep it closed either")

    def test_everything_expires(self):
        for subject, records in (("candidates", (self.candidate, self.report)), ("minutes", (self.minutes, self.signature))):
            grant = self._grant(self.supervisor, self.lodge_c, subject)
            for record in records:
                self.assertTrue(self._read(record))
                with self._at(grant.date_end + timedelta(seconds=1)):
                    self.assertFalse(self._read(record))

    def test_whoever_is_in_another_time_zone(self):
        grant = self._grant(self.supervisor, self.lodge_c)
        for zone in ("Pacific/Auckland", "America/Los_Angeles"):
            self.supervisor.tz = zone
            record = self._as(self.candidate, self.supervisor, all_companies=True).with_context(tz=zone)
            with self._at(grant.date_end - timedelta(minutes=1)):
                self.assertTrue(record.has_access("read"))
            with self._at(grant.date_end + timedelta(minutes=1)):
                self.assertFalse(record.has_access("read"))

    def test_closing_before_time(self):
        grant = self._grant(self.supervisor, self.lodge_c)
        with self.assertRaises(AccessError):
            self._as(grant, self.user_grand_secretary_supervision, all_companies=True).action_end()
        with self._at(datetime.now() + timedelta(hours=1)):
            self._as(grant, self.supervisor, all_companies=True).action_end()
            self.assertFalse(self._read(self.candidate))

    def test_the_lodge_sees_who_when_and_why(self):
        self._grant(self.supervisor, self.lodge_c)
        self.env.invalidate_all()
        self._rpc(self.supervisor, "fraternity.candidate", "web_read", self.candidate.ids, {"name": {}})
        self._rpc(self.supervisor, "fraternity.candidate", "web_read", self.candidate.ids, {"name": {}})
        for user in (self.user_secretary_c, self.user_presiding_c):
            grant = self._as(self.env["fraternity.access.grant"], user).search([])
            self.assertIn("complaint", grant.reason)
            self.assertIn("Kilian Alto Este", grant.office)
            self.assertEqual(grant.log_ids.record_name, "Lucas Nuevo Rio")
            self.assertEqual(grant.log_count, 1, "One line, although the screen asks twice")
            tasks = self.env["mail.activity"].search([("user_id", "=", user.id), ("res_model", "=", "fraternity.body")])
            self.assertIn("complaint", tasks.note)
        self.assertFalse(self._as(self.env["fraternity.access.grant"], self.user_secretary_a).search([]))

    def test_an_export_is_registered(self):
        self.supervisor.group_ids += self.env.ref("base.group_allow_export")
        grant = self._grant(self.supervisor, self.lodge_c)
        self.env.invalidate_all()
        self._rpc(self.supervisor, "fraternity.candidate", "export_data", self.candidate.ids, ["name"])
        self.assertIn("export", grant.log_ids.mapped("operation"))
        self._rpc(self.supervisor, "fraternity.candidate", "formatted_read_group", [], ["name"], ["__count"])
        self.assertIn("list", grant.log_ids.mapped("operation"))

    def test_a_search_by_name_is_registered(self):
        grant = self._grant(self.supervisor, self.lodge_c)
        self.env.invalidate_all()
        self._rpc(self.supervisor, "fraternity.candidate", "name_search", "Lucas")
        self.assertEqual(grant.log_ids.res_id, self.candidate.id)

    def test_a_question_is_registered(self):
        """Neither the filter of a search nor a count read any value, and they tell it."""
        for call, operation in (
            (("search", [("name", "ilike", "luc")]), "read"),
            (("search_count", [("name", "ilike", "luc")]), "list"),
            (("search_count", [("name", "ilike", "nobody")]), "list"),
        ):
            grant = self._grant(self.supervisor, self.lodge_c)
            self.env.invalidate_all()
            self._rpc(self.supervisor, "fraternity.candidate", *call)
            self.assertEqual(grant.log_ids.operation, operation, str(call))
            grant.sudo().log_ids.unlink()

    def test_the_degree_is_asked_too(self):
        """A reason does not open the minutes of a degree that the officer does not hold."""
        self._grant(self.supervisor, self.lodge_c, "minutes")
        for degree, visible in ((self.degree_3, True), (self.degree_study, False)):
            self.minutes.degree_id = degree
            for record in (self.minutes, self.signature):
                self.assertEqual(bool(self._read(record)), visible, degree.name)

    def test_a_lodge_that_changes_province_is_closed_at_once(self):
        for subject in ("candidates", "minutes"):
            self._grant(self.supervisor, self.lodge_c, subject)
        self.lodge_c.parent_id = self.grand
        self.env.flush_all()
        for record in (self.candidate, self.report, self.minutes, self.signature):
            self.assertFalse(self._read(record))
        with self.assertRaises(AccessError):
            self._grant(self.supervisor, self.lodge_c)

    def test_a_file_opened_by_its_address_is_registered(self):
        file = self.env["ir.attachment"].create({"name": "petition.pdf", "raw": b"x", "res_model": "fraternity.candidate", "res_id": self.candidate.id})
        binary = self.env(user=self.supervisor.id, context={"allowed_company_ids": self.supervisor.company_ids.ids})["ir.binary"]
        with self.assertRaises(AccessError):
            binary._find_record(res_model="ir.attachment", res_id=file.id)
        grant = self._grant(self.supervisor, self.lodge_c)
        binary._find_record(res_model="ir.attachment", res_id=file.id)
        self.assertEqual(grant.log_ids.res_id, self.candidate.id)

    def test_nobody_edits_the_trace(self):
        grant = self._grant(self.supervisor, self.lodge_c)
        self._read(self.candidate).read(["name"])
        for user in (self.supervisor, self.user_secretary_c, self.user_presiding_c):
            for record, values in ((grant, {"reason": "Another reason"}), (grant.log_ids, {"operation": "list"})):
                with self.assertRaises(AccessError):
                    self._as(record, user, all_companies=True).write(values)
                with self.assertRaises(AccessError):
                    self._as(record, user, all_companies=True).unlink()

    def test_the_values_are_not_chosen(self):
        Grant = self._as(self.env["fraternity.access.grant"], self.supervisor, all_companies=True)
        grant = Grant.create(
            {
                "body_id": self.lodge_c.id,
                "subject": "minutes",
                "reason": "A long enough reason",
                "user_id": self.user_grand_secretary_supervision.id,
                "date_end": datetime(2099, 1, 1),
            }
        )
        self.assertEqual(grant.user_id, self.supervisor)
        self.assertLess(grant.date_end.date(), date(2090, 1, 1))
        with self.assertRaises(ValidationError):
            self._grant(self.supervisor, self.lodge_c, reason="ok")
        with self.assertRaises(AccessError):
            self._grant(self.supervisor, self.lodge_a)
        for user in (self.user_grand_secretary, self.user_secretary_c):
            with self.assertRaises(AccessError):
                self._grant(user, self.grand if user == self.user_grand_secretary else self.lodge_c)
        with self.assertRaises(UserError), self._at(grant.date_end + timedelta(days=1)):
            grant.with_user(self.supervisor).action_end()

    def test_an_erased_candidate_leaves_no_name(self):
        grant = self._grant(self.supervisor, self.lodge_c)
        self._read(self.candidate).read(["name"])
        self.candidate.unlink()
        self.env.invalidate_all()
        self.assertNotIn("Lucas", grant.log_ids.record_name)
