import base64
import io
import json
import uuid
from collections import Counter

from odoo import _, api, fields, models
from odoo.exceptions import AccessError, UserError, ValidationError

from odoo.addons.fraternity.wizards.import_members_reader import MAX_BYTES, plain_key, read_table, to_date, to_text


class FraternityReturnImportWizard(models.TransientModel):
    """A body without Odoo declares the same with a file.

    The officers of the superior body load it. What comes out is a return, or
    some requests, like any other: they are accepted or given back.
    """

    _name = "fraternity.return.import.wizard"
    _description = "Load the File of a Body"

    body_id = fields.Many2one("fraternity.body", string="Body", required=True, domain="[('level', '=', 'local'), ('company_id', 'not in', allowed_company_ids)]")
    kind = fields.Selection(
        [("movements", "Movements and degrees"), ("officers", "Officers"), ("annual", "Annual return"), ("registration", "Registration of candidates")],
        string="It Has",
        required=True,
        default="movements",
    )
    date_from = fields.Date(string="From", required=True, default=lambda self: fields.Date.context_today(self).replace(month=1, day=1))
    date_to = fields.Date(string="To", required=True, default=fields.Date.context_today)
    approved_by = fields.Char(string="Approved By", help="Officer who signs the return of the body.")
    file = fields.Binary(help="The Excel template filled in, or the .json file that another Odoo wrote.")
    file_name = fields.Char()
    template_file = fields.Binary(compute="_compute_template_file")

    # Template --------------------------------------------------------------------

    def _get_columns(self):
        """Key -> title of each column, and whether it is needed."""
        person = {"name": (_("Full Name"), True), "number": (_("Member Number"), False)}
        return {
            "movements": {
                **person,
                "what": (_("Movement or Degree"), True),
                "date": (_("Date"), True),
                "date_end": (_("Until"), False),
                "kind": (_("Kind of Membership"), False),
                "reference": (_("Reference of the Authorization"), False),
            },
            "officers": {**person, "what": (_("Office"), True), "date": (_("Installed On"), True), "date_end": (_("Planned End"), False)},
            "annual": {
                **person,
                "kind": (_("Kind of Membership"), False),
                "state": (_("State"), False),
                "what": (_("Degree"), False),
                "date": (_("Member Since"), False),
            },
            "registration": {
                "name": (_("Full Name"), True),
                "birth_date": (_("Birth Date"), False),
                "what": (_("Degree"), False),
                "date": (_("Planned Date"), False),
                "reason": (_("Reason"), False),
            },
        }[self.kind]

    def _get_choices(self):
        """Names accepted in the closed columns, in every language."""
        order = self.body_id.sudo().order_id
        types = self.env["fraternity.movement.type"].sudo()._available_for(order).filtered(lambda t: t.kind != "cancellation")
        degrees = self.env["fraternity.degree"].sudo().search([("order_id", "=", order.id)])
        offices = self.env["fraternity.office"].sudo().search([("order_id", "=", order.id)])
        whats = {"movements": [types, degrees], "officers": [offices]}.get(self.kind, [degrees])
        choices = {"what": {}, "kind": {}, "state": {}}
        languages = [self.env.lang or "en_US", "en_US", *(code for code, _name in self.env["res.lang"].get_installed())]
        for lang in dict.fromkeys(languages):
            for records in whats:
                for record in records.with_context(lang=lang):
                    choices["what"].setdefault(plain_key(record.name), record.with_env(self.env))
                    if "code" in record._fields:
                        choices["what"].setdefault(plain_key(record.code), record.with_env(self.env))
            Membership = self.env["fraternity.membership"].with_context(lang=lang)
            for name in ("kind", "state"):
                for value, label in Membership._fields[name]._description_selection(Membership.env):
                    if name == "kind" or value in ("active", "leave", "suspended"):
                        choices[name].setdefault(plain_key(label), value)
        return choices

    @api.depends("kind", "body_id")
    def _compute_template_file(self):
        from openpyxl import Workbook  # noqa: PLC0415 - slow to load, and only needed here
        from openpyxl.styles import Font  # noqa: PLC0415

        for wizard in self:
            wizard.template_file = False
            if not wizard.body_id or not wizard.kind:
                continue
            bold = Font(bold=True)
            workbook = Workbook()
            sheet = workbook.active
            sheet.title = _("Data")
            for column, (title, needed) in enumerate(wizard._get_columns().values(), start=1):
                cell = sheet.cell(row=1, column=column)
                cell.value, cell.font = (f"{title} *" if needed else title), bold
                sheet.column_dimensions[cell.column_letter].width = max(14, len(title) + 4)
            sheet.freeze_panes = "A2"
            notes = workbook.create_sheet(_("Instructions"))
            notes.append([_("One person in each row, without changing the titles. Dates such as 31/12/2020 or 2020-12-31.")])
            choices = wizard._get_choices()
            columns = wizard._get_columns()
            labels = {
                "what": dict.fromkeys(record.name for record in choices["what"].values()),
                "kind": [label for _value, label in self.env["fraternity.membership"]._fields["kind"]._description_selection(self.env)],
                "state": [label for value, label in self.env["fraternity.membership"]._fields["state"]._description_selection(self.env) if value in ("active", "leave", "suspended")],
            }
            for name, accepted in labels.items():
                if name in columns:
                    notes.append([_("%(column)s, one of: %(values)s", column=columns[name][0], values=", ".join(accepted))])
            notes.column_dimensions["A"].width = 130
            output = io.BytesIO()
            workbook.save(output)
            wizard.template_file = base64.b64encode(output.getvalue())

    def action_download_template(self):
        self.ensure_one()
        return {"type": "ir.actions.act_url", "url": f"/web/content/{self._name}/{self.id}/template_file/{self.kind}.xlsx?download=true", "target": "self"}

    # Load ----------------------------------------------------------------------------

    def action_import(self):
        self.ensure_one()
        body = self.body_id
        body.check_access("read")
        superior = body._get_authority()[0]
        user = self.env.user
        officer = user.has_group("fraternity.group_secretary") or user.has_group("fraternity.group_presiding")
        if not self.env.su and (not officer or not superior or superior.company_id not in self.env.companies):
            raise AccessError(_("Only the superior body loads the file of a body below it."))
        if self.env["fraternity.peer"]._for_body(body, "subordinate").filtered(lambda p: p.state == "confirmed"):
            raise UserError(_("This body is connected: what it declares arrives by itself."))
        if body._works_here():
            raise UserError(_("The body “%s” works in this system: its officers declare it themselves.", body.display_name))
        content = base64.b64decode(self.with_context(bin_size=False).file or b"")
        if len(content) > MAX_BYTES:
            raise UserError(_("The file is too big: %s MB at the most.", MAX_BYTES // 1024 // 1024))
        if (self.file_name or "").lower().endswith(".json"):
            kind, payloads = self._read_json(content)
        else:
            kind, payloads = self._read_table(content)
        Registry = self.env["fraternity.exchange.registry"]
        records = self.env["fraternity.request" if kind == "request" else "fraternity.return"]
        for payload in payloads:
            Registry._validate(kind, payload)
            # sudo: a record of another company. The access is checked above.
            records |= records.sudo()._from_payload(payload, body.sudo()).with_env(self.env)
        action = {"type": "ir.actions.act_window", "res_model": records._name, "view_mode": "list,form", "domain": [("id", "in", records.ids)], "name": body.display_name}
        if len(records) == 1:
            action.update(view_mode="form", res_id=records.id)
        return action

    def _read_json(self, content):
        try:
            data = json.loads(content)
        except (ValueError, RecursionError) as error:
            raise UserError(_("The file cannot be read.")) from error
        if not isinstance(data, dict) or set(data) != {"type", "payload"} or data["type"] not in ("return", "request"):
            raise UserError(_("The file is not a return nor a request."))
        return data["type"], [data["payload"]]

    def _read_table(self, content):
        body = self.body_id.sudo()
        columns, choices = self._get_columns(), self._get_choices()
        (_first, header), *table = read_table(self.env, content, self.file_name)
        titles = {plain_key(title): key for key, (title, _needed) in columns.items()}
        keys = [titles.get(plain_key(cell)) for cell in header]
        missing = [title for key, (title, needed) in columns.items() if needed and key not in keys]
        if missing:
            raise UserError(_("These columns are missing: %s. Use the template.", ", ".join(missing)))
        rows, errors = [], []
        for number, cells in table:
            row = dict.fromkeys(columns, None)
            for key, cell in zip(keys, cells, strict=False):
                if not key:
                    continue
                try:
                    value = to_date(self.env, cell, True) if key in ("date", "date_end", "birth_date") else to_text(self.env, cell)
                except ValueError as error:
                    errors.append(_("Row %(row)s: %(error)s", row=number, error=error))
                    continue
                if value and key in choices:
                    found = choices[key].get(plain_key(value))
                    if not found:
                        errors.append(_("Row %(row)s: “%(value)s” is not one of the accepted values.", row=number, value=value))
                    value = found
                row[key] = value or None
            errors += [
                _("Row %(row)s: “%(column)s” is empty.", row=number, column=title)
                for key, (title, needed) in columns.items()
                if needed and not row[key] and not errors
            ]
            rows.append(row)
        if errors:
            raise ValidationError("\n".join(errors[:30]))
        if self.kind == "registration":
            return "request", [self._prepare_request(body, row) for row in rows]
        return "return", [self._prepare_return(body, rows)]

    def _identify(self, body, *parts):
        """The same row gives always the same identifier: loading twice adds nothing."""
        return str(uuid.uuid5(uuid.UUID(body.uuid), "|".join(str(part or "") for part in parts)))

    def _prepare_person(self, body, row):
        """Whoever is already in the register keeps his identifiers."""
        memberships = self.env["fraternity.membership"].sudo().with_context(active_test=False).search([("body_id", "=", body.id)])
        if row["number"]:
            membership = memberships.filtered(lambda m: m.number == row["number"])
        else:
            membership = memberships.filtered(lambda m: plain_key(m.member_name) == plain_key(row["name"]))
        membership = membership if len(membership) == 1 else membership.browse()
        who = row["number"] or plain_key(row["name"])
        return {
            "membership_uuid": membership.uuid or self._identify(body, "membership", who),
            "member_uuid": membership.member_id.uuid or self._identify(body, "member", who),
            "member_number": row["number"],
            "member_name": row["name"],
        }

    def _prepare_return(self, body, rows):
        date = self.env["fraternity.exchange.document"]._exchange_date
        key = self.env["fraternity.exchange.document"]._exchange_key
        lines = {kind: [] for kind in self.env["fraternity.return.line"]._get_snapshot_fields()}
        for row in rows:
            person = self._prepare_person(body, row)
            fact = {"date": date(row["date"])}
            if self.kind != "annual":
                fact["uuid"] = self._identify(body, person["membership_uuid"], key(row["what"]), row["date"])
            if self.kind == "officers":
                lines["officer"].append({**fact, **person, "office": key(row["what"]), "date_end": date(row["date_end"])})
            elif self.kind == "annual":
                lines["member"].append(
                    {**fact, **person, "membership_kind": row["kind"] or "principal", "state": row["state"] or "active", "degree": key(row["what"]) if row["what"] else None}
                )
            elif row["what"]._name == "fraternity.degree":
                lines["degree"].append({**fact, **person, "degree": key(row["what"]), "dispensation": row["reference"], "initial_load": False, "cancelled": False})
            else:
                lines["movement"].append(
                    {
                        **fact,
                        **person,
                        "membership_kind": row["kind"] or "principal",
                        "type": key(row["what"]),
                        "date_end": date(row["date_end"]),
                        "authorization": row["reference"],
                        "reverses": None,
                    }
                )
        if self.kind == "annual":
            counts = Counter(line["membership_kind"] if line["state"] == "active" else line["state"] for line in lines["member"])
            lines["count"] = [{"category": category, "count": count} for category, count in counts.items()]
        # The same period again is its next revision, if the last one came back.
        series = self._identify(body, "return", self.kind, self.date_from, self.date_to)
        last = self.env["fraternity.return"].sudo().search([("series", "=", series)], order="revision desc", limit=1)
        if last and last.state != "returned":
            raise UserError(_("The return of this period has already been loaded: %s.", last.display_name))
        if not self.approved_by:
            raise UserError(_("Write which officer approves the return."))
        return {
            "uuid": str(uuid.uuid4()),
            "series": series,
            "revision": last.revision + 1,
            "rectifies": None,
            "reference": _("File of %s", fields.Date.to_string(fields.Date.context_today(self))),
            "type": self.kind,
            "date_from": date(self.date_from),
            "date_to": date(self.date_to),
            "note": None,
            "approved_by": self.approved_by,
            "approved_date": fields.Datetime.to_string(fields.Datetime.now()),
            **lines,
        }

    def _prepare_request(self, body, row):
        date = self.env["fraternity.exchange.document"]._exchange_date
        return {
            "uuid": self._identify(body, "registration", plain_key(row["name"]), row["birth_date"], row["date"]),
            "reference": _("File of %s", fields.Date.to_string(fields.Date.context_today(self))),
            "kind": "registration",
            "subject_uuid": None,
            "subject_name": row["name"],
            "subject_number": None,
            "birth_date": date(row["birth_date"]),
            "nationality": None,
            "degree": self.env["fraternity.exchange.document"]._exchange_key(row["what"]) if row["what"] else None,
            "movement_type": None,
            "date": date(row["date"]),
            "details": None,
            "reason": row["reason"],
            "deadline": date(self.env["fraternity.request"]._fields["deadline"].default(self.env["fraternity.request"])),
            "sent_date": fields.Datetime.to_string(fields.Datetime.now()),
        }
