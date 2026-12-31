from odoo import api, models
from odoo.fields import Domain


class Base(models.AbstractModel):
    """A filter must not say what a record rule hides.

    Odoo compares the numbers of the lines of a one2many or many2many field
    without looking at their rules. So ``[("membership_ids", "in", [7])]``
    would tell a lodge that its member also belongs to another one, and
    ``[("part_ids", "!=", False)]`` that a meeting has something reserved.
    """

    _inherit = "base"

    @api.model
    def _fraternity_is_line_field(self, name):
        field = self._fields.get(name.split(".")[0])
        return bool(field and field.type in ("one2many", "many2many") and field.comodel_name.startswith("fraternity."))

    @api.model
    def _search(self, domain, *args, **kwargs):
        if not self.env.su and not kwargs.get("bypass_access"):
            domain = Domain(domain)
            if any(self._fraternity_is_line_field(condition.field_expr) for condition in domain.iter_conditions()):
                domain = domain.optimize(self).map_conditions(self._fraternity_apply_rules_to_lines)
        return super()._search(domain, *args, **kwargs)

    def _fraternity_apply_rules_to_lines(self, condition):
        """Turn a comparison of numbers into a search, which has the rules."""
        if condition.operator not in ("in", "not in") or not self._fraternity_is_line_field(condition.field_expr):
            return condition
        if isinstance(condition.value, (Domain, str)) or not hasattr(condition.value, "__iter__"):
            return condition
        ids = [value for value in condition.value if value]
        # Only visible lines count, so "none" is "none that the user may read".
        found = Domain(condition.field_expr, "any", [("id", "in", ids)]) if ids else Domain.FALSE
        if len(ids) != len(condition.value):
            found |= Domain(condition.field_expr, "not any", [("id", "!=", 0)])
        return found if condition.operator == "in" else ~found
