import re

from odoo import _, api, fields, models
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tools.misc import format_date

KEYS = ("member", "degree", "date", "body", "issuer", "number")


class FraternityDiplomaTemplate(models.Model):
    """What a diploma says. The order uploads its own background: this module
    brings no emblem and no text of any ritual."""

    _name = "fraternity.diploma.template"
    _description = "Type of Diploma"
    _order = "sequence, id"

    name = fields.Char(required=True, translate=True, help="Title printed on the diploma.")
    sequence = fields.Integer(default=10)
    active = fields.Boolean(default=True)
    body_id = fields.Many2one(
        "fraternity.body",
        string="Issued By",
        required=True,
        ondelete="cascade",
        index=True,
        default=lambda self: self.env["fraternity.charter"]._default_grantor(),
    )
    company_id = fields.Many2one(related="body_id.company_id", store=True, index=True)
    order_id = fields.Many2one(related="body_id.order_id")
    degree_ids = fields.Many2many(
        "fraternity.degree", "fraternity_diploma_template_degree_rel", string="Degrees", domain="[('order_id', '=', order_id)]", help="One is issued when any of them is received."
    )
    text = fields.Text(
        required=True,
        translate=True,
        default=lambda self: _("%(issuer)s certifies that %(member)s received the degree of %(degree)s on %(date)s in %(body)s."),
        help="Words that are replaced: %(member)s, %(degree)s, %(date)s, %(body)s, %(issuer)s and %(number)s.",
    )
    signers = fields.Char(string="Signed By", translate=True, help="Offices under the lines to sign, separated by commas.")
    background = fields.Image(max_width=3508, max_height=3508, help="A4, landscape. It covers the whole page.")
    prefix = fields.Char(default="D/", required=True, help="Before the number. Each type counts its own.")
    next_number = fields.Integer(default=1, required=True)

    _number_check = models.Constraint("CHECK(next_number > 0)", "The next number must be positive.")

    @api.constrains("text")
    def _check_text(self):
        for template in self:
            unknown = set(re.findall(r"%\((\w+)\)", template.text)) - set(KEYS)
            if unknown:
                raise ValidationError(_("These words cannot be replaced: %s.", ", ".join(sorted(unknown))))
            template._render(dict.fromkeys(KEYS, ""))

    def _render(self, values):
        self.ensure_one()
        try:
            return self.text % values
        except (ValueError, TypeError, KeyError) as error:
            raise ValidationError(_("The text of the diploma is not correct: write %% for a percentage.")) from error

    def _take_number(self):
        """The next number, without gaps: another request waits for this one."""
        self.ensure_one()
        self.flush_recordset(["next_number"])
        self.env.cr.execute("SELECT next_number FROM fraternity_diploma_template WHERE id = %s FOR UPDATE", [self.id])
        number = self.env.cr.fetchone()[0]
        self.invalidate_recordset(["next_number"])
        self.next_number = number + 1
        return f"{self.prefix}{number:05d}"


class FraternityDiploma(models.Model):
    """Numbered diploma of a degree received."""

    _name = "fraternity.diploma"
    _description = "Diploma"
    _order = "date_issued desc, id desc"
    _rec_name = "number"

    template_id = fields.Many2one("fraternity.diploma.template", string="Type", required=True, readonly=True, ondelete="restrict", index=True)
    number = fields.Char(required=True, readonly=True, index=True)
    award_id = fields.Many2one("fraternity.degree.award", string="Degree Received", required=True, readonly=True, ondelete="cascade", index=True)
    issuer_id = fields.Many2one(related="template_id.body_id", store=True, string="Issued By")
    issuer_company_id = fields.Many2one(related="template_id.company_id", string="Company of the Issuer", store=True, index=True)
    company_id = fields.Many2one(related="award_id.company_id", store=True, index=True)
    blocked = fields.Boolean(related="award_id.blocked", store=True)
    body_id = fields.Many2one(related="award_id.body_id", store=True)
    degree_id = fields.Many2one(related="award_id.degree_id", store=True)
    # Written down: the diploma says what it said on the day it was issued.
    member_name = fields.Char(string="Member", required=True, readonly=True)
    date = fields.Date(string="Degree Received On", required=True, readonly=True)
    date_issued = fields.Date(string="Issued On", required=True, readonly=True, default=fields.Date.context_today)
    text = fields.Text(required=True, readonly=True)
    duplicate_of_id = fields.Many2one("fraternity.diploma", string="Duplicate Of", readonly=True, ondelete="cascade", index=True)
    state = fields.Selection(
        [("issued", "Issued"), ("delivered", "Delivered"), ("cancelled", "Cancelled")], required=True, default="issued", readonly=True, index=True
    )
    date_delivered = fields.Date(string="Delivered On", readonly=True)

    _number_uniq = models.Constraint("UNIQUE(template_id, number)", "This number is already in use.")

    @api.model
    def _issue(self, award, duplicate_of=None):
        """Issue the diploma of a degree. Called with sudo by the steps of the award."""
        award = award.sudo()
        template = duplicate_of.template_id if duplicate_of else self._find_template(award)
        if not template or (not duplicate_of and self.sudo().search_count([("award_id", "=", award.id), ("state", "!=", "cancelled")], limit=1)):
            return self.browse()
        # In the language of the issuer, not in that of whoever pressed the button.
        template = template.sudo()
        template = template.with_context(lang=template.company_id.partner_id.lang or self.env.lang)
        number = template._take_number()
        values = {
            "member": award.member_id.name,
            "degree": award.with_context(lang=template.env.lang).degree_id.name,
            "date": format_date(self.env, award.date, lang_code=template.env.lang, date_format="long"),
            "body": award.body_id.display_name,
            "issuer": template.body_id.name,
            "number": number,
        }
        return self.sudo().create(
            {
                "template_id": template.id,
                "number": number,
                "award_id": award.id,
                "member_name": award.member_id.name,
                "date": award.date,
                "text": template._render(values),
                "duplicate_of_id": duplicate_of.id if duplicate_of else False,
            }
        )

    @api.model
    def _find_template(self, award):
        """Of the nearest superior body that has one for the degree."""
        body = award.body_id.sudo()
        while body:
            template = self.env["fraternity.diploma.template"].sudo().search(
                [("body_id", "=", body.id), ("degree_ids", "in", award.degree_id.ids)], limit=1
            )
            if template:
                return template
            body = body.parent_id
        return self.env["fraternity.diploma.template"]

    def _check_issuer(self):
        """Nobody writes a diploma by hand, and only the issuer has the buttons."""
        self.check_access("read")
        if not self.env.su and (
            not self.env.user.has_group("fraternity_grand.group_grand_secretary") or self.issuer_company_id - self.env.companies
        ):
            raise AccessError(_("Only the body that issues the diploma can do this."))

    def action_deliver(self):
        self._check_issuer()
        if self.filtered(lambda diploma: diploma.state != "issued"):
            raise UserError(_("Only an issued diploma is delivered."))
        self.sudo().write({"state": "delivered", "date_delivered": fields.Date.context_today(self)})

    def action_cancel(self):
        self._check_issuer()
        self.sudo().state = "cancelled"

    def action_print(self):
        self._check_issuer()
        if self.filtered(lambda diploma: diploma.state == "cancelled"):
            raise UserError(_("A cancelled diploma is not printed."))
        return self.env.ref("fraternity_grand.diploma_report").report_action(self)


class FraternityDegreeAward(models.Model):
    _inherit = "fraternity.degree.award"

    diploma_ids = fields.One2many("fraternity.diploma", "award_id", string="Diplomas")

    def _after_done(self):
        super()._after_done()
        for award in self:
            self.env["fraternity.diploma"]._issue(award)

    def action_cancel(self):
        result = super().action_cancel()
        self.sudo().diploma_ids.filtered(lambda diploma: diploma.state != "cancelled").state = "cancelled"
        return result
