import base64

from dateutil.relativedelta import relativedelta

from odoo import _, api, fields, models
from odoo.exceptions import UserError, ValidationError

from .import_members_reader import MAX_BYTES


class FraternityImportWizard(models.TransientModel):
    """Load the list of a body. First a rehearsal, which writes nothing."""

    _name = "fraternity.import.wizard"
    _description = "Import a List of Members"

    body_id = fields.Many2one(
        "fraternity.body",
        required=True,
        default=lambda self: self.env["fraternity.body"].search([("company_id", "=", self.env.company.id)], limit=1),
        domain=lambda self: [("company_id", "in", self.env.companies.ids)],
    )
    file = fields.Binary(string="List")
    filename = fields.Char()
    template_file = fields.Binary(compute="_compute_template_file")
    balance_date = fields.Date(
        string="Debts On",
        required=True,
        # The end of the last month, so that the current one is charged to everybody.
        default=lambda self: fields.Date.context_today(self).replace(day=1) - relativedelta(days=1),
    )
    state = fields.Selection(
        [("draft", "File"), ("checked", "Rehearsal"), ("done", "Loaded")], default="draft", required=True, readonly=True
    )
    line_ids = fields.One2many("fraternity.import.wizard.line", "wizard_id", string="Messages", readonly=True)
    error_count = fields.Integer(readonly=True)
    warning_count = fields.Integer(readonly=True)
    load_count = fields.Integer(string="To Load", readonly=True)
    known_count = fields.Integer(string="Already Loaded", readonly=True)
    request_count = fields.Integer(string="Waiting for the Superior Body", readonly=True)

    @api.depends("body_id")
    def _compute_template_file(self):
        loader = self.env["fraternity.member.loader"]
        for wizard in self:
            wizard.template_file = base64.b64encode(loader._build_template(wizard.body_id)) if wizard.body_id else False

    def action_download_template(self):
        self.ensure_one()
        return {
            "type": "ir.actions.act_url",
            "url": f"/web/content/{self._name}/{self.id}/template_file/{_('members')}.xlsx?download=true",
            "target": "download",
        }

    def _read(self):
        """Read and check the file. Nothing is written."""
        self.ensure_one()
        if not self.file:
            raise UserError(_("Choose the file first."))
        loader = self.env["fraternity.member.loader"]
        loader._check_body(self.body_id)
        if len(self.file) > MAX_BYTES * 3 // 2:  # the size in base64
            raise UserError(_("The file is too big: %s MB at the most.", MAX_BYTES // 1024 // 1024))
        rows, messages = loader._parse(self.body_id, base64.b64decode(self.file), self.filename)
        messages += loader._check(self.body_id, rows)
        names = {row["row"]: row["name"] for row in rows}
        messages.sort(key=lambda message: (message[1] != "error", message[0]))
        self.write(
            {
                "line_ids": [
                    fields.Command.clear(),
                    *(
                        fields.Command.create({"row": row, "level": level, "name": names.get(row), "message": text})
                        for row, level, text in messages
                    ),
                ],
                "error_count": sum(level == "error" for _row, level, _text in messages),
                "warning_count": sum(level == "warning" for _row, level, _text in messages),
                "load_count": sum(row["action"] != "known" for row in rows),
                "known_count": sum(row["action"] == "known" for row in rows),
                "state": "checked",
            }
        )
        return loader, rows

    def action_check(self):
        self._read()
        return self._reopen()

    def action_import(self):
        """Read the file again, because it may have changed, and load it."""
        loader, rows = self._read()
        if self.error_count:
            return self._reopen()
        memberships, requests, without_debt = loader._load(self.body_id, rows, self.balance_date)
        self.write(
            {
                "state": "done",
                "load_count": len(memberships),
                "request_count": len(requests),
                "file": False,  # it is full of personal data
                "line_ids": [
                    fields.Command.create(
                        {
                            "level": "warning",
                            "name": name,
                            "message": _("The opening debt is only in the notes of the member: the treasury is not installed."),
                        }
                    )
                    for name in without_debt
                ],
            }
        )
        return self._reopen()

    def action_back(self):
        self.write({"state": "draft", "line_ids": [fields.Command.clear()]})
        return self._reopen()

    def action_open_members(self):
        return self.env["ir.actions.act_window"]._for_xml_id("fraternity.fraternity_membership_action")

    def _reopen(self):
        return {
            "type": "ir.actions.act_window",
            "name": _("Import a List"),
            "res_model": self._name,
            "res_id": self.id,
            "view_mode": "form",
            "target": "new",
        }


class FraternityImportWizardLine(models.TransientModel):
    _name = "fraternity.import.wizard.line"
    _description = "Message about a Row of the List"

    wizard_id = fields.Many2one("fraternity.import.wizard", required=True, ondelete="cascade", index=True)
    row = fields.Integer()
    level = fields.Selection([("error", "Mistake"), ("warning", "Notice")], required=True)
    name = fields.Char()
    message = fields.Char()


class FraternityMemberAddWizard(models.TransientModel):
    """Add one person who was already a member, here or somewhere else."""

    _name = "fraternity.member.add.wizard"
    _description = "Add Somebody Who Was Already a Member"

    body_id = fields.Many2one(
        "fraternity.body",
        required=True,
        default=lambda self: self.env["fraternity.body"].search([("company_id", "=", self.env.company.id)], limit=1),
        domain=lambda self: [("company_id", "in", self.env.companies.ids)],
    )
    order_id = fields.Many2one(related="body_id.order_id")
    body_type_id = fields.Many2one(related="body_id.type_id")
    from_outside = fields.Boolean(string="Arrives from another jurisdiction")
    type_id = fields.Many2one(
        "fraternity.movement.type",
        string="Way of Entry",
        domain="[('order_id', '=', order_id), ('from_outside', '=', True)]",
    )
    authorization = fields.Selection(related="type_id.authorization")
    authority = fields.Char(related="type_id.authority")
    authorization_ref = fields.Char(string="Authorization Received", help="Number or reference of the letter.")
    authorization_date = fields.Date()
    name = fields.Char(string="Full Name", required=True)
    email = fields.Char()
    phone = fields.Char()
    street = fields.Char(string="Address")
    zip = fields.Char(string="Postal Code")
    city = fields.Char()
    birth_date = fields.Date()
    number = fields.Char(string="Member Number")
    kind = fields.Selection(
        selection=lambda self: self.env["fraternity.membership"]._fields["kind"].selection, required=True, default="principal"
    )
    date_joined = fields.Date(string="Member Since", help="Date of entry in this body.")
    state = fields.Selection([("active", "Active"), ("leave", "On leave"), ("ended", "Ended")], required=True, default="active")
    state_date = fields.Date(string="State Since")
    state_until = fields.Date(string="On Leave Until")
    reason_type_id = fields.Many2one(
        "fraternity.movement.type", string="Reason for Leaving", domain="[('id', 'in', available_reason_ids)]"
    )
    available_reason_ids = fields.Many2many("fraternity.movement.type", compute="_compute_available_reason_ids")
    degree_line_ids = fields.One2many("fraternity.member.add.wizard.degree", "wizard_id", string="Degrees")
    office_id = fields.Many2one(
        "fraternity.office",
        string="Current Office",
        domain="[('order_id', '=', order_id), '|', ('body_type_ids', '=', False), ('body_type_ids', 'in', body_type_id)]",
    )
    office_date = fields.Date(string="In Office Since")
    debt = fields.Float(string="Opening Debt", digits=(16, 2))
    balance_date = fields.Date(string="Debt On", default=fields.Date.context_today)

    @api.depends("body_id")
    def _compute_available_reason_ids(self):
        loader = self.env["fraternity.member.loader"]
        for wizard in self:
            choices = loader._get_choices(wizard.body_id)["reason"] if wizard.body_id else {}
            wizard.available_reason_ids = list(dict.fromkeys(choices.values()))

    @api.onchange("body_id")
    def _onchange_body_id(self):
        degrees = self.env["fraternity.member.loader"]._get_main_degrees(self.body_id.order_id)
        self.degree_line_ids = [
            fields.Command.clear(),
            *(fields.Command.create({"degree_id": degree.id}) for degree in degrees),
        ]

    def _get_row(self):
        self.ensure_one()
        loader = self.env["fraternity.member.loader"]
        row = loader._new_row()
        for key in ("name", "email", "phone", "street", "zip", "city", "number"):
            row[key] = (self[key] or "").strip() or False
        for key in ("birth_date", "date_joined", "kind", "state", "debt"):
            row[key] = self[key]
        if self.state != "active":
            row["state_date"] = self.state_date
        if self.state == "leave":
            row["state_until"] = self.state_until
        if self.state == "ended":
            row["reason_type_id"] = self.reason_type_id.id
        else:
            row.update(office_id=self.office_id.id, office_date=self.office_date)
        row["degrees"] = {line.degree_id.id: line.date for line in self.degree_line_ids if line.date}
        dates = [day for day in (self.birth_date, self.date_joined, row["state_date"], row["office_date"], *row["degrees"].values()) if day]
        if any(day > fields.Date.context_today(self) for day in dates):
            raise ValidationError(_("Only what has already happened is written here: there is a date in the future."))
        if self.debt < 0:
            raise ValidationError(_("The debt must be zero or more."))
        return row

    def action_add(self):
        self.ensure_one()
        loader = self.env["fraternity.member.loader"]
        loader._check_body(self.body_id, manager=True)
        body = self.body_id.sudo()  # verified in the line above
        row = self._get_row()
        messages = loader._check(body, [row])
        errors = [text for _row, level, text in messages if level == "error"]
        if not errors and row["action"] == "known":
            errors = [_("This person is already in the body, or there is already a request.")]
        if self.from_outside and not self.type_id:
            errors.append(_("Choose the way of entry."))
        if not errors and self.from_outside and row["action"] == "join":
            errors = [_("The member number %s already belongs to somebody with another name: check it.", row["number"])]
        if errors:
            raise ValidationError("\n".join(errors))
        # The form only shows the date with a debt: without it nobody has said until when nothing is owed.
        balance_date = (self.balance_date or fields.Date.context_today(self)) if self.debt else False
        silent = loader._silent()
        if self.from_outside:
            if self.type_id.sudo() not in self.type_id.sudo()._available_for(body.order_id).filtered("from_outside"):
                raise ValidationError(_("Choose the way of entry."))
            if self.type_id.authorization == "registration" and not row["number"]:
                raise ValidationError(_("The member number is missing: it must be received before the ceremony."))
            if self.type_id.authorization == "authorization":
                request = silent.env["fraternity.entry.request"]._open(body, row, self.type_id.sudo(), balance_date)
                if not (self.authorization_ref and self.authorization_date):
                    return self._open(request, _("Entry Request"))
                request.write({"authorization_ref": self.authorization_ref, "authorization_date": self.authorization_date})
                request.action_confirm()
                return self._open(request.membership_id, _("Member"))
            membership, _recorded = silent._enter(body, row, self.type_id.sudo(), balance_date)
            return self._open(membership, _("Member"))
        memberships, requests, _without_debt = loader._load(body, [row], balance_date)
        return self._open(memberships or requests, _("Member") if memberships else _("Entry Request"))

    def _open(self, record, name):
        if not record.with_env(self.env).has_access("read"):
            # The configuration access adds the first officer and does not read members.
            return {
                "type": "ir.actions.client",
                "tag": "display_notification",
                "params": {"type": "success", "message": _("Recorded."), "next": {"type": "ir.actions.act_window_close"}},
            }
        return {
            "type": "ir.actions.act_window",
            "name": name,
            "res_model": record._name,
            "view_mode": "form",
            "res_id": record.id,
        }


class FraternityMemberAddWizardDegree(models.TransientModel):
    _name = "fraternity.member.add.wizard.degree"
    _description = "Degree of Somebody Who Was Already a Member"

    wizard_id = fields.Many2one("fraternity.member.add.wizard", required=True, ondelete="cascade", index=True)
    degree_id = fields.Many2one("fraternity.degree", required=True)
    date = fields.Date()
