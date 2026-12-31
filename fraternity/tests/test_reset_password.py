import re
from types import SimpleNamespace
from unittest.mock import patch

from odoo import http
from odoo.exceptions import AccessDenied
from odoo.tests import HttpCase, new_test_user, tagged


@tagged("post_install", "-at_install")
class TestResetPassword(HttpCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.user = new_test_user(
            cls.env, login="somebody@example.com", groups="base.group_portal", email="somebody@example.com"
        )

    def _ask(self, login):
        self.authenticate(None, None)
        response = self.url_open(
            "/web/reset_password", data={"login": login, "csrf_token": http.Request.csrf_token(self)}, allow_redirects=False
        )
        text = re.sub(r"csrf_token[^>]*>", "", response.text)
        text = re.sub(r"\"csrf_token\": \"[^\"]*\"|csrf_token: \"[^\"]*\"", "", text)
        return response.status_code, text.replace(login, "LOGIN")

    def test_same_answer_with_and_without_account(self):
        known = self._ask("somebody@example.com")
        unknown = self._ask("nobody@example.com")
        self.assertEqual(known, unknown)
        messages = ("If the address has an account", "Si la dirección tiene una cuenta")
        self.assertTrue([text for text in messages if text in unknown[1]])

    def test_the_page_does_the_same_work_with_and_without_account(self):
        """Sending the message there took longer, and the clock told who has an account."""
        Users = self.registry["res.users"]
        with patch.object(Users, "action_reset_password") as send:
            self._ask("somebody@example.com")
            self._ask("somebody@example.com")
            self._ask("nobody@example.com")
            self.assertFalse(send.called)
            requests = self.env["fraternity.password.request"].search([])
            self.assertEqual(sorted(requests.mapped("login")), ["nobody@example.com", "somebody@example.com"])
            requests._cron_send()
            self.assertEqual(send.call_count, 1)
        self.assertFalse(requests.exists())

    def test_an_address_in_the_link_does_not_tell(self):
        """Odoo took to the sign-in page only the addresses that have an account."""
        self.authenticate(None, None)
        for path in ("/web/reset_password", "/web/signup"):
            for extra in ("", "&token=x"):
                answers = [
                    self.url_open(f"{path}?signup_email={login}{extra}", allow_redirects=False)
                    for login in ("somebody@example.com", "nobody@example.com")
                ]
                self.assertEqual(answers[0].status_code, answers[1].status_code, path + extra)
                self.assertFalse(answers[0].is_redirect)

    def test_signing_in_takes_the_same_time(self):
        """The slow check of the password also runs when there is no account."""
        Users = self.env["res.users"]
        no_password = new_test_user(self.env, login="invited@example.com", groups="base.group_portal")
        self.env.cr.execute("UPDATE res_users SET password = NULL WHERE id = %s", [no_password.id])
        context = type(Users._crypt_context())
        for login, hashes in (("somebody@example.com", 0), ("nobody@example.com", 1), ("invited@example.com", 1)):
            with patch.object(context, "hash", return_value="x") as slow, self.assertRaises(AccessDenied):
                Users._login({"type": "password", "login": login, "password": "wrong"}, {"interactive": True})
            self.assertEqual(slow.call_count, hashes, login)
        # Blocked for too many attempts, nobody's password is checked.
        denied = patch.object(self.registry["res.users"], "_on_login_cooldown", return_value=True)
        request = SimpleNamespace(httprequest=SimpleNamespace(remote_addr="10.0.0.1", environ={"REMOTE_ADDR": "10.0.0.1"}))
        with denied, patch("odoo.addons.base.models.res_users.request", request), patch.object(context, "hash") as slow:
            with self.assertLogs("odoo.addons.base.models.res_users", "WARNING"), self.assertRaises(AccessDenied):
                Users._login({"type": "password", "login": "nobody@example.com", "password": "wrong"}, {"interactive": True})
        self.assertFalse(slow.called)

    def test_open_registration_is_closed(self):
        self.assertEqual(self.env["res.users"]._get_signup_invitation_scope(), "b2b")
        self.assertEqual(self.url_open("/web/signup").status_code, 404)
