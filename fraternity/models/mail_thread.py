from odoo import _, models
from odoo.exceptions import AccessError


class MailThread(models.AbstractModel):
    _inherit = "mail.thread"

    def _fraternity_check_people(self, partner_ids):
        """Odoo writes to any contact by its number, and shows its name."""
        ids = {id_ for id_ in partner_ids or () if id_}
        if not self.env.su and ids:
            partners = self.env["res.partner"].with_context(active_test=False).browse(ids)
            if len(partners._fraternity_readable()) != len(ids):
                raise AccessError(_("The record chosen does not exist or belongs to another body."))

    def message_subscribe(self, partner_ids=None, subtype_ids=None):
        self._fraternity_check_people(partner_ids)
        if not self.env.su and self.env.user.has_group("fraternity.group_supervisor"):
            # Whoever follows a record may write on it, and supervision only reads.
            raise AccessError(_("A supervision access only reads."))
        return super().message_subscribe(partner_ids=partner_ids, subtype_ids=subtype_ids)

    def message_post(self, **kwargs):
        self._fraternity_check_people([*(kwargs.get("partner_ids") or ()), kwargs.get("author_id")])
        return super().message_post(**kwargs)

    def message_notify(self, **kwargs):
        self._fraternity_check_people([*(kwargs.get("partner_ids") or ()), kwargs.get("author_id")])
        return super().message_notify(**kwargs)
