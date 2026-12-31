from odoo import models


class FraternityMember(models.Model):
    _inherit = "fraternity.member"

    def _purge(self):
        """The returns stay, because they were accepted, without the person."""
        members = self.sudo().with_context(active_test=False)
        uuids, numbers = members.mapped("uuid"), [number for number in members.standing_ids.mapped("number") if number]
        lines = self.env["fraternity.return.line"].sudo().search([("member_uuid", "in", uuids)])
        lines.write({"data": False, "error": False})
        # The requests about his movements go with them; these came from outside.
        orders = members.standing_ids.order_id
        self.env["fraternity.request"].sudo().search(
            [
                ("order_id", "in", orders.ids),
                "|", "|", ("subject_uuid", "in", uuids), ("subject_number", "in", numbers), ("number_given", "in", numbers),
            ]
        ).unlink()
        return super()._purge()
