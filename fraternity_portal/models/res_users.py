import binascii
import secrets
from datetime import timedelta

from odoo import SUPERUSER_ID, _, fields, models, tools
from odoo.exceptions import AccessError, UserError
from odoo.orm.models import NO_ACCESS

EMAIL_SCOPE = "fraternity-portal-email"
MAX_LINKS = 3  # in an hour, to any address


class ResUsers(models.Model):
    _inherit = "res.users"

    fraternity_needs_password = fields.Boolean(
        string="Password Not Chosen Yet", copy=False, groups="base.group_system", help="The member has not chosen a password since the access was opened."
    )

    fraternity_email_links = fields.Json(copy=False, groups=NO_ACCESS, help="Moments of the last links to change the email.")

    def write(self, vals):
        if not self.env.su and {"name", "email", "login"} & vals.keys():
            # A user may change his own name and email by RPC, and with the
            # email the password is recovered.
            own = self.filtered(lambda user: user == self.env.user and user.share)
            if own.sudo().partner_id.fraternity_member_ids:
                raise AccessError(_("Change your email address in its page of the portal."))
        if vals.get("password") and "fraternity_needs_password" not in vals:
            needing = self.sudo().filtered("fraternity_needs_password")
            super(ResUsers, needing).write({"fraternity_needs_password": False})
        return super().write(vals)

    # Access --------------------------------------------------------------------

    def _fraternity_reopen(self, company):
        """Open a closed access as if it were new.

        While it was closed a secretary could change the email, so nothing of
        what was valid before is kept.
        """
        self.ensure_one()
        user = self.sudo()
        password = user._crypt_context().hash(secrets.token_urlsafe(32))
        user._set_encrypted_password(user.id, password)
        user.api_key_ids.unlink()
        self.env["auth_totp.device"].sudo().search([("user_id", "=", user.id)]).unlink()
        if "auth_passkey_key_ids" in user._fields:
            user.auth_passkey_key_ids.unlink()
        values = {
            "active": True,
            "totp_secret": False,
            "fraternity_needs_password": True,
            "company_id": company.id,
            "company_ids": [(6, 0, company.ids)],
        }
        login = tools.email_normalize(user.partner_id.email)
        if login != user.login:
            values["login"] = login
        user.write(values)

    def _fraternity_archive(self):
        for user in self:
            # The user may be closing his own access, and Odoo forbids it.
            user.with_user(SUPERUSER_ID).write({"active": False})
            # Otherwise a pending invitation would create another user.
            user.partner_id.sudo().signup_cancel()

    def _fraternity_send_invitation(self):
        self.ensure_one()
        user = self.sudo()
        partner = user.partner_id
        if user.fraternity_needs_password:
            partner.signup_prepare(signup_type="signup")
            return partner._fraternity_send_account_mail(partner.email, "welcome", partner._get_signup_url())
        return partner._fraternity_send_account_mail(partner.email, "again", f"{user.get_base_url()}/my")

    def _deactivate_portal_user(self, **post):
        """A member who deletes his account keeps his contact.

        Odoo archives the contact and deletes it later, and here it is the
        register of his bodies. It also says it in the contact, which all of
        them read.
        """
        members = self.sudo().filtered(lambda user: user.share and user.partner_id.fraternity_member_ids)
        for user in members:
            memberships = user.partner_id.fraternity_member_ids.with_context(active_test=False).membership_ids
            memberships._portal_close()
            memberships.write({"portal_token": False})
            if user.active:
                user._fraternity_archive()
        others = self - self.browse(members.ids)
        if others:
            return super(ResUsers, others)._deactivate_portal_user(**post)

    # Email ---------------------------------------------------------------------

    def _get_fraternity_email_digest(self):
        """Changes with the email, so that a link works only once."""
        self.ensure_one()
        user = self.sudo()
        return tools.hmac(user.env, EMAIL_SCOPE, (user.id, user.login, user.partner_id.email or ""))

    def _fraternity_request_email(self, email):
        """Send the link to the new address, unless somebody else uses it.

        The caller answers the same in both cases.
        """
        self.ensure_one()
        user = self.sudo()
        # Otherwise a member could fill any mailbox with the messages of this server.
        now = fields.Datetime.now()
        recent = [moment for moment in user.fraternity_email_links or [] if moment > fields.Datetime.to_string(now - timedelta(hours=1))]
        if len(recent) >= MAX_LINKS:
            raise UserError(_("You have already asked for several links: look at the messages received, or wait an hour."))
        user.fraternity_email_links = [*recent, fields.Datetime.to_string(now)]
        if user.partner_id._is_fraternity_login_taken(email):
            return
        token = tools.misc.hash_sign(
            user.env, EMAIL_SCOPE, [user.id, email, user._get_fraternity_email_digest()], expiration_hours=24
        )
        user.partner_id._fraternity_send_account_mail(
            email, "confirm", f"{user.get_base_url()}/my/email/confirm/{token}"
        )

    def _fraternity_read_email_token(self, token):
        """New address of a link, or False if it is not valid for this user."""
        self.ensure_one()
        try:
            values = tools.misc.verify_hash_signed(self.sudo().env, EMAIL_SCOPE, token)
        except (ValueError, IndexError, binascii.Error):
            return False
        if not values or values[0] != self.id or not tools.consteq(values[2], self._get_fraternity_email_digest()):
            return False
        return values[1]

    def _fraternity_change_email(self, token):
        """Change the address with which the member signs in."""
        self.ensure_one()
        user = self.sudo()
        email = user._fraternity_read_email_token(token)
        if not email or user.partner_id._is_fraternity_login_taken(email):
            raise UserError(_("The link is not valid or has expired. Ask for another one."))
        previous = user.partner_id.email
        # sudo: the member has shown that both accounts are his.
        user.partner_id.write({"email": email})
        user.write({"login": email})
        user.partner_id.signup_cancel()
        user.partner_id.fraternity_member_ids.membership_ids.write({"portal_proposed_email": False})
        if previous and tools.email_normalize(previous) != email:
            user.partner_id._fraternity_send_account_mail(previous, "changed")
