from odoo import fields, models


class FraternityMeetingType(models.Model):
    _name = "fraternity.meeting.type"
    _description = "Meeting Type"
    _order = "order_id, sequence, name"

    name = fields.Char(required=True, translate=True)
    code = fields.Char(required=True)
    sequence = fields.Integer(default=10)
    active = fields.Boolean(default=True)
    order_id = fields.Many2one("fraternity.order", required=True, ondelete="cascade", index=True)
    needs_quorum = fields.Boolean(default=True)
    counts_attendance = fields.Boolean(default=True, help="Attendance counts towards the requirements of a degree.")
    notice_days = fields.Integer(help="Days of notice for the summons.")

    _code_uniq = models.Constraint("UNIQUE(order_id, code)", "The code of a meeting type must be unique in its order.")
