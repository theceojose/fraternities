import logging

from odoo import _, models
from odoo.exceptions import UserError
from odoo.tools import escape_psql

_logger = logging.getLogger(__name__)


class ResPartner(models.Model):
    _inherit = "res.partner"

    def _check_fraternity_email_change(self, email):
        """Say how to change it, and not that another body opened the portal."""
        try:
            return super()._check_fraternity_email_change(email)
        except UserError as error:
            raise UserError(
                _("This email is not changed here: use the button “Change Email” of the membership.")
            ) from error

    def _get_fraternity_portal_user(self, only_active=False):
        """User with which the member enters the portal, open or closed."""
        self.ensure_one()
        users = self.sudo().with_context(active_test=only_active).user_ids.filtered("share")
        return users.sorted("active", reverse=True)[:1]

    def _is_fraternity_login_taken(self, email):
        """Whether somebody else signs in with this address."""
        self.ensure_one()
        return bool(
            self.env["res.users"]
            .sudo()
            .with_context(active_test=False)
            .search_count([("login", "=ilike", escape_psql(email)), ("partner_id", "!=", self.id)], limit=1)
        )

    def _get_fraternity_account_texts(self):
        """Kind of email -> subject, text and label of the link.

        None says the body, the order nor that there is a membership.
        """
        return {
            "welcome": (
                _("Your access"),
                _("An access has been opened for you. Choose your password to enter. The link expires in a few days."),
                _("Choose the password"),
            ),
            "again": (
                _("Your access"),
                _("An access has been opened for you. Sign in with your usual password."),
                _("Sign in"),
            ),
            "notice": (_("You have a new notice"), _("You have a new notice. Sign in to read it."), _("Sign in")),
            "confirm": (
                _("Confirm your email address"),
                _(
                    "Somebody asked to use this address to sign in. If it was you, confirm it within 24 hours. "
                    "If it was not you, ignore this message."
                ),
                _("Confirm the address"),
            ),
            "changed": (
                _("Your email address has changed"),
                _(
                    "This address is no longer used to sign in to your account. If you did not ask for the change, "
                    "tell the administration at once."
                ),
                False,
            ),
        }

    def _fraternity_send_account_mail(self, email_to, kind, url=False):
        """Send a neutral email about the access of this contact.

        :return: whether it left
        """
        self.ensure_one()
        partner = self.sudo().with_context(lang=self.sudo().lang or self.env.lang)
        subject, text, label = partner._get_fraternity_account_texts()[kind]
        body = partner.env["ir.qweb"]._render(
            "fraternity_portal.account_mail", {"text": text, "url": url if label else False, "label": label}
        )
        # Without the name or the address of the body.
        sender = self.env.company.sudo().default_from_email or self.env.ref("base.partner_root").sudo().email_formatted
        try:
            with self.env.cr.savepoint():
                partner.env["mail.mail"].create(
                    {
                        "subject": subject,
                        "body_html": body,
                        "email_from": sender,
                        "email_to": email_to,
                        "auto_delete": True,
                    }
                ).send(raise_exception=True)
        except Exception:  # noqa: BLE001 - without a mail server the access is opened all the same
            _logger.warning("An account email of contact %s could not be sent.", self.id, exc_info=True)
            return False
        return True
