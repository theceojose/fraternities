import base64
import csv
import io
import re
import tempfile
import zipfile
from datetime import timedelta

from odoo import _, api, fields, models
from odoo.exceptions import AccessError, UserError
from odoo.fields import Domain

DAYS_KEPT = 7
# Read without the rights of the secretary, who has none in the accounts. Each
# one is searched with the company of the body, and nothing else.
ACCOUNT_MODELS = {
    "account.account": "company_ids",
    "account.journal": "company_id",
    "account.move": "company_id",
    "account.move.line": "company_id",
    "account.payment": "company_id",
    "account.bank.statement.line": "company_id",
    "fraternity.treasury": "company_id",
    "fraternity.dues.plan": "company_id",
    "fraternity.dues.exemption": "company_id",
    "fraternity.dues.run": "company_id",
    "fraternity.dues.charge": "company_id",
    "fraternity.charity.entry": "company_id",
}
# Models with a wall of their own, or whose company is not that of the body.
OFFICER_MODELS = {
    "res.partner": None,
    "fraternity.member": None,
    "fraternity.standing": None,
    "event.event": "company_id",
    "event.registration": "company_id",
    "fraternity.capita.statement": "body_company_id",
    "fraternity.capita.line": "body_company_id",
}
SKIPPED_MODELS = {"fraternity.body.export", "fraternity.access"}


class FraternityBodyExport(models.Model):
    """Everything of one body in a file, for the day it leaves.

    The secretary asks for it, whoever presides approves it, and it is built
    with the rights of the secretary: the walls between bodies are the same
    as in the screens.
    """

    _name = "fraternity.body.export"
    _description = "Copy of Everything of a Body"
    _order = "id desc"

    body_id = fields.Many2one(
        "fraternity.body",
        required=True,
        ondelete="cascade",
        index=True,
        default=lambda self: self.env["fraternity.body"].search([("company_id", "=", self.env.company.id)], order="id", limit=1),
        domain="[('company_id', 'in', allowed_company_ids)]",
    )
    company_id = fields.Many2one(related="body_id.company_id", store=True, index=True)
    reason = fields.Text(required=True)
    requested_by_id = fields.Many2one("res.users", string="Asked By", readonly=True, required=True, ondelete="restrict", default=lambda self: self.env.uid)
    requested_on = fields.Datetime(string="Asked On", readonly=True, required=True, default=fields.Datetime.now)
    state = fields.Selection(
        [("requested", "Waits for approval"), ("ready", "Ready"), ("refused", "Refused"), ("expired", "Deleted")],
        required=True,
        default="requested",
        readonly=True,
        index=True,
    )
    answered_by_id = fields.Many2one("res.users", string="Answered By", readonly=True, ondelete="restrict")
    answered_on = fields.Datetime(readonly=True)
    file = fields.Binary(attachment=True, readonly=True, groups="fraternity.group_secretary")
    file_name = fields.Char(readonly=True)
    summary = fields.Text(string="Content", readonly=True)
    downloaded_on = fields.Datetime(string="Downloaded On", readonly=True)
    date_expiry = fields.Datetime(string="Kept Until", readonly=True)

    @api.depends("requested_on")
    def _compute_display_name(self):
        for export in self:
            export.display_name = _("Copy of %s", fields.Date.to_string(export.requested_on))

    @api.model_create_multi
    def create(self, vals_list):
        """Who asks, and when, is not chosen."""
        if not self.env.su:
            if any(not (vals.get("reason") or "").strip() for vals in vals_list):
                raise UserError(_("Write the reason."))
            now = fields.Datetime.now()
            default = self.default_get(["body_id"]).get("body_id")
            vals_list = [
                {
                    "body_id": vals.get("body_id") or default,
                    "reason": vals.get("reason"),
                    "state": "requested",
                    "requested_by_id": self.env.uid,
                    "requested_on": now,
                }
                for vals in vals_list
            ]
            bodies = self.env["fraternity.body"].sudo().browse([vals["body_id"] for vals in vals_list])
            if bodies.company_id - self.env.companies:
                raise AccessError(_("Each body only takes out what belongs to it."))
        exports = super().create(vals_list)
        for export in exports:
            export.body_id._warn_role("presiding", _("The secretary asks for a copy of everything: approve it or refuse it"))
        return exports

    def _check_can_answer(self):
        self.check_access("read")
        if not self.env.user.has_group("fraternity.group_presiding") or self.company_id - self.env.companies:
            raise AccessError(_("Only the presiding officer of the body answers."))
        if self.filtered(lambda export: export.state != "requested"):
            raise UserError(_("It already has an answer."))

    def action_approve(self):
        self._check_can_answer()
        now = fields.Datetime.now()
        for export in self.sudo():
            content, summary = export._build()
            export.write(
                {
                    "state": "ready",
                    "answered_by_id": self.env.uid,
                    "answered_on": now,
                    "file": base64.b64encode(content),
                    "file_name": f"{fields.Date.to_string(now)}.zip",
                    "summary": summary,
                    "date_expiry": now + timedelta(days=DAYS_KEPT),
                }
            )
            export.body_id._warn_role("secretary", _("The copy of everything is ready: download it in the next days"))

    def action_refuse(self):
        self._check_can_answer()
        self.sudo().write({"state": "refused", "answered_by_id": self.env.uid, "answered_on": fields.Datetime.now()})

    def action_download(self):
        self.ensure_one()
        self.check_access("read")
        if self.requested_by_id != self.env.user or self.state != "ready":
            raise UserError(_("Only whoever asked for the copy downloads it, while it is kept."))
        self.sudo().downloaded_on = fields.Datetime.now()
        return {
            "type": "ir.actions.act_url",
            "url": f"/web/content/{self._name}/{self.id}/file/{self.file_name}?download=true",
            "target": "download",
        }

    @api.autovacuum
    def _gc_files(self):
        expired = self.sudo().search([("state", "=", "ready"), ("date_expiry", "<=", fields.Datetime.now())])
        expired.write({"state": "expired", "file": False})

    # Building ----------------------------------------------------------------

    def _build(self):
        """The file, and a text that says what it has. Called with sudo, checked."""
        self.ensure_one()
        user, company = self.requested_by_id, self.company_id
        if not user.active or company not in user.company_ids:
            raise UserError(_("Whoever asked for it is no longer in the office: ask for it again."))
        officer = self.env(user=user.id, su=False, context={"allowed_company_ids": company.ids, "lang": user.lang, "active_test": False})
        summary = []
        with tempfile.SpooledTemporaryFile(max_size=20 * 1024 * 1024) as stream:
            with zipfile.ZipFile(stream, "w", zipfile.ZIP_DEFLATED) as archive:
                for name, records in self._get_records(officer, company):
                    if not records:
                        continue
                    archive.writestr(f"{name}.csv", self._to_csv(records))
                    files = self._add_files(archive, records)
                    summary.append(f"{records._description} ({name}): {len(records)}" + (f" + {files}" if files else ""))
                hidden = self._count_hidden_minutes(officer, company)
                if hidden:
                    summary.append(_("Minutes reserved to a degree that the secretary does not hold, not included: %s", hidden))
                archive.writestr("index.txt", "\n".join(summary))
            stream.seek(0)
            return stream.read(), "\n".join(summary)

    def _get_records(self, officer, company):
        """(model, records) of this body only."""
        for name in sorted(self.env.registry):
            model = self.env[name]
            if model._abstract or model._transient or not model._auto or name in SKIPPED_MODELS:
                continue
            if name in ACCOUNT_MODELS:
                # sudo with the company of the body as the only condition.
                records = self.env[name].sudo().with_context(active_test=False).with_company(company)
                yield name, records.search([(ACCOUNT_MODELS[name], "in", company.ids)], order="id")
                continue
            field = OFFICER_MODELS.get(name, "company_id")
            if name not in OFFICER_MODELS and not (name.startswith("fraternity.") and "company_id" in model._fields):
                continue
            if officer[name].has_access("read"):
                domain = Domain(field, "in", company.ids) if field else Domain.TRUE
                yield name, officer[name].search(domain, order="id")

    def _to_csv(self, records):
        names = [
            field.name
            for field in records._fields.values()
            if field.store
            and field.type not in ("binary", "one2many", "properties_definition")
            and records._has_field_access(field, "read")
            and (field.type != "many2many" or records.env[field.comodel_name].has_access("read"))
            # Several companies may share an account: the lodge reads only itself.
            and not (field.type == "many2many" and field.comodel_name == "res.company")
        ]
        output = io.StringIO()
        writer = csv.writer(output)
        writer.writerow(names)
        for start in range(0, len(records), 1000):
            for line in records[start : start + 1000].read(names):
                writer.writerow([self._to_cell(records, name, line[name]) for name in names])
        return output.getvalue().encode("utf-8-sig")

    @api.model
    def _to_cell(self, records, name, value):
        if value is False or value is None:
            return "" if records._fields[name].type != "boolean" else "0"
        if isinstance(value, tuple):
            value = f"{value[1]} [{value[0]}]"
        elif records._fields[name].type == "many2many":
            lines = records.env[records._fields[name].comodel_name].browse(value)._filtered_access("read")
            value = ", ".join(line.display_name or "" for line in lines)
        elif isinstance(value, bool):
            return "1"
        if isinstance(value, str) and value.startswith(("=", "+", "-", "@", "\t", "\r")):
            return f"'{value}"  # a sheet would run it as a formula
        return value

    def _add_files(self, archive, records):
        """The files of these records, with the same rights with which they were read."""
        attachments = records.env["ir.attachment"].search(
            [("res_model", "=", records._name), ("res_id", "in", records.ids), ("type", "=", "binary"), "|", ("res_field", "=", False), ("res_field", "!=", False)]
        )
        count = 0
        for attachment in attachments:
            if attachment.res_field and (attachment.res_field not in records._fields or attachment.res_field.startswith(("image_", "avatar_"))):
                continue
            clean = re.sub(r"[^\w.\- ]", "_", attachment.name or "file")[-80:]
            archive.writestr(f"files/{records._name}/{attachment.res_id}/{attachment.id}-{clean}", attachment.raw or b"")
            count += 1
        return count

    def _count_hidden_minutes(self, officer, company):
        domain = [("company_id", "in", company.ids)]
        return self.env["fraternity.minutes"].sudo().search_count(domain) - officer["fraternity.minutes"].search_count(domain)
