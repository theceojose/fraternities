"""Each record rule, for each operation, whoever has the right to it today."""

from odoo.fields import Domain
from odoo.tests import new_test_user, tagged

from .common import FraternityCommon

EVERY = ("read", "write", "create", "unlink")
CHANGE = ("read", "write", "unlink")


@tagged("post_install", "-at_install")
class TestWall(FraternityCommon):
    def _allowed(self, records, user, operation):
        """Records that the rules leave to ``user``, without looking at the rights
        of his group: another module may give them tomorrow."""
        rules = self.env["ir.rule"].with_user(user).with_context(allowed_company_ids=user.company_ids.ids)
        records = records.with_user(user).sudo().with_context(active_test=False)
        return records.search(rules._compute_domain(records._name, operation) & Domain("id", "in", records.ids))

    def _register(self, member, body, secretary):
        """One record of each kind of ``body``."""
        env = self.env
        membership = self._membership(member, body)
        candidate = env["fraternity.candidate"].create({"name": "x", "body_id": body.id, "report_ids": [(0, 0, {"content": "x"})]})
        shared = {"name": "x", "user_ids": False, "model_id": "res.partner"}
        channel = self.env["discuss.channel"].with_user(secretary).create({"name": "x", "channel_type": "channel"})
        action = env.ref("fraternity.fraternity_membership_action")
        embedded = env["ir.embedded.actions"].with_user(secretary).create(
            {"name": "x", "parent_action_id": action.id, "parent_res_model": "fraternity.membership", "action_id": action.id}
        )
        number = env["ir.sequence"].create({"name": "x", "company_id": body.company_id.id})
        default = env["ir.default"].search([("company_id", "=", body.company_id.id)], limit=1) or env["ir.default"].create(
            {"field_id": env.ref("base.field_res_partner__function").id, "json_value": '"x"', "company_id": body.company_id.id}
        )
        return [
            (membership, EVERY),
            (membership.movement_ids, EVERY),
            (membership.member_id.award_ids, EVERY),
            (membership.member_id.term_ids, EVERY),
            (candidate, EVERY),
            (candidate.report_ids, EVERY),
            (body.access_ids, EVERY),
            (member, CHANGE),
            (member.standing_ids, EVERY),
            (member.partner_id, CHANGE),
            (env["fraternity.transfer"].create({"membership_id": membership.id, "destination_number": "0"}), EVERY),
            (body, EVERY),
            (number, ("read",)),
            (default, ("read",)),
            (env["ir.filters"].with_user(secretary).create(shared), CHANGE),
            (embedded, CHANGE),
            (env["mail.template"].with_user(secretary).create({"name": "x"}), ("read",)),
            (env["mail.canned.response"].with_user(secretary).create({"source": "x", "substitution": "x"}), ("read",)),
            (channel, ("read",)),
            (channel.channel_member_ids, ("read",)),
        ]

    def test_each_lodge_reaches_its_own_records_only(self):
        a = self._register(self.scribe_a, self.lodge_a, self.user_secretary_a)
        b = self._register(self.scribe_b, self.lodge_b, self.user_secretary_b)
        for own, foreign, user in ((a, b, self.user_secretary_a), (b, a, self.user_secretary_b)):
            for records, operations in own:
                self.assertTrue(records, records._name)
                for operation in operations:
                    self.assertEqual(self._allowed(records, user, operation), records, f"{records._name} {operation}")
            for records, operations in foreign:
                for operation in operations:
                    self.assertFalse(self._allowed(records, user, operation), f"{records._name} {operation}")

    def test_the_superior_body_is_read_and_not_changed(self):
        for operation, expected in (("read", self.grand), ("write", self.env["fraternity.body"]), ("unlink", self.env["fraternity.body"])):
            self.assertEqual(self._allowed(self.grand, self.user_secretary_a, operation), expected)

    def test_blocked_records_are_nobodys(self):
        member = self.novice_a
        membership = self._membership(member, self.lodge_a)
        self._install(member, self.lodge_a, self.office_secretary)
        transfer = self.env["fraternity.transfer"].create({"membership_id": membership.id, "destination_number": "34"})
        candidate = self.env["fraternity.candidate"].create(
            {"name": "x", "body_id": self.lodge_a.id, "membership_id": membership.id, "report_ids": [(0, 0, {"content": "x"})]}
        )
        message = membership.message_post(body="x", partner_ids=self.user_presiding_a.partner_id.ids)
        self._move(membership, "fraternity.movement_type_resignation")
        member._block(self.today)
        for records in (
            member,
            membership,
            membership.movement_ids,
            member.award_ids,
            member.term_ids,
            member.standing_ids,
            candidate,
            candidate.report_ids,
            transfer,
        ):
            self.assertTrue(records, records._name)
            for user in (self.user_secretary_a, self.user_supervisor):
                for operation in CHANGE if records == member else EVERY:
                    self.assertFalse(self._allowed(records, user, operation), f"{records._name} {operation}")
        for operation in CHANGE:
            self.assertFalse(self._allowed(message, self.user_presiding_a, operation))
        self.assertTrue(message.notification_ids)
        self.assertFalse(self._allowed(message.notification_ids, self.user_presiding_a, "read"))

    def test_users_of_the_members(self):
        """Whoever manages the users sees them, but not that of a blocked member."""
        admin = new_test_user(
            self.env, login="erp.test", groups="base.group_erp_manager", company_id=self.lodge_a.company_id.id
        )
        portal = self._create_portal_user(self.novice_a)
        self.assertEqual(self._allowed(portal, admin, "read"), portal)
        self.assertEqual(self._allowed(portal, portal, "read"), portal)
        self.assertFalse(self._allowed(portal, self.user_secretary_a, "read"))
        self.assertTrue(self._allowed(self.user_presiding_a, self.user_secretary_a, "read"))
        self._move(self._membership(self.novice_a, self.lodge_a), "fraternity.movement_type_resignation")
        self.novice_a._block(self.today)
        self.assertFalse(self._allowed(portal, admin, "read"))
        # The member is archived too, and an ordinary request skips those.
        domain = [("id", "=", portal.id), ("active", "in", (True, False))]
        self.assertFalse(self._rpc(admin, "res.users", "search", domain))

    def test_a_transfer_is_of_its_two_bodies(self):
        third = self._create_body("Lamp of the West", "78", self.type_lodge, self.grand)
        transfer = self.env["fraternity.transfer"].create(
            {"membership_id": self._membership(self.novice_a, self.lodge_a).id, "destination_number": "78"}
        )
        transfer.action_request()
        user = new_test_user(self.env, login="west.test", groups="fraternity.group_secretary", company_id=third.company_id.id)
        self.assertEqual(self._allowed(transfer, user, "read"), transfer)
        self.assertFalse(self._allowed(transfer, self.user_secretary_b, "read"))

    def test_the_degree_rules_of_another_body(self):
        values = {"degree_id": self.degree_2.id, "min_months": 1}
        Rule = self.env["fraternity.degree.rule"]
        general = self.degree_2.rule_ids
        of_grand, of_a, of_b = (Rule.create({**values, "jurisdiction_id": body.id}) for body in (self.grand, self.lodge_a, self.lodge_b))
        rules = general | of_grand | of_a | of_b
        self.assertEqual(self._allowed(rules, self.user_secretary_a, "read"), general | of_grand | of_a)
        user = new_test_user(self.env, login="grand.test", groups="fraternity.group_secretary", company_id=self.grand.company_id.id)
        self.assertEqual(self._allowed(rules, user, "read"), rules)

    def test_what_the_system_shares_reaches_every_body(self):
        user = self.user_secretary_a
        values = {"name": "x", "user_ids": False, "model_id": "res.partner"}
        for record in (
            self.env["ir.filters"].create(values),
            self.env.ref("auth_signup.set_password_email"),
            self.env["ir.sequence"].create({"name": "x", "company_id": False}),
            self.env["ir.default"].create({"field_id": self.env.ref("base.field_res_partner__function").id, "json_value": '"x"'}),
        ):
            self.assertEqual(self._allowed(record, user, "read"), record)

    def test_followers_are_not_listed(self):
        membership = self._membership(self.novice_a, self.lodge_a)
        membership.message_subscribe((self.novice_a.partner_id | self.user_secretary_a.partner_id).ids)
        followers = self._allowed(membership.message_follower_ids, self.user_secretary_a, "read")
        self.assertEqual(followers.partner_id, self.user_secretary_a.partner_id)
        message = membership.message_post(body="x", partner_ids=self.novice_a.partner_id.ids)
        self.assertFalse(self._allowed(message.notification_ids, self.user_treasurer_a, "read"))
