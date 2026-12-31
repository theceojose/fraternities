import logging

from odoo import api, fields, models

_logger = logging.getLogger(__name__)


class FraternityPasswordRequest(models.TransientModel):
    """Somebody asked for a link to set a new password.

    The page only writes the address down. Sending the message there, only for
    the addresses that have an account, took longer and told which ones do.
    """

    _name = "fraternity.password.request"
    _description = "Password Request"

    login = fields.Char(required=True, index=True)

    @api.model
    def _ask(self, login):
        login = login.strip()[:254]
        requests = self.sudo()
        if login and not requests.search_count([("login", "=", login)], limit=1):
            requests.create({"login": login})
        self.env.ref("fraternity.cron_password").sudo()._trigger()

    @api.model
    def _cron_send(self):
        for request in self.search([]):
            login = request.login
            request.unlink()
            try:
                with self.env.cr.savepoint():
                    self.env["res.users"].sudo().reset_password(login)
            except Exception:  # noqa: BLE001 - nobody waits for the answer
                _logger.info("A password request could not be served.")
