import logging

from odoo import _, http
from odoo.addons.auth_signup.controllers.main import AuthSignupHome
from odoo.http import request

_logger = logging.getLogger(__name__)


class FraternityAuth(AuthSignupHome):
    @http.route()
    def web_auth_reset_password(self, *args, **kw):
        """Answer the same whether the account exists or not.

        Odoo says "No account found", and that tells anybody who is a member.
        """
        if request.httprequest.method == "POST" and not kw.get("token") and not request.session.get("auth_signup_token"):
            login = (kw.get("login") or "").strip()
            if login:
                try:
                    with request.env.cr.savepoint():
                        request.env["res.users"].sudo().reset_password(login)
                except Exception:  # noqa: BLE001 - whatever happens, the answer is the same
                    _logger.info("A password reset was requested and could not be served.")
            qcontext = self.get_auth_signup_qcontext()
            qcontext.pop("error", None)
            qcontext["message"] = _("If the address has an account, you will receive a message with the instructions.")
            response = request.render("auth_signup.reset_password", qcontext)
            response.headers["X-Frame-Options"] = "SAMEORIGIN"
            response.headers["Content-Security-Policy"] = "frame-ancestors 'self'"
            return response
        return super().web_auth_reset_password(*args, **kw)
