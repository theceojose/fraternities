from odoo import _, api, fields, models

AUTHORITIES = ("grand_master", "grand_secretary")


class FraternityAuthorityMixin(models.AbstractModel):
    """Who answers, from the name that the rules give to the authority."""

    _name = "fraternity.authority.mixin"
    _description = "Fraternity: authority that answers"

    @api.model
    def _selection_authority_role(self):
        roles = self.env["fraternity.access"]._get_roles()
        return [(role, roles[role][0]) for role in AUTHORITIES]

    @api.model
    def _find_authority_role(self, name, order):
        """Role of the office with that name. Any other name: the secretary."""
        if not name:
            return "grand_secretary"
        offices = self.env["fraternity.office"].sudo().search([("access_role", "in", AUTHORITIES)])
        offices = offices.filtered(lambda office: not order or office.order_id == order)
        found = offices.filtered(lambda office: office.name.strip().casefold() == name.strip().casefold())
        return found[:1].access_role or "grand_secretary"


class FraternityMovementType(models.Model):
    _name = "fraternity.movement.type"
    _inherit = ["fraternity.movement.type", "fraternity.authority.mixin"]

    authority_role = fields.Selection(
        selection="_selection_authority_role",
        string="Answered By",
        compute="_compute_authority_role",
        store=True,
        readonly=False,
        help="Access that answers it when the superior body is in this system.",
    )
    accepts_unrecognized = fields.Boolean(
        string="From Any Jurisdiction", help="Also for somebody whose jurisdiction of origin is not recognized, as a regularization."
    )

    @api.depends("authority", "order_id")
    def _compute_authority_role(self):
        for record in self:
            record.authority_role = self._find_authority_role(record.authority, record.order_id)

    @api.model_create_multi
    def create(self, vals_list):
        types = super().create(vals_list)
        types._set_regularization()
        return types

    def _set_regularization(self):
        """Whoever is regularized comes, by definition, from a jurisdiction that is not recognized."""
        self.filtered(lambda t: t.code == "regularization").accepts_unrecognized = True


class FraternityDegreeRule(models.Model):
    _name = "fraternity.degree.rule"
    _inherit = ["fraternity.degree.rule", "fraternity.authority.mixin"]

    dispensation_role = fields.Selection(
        selection="_selection_authority_role",
        string="Dispensation Answered By",
        compute="_compute_dispensation_role",
        store=True,
        readonly=False,
    )

    @api.depends("dispensation_authority", "degree_id.order_id")
    def _compute_dispensation_role(self):
        for rule in self:
            rule.dispensation_role = self._find_authority_role(rule.dispensation_authority, rule.degree_id.order_id)
