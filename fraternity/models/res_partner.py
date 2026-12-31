from odoo import _, api, fields, models
from odoo.exceptions import UserError, ValidationError


class ResPartner(models.Model):
    """Contacts say nothing about membership and are hidden by default.

    Odoo shows every internal user the contacts without a company. Here a
    contact is only visible for the companies listed in
    ``fraternity_company_ids``, and an empty list means nobody.
    """

    _inherit = "res.partner"

    fraternity_member_ids = fields.One2many("fraternity.member", "partner_id", string="Member", groups="base.group_system")
    fraternity_ref_company_ids = fields.One2many("res.company", "partner_id", string="Company of This Contact")
    fraternity_owner_company_id = fields.Many2one(
        "res.company", string="Created For", default=lambda self: self.env.company, copy=False, index=True, ondelete="set null"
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
    )

    @api.depends(
        "company_id",
        "parent_id.fraternity_company_ids",
        "fraternity_ref_company_ids",
        "user_ids.company_id",
        "user_ids.share",
        "fraternity_member_ids.company_ids",
        "fraternity_member_ids.blocked",
        "fraternity_owner_company_id",
    )
    def _compute_fraternity_company_ids(self):
        for partner in self:
            members = partner.with_context(active_test=False).fraternity_member_ids
            if members:
                partner.fraternity_company_ids = members.filtered(lambda m: not m.blocked).company_ids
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
        if "email" in vals and not self.env.su:
            self._check_fraternity_email_change(vals["email"])
        return super().write(vals)

    def _check_fraternity_email_change(self, email):
        """The password is recovered with the email, so its owner changes it."""
        for partner in self.sudo():
            changed = (partner.email or "").strip().lower() != (email or "").strip().lower()
            if changed and partner.fraternity_member_ids and partner.user_ids and partner != self.env.user.partner_id:
                raise UserError(_("The member already uses the portal: only the member can change this email."))

    def message_post(self, **kwargs):
        """What one body writes here would be read by the others."""
        if not self.env.su and kwargs.get("message_type") == "comment" and self.sudo().fraternity_member_ids:
            raise UserError(_("Write the note in the membership: the contact is shared with the other bodies of the member."))
        return super().message_post(**kwargs)

    def _fraternity_forget(self):
        """Remove the personal data of a contact whose member was destroyed."""
        self.ensure_one()
        self.user_ids.filtered("share").unlink()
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
                    "vat": False,
                    "comment": False,
                    "image_1920": False,
                    "active": False,
                }
            )
            self.message_ids.unlink()
