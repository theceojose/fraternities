from dateutil.relativedelta import relativedelta

from odoo import _, api, fields, models
from odoo.exceptions import AccessError


class FraternityBlockWizard(models.TransientModel):
    """Block the data of somebody who has left, before destroying it."""

    _name = "fraternity.block.wizard"
    _description = "Block Data"

    member_id = fields.Many2one("fraternity.member", required=True)
    purge_date = fields.Date(compute="_compute_purge_date", store=True, precompute=True, readonly=False, required=True)

    @api.depends("member_id")
    def _compute_purge_date(self):
        for wizard in self:
            bodies = wizard.member_id.sudo().membership_ids.body_id
            months = max((body._get_root().retention_months for body in bodies), default=60)
            wizard.purge_date = fields.Date.context_today(wizard) + relativedelta(months=months)

    def action_block(self):
        self.ensure_one()
        self._check_can_block()
        self.member_id._block(self.purge_date)
        return {"type": "ir.actions.act_window_close"}

    def _check_can_block(self):
        """The secretary of the only body where the person has been."""
        self.member_id.check_access("write")
        if self.member_id.sudo().company_ids - self.env.companies:
            raise AccessError(_("The person has also belonged to another body: ask the superior body to block the data."))
