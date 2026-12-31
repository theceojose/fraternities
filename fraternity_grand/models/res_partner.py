from odoo import api, models


class ResPartner(models.Model):
    _inherit = "res.partner"

    @api.depends(
        "fraternity_ref_company_ids.fraternity_body_ids.superior_company_ids",
        "fraternity_ref_company_ids.fraternity_body_ids.visible_company_ids",
    )
    def _compute_fraternity_company_ids(self):
        """A lodge and its superior bodies see each other's contact, to invoice.

        Never that of another lodge: neither of them is above the other.
        """
        super()._compute_fraternity_company_ids()
        for partner in self:
            bodies = partner.fraternity_ref_company_ids.fraternity_body_ids
            if bodies:
                partner.fraternity_company_ids |= bodies.superior_company_ids | bodies.visible_company_ids
                continue
            # What hangs from the contact of a company stays inside it.
            top = partner.parent_id
            while top.parent_id:
                top = top.parent_id
            bodies = top.fraternity_ref_company_ids.fraternity_body_ids
            others = (bodies.superior_company_ids | bodies.visible_company_ids) - top.fraternity_ref_company_ids
            if others:
                partner.fraternity_company_ids -= others - partner.company_id - partner.user_ids.company_id

    def _fraternity_is_foreign_company(self):
        """The contacts of the company of another body."""
        return self.sudo().filtered(
            lambda p: p.fraternity_ref_company_ids and not p.fraternity_ref_company_ids & self.env.companies
        ).with_env(self.env)

    def _mail_get_operation_for_mail_message_operation(self, message_operation):
        """What a lodge wrote about its superior body, or the other way round."""
        own = self if self.env.su else self - self._fraternity_is_foreign_company()
        return super(ResPartner, own)._mail_get_operation_for_mail_message_operation(message_operation)
