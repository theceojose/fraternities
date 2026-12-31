from odoo import fields, models


class FraternityOffice(models.Model):
    _name = "fraternity.office"
    _description = "Office"
    _inherit = "fraternity.reserved.name.mixin"
    _order = "order_id, sequence, name"

    name = fields.Char(required=True, translate=True)
    code = fields.Char(required=True)
    sequence = fields.Integer(default=10)
    active = fields.Boolean(default=True)
    order_id = fields.Many2one("fraternity.order", required=True, ondelete="cascade", index=True)
    body_type_ids = fields.Many2many(
        "fraternity.body.type", "fraternity_office_body_type_rel", string="Body Types", help="Empty: any body of the order."
    )
    kind = fields.Selection([("elective", "Elective"), ("appointed", "Appointed")], required=True, default="elective")
    single_holder = fields.Boolean(default=True, help="Installing a member ends the term of the previous one.")
    min_degree_id = fields.Many2one("fraternity.degree", string="Minimum Degree")
    incompatible_office_ids = fields.Many2many(
        "fraternity.office", "fraternity_office_incompatible_rel", "office_id", "other_id", string="Incompatible With"
    )
    access_role = fields.Selection(
        selection="_selection_access_role", string="Access in Odoo", help="What the user of this office may do."
    )

    _code_uniq = models.Constraint("UNIQUE(order_id, code)", "The code of an office must be unique in its order.")

    def _selection_access_role(self):
        return [(role, label) for role, (label, _xmlid) in self.env["fraternity.access"]._get_roles().items()]
