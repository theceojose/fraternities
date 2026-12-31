from odoo import api, models
from odoo.fields import Domain

from .base_guard import REFERENCE_MODELS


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
        if not field or field.type not in ("one2many", "many2many"):
            return False
        if field.comodel_name in ("mail.message", "mail.activity"):
            # Those of a contact are hidden when it is that of a member.
            return self._name in ("res.partner", "res.users")
        return (
            field.comodel_name.startswith("fraternity.")
            # Not the companies: the rules themselves compare them.
            or field.comodel_name in REFERENCE_MODELS - {"res.company"}
        )

    @api.model
    def _search(self, domain, *args, **kwargs):
        if not self.env.su and not kwargs.get("bypass_access"):
            domain = Domain(domain)
            if any(self._fraternity_is_line_field(condition.field_expr) for condition in domain.iter_conditions()):
                domain = domain.optimize(self).map_conditions(self._fraternity_apply_rules_to_lines)
        return super()._search(domain, *args, **kwargs)

    def _fraternity_apply_rules_to_lines(self, condition):
        """Turn a comparison of numbers into a search, which has the rules."""
        if not self._fraternity_is_line_field(condition.field_expr):
            return condition
        name, operator, value = condition.field_expr, condition.operator, condition.value
        # Odoo turns "any" into "any!", which has no rules, where the field skips them.
        if operator in ("any", "not any", "any!", "not any!") and isinstance(value, Domain):
            return Domain(name, operator, self._fraternity_search_lines(name, value))
        if operator not in ("in", "not in") or isinstance(value, (Domain, str)) or not hasattr(value, "__iter__"):
            return condition
        ids = [id_ for id_ in value if id_]
        # Only visible lines count, so "none" is "none that the user may read".
        found = Domain(name, "any", self._fraternity_search_lines(name, Domain("id", "in", ids))) if ids else Domain.FALSE
        if len(ids) != len(value):
            found |= Domain(name, "not any", self._fraternity_search_lines(name, Domain("id", "!=", 0)))
        return found if operator == "in" else ~found

    def _fraternity_search_lines(self, name, domain):
        """Some fields of Odoo skip the rules of their lines: the users of a
        contact, for one, which told where he has the portal open."""
        field = self._fields[name]
        if not getattr(field, "bypass_search_access", False):
            return domain
        lines = self.env[field.comodel_name].with_context(**field.context)
        if not lines.has_access("read"):
            return Domain.FALSE
        return lines._search(domain)
