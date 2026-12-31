import base64
import io
import logging
from collections import defaultdict

from odoo import SUPERUSER_ID, api, fields, models
from odoo.exceptions import AccessError, UserError, ValidationError

from .import_members_reader import plain, plain_key, read_table, to_amount, to_date, to_text

_logger = logging.getLogger(__name__)

STATES = ("active", "leave", "ended")


def share_surname(name, other):
    """The rule of the affiliation by number: one of the surnames."""
    return bool(set(plain(name)[1:]) & set(plain(other)[1:]))


class FraternityMemberLoader(models.AbstractModel):
    """Add people who were already members: history, and not a new admission.

    A list, the form for one person and the requests that wait for an answer
    end here. Each row is a dictionary with the keys of ``_get_columns``;
    ``degrees`` holds a date for each degree id.
    """

    _name = "fraternity.member.loader"
    _description = "Load of Existing Members"

    # Hook ------------------------------------------------------------------

    def _import_opening_balance(self, membership, amount, date):
        """Hook: the treasury records what the member owed on ``date``.

        :return: True if it has been recorded.
        """
        return False

    # Access ----------------------------------------------------------------

    def _check_body(self, body, manager=False):
        """Whoever loads members does it in a body of the own company.

        :param manager: the configuration access may do it too, to add the
            first officers of a new body.
        """
        if not (manager and self.env.user.has_group("fraternity.group_manager")):
            self.env["fraternity.membership"].check_access("create")
        body.check_access("read")
        if not self.env.su and body.company_id not in self.env.companies:
            raise AccessError(self.env._("Choose your own body."))

    # Columns ---------------------------------------------------------------

    def _get_main_degrees(self, order):
        return self.env["fraternity.degree"].search([("order_id", "=", order.id), ("track_id.is_main", "=", True)]).sorted(
            lambda d: (d.track_id.sequence, d.track_id.id, d.sequence)
        )

    def _get_columns(self, order):
        """Column key -> title, in the order of the template."""
        _ = self.env._
        columns = {
            "ref": _("Identifier"),
            "name": _("Full Name"),
            "email": _("Email"),
            "phone": _("Phone"),
            "street": _("Address"),
            "zip": _("Postal Code"),
            "city": _("City"),
            "birth_date": _("Birth Date"),
            "number": _("Member Number"),
            "kind": _("Kind of Membership"),
            "state": _("State"),
            "state_date": _("State Since"),
            "state_until": _("On Leave Until"),
            "reason": _("Reason for Leaving"),
            "date_joined": _("Member Since"),
        }
        for degree in self._get_main_degrees(order):
            columns[f"degree_{degree.id}"] = degree.name
        columns.update(office=_("Current Office"), office_date=_("In Office Since"), debt=_("Opening Debt"))
        return columns

    def _in_every_language(self):
        """The file may have been filled in another language of the system."""
        codes = [self.env.lang or "en_US", "en_US", *(code for code, _name in self.env["res.lang"].get_installed())]
        return [self.with_context(lang=code) for code in dict.fromkeys(codes)]

    def _get_titles(self, order):
        titles = {key: key for key in self._get_columns(order)}  # also the technical name
        for loader in self._in_every_language():
            for key, title in loader._get_columns(order.with_env(loader.env)).items():
                titles.setdefault(plain_key(title), key)
        return titles

    def _get_choices(self, body):
        """Accepted texts of the columns with a closed list."""
        choices = {"kind": {}, "state": {}, "reason": {}, "office": {}}
        Type = self.env["fraternity.movement.type"]
        reasons = Type._available_for(body.order_id).filtered(
            lambda t: t.membership_state == "ended"
        )
        reasons = Type._find("resignation", body.order_id) | reasons  # the default goes first
        offices = self.env["fraternity.office"].search([("order_id", "=", body.order_id.id)]).filtered(
            lambda o: not o.body_type_ids or body.type_id in o.body_type_ids
        )
        for loader in self._in_every_language():
            Membership = loader.env["fraternity.membership"]
            for field, allowed in (("kind", None), ("state", STATES)):
                for value, label in Membership._fields[field]._description_selection(loader.env):
                    if allowed is None or value in allowed:
                        choices[field].setdefault(plain_key(label), value)
                        choices[field].setdefault(value, value)
            for key, records in (("reason", reasons), ("office", offices)):
                for record in records.with_env(loader.env):
                    choices[key].setdefault(plain_key(record.name), record.id)
                    choices[key].setdefault(plain_key(record.code), record.id)
        return choices

    # Template --------------------------------------------------------------

    def _build_template(self, body):
        """Excel file with the titles and, apart, what each one accepts."""
        from openpyxl import Workbook  # noqa: PLC0415
        from openpyxl.styles import Font  # noqa: PLC0415
        from openpyxl.utils import get_column_letter  # noqa: PLC0415

        _ = self.env._
        body = body.sudo()
        columns = self._get_columns(body.order_id)
        bold = Font(bold=True)
        workbook = Workbook()
        sheet = workbook.active
        sheet.title = _("Members")
        for index, (key, title) in enumerate(columns.items(), start=1):
            cell = sheet.cell(row=1, column=index)
            cell.value, cell.data_type, cell.font = (f"{title} *" if key == "name" else title), "s", bold
            column = sheet.column_dimensions[get_column_letter(index)]
            column.width = max(14, len(title) + 4)
            if key in ("ref", "number", "zip", "phone"):
                column.number_format = "@"  # otherwise 08001 turns into 8001
        sheet.freeze_panes = "A2"
        notes = workbook.create_sheet(_("Instructions"))
        for row, (title, note) in enumerate(self._get_instructions(body, columns), start=1):
            for column, text in ((1, title), (2, note)):
                cell = notes.cell(row=row, column=column)
                cell.value, cell.data_type = text, "s"
            notes.cell(row=row, column=1).font = bold
        notes.column_dimensions["A"].width, notes.column_dimensions["B"].width = 28, 110
        output = io.BytesIO()
        workbook.save(output)
        return output.getvalue()

    def _get_instructions(self, body, columns):
        _ = self.env._
        Membership = self.env["fraternity.membership"]
        labels = {
            field: [label for value, label in Membership._fields[field]._description_selection(self.env) if field == "kind" or value in STATES]
            for field in ("kind", "state")
        }
        choices = self._get_choices(body)
        names = {
            "reason": self.env["fraternity.movement.type"].browse(dict.fromkeys(choices["reason"].values())).mapped("name"),
            "office": self.env["fraternity.office"].browse(dict.fromkeys(choices["office"].values())).mapped("name"),
        }
        notes = {
            "ref": _("Optional. Anything that is different for each member and does not change."),
            "name": _("Required: first name and surnames."),
            "number": _("The one that the order gave. Without it, the member is loaded and the number is written later."),
            "kind": _("One of: %s. Empty: the first one.", ", ".join(labels["kind"])),
            "state": _("One of: %s. Empty: the first one.", ", ".join(labels["state"])),
            "state_date": _("Required for whoever is on leave or has left."),
            "reason": _("Only for whoever has left. One of: %s. Empty: the first one.", ", ".join(names["reason"])),
            "date_joined": _("Date of entry in this body. Empty: the date of the first degree."),
            "office": _("Only the one held today. One of: %s.", ", ".join(names["office"])),
            "debt": _("What the member owes to the body on the day of the load."),
        }
        yield _("How to fill it in"), _("One member in each row, without changing the titles. Dates such as 31/12/2020 or 2020-12-31.")
        for key, title in columns.items():
            if key in notes:
                yield title, notes[key]
            elif key.startswith("degree_"):
                yield title, _("Date on which the degree was received.")

    # Reading ---------------------------------------------------------------

    def _parse(self, body, content, filename):
        """Turn a file into rows. Nothing is written.

        :return: rows, and messages as ``(number of the row, level, text)``.
        """
        _ = self.env._
        body = body.sudo()
        (first, header), *table = read_table(self.env, content, filename)
        titles = self._get_titles(body.order_id)
        keys, messages = [], []
        for cell in header:
            text = str(cell or "").strip()[:40]
            key = titles.get(plain_key(text))
            if text and not key:
                messages.append((first, "warning", _("The column “%s” is not in the template: it is ignored.", text)))
            if key and key in keys:
                raise UserError(_("The column “%s” appears twice.", text))
            keys.append(key)
        if "name" not in keys:
            raise UserError(_("The column “%s” is missing: use the template.", self._get_columns(body.order_id)["name"]))
        choices = self._get_choices(body)
        rows = []
        for number, cells in table:
            row, errors = self._parse_row(dict(zip(keys, cells, strict=False)), choices)
            messages += [(number, "error", error) for error in errors]
            rows.append({**row, "row": number, "broken": bool(errors)})
        return rows, messages

    def _parse_row(self, cells, choices):
        env, _ = self.env, self.env._
        row, errors = self._new_row(), []

        def convert(key, converter, *args):
            try:
                return converter(env, cells.get(key), *args)
            except ValueError as error:
                errors.append(str(error))
                return False

        for key in ("ref", "name", "email", "phone", "street", "zip", "city", "number"):
            row[key] = convert(key, to_text) or False
        for key in ("birth_date", "state_date", "date_joined", "office_date"):
            row[key] = convert(key, to_date)
        row["state_until"] = convert("state_until", to_date, True)
        row["debt"] = convert("debt", to_amount) or 0.0
        for key in cells:
            if key and key.startswith("degree_") and (day := convert(key, to_date)):
                row["degrees"][int(key.removeprefix("degree_"))] = day
        for key, target in (("kind", "kind"), ("state", "state"), ("reason", "reason_type_id"), ("office", "office_id")):
            text = convert(key, to_text)
            if text:
                value = choices[key].get(plain_key(text))
                if value:
                    row[target] = value
                else:
                    errors.append(_("“%s” is not one of the accepted values: see the instructions of the template.", text[:40]))
        return row, errors

    @api.model
    def _new_row(self):
        """A row without data. The form for one person starts from it too."""
        return {
            **dict.fromkeys(("ref", "name", "email", "phone", "street", "zip", "city", "number", "reason_type_id", "office_id"), False),
            **dict.fromkeys(("birth_date", "state_date", "state_until", "date_joined", "office_date"), False),
            "kind": "principal",
            "state": "active",
            "degrees": {},
            "debt": 0.0,
            "row": 0,
            "broken": False,
        }

    # Checking --------------------------------------------------------------

    def _check(self, body, rows):
        """Look for mistakes and say what each row is. Nothing is written.

        ``row["action"]`` becomes "new", "known" (already loaded: skipped) or
        "join" (somebody of another body: a request). The last one is never
        told before the load, because it would let a secretary try numbers.
        """
        messages = self._check_repeated(rows)
        own = self._get_own_index(body)
        elsewhere = self._get_number_holders(body, [row["number"] for row in rows if row["number"]])
        for row in rows:
            row["action"], found = self._classify(row, own, elsewhere)
            messages += [(row["row"], level, text) for level, text in found]
            if row["action"] != "known":
                messages += [(row["row"], level, text) for level, text in self._check_values(body, row)]
        return messages + self._check_offices(body, rows)

    def _check_repeated(self, rows):
        _ = self.env._
        messages = []
        for key, text in (
            ("ref", _("The identifier “%(value)s” is also in row %(row)s.")),
            ("number", _("The member number %(value)s is also in row %(row)s.")),
        ):
            seen = {}
            for row in rows:
                value = row[key]
                if value and value in seen:
                    messages.append((row["row"], "error", text % {"value": value, "row": seen[value]}))
                elif value:
                    seen[value] = row["row"]
        by_name = defaultdict(list)
        for row in rows:
            name = plain_key(row["name"])
            for other in by_name[name] if name else ():
                if not self._differ(row, other):
                    messages.append(
                        (row["row"], "error", _("“%(name)s” is also in row %(row)s. If they are two people, write the number or the birth date of both.", name=row["name"], row=other["row"]))
                    )
                else:
                    messages.append((row["row"], "warning", _("Possible duplicate: “%(name)s” is also in row %(row)s.", name=row["name"], row=other["row"])))
            by_name[name].append(row)
        return messages

    @api.model
    def _differ(self, one, other):
        """Whether something shows that two people of the same name are two."""
        return any(one[key] and other[key] and one[key] != other[key] for key in ("ref", "number", "birth_date"))

    def _get_own_index(self, body):
        """Who is in the body, blocked ones included so that nobody loads them again."""
        index = {"ref": {}, "number": {}, "name": defaultdict(list)}

        def add(entry, refs):
            for ref in refs:
                if ref:
                    index["ref"][ref] = entry
            if entry["number"]:
                index["number"][entry["number"]] = entry
            index["name"][plain_key(entry["name"])].append(entry)

        # sudo: only the body of the user, which _check_body has verified.
        memberships = self.env["fraternity.membership"].sudo().with_context(active_test=False).search([("body_id", "=", body.id)])
        for membership in memberships:
            member = membership.member_id
            entry = {
                "name": member.name,
                "number": membership.number,
                "ref": membership.import_ref,
                "birth_date": member.birth_date,
                "blocked": membership.blocked,
            }
            add(entry, (membership.import_ref, membership.uuid, member.uuid))
        requests = self.env["fraternity.entry.request"].sudo().search([("body_id", "=", body.id), ("state", "!=", "done")])
        for request in requests:
            birth_date = fields.Date.to_date((request.data or {}).get("birth_date"))
            entry = {"name": request.name, "number": request.number, "ref": request.import_ref, "birth_date": birth_date, "blocked": False}
            add(entry, (request.import_ref,))
        return index

    def _get_number_holders(self, body, numbers):
        """Member number -> member that has it where numbers are unique."""
        body = body.sudo()
        if not numbers or body.type_id.number_policy == "body":
            return {}  # the numbers of the own body are in the own index
        # sudo: only the number and the surname are compared, and no answer
        # tells the user which one of them did not match.
        memberships = self.env["fraternity.membership"].sudo().with_context(active_test=False).search(
            [
                ("body_id", "child_of", body._get_root().id),
                ("order_id", "=", body.order_id.id),
                ("standing_id.number", "in", numbers),
            ]
        )
        return {membership.standing_id.number: membership.member_id for membership in memberships}

    def _classify(self, row, own, elsewhere):
        _ = self.env._
        messages = []
        taken = _("The member number %s already belongs to somebody with another name: check it.", row["number"])
        if row["ref"] and (entry := own["ref"].get(row["ref"])):
            if set(plain(row["name"])) & set(plain(entry["name"])):
                return "known", messages
            return "known", [("error", _("The identifier “%s” already belongs to somebody with another name.", row["ref"]))]
        if row["number"] and (entry := own["number"].get(row["number"])):
            if share_surname(row["name"], entry["name"]):
                return "known", messages
            return "known", [("error", taken)]
        for entry in own["name"].get(plain_key(row["name"]), ()):
            if not self._differ(row, entry):
                return "known", messages
            if not entry["blocked"]:
                messages.append(("warning", _("Possible duplicate: there is already somebody called “%s” in the body.", row["name"])))
        if row["number"] and (member := elsewhere.get(row["number"])):
            if member.blocked or not share_surname(row["name"], member.name):
                # A list of numbers with common surnames would read the roll.
                attempts = self.env["fraternity.affiliate.wizard"]
                attempts._check_attempts()
                attempts._count_attempt()
                return "new", [("error", taken)]
            return "join", messages
        return "new", messages

    def _check_values(self, body, row):
        _ = self.env._
        messages = []

        def error(text):
            messages.append(("error", text))

        if not row["name"]:
            if not row["broken"]:
                error(_("The name is missing."))
        elif len(plain(row["name"])) < 2:
            error(_("Write the first name and the surname."))
        if row["email"] and ("@" not in row["email"] or " " in row["email"] or "." not in row["email"].rpartition("@")[2]):
            error(_("“%s” is not an email address.", row["email"]))
        degrees = self._get_main_degrees(body.sudo().order_id)
        dates = [(degree, row["degrees"][degree.id]) for degree in degrees if row["degrees"].get(degree.id)]
        for (lower, before), (higher, after) in zip(dates, dates[1:], strict=False):
            if lower.track_id == higher.track_id and after < before:
                error(_("The date of “%(higher)s” is earlier than that of “%(lower)s”.", higher=higher.name, lower=lower.name))
        missing = [d.name for d in degrees if dates and d.track_id == dates[-1][0].track_id and d.sequence < dates[-1][0].sequence and d.id not in row["degrees"]]
        if missing:
            messages.append(("warning", _("There is no date for: %s.", ", ".join(missing))))
        if not dates:
            messages.append(("warning", _("There is no date of any degree.")))
        if not row["number"]:
            messages.append(("warning", _("There is no member number: it can be written later.")))
        joined = row["date_joined"] or min((day for _degree, day in dates), default=False)
        if not joined and not row["broken"]:
            error(_("Write since when the person is a member, or the date of the first degree."))
        row["date_joined"] = joined
        if row["birth_date"] and joined and row["birth_date"] >= joined:
            error(_("The birth date is later than the date of entry."))
        state_date = row["state_date"]
        if row["state"] == "active":
            if row["reason_type_id"]:
                error(_("There is a reason for leaving, but the state says that the member is active."))
        elif not state_date:
            if not row["broken"]:
                error(_("Write since when the member is on leave, or the date of leaving."))
        elif joined and state_date < joined:
            error(_("The date of the state is earlier than the date of entry."))
        if row["state"] == "leave" and row["state_until"] and state_date and row["state_until"] < state_date:
            error(_("The leave ends before it begins."))
        if row["office_id"] and row["state"] != "active":
            error(_("Only an active member holds an office."))
        return messages

    def _check_offices(self, body, rows):
        _ = self.env._
        messages, taken = [], {}
        # sudo: only the officers of the own body.
        terms = self.env["fraternity.office.term"].sudo().search([("body_id", "=", body.id), ("state", "=", "active")])
        for term in terms.filtered("office_id.single_holder"):
            taken[term.office_id.id] = _("The office “%(office)s” is already held by %(name)s.", office=term.office_id.name, name=term.member_name)
        for row in rows:
            office = self.env["fraternity.office"].browse(row["office_id"] or [])
            if not office or row.get("action") == "known":
                continue
            if office.id in taken:
                messages.append((row["row"], "error", taken[office.id]))
            elif office.single_holder:
                taken[office.id] = _("The office “%(office)s” is also in row %(row)s.", office=office.name, row=row["row"])
            minimum = office.min_degree_id
            held = self.env["fraternity.degree"].browse(row["degrees"])._with_lower()
            if minimum and minimum not in held:
                messages.append((row["row"], "warning", _("The office “%(office)s” requires the degree “%(degree)s”.", office=office.name, degree=minimum.name)))
        return messages

    # Loading ---------------------------------------------------------------

    def _load(self, body, rows, balance_date):
        """Load checked rows, all or none.

        :return: memberships, requests and names of those whose debt nobody
            has recorded.
        """
        body = body.sudo()
        loader = self._silent()
        memberships = loader.env["fraternity.membership"]
        requests = loader.env["fraternity.entry.request"]
        without_debt = []
        for row in rows:
            if row["action"] == "known":
                continue
            try:
                if row["action"] == "join":
                    member = loader._get_number_holders(body, [row["number"]])[row["number"]]
                    requests |= requests._open(body, row, loader._get_initial_type(), balance_date, member)
                    continue
                membership, debt_recorded = loader._enter(body, row, loader._get_initial_type(), balance_date)
            except (UserError, ValidationError) as error:
                raise UserError(
                    self.env._("Row %(row)s: %(error)s\nNothing has been loaded.", row=row["row"], error=error.args[0])
                ) from error
            memberships |= membership
            if not debt_recorded:
                without_debt.append(row["name"])
        _logger.info(
            "Load of members by user %s in body %s: %s loaded, %s requests", self.env.uid, body.id, len(memberships), len(requests)
        )
        return memberships, requests, without_debt

    @api.model
    def _load_file(self, body, file, filename, balance_date=None):
        """Load a file at once, for scripts and demo data.

        :param file: in base64, as a binary field holds it.
        """
        self._check_body(body)
        rows, messages = self._parse(body, base64.b64decode(file), filename)
        messages += self._check(body, rows)
        errors = [f"{row}: {text}" for row, level, text in messages if level == "error"]
        if errors:
            raise UserError("\n".join(errors))
        return self._load(body, rows, balance_date or fields.Date.context_today(self))

    def _silent(self):
        """Loader with the rights to write history, without messages.

        sudo: the history has protected states. Whoever calls it has passed
        ``_check_body`` and only sends the body verified there.
        """
        return self.sudo().with_context(tracking_disable=True, mail_create_nosubscribe=True, mail_create_nolog=True)

    def _get_initial_type(self):
        return self.env.ref("fraternity.movement_type_initial")

    def _enter(self, body, row, movement_type, balance_date, member=None, authorization=None):
        """Create the membership of a row with all its history.

        :param balance_date: day until which the debt of the row is the whole
            truth, also when it is zero. False if nobody has said it.
        :param member: the person, if already in the register: the contact
            data of the row is then ignored.
        :return: the membership, and whether the debt has been recorded.
        """
        _ = self.env._
        if balance_date and balance_date > fields.Date.context_today(self):
            # The months until that day are not charged.
            raise ValidationError(_("The date of the debts is in the future."))
        if not member:
            member = self._create_member(body, row)
        elif self.env["fraternity.membership"].with_context(active_test=False).search_count(
            [("member_id", "=", member.id), ("body_id", "=", body.id)], limit=1
        ):
            raise ValidationError(_("The member already belongs to this body."))
        membership = self.env["fraternity.membership"].create(
            {"member_id": member.id, "body_id": body.id, "kind": row["kind"], "import_ref": row["ref"]}
        )
        if row["number"] and membership.number != row["number"]:
            membership._set_number(row["number"])
        self._record(membership, movement_type, row["date_joined"], **(authorization or {}))
        held = member.award_ids.filtered(lambda a: a.state == "done").degree_id
        self.env["fraternity.degree.award"].create(
            [
                {"membership_id": membership.id, "degree_id": degree_id, "date": day, "state": "done", "initial_load": True}
                for degree_id, day in row["degrees"].items()
                if degree_id not in held.ids
            ]
        )
        Type = self.env["fraternity.movement.type"]
        if row["state"] == "leave":
            self._record(membership, Type._find("leave", body.order_id), row["state_date"], date_end=row["state_until"])
        elif row["state"] == "ended":
            reason = Type.browse(row["reason_type_id"] or []) or Type._find("resignation", body.order_id)
            self._record(membership, reason, row["state_date"])
        if row["office_id"]:
            term = self.env["fraternity.office.term"].create(
                {
                    "membership_id": membership.id,
                    "office_id": row["office_id"],
                    "date_start": row["office_date"] or row["date_joined"],
                    "state": "active",
                    "initial_load": True,
                }
            )
            term._sync_accesses()
        recorded = not row["debt"] or self._import_opening_balance(membership, row["debt"], balance_date)
        if not recorded:
            # Without the treasury the amount would be lost: it stays in the history.
            membership._message_log(
                body=_("Opening debt on %(date)s: %(amount)s", date=fields.Date.to_string(balance_date), amount=body.company_id.currency_id.format(row["debt"]))
            )
        return membership, recorded

    def _create_member(self, body, row):
        # As the superuser: the contact and the member are shared by all the
        # bodies, and the defaults of the user must not get into them.
        root = self.with_user(SUPERUSER_ID).env
        partner = root["res.partner"].create(
            {
                **{key: row[key] for key in ("name", "email", "phone", "street", "zip", "city")},
                "fraternity_owner_company_id": body.company_id.id,
            }
        )
        return root["fraternity.member"].create({"partner_id": partner.id, "birth_date": row["birth_date"]}).with_env(self.env)

    def _record(self, membership, movement_type, day, **values):
        """Recorded fact of the past: the waits of today do not apply."""
        if not movement_type:
            raise UserError(self.env._("The order has no movement type for this row."))
        movement = self.env["fraternity.movement"].create(
            {"membership_id": membership.id, "type_id": movement_type.id, "date_effective": day, "initial_load": True, **values}
        )
        movement._record()
        return movement
