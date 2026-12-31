from datetime import timedelta

from odoo import _, api, fields, models
from odoo.exceptions import AccessError, UserError, ValidationError

SUBJECTS = [("candidates", "Candidates"), ("minutes", "Minutes")]
MIN_REASON = 10


class FraternityAccessGrant(models.Model):
    """The supervision opens the candidates or the minutes of a body.

    Nobody approves it: whoever needs them writes the reason, and the body
    reads who entered, when, why and which records. The record rules of those
    models compare ``date_end`` with the time of each query, so an opening ends
    on its second and no cache keeps it alive.
    """

    _name = "fraternity.access.grant"
    _description = "Opening by the Superior Body"
    _order = "date_start desc, id desc"

    body_id = fields.Many2one(
        "fraternity.body", required=True, ondelete="restrict", index=True, domain="[('company_id', 'in', allowed_company_ids)]"
    )
    company_id = fields.Many2one(related="body_id.company_id", store=True, index=True)
    subject = fields.Selection(SUBJECTS, string="To Read", required=True)
    reason = fields.Text(required=True, help="The body reads it.")
    user_id = fields.Many2one("res.users", string="Who", required=True, readonly=True, ondelete="restrict", index=True, default=lambda self: self.env.uid)
    office = fields.Char(readonly=True, help="Office and holder on that day.")
    date_start = fields.Datetime(string="From", required=True, readonly=True, default=fields.Datetime.now)
    date_end = fields.Datetime(string="Until", required=True, readonly=True, index=True)
    is_open = fields.Boolean(string="Open", compute="_compute_is_open", search="_search_is_open")
    log_ids = fields.One2many("fraternity.access.grant.log", "grant_id", string="What Was Read", readonly=True)
    log_count = fields.Integer(string="Readings", compute="_compute_log_count")

    @api.depends("body_id", "subject")
    def _compute_display_name(self):
        labels = dict(self._fields["subject"]._description_selection(self.env))
        for grant in self:
            grant.display_name = " · ".join(filter(None, (labels.get(grant.subject), grant.body_id.sudo().display_name)))

    @api.depends("date_end")
    def _compute_is_open(self):
        now = fields.Datetime.now()
        for grant in self:
            grant.is_open = bool(grant.date_end and grant.date_end > now)

    def _search_is_open(self, operator, value):
        if operator != "in":
            return NotImplemented
        return [("date_end", ">", "now")]

    @api.depends("log_ids")
    def _compute_log_count(self):
        for grant in self:
            grant.log_count = len(grant.log_ids)

    @api.constrains("reason")
    def _check_reason(self):
        for grant in self:
            if len((grant.reason or "").strip()) < MIN_REASON:
                raise ValidationError(_("Write the reason in a sentence: the body will read it."))

    @api.model_create_multi
    def create(self, vals_list):
        """Who, when and until when are not chosen by whoever enters."""
        user = self.env.user
        if not user.has_group("fraternity_grand.group_reserved_supervisor"):
            raise AccessError(_("Only the supervision of a superior body opens these records."))
        access = user.sudo().fraternity_access_ids[:1]
        office = " · ".join(filter(None, (access.office_id.name or user.name, access.member_id.name)))
        now = fields.Datetime.now()
        prepared = []
        for vals in vals_list:
            body = self.env["fraternity.body"].browse(vals.get("body_id"))
            if not body or body.sudo().company_id not in self.env.companies:
                raise AccessError(_("Choose a body that you supervise, and its company in the menu above."))
            days = body._get_root().grant_days
            prepared.append(
                {
                    "body_id": body.id,
                    "subject": vals.get("subject"),
                    "reason": vals.get("reason"),
                    "user_id": user.id,
                    "office": office,
                    "date_start": now,
                    "date_end": now + timedelta(days=days),
                }
            )
        grants = super().create(prepared)
        grants._notify_body()
        return grants

    def _notify_body(self):
        labels = dict(self._fields["subject"]._description_selection(self.env))
        for grant in self:
            note = _(
                "%(office)s has opened the %(subject)s until %(end)s. Reason: %(reason)s",
                office=grant.office,
                subject=labels[grant.subject].lower(),
                end=fields.Datetime.context_timestamp(grant, grant.date_end).strftime("%Y-%m-%d %H:%M"),
                reason=grant.reason,
            )
            for role in ("secretary", "presiding"):
                grant.body_id._warn_role(role, _("The superior body has entered reserved records"), note)

    def action_end(self):
        """Whoever entered may close the door before its time."""
        if self.filtered(lambda grant: grant.user_id != self.env.user):
            raise AccessError(_("Only whoever opened the records closes them before their time."))
        if self.filtered(lambda grant: not grant.is_open):
            raise UserError(_("It is already closed."))
        self.sudo().date_end = fields.Datetime.now()

    def action_open_records(self):
        self.ensure_one()
        xmlid = "fraternity.fraternity_candidate_action" if self.subject == "candidates" else "fraternity_event.fraternity_minutes_action"
        action = self.env["ir.actions.act_window"]._for_xml_id(xmlid)
        action.update(domain=[("body_id", "=", self.body_id.id)], context={"create": False})
        return action


class FraternityAccessGrantLog(models.Model):
    """One line for each reserved record that the supervision reads or takes out."""

    _name = "fraternity.access.grant.log"
    _description = "Reading by the Superior Body"
    _order = "date desc, id desc"

    grant_id = fields.Many2one("fraternity.access.grant", required=True, readonly=True, ondelete="cascade", index=True)
    company_id = fields.Many2one(related="grant_id.company_id", store=True, index=True)
    user_id = fields.Many2one(related="grant_id.user_id", store=True, string="Who")
    date = fields.Datetime(required=True, readonly=True, default=fields.Datetime.now)
    operation = fields.Selection(
        [("read", "Read"), ("list", "Grouped list"), ("export", "Exported")], required=True, readonly=True
    )
    res_model = fields.Char(string="Kind of Record", required=True, readonly=True)
    res_id = fields.Many2oneReference(string="Record", model_field="res_model", readonly=True)
    record_name = fields.Char(string="What", compute="_compute_record_name")

    # The browser asks for the same record several times when it opens it.
    REPEATED = timedelta(minutes=30)

    def _compute_record_name(self):
        """The name is read with the rights of whoever looks at the log.

        It is not stored: the log outlives a candidate whose data is erased.
        """
        for log in self:
            model = self.env[log.res_model].with_context(active_test=False)
            record = model.browse(log.res_id or []).exists()
            readable = record._filtered_access("read") if model.has_access("read") else record.browse()
            log.record_name = readable.display_name if readable else _("%(kind)s no. %(number)s", kind=model._description, number=log.res_id) if log.res_id else False

    @api.model
    def _write_down(self, user, subject, records, operation):
        """Write down what ``user`` has just read. Called with sudo."""
        now = fields.Datetime.now()
        grants = self.env["fraternity.access.grant"].search(
            [("user_id", "=", user.id), ("subject", "=", subject), ("date_end", ">", now)], order="date_start desc, id desc"
        )
        if operation == "list":
            pairs = [(grant, False) for grant in grants]
        else:
            by_company = {}
            for grant in grants:
                by_company.setdefault(grant.body_id.id, grant)
            pairs = [(by_company[record.body_id.id], record.id) for record in records if record.body_id.id in by_company]
        if not pairs:
            return
        recent = {
            (line.grant_id.id, line.res_id or False)
            for line in self.search(
                [
                    ("grant_id", "in", grants.ids),
                    ("operation", "=", operation),
                    ("res_model", "=", records._name),
                    ("date", ">", now - self.REPEATED),
                ]
            )
        }
        self.create(
            [
                {"grant_id": grant.id, "operation": operation, "res_model": records._name, "res_id": res_id, "date": now}
                for grant, res_id in pairs
                if (grant.id, res_id) not in recent or operation == "export"
            ]
        )


class FraternitySupervisedMixin(models.AbstractModel):
    """Records that the supervision reads only with a reason, and leaves a trace."""

    _name = "fraternity.supervised.mixin"
    _description = "Fraternity: reading with a reason"

    _supervised_subject = None

    def _log_supervision(self, operation):
        if self.env.su or not (self or operation == "list") or not self.env.user.has_group("fraternity.group_supervisor"):
            return
        records = self.sudo()._get_supervised_records()
        # sudo: nobody writes in the log by hand, and it reads the grants of this user.
        self.env["fraternity.access.grant.log"].sudo()._write_down(self.env.user, self._supervised_subject, records, operation)

    def _get_supervised_records(self):
        """The file to which these records belong: hook for the lines of one."""
        return self

    def _fetch_query(self, query, fields):
        # Every value that is read from the database goes through here: a form,
        # a list, a search by name or a report.
        records = super()._fetch_query(query, fields)
        records._log_supervision("read")
        return records

    def read(self, fields=None, load="_classic_read"):
        result = super().read(fields, load)
        self._log_supervision("read")
        return result

    def export_data(self, fields_to_export):
        result = super().export_data(fields_to_export)
        self._log_supervision("export")
        return result

    @api.model
    def _read_group(self, domain, groupby=(), aggregates=(), having=(), offset=0, limit=None, order=None):
        result = super()._read_group(domain, groupby, aggregates, having, offset, limit, order)
        self._log_supervision("list")
        return result

    # A filter also answers questions, although no value is read.

    @api.model
    def search_fetch(self, *args, **kwargs):
        records = super().search_fetch(*args, **kwargs)
        records._log_supervision("read")
        return records

    @api.model
    def search_count(self, *args, **kwargs):
        result = super().search_count(*args, **kwargs)
        self._log_supervision("list")
        return result
