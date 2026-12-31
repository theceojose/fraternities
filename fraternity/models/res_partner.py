from odoo import _, api, fields, models
from odoo.exceptions import UserError, ValidationError
from odoo.fields import Domain


class ResPartner(models.Model):
    """Contacts say nothing about membership and are hidden by default.

    Odoo shows every internal user the contacts without a company. Here a
    contact is only visible for the companies listed in
    ``fraternity_company_ids``, and an empty list means nobody.
    """

    _inherit = "res.partner"

    fraternity_member_ids = fields.One2many("fraternity.member", "partner_id", string="Member", groups="base.group_system")
    # The next three would name the other bodies of a member.
    fraternity_ref_company_ids = fields.One2many(
        "res.company", "partner_id", string="Company of This Contact", groups="base.group_system"
    )
    fraternity_owner_company_id = fields.Many2one(
        "res.company",
        string="Created For",
        default=lambda self: self.env.company,
        copy=False,
        index=True,
        ondelete="set null",
        groups="base.group_system",
    )
    fraternity_company_ids = fields.Many2many(
        "res.company",
        "fraternity_partner_company_rel",
        "partner_id",
        "company_id",
        string="Companies That See It",
        compute="_compute_fraternity_company_ids",
        store=True,
        recursive=True,
        compute_sudo=True,
        copy=False,
        groups="base.group_system",
    )

    # On the contact of a member nobody writes what the other bodies would
    # read, nor hides it from them.
    _fraternity_shared_fields = {"active", "comment", "company_id", "user_id", "category_id", "ref"}

    @api.depends(
        "company_id",
        "parent_id.fraternity_company_ids",
        "fraternity_ref_company_ids",
        "user_ids.company_id",
        "user_ids.share",
        "fraternity_member_ids.membership_ids.company_id",
        "fraternity_member_ids.membership_ids.blocked",
        "fraternity_member_ids.blocked",
        "fraternity_owner_company_id",
    )
    def _compute_fraternity_company_ids(self):
        for partner in self:
            members = partner.with_context(active_test=False).fraternity_member_ids
            if members:
                # Also the bodies he has left: their invoices still need the contact.
                memberships = members.filtered(lambda m: not m.blocked).membership_ids
                partner.fraternity_company_ids = memberships.filtered(lambda m: not m.blocked).company_id
                continue
            companies = partner.company_id | partner.fraternity_ref_company_ids
            if partner.parent_id:
                companies |= partner.parent_id.fraternity_company_ids
            companies |= partner.user_ids.filtered(lambda user: not user.share).company_id
            partner.fraternity_company_ids = companies or partner.fraternity_owner_company_id

    @api.constrains("parent_id", "is_company")
    def _check_fraternity_member_partner(self):
        """The portal shows everything that hangs from the main contact.

        A member below the contact of the lodge would read the invoices of all
        the others.
        """
        for partner in self.sudo().with_context(active_test=False):
            if not partner.fraternity_member_ids:
                continue
            if partner.parent_id:
                raise ValidationError(_("The contact of a member cannot depend on another contact."))
            if partner.is_company:
                raise ValidationError(_("A member is a person, not a company."))

    def write(self, vals):
        if not self.env.su:
            if "email" in vals:
                self._check_fraternity_email_change(vals["email"])
            if self._fraternity_shared_fields & vals.keys() and self._fraternity_is_member():
                raise UserError(_("The contact is shared with the other bodies of the member: write it in the membership."))
        return super().write(vals)

    def _fraternity_is_member(self):
        """The contacts of ``self`` that belong to a member."""
        return self.sudo().with_context(active_test=False).filtered("fraternity_member_ids").with_env(self.env)

    @api.depends("vat", "company_id", "company_registry", "country_id")
    def _compute_same_vat_partner_id(self):
        """Odoo looks in every body: typing an identity number told who is a member."""
        super()._compute_same_vat_partner_id()
        if self.env.su:
            return
        for partner in self:
            partner.same_vat_partner_id = partner.same_vat_partner_id._fraternity_readable()
            partner.same_company_registry_partner_id = partner.same_company_registry_partner_id._fraternity_readable()

    @api.depends("fraternity_member_ids")
    def _compute_im_status(self):
        """Whether the contact has a user, and when he was here last: a body
        read there that the member uses the portal of another one. Not even
        computed for him: his users would stay in the cache, for the next field
        that is read."""
        members = self._fraternity_is_member()
        super(ResPartner, self - members)._compute_im_status()
        members.im_status = "im_partner"
        members.offline_since = False

    @api.depends("fraternity_member_ids")
    def _compute_is_public(self):
        members = self._fraternity_is_member()
        super(ResPartner, self - members)._compute_is_public()
        members.is_public = False

    def _compute_has_message(self):
        super()._compute_has_message()
        self._fraternity_is_member().has_message = False

    def _search_has_message(self, operator, value):
        domain = super()._search_has_message(operator, value)
        if domain is NotImplemented:
            return domain
        # sudo: only to leave them out.
        members = self.env["fraternity.member"].sudo().with_context(active_test=False)._search([])
        return Domain(domain) & Domain("id", "not in", members.subselect("partner_id"))

    def _mail_get_operation_for_mail_message_operation(self, message_operation):
        """The history of a member's contact says which bodies he belongs to."""
        return super(ResPartner, self - self._fraternity_is_member())._mail_get_operation_for_mail_message_operation(
            message_operation
        )

    def _check_fraternity_email_change(self, email):
        """The password is recovered with the email, so its owner changes it."""
        for partner in self.sudo():
            changed = (partner.email or "").strip().lower() != (email or "").strip().lower()
            if changed and partner.fraternity_member_ids and partner.user_ids and partner != self.env.user.partner_id:
                raise UserError(_("The member already uses the portal: only the member can change this email."))

    def message_post(self, **kwargs):
        """What one body writes here would be read by the others."""
        if not self.env.su and self._fraternity_is_member():
            raise UserError(_("Write the note in the membership: the contact is shared with the other bodies of the member."))
        return super().message_post(**kwargs)

    def _fraternity_forget(self):
        """Remove the personal data of a contact whose member was destroyed."""
        self.ensure_one()
        partner = self.with_context(active_test=False)
        users = partner.user_ids.filtered("share")
        try:
            with self.env.cr.savepoint():
                users.unlink()
        except Exception:  # noqa: BLE001 - a user that another record needs
            for user in users.exists():
                user.write({"login": f"erased-{user.id}", "active": False})
        # Odoo writes the name and the address in each message, apart from the author.
        self.env["mail.message"].search([("author_id", "=", self.id)]).write({"email_from": False})
        self.env["mail.mail"].search(
            Domain("recipient_ids", "in", self.ids) | (Domain("email_to", "ilike", self.email) if self.email else Domain.FALSE)
        ).unlink()
        try:
            with self.env.cr.savepoint():
                self.with_context(active_test=False).child_ids.unlink()
                self.unlink()
        except Exception:  # noqa: BLE001 - an accounting entry may keep it
            self.with_context(tracking_disable=True).write(
                {
                    "name": _("Erased"),
                    "email": False,
                    "phone": False,
                    "street": False,
                    "street2": False,
                    "zip": False,
                    "city": False,
                    "state_id": False,
                    "country_id": False,
                    "vat": False,
                    "ref": False,
                    "function": False,
                    "website": False,
                    "comment": False,
                    "image_1920": False,
                    "active": False,
                }
            )
            self.message_ids.unlink()
