from odoo import fields, models


class FraternityBodyType(models.Model):
    _name = "fraternity.body.type"
    _description = "Body Type"
    _inherit = "fraternity.reserved.name.mixin"
    _order = "order_id, sequence, name"

    name = fields.Char(required=True, translate=True)
    code = fields.Char(required=True)
    sequence = fields.Integer(default=10)
    active = fields.Boolean(default=True)
    order_id = fields.Many2one("fraternity.order", required=True, ondelete="cascade", index=True)
    level = fields.Selection(
        [("superior", "Superior body"), ("intermediate", "Intermediate body"), ("local", "Local body")],
        required=True,
        default="local",
    )
    parent_type_ids = fields.Many2many(
        "fraternity.body.type", "fraternity_body_type_parent_rel", "type_id", "parent_type_id", string="Allowed Parents"
    )
    min_members = fields.Integer(string="Minimum Members")
    quorum = fields.Integer(help="Members that must attend for a meeting to be valid.")
    number_policy = fields.Selection(
        [("jurisdiction", "By jurisdiction"), ("body", "By body")],
        string="Member Numbering",
        required=True,
        default="jurisdiction",
    )

    _code_uniq = models.Constraint("UNIQUE(order_id, code)", "The code of a body type must be unique in its order.")
