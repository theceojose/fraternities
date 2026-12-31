from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install")
class TestGrandDemo(TransactionCase):
    def test_demo_superior_body(self):
        """The demo data, where they are installed, are what README.md says."""
        grand = self.env.ref("fraternity_order_mason.demo_grand_lodge", raise_if_not_found=False)
        if not grand or not grand.access_ids:
            self.skipTest("The database has no demo data of a superior body.")
        self.assertEqual(len(grand.access_ids.filtered(lambda a: a.state == "active")), 6)
        self.assertTrue(grand.answers_requests)
        users = {access.login: access.user_id for access in grand.access_ids}
        lodges = grand.child_ids

        def as_(login, model):
            user = users[f"{login}@example.com"]
            return self.env[model].with_user(user).with_context(allowed_company_ids=user.company_ids.ids)

        waiting = as_("gransecretario", "fraternity.request").search([("state", "=", "sent")])
        self.assertEqual(waiting.body_id, lodges)
        self.assertEqual(waiting.mapped("can_answer"), [True, True])
        reader = as_("supervision.granmaestro", "fraternity.membership")
        self.assertLessEqual(set(lodges.ids), set(reader.search([]).body_id.ids))
        self.assertFalse(as_("supervision.granmaestro", "fraternity.candidate").search([]))
        statements = as_("grantesorero", "fraternity.capita.statement").search([])
        self.assertEqual(statements.body_id, lodges)
        self.assertTrue(all(statement.amount for statement in statements))
        lodge = self.env.ref("fraternity_order_mason.demo_lodge_1")
        secretary = lodge.access_ids.filtered(lambda a: a.role == "secretary").user_id
        treasurer = lodge.access_ids.filtered(lambda a: a.role == "treasurer").user_id
        self.assertTrue(self.env["fraternity.document"].with_user(secretary).search([("body_id", "=", grand.id), ("state", "=", "published")]))
        self.assertTrue(self.env["event.event"].with_user(secretary).search([("body_id", "=", lodge.id), ("meeting_state", "=", "summoned")]))
        self.assertTrue(self.env["fraternity.dues.charge"].with_user(treasurer).search([("body_id", "=", lodge.id)]))
