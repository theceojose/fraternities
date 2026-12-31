from odoo import _, models
from odoo.exceptions import AccessError, UserError


class AccountUpdateLockDate(models.TransientModel):
    _inherit = "account.update.lock_date"

    def _check_execute_allowed(self):
        """The treasurer closes the periods of the own body, and only those.

        ``execute`` writes on the company with sudo, and the company comes from
        the wizard: without this check it could be any.
        """
        if self.company_id not in self.env.companies:
            raise AccessError(_("You can only close the books of your own body."))
        if self.env.user.has_group("fraternity.group_treasurer") and not self.env.user.has_group("account.group_account_manager"):
            if self.hard_lock_date != self.company_id.sudo().hard_lock_date:
                raise UserError(_("The irreversible date is set by whoever administers the system."))
            return None
        return super()._check_execute_allowed()
