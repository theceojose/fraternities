from odoo import api, fields, models


class FraternityMember(models.Model):
    _inherit = "fraternity.member"

    def _block(self, purge_date):
        self._forget_copies()
        return super()._block(purge_date)

    def _purge(self):
        self._forget_copies()
        return super()._purge()

    def _forget_copies(self):
        """The consultation copy is not kept blocked: the next one lacks them."""
        uuids = self.sudo().with_context(active_test=False).membership_ids.mapped("uuid")
        self.env["fraternity.peer.snapshot"].sudo().search([("membership_uuid", "in", uuids)]).unlink()


class FraternityStanding(models.Model):
    _inherit = "fraternity.standing"

    superior_state = fields.Selection(
        [("active", "In good standing"), ("restricted", "May not attend"), ("deceased", "Deceased")],
        string="Standing in the Superior Register",
        readonly=True,
        copy=False,
        help="In the number and in the standing the register of the superior body prevails.",
    )

    @api.depends("superior_state")
    def _compute_public_state(self):
        super()._compute_public_state()
        for standing in self.filtered(lambda s: s.superior_state in ("restricted", "deceased")):
            standing.can_attend = False
            if standing.public_state == "active":
                standing.public_state = standing.superior_state
