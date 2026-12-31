from dateutil.relativedelta import relativedelta

from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tests import tagged

from .common import FraternityGrandCommon


@tagged("post_install", "-at_install")
class TestRequestsAnswered(FraternityGrandCommon):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        Type = cls.env["fraternity.movement.type"]

        def movement_type(name, code, **values):
            return Type.create({"name": name, "code": code, "order_id": cls.order.id, **values})

        cls.type_admission = movement_type(
            "Lighting", "lighting", kind="admission", membership_state="active", authorization="registration", authority="Great Light"
        )
        cls.type_reserved = movement_type(
            "Relighting", "relight", kind="reinstatement", membership_state="active", authorization="authorization", authority="Great Keeper"
        )
        cls.type_foreign = movement_type(
            "From another light", "foreign", kind="affiliation", membership_state="active", authorization="authorization", authority="Great Keeper", from_outside=True
        )
        cls.type_irregular = movement_type(
            "Regularization", "regularization", kind="affiliation", membership_state="active", authorization="authorization", authority="Great Keeper", from_outside=True
        )

    def _answer(self, request, user, decision="grant", **values):
        wizard = self._as(self.env["fraternity.request.answer.wizard"], user).create({"request_id": request.id, "decision": decision, **values})
        return wizard.action_answer()

    def _reinstate(self):
        """Diego left, and asks to come back."""
        membership = self._membership(self.novice_a, self.lodge_a)
        self._move(membership, "fraternity.movement_type_resignation", day=self.today - relativedelta(days=20))
        movement = self._as(self.env["fraternity.movement"], self.user_secretary_a).create({"membership_id": membership.id, "type_id": self.type_reserved.id})
        movement.action_confirm()
        return membership, movement

    def test_who_answers_comes_from_the_rules(self):
        self.assertEqual(self.type_reserved.authority_role, "grand_master")
        self.assertEqual(self.type_admission.authority_role, "grand_secretary")
        self.assertEqual(self.degree_2.rule_ids.dispensation_role, "grand_master")
        self.assertTrue(self.type_irregular.accepts_unrecognized)
        self.assertFalse(self.type_foreign.accepts_unrecognized)

    def test_a_movement_waits_and_goes_on(self):
        membership, movement = self._reinstate()
        self.assertEqual((movement.state, membership.state), ("waiting", "ended"))
        request = movement.sudo().request_ids
        self.assertEqual(request.state, "sent")
        # By hand it is no longer possible.
        with self.assertRaises(UserError):
            movement.write({"authorization_ref": "GM/1", "authorization_date": self.today})
        movement.sudo().write({"authorization_ref": "GM/1", "authorization_date": self.today})
        movement.action_confirm()
        self.assertEqual(movement.state, "waiting")
        # Reserved to the Grand Master.
        for user in (self.user_grand_secretary, self.user_grand_treasurer):
            with self.assertRaises(AccessError):
                self._answer(request, user)
        self.assertTrue(self.grand.activity_ids.filtered(lambda a: a.user_id == self.user_grand_master))
        self._answer(request, self.user_grand_master, reference="GM/2")
        self.assertEqual((movement.state, membership.state, movement.authorization_ref), ("done", "active", "GM/2"))

    def test_what_was_authorized_does_not_change(self):
        membership, movement = self._reinstate()
        request = movement.sudo().request_ids
        request.sudo()._grant("GM/3")
        self.assertEqual(movement.state, "done")
        other = self._as(self.env["fraternity.movement"], self.user_secretary_a).create({"membership_id": membership.id, "type_id": self.type_reserved.id})
        request.movement_id = other
        self.assertTrue(other._is_authorized())
        other.date_effective = self.today - relativedelta(days=3)
        self.assertFalse(other._is_authorized(), "An earlier date was not authorized")

    def test_a_refusal(self):
        membership, movement = self._reinstate()
        self._answer(movement.sudo().request_ids, self.user_grand_master, "refuse", note="Not yet")
        self.assertEqual((movement.state, membership.state), ("refused", "ended"))

    def test_the_number_of_a_candidate(self):
        self.grand.member_number_mode = "auto"
        candidate = self._candidate(self.lodge_a, state="accepted")
        candidate.write({"admission_date": self.today, "admission_degree_id": self.degree_1.id})
        mine = self._as(candidate, self.user_secretary_a)
        with self.assertRaises(UserError):
            mine.action_assign_number()
        with self.assertRaises(ValidationError):
            mine.action_admit()
        with self.assertRaises(UserError):
            mine.registration_ref = "By hand"
        mine.action_request_registration()
        request = candidate.request_ids
        self._as(request, self.user_secretary_a).action_send()
        self._answer(request, self.user_grand_secretary)
        self.assertTrue(candidate.number)
        mine.action_admit()
        self.assertEqual(candidate.membership_id.number, candidate.number)

    def test_a_number_typed_by_the_grand_secretary(self):
        candidate = self._candidate(self.lodge_a, state="accepted")
        mine = self._as(candidate, self.user_secretary_a)
        with self.assertRaises(UserError):
            mine._set_received_number("555", "Letter")
        mine.action_request_registration()
        self._as(candidate.request_ids, self.user_secretary_a).action_send()
        self._answer(candidate.request_ids, self.user_grand_secretary, number="555")
        self.assertEqual(candidate.number, "555")

    def test_a_dispensation(self):
        membership = self._membership(self.novice_a, self.lodge_a)
        self.novice_a.award_ids.sudo().date = self.today - relativedelta(days=10)
        award = self._as(self.env["fraternity.degree.award"], self.user_secretary_a).create({"membership_id": membership.id, "degree_id": self.degree_2.id})
        with self.assertRaises(UserError):
            award.write({"dispensation": True, "dispensation_reason": "He travels", "dispensation_ref": "By hand"})
        award.write({"dispensation": True, "dispensation_reason": "He travels"})
        award.action_request_dispensation()
        request = award.sudo().request_ids
        self._as(request, self.user_secretary_a).action_send()
        with self.assertRaises(AccessError):
            self._answer(request, self.user_grand_secretary)
        self._answer(request, self.user_grand_master)
        self._as(award, self.user_presiding_a).action_approve()
        award.action_done()
        self.assertEqual(award.state, "done")

    def test_the_province_gives_its_opinion(self):
        candidate = self._candidate(self.lodge_c, state="accepted")
        self._as(candidate, self.user_secretary_c).action_request_registration()
        request = candidate.request_ids
        self._as(request, self.user_secretary_c).action_send()
        with self.assertRaises(UserError):
            self._answer(request, self.user_grand_secretary, number="556")
        with self.assertRaises(AccessError):
            self._answer(request, self.user_provincial, number="556")
        self._answer(request, self.user_provincial, "favourable", note="Good reports")
        self._answer(request, self.user_grand_secretary, number="556")
        self.assertEqual(candidate.number, "556")

    def _arrive(self, movement_type, **origin):
        wizard = self._as(self.env["fraternity.member.add.wizard"], self.user_secretary_a).create(
            {
                "body_id": self.lodge_a.id,
                "from_outside": True,
                "type_id": movement_type.id,
                "name": "Simon Lejos Prado",
                "email": "simon@example.com",
                "number": "7001",
                "date_joined": self.today,
                **origin,
            }
        )
        wizard.action_add()
        return self.env["fraternity.entry.request"].search([("name", "=", "Simon Lejos Prado")], order="id desc", limit=1)

    def test_from_another_jurisdiction(self):
        with self.assertRaises(ValidationError):
            self._arrive(self.type_foreign)
        entry = self._arrive(self.type_foreign, origin_name="Light of Farland")
        request = entry.request_ids
        self.assertIn("Light of Farland", request.details)
        with self.assertRaises(UserError):
            self._as(entry, self.user_secretary_a).write({"authorization_ref": "x"})
        with self.assertRaises(UserError):
            self._as(entry, self.user_secretary_a).action_confirm()
        with self.assertRaises(UserError):
            self._answer(request, self.user_grand_master)
        known = self._as(self.env["fraternity.recognized.body"], self.user_grand_secretary).create({"name": "Light of Farland"})
        self.assertEqual((known.body_id, known.state), (self.grand, "pending"))
        with self.assertRaises(UserError):
            self._answer(request, self.user_grand_master, recognized_body_id=known.id)
        self.assertEqual(entry.state, "waiting")
        known.state = "recognized"
        self._answer(request, self.user_grand_master, recognized_body_id=known.id)
        self.assertEqual((entry.state, entry.membership_id.state), ("done", "active"))

    def test_a_regularization_has_no_recognized_origin(self):
        entry = self._arrive(self.type_irregular, origin_name="A light without a chart")
        self._answer(entry.request_ids, self.user_grand_master)
        self.assertEqual(entry.state, "done")

    def test_the_list_of_another_superior_body(self):
        other = self._create_body("Another Light", "00", self.type_grand)
        foreign = self.env["fraternity.recognized.body"].create({"name": "Farland", "body_id": other.id})
        self.assertFalse(self._as(self.env["fraternity.recognized.body"], self.user_secretary_a).search([]))
        with self.assertRaises(AccessError):
            self._arrive(self.type_foreign, recognized_body_id=foreign.id)

    def test_a_debt_stops_the_requests(self):
        candidate = self._candidate(self.lodge_a, state="accepted")
        self._as(candidate, self.user_secretary_a).action_request_registration()
        request = self._as(candidate.request_ids, self.user_secretary_a)
        since = self.today - relativedelta(months=8)
        self.patch(type(self.lodge_a), "_get_capita_debt", lambda body: (50.0, since))
        with self.assertRaises(ValidationError):
            request.action_send()
        self.grand.debt_policy = "warn"
        request.invalidate_recordset()
        self.assertTrue(request.debt_warning)
        request.action_send()
        self.assertEqual(request.state, "sent")

    def test_a_duplicate(self):
        self.env["fraternity.diploma.template"].create({"name": "Diploma", "body_id": self.grand.id, "degree_ids": [(4, self.degree_1.id)]})
        award = self.novice_a.award_ids
        diploma = self.env["fraternity.diploma"]._issue(award)
        Request = self._as(self.env["fraternity.request"], self.user_secretary_a)
        request = Request.create({"kind": "duplicate", "diploma_id": diploma.id, "reason": "It was lost"})
        request.action_send()
        self.assertEqual(request.subject_name, "Diego Norte Gil")
        self._answer(request, self.user_grand_secretary)
        duplicate = award.diploma_ids - diploma
        self.assertEqual((duplicate.duplicate_of_id, duplicate.number), (diploma, "D/00002"))

    def test_returns_are_for_the_grand_secretary(self):
        record = self._as(self.env["fraternity.return"], self.user_secretary_a).create({"type": "officers"})
        record.action_collect()
        self._as(record, self.user_presiding_a).action_approve()
        record.action_send()
        with self.assertRaises(AccessError):
            self._as(record, self.user_grand_master).action_accept()
        self._as(record, self.user_grand_secretary).action_accept()
        self.assertEqual(record.state, "accepted")

    def test_a_superior_body_outside_the_system(self):
        """Without somebody who answers here, the letters are written down as before."""
        self.grand.answers_requests = False
        _membership, movement = self._reinstate()
        movement.write({"authorization_ref": "GM/9", "authorization_date": self.today})
        movement.action_confirm()
        self.assertEqual(movement.state, "done")
