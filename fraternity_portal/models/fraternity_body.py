from odoo import _, fields, models


class FraternityBody(models.Model):
    _inherit = "fraternity.body"

    portal_min_degree_id = fields.Many2one(
        "fraternity.degree",
        string="Minimum Degree for the Portal",
        ondelete="restrict",
        domain="[('order_id', '=', order_id)]",
        help="Empty: each body decides.",
    )
    portal_member_states = fields.Selection(
        [("active", "Only active members"), ("leave", "Active members and those on leave")],
        string="Who May Use the Portal",
        help="Empty: each body decides.",
    )

    def _get_portal_condition_unmet(self, membership):
        """First condition of the bodies above that a membership does not meet.

        :return: text for the secretary, or False
        """
        self.ensure_one()
        body = self.sudo()
        while body:
            degree = body.portal_min_degree_id
            if degree and degree not in membership.sudo().member_id._get_degrees(body.order_id):
                return _("The superior body asks for the degree “%s”.", degree.name)
            allowed = {"active": ("active",), "leave": ("active", "leave")}.get(body.portal_member_states)
            if allowed and membership.state not in allowed:
                return _("The superior body does not allow it while the membership is not active.")
            body = body.parent_id
        return False
