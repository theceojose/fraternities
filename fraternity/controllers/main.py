from odoo import _, http
from odoo.addons.auth_signup.controllers.main import AuthSignupHome
from odoo.addons.web.controllers.binary import Binary
from odoo.http import request


class FraternityAuth(AuthSignupHome):
    @http.route()
    def web_auth_reset_password(self, *args, **kw):
        """Answer the same whether the account exists or not.

        Odoo says "No account found", and that tells anybody who is a member.
        """
        if request.httprequest.method == "POST" and not kw.get("token") and not request.session.get("auth_signup_token"):
            login = (kw.get("login") or "").strip()
            if login:
                request.env["fraternity.password.request"]._ask(login)
            qcontext = self.get_auth_signup_qcontext()
            qcontext.pop("error", None)
            qcontext["message"] = _("If the address has an account, you will receive a message with the instructions.")
            response = request.render("auth_signup.reset_password", qcontext)
            response.headers["X-Frame-Options"] = "SAMEORIGIN"
            response.headers["Content-Security-Policy"] = "frame-ancestors 'self'"
            return response
        return super().web_auth_reset_password(*args, **kw)

    def get_auth_signup_qcontext(self):
        """Odoo sends to the sign-in page, with the login written, whoever
        opens /web/reset_password?signup_email= with the address of a user."""
        qcontext = super().get_auth_signup_qcontext()
        qcontext.pop("signup_email", None)
        return qcontext


class FraternityBinary(Binary):
    @http.route()
    def company_logo(self, dbname=None, **kw):
        """Odoo gives the logo of any company to anybody, without a session.

        With numbers in a row that shows all the bodies, and what they are.
        """
        if kw.get("company"):
            user = request.env["res.users"].sudo().browse(request.session.uid or [])
            if str(kw["company"]) not in {str(id_) for id_ in user.company_ids.ids}:
                kw.pop("company")
        return super().company_logo(dbname=dbname, **kw)
