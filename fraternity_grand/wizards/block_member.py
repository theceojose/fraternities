from dateutil.relativedelta import relativedelta

from odoo import _, api, fields, models
from odoo.exceptions import AccessError, UserError


class FraternityGrandBlockWizard(models.TransientModel):
    """Block the data of somebody who has been in several bodies.

    The secretary of one of them may not decide for the others, so the
    superior body does it. It finds the person by number and surname.
    """

    _name = "fraternity.grand.block.wizard"
    _description = "Block the Data of a Former Member"

    body_id = fields.Many2one(
        "fraternity.body", string="Superior Body", required=True, default=lambda self: self.env["fraternity.charter"]._default_grantor()
    )
    number = fields.Char(string="Member Number", required=True)
    surname = fields.Char(required=True)
    reason = fields.Text(required=True)
    purge_date = fields.Date(string="Destroy On", compute="_compute_purge_date", store=True, precompute=True, readonly=False, required=True)

    @api.depends("body_id")
    def _compute_purge_date(self):
        for wizard in self:
            wizard.purge_date = fields.Date.context_today(self) + relativedelta(months=wizard.body_id.retention_months or 60)

    def action_block(self):
        self.ensure_one()
        body = self.body_id
        if not (self.env.su or self.env.user.has_group("fraternity_grand.group_grand_secretary")):
            raise AccessError(_("Only the Grand Secretary blocks the data of somebody who has been in several bodies."))
        if body.sudo().company_id not in self.env.companies or body.level != "superior":
            raise AccessError(_("Only the superior body can do this."))
        if self.purge_date < fields.Date.context_today(self) + relativedelta(months=body.retention_months):
            raise UserError(_("The jurisdiction keeps the data for %s months at least.", body.retention_months))
        finder = self.env["fraternity.affiliate.wizard"].sudo().new({"body_id": body.id, "number": self.number, "surname": self.surname})
        member = finder._find_member()
        if not member:
            raise UserError(_("No member matches that number and surname."))
        # sudo: the superior body does not write in the lodges except here.
        member.sudo()._block(self.purge_date)
        body.sudo().message_post(
            body=_(
                "The data of the member number %(number)s has been blocked until %(date)s. Reason: %(reason)s",
                number=self.number.strip(),
                date=fields.Date.to_string(self.purge_date),
                reason=self.reason,
            ),
            author_id=self.env.user.partner_id.id,
        )
        return {"type": "ir.actions.act_window_close"}
