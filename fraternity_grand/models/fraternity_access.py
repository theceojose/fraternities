from odoo import _, api, fields, models
from odoo.exceptions import UserError, ValidationError

# What each role of a superior body does in it, besides its own work.
DUTIES = {
    "grand_master": "presiding",
    "grand_secretary": "secretary",
    "grand_treasurer": "treasurer",
    "provincial_secretary": "secretary",
}
# Group of the second user, the one that reads the bodies below.
SUPERVISION_GROUPS = {
    "grand_master": "fraternity_grand.group_reserved_supervisor",
    "grand_secretary": "fraternity_grand.group_reserved_supervisor",
    "grand_treasurer": "fraternity_grand.group_accounts_supervisor",
    "provincial_secretary": "fraternity_grand.group_reserved_supervisor",
}


class FraternityAccess(models.Model):
    """An office of a superior body has two accesses, with a user each.

    The permissions of a user in Odoo are the same in all his companies, so
    whoever could write in the superior body would write in every lodge.
    """

    _inherit = "fraternity.access"

    kind = fields.Selection(
        [("working", "Works in its body"), ("supervision", "Reads the bodies below")],
        string="Use",
        required=True,
        default="working",
        help="An office of a superior body needs both: a user that writes in its own company, and another one, with "
        "another mailbox, that reads the bodies below and writes nothing.",
    )
    open_when_installed = fields.Boolean(
        string="Opens by Itself", help="The invitation is sent when the first officer is installed.", copy=False
    )

    _body_office_uniq = models.Constraint(
        "UNIQUE(body_id, office_id, kind)", "This office already has an access of this kind in the body."
    )

    @api.model
    def _get_roles(self):
        return {
            **super()._get_roles(),
            "grand_master": (_("Grand Master"), "fraternity_grand.group_grand_master"),
            "grand_secretary": (_("Grand Secretary"), "fraternity_grand.group_grand_secretary"),
            "grand_treasurer": (_("Grand Treasurer"), "fraternity_grand.group_grand_treasurer"),
            "provincial_secretary": (_("Provincial Secretary"), "fraternity_grand.group_provincial_secretary"),
        }

    def _get_groups(self):
        self.ensure_one()
        if self.kind == "supervision":
            return self.env.ref(SUPERVISION_GROUPS[self.role])
        return super()._get_groups()

    def _has_duty(self, duty):
        """The supervision does no work: it receives no task and signs nothing."""
        self.ensure_one()
        if self.kind == "supervision":
            return False
        return super()._has_duty(duty) or (self.state == "active" and DUTIES.get(self.role) == duty)

    @api.depends("kind")
    def _compute_display_name(self):
        super()._compute_display_name()
        for access in self.filtered(lambda a: a.kind == "supervision"):
            access.display_name = f"{access.display_name} · {_('Supervision')}"

    @api.constrains("kind", "office_id", "body_id")
    def _check_kind(self):
        for access in self:
            if access.kind == "supervision" and access.role not in SUPERVISION_GROUPS:
                raise ValidationError(_("The office “%s” does not supervise other bodies.", access.office_id.name))
            if access.role in DUTIES and access.body_id.level == "local":
                raise ValidationError(_("The office “%s” is not of a lodge.", access.office_id.name))

    def write(self, vals):
        if "kind" in vals and self.sudo().filtered(lambda a: a.user_id and a.kind != vals["kind"]):
            raise UserError(_("The use of an access that already has a user does not change: add another one."))
        return super().write(vals)

    def _prepare_user_values(self):
        values = super()._prepare_user_values()
        if self.kind == "supervision":
            values["company_ids"] = [(6, 0, self.body_id._get_supervised_companies().ids)]
        return values

    def action_open(self):
        """Once somebody can answer in the superior body, its answers count."""
        result = super().action_open()
        for access in self.filtered(lambda a: a.role == "grand_secretary" and a.kind == "working" and a.state == "active"):
            access.body_id.sudo().answers_requests = True
        return result

    def _sync(self, open_it=False):
        waiting = self.sudo().filtered(lambda a: a.open_when_installed and a.state == "draft" and not open_it)
        ready = waiting.filtered(lambda a: a._get_current_term().membership_id.standing_id.can_attend)
        super(FraternityAccess, self - ready)._sync(open_it=open_it)
        if ready:
            super(FraternityAccess, ready)._sync(open_it=True)

    def _get_current_term(self):
        self.ensure_one()
        return self.env["fraternity.office.term"].sudo().search(
            [("body_id", "=", self.body_id.id), ("office_id", "=", self.office_id.id), ("state", "=", "active")],
            order="date_start desc, id desc",
            limit=1,
        )

    def _update_supervision(self):
        """The supervision reads the bodies that are below today, no more and no less."""
        for access in self.sudo().filtered(lambda a: a.kind == "supervision" and a.user_id):
            companies = access.body_id._get_supervised_companies()
            # Also the companies that are archived, which Odoo leaves out by default.
            user = access.user_id.with_context(active_test=False)
            current = user.company_ids
            if current != companies:
                user.write({"company_ids": [(3, id_) for id_ in (current - companies).ids] + [(4, id_) for id_ in (companies - current).ids]})
