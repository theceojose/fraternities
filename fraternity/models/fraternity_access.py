import logging
import secrets

from odoo import _, api, fields, models
from odoo.exceptions import AccessError, UserError, ValidationError

_logger = logging.getLogger(__name__)


class FraternityAccess(models.Model):
    """Internal user of an office, for example "Secretary · Lodge 12".

    The user belongs to the office and not to the person: a member who holds an
    office uses this user for it, limited to one company, and his portal user
    for the rest. When the successor is installed the password, the second
    factor and the open sessions of the previous holder stop working.
    """

    _name = "fraternity.access"
    _description = "Officer Access"
    _order = "body_id, office_id"

    body_id = fields.Many2one("fraternity.body", required=True, ondelete="cascade", index=True)
    company_id = fields.Many2one(related="body_id.company_id", store=True, index=True)
    office_id = fields.Many2one("fraternity.office", required=True, ondelete="restrict")
    role = fields.Selection(related="office_id.access_role", string="Access", store=True)
    login = fields.Char(string="Email of the Office", required=True, help="Mailbox of the body, not of the person.")
    user_id = fields.Many2one("res.users", string="User", readonly=True, copy=False, ondelete="set null", index=True)
    # Whoever configures the accesses does not read the members.
    term_id = fields.Many2one(
        "fraternity.office.term",
        string="Current Term",
        readonly=True,
        copy=False,
        ondelete="set null",
        groups="fraternity.group_officer,fraternity.group_supervisor",
    )
    member_id = fields.Many2one(
        related="term_id.member_id",
        store=True,
        string="Holder",
        groups="fraternity.group_officer,fraternity.group_supervisor",
    )
    state = fields.Selection(
        [
            ("draft", "Without a user"),
            ("active", "Open"),
            ("paused", "Paused: the holder may not attend"),
            ("closed", "Closed"),
        ],
        default="draft",
        required=True,
        readonly=True,
    )

    _body_office_uniq = models.Constraint("UNIQUE(body_id, office_id)", "This office already has an access in the body.")
    _user_uniq = models.Constraint("UNIQUE(user_id)", "A user belongs to one office only.")

    @api.model
    def _get_roles(self):
        """Role -> (label, group). Other modules add theirs."""
        return {
            "secretary": (_("Secretary"), "fraternity.group_secretary"),
            "treasurer": (_("Treasurer"), "fraternity.group_treasurer"),
            "presiding": (_("Presiding officer"), "fraternity.group_presiding"),
        }

    def _has_duty(self, duty):
        """Whether it does now the work of "secretary", "treasurer" or "presiding".

        Hook: a role of another module may do it too, under another name.
        """
        self.ensure_one()
        return self.state == "active" and self.role == duty

    def _get_groups(self):
        self.ensure_one()
        xmlid = self._get_roles()[self.role][1]
        return self.env.ref(xmlid)

    @api.depends("body_id.display_name", "office_id.name")
    def _compute_display_name(self):
        for access in self:
            access.display_name = " · ".join(
                part for part in (access.office_id.name, access.body_id.display_name) if part
            )

    @api.constrains("office_id")
    def _check_role(self):
        for access in self:
            if not access.office_id.access_role:
                raise ValidationError(_("The office “%s” gives no access in Odoo.", access.office_id.name))

    @api.constrains("login")
    def _check_login(self):
        """The mailbox of a person would mix both accesses."""
        for access in self:
            members = self.env["fraternity.member"].sudo().with_context(active_test=False)
            if members.search_count([("partner_id.email", "=ilike", access.login.strip())], limit=1):
                raise ValidationError(_("Use a mailbox of the body: this one belongs to a member."))

    def action_open(self):
        """Create the user, or open it again, and send the invitation."""
        self.check_access("write")
        for access in self:
            access._sync(open_it=True)
        return True

    def action_close(self):
        self.check_access("write")
        self._close("closed")
        return True

    def _close(self, state):
        for access in self.sudo():
            access._revoke()
            access.write({"state": state})
            access.user_id.active = False

    def write(self, vals):
        if not self.env.su and {"user_id", "term_id", "state"} & vals.keys():
            raise AccessError(_("An access is opened and closed with its buttons."))
        return super().write(vals)

    @api.model_create_multi
    def create(self, vals_list):
        protected = {"user_id", "term_id", "state"}
        if not self.env.su and any(protected & vals.keys() for vals in vals_list):
            raise AccessError(_("An access is opened and closed with its buttons."))
        # Whoever configures the accesses may not write the term, not even
        # empty, so a default that somebody has set is removed afterwards.
        accesses = super().create(self._with_protected_defaults(vals_list, protected - {"term_id"}))
        if not self.env.su:
            accesses.sudo().term_id = False
        return accesses

    def _prepare_user_values(self):
        self.ensure_one()
        return {
            "name": self.display_name,
            "login": self.login.strip(),
            "email": self.login.strip(),
            "company_id": self.company_id.id,
            "company_ids": [(6, 0, self.company_id.ids)],
            "group_ids": [(6, 0, self._get_groups().ids)],
        }

    def _sync(self, open_it=False):
        """Bring the user in line with whoever holds the office today."""
        for access in self.sudo():
            term = self.env["fraternity.office.term"].sudo().search(
                [("body_id", "=", access.body_id.id), ("office_id", "=", access.office_id.id), ("state", "=", "active")],
                order="date_start desc, id desc",
                limit=1,
            )
            changed = access.term_id.member_id != term.member_id
            access.term_id = term
            if not term:
                if access.state in ("active", "paused"):
                    access._close("closed")
                if open_it:
                    raise UserError(_("Install first the officer who will use this access."))
                continue
            if not term.membership_id.standing_id.can_attend:
                # Suspended or expelled in the order, maybe by another body.
                if access.state == "active":
                    access._close("paused")
                if open_it:
                    raise UserError(_("The holder of the office may not attend: install another officer first."))
                continue
            if access.state not in ("active", "paused") and not open_it:
                continue
            values = access._prepare_user_values()
            user = access.user_id.with_context(no_reset_password=True)
            if user:
                user.write({**values, "active": True})
            else:
                user = self.env["res.users"].sudo().with_context(no_reset_password=True).create(values)
                access.user_id = user
            reopened = access.state != "active"
            access.state = "active"
            if changed or reopened:
                access._revoke()
                access._invite()

    def _revoke(self):
        """Whatever the previous holder knew or left open stops working."""
        for user in self.sudo().user_id:
            user.write({"password": secrets.token_urlsafe(32), "totp_secret": False})
            user.api_key_ids.unlink()
            self.env["auth_totp.device"].sudo().search([("user_id", "=", user.id)]).unlink()
            if "auth_passkey_key_ids" in user._fields:
                user.auth_passkey_key_ids.unlink()
            # The browsers where the previous holder accepted notifications.
            self.env["mail.push.device"].sudo().search([("partner_id", "=", user.partner_id.id)]).unlink()
            # A link to set the password is valid until the next sign-in, so
            # this entry cancels those already sent.
            user.with_user(user)._update_last_login()

    def _invite(self):
        for user in self.sudo().user_id:
            try:
                with self.env.cr.savepoint():
                    user.with_context(create_user=True).action_reset_password()
            except UserError as error:
                # Without a mail server the administrator sends the link by hand.
                _logger.warning("The invitation of user %s could not be sent: %s", user.id, error)
