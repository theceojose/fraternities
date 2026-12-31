from odoo import fields, models


class FraternityBody(models.Model):
    _inherit = "fraternity.body"

    peer_ids = fields.One2many(
        "fraternity.peer", "body_id", string="Connections", groups="fraternity.group_secretary,fraternity.group_presiding,fraternity.group_supervisor"
    )

    def _must_report_movements(self):
        """With its own Odoo, the superior body only knows what it is told."""
        self.ensure_one()
        return bool(self.env["fraternity.peer"]._for_body(self, "superior")) or super()._must_report_movements()
