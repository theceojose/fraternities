import base64
import secrets

from reportlab.graphics.barcode.qrencoder import QRCode, QRErrorCorrectLevel

from odoo import _, api, fields, models
from odoo.exceptions import AccessError, UserError
from odoo.tools import email_normalize

# Odoo writes in the contact "Portal Access Granted", and the contact is read
# by every body of the member.
SILENT = {"mail_create_nolog": True, "mail_notrack": True, "no_reset_password": True}


class FraternityMembership(models.Model):
    _inherit = "fraternity.membership"

    portal_state = fields.Selection(
        [("off", "Without portal"), ("invited", "Invited"), ("active", "In use")],
        string="Portal",
        default="off",
        required=True,
        readonly=True,
        copy=False,
        tracking=True,
        index=True,
        help="Invited: the member has not entered yet since this body opened the portal.",
    )
    portal_proposed_email = fields.Char(string="Proposed Email", readonly=True, copy=False)
    portal_token = fields.Char(string="Code of the Card", readonly=True, copy=False, groups="base.group_system")
    has_portal_card = fields.Boolean(string="Has a Card", compute="_compute_has_portal_card", compute_sudo=True)

    _portal_token_uniq = models.UniqueIndex("(portal_token) WHERE portal_token IS NOT NULL")

    _portal_fields = {"portal_state", "portal_proposed_email", "portal_token"}

    @api.depends("portal_token")
    def _compute_has_portal_card(self):
        for membership in self:
            membership.has_portal_card = bool(membership.portal_token)

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            self._check_portal_fields(vals)
        return super().create(self._with_protected_defaults(vals_list, self._portal_fields))

    def write(self, vals):
        self._check_portal_fields(vals)
        return super().write(vals)

    def _check_portal_fields(self, vals):
        if not self.env.su and self._portal_fields & vals.keys():
            raise AccessError(_("The portal of a member is opened and closed with its buttons."))

    # Buttons of the secretary ------------------------------------------------

    def action_portal_open(self):
        """Give these members access to the portal of this body."""
        self.check_access("write")
        pending = self.filtered(lambda m: m.portal_state == "off")
        problems = []
        unsent = []
        opened = 0
        for membership in pending:
            problem = membership._get_portal_problem()
            if problem:
                problems.append((membership, problem))
                continue
            opened += 1
            if not membership._portal_open():
                unsent.append(membership)
        if len(self) == 1 and problems:
            raise UserError(problems[0][1])
        if len(self) == 1 and not unsent:
            return True
        return self._portal_summary(opened, problems, unsent)

    def _portal_summary(self, opened, problems, unsent):
        lines = [f"{membership.member_name}: {problem}" for membership, problem in problems]
        lines += [
            _("%s: the invitation could not be sent. Check the mail server and send it again.", membership.member_name)
            for membership in unsent
        ]
        # sudo: the summary is made here and nobody writes it.
        summary = self.env["fraternity.portal.summary"].sudo().create(
            {"user_id": self.env.uid, "opened": opened, "problems": "\n".join(lines) or False}
        )
        return {
            "type": "ir.actions.act_window",
            "name": _("Portal"),
            "res_model": summary._name,
            "res_id": summary.id,
            "view_mode": "form",
            "target": "new",
        }

    def action_portal_invite(self):
        """Send the invitation again."""
        self.check_access("write")
        for membership in self:
            if membership.portal_state == "off":
                raise UserError(_("Open the portal of the member first."))
            if not membership._portal_invite():
                raise UserError(_("The invitation could not be sent. Check the mail server and send it again."))
        return True

    def action_portal_close(self):
        self.check_access("write")
        self._portal_close()
        self.sudo().write({"portal_token": False})
        return True

    def action_portal_new_card(self):
        """New code for the card: the previous one stops working."""
        self.check_access("write")
        if self.filtered(lambda m: m.portal_state == "off"):
            raise UserError(_("Open the portal of the member first."))
        self._portal_renew_token()
        return True

    def action_portal_revoke_card(self):
        self.check_access("write")
        self.sudo().write({"portal_token": False})
        return True

    # Conditions --------------------------------------------------------------

    def _get_portal_restriction(self):
        """Why the situation of the member does not allow the portal here.

        It never says what another body recorded.
        """
        self.ensure_one()
        membership = self.sudo()
        if membership.state == "pending":
            return _("The membership is not in force yet.")
        if membership.state == "ended":
            return _("The member has left the body.")
        deceased = "deceased" in membership.member_id.standing_ids.mapped("state")
        if deceased or not membership.keeps_portal or not membership.standing_id._fold()["keeps_portal"]:
            return _("The standing of the member does not allow it.")
        return membership.body_id._get_portal_condition_unmet(membership)

    def _get_portal_problem(self):
        """Why the portal cannot be opened, in words for the secretary."""
        self.ensure_one()
        restriction = self._get_portal_restriction()
        if restriction:
            return restriction
        partner = self.sudo().member_id.partner_id
        if not partner.email:
            return _("There is no email address on file.")
        if not partner._get_fraternity_portal_user(only_active=True):
            email = email_normalize(partner.email)
            # The same words in both cases: they must not say who has a user.
            if not email or partner._is_fraternity_login_taken(email):
                return _("This email address cannot be used to sign in: ask the member for a personal one.")
        return False

    # Opening and closing -----------------------------------------------------

    def _portal_open(self):
        """Add the company of the body to the user of the member.

        :return: whether the invitation left
        """
        self.ensure_one()
        membership = self.sudo()
        partner = membership.member_id.partner_id.with_context(**SILENT)
        company = membership.company_id
        user = partner._get_fraternity_portal_user()
        if not user:
            email = email_normalize(partner.email)
            user = partner.env["res.users"]._create_user_from_template(
                {
                    "login": email,
                    "partner_id": partner.id,
                    "email": email,
                    "company_id": company.id,
                    "company_ids": [(6, 0, company.ids)],
                    "fraternity_needs_password": True,
                }
            )
        elif not user.active:
            user._fraternity_reopen(company)
        elif company not in user.company_ids:
            user.write({"company_ids": [(4, company.id)]})
        membership.portal_state = "invited"
        if not membership.portal_token:
            membership._portal_renew_token()
        return membership._portal_invite()

    def _portal_close(self):
        """Take away the company of the body, and nothing else.

        The user is archived when no company is left.
        """
        for membership in self.sudo().filtered(lambda m: m.portal_state != "off"):
            company = membership.company_id
            partner = membership.member_id.partner_id.with_context(**SILENT)
            membership.write({"portal_state": "off", "portal_proposed_email": False})
            siblings = membership.member_id.with_context(active_test=False).membership_ids.filtered(
                lambda m, company=company: m.company_id == company and m.portal_state != "off"
            )
            if siblings:
                continue
            user = partner._get_fraternity_portal_user(only_active=True)
            remaining = user.company_ids - company
            if remaining:
                values = {"company_ids": [(3, company.id)]}
                if user.company_id == company:
                    values["company_id"] = remaining[0].id
                user.write(values)
            elif user:
                user._fraternity_archive()

    def _portal_seen(self):
        """The member has entered since the body opened the portal."""
        self.sudo().filtered(lambda m: m.portal_state == "invited").write({"portal_state": "active"})

    def _portal_invite(self):
        """The secretary cannot tell a first invitation from a later one."""
        self.ensure_one()
        partner = self.sudo().member_id.partner_id
        return partner._get_fraternity_portal_user(only_active=True)._fraternity_send_invitation()

    def _after_refresh(self):
        """Whoever leaves loses this body the same day and keeps the others."""
        result = super()._after_refresh()
        # Every membership of the member: a death closes them all.
        memberships = (
            self.sudo()
            .with_context(active_test=False)
            .search(
                [
                    ("member_id", "in", self.sudo().member_id.ids),
                    "|",
                    ("portal_state", "!=", "off"),
                    ("portal_token", "!=", False),
                ]
            )
        )
        memberships.filtered(lambda m: m.state == "ended").write({"portal_token": False})
        memberships.filtered(lambda m: m.portal_state != "off" and m._get_portal_restriction())._portal_close()
        return result

    # Card --------------------------------------------------------------------

    def _portal_renew_token(self):
        for membership in self.sudo():
            membership.portal_token = secrets.token_urlsafe(32)

    def _get_portal_card_qr(self):
        """QR of the card as a data URI: the code goes through no other URL.

        It is an SVG because the PNG of reportlab, which /report/barcode uses,
        needs a library that not every installation has.
        """
        self.ensure_one()
        token = self.sudo().portal_token
        if not token:
            return False
        code = QRCode(None, QRErrorCorrectLevel.M)
        code.addData(f"{self.get_base_url()}/fraternity/check/{token}")
        code.make()
        count, margin = code.getModuleCount(), 4
        side = count + 2 * margin
        dark = "".join(
            f"M{column + margin} {row + margin}h1v1h-1z"
            for row in range(count)
            for column in range(count)
            if code.isDark(row, column)
        )
        image = (
            f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {side} {side}" shape-rendering="crispEdges">'
            f'<path fill="#fff" d="M0 0h{side}v{side}H0z"/><path d="{dark}"/></svg>'
        )
        return f"data:image/svg+xml;base64,{base64.b64encode(image.encode()).decode()}"

    @api.model
    def _find_by_card(self, token, user):
        """Membership of a card, only for an officer of its jurisdiction.

        Whatever fails, the answer is the same empty record.
        """
        nothing = self.sudo().browse()
        if not (user.has_group("fraternity.group_officer") or user.has_group("fraternity.group_supervisor")):
            return nothing
        membership = self.sudo().search(
            [("portal_token", "=", token), ("state", "not in", ("pending", "ended")), ("blocked", "=", False)], limit=1
        )
        if not token or not membership:
            return nothing
        root = membership.body_id._get_root()
        same_jurisdiction = self.env["fraternity.body"].sudo().search_count(
            [("id", "child_of", root.id), ("company_id", "in", user.company_ids.ids)], limit=1
        )
        return membership if same_jurisdiction else nothing

    # Email -------------------------------------------------------------------

    def _portal_propose_email(self, email):
        """Change the email, or propose it if the member signs in with it."""
        self.ensure_one()
        self.check_access("write")
        self.member_id.check_access("write")
        user = self.sudo().member_id.partner_id._get_fraternity_portal_user(only_active=True)
        if not user:
            self.member_id.email = email
            return
        self.sudo().portal_proposed_email = email
        user.partner_id._fraternity_send_account_mail(
            user.partner_id.email,
            "notice",
            f"{user.get_base_url()}/my",
        )
