import base64
import csv
import io
from datetime import date

from openpyxl import Workbook, load_workbook

from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tests import Form, tagged

from .common import CANARY, FraternityCommon, register_canary

SURNAMES = ("Prueba", "Ensayo", "Muestra", "Ficticio", "Inventado", "Simulado", "Ejemplo", "Supuesto", "Imaginario", "Figurado")
NAMES = ("Abel", "Bruno", "Ciro", "Damián", "Elías", "Félix", "Gonzalo", "Hugo", "Iván", "Julio")


@register_canary
def _create_import_records(case):
    """Lodge B rehearses a list and keeps a request that waits."""
    row = {"name": f"{CANARY} typed Norte", "number": "1004", "date_joined": date(2021, 1, 1), "degrees": {}}
    env = case.env["res.users"].with_user(case.user_secretary_b).with_context(allowed_company_ids=case.lodge_b.company_id.ids).env
    loader = env["fraternity.member.loader"]
    row = {**loader._new_row(), **row}
    loader._check(case.lodge_b, [row])
    loader._load(case.lodge_b, [row], case.today)
    content = "Full Name;City\n" + f"{CANARY} listed;{CANARY} town\n"
    wizard = env["fraternity.import.wizard"].create(
        {"body_id": case.lodge_b.id, "file": base64.b64encode(content.encode()), "filename": f"{CANARY}.csv"}
    )
    wizard.action_check()
    env["fraternity.member.add.wizard"].create({"body_id": case.lodge_b.id, "name": f"{CANARY} form"})


class ImportCommon(FraternityCommon):
    HEADER = ["Identifier", "Full Name", "Email", "Phone", "Birth Date", "Member Number", "Kind of Membership", "State",
              "State Since", "On Leave Until", "Reason for Leaving", "Member Since", "Sparkbearer", "Flamebearer", "Lightkeeper",
              "Current Office", "In Office Since", "Opening Debt"]

    def _csv(self, rows, header=None, delimiter=";"):
        output = io.StringIO()
        writer = csv.DictWriter(output, header or self.HEADER, delimiter=delimiter)
        writer.writeheader()
        writer.writerows(rows)
        return output.getvalue().encode()

    def _xlsx(self, rows, header=None):
        header = header or self.HEADER
        workbook = Workbook()
        workbook.active.append(header)
        for row in rows:
            workbook.active.append([row.get(title) for title in header])
        output = io.BytesIO()
        workbook.save(output)
        return output.getvalue()

    def _wizard(self, content, filename="list.csv", user=None, body=None):
        user = user or self.user_secretary_a
        return self._as(self.env["fraternity.import.wizard"], user).create(
            {"body_id": (body or self.lodge_a).id, "file": base64.b64encode(content), "filename": filename}
        )

    def _errors(self, rows, **kwargs):
        wizard = self._wizard(self._csv(rows), **kwargs)
        wizard.action_check()
        return [(line.row, line.message) for line in wizard.line_ids if line.level == "error"]

    def _row(self, **values):
        return {"Full Name": "Emilio Prueba Luz", "Member Since": "15/01/2015", "Sparkbearer": "15/01/2015", **values}

    def _snapshot(self):
        """Every column of what the load writes, to compare it."""
        self.env.flush_all()
        result = {}
        for table in ("res_partner", "fraternity_member", "fraternity_membership", "fraternity_movement", "fraternity_standing",
                      "fraternity_degree_award", "fraternity_office_term", "fraternity_entry_request", "res_users"):
            self.env.cr.execute(f"SELECT * FROM {table} ORDER BY id")  # pylint: disable=sql-injection
            result[table] = self.env.cr.fetchall()
        return result


@tagged("post_install", "-at_install")
class TestImport(ImportCommon):
    def _hundred(self):
        """100 invented members: 12 have left, 5 are on leave and one is of lodge B."""
        rows = []
        for index in range(100):
            joined = date(1990 + index % 30, 1 + index % 12, 1 + index % 28)
            row = {
                "Identifier": f"A-{index:03}",
                "Full Name": f"{NAMES[index % 10]} {SURNAMES[index // 10]} {SURNAMES[(index * 3 + 1) % 10]}",
                "Email": f"member{index}@example.com",
                "Phone": f"+34 600 000 {index:03}",
                "Birth Date": f"{1 + index % 28}/{1 + index % 12}/{1950 + index % 20}",
                "Member Number": str(5000 + index),
                "Kind of Membership": "Principal",
                "State": "Active",
                "Member Since": joined.strftime("%d/%m/%Y") if index % 2 else joined.isoformat(),
                "Sparkbearer": joined.strftime("%d/%m/%Y"),
            }
            if index % 3:
                row["Flamebearer"] = joined.replace(year=joined.year + 1).strftime("%d/%m/%Y")
            if index % 3 == 2:
                row["Lightkeeper"] = joined.replace(year=joined.year + 2).isoformat()
            if index % 8 == 4:
                row.update({"State": "Ended", "State Since": "30/06/2023", "Reason for Leaving": ("Resignation", "Death", "")[index % 3]})
            elif index % 20 == 7:
                row.update({"State": "On leave", "State Since": "01/02/2026", "On Leave Until": "31/01/2027"})
            elif index % 10 == 1:
                row["Opening Debt"] = "1.050,50"
            rows.append(row)
        rows[50].update({"Full Name": "Zenón Sur Lejano", "Member Number": "2077", "Kind of Membership": "Secondary",
                         "State": "Active", "Opening Debt": "12,00"})
        return rows

    def test_a_hundred_members_twice(self):
        stranger = self._create_member("Zenón Sur Lejano", self.lodge_b, "2077", (self.degree_1,), email="zenon@example.com")
        rows = self._hundred()
        ended = sum(row["State"] == "Ended" for row in rows)
        self.assertGreater(ended, 10)
        content = self._xlsx(rows)
        before = self._snapshot()
        wizard = self._wizard(content, "list.xlsx")
        wizard.action_check()
        self.assertEqual(self._snapshot(), before, "The rehearsal writes nothing.")
        self.assertFalse(wizard.line_ids.filtered(lambda l: l.level == "error").mapped("message"))
        self.assertEqual((wizard.load_count, wizard.known_count), (100, 0))
        wizard.action_import()
        self.assertEqual((wizard.state, wizard.load_count, wizard.request_count), ("done", 99, 1))
        self.assertFalse(wizard.file)
        loaded = self.env["fraternity.membership"].search([("body_id", "=", self.lodge_a.id), ("import_ref", "!=", False)])
        self.assertEqual(len(loaded), 99)
        self.assertEqual(len(loaded.filtered(lambda m: m.state == "ended")), ended)
        self.assertEqual(len(loaded.filtered(lambda m: m.state == "leave")), 5)
        self.assertTrue(all(movement.initial_load for movement in loaded.movement_ids))
        self.assertTrue(all(award.initial_load for award in loaded.member_id.award_ids))

        # Who is also in lodge B waits, and lodge A only reads what it typed.
        request = self.env["fraternity.entry.request"].search([("body_id", "=", self.lodge_a.id)])
        self.assertEqual((request.member_id, request.state), (stranger, "waiting"))
        seen = self._as(stranger, self.user_secretary_a)
        self.assertFalse(seen.search([("id", "=", stranger.id)]))
        self.assertFalse(self._as(stranger.partner_id, self.user_secretary_a).search([("id", "=", stranger.partner_id.id)]))
        with self.assertRaises(AccessError):
            self._as(request, self.user_secretary_a).read(["member_id"])

        # The second time nothing changes.
        before = self._snapshot()
        again = self._wizard(content, "list.xlsx")
        again.action_check()
        self.assertEqual((again.error_count, again.load_count, again.known_count), (0, 0, 100))
        again.action_import()
        self.assertEqual((again.load_count, again.request_count), (0, 0))
        self.assertEqual(self._snapshot(), before)

        # The answer arrives: he joins his only record.
        request = self._as(request, self.user_secretary_a)
        with self.assertRaises(UserError):
            request.action_confirm()
        request.write({"authorization_ref": "GL 9/2026", "authorization_date": self.today})
        request.action_confirm()
        joined = self._membership(stranger, self.lodge_a)
        self.assertEqual((joined.state, joined.kind, joined.number, joined.import_ref), ("active", "secondary", "2077", "A-050"))
        self.assertEqual(stranger.email, "zenon@example.com", "The contact data of the register is kept.")
        self.assertEqual(len(stranger.award_ids.filtered(lambda a: a.degree_id == self.degree_1)), 1)
        self.assertFalse(request.sudo().data)
        third = self._wizard(content, "list.xlsx")
        third.action_check()
        self.assertEqual((third.error_count, third.load_count, third.known_count), (0, 0, 100))

    def test_without_identifiers_nor_numbers(self):
        rows = [self._row(), self._row(**{"Full Name": "Emilia Prueba Luz"})]
        self._wizard(self._csv(rows)).action_import()
        before = self._snapshot()
        wizard = self._wizard(self._csv(rows))
        wizard.action_import()
        self.assertEqual((wizard.load_count, wizard.known_count), (0, 2))
        self.assertEqual(self._snapshot(), before)

    def test_taken_numbers_have_one_answer(self):
        """Lodge A does not learn whether a number is of another lodge."""
        self._move(self._membership(self.novice_a, self.lodge_a), "fraternity.movement_type_resignation")
        texts = {
            message
            for number in ("1004", "2001")
            for _row, message in self._errors([self._row(**{"Member Number": number})])
        }
        self.assertEqual({text.replace("1004", "N").replace("2001", "N") for text in texts},
                         {"The member number N already belongs to somebody with another name: check it."})
        # Somebody of lodge B looks like a new one until the real load.
        wizard = self._wizard(self._csv([self._row(**{"Full Name": "Falso Sur", "Member Number": "2001"})]))
        wizard.action_check()
        self.assertEqual((wizard.error_count, wizard.load_count, wizard.request_count), (0, 1, 0))
        free = self._wizard(self._csv([self._row(**{"Full Name": "Falso Sur", "Member Number": "2999"})]))
        free.action_check()
        self.assertEqual(free.line_ids.mapped("message"), wizard.line_ids.mapped("message"))
        self.assertNotIn(CANARY.lower(), str(wizard.line_ids.mapped("message")).lower())

    def test_errors_by_row(self):
        errors = self._errors(
            [
                self._row(**{"Birth Date": "31/02/1980"}),
                self._row(**{"Full Name": "Fabio Prueba", "State": "Asleep"}),
                self._row(**{"Full Name": "=HYPERLINK(1)"}),
                self._row(**{"Full Name": "Gil Prueba", "State": "Ended"}),
                self._row(**{"Full Name": "Hugo Prueba", "Sparkbearer": "01/02/2020", "Flamebearer": "01/01/2020"}),
                self._row(**{"Full Name": "Iván Prueba", "Member Number": "77"}),
                self._row(**{"Full Name": "Juan Prueba", "Member Number": "77"}),
                self._row(**{"Full Name": "Luis Prueba", "Current Office": "Scribe"}),
                self._row(**{"Full Name": "Marcos Prueba", "Opening Debt": "a lot"}),
                self._row(**{"Full Name": "Noé Prueba", "Member Since": "", "Sparkbearer": ""}),
                self._row(**{"Full Name": "Óscar Prueba", "Email": "nowhere"}),
                self._row(**{"Full Name": "Marcos Prueba"}),
                self._row(**{"Full Name": "Pablo Prueba", "Opening Debt": "1,234"}),
            ]
        )
        self.assertEqual([row for row, _message in errors], [2, 3, 4, 5, 6, 8, 9, 10, 11, 12, 13, 14])
        self.assertIn("31/12/2020", errors[0][1])
        self.assertIn("formula", errors[2][1])
        self.assertIn("Benito Norte Sanz", errors[6][1])
        with self.assertRaises(UserError):
            self.env["fraternity.member.loader"]._load_file(
                self.lodge_a, base64.b64encode(self._csv([self._row(**{"State": "Asleep"})])), "x.csv"
            )

    def test_a_list_with_errors_is_not_loaded(self):
        wizard = self._wizard(self._csv([self._row(), self._row(**{"Full Name": "Fabio"})]))
        before = self._snapshot()
        wizard.action_import()
        self.assertEqual((wizard.state, wizard.error_count), ("checked", 1))
        self.assertEqual(self._snapshot(), before)

    def test_all_or_nothing(self):
        """A failure in the middle of the load undoes the rows before it."""
        rows = [self._row(), self._row(**{"Full Name": "Fabio Prueba Sol", "Member Number": "88"})]
        wizard = self._wizard(self._csv(rows))
        Membership = self.env.registry["fraternity.membership"]
        original = Membership._set_number

        def fail(membership, number):
            raise ValidationError("Invented failure")

        self.patch(Membership, "_set_number", fail)
        with self.assertRaises(UserError) as caught, self.env.cr.savepoint():
            wizard.action_import()
        self.assertIn("3", str(caught.exception))
        self.patch(Membership, "_set_number", original)
        self.assertFalse(self.env["fraternity.member"].search([("name", "=", "Emilio Prueba Luz")]))

    def test_files_that_cannot_be_read(self):
        for content, filename in (
            (b"", "x.csv"),
            (b"PK\x03\x04 nothing", "x.xlsx"),
            (b"\x00\x01\x02", "x.csv"),
            (b"Full Name\nEmilio Luz", "x.xls"),
            (b"Full Name\n", "x.csv"),
            (b"Another;Column\n1;2\n", "x.csv"),
            (b"Full Name\n" + b"Emilio Prueba Luz\n" * 1001, "x.csv"),
            (b"x" * (2 * 1024 * 1024 + 1), "x.csv"),
        ):
            with self.subTest(filename=filename, size=len(content)), self.assertRaises(UserError):
                self.env["fraternity.member.loader"]._parse(self.lodge_a, content, filename)

    def test_template_is_read_back(self):
        wizard = self._wizard(b"x")
        sheet = load_workbook(io.BytesIO(base64.b64decode(wizard.template_file)))
        titles = [cell.value for cell in sheet.worksheets[0][1]]
        self.assertEqual(titles[1], "Full Name *")
        self.assertIn("Lightkeeper", titles)
        self.assertNotIn("Reader", titles)  # it is not of the main track
        self.assertIn("Scribe", str([cell.value for row in sheet.worksheets[1] for cell in row]))
        sheet.worksheets[0].append([None, "Emilio Prueba Luz", None, None, None, None, None, date(1970, 5, 5), 1500, None, None, None, None, None, date(2015, 1, 1)])
        output = io.BytesIO()
        sheet.save(output)
        wizard = self._wizard(output.getvalue(), "template.xlsx")
        wizard.action_import()
        membership = self.env["fraternity.membership"].search([("number", "=", "1500")])
        self.assertEqual((membership.member_id.birth_date, membership.date_start), (date(1970, 5, 5), date(2015, 1, 1)))

    def test_officers_and_debt(self):
        self.env["fraternity.office"].create({"name": "Bellringer", "code": "bell", "order_id": self.order.id})
        rows = [
            self._row(**{"Full Name": "Emilio Prueba Luz", "Current Office": "bellringer", "In Office Since": "01/09/2026", "Opening Debt": "25,5"}),
        ]
        wizard = self._wizard(self._csv(rows, delimiter=","))
        wizard.action_import()
        membership = self.env["fraternity.membership"].search([("member_name", "=", "Emilio Prueba Luz")])
        term = membership.member_id.term_ids
        self.assertEqual((term.state, term.date_start, term.initial_load), ("active", date(2026, 9, 1), True))
        if not self.env["fraternity.member.loader"]._import_opening_balance(membership, 0.01, self.today):
            self.assertEqual(wizard.line_ids.filtered(lambda l: not l.row).name, "Emilio Prueba Luz")
            self.assertIn("50", str(membership.message_ids.mapped("body")))

    def test_only_the_secretary_and_in_the_own_body(self):
        content = self._csv([self._row()])
        with self.assertRaises(AccessError):
            self._wizard(content, user=self.user_treasurer_a)
        with self.assertRaises(AccessError):
            self._wizard(content, body=self.lodge_b).action_check()
        with self.assertRaises(AccessError):
            self._as(self.env["fraternity.entry.request"], self.user_secretary_a).create(
                {"body_id": self.lodge_a.id, "name": "x", "type_id": self.env.ref("fraternity.movement_type_initial").id}
            )

    def test_the_forms_open(self):
        form = Form(self._as(self.env["fraternity.import.wizard"], self.user_secretary_a))
        self.assertEqual(form.body_id, self.lodge_a)
        form.file = base64.b64encode(self._csv([self._row()])).decode()
        wizard = form.save()
        wizard.filename = "list.csv"  # the web client writes it with the file
        wizard.action_check()
        self.assertEqual(Form(wizard).load_count, 1)
        movement = Form(
            self._as(self.env["fraternity.movement"], self.user_secretary_a).with_context(
                default_membership_id=self._membership(self.novice_a, self.lodge_a).id
            )
        )
        self.assertNotIn(self.env.ref("fraternity.movement_type_initial"), movement.available_type_ids)

    # One person ------------------------------------------------------------

    def _form(self, user=None, **values):
        form = Form(self._as(self.env["fraternity.member.add.wizard"], user or self.user_secretary_a))
        form.name = "Emilio Prueba Luz"
        for name, value in values.items():
            form[name] = value
        return form

    def test_add_one_person(self):
        form = self._form(number="1500", date_joined="2015-01-15", birth_date="1970-05-05")
        self.assertEqual(len(form.degree_line_ids), 3)
        with form.degree_line_ids.edit(0) as line:
            line.date = "2015-01-15"
        wizard = form.save()
        action = wizard.action_add()
        membership = self.env["fraternity.membership"].browse(action["res_id"])
        self.assertEqual((membership.state, membership.number, membership.degree_id), ("active", "1500", self.degree_1))
        with self.assertRaises(ValidationError):
            wizard.action_add()

    def test_add_somebody_of_another_lodge(self):
        wizard = self._form(number="2001", name="Falso Sur", date_joined="2015-01-15").save()
        action = wizard.action_add()
        self.assertEqual(action["res_model"], "fraternity.entry.request")
        request = self._as(self.env["fraternity.entry.request"], self.user_secretary_a).browse(action["res_id"])
        self.assertFalse(self._membership(self.master_b, self.lodge_a))
        with self.assertRaises(UserError):
            request.write({"number": "2002"})
        with self.assertRaises(AccessError):
            request.write({"state": "done"})
        request.action_refuse()
        self.assertFalse(request.sudo().data or request.sudo().member_id)
        self.assertFalse(self._membership(self.master_b, self.lodge_a))
        request.unlink()

    def test_a_second_principal_enters_as_secondary(self):
        """The list of a lodge does not know that the person is principal in another one."""
        action = self._form(number="2001", name="Falso Sur", date_joined="2015-01-15").save().action_add()
        request = self._as(self.env["fraternity.entry.request"], self.user_secretary_a).browse(action["res_id"])
        self.assertEqual(request.kind, "principal")
        request.write({"authorization_ref": "GL 8/2026", "authorization_date": self.today})
        request.action_confirm()
        self.assertEqual((request.kind, self._membership(self.master_b, self.lodge_a).kind), ("secondary", "secondary"))
        self.assertEqual(self._membership(self.master_b, self.lodge_b).kind, "principal")

    def test_arrival_from_another_jurisdiction(self):
        arrival = self.env["fraternity.movement.type"].create(
            {"name": "Arrival from afar", "code": "afar", "order_id": self.order.id, "kind": "affiliation", "membership_state": "active",
             "from_outside": True, "authorization": "authorization", "authority": "Great Keeper"}
        )
        form = self._form(date_joined="2026-01-15", from_outside=True, type_id=arrival)
        for index, day in enumerate(("2010-01-01", "2011-01-01", "2012-01-01")):
            with form.degree_line_ids.edit(index) as line:
                line.date = day
        action = form.save().action_add()
        request = self._as(self.env["fraternity.entry.request"], self.user_secretary_a).browse(action["res_id"])
        self.assertEqual(request.state, "waiting")
        self.assertFalse(self.env["res.partner"].search([("name", "=", "Emilio Prueba Luz")]))
        request.write({"number": "1600", "authorization_ref": "GL 3/2026", "authorization_date": "2026-01-10"})
        membership = self.env["fraternity.membership"].browse(request.action_confirm()["res_id"])
        self.assertEqual((membership.state, membership.number, membership.degree_id), ("active", "1600", self.degree_3))
        movement = membership.movement_ids
        self.assertEqual((movement.type_id, movement.authorization_ref), (arrival, "GL 3/2026"))
        # A number of the register is never that of somebody from outside.
        form = self._form(name="Falso Sur", number="2001", date_joined="2026-01-15", from_outside=True, type_id=arrival)
        with self.assertRaises(ValidationError):
            form.save().action_add()

    def test_configuration_adds_the_first_officer(self):
        manager = self.env["res.users"].create(
            {"name": "Setup", "login": "setup.test", "group_ids": [(4, self.env.ref("fraternity.group_manager").id)],
             "company_id": self.lodge_a.company_id.id, "company_ids": [(6, 0, self.lodge_a.company_id.ids)]}
        )
        action = self._form(user=manager, date_joined="2015-01-15").save().action_add()
        self.assertEqual(action["tag"], "display_notification")
        self.assertTrue(self.env["fraternity.membership"].search([("member_name", "=", "Emilio Prueba Luz")]))

    def test_refused_requests_are_destroyed(self):
        self._form(number="2001", name="Falso Sur", date_joined="2015-01-15").save().action_add()
        request = self.env["fraternity.entry.request"].search([("name", "=", "Falso Sur")])
        request.action_refuse()
        request._gc_refused()
        self.assertTrue(request.exists())
        request.date_closed = date(2024, 1, 1)
        request._gc_refused()
        self.assertFalse(request.exists())
