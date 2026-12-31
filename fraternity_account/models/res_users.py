from odoo import api, models


class ResUsers(models.Model):
    _inherit = "res.users"

    @api.model
    def _get_fraternity_writer_groups(self):
        """Whoever writes entries works in one company, and does not supervise.

        The other accounting groups that write include this one.
        """
        return super()._get_fraternity_writer_groups() | self.env.ref("account.group_account_invoice")
