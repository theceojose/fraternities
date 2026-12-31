from dateutil.relativedelta import relativedelta

from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tests import tagged

from .common import FraternityCommon


@tagged("post_install", "-at_install")
class TestMembership(FraternityCommon):
    def test_state_only_changes_with_a_movement(self):
        membership = self._membership(self.novice_a, self.lodge_a)
        self.assertEqual(membership.state, "active")
        with self.assertRaises(AccessError):
            self._as(membership, self.user_secretary_a).write({"state": "ended"})
        self._move(membership, "fraternity.movement_type_resignation")
        self.assertEqual(membership.state, "ended")
        self.assertEqual(membership.date_end, self.today)
        self.assertFalse(membership.bears_dues)

    def test_cancelling_a_movement_restores_the_state(self):
        membership = self._membership(self.novice_a, self.lodge_a)
        movement = self._move(membership, "fraternity.movement_type_resignation")
        self._as(movement, self.user_secretary_a).action_cancel()
        self.assertEqual(membership.state, "active")
        self.assertEqual(movement.state, "cancelled")
        self.assertEqual(movement.reversed_by_id.reverses_id, movement)
        self.assertFalse(membership.date_end)

    def test_recorded_movement_is_not_edited_nor_deleted(self):
        movement = self._as(self._membership(self.novice_a, self.lodge_a).movement_ids, self.user_secretary_a)
        with self.assertRaises(UserError):
            movement.write({"date_effective": self.today})
        with self.assertRaises(UserError):
            movement.unlink()

    def test_backdated_movement_is_replayed_in_order(self):
        membership = self._membership(self.novice_a, self.lodge_a)
        self._move(membership, "fraternity.movement_type_return", self.today) if membership.state == "leave" else None
        start = self.today - relativedelta(months=6)
        self._move(membership, "fraternity.movement_type_leave", start, date_end=self.today)
        self.assertEqual(membership.state, "leave")
        self._move(membership, "fraternity.movement_type_return", start + relativedelta(months=2))
        self.assertEqual(membership.state, "active")
        self.assertFalse(membership._bears_dues_on(start + relativedelta(months=1)))
        self.assertTrue(membership._bears_dues_on(start + relativedelta(months=3)))

    def test_future_movement_waits_for_its_date(self):
        membership = self._membership(self.novice_a, self.lodge_a)
        movement = self._move(membership, "fraternity.movement_type_resignation", self.today + relativedelta(days=5))
        self.assertEqual((movement.state, movement.applied), ("done", False))
        self.assertEqual(membership.state, "active")
        self.env.cr.execute("UPDATE fraternity_movement SET date_effective = %s WHERE id = %s", (self.today, movement.id))
        self.env.invalidate_all()
        self.env["fraternity.membership"]._cron_daily()
        self.assertEqual(membership.state, "ended")

    def test_suspension_is_valid_in_both_lodges(self):
        in_a = self._membership(self.purser_a, self.lodge_a)
        in_b = self._membership(self.purser_a, self.lodge_b)
        self._move(in_b, "fraternity.movement_type_suspension", reason="Reason that only lodge B knows")
        self.assertEqual(in_b.state, "suspended")
        self.assertEqual(in_a.state, "active")
        self.assertFalse(in_a.can_attend)
        # Lodge A learns that he may not attend, not the state nor the reason.
        seen = self._as(in_a, self.user_secretary_a)
        self.assertEqual(seen.public_state, "restricted")
        with self.assertRaises(AccessError):
            seen.standing_id.read(["state"])
        self.assertFalse(self._as(self.env["fraternity.movement"], self.user_secretary_a).search([("body_id", "=", self.lodge_b.id)]))
        self.assertTrue(in_a.activity_ids.filtered(lambda a: a.user_id == self.user_secretary_a))
        self._move(in_b, "fraternity.movement_type_lifting")
        self.assertTrue(in_a.can_attend)

    def test_movement_that_needs_authorization_waits(self):
        membership = self._membership(self.novice_a, self.lodge_a)
        self._move(membership, "fraternity.movement_type_resignation", self.today - relativedelta(days=10))
        movement = self._move(membership, "fraternity.movement_type_reinstatement")
        self.assertEqual(movement.state, "waiting")
        self.assertEqual(membership.state, "ended")
        movement = self._as(movement, self.user_secretary_a)
        movement.write({"authorization_ref": "GL 7/2026", "authorization_date": self.today})
        movement.action_confirm()
        self.assertEqual(membership.state, "active")

    def test_the_types_of_the_order_replace_the_general_ones(self):
        Type = self.env["fraternity.movement.type"]
        values = {"order_id": self.order.id, "membership_state": "active"}
        outside = Type.create(
            {**values, "name": "Arrival from afar", "code": "afar", "kind": "affiliation", "from_outside": True, "sequence": 1}
        )
        inside = Type.create({**values, "name": "Joining", "code": "joining", "kind": "affiliation", "sequence": 9})
        self.assertEqual(Type._find("affiliation", self.order), inside)
        general = self.env.ref("fraternity.movement_type_affiliation")
        available = Type._available_for(self.order)
        self.assertIn(outside, available)
        self.assertNotIn(general, available)
        self.assertIn(self.env.ref("fraternity.movement_type_death"), available)
        # The general one is no way round the conditions of the order.
        membership = self._membership(self.novice_a, self.lodge_a)
        self._move(membership, "fraternity.movement_type_resignation", self.today - relativedelta(days=10))
        with self.assertRaises(ValidationError):
            self._move(membership, "fraternity.movement_type_affiliation")
        inside.active = False
        self.assertNotIn(general, Type._available_for(self.order))

    def test_the_initial_load_is_not_a_movement_of_the_secretary(self):
        membership = self._as(self.env["fraternity.membership"], self.user_secretary_a).create(
            {"member_id": self.novice_a.id, "body_id": self._create_body("Little Lamp", "120", self.type_lodge, self.grand, self.lodge_a.company_id).id, "kind": "secondary"}
        )
        movement = self._as(self.env["fraternity.movement"], self.user_secretary_a).create(
            {"membership_id": membership.id, "type_id": self.env.ref("fraternity.movement_type_initial").id}
        )
        with self.assertRaises(UserError):
            movement.action_confirm()
        with self.assertRaises(AccessError):
            movement.write({"initial_load": True})

    def test_number_that_arrives_later(self):
        member = self._create_member("Gaspar Norte Luz", self.lodge_a, None)
        membership = self._as(self._membership(member, self.lodge_a), self.user_secretary_a)
        Wizard = self._as(self.env["fraternity.number.wizard"], self.user_secretary_a)
        with self.assertRaises(ValidationError):  # already in use, in another lodge
            Wizard.create({"membership_id": membership.id, "number": "2001"}).action_save()
        Wizard.create({"membership_id": membership.id, "number": " 1077 "}).action_save()
        self.assertEqual(membership.number, "1077")
        with self.assertRaises(UserError):
            Wizard.create({"membership_id": membership.id, "number": "1078"}).action_save()

    def test_impossible_movement_is_refused(self):
        membership = self._membership(self.novice_a, self.lodge_a)
        with self.assertRaises(ValidationError):
            self._move(membership, "fraternity.movement_type_reinstatement")

    def test_limited_leave(self):
        self.env.ref("fraternity.movement_type_leave").write({"max_months": 12, "max_renewals": 1})
        membership = self._membership(self.novice_a, self.lodge_a)
        leave = "fraternity.movement_type_leave"
        with self.assertRaises(ValidationError):
            self._move(membership, leave, date_end=self.today + relativedelta(months=13))
        self._move(membership, leave, self.today - relativedelta(months=20), date_end=self.today - relativedelta(months=8))
        self._move(membership, leave, self.today - relativedelta(months=8), date_end=self.today + relativedelta(months=4))
        with self.assertRaises(ValidationError):
            self._move(membership, leave, date_end=self.today + relativedelta(months=4))

    def test_only_one_principal_membership(self):
        with self.assertRaises(ValidationError):
            self._join(self.novice_a, self.lodge_b, kind="principal")

    def test_affiliation_by_number_and_surname(self):
        Wizard = self._as(self.env["fraternity.affiliate.wizard"], self.user_secretary_b)
        for number, surname in (("1004", "Wrong"), ("9999", "Norte"), ("1004", "Diego")):
            with self.assertRaises(ValidationError) as caught:
                Wizard.create({"body_id": self.lodge_b.id, "number": number, "surname": surname}).action_affiliate()
            self.assertEqual(str(caught.exception), "No member matches that number and surname.")
        Wizard.create({"body_id": self.lodge_b.id, "number": "1004", "surname": "gíl"}).action_affiliate()
        membership = self._membership(self.novice_a, self.lodge_b)
        self.assertEqual((membership.state, membership.kind, membership.number), ("active", "secondary", "1004"))

    def test_member_contact_never_hangs_from_another(self):
        with self.assertRaises(ValidationError):
            self.novice_a.partner_id.parent_id = self.lodge_a.company_id.partner_id

    def test_blocked_data_is_hidden_and_then_destroyed(self):
        membership = self._membership(self.novice_a, self.lodge_a)
        wizard = self._as(self.env["fraternity.block.wizard"], self.user_secretary_a).create({"member_id": self.novice_a.id})
        with self.assertRaises(ValidationError):
            wizard.action_block()
        self._move(membership, "fraternity.movement_type_resignation")
        wizard.action_block()
        for user in (self.user_secretary_a, self.user_supervisor):
            for record in (self.novice_a, membership, membership.movement_ids, self.novice_a.partner_id):
                found = self._as(record.browse(), user, True).with_context(active_test=False).search([("id", "in", record.ids)])
                self.assertFalse(found, f"{user.login} still reads {record}")
        partner = self.novice_a.partner_id
        self.novice_a.purge_date = self.today
        self.env["fraternity.member"]._gc_blocked()
        self.assertFalse(self.novice_a.exists())
        self.assertFalse(membership.exists())
        self.assertFalse(partner.exists() and partner.email)

    def test_secretary_does_not_block_somebody_of_another_lodge(self):
        wizard = self._as(self.env["fraternity.block.wizard"], self.user_secretary_a).create({"member_id": self.purser_a.id})
        with self.assertRaises(AccessError):
            wizard.action_block()
