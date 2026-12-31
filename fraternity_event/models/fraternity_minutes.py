import hashlib
import json

from markupsafe import Markup

from odoo import _, api, fields, models
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tools import is_html_empty

SIGNING_ROLES = ("secretary", "presiding")


class FraternityMinutes(models.Model):
    """Minutes of a meeting: one for all, and one for each degree it moved to.

    They have no chatter on purpose: a message would be one more copy of the
    reserved text. The supervision has no permission on this model.
    """

    _name = "fraternity.minutes"
    _description = "Minutes"
    _order = "meeting_date desc, event_id, degree_id, id"

    event_id = fields.Many2one("event.event", string="Meeting", required=True, ondelete="restrict", index=True, domain=[("body_id", "!=", False)])
    body_id = fields.Many2one(related="event_id.body_id", store=True, index=True)
    company_id = fields.Many2one(related="event_id.company_id", store=True, index=True)
    order_id = fields.Many2one(related="body_id.order_id", string="Order")
    meeting_date = fields.Date(related="event_id.meeting_date", store=True)
    number = fields.Char(copy=False, help="Number in the book of minutes.")
    degree_id = fields.Many2one(
        "fraternity.degree",
        string="Reserved To",
        ondelete="restrict",
        index=True,
        domain="[('order_id', '=', order_id)]",
        help="Empty: every member of the body may read them once approved.",
    )
    content = fields.Html()
    document = fields.Binary(string="Scanned Copy", attachment=True, copy=False)
    document_name = fields.Char(copy=False)
    state = fields.Selection(
        [("draft", "Draft"), ("read", "Read"), ("approved", "Approved"), ("signed", "Signed")],
        required=True,
        default="draft",
        readonly=True,
        copy=False,
        index=True,
    )
    approved_event_id = fields.Many2one(
        "event.event",
        string="Approved In",
        ondelete="restrict",
        copy=False,
        domain="[('body_id', '=', body_id), ('meeting_date', '>', meeting_date), ('meeting_state', 'in', ('summoned', 'held'))]",
        help="Later meeting that approved these minutes.",
    )
    amends_id = fields.Many2one("fraternity.minutes", string="Amends", ondelete="restrict", readonly=True, copy=False, index=True)
    amendment_ids = fields.One2many("fraternity.minutes", "amends_id", string="Amendments")
    signature_ids = fields.One2many("fraternity.minutes.signature", "minutes_id", string="Signatures", readonly=True)
    altered = fields.Boolean(compute="_compute_altered", help="The text is not the one that was signed.")

    _one_per_degree = models.UniqueIndex(
        "(event_id, degree_id) NULLS NOT DISTINCT WHERE amends_id IS NULL",
        "This meeting already has minutes of that degree: correct them or write an amendment.",
    )

    _protected_fields = {"state", "amends_id", "signature_ids"}
    _frozen_fields = {"event_id", "degree_id", "number", "content", "document", "document_name", "approved_event_id"}

    @api.depends("event_id.name", "number", "amends_id")
    def _compute_display_name(self):
        for minutes in self:
            label = _("Amendment") if minutes.amends_id else _("Minutes")
            minutes.display_name = " · ".join(filter(None, (label, minutes.number, minutes.event_id.name)))

    @api.depends("signature_ids.content_hash", "content", "number", "document")
    def _compute_altered(self):
        for minutes in self:
            digest = minutes.signature_ids and minutes._get_hash()
            minutes.altered = any(signature.content_hash != digest for signature in minutes.signature_ids)

    @api.constrains("event_id", "degree_id", "approved_event_id", "amends_id")
    def _check_minutes(self):
        for minutes in self:
            if not minutes.body_id:
                raise ValidationError(_("Only the meetings of a body have minutes."))
            if minutes.degree_id and minutes.degree_id.order_id != minutes.body_id.order_id:
                raise ValidationError(_("The degree belongs to another order."))
            approved = minutes.approved_event_id
            if approved and (approved.body_id != minutes.body_id or approved.meeting_date <= minutes.meeting_date):
                raise ValidationError(_("Minutes are approved in a later meeting of the same body."))

    @api.model
    def _get_skeleton(self, event, titles, general):
        """Headings of the agenda, to write below them."""
        content = Markup()
        if general:
            content += Markup("<p>%s</p>") % _(
                "%(members)s members and %(visitors)s visitors attended.", members=event.present_count, visitors=event.visitor_count
            )
        return content + Markup().join(Markup("<h3>%s</h3><p><br></p>") % title for title in titles)

    @api.model_create_multi
    def create(self, vals_list):
        if not self.env.su and any(self._protected_fields & vals.keys() for vals in vals_list):
            raise AccessError(_("Minutes move forward with their buttons."))
        vals_list = self._with_protected_defaults(vals_list, self._protected_fields)
        # The degree may also come from the defaults.
        degree = self.default_get(["degree_id"])
        for vals in vals_list:
            self._check_own_degree({**degree, **vals})
        return super().create(vals_list)

    def write(self, vals):
        if not self.env.su:
            if self._protected_fields & vals.keys():
                raise AccessError(_("Minutes move forward with their buttons."))
            if self._frozen_fields & vals.keys() and self.filtered(lambda m: m.state not in ("draft", "read")):
                raise UserError(_("Approved minutes are not edited: write an amendment."))
            self._check_own_degree(vals)
        return super().write(vals)

    @api.ondelete(at_uninstall=False)
    def _unlink_except_draft(self):
        if self.filtered(lambda minutes: minutes.state != "draft"):
            raise UserError(_("Only a draft can be deleted."))

    def _check_own_degree(self, vals):
        """Before the unique index, which would say that such minutes exist."""
        degree = self.env["fraternity.degree"].sudo().browse(vals.get("degree_id") or [])
        if degree and not self.env.su and self.env.user not in degree.user_ids:
            raise AccessError(_("You cannot write minutes reserved to a degree that you do not hold."))

    # Steps -----------------------------------------------------------------

    def _step(self, origin, target):
        self.check_access("write")
        if self.filtered(lambda minutes: minutes.state != origin):
            raise UserError(_("This step is not possible with the present status of the minutes."))
        self.sudo().write({"state": target})

    def action_read(self):
        if self.filtered(lambda minutes: is_html_empty(minutes.content) and not minutes.document):
            raise UserError(_("Write the minutes first."))
        self._step("draft", "read")

    def action_back_to_draft(self):
        self._step("read", "draft")

    def action_approve(self):
        if self.filtered(lambda minutes: not minutes.approved_event_id):
            raise UserError(_("Choose the meeting that approved the minutes."))
        self._step("read", "approved")

    def action_sign(self):
        """Internal signature: who, when, and the hash of the text.

        It proves that the text has not changed since. It is not an electronic
        signature in the sense of the law.
        """
        self.check_access("read")
        access = self.env.user.sudo().fraternity_access_ids.filtered(
            lambda a: any(a._has_duty(duty) for duty in SIGNING_ROLES)
        )
        for minutes in self:
            office = access.filtered(lambda a, minutes=minutes: a.body_id == minutes.body_id)[:1]
            if not office:
                raise AccessError(_("Only the secretary and the presiding officer sign the minutes."))
            if minutes.state != "approved":
                raise UserError(_("Only approved minutes are signed."))
            if office.user_id in minutes.sudo().signature_ids.user_id:
                raise UserError(_("You have already signed these minutes."))
            self.env["fraternity.minutes.signature"].sudo().create(
                {
                    "minutes_id": minutes.id,
                    "user_id": self.env.uid,
                    "signer": office.member_id.name,
                    "office": office.office_id.name,
                    "content_hash": minutes._get_hash(),
                }
            )
            if not minutes._get_missing_signers():
                minutes.sudo().state = "signed"

    def _get_missing_signers(self):
        """Officers with access today, and with the degree, who have not signed."""
        self.ensure_one()
        minutes = self.sudo()
        users = self.env["res.users"].sudo()
        for role in SIGNING_ROLES:
            users |= minutes.body_id._get_officer_users(role)
        if minutes.degree_id:
            users = users.filtered(lambda user: minutes.degree_id in user.fraternity_degree_ids)
        return users - minutes.signature_ids.user_id

    def _get_hash(self):
        self.ensure_one()
        minutes = self.sudo().with_context(bin_size=False)
        content = [
            minutes.id,
            minutes.event_id.id,
            fields.Date.to_string(minutes.meeting_date),
            minutes.degree_id.id,
            minutes.number or "",
            minutes.content or "",
            minutes.approved_event_id.id,
            minutes.amends_id.id,
            hashlib.sha256(minutes.document or b"").hexdigest(),
        ]
        return hashlib.sha256(json.dumps(content).encode()).hexdigest()

    def action_amend(self):
        """What is approved does not change: another record corrects it."""
        self.ensure_one()
        self.check_access("write")
        self.browse().check_access("create")
        if self.state not in ("approved", "signed") or self.amends_id:
            raise UserError(_("Only approved minutes are amended, and always the original ones."))
        # sudo: users cannot set the link by hand.
        amendment = self.sudo().create({"event_id": self.event_id.id, "degree_id": self.degree_id.id, "amends_id": self.id})
        return {
            "type": "ir.actions.act_window",
            "res_model": self._name,
            "res_id": amendment.id,
            "view_mode": "form",
        }

    @api.model
    def _get_portal_domain(self, memberships, user):
        """Approved minutes of these bodies that the degree of the user opens."""
        return [
            ("body_id", "in", memberships.body_id.ids),
            ("state", "in", ("approved", "signed")),
            "|",
            ("degree_id", "=", False),
            ("degree_id.user_ids", "in", user.id),
        ]


class FraternityMinutesSignature(models.Model):
    _name = "fraternity.minutes.signature"
    _description = "Signature of Minutes"
    _order = "minutes_id, id"

    minutes_id = fields.Many2one("fraternity.minutes", required=True, readonly=True, ondelete="restrict", index=True)
    company_id = fields.Many2one(related="minutes_id.company_id", store=True, index=True)
    degree_id = fields.Many2one(related="minutes_id.degree_id", store=True, index=True)
    user_id = fields.Many2one("res.users", required=True, readonly=True, ondelete="restrict")
    signer = fields.Char(required=True, readonly=True)
    office = fields.Char(required=True, readonly=True)
    signed_on = fields.Datetime(required=True, readonly=True, default=fields.Datetime.now)
    content_hash = fields.Char(string="Hash of the Text", required=True, readonly=True)

    _user_uniq = models.Constraint("UNIQUE(minutes_id, user_id)", "This user has already signed.")

    @api.depends("signer", "office")
    def _compute_display_name(self):
        for signature in self:
            signature.display_name = f"{signature.signer} ({signature.office})"
