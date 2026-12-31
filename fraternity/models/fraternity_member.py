import logging

from odoo import _, api, fields, models
from odoo.exceptions import AccessError, ValidationError
from odoo.tools import is_html_empty

_logger = logging.getLogger(__name__)


class FraternityMember(models.Model):
    """The person. Only one record in the whole database, whatever the bodies.

    It has no chatter: what one body wrote would be read by the others.
    """

    _name = "fraternity.member"
    _description = "Member"
    _inherit = ["fraternity.uuid.mixin", "fraternity.block.mixin"]
    _order = "name, id"

    partner_id = fields.Many2one(
        "res.partner", string="Contact", required=True, ondelete="restrict", index=True, copy=False
    )
    name = fields.Char(related="partner_id.name", store=True, readonly=False)
    active = fields.Boolean(default=True)
    email = fields.Char(related="partner_id.email", readonly=False)
    phone = fields.Char(related="partner_id.phone", readonly=False)
    street = fields.Char(related="partner_id.street", readonly=False)
    street2 = fields.Char(related="partner_id.street2", readonly=False)
    zip = fields.Char(related="partner_id.zip", readonly=False)
    city = fields.Char(related="partner_id.city", readonly=False)
    state_id = fields.Many2one(related="partner_id.state_id", readonly=False)
    country_id = fields.Many2one(related="partner_id.country_id", readonly=False)
    lang = fields.Selection(related="partner_id.lang", readonly=False)
    image_128 = fields.Image(related="partner_id.image_128")
    image_1920 = fields.Image(related="partner_id.image_1920", readonly=False)
    birth_date = fields.Date()
    birth_place = fields.Char()
    nationality_id = fields.Many2one("res.country")
    occupation = fields.Char()
    membership_ids = fields.One2many("fraternity.membership", "member_id", string="Memberships")
    standing_ids = fields.One2many("fraternity.standing", "member_id", string="Standing", readonly=True)
    award_ids = fields.One2many("fraternity.degree.award", "member_id", string="Degrees")
    term_ids = fields.One2many("fraternity.office.term", "member_id", string="Offices")
    company_ids = fields.Many2many(
        "res.company",
        "fraternity_member_company_rel",
        "member_id",
        "company_id",
        string="Companies of Its Bodies",
        compute="_compute_company_ids",
        store=True,
        compute_sudo=True,
        groups="base.group_system",
    )
    degree_id = fields.Many2one("fraternity.degree", string="Highest Degree", compute="_compute_degree", compute_sudo=True)
    degree_history = fields.Char(
        string="Degrees Received", compute="_compute_degree", compute_sudo=True, help="Without the body that conferred them."
    )

    _partner_uniq = models.Constraint("UNIQUE(partner_id)", "This contact already belongs to a member.")

    @api.depends("membership_ids.company_id", "membership_ids.blocked", "membership_ids.state")
    def _compute_company_ids(self):
        """Bodies that read the person.

        Whoever has left a body for another one is not read there any more:
        the card says what he does now. If he has left all of them they keep
        it, because somebody has to be able to block the data.
        """
        for member in self:
            memberships = member.with_context(active_test=False).membership_ids.filtered(lambda m: not m.blocked)
            current = memberships.filtered(lambda m: m.state != "ended")
            member.company_ids = (current or memberships).company_id

    @api.depends("award_ids.state", "award_ids.degree_id", "award_ids.date")
    def _compute_degree(self):
        for member in self:
            awards = member.award_ids.filtered(lambda a: a.state == "done").sorted(lambda a: (a.date, a.degree_id.sequence))
            main = awards.degree_id.filtered(lambda d: d.track_id.is_main)
            member.degree_id = main.sorted("sequence")[-1:]
            member.degree_history = self._format_awards(awards)

    @api.model
    def _format_awards(self, awards):
        return ", ".join(
            f"{award.degree_id.name} ({fields.Date.to_string(award.date)})"
            for award in awards.sorted(lambda a: (a.date, a.degree_id.sequence))
        )

    @api.constrains("partner_id")
    def _check_partner(self):
        self.partner_id._check_fraternity_member_partner()
        for member in self:
            if not is_html_empty(member.partner_id.sudo().comment):
                raise ValidationError(
                    _("Move the notes of the contact to the membership first: every body of the member would read them.")
                )
            if any(not user.share for user in member.partner_id.sudo().with_context(active_test=False).user_ids):
                raise ValidationError(
                    _("The contact of a member cannot be that of an internal user: offices use an access of their own.")
                )

    def write(self, vals):
        if "partner_id" in vals and not self.env.su:
            raise AccessError(_("The contact of a member cannot be replaced."))
        if "active" in vals and not self.env.su:
            raise AccessError(_("The member is shared with his other bodies: block the data instead."))
        return super().write(vals)

    @api.model_create_multi
    def create(self, vals_list):
        members = super().create(vals_list)
        for partner in members.partner_id.sudo():
            if partner.company_id or partner.user_id:
                # They would name the body that opened the contact.
                partner.write({"company_id": False, "user_id": False})
        return members

    def unlink(self):
        partners = self.partner_id
        result = super().unlink()
        # Without a member the contact has no company and nobody would see it.
        partners.sudo()._compute_fraternity_company_ids()
        return result

    def _get_standing(self, order, create=False):
        self.ensure_one()
        standing = self.sudo().with_context(active_test=False).standing_ids.filtered(lambda s: s.order_id == order)[:1]
        if not standing and create:
            standing = self.env["fraternity.standing"].sudo().create({"member_id": self.id, "order_id": order.id})
        return standing

    def _get_degrees(self, order=None):
        """Degrees held, with the lower ones of the same track."""
        awards = self.sudo().award_ids.filtered(lambda a: a.state == "done")
        degrees = awards.degree_id
        if order:
            degrees = degrees.filtered(lambda d: d.order_id == order)
        return degrees._with_lower()

    def action_open_memberships(self):
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "name": _("Memberships"),
            "res_model": "fraternity.membership",
            "view_mode": "list,form",
            "domain": [("member_id", "=", self.id)],
        }

    def action_block(self):
        return {
            "type": "ir.actions.act_window",
            "name": _("Block Data"),
            "res_model": "fraternity.block.wizard",
            "view_mode": "form",
            "target": "new",
            "context": {"default_member_id": self.id},
        }

    def _block(self, purge_date):
        """Hide everything about these members until ``purge_date``."""
        members = self.sudo().with_context(active_test=False)
        if members.membership_ids.filtered(lambda m: m.state != "ended"):
            raise ValidationError(_("Only the data of somebody who has left every body can be blocked."))
        values = {"blocked": True, "purge_date": purge_date}
        members.partner_id.user_ids.filtered("share").write({"active": False})
        for records in members._get_reserved_records():
            self._hide_messages(records)
        members._get_candidates().write(values)
        members.membership_ids.write(values)
        members.write({**values, "active": False})
        # With active_test off Odoo counts the user just closed as an open one.
        members.with_context(active_test=True).partner_id.write({"active": False})
        members.partner_id._compute_fraternity_company_ids()

    def _get_candidates(self):
        """The files with which these members entered."""
        memberships = self.sudo().with_context(active_test=False).membership_ids
        return self.env["fraternity.candidate"].sudo().with_context(active_test=False).search(
            [("membership_id", "in", memberships.ids)]
        )

    def _get_reserved_records(self):
        """Records with messages about these members; other modules add theirs."""
        members = self.sudo().with_context(active_test=False)
        return [members.membership_ids, members.membership_ids.movement_ids, members._get_candidates(), members.partner_id]

    @api.autovacuum
    def _gc_blocked(self):
        """Destroy the blocked data whose time is over."""
        members = self.sudo().with_context(active_test=False).search([("blocked", "=", True), ("purge_date", "<=", fields.Date.today())])
        for member in members:
            try:
                with self.env.cr.savepoint():
                    member._purge()
            except Exception:  # noqa: BLE001 - one member must not keep the others from being erased
                _logger.exception("The blocked data of member %s could not be destroyed", member.id)

    def _purge(self):
        """Delete what this module knows; other modules extend it."""
        partners = self.sudo().with_context(active_test=False).partner_id
        self._get_candidates().unlink()
        self.env["fraternity.movement"].sudo().search([("member_id", "in", self.ids)])._purge()
        self.env["fraternity.transfer"].sudo().search([("member_id", "in", self.ids)]).unlink()
        self.sudo().award_ids.unlink()
        self.sudo().term_ids.unlink()
        self.sudo().with_context(active_test=False).membership_ids.unlink()
        self.sudo().standing_ids.unlink()
        self.sudo().unlink()
        for partner in partners.sudo():
            partner._fraternity_forget()
