from odoo import _, api, fields, models
from odoo.exceptions import ValidationError


class FraternityMeetingPart(models.Model):
    """An item of the agenda, open to all or reserved to a degree.

    A global rule hides it from whoever lacks the degree, and with it the
    title, the number of items and even that it exists.
    """

    _name = "fraternity.meeting.part"
    _description = "Agenda Item"
    _order = "event_id, sequence, id"

    event_id = fields.Many2one("event.event", string="Meeting", required=True, ondelete="cascade", index=True)
    body_id = fields.Many2one(related="event_id.body_id", store=True, index=True)
    company_id = fields.Many2one(related="event_id.company_id", store=True, index=True)
    order_id = fields.Many2one(related="body_id.order_id", string="Order")
    sequence = fields.Integer(default=10)
    name = fields.Char(string="Title", required=True)
    content = fields.Html(string="Details")
    degree_id = fields.Many2one(
        "fraternity.degree",
        string="Reserved To",
        ondelete="restrict",
        index=True,
        domain="[('order_id', '=', order_id)]",
        help="Empty: every member of the body reads it. Otherwise, only those who hold this degree.",
    )
    cited_ids = fields.Many2many(
        "fraternity.membership",
        "fraternity_meeting_part_cited_rel",
        "part_id",
        "membership_id",
        string="To Receive the Degree",
        copy=False,
        domain="[('body_id', '=', body_id), ('can_attend', '=', True)]",
        help="They are summoned without holding the degree, and only read their own citation.",
    )
    citation = fields.Text(copy=False, help="What the members above read in the portal, in place of this item. Do not name the degree.")

    @api.constrains("event_id", "degree_id", "cited_ids")
    def _check_part(self):
        for part in self:
            if not part.body_id:
                raise ValidationError(_("Only the meetings of a body have an agenda."))
            if part.degree_id and part.degree_id.order_id != part.body_id.order_id:
                raise ValidationError(_("The degree belongs to another order."))
            if part.cited_ids.sudo().body_id - part.body_id:
                raise ValidationError(_("Only members of the body can be cited."))
