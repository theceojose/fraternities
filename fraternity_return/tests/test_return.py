from dateutil.relativedelta import relativedelta

from odoo import Command
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tests import tagged

from .common import ReturnCommon


@tagged("post_install", "-at_install")
class TestReturn(ReturnCommon):
    def _give_back(self, record, user=None, note=None, errors=None):
        wizard = self._as(self.env["fraternity.return.answer.wizard"], user or self.user_grand).create({"return_id": record.id, "note": note})
        for line in wizard.line_ids:
            line.error = (errors or {}).get(line.line_id.id)
        wizard.action_return()

    def test_movements_from_draft_to_accepted(self):
        record = self._new_return()
        self.assertEqual(set(record.line_ids.mapped("kind")), {"movement", "degree"})
        self.assertEqual(len(record.line_ids.filtered(lambda l: l.kind == "movement")), 4)
        self.assertEqual(len(record.line_ids.filtered(lambda l: l.kind == "degree")), 10)
        with self.assertRaises(UserError):
            record.action_send()
        with self.assertRaises(AccessError):
            record.action_approve()
        self._as(record, self.user_presiding_a).action_approve()
        self.assertEqual((record.approved_by_id, record.approved_by_name), (self.user_presiding_a, self.user_presiding_a.name))
        with self.assertRaises(UserError):
            record.action_collect()
        record.action_send()
        self._as(record, self.user_grand).action_accept()
        self.assertEqual((record.state, record.answered_by_id), ("accepted", self.user_grand))
        # What has been declared is not declared again.
        self.assertFalse(self._new_return().line_ids)

    def test_an_empty_return_is_not_approved(self):
        record = self._new_return(date_to=self.today - relativedelta(years=19))
        with self.assertRaises(ValidationError):
            self._as(record, self.user_presiding_a).action_approve()

    def test_returned_whole_and_corrected(self):
        movement = self._move(self._membership(self.novice_a, self.lodge_a), "fraternity.movement_type_leave", self.day, date_end=self.today)
        record = self._send_return()
        line = record.line_ids.filtered(lambda l: l.movement_id == movement)
        self._give_back(record, note="One line", errors={line.id: "He was suspended that day"})
        self.assertEqual((record.state, line.error), ("returned", "He was suspended that day"))
        self.assertFalse((record.line_ids - line).filtered("error"))
        movement.action_cancel()
        second = self.env["fraternity.return"].browse(record.action_correct()["res_id"])
        self.assertEqual((second.revision, second.previous_revision_id, second.series, second.state), (2, record, record.series, "draft"))
        self.assertNotIn(movement, second.line_ids.movement_id)
        self.assertEqual(record.action_correct()["res_id"], second.id, "one correction only")
        self._as(second, self.user_presiding_a).action_approve()
        self._as(second, self.user_secretary_a).action_send()
        self._as(second, self.user_grand).action_accept()
        self.assertEqual((record.state, second.state), ("returned", "accepted"))

    def test_giving_back_needs_a_reason(self):
        record = self._send_return("officers")
        with self.assertRaises(UserError):
            self._give_back(record)

    def test_a_declared_movement_that_is_cancelled_is_declared_too(self):
        movement = self._move(self._membership(self.novice_a, self.lodge_a), "fraternity.movement_type_leave", self.day, date_end=self.today)
        self._as(self._send_return(), self.user_grand).action_accept()
        movement.action_cancel()
        line = self._new_return().line_ids
        self.assertEqual(line.data["reverses"], movement.uuid)

    def test_a_declared_degree_that_is_cancelled_is_declared_once(self):
        self._as(self._send_return(), self.user_grand).action_accept()
        award = self.novice_a.award_ids
        self._as(award, self.user_secretary_a).action_cancel()
        record = self._send_return()
        self.assertEqual((record.line_ids.award_id, record.line_ids.data["cancelled"]), (award, True))
        self.assertIn("Cancelled", record.line_ids.description)
        self._as(record, self.user_grand).action_accept()
        self.assertFalse(self._new_return().line_ids)

    def test_officers(self):
        record = self._send_return("officers")
        offices = {line.data["office"]: line.member_number for line in record.line_ids}
        self.assertEqual(offices, {"presiding": "1001", "secretary": "1002", "treasurer": "1003"})
        self._as(record, self.user_grand).action_accept()

    def test_annual_counts_the_last_day_of_the_period(self):
        membership = self._membership(self.novice_a, self.lodge_a)
        self._move(membership, "fraternity.movement_type_leave", self.day, date_end=self.today + relativedelta(months=1))
        before = self._new_return("annual", date_to=self.day - relativedelta(days=1))
        after = self._new_return("annual")

        def counts(record):
            return {line.data["category"]: line.quantity for line in record.line_ids.filtered(lambda l: l.kind == "count") if line.quantity}

        self.assertEqual(counts(before), {"principal": 4})
        self.assertEqual(counts(after), {"principal": 3, "leave": 1})
        self.assertEqual(len(after.line_ids.filtered(lambda l: l.kind == "member")), 4)
        self.assertIn("On leave", after.line_ids.filtered(lambda l: l.member_number == "1004").description)

    def test_what_was_accepted_does_not_change(self):
        record = self._send_return("annual")
        self._as(record, self.user_grand).action_accept()
        self.novice_a.partner_id.name = "Another Name"
        self.assertIn("Diego Norte Gil", record.line_ids.mapped("member_name"))
        with self.assertRaises(UserError):
            record.write({"note": "x"})
        with self.assertRaises(UserError):
            record.unlink()
        with self.assertRaises(AccessError):
            self._rpc(self.user_secretary_a, "fraternity.return.line", "write", record.line_ids[0].ids, {"error": "x"})
        with self.assertRaises(AccessError):
            self._rpc(self.user_secretary_a, "fraternity.return", "write", record.ids, {"line_ids": [Command.clear()]})

    def test_rectification_points_to_the_original(self):
        record = self._send_return("officers")
        with self.assertRaises(UserError):
            record.action_rectify()
        self._as(record, self.user_grand).action_accept()
        self._install(self.novice_a, self.lodge_a, self.office_secretary, self.today)
        new = self._as(self.env["fraternity.return"].browse(record.action_rectify()["res_id"]), self.user_secretary_a)
        self.assertEqual((new.rectifies_id, new.revision), (record, 1))
        self.assertNotEqual(new.series, record.series)
        self._as(new, self.user_presiding_a).action_approve()
        new.action_send()
        self.assertEqual(record.state, "accepted")
        self._as(new, self.user_grand).action_accept()
        self.assertEqual((record.state, new.state), ("rectified", "accepted"))

    def test_who_reads_and_who_answers(self):
        record = self._new_return("officers")
        record.sudo().superior_body_id = self.grand  # known before it is sent, for whatever reason
        Return = self.env["fraternity.return"]
        for user in (self.user_grand, self.user_secretary_b):
            self.assertFalse(self._as(Return, user).search([("id", "=", record.id)]))
            self.assertFalse(self._as(self.env["fraternity.return.line"], user).search([("return_id", "=", record.id)]))
        self._as(record, self.user_presiding_a).action_approve()
        self.assertFalse(self._as(Return, self.user_grand).search([("id", "=", record.id)]))
        record.action_send()
        self.assertTrue(self._as(Return, self.user_grand).search([("id", "=", record.id)]))
        self.assertTrue(self._as(self.env["fraternity.return.line"], self.user_grand).search([("return_id", "=", record.id)]))
        self.assertFalse(self._as(Return, self.user_secretary_b).search([("id", "=", record.id)]))
        self.assertFalse(self._as(self.env["fraternity.return.line"], self.user_secretary_b).search([("return_id", "=", record.id)]))
        for user in (self.user_secretary_a, self.user_presiding_a, self.user_secretary_b, self.user_supervisor):
            with self.assertRaises(AccessError):
                self._rpc(user, "fraternity.return", "action_accept", record.ids)
        grand_presiding = self._create_officer_user("keeper.grand", self.grand, "presiding")
        with self.assertRaises(AccessError):
            self._rpc(grand_presiding, "fraternity.return", "action_approve", record.ids)
        self._rpc(grand_presiding, "fraternity.return", "action_accept", record.ids)
        self.assertEqual(record.state, "accepted")

    def test_the_drafts_of_another_lodge(self):
        record = self._new_return("officers")
        request = self.env["fraternity.request"].create({"body_id": self.lodge_a.id, "kind": "other", "reason": "Ours"})
        for draft in (record, request):
            for user in (self.user_secretary_b, self.user_grand):
                for method, args in (("write", [{"date_to": str(self.today)}]), ("write", [{"deadline": str(self.today)}]), ("unlink", [])):
                    if method == "write" and args[0].keys() - draft._fields.keys():
                        continue
                    with self.assertRaises(AccessError, msg=f"{draft._name} {method}"):
                        self._rpc(user, draft._name, method, draft.ids, *args)
            self.assertTrue(draft.exists())

    def test_protected_fields(self):
        Return = self._as(self.env["fraternity.return"], self.user_secretary_a)
        with self.assertRaises(AccessError):
            Return.create({"state": "accepted"})
        with self.assertRaises(AccessError):
            Return.create({"line_ids": [Command.create({"kind": "count"})]})
        self.assertEqual(Return.with_context(default_state="approved", default_revision=7).create({}).revision, 1)
        with self.assertRaises(AccessError):
            Return.create({"body_id": self.lodge_b.id})

    def test_changing_the_period_empties_it(self):
        record = self._new_return("officers")
        record.date_to = self.today - relativedelta(days=1)
        self.assertFalse(record.line_ids)
        with self.assertRaises(ValidationError):
            self._as(record, self.user_presiding_a).action_approve()

    def test_destroyed_data_leaves_the_return_without_the_person(self):
        record = self._send_return("annual")
        self._as(record, self.user_grand).action_accept()
        line = record.line_ids.filtered(lambda l: l.member_number == "1004")
        self._move(self._membership(self.novice_a, self.lodge_a), "fraternity.movement_type_resignation")
        self.novice_a._block(self.today)
        self.env.flush_all()
        self.assertFalse(self._as(self.env["fraternity.return.line"], self.user_grand).search([("id", "=", line.id)]))
        self.novice_a._purge()
        self.assertTrue(line.exists())
        self.assertFalse(line.data or line.member_name or line.member_number)
        self.assertEqual(line.description, "Data destroyed")

    def test_annual_waits_for_the_movements_where_they_are_reported(self):
        self.patch(type(self.env["fraternity.body"]), "_must_report_movements", lambda body: True)
        annual = self._new_return("annual")
        with self.assertRaises(ValidationError):
            self._as(annual, self.user_presiding_a).action_approve()
        self._as(self._send_return(), self.user_grand).action_accept()
        self._as(annual, self.user_presiding_a).action_approve()
        self.assertEqual(annual.state, "approved")
