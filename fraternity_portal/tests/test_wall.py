"""Each record rule of the portal, for each operation."""

from odoo.tests import new_test_user, tagged
from odoo.tools.safe_eval import safe_eval

from odoo.addons.fraternity.tests.common import FraternityCommon

EVERY = ("read", "write", "create", "unlink")


@tagged("post_install", "-at_install")
class TestPortalWall(FraternityCommon):
    def test_the_forms_are_of_whoever_opened_them(self):
        other = new_test_user(self.env, login="scribe.two", groups="fraternity.group_secretary", company_id=self.lodge_a.company_id.id)
        summary = self.env["fraternity.portal.summary"].create({"user_id": self.user_secretary_a.id})
        proposal = self._as(self.env["fraternity.propose.email.wizard"], self.user_secretary_a).create(
            {"membership_id": self._membership(self.novice_a, self.lodge_a).id, "email": "x@example.com"}
        )
        # The rule of the module, apart from that of the base for every form.
        for record, name in ((summary, "rule_portal_summary_own"), (proposal, "rule_propose_email_own")):
            rule = self.env.ref(f"fraternity_portal.{name}")
            for user, expected in ((self.user_secretary_a, True), (other, False)):
                domain = safe_eval(rule.domain_force, {"user": user})
                self.assertEqual(bool(record.sudo().search([("id", "=", record.id), *domain])), expected, name)
            self.assertTrue(rule.active and rule.perm_read and rule.perm_write and rule.perm_create and rule.perm_unlink)

    def test_portal_users_for_each_operation(self):
        portal = self._create_portal_user(self.novice_a)
        manager = new_test_user(self.env, login="erp.test", groups="base.group_erp_manager", company_id=self.lodge_a.company_id.id)
        for operation in EVERY:
            self.assertFalse(self._allowed(portal, self.user_secretary_a, operation), operation)
            self.assertTrue(self._allowed(self.user_presiding_a, self.user_secretary_a, operation), operation)
            self.assertTrue(self._allowed(portal, portal, operation), operation)
            self.assertTrue(self._allowed(portal, manager, operation), operation)
