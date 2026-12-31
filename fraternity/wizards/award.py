from odoo import _, api, fields, models
from odoo.exceptions import UserError


class FraternityAwardWizard(models.TransientModel):
    """One ceremony may confer several degrees on several members."""

    _name = "fraternity.award.wizard"
    _description = "Propose Degrees"

    membership_ids = fields.Many2many(
        "fraternity.membership", string="Members", required=True, domain="[('state', '=', 'active')]"
    )
    order_id = fields.Many2one("fraternity.order", compute="_compute_order_id")
    degree_ids = fields.Many2many("fraternity.degree", string="Degrees", required=True, domain="[('order_id', '=', order_id)]")
    date = fields.Date(required=True, default=fields.Date.context_today)

    @api.depends("membership_ids")
    def _compute_order_id(self):
        for wizard in self:
            wizard.order_id = wizard.membership_ids.order_id[:1]

    def action_propose(self):
        self.ensure_one()
        if len(self.membership_ids.order_id) > 1:
            raise UserError(_("Choose members of one order only."))
        awards = self.env["fraternity.degree.award"].create(
            [
                {"membership_id": membership.id, "degree_id": degree.id, "date": self.date}
                for membership in self.membership_ids
                for degree in self.degree_ids.sorted("sequence")
            ]
        )
        return {
            "type": "ir.actions.act_window",
            "name": _("Degrees"),
            "res_model": "fraternity.degree.award",
            "view_mode": "list,form",
            "domain": [("id", "in", awards.ids)],
        }
