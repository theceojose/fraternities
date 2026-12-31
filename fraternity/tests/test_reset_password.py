import re

from odoo import http
from odoo.tests import HttpCase, new_test_user, tagged


@tagged("post_install", "-at_install")
class TestResetPassword(HttpCase):
    def _ask(self, login):
        self.authenticate(None, None)
        response = self.url_open(
            "/web/reset_password", data={"login": login, "csrf_token": http.Request.csrf_token(self)}, allow_redirects=False
        )
        text = re.sub(r"csrf_token[^>]*>", "", response.text)
        text = re.sub(r"\"csrf_token\": \"[^\"]*\"|csrf_token: \"[^\"]*\"", "", text)
        return response.status_code, text.replace(login, "LOGIN")

    def test_same_answer_with_and_without_account(self):
        new_test_user(self.env, login="somebody@example.com", groups="base.group_portal", email="somebody@example.com")
        known = self._ask("somebody@example.com")
        unknown = self._ask("nobody@example.com")
        self.assertEqual(known, unknown)
        self.assertIn("If the address has an account", unknown[1])

    def test_open_registration_is_closed(self):
        self.assertEqual(self.env["res.users"]._get_signup_invitation_scope(), "b2b")
        self.assertEqual(self.url_open("/web/signup").status_code, 404)
