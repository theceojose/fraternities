from odoo import fields, models


class FraternityOrder(models.Model):
    _name = "fraternity.order"
    _description = "Fraternal Order"
    _inherit = "fraternity.reserved.name.mixin"
    _order = "sequence, name"

    name = fields.Char(required=True, translate=True)
    code = fields.Char(required=True, help="Short technical name, for example 'craft'.")
    sequence = fields.Integer(default=10)
    active = fields.Boolean(default=True)
    member_term = fields.Char(translate=True, default="Member", help="How the order calls a member.")
    body_term = fields.Char(translate=True, default="Body", help="How the order calls a local body.")
    body_type_ids = fields.One2many("fraternity.body.type", "order_id", string="Body Types")
    track_ids = fields.One2many("fraternity.track", "order_id", string="Degree Tracks")
    office_ids = fields.One2many("fraternity.office", "order_id", string="Offices")
    movement_type_ids = fields.One2many("fraternity.movement.type", "order_id", string="Movement Types")
    meeting_type_ids = fields.One2many("fraternity.meeting.type", "order_id", string="Meeting Types")
    membership_properties_definition = fields.PropertiesDefinition("Membership Properties")

    _code_uniq = models.Constraint("UNIQUE(code)", "The code of an order must be unique.")
