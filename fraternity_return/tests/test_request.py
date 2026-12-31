from dateutil.relativedelta import relativedelta

from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tests import Form, tagged

from .common import ReturnCommon


@tagged("post_install", "-at_install")
class TestRequest(ReturnCommon):
    def _ask(self, candidate, send=True):
        action = self._as(candidate, self.user_secretary_a).action_request_registration()
        request = self._as(self.env["fraternity.request"].browse(action["res_id"]), self.user_secretary_a)
        if send:
            request.action_send()
        return request

    def _answer(self, request, user, decision="grant", **values):
        wizard = self._as(self.env["fraternity.request.answer.wizard"], user).create(
            {"request_id": request.id, "decision": decision, **values}
        )
        wizard.action_answer()

    # Registration ------------------------------------------------------------

    def test_registration_gives_the_next_number(self):
        self.grand.member_number_mode = "auto"
        candidate = self._create_candidate(self.lodge_a)
        with self.assertRaises(UserError):
            self._as(candidate, self.user_secretary_a).action_assign_number()
        request = self._ask(candidate)
        self.assertEqual((request.state, request.superior_body_id), ("sent", self.grand))
        self.assertEqual((request.subject_name, str(request.birth_date), request.degree_id), ("Elena Norte Paz", "1990-05-04", self.degree_1))
        self.assertTrue(request.name.startswith("S/"))
        expected = self.grand.sudo().member_sequence_id.number_next_actual or 1
        self._answer(request, self.user_grand, reference="GL-77")
        self.assertEqual(request.state, "granted")
        self.assertEqual(candidate.number, f"{expected:05d}")
        self.assertEqual((candidate.registration_ref, request.answered_by_id), ("GL-77", self.user_grand))
        self._as(candidate, self.user_secretary_a).action_admit()
        self.assertEqual(candidate.membership_id.number, candidate.number)

    def test_without_a_number_there_is_no_admission(self):
        candidate = self._create_candidate(self.lodge_a)
        with self.assertRaises(ValidationError):
            self._as(candidate, self.user_secretary_a).action_admit()

    def test_registration_with_a_typed_number(self):
        candidate = self._create_candidate(self.lodge_a)
        request = self._ask(candidate)
        with self.assertRaises(UserError):
            self._answer(request, self.user_grand)
        with self.assertRaises(ValidationError):
            self._answer(request, self.user_grand, number="1001")
        self._answer(request, self.user_grand, number=" 3001 ")
        self.assertEqual((candidate.number, request.answer_ref), ("3001", request.name))
        other = self._ask(self._create_candidate(self.lodge_a, "Fausto Norte Rey", email="fausto@example.com"))
        with self.assertRaises(ValidationError):
            self._answer(other, self.user_grand, number="3001")

    def test_only_an_accepted_candidate(self):
        candidate = self._create_candidate(self.lodge_a, state="ballot")
        with self.assertRaises(UserError):
            self._ask(candidate)

    def test_asking_twice_opens_the_same_request(self):
        candidate = self._create_candidate(self.lodge_a)
        request = self._ask(candidate)
        self.assertEqual(self._ask(candidate, send=False), request)

    def test_a_withdrawn_candidate_leaves_no_request(self):
        candidate = self._create_candidate(self.lodge_a)
        request = self._ask(candidate)
        self._as(candidate, self.user_secretary_a).action_withdraw()
        self.assertEqual(request.state, "cancelled")
        self.assertFalse(request.birth_date)
        candidate.unlink()
        self.assertFalse(request.exists())

    # Movements, entries and degrees ------------------------------------------

    def _wait(self):
        membership = self._membership(self.novice_a, self.lodge_a)
        movement = self._as(self.env["fraternity.movement"], self.user_secretary_a).create(
            {"membership_id": membership.id, "type_id": self.type_authorized.id, "date_effective": self.day, "reason": "Private words"}
        )
        movement.action_confirm()
        return movement

    def test_movement_asks_by_itself_and_goes_on(self):
        movement = self._wait()
        request = movement.sudo().request_ids
        self.assertEqual((movement.state, request.state, request.kind), ("waiting", "sent", "movement"))
        self.assertEqual((request.subject_name, request.movement_type_id), (self.novice_a.name, self.type_authorized))
        # The reason of the movement is read by its body only.
        self.assertNotIn("Private words", str(request.read()))
        self._answer(request, self.user_grand, reference="GL-9")
        self.assertEqual((movement.state, movement.authorization_ref, movement.authorization_date), ("done", "GL-9", self.today))

    def test_movement_refused(self):
        movement = self._wait()
        request = movement.sudo().request_ids
        with self.assertRaises(UserError):
            self._answer(request, self.user_grand, "refuse")
        self._answer(request, self.user_grand, "refuse", note="Not now")
        self.assertEqual((movement.state, request.state, request.answer), ("refused", "refused", "Not now"))

    def test_movement_back_to_draft_cancels_the_request(self):
        movement = self._wait()
        request = movement.sudo().request_ids
        movement.action_back_to_draft()
        self.assertEqual(request.state, "cancelled")
        with self.assertRaises(UserError):
            self._answer(request, self.user_grand)
        movement.action_confirm()
        self.assertEqual(movement.sudo().request_ids.mapped("state"), ["sent", "cancelled"])

    def test_the_answer_stays_if_the_movement_cannot_go_on(self):
        self.type_authorized.kind = "leave"
        self.type_authorized.membership_state = "leave"
        movement = self._wait()
        request = movement.sudo().request_ids
        self.type_authorized.reason_required = True
        movement.sudo().reason = False
        self._answer(request, self.user_grand, reference="GL-10")
        self.assertEqual((request.state, movement.state, movement.authorization_ref), ("granted", "waiting", "GL-10"))
        self.assertIn("could not be recorded", " ".join(self.lodge_a.activity_ids.mapped("summary")))

    def test_dispensation_of_a_degree_already_approved(self):
        """Whoever presides may approve it before anybody asks, and a refusal is not the end."""
        membership = self._membership(self.novice_a, self.lodge_a)
        award = self.env["fraternity.degree.award"].create({"membership_id": membership.id, "degree_id": self.degree_3.id, "date": self.today})
        self._as(award, self.user_presiding_a).action_approve()
        award = self._as(award, self.user_secretary_a)
        self.assertTrue(award.can_request)
        request = self._as(self.env["fraternity.request"].browse(award.action_request_dispensation()["res_id"]), self.user_secretary_a)
        request.action_send()
        self.assertFalse(award.can_request)
        self._answer(request, self.user_grand, "refuse", note="Not yet")
        self.assertTrue(award.can_request)
        again = self._as(self.env["fraternity.request"].browse(award.action_request_dispensation()["res_id"]), self.user_secretary_a)
        self.assertNotEqual(again, request)
        again.action_send()
        self._answer(again, self.user_grand, reference="D-2")
        self.assertEqual((award.state, award.dispensation_ref, award.can_request), ("approved", "D-2", False))

    def test_dispensation(self):
        membership = self._membership(self.novice_a, self.lodge_a)
        self.novice_a.award_ids.date = self.today - relativedelta(months=1)
        award = self._as(self.env["fraternity.degree.award"], self.user_secretary_a).create(
            {"membership_id": membership.id, "degree_id": self.degree_2.id, "date": self.today}
        )
        self.assertTrue(award.unmet_requirements)
        request = self._as(self.env["fraternity.request"].browse(award.action_request_dispensation()["res_id"]), self.user_secretary_a)
        self.assertEqual(request.details, award.unmet_requirements)
        request.reason = "He moves abroad"
        request.action_send()
        self._answer(request, self.user_grand, reference="D-1")
        self.assertEqual((award.dispensation, award.dispensation_ref, award.dispensation_reason), (True, "D-1", "He moves abroad"))
        self._as(award, self.user_presiding_a).action_approve()
        award.action_done()
        self.assertEqual(award.state, "done")

    def test_entry_of_somebody_of_another_body(self):
        loader = self.env["fraternity.member.loader"]
        row = {**loader._new_row(), "name": self.scribe_b.name, "number": "2002", "date_joined": self.day, "kind": "secondary"}
        entry = self.env["fraternity.entry.request"]._open(
            self.lodge_a, row, self.env.ref("fraternity.movement_type_initial"), self.today, self.scribe_b
        )
        request = entry.request_ids
        self.assertEqual((request.state, request.kind, request.subject_number), ("sent", "entry", "2002"))
        self._answer(request, self.user_grand)
        self.assertEqual((entry.state, entry.membership_id.member_id), ("done", self.scribe_b))

    # Steps and permissions ------------------------------------------------------

    def test_free_request(self):
        form = Form(self._as(self.env["fraternity.request"], self.user_secretary_a))
        form.kind = "date_place"
        form.date = self.today
        request = form.save()
        self.assertEqual(request.body_id, self.lodge_a)
        with self.assertRaises(ValidationError):
            request.action_send()
        request.reason = "The hall is being painted"
        request.action_send()
        with self.assertRaises(UserError):
            request.reason = "Another"
        with self.assertRaises(UserError):
            request.unlink()
        self._answer(request, self.user_grand, note="Agreed")
        self.assertEqual((request.state, request.answer), ("granted", "Agreed"))

    def test_the_draft_is_only_of_the_lodge(self):
        request = self._ask(self._create_candidate(self.lodge_a), send=False)
        for user in (self.user_grand, self.user_supervisor, self.user_secretary_b):
            self.assertFalse(self._as(self.env["fraternity.request"], user, all_companies=True).search([("id", "=", request.id)]))
        request.action_send()
        for user, visible in ((self.user_grand, True), (self.user_supervisor, True), (self.user_secretary_b, False), (self.user_presiding_a, True)):
            found = self._as(self.env["fraternity.request"], user, all_companies=True).search([("id", "=", request.id)])
            self.assertEqual(bool(found), visible, user.login)
        with self.assertRaises(AccessError):
            self._as(self.env["fraternity.request"], self.user_treasurer_a).search([])

    def test_who_answers(self):
        request = self._ask(self._create_candidate(self.lodge_a))
        for user in (self.user_secretary_a, self.user_presiding_a, self.user_secretary_b):
            with self.assertRaises(AccessError):
                self._answer(request, user, number="3001")
        self.assertFalse(request.can_answer)
        self.assertTrue(self._as(request, self.user_grand).can_answer)
        with self.assertRaises(AccessError):
            self._as(self.env["fraternity.request.answer.wizard"], self.user_supervisor).create({"request_id": request.id})
        with self.assertRaises(UserError):
            self._rpc(self.user_grand, "fraternity.request", "write", request.ids, {"reason": "x"})
        with self.assertRaises(AccessError):
            self._rpc(self.user_grand, "fraternity.request", "action_cancel", request.ids)

    def test_protected_fields(self):
        Request = self._as(self.env["fraternity.request"], self.user_secretary_a)
        for values in ({"state": "granted"}, {"number_given": "1"}, {"superior_body_id": self.lodge_a.id}, {"intermediate_state": "favourable"}):
            with self.assertRaises(AccessError):
                Request.create({"kind": "other", **values})
        request = Request.with_context(default_state="granted", default_number_given="9").create({"kind": "other"})
        self.assertEqual((request.state, request.number_given), ("draft", False))
        with self.assertRaises(AccessError):
            request.write({"state": "granted"})

    def test_a_lodge_asks_only_for_itself(self):
        for body in (self.grand, self.lodge_b):
            for model in ("fraternity.request", "fraternity.return"):
                with self.assertRaises(AccessError):
                    self._rpc(self.user_secretary_a, model, "create", [{"body_id": body.id}])

    def test_origin_of_another_kind(self):
        candidate = self._create_candidate(self.lodge_a)
        with self.assertRaises(ValidationError):
            self._as(self.env["fraternity.request"], self.user_secretary_a).create({"kind": "other", "candidate_id": candidate.id})

    def test_it_passes_through_the_province(self):
        self._create_province()
        request = self._ask(self._create_candidate(self.lodge_a))
        self.assertEqual((request.intermediate_body_id, request.superior_body_id), (self.province, self.grand))
        with self.assertRaises(UserError):
            self._answer(request, self.user_grand, number="3001")
        with self.assertRaises(AccessError):
            self._answer(request, self.user_province, number="3001")
        with self.assertRaises(AccessError):
            self._answer(request, self.user_grand, "favourable")
        with self.assertRaises(UserError):
            self._answer(request, self.user_province, "unfavourable")
        self._answer(request, self.user_province, "unfavourable", note="Too soon")
        self.assertEqual((request.state, request.intermediate_note), ("informed", "Too soon"))
        self._answer(request, self.user_grand, number="3001")
        self.assertEqual(request.state, "granted")

    def test_a_silent_province_does_not_stop_it(self):
        self._create_province()
        request = self._ask(self._create_candidate(self.lodge_a))
        request.sudo().deadline = self.today - relativedelta(days=1)
        self.assertTrue(request.overdue)
        self.assertIn(request, self.env["fraternity.request"].search([("overdue", "=", True)]))
        self._answer(request, self.user_grand, number="3001")
        self.assertEqual(request.state, "granted")

    def test_blocked_data_hides_the_request(self):
        movement = self._wait()
        request = movement.sudo().request_ids
        movement.action_refuse()
        membership = movement.membership_id.sudo()
        self._move(membership, "fraternity.movement_type_resignation")
        self.novice_a._block(self.today)
        self.env.flush_all()
        for user in (self.user_secretary_a, self.user_grand, self.user_supervisor):
            self.assertFalse(self._as(self.env["fraternity.request"], user, all_companies=True).search([("id", "=", request.id)]), user.login)
        self.novice_a._purge()
        self.assertFalse(request.exists())

    def test_old_refusals_are_erased(self):
        request = self._ask(self._create_candidate(self.lodge_a)).sudo()
        self._answer(request, self.user_grand, "refuse", note="No")
        self.env["fraternity.request"]._gc_closed()
        self.assertTrue(request.exists())
        granted = self._ask(self._create_candidate(self.lodge_a, "Fausto Norte Rey", email="fausto@example.com")).sudo()
        self._answer(granted, self.user_grand, number="3001")
        (request | granted).answer_date = self.today - relativedelta(months=13)
        self.env["fraternity.request"]._gc_closed()
        self.assertFalse(request.exists())
        self.assertEqual((granted.subject_name, granted.birth_date), ("Fausto Norte Rey", False))

    def test_the_lodge_does_not_read_the_tasks_of_the_grand_one(self):
        user = self.user_grand
        self.grand.activity_schedule("mail.mail_activity_data_todo", summary="A request waits for an answer.", user_id=user.id)
        domain = [("res_model", "=", "fraternity.body"), ("res_id", "=", self.grand.id)]
        self.assertTrue(self._as(self.env["mail.activity"], user).search(domain))
        self.assertFalse(self._as(self.env["mail.activity"], self.user_secretary_a).search(domain))
        with self.assertRaises(AccessError):
            self._rpc(self.user_secretary_a, "mail.activity", "read", self.grand.activity_ids.ids, ["summary"])

    def test_everybody_reads_only_the_answers_he_is_writing(self):
        request = self._ask(self._create_candidate(self.lodge_a))
        wizard = self._as(self.env["fraternity.request.answer.wizard"], self.user_grand).create({"request_id": request.id, "note": "Mine"})
        with self.assertRaises(AccessError):
            self._rpc(self.user_secretary_a, wizard._name, "read", wizard.ids, ["note"])
