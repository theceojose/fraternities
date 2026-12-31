from odoo import _, models


class FraternityMovement(models.Model):
    _inherit = "fraternity.movement"

    def _get_problems(self):
        problems = super()._get_problems()
        if self.type_id.blocked_by_debt and self.membership_id._get_debt_on(self.date_effective):
            if self.company_id not in self.env.user.company_ids and not self.env.user._is_superuser():
                # The body of destination of a transfer records this movement,
                # and it must not learn that the member owes money elsewhere.
                problems.append(_("The body of origin has a pending step: ask its secretary."))
            else:
                problems.append(_("The member owes dues to the body: they must be settled first."))
        return problems
