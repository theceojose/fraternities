from odoo import api, fields, models


class FraternityMovementType(models.Model):
    """What a movement does. The state of a membership is never typed in."""

    _name = "fraternity.movement.type"
    _description = "Movement Type"
    _order = "sequence, name"

    name = fields.Char(required=True, translate=True)
    code = fields.Char(required=True)
    sequence = fields.Integer(default=10)
    active = fields.Boolean(default=True)
    order_id = fields.Many2one(
        "fraternity.order", ondelete="cascade", index=True, help="Empty: the type is available to every order."
    )
    kind = fields.Selection(
        [
            ("admission", "Admission"),
            ("affiliation", "Affiliation"),
            ("transfer_in", "Arrival by transfer"),
            ("transfer_out", "Departure by transfer"),
            ("resignation", "Resignation"),
            ("leave", "Temporary leave"),
            ("return", "Return to activity"),
            ("suspension", "Suspension"),
            ("exclusion", "Removal for non-payment or absence"),
            ("expulsion", "Expulsion from the order"),
            ("reinstatement", "Reinstatement"),
            ("death", "Death"),
            ("initial", "Initial load"),
            ("cancellation", "Cancellation of another movement"),
            ("other", "Other"),
        ],
        required=True,
        default="other",
    )
    membership_state = fields.Selection(
        [("active", "Active"), ("leave", "On leave"), ("suspended", "Suspended"), ("ended", "Ended")],
        string="State in the Body",
        help="State of the membership after the movement. Empty: it does not change.",
    )
    standing_state = fields.Selection(
        [
            ("active", "Active"),
            ("leave", "On leave"),
            ("suspended", "Suspended"),
            ("dormant", "Dormant"),
            ("expelled", "Expelled"),
            ("deceased", "Deceased"),
        ],
        string="Standing in the Order",
        help="If set, the movement is valid in the whole order and in every body of the member.",
    )
    bears_dues = fields.Boolean(default=True, help="The member is charged dues after this movement.")
    keeps_portal = fields.Boolean(default=True, help="The member keeps the portal after this movement.")
    max_months = fields.Integer(string="Maximum Duration (months)")
    max_renewals = fields.Integer(string="Renewals Allowed")
    authorization = fields.Selection(
        [
            ("none", "Only reported"),
            ("registration", "Needs a member number first"),
            ("authorization", "Needs an authorization"),
        ],
        required=True,
        default="none",
    )
    authority = fields.Char(translate=True, help="Who grants the authorization, for example the Grand Master.")
    from_outside = fields.Boolean(
        string="From Another Jurisdiction",
        help="For somebody who arrives from an order or a jurisdiction that is not in this register.",
    )
    blocked_by_debt = fields.Boolean(help="It cannot be recorded while the member owes dues to the body.")
    reason_required = fields.Boolean()

    _code_uniq = models.Constraint(
        "UNIQUE NULLS NOT DISTINCT (order_id, code)", "The code of a movement type must be unique in its order."
    )

    @api.model
    def _available_for(self, order):
        """Types that the order uses: a general one gives way to its own ones.

        Otherwise the general type would be a way round the conditions that
        the order puts, for example a number before the admission.
        """
        types = self.with_context(active_test=False).search([("order_id", "in", [False, order.id])])
        own_kinds = set(types.filtered("order_id").mapped("kind"))
        return types.filtered(lambda t: t.active and (t.order_id or t.kind not in own_kinds)).with_env(self.env)

    def _find(self, kind, order):
        """Type of this kind for somebody of the register, the order's own first."""
        types = self.sudo()._available_for(order)
        return types.filtered(lambda t: t.kind == kind and not t.from_outside)[:1].with_env(self.env)
