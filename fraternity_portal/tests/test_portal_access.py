from unittest.mock import patch

from odoo.exceptions import AccessError, UserError
from odoo.tests import tagged
from odoo.tools import mute_logger

from odoo.addons.fraternity.tests.common import CANARY, FraternityCommon, register_canary
from odoo.addons.fraternity.tests.test_leaks import LeakMixin
from odoo.addons.mail.tests.common import MailCase


@register_canary
def _create_portal_records(case):
    """The portal of lodge B is open for the treasurer of A, who belongs to both."""
    membership = case._membership(case.purser_a, case.lodge_b)
    membership.action_portal_open()
    membership.sudo().portal_proposed_email = f"{CANARY}new@example.com"
    case.env["fraternity.portal.summary"].create({"user_id": case.user_secretary_b.id, "problems": f"{CANARY} problem"})
    case.env["fraternity.propose.email.wizard"].with_user(case.user_secretary_b).create(
        {"membership_id": case._membership(case.master_b, case.lodge_b).id, "email": f"{CANARY}x@example.com"}
    )


@tagged("post_install", "-at_install")
class TestPortalAccess(LeakMixin, FraternityCommon, MailCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        # The messages are compared with their English texts.
        cls.env["res.lang"]._activate_lang("en_US")
        officers = cls.user_secretary_a | cls.user_secretary_b | cls.user_treasurer_a | cls.user_presiding_a
        (officers | cls.user_supervisor | cls.env.user).lang = "en_US"
        cls.env = cls.env(context=dict(cls.env.context, lang="en_US"))
        cls.in_a = cls._membership(cls.purser_a, cls.lodge_a)
        cls.in_b = cls._membership(cls.purser_a, cls.lodge_b)

    def _open(self, membership, user):
        with self.mock_mail_gateway():
            return self._as(membership, user).action_portal_open()

    def _user(self, member=None):
        return (member or self.purser_a).partner_id._get_fraternity_portal_user()

    # Opening and closing -----------------------------------------------------

    def test_open_creates_the_user(self):
        self._open(self.in_a, self.user_secretary_a)
        user = self._user()
        self.assertTrue(user._is_portal())
        self.assertEqual(user.login, self.purser_a.email)
        self.assertEqual(user.company_ids, self.lodge_a.company_id)
        self.assertEqual(self.in_a.portal_state, "invited")
        self.assertEqual(self.in_b.portal_state, "off")
        self.assertEqual(len(self._mails), 1)
        self.assertIn("/web/signup", self._mails[0]["body"])

    def test_two_lodges_share_the_user(self):
        self._open(self.in_a, self.user_secretary_a)
        user = self._user()
        self._open(self.in_b, self.user_secretary_b)
        self.assertEqual(self._user(), user)
        self.assertEqual(user.company_ids, (self.lodge_a | self.lodge_b).company_id)

    def test_close_takes_only_that_lodge(self):
        self._open(self.in_a, self.user_secretary_a)
        self._open(self.in_b, self.user_secretary_b)
        user = self._user()
        self._as(self.in_a, self.user_secretary_a).action_portal_close()
        self.assertTrue(user.active)
        self.assertEqual(user.company_ids, self.lodge_b.company_id)
        self.assertEqual(user.company_id, self.lodge_b.company_id)
        self.assertEqual((self.in_a.portal_state, self.in_b.portal_state), ("off", "invited"))
        self._as(self.in_b, self.user_secretary_b).action_portal_close()
        self.assertFalse(user.active)
        self.assertFalse(user.partner_id.signup_type, "the pending invitation still works")

    def test_the_other_secretary_learns_nothing(self):
        """A sees the same with a new user and with one that B opened before."""
        self._open(self.in_b, self.user_secretary_b)
        user = self._user()
        user.password = "a password of the member"
        self.in_b._portal_seen()
        self.env.invalidate_all()
        in_a = self._as(self.in_a, self.user_secretary_a)
        self.assertEqual(in_a.portal_state, "off")
        self.assertIs(self._open(self.in_a, self.user_secretary_a), True)
        self.assertEqual(in_a.portal_state, "invited")
        partner_messages = self.env["mail.message"].search(
            [("model", "=", "res.partner"), ("res_id", "=", self.purser_a.partner_id.id)]
        )
        self.assertFalse([body for body in partner_messages.mapped("body") if "Portal" in (body or "")])

    def test_open_in_the_contact_leaves_no_trace(self):
        """Without the test context, which already silences the log."""
        membership = self._as(self.in_b, self.user_secretary_b).with_context(
            mail_create_nolog=False, tracking_disable=False, no_reset_password=False
        )
        before = self.purser_a.partner_id.message_ids
        with self.mock_mail_gateway():
            membership.action_portal_open()
            membership.action_portal_close()
            membership.action_portal_open()
            self.flush_tracking()
        self.assertEqual(self.purser_a.partner_id.message_ids, before)
        # The lodge does see it, in its own membership.
        tracked = self.in_b.message_ids.sudo().tracking_value_ids.filtered(lambda t: t.field_id.name == "portal_state")
        self.assertTrue(tracked)

    def test_reopened_access_starts_again(self):
        self._open(self.in_a, self.user_secretary_a)
        user = self._user()
        user.password = "a password of the member"
        self.assertFalse(user.fraternity_needs_password)
        self._as(self.in_a, self.user_secretary_a).action_portal_close()
        self._as(self.purser_a, self.user_secretary_a).email = "new.address@example.com"
        self._open(self.in_a, self.user_secretary_a)
        self.assertTrue(user.active)
        self.assertEqual(user.login, "new.address@example.com")
        self.assertTrue(user.fraternity_needs_password)
        with self.assertRaises(Exception), mute_logger("odoo.addons.base.models.res_users"):
            user.with_user(user)._check_credentials(
                {"login": user.login, "password": "a password of the member", "type": "password"}, {"interactive": True}
            )
        # Odoo also tells that the login has changed.
        self.assertIn("/web/signup", self._mails[-1]["body"])

    def test_who_may_press_the_buttons(self):
        for user in (self.user_treasurer_a, self.user_presiding_a, self.user_supervisor, self.user_secretary_b):
            for method in (
                "action_portal_open",
                "action_portal_close",
                "action_portal_invite",
                "action_portal_new_card",
                "action_portal_revoke_card",
            ):
                with self.assertRaises(AccessError, msg=f"{user.login} {method}"):
                    getattr(self._as(self.in_a, user, all_companies=True), method)()
        for field, value in (("portal_state", "active"), ("portal_token", "x"), ("portal_proposed_email", "x@example.com")):
            with self.assertRaises(AccessError):
                self._as(self.in_a, self.user_secretary_a).write({field: value})
        with self.assertRaises(AccessError):
            self._as(self.in_a, self.user_secretary_a).portal_token  # noqa: B018

    def test_both_open_and_no_leak(self):
        """The user is shared, and A may read it: nothing in it names B."""
        self._open(self.in_b, self.user_secretary_b)
        user = self._user()
        user.with_user(user)._update_last_login()
        self._open(self.in_a, self.user_secretary_a)
        self.env.flush_all()
        self.env.invalidate_all()
        for officer in (self.user_secretary_a, self.user_treasurer_a, self.user_presiding_a):
            self.assertFalse(self._find_leaks(officer))
        seen = self._as(user, self.user_secretary_a)
        self.assertFalse(seen.has_access("read") and seen.login_date, "A sees that he already used the portal")

    # Conditions --------------------------------------------------------------

    def test_without_a_usable_email(self):
        member = self._create_member("Elena Norte Paz", self.lodge_a, "1005", (self.degree_1,))
        membership = self._membership(member, self.lodge_a)
        member.partner_id.email = False
        with self.assertRaisesRegex(UserError, "no email"):
            self._open(membership, self.user_secretary_a)
        messages = set()
        for email in ("not an address", self.user_secretary_b.login):
            member.partner_id.email = email
            with self.assertRaises(UserError) as error:
                self._open(membership, self.user_secretary_a)
            messages.add(str(error.exception))
        self.assertEqual(len(messages), 1, "The message says that somebody uses the address")
        self.assertFalse(self._user(member))

    def test_batch(self):
        member = self._create_member("Elena Norte Paz", self.lodge_a, "1005", (self.degree_1,))
        member.partner_id.email = False
        memberships = (self.master_a | self.novice_a | member).membership_ids
        action = self._open(memberships, self.user_secretary_a)
        summary = self.env["fraternity.portal.summary"].with_user(self.user_secretary_a).browse(action["res_id"])
        self.assertEqual(summary.opened, 2)
        self.assertIn("Elena Norte Paz: There is no email", summary.problems)
        self.assertEqual(memberships.mapped("portal_state").count("invited"), 2)

    def test_the_invitation_cannot_leave(self):
        with (
            patch.object(self.env.registry["mail.mail"], "send", side_effect=UserError("no server")),
            mute_logger("odoo.addons.fraternity_portal.models.res_partner"),
        ):
            action = self._as(self.in_a, self.user_secretary_a).action_portal_open()
            self.assertEqual(self.in_a.portal_state, "invited")
            self.assertIn("could not be sent", self.env["fraternity.portal.summary"].browse(action["res_id"]).problems)
            with self.assertRaisesRegex(UserError, "could not be sent"):
                self._as(self.in_a, self.user_secretary_a).action_portal_invite()

    def test_conditions_of_the_superior_body(self):
        novice = self._membership(self.novice_a, self.lodge_a)
        self.grand.portal_min_degree_id = self.degree_2
        with self.assertRaisesRegex(UserError, "Flamebearer"):
            self._open(novice, self.user_secretary_a)
        self._open(self.in_a, self.user_secretary_a)
        self.grand.portal_member_states = "leave"
        self._move(self.in_a, "fraternity.movement_type_leave")
        self.assertEqual(self.in_a.portal_state, "invited")
        self.grand.portal_member_states = "active"
        self.in_a._refresh()
        self.assertEqual(self.in_a.portal_state, "off")
        with self.assertRaisesRegex(UserError, "not active"):
            self._open(self.in_a, self.user_secretary_a)

    def test_pending_membership(self):
        member = self.env["fraternity.member"].create(
            {"partner_id": self.env["res.partner"].create({"name": "Fidel Norte Mar", "email": "fidel@example.com"}).id}
        )
        membership = self.env["fraternity.membership"].create({"member_id": member.id, "body_id": self.lodge_a.id})
        with self.assertRaisesRegex(UserError, "not in force"):
            self._open(membership, self.user_secretary_a)

    # Movements ---------------------------------------------------------------

    def _open_both(self):
        self._open(self.in_a, self.user_secretary_a)
        self._open(self.in_b, self.user_secretary_b)
        return self._user()

    def test_leaver_keeps_the_other_lodge(self):
        user = self._open_both()
        self._move(self.in_b, "fraternity.movement_type_resignation")
        self.assertEqual(user.company_ids, self.lodge_a.company_id)
        self.assertEqual((self.in_a.portal_state, self.in_b.portal_state), ("invited", "off"))
        self.assertFalse(self.in_b.portal_token)
        self.assertTrue(self.in_a.portal_token)

    def test_leave_keeps_the_portal(self):
        user = self._open_both()
        self._move(self.in_b, "fraternity.movement_type_leave")
        self.assertEqual(user.company_ids, (self.lodge_a | self.lodge_b).company_id)

    def test_suspension_closes_the_whole_order(self):
        user = self._open_both()
        self._move(self.in_b, "fraternity.movement_type_suspension", reason="x")
        self.assertFalse(user.active)
        self.assertEqual((self.in_a.portal_state, self.in_b.portal_state), ("off", "off"))
        # The card tells an officer that he may not attend.
        self.assertTrue(self.in_a.portal_token)
        with self.assertRaisesRegex(UserError, "standing of the member"):
            self._open(self.in_a, self.user_secretary_a)
        self._move(self.in_b, "fraternity.movement_type_lifting")
        self.assertEqual(self.in_a.portal_state, "off", "Each lodge opens it again by hand")
        self._open(self.in_a, self.user_secretary_a)
        self.assertEqual(user.company_ids, self.lodge_a.company_id)

    def test_death_and_expulsion_archive_the_user(self):
        user = self._open_both()
        self._move(self.in_a, "fraternity.movement_type_death")
        self.assertFalse(user.active)
        self._open(self._membership(self.novice_a, self.lodge_a), self.user_secretary_a)
        self._move(
            self._membership(self.novice_a, self.lodge_a),
            "fraternity.movement_type_expulsion",
            reason="x",
            authorization_ref="1",
            authorization_date=self.today,
        )
        self.assertFalse(self._user(self.novice_a).active)

    # Card and email ----------------------------------------------------------

    def test_card_codes(self):
        self._open(self.in_a, self.user_secretary_a)
        in_a = self._as(self.in_a, self.user_secretary_a)
        first = self.in_a.portal_token
        self.assertGreater(len(first), 30)
        in_a.action_portal_new_card()
        self.assertNotEqual(self.in_a.portal_token, first)
        in_a.action_portal_revoke_card()
        self.assertFalse(self.in_a.portal_token)
        self.assertFalse(in_a.has_portal_card)

    def test_the_secretary_proposes_an_email(self):
        wizard = self.env["fraternity.propose.email.wizard"].with_user(self.user_secretary_a)
        wizard.create({"membership_id": self.in_a.id, "email": "First@Example.com"}).action_propose()
        self.assertEqual(self.purser_a.email, "first@example.com", "Nobody signs in with it yet")
        self._open(self.in_b, self.user_secretary_b)
        with self.assertRaisesRegex(UserError, "Change Email"):
            self._as(self.purser_a, self.user_secretary_a).email = "second@example.com"
        self.env.invalidate_all()
        with self.mock_mail_gateway():
            wizard.create({"membership_id": self.in_a.id, "email": "second@example.com"}).action_propose()
        self.assertEqual(self.purser_a.email, "first@example.com")
        self.assertEqual(self.in_a.portal_proposed_email, "second@example.com")
        self.assertEqual(self._mails[0]["email_to"], ["first@example.com"])
        with self.assertRaisesRegex(UserError, "valid"):
            wizard.create({"membership_id": self.in_a.id, "email": "nothing"}).action_propose()
        with self.assertRaises(AccessError):
            wizard.with_user(self.user_secretary_b).create(
                {"membership_id": self.in_a.id, "email": "third@example.com"}
            ).action_propose()

    def test_the_member_does_not_change_it_by_rpc(self):
        self._open(self.in_a, self.user_secretary_a)
        user = self._user()
        for values in ({"email": "other@example.com"}, {"name": "Another Name"}):
            with self.assertRaises(AccessError):
                user.with_user(user).write(values)
        user.with_user(user).write({"tz": "Europe/Madrid"})

    def test_neutral_mails(self):
        self._open_both()
        user = self._user()
        sent = list(self._mails)
        with self.mock_mail_gateway():
            self._as(self.in_a, self.user_secretary_a).action_portal_invite()
            self.in_a.with_user(self.user_secretary_a)._portal_propose_email("next@example.com")
            user._fraternity_request_email("next@example.com")
        sent += self._mails
        token = self._mails[-1]["body"].split("/confirm/")[1].split('"')[0]
        with self.mock_mail_gateway():
            user._fraternity_change_email(token)
        sent += self._mails
        self.assertGreaterEqual(len(sent), 6)
        for mail in sent:
            for part in ("subject", "body", "email_from", "reply_to", "headers", "attachments"):
                content = str(mail.get(part) or "").replace("/my/fraternity/email/confirm/", "").lower()
                for word in ("lamp of the north", "lighthouse", "lightkeeper", CANARY.lower(), "fraternity", "great light"):
                    self.assertNotIn(word, content, part)

    def test_a_default_does_not_open_the_portal_of_a_new_member(self):
        """Nor chooses the code of the card. "Set as default" also applies there."""
        user = self.user_secretary_a
        self._rpc(user, "ir.default", "set", "fraternity.membership", "portal_state", "active", True)
        [wizard] = self._rpc(
            user, "fraternity.member.add.wizard", "create", [{"name": "Hugo Prueba Sol", "date_joined": "2020-01-01", "number": "1700"}]
        )
        self._rpc(user, "fraternity.member.add.wizard", "action_add", [wizard])
        membership = self.env["fraternity.member"].search([("name", "=", "Hugo Prueba Sol")]).membership_ids
        self.assertEqual((membership.portal_state, membership.portal_token), ("off", False))
