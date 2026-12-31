from odoo import fields, models


class FraternityPortalSummary(models.TransientModel):
    """What happened when the portal of several members was opened."""

    _name = "fraternity.portal.summary"
    _description = "Portal Summary"

    user_id = fields.Many2one("res.users", readonly=True)
    opened = fields.Integer(string="Opened", readonly=True)
    problems = fields.Text(string="Not Opened, or Not Told", readonly=True)
