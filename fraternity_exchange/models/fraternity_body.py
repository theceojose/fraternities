from odoo import fields, models


class FraternityBody(models.Model):
    _inherit = "fraternity.body"

    peer_ids = fields.One2many(
        "fraternity.peer", "body_id", string="Connections", groups="fraternity.group_secretary,fraternity.group_presiding,fraternity.group_supervisor"
    )

    def _works_here(self):
        """Whether its officers work in this system, and not in another one."""
        self.ensure_one()
        body = self.sudo()
        return bool(
            body.access_ids.filtered(lambda access: access.state in ("active", "paused"))
            or ("answers_requests" in body._fields and body.answers_requests)
        )

    def _must_report_movements(self):
        """With its own Odoo, the superior body only knows what it is told."""
        self.ensure_one()
        return bool(self.env["fraternity.peer"]._for_body(self, "superior")) or super()._must_report_movements()
