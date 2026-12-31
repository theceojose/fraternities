from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install")
class TestDemo(TransactionCase):
    def test_demo_jurisdiction(self):
        """The demo data, where it is installed, is what README.md says."""
        lodge_1 = self.env.ref("fraternity_order_mason.demo_lodge_1", raise_if_not_found=False)
        if not lodge_1:
            self.skipTest("The database has no demo data.")
        lodge_2 = self.env.ref("fraternity_order_mason.demo_lodge_2")
        for lodge in (lodge_1, lodge_2):
            self.assertEqual(len(lodge.membership_ids), 12)
            self.assertEqual(len(lodge.term_ids.filtered(lambda t: t.state == "active")), 7)
            self.assertEqual(lodge.access_ids.mapped("state"), ["active"] * 3)
        both = lodge_1.membership_ids.member_id & lodge_2.membership_ids.member_id
        self.assertEqual(both.mapped("name"), ["Eladio Ancla Ensayo"])
        self.assertEqual(set(both.membership_ids.mapped("number")), {"1005"})
        self.assertEqual(self.env.ref("fraternity_order_mason.demo_candidate").state, "investigation")
        # Each officer reads the own lodge only.
        user = lodge_1.access_ids.filtered(lambda a: a.role == "secretary").user_id
        seen = self.env["fraternity.membership"].with_user(user).with_context(active_test=False).search([])
        self.assertEqual(seen.body_id, lodge_1)
