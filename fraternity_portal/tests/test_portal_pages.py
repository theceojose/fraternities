import json
import re
from datetime import timedelta

from odoo import fields
from odoo.http import Request
from odoo.tests import HttpCase, tagged
from odoo.tools import mute_logger

from odoo.addons.fraternity.tests.common import CANARY, FraternityCommon
from odoo.addons.mail.tests.common import MailCase

PASSWORD = "only-for-the-tests"


@tagged("post_install", "-at_install")
class TestPortalPages(FraternityCommon, HttpCase, MailCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        # The pages are compared with their English texts.
        cls.env["res.lang"]._activate_lang("en_US")
        (cls.purser_a | cls.novice_a | cls.master_a).lang = "en_US"
        cls.in_a = cls._membership(cls.purser_a, cls.lodge_a)
        cls.in_b = cls._membership(cls.purser_a, cls.lodge_b)
        cls.in_a.action_portal_open()
        cls.user = cls.purser_a.partner_id._get_fraternity_portal_user()
        cls.user.password = PASSWORD
        (cls.user_secretary_a | cls.user_secretary_b | cls.user_supervisor).write({"password": PASSWORD, "lang": "en_US"})
        # An officer of another jurisdiction, in the same database.
        other_grand = cls._create_body("Far Light", "1", cls.type_grand)
        cls.foreign_lodge = cls._create_body("Far Lamp", "2", cls.type_lodge, other_grand)
        stranger = cls._create_member("Gema Lejos Ruiz", cls.foreign_lodge, "9001", (cls.degree_1,))
        cls._install(stranger, cls.foreign_lodge, cls.office_secretary)
        cls.user_foreign = cls._open_access(cls.foreign_lodge, cls.office_secretary, "far@office.example.com").user_id
        cls.user_foreign.write({"password": PASSWORD, "lang": "en_US"})
        cls.customer = cls.env["res.users"].create(
            {"name": "Hugo Nadie", "login": "hugo@example.com", "password": PASSWORD, "lang": "en_US",
             "group_ids": [(6, 0, cls.env.ref("base.group_portal").ids)]}
        )

    def _login(self, user=None):
        user = user or self.user
        self.authenticate(user.login, PASSWORD)

    def _post(self, url, csrf=True, **data):
        if csrf:
            data["csrf_token"] = Request.csrf_token(self)
        return self.url_open(url, data=data or {"nothing": "1"})

    def _open_b(self):
        self.in_b.action_portal_open()

    def _get(self, url):
        return self.url_open(url)

    # Pages -------------------------------------------------------------------

    def test_member_of_two_lodges_with_the_portal_in_one(self):
        self._login()
        self.assertIn("/my/fraternity", self._get("/my").text)
        self.assertEqual(self.in_a.portal_state, "active")
        for url in ("/my/fraternity", "/my/fraternity/card", "/my/fraternity/email", "/my/account"):
            response = self._get(url)
            self.assertEqual(response.status_code, 200, url)
            self.assertNotIn(CANARY.lower(), response.text.lower(), url)
        page = self._get("/my/fraternity").text
        for text in ("Lamp of the North", "Lightkeeper", "Purser", self.in_a.number, "In good standing"):
            self.assertIn(text, page)
        self.assertEqual(self._get(f"/my/fraternity/card/{self.in_b.id}").status_code, 404)

    def test_places_for_other_modules(self):
        """docs/arquitectura.md promises them to the modules that add pages."""
        self._login()
        page = self._get("/my/fraternity").text
        self.assertIn('id="fraternity_portal_cards"', page)
        self.assertIn('name="membership_extra"', page)

    def test_member_of_two_lodges_with_the_portal_in_both(self):
        self._open_b()
        self._login()
        page = self._get("/my/fraternity").text
        self.assertIn("Lamp of the North", page)
        self.assertIn(CANARY, page)
        self.assertNotIn(self.master_b.name, page)
        self.assertEqual(self._get(f"/my/fraternity/card/{self.in_b.id}").status_code, 200)
        # B closes it, and what is left is A.
        self._as(self.in_b, self.user_secretary_b).action_portal_close()
        self.env.flush_all()
        page = self._get("/my/fraternity").text
        self.assertIn("Lamp of the North", page)
        self.assertNotIn(CANARY, page)
        self.assertEqual(self._get(f"/my/fraternity/card/{self.in_b.id}").status_code, 404)

    def test_degree_of_a_lodge_without_the_portal(self):
        """The degree is his, and the page does not name the lodge."""
        self._give_degree(self.purser_a, self.lodge_b, self.degree_study, self.today)
        self._login()
        page = self._get("/my/fraternity").text
        self.assertIn("Reader", page)
        self.assertNotIn(CANARY, page)

    def test_somebody_who_is_not_a_member(self):
        self._login(self.customer)
        home = self._get("/my")
        self.assertEqual(home.status_code, 200)
        self.assertNotIn("fraternity", home.text.lower())
        self.assertNotIn("membership", home.text.lower())
        for url in ("/my/fraternity", "/my/fraternity/card", "/my/fraternity/email", "/my/email/confirm/x"):
            self.assertEqual(self._get(url).status_code, 404, url)
        account = self._get("/my/account").text
        self.assertNotIn("/my/fraternity", account)

    def test_wrong_ids_are_the_same_404(self):
        self._login()
        answers = {
            self._clean(self._get(f"/my/fraternity/card/{card}"))
            for card in (self.in_b.id, self._membership(self.master_a, self.lodge_a).id, 99999999)
        }
        self.assertEqual(len(answers), 1)
        for url in ("/my/fraternity/card/%s/renew", "/my/fraternity/email/dismiss/%s"):
            with mute_logger("odoo.http"):
                self.assertEqual(self._post(url % self.in_b.id).status_code, 404)

    def test_anonymous(self):
        self.authenticate(None, None)
        for url in ("/my/fraternity", "/my/fraternity/card", "/my/fraternity/email"):
            self.assertIn("/web/login", self._get(url).url)

    def test_leaver_with_an_open_session(self):
        self._login()
        self.assertEqual(self._get("/my/fraternity").status_code, 200)
        self._move(self.in_a, "fraternity.movement_type_resignation")
        self.env.flush_all()
        self.assertIn("/web/login", self._get("/my/fraternity").url)

    # Card --------------------------------------------------------------------

    def _clean(self, response):
        """Status and text without what changes in every request."""
        text = re.sub(r'csrf_token: "[^"]*"|[?&]t=\d+|nonce="[^"]*"', "", response.text)
        return response.status_code, re.sub(r"/fraternity/[\w/-]*", "", text)

    def test_check_of_a_card(self):
        url = f"/fraternity/check/{self.in_a.portal_token}"
        for officer in (self.user_secretary_a, self.user_secretary_b, self.user_supervisor):
            self._login(officer)
            page = self._get(url).text
            for text in (self.purser_a.name, self.in_a.number, "Lamp of the North", "Lightkeeper", "May attend"):
                self.assertIn(text, page)
        self._move(self.in_a, "fraternity.movement_type_suspension", reason="a grave matter")
        self.env.flush_all()
        self._login(self.user_secretary_b)
        page = self._get(url).text
        self.assertIn("May not attend", page)
        self.assertNotIn("grave", page)
        self.assertNotIn("uspen", page)

    def test_check_says_nothing_to_the_others(self):
        right = f"/fraternity/check/{self.in_a.portal_token}"
        wrong = f"/fraternity/check/{'x' * len(self.in_a.portal_token)}"
        for user in (None, self.customer, self.user, self.user_foreign):
            if user:
                self._login(user)
            else:
                self.authenticate(None, None)
            for suffix in ("", "?debug=1"):
                first, second = self._clean(self._get(right + suffix)), self._clean(self._get(wrong + suffix))
                self.assertEqual(first[0], 404)
                self.assertEqual(
                    first[1].replace(right, ""), second[1].replace(wrong, ""), f"{user and user.login} {suffix}"
                )
        self._login(self.user_secretary_a)
        self.assertEqual(self._get(wrong).status_code, 404)

    def test_card_that_stops_working(self):
        self._login()
        first = self.in_a.portal_token
        self.assertIn("data:image/svg+xml;base64,", self._get("/my/fraternity/card").text)
        self._post(f"/my/fraternity/card/{self.in_a.id}/renew")
        self.env.invalidate_all()
        self.assertNotEqual(self.in_a.portal_token, first)
        self._as(self.in_a, self.user_secretary_a).action_portal_revoke_card()
        self.env.flush_all()
        self._post(f"/my/fraternity/card/{self.in_a.id}/renew")
        self.env.invalidate_all()
        self.assertFalse(self.in_a.portal_token, "The member gave himself a card that was cancelled")
        self.assertIn("has been cancelled", self._get("/my/fraternity/card").text)
        self._login(self.user_secretary_a)
        self.assertEqual(self._get(f"/fraternity/check/{first}").status_code, 404)

    def test_officer_with_a_member_url(self):
        self._login(self.user_secretary_a)
        self.assertEqual(self._get("/my/fraternity").status_code, 404)

    # Email -------------------------------------------------------------------

    def _ask(self, email, password=PASSWORD):
        with self.mock_mail_gateway():
            return self._post("/my/fraternity/email", email=email, password=password).text

    def _link(self):
        return re.search(r"/my/email/confirm/[\w-]+", self._mails[0]["body"]).group()

    def test_change_of_email(self):
        previous = self.user.login
        self.in_a.portal_proposed_email = "new.home@example.com"
        self._login()
        self.assertIn("new.home@example.com", self._get("/my/fraternity/email").text)
        self.assertIn("password is not correct", self._ask("new.home@example.com", "wrong"))
        self.assertFalse(self._mails)
        self.assertIn("valid for 24 hours", self._ask("New.Home@example.com"))
        self.assertEqual(self._mails[0]["email_to"], ["new.home@example.com"])
        self.assertNotIn(previous, self._mails[0]["body"])
        link = self._link()
        self.assertIn("Confirm your new address", self._get(link).text)
        self.env.invalidate_all()
        self.assertEqual(self.user.login, previous, "Opening the link is not enough")
        with self.mock_mail_gateway():
            self.assertIn("has been changed", self._post(link).text)
        self.env.invalidate_all()
        self.assertEqual((self.user.login, self.purser_a.email), ("new.home@example.com",) * 2)
        self.assertFalse(self.in_a.portal_proposed_email)
        told = [mail for mail in self._mails if previous in str(mail["email_to"])]
        self.assertEqual(len(told), 1)
        self.assertNotIn("new.home", told[0]["body"])
        self.assertEqual(self._get("/my/fraternity").status_code, 200, "The session goes on")
        self.assertIn("not valid or has expired", self._get(link).text)

    def test_email_of_somebody_else(self):
        self._login()
        self.assertIn("valid for 24 hours", self._ask(self.customer.login))
        self.assertFalse(self._mails, "And the page says the same as always")
        self._ask("new.home@example.com")
        link = self._link()
        self._open_as_novice()
        self.assertIn("not valid or has expired", self._get(link).text)
        self.customer.login = "new.home@example.com"
        self.env.flush_all()
        self._login()
        self.assertIn("not valid or has expired", self._post(link).text)

    def test_the_links_are_few(self):
        """Any address may be written, so the page is no way to fill the mailbox of others."""
        self._login()
        for index in range(3):
            self.assertIn("valid for 24 hours", self._ask(f"somebody{index}@example.com"))
            self.assertEqual(len(self._mails), 1)
        self.assertIn("wait an hour", self._ask("somebody@example.com"))
        self.assertFalse(self._mails)
        self.assertIn("wait an hour", self._ask(self.customer.login), "and it does not tell who has an account")
        self.user.fraternity_email_links = [fields.Datetime.to_string(fields.Datetime.now() - timedelta(hours=2))] * 3
        self.env.flush_all()
        self.assertIn("valid for 24 hours", self._ask("somebody@example.com"))

    @mute_logger("odoo.addons.base.models.res_users")
    def test_the_password_is_not_tried_for_ever(self):
        self.env["ir.config_parameter"].set_param("base.login_cooldown_after", 3)
        self.addCleanup(setattr, self.registry, "_login_failures", None)
        self.registry._login_failures = None
        self._login()
        for _attempt in range(3):
            self.assertIn("password is not correct", self._ask("new.home@example.com", "wrong"))
        self.assertIn("password is not correct", self._ask("new.home@example.com"), "even with the right one, for a minute")
        self.assertFalse(self._mails)

    def _open_as_novice(self):
        membership = self._membership(self.novice_a, self.lodge_a)
        membership.action_portal_open()
        user = self.novice_a.partner_id._get_fraternity_portal_user()
        user.password = PASSWORD
        self.env.flush_all()
        self._login(user)

    def test_discard_the_proposal(self):
        self.in_a.portal_proposed_email = "wrong@example.com"
        self._login()
        self._post(f"/my/fraternity/email/dismiss/{self.in_a.id}")
        self.env.invalidate_all()
        self.assertFalse(self.in_a.portal_proposed_email)

    @mute_logger("odoo.http")
    def test_csrf(self):
        self._login()
        token = self.in_a.portal_token
        self.assertEqual(self._post(f"/my/fraternity/card/{self.in_a.id}/renew", csrf=False).status_code, 400)
        self.assertEqual(
            self._post("/my/fraternity/email", csrf=False, email="new@example.com", password=PASSWORD).status_code, 400
        )
        self.env.invalidate_all()
        self.assertEqual(self.in_a.portal_token, token)

    # Contact data --------------------------------------------------------------

    def _submit(self, **values):
        partner = self.user.partner_id
        response = self._post(
            "/my/address/submit",
            **{"partner_id": str(partner.id), "name": partner.name, "email": partner.email, "callback": "/my/fraternity",
               "address_type": "billing", "use_delivery_as_billing": "True", "required_fields": "name,email", **values},
        )
        self.env.invalidate_all()
        return json.loads(response.text)

    def test_contact_data(self):
        self._login()
        page = self._get("/my/account?redirect=/my/fraternity").text
        self.assertEqual(len(re.findall(r"readonly=\"1\"", page)), 2)
        self.assertEqual(self._submit(phone="600 000 001"), {"redirectUrl": "/my/fraternity"})
        self.assertEqual(self.purser_a.phone, "600 000 001")
        name, email = self.purser_a.name, self.purser_a.email
        self.assertEqual(self._submit(name="Another Name", phone="600 000 001")["invalid_fields"], ["name"])
        self.assertEqual(self._submit(email="other@example.com", phone="600 000 001")["invalid_fields"], ["email"])
        self.assertEqual((self.purser_a.name, self.purser_a.email), (name, email))

    def test_deleted_account_keeps_the_register(self):
        self._open_b()
        self._login()
        self._post("/my/deactivate_account", validation=self.user.login, password=PASSWORD, request_blacklist="1")
        self.env.invalidate_all()
        self.assertFalse(self.user.active)
        self.assertTrue(self.purser_a.partner_id.active)
        self.assertEqual((self.in_a.portal_state, self.in_b.portal_state), ("off", "off"))
        self.assertFalse(self.env["res.users.deletion"].search([("user_id", "=", self.user.id)]))

    def test_two_step_sign_in(self):
        """It comes with Community and the page takes the member there."""
        self.assertIn("auth_totp_portal", self.env["ir.module.module"]._installed())
        self._login()
        self.assertIn("two-step sign-in", self._get("/my/fraternity").text)
        self.assertIn("auth_totp_portal_enable", self._get("/my/security").text)
