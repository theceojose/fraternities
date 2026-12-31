from odoo import _, api, models
from odoo.exceptions import AccessError
from odoo.fields import Command


class DiscussChannel(models.Model):
    _inherit = "discuss.channel"

    def _fraternity_check_groups(self, vals):
        """A group is the same in every body, and its users join by themselves."""
        if vals.get("group_ids") and not (self.env.su or self.env.user.has_group("base.group_system")):
            raise AccessError(_("Invite the members of a channel one by one: a group has users of every body."))

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            self._fraternity_check_groups(vals)
            # Odoo adds the members as the superuser.
            members = [command[2].get("partner_id") for command in vals.get("channel_member_ids") or () if len(command) > 2 and command[2]]
            for command in vals.get("channel_partner_ids") or ():
                members += command[2] if command[0] == Command.SET else [command[1]]
            self._fraternity_check_people(members)
        return super().create(vals_list)

    def write(self, vals):
        self._fraternity_check_groups(vals)
        return super().write(vals)

    def add_members(self, partner_ids=None, guest_ids=None, invite_to_rtc_call=False, post_joined_message=True):
        self._fraternity_check_people(partner_ids)
        return super().add_members(
            partner_ids=partner_ids,
            guest_ids=guest_ids,
            invite_to_rtc_call=invite_to_rtc_call,
            post_joined_message=post_joined_message,
        )
