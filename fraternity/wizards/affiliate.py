import logging
import time
import unicodedata

from odoo import _, fields, models
from odoo.exceptions import UserError, ValidationError

_logger = logging.getLogger(__name__)


def _plain(text):
    text = unicodedata.normalize("NFKD", text or "")
    return "".join(char for char in text if not unicodedata.combining(char)).casefold().split()


class FraternityAffiliateWizard(models.TransientModel):
    """Affiliate somebody who is already in the register of the order.

    A secretary cannot search the members of the other bodies, so he types the
    number and a surname. If they do not match, the answer never says which
    one failed.
    """

    _name = "fraternity.affiliate.wizard"
    _description = "Affiliate a Member of the Order"

    body_id = fields.Many2one(
        "fraternity.body",
        required=True,
        default=lambda self: self.env["fraternity.body"].search([("company_id", "=", self.env.company.id)], limit=1),
    )
    number = fields.Char(string="Member Number", required=True)
    surname = fields.Char(required=True)
    kind = fields.Selection(
        [("principal", "Principal"), ("secondary", "Secondary"), ("honorary", "Honorary")], required=True, default="secondary"
    )
    date_effective = fields.Date(required=True, default=fields.Date.context_today)

    def action_affiliate(self):
        self.ensure_one()
        self.env["fraternity.membership"].check_access("create")
        self.body_id.check_access("read")
        if self.body_id.company_id not in self.env.companies:
            raise UserError(_("Choose your own body."))
        self._check_attempts()
        member = self._find_member()
        if not member:
            self._count_attempt()
            _logger.info("Affiliation by number without a match, user %s", self.env.uid)
            raise ValidationError(_("No member matches that number and surname."))
        Membership = self.env["fraternity.membership"].sudo()
        membership = Membership.with_context(active_test=False).search(
            [("member_id", "=", member.id), ("body_id", "=", self.body_id.id)], limit=1
        )
        if membership and membership.state not in ("pending", "ended"):
            raise UserError(_("The member already belongs to this body."))
        if not membership:
            membership = Membership.create({"member_id": member.id, "body_id": self.body_id.id, "kind": self.kind})
        else:
            membership.kind = self.kind
        movement = self.env["fraternity.movement"].sudo().create(
            {
                "membership_id": membership.id,
                "type_id": self.env["fraternity.movement.type"]._find("affiliation", self.body_id.order_id).id,
                "date_effective": self.date_effective,
            }
        )
        movement.action_confirm()
        return {
            "type": "ir.actions.act_window",
            "res_model": "fraternity.membership",
            "view_mode": "form",
            "res_id": membership.id,
        }

    # Somebody who tried numbers with common surnames would read the roll of
    # the order. Like the sign-in of Odoo, the count is kept by each process.
    MAX_ATTEMPTS = 10
    ATTEMPTS_PERIOD = 3600

    def _get_attempts(self):
        attempts = self.env.registry.__dict__.setdefault("_fraternity_affiliate_attempts", {})
        since = time.monotonic() - self.ATTEMPTS_PERIOD
        attempts[self.env.uid] = [moment for moment in attempts.get(self.env.uid, ()) if moment > since]
        return attempts[self.env.uid]

    def _check_attempts(self):
        if len(self._get_attempts()) >= self.MAX_ATTEMPTS:
            raise UserError(_("Too many attempts that did not match: try again in an hour."))

    def _count_attempt(self):
        self._get_attempts().append(time.monotonic())

    def _find_member(self):
        """Exact number in this jurisdiction, and one of the surnames."""
        root = self.body_id._get_root()
        number = self.number.strip()
        standings = self.env["fraternity.standing"].sudo().search(
            [("order_id", "=", self.body_id.order_id.id), ("number", "=", number), ("blocked", "=", False)]
        )
        members = standings.member_id.filtered(
            lambda m: any(body._get_root() == root for body in m.membership_ids.body_id)
            and set(_plain(self.surname)) & set(_plain(m.name)[1:])
        )
        return members if len(members) == 1 else members.browse()
