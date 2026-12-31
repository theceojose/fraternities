from odoo import _, models


class FraternityMember(models.Model):
    _inherit = "fraternity.member"

    def _purge(self):
        """The attendance stays as a number, without the person."""
        memberships = self.sudo().with_context(active_test=False).membership_ids
        registrations = self.env["event.registration"].sudo().with_context(active_test=False).search(
            [("membership_id", "in", memberships.ids)]
        )
        registrations.message_ids.unlink()
        registrations.with_context(tracking_disable=True).write({"membership_id": False, "name": _("Erased"), "excuse": False})
        self.env["fraternity.meeting.part"].sudo().search([("cited_ids", "in", memberships.ids)]).write(
            {"cited_ids": [(3, membership.id) for membership in memberships]}
        )
        return super()._purge()
