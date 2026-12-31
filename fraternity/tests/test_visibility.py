from types import SimpleNamespace
from unittest.mock import patch

from odoo.exceptions import AccessError
from odoo.tests import new_test_user, tagged

from .common import CANARY, FraternityCommon


@tagged("post_install", "-at_install")
class TestVisibility(FraternityCommon):
    def test_a_superior_body_knows_the_bodies_below(self):
        user = new_test_user(
            self.env, login="grand.scribe", groups="fraternity.group_secretary", company_id=self.grand.company_id.id
        )
        bodies = self._as(self.env["fraternity.body"], user).search([("order_id", "=", self.order.id)])
        self.assertEqual(bodies, self.grand | self.lodge_a | self.lodge_b)
        # It reads their record and nothing else of them.
        self.assertFalse(self._as(self.lodge_a, user).has_access("write"))
        self.assertFalse(self._as(self.lodge_a, user).membership_ids)
        # A body that arrives later is seen too, and a lodge never sees another.
        new = self._create_body("Lamp of the East", "56", self.type_lodge, self.grand)
        self.env.flush_all()
        self.assertTrue(self._as(new, user).has_access("read"))
        self.assertFalse(self._as(new, self.user_secretary_a).has_access("read"))
        self.assertTrue(self._as(self.grand, self.user_secretary_a).has_access("read"))

    def test_the_notes_of_a_body_are_its_own(self):
        user = new_test_user(
            self.env, login="grand.scribe", groups="fraternity.group_secretary", company_id=self.grand.company_id.id
        )
        note = self.lodge_a.message_post(body="Note of lodge A")
        note_grand = self.grand.message_post(body="Note of the grand body")
        Message = self.env["mail.message"]
        domain = [("id", "in", (note | note_grand).ids)]
        self.assertEqual(self._as(Message, self.user_secretary_a).search(domain), note)
        self.assertEqual(self._as(Message, user).search(domain), note_grand)
        with self.assertRaises(AccessError):
            self._as(note_grand, self.user_secretary_a).read(["body"])

    def test_the_debug_mode_names_nobody(self):
        """Anybody can open /odoo?debug=1 and ask for the record of another."""
        membership = self._membership(self.master_b, self.lodge_b)
        request = SimpleNamespace(session=SimpleNamespace(debug="1"))
        with patch("odoo.addons.base.models.res_users.request", request):
            self.assertTrue(self.user_secretary_a.with_user(self.user_secretary_a).has_group("base.group_no_one"))
            for record in (membership, self.master_b.partner_id, self.lodge_b):
                with self.assertRaises(AccessError) as error:
                    self._as(record, self.user_secretary_a).read(["display_name"])
                self.assertNotIn(CANARY.lower(), str(error.exception).lower())
