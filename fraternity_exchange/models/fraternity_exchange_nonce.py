from dateutil.relativedelta import relativedelta

from odoo import api, fields, models

from ..envelope import WINDOW


class FraternityExchangeNonce(models.Model):
    """Numbers used once by the other system: a repeated one is a replay.

    Nobody has access. They are kept while the clock would accept the letter.
    """

    _name = "fraternity.exchange.nonce"
    _description = "Number Used Once"
    _log_access = True

    peer_id = fields.Many2one("fraternity.peer", required=True, ondelete="cascade", index=True)
    nonce = fields.Char(required=True)

    _once = models.Constraint("UNIQUE(peer_id, nonce)", "This number has already been used.")

    @api.model
    def _use(self, peer, nonce):
        """:return: False if it had already been used."""
        if self.search_count([("peer_id", "=", peer.id), ("nonce", "=", nonce)], limit=1):
            return False
        self.create({"peer_id": peer.id, "nonce": nonce})
        return True

    @api.autovacuum
    def _gc_nonces(self):
        # Twice, because the clocks may differ in both directions.
        limit = fields.Datetime.now() - relativedelta(seconds=WINDOW * 3)
        self.sudo().search([("create_date", "<", limit)]).unlink()
