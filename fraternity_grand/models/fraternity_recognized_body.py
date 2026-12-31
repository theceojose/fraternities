from odoo import api, fields, models


class FraternityRecognizedBody(models.Model):
    """Jurisdictions of other countries or orders whose members are accepted."""

    _name = "fraternity.recognized.body"
    _description = "Recognized Jurisdiction"
    _order = "country_id, name"
    _rec_names_search = ["name", "country_id"]

    name = fields.Char(required=True)
    active = fields.Boolean(default=True)
    country_id = fields.Many2one("res.country")
    body_id = fields.Many2one(
        "fraternity.body",
        string="Recognized By",
        required=True,
        ondelete="cascade",
        index=True,
        default=lambda self: self.env["fraternity.charter"]._default_grantor(),
    )
    company_id = fields.Many2one(related="body_id.company_id", store=True, index=True)
    state = fields.Selection(
        [("pending", "To verify"), ("recognized", "Recognized"), ("suspended", "Suspended"), ("withdrawn", "Withdrawn")],
        required=True,
        default="pending",
    )
    date_verified = fields.Date(string="Verified On")
    contact = fields.Text(string="Whom to Ask", groups="fraternity_grand.group_grand_secretary,fraternity_grand.group_grand_master")
    note = fields.Text(groups="fraternity_grand.group_grand_secretary,fraternity_grand.group_grand_master")

    _name_uniq = models.Constraint("UNIQUE(body_id, name)", "This jurisdiction is already in the list.")

    @api.depends("country_id")
    def _compute_display_name(self):
        for record in self:
            record.display_name = f"{record.name} ({record.country_id.name})" if record.country_id else record.name

    @api.onchange("state")
    def _onchange_state(self):
        if self.state == "recognized" and not self.date_verified:
            self.date_verified = fields.Date.context_today(self)
