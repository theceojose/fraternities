#!/usr/bin/env python3
"""A whole year of an invented lodge, done as its officers would do it.

    scripts/e2e/first_lodge.py                      Odoo from its source
    scripts/e2e/first_lodge.py --template tpl_all   the same, from a database
                                                    with the modules installed
    ADMIN_PASSWORD=... scripts/e2e/first_lodge.py --docker <folder>/docker \\
        --restore-into <another folder>/docker      an installation made with
                                                    docker/install.sh

Each person signs in with a password and a code, and only uses what is on the
screen (see webclient.py). It prints what happened, step by step, and ends
with an error if something fails. Everybody here is invented.
"""

import argparse
import base64
import io
import re
import secrets
import sys
import tempfile
import time
import traceback
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from dateutil.relativedelta import relativedelta
from openpyxl import Workbook, load_workbook
from servers import MODULES, DockerServer, SourceServer
from webclient import Client, Form, Mailbox, Problem

TODAY = date.today()
GRAND_LODGE = "Gran Logia de Isla Clara"
LODGE = "Puente de Cristal"
COMPANY = "Asociación Puente de Cristal"
OFFICES = {
    "secretary": ("Secretario", "secretario@example.com"),
    "treasurer": ("Tesorero", "tesorero@example.com"),
    "presiding": ("Venerable Maestro", "presidencia@example.com"),
}
FIRST_OFFICERS = {
    "secretary": ("Anselmo Robledal Tejo", "FC-0001"),
    "treasurer": ("Benigno Cantizal Olmo", "FC-0002"),
    "presiding": ("Casimiro Dehesa Sauce", "FC-0003"),
}
NAMES = ("Abelardo", "Basilio", "Cayetano", "Demetrio", "Eleuterio", "Fidel", "Gervasio", "Honorio", "Isidoro", "Jacinto")
SURNAMES = ("Alcornoque", "Brezal", "Carrizo", "Encinar", "Fresneda", "Genista", "Hinojal", "Jaral", "Lentisco", "Madroño")
MEMBERS = 30
DUES = 120.0
# None of these words may leave in an email.
RESERVED = (LODGE, COMPANY, GRAND_LODGE, "Logia", "Masonería", "Masón", "Aprendiz", "Compañero", "Venerable", "Tenida", "Taller")
IBAN = "ES9121000418450200051332"


def money(amount):
    return f"{amount:,.2f} €".replace(",", "_").replace(".", ",").replace("_", ".")


def check(condition, message):
    if not condition:
        raise Problem(message)


class Trial:
    reserved = RESERVED
    roles = ("admin", "secretary", "treasurer", "presiding")
    modules = MODULES

    def __init__(self, server, out):
        self.server = server
        self.out = out
        self.mailbox = Mailbox(server.smtp_bind)
        self.people = {}
        self.passwords = {}

    # Help ------------------------------------------------------------------

    def person(self, login, code=True):
        client = Client(self.server.url, self.mailbox)
        client.sign_in(login, self.passwords[login], code_by_email=code)
        return client

    def accept_invitation(self, login, since, seconds=60):
        mail = self.mailbox.wait(login, r"token=", since=since, seconds=seconds)
        self.passwords[login] = secrets.token_urlsafe(12)
        Client(self.server.url, self.mailbox).choose_password(mail, self.passwords[login])
        return mail

    def member(self, role, **values):
        return self.people[role].menu("Fraternidad / Miembros / Miembros").find(**values)

    def open_member(self, role, **values):
        screen = self.people[role].menu("Fraternidad / Miembros / Miembros")
        return screen.open(screen.find(**values)["id"])

    def balance(self, name):
        row = self.open_member("treasurer", member_name=name)
        return row.values["dues_balance"], row.values["dues_status"]

    # Configuration -----------------------------------------------------------

    def step_mail_server(self):
        """Quien administra: servidor de correo saliente"""
        admin = self.people["admin"]
        admin.get("/odoo?debug=1")
        form = admin.menu("Ajustes / Técnico / Correo electrónico / Servidores de correo de salida").new()
        form.set(name="Correo", smtp_encryption="none", smtp_host=self.server.smtp_host, smtp_port=self.mailbox.port)
        form.save()
        form.press("test_smtp_connection")
        admin.get("/odoo?debug=0")
        return "la prueba de conexión responde bien"

    def step_two_factor(self):
        """Quien administra: segundo paso obligatorio para todos"""
        admin = self.people["admin"]
        form = admin.menu("Ajustes / Ajustes generales")
        form.set(auth_totp_enforce=True)
        form.set(auth_totp_policy="all_required")
        form.save_settings()
        self.people["admin"] = self.person(self.admin_login)
        return "al volver a entrar pide un código, que llega por correo"

    def step_bodies(self):
        """Quien administra: Gran Logia, compañía de la logia y logia"""
        admin = self.people["admin"]
        company = admin.menu("Ajustes / Usuarios y compañías / Compañías").new()
        company.set(name=COMPANY, country_id="España")
        start = time.monotonic()
        company.save()
        took = time.monotonic() - start
        self.company_id = company.id
        admin.choose_companies(COMPANY, "Administración")
        bodies = admin.menu("Fraternidad / Cuerpos")
        grand = bodies.new()
        grand.set(name=GRAND_LODGE, type_id="Gran Logia", company_id="Administración", retention_months=60)
        grand.save()
        lodge = bodies.new()
        lodge.set(name=LODGE, number="7", type_id="Logia", parent_id=GRAND_LODGE, company_id=COMPANY, meeting_place="Calle del Vidrio, 7")
        lodge.save()
        self.lodge_id = lodge.id
        return f"la compañía española tardó {took:.0f} s en crearse; la logia es “{lodge.values['name']} n.º {lodge.values['number']}”"

    def step_treasury(self):
        """Quien administra: preparar la tesorería de la logia"""
        lodge = self.people["admin"].menu("Fraternidad / Cuerpos").open(self.lodge_id)
        wizard = lodge.press("action_setup_treasury")
        check(wizard.shows("chart_template"), "el asistente no deja elegir el plan contable")
        wizard.set(chart_template="es_assec", acc_number=IBAN)
        wizard.press("action_setup")
        company = self.people["admin"].call("res.company", "read", [self.company_id], ["chart_template"])[0]
        check(company["chart_template"] == "es_assec", f"el plan contable es {company['chart_template']}")
        return "plan de entidades sin fines lucrativos, con sus diarios"

    def step_first_officers(self):
        """Quien administra: primeros cargos y sus accesos"""
        admin = self.people["admin"]
        for role, (name, matricula) in FIRST_OFFICERS.items():
            form = admin.menu("Fraternidad / Configuración / Añadir un primer cargo")
            form.set(name=name, email=f"{matricula.lower()}@correo.example", number=matricula, date_joined="2015-03-01")
            for line, day in zip(form.values["degree_line_ids"], ("2015-03-01", "2016-03-01", "2017-03-01"), strict=True):
                form.edit_line("degree_line_ids", line.get("id") or line["_new"], date=day)
            form.set(office_id=OFFICES[role][0])
            form.set(office_date="2024-01-15")
            form.press("action_add")
        lodge = admin.menu("Fraternidad / Cuerpos").open(self.lodge_id)
        for office, mailbox in OFFICES.values():
            lodge.add_line("access_ids", office_id=office, login=mailbox)
        lodge.save()
        since = len(self.mailbox)
        for row in list(lodge.values["access_ids"]):
            lodge.press_line("access_ids", row["id"], "action_open")
        for role, (_office, mailbox) in OFFICES.items():
            self.accept_invitation(mailbox, since)
            self.people[role] = self.person(mailbox)
        return "tres invitaciones; cada uno elige su contraseña y entra con un código"

    # Secretary -----------------------------------------------------------------

    def _fill_template(self, content, rows):
        book = load_workbook(io.BytesIO(content))
        sheet = book.worksheets[0]
        titles = {str(cell.value).rstrip(" *"): cell.column for cell in sheet[1]}
        for index, row in enumerate(rows, start=2):
            for title, value in row.items():
                check(title in titles, f"la plantilla no tiene la columna {title}, sino {list(titles)}")
                sheet.cell(row=index, column=titles[title], value=value)
        stream = io.BytesIO()
        book.save(stream)
        return base64.b64encode(stream.getvalue()).decode()

    def _rows(self):
        rows = [{"Nombre completo": name, "Correo electrónico": f"{code.lower()}@correo.example", "Matrícula": code} for name, code in FIRST_OFFICERS.values()]
        for index in range(MEMBERS):
            name = f"{NAMES[index % 10]} {SURNAMES[(index * 3) % 10]} {SURNAMES[(index * 7 + index // 10) % 10]}"
            joined = date(2010 + index % 12, 1 + index % 12, 10)
            row = {
                "Identificador": f"L{index + 1:03}",
                "Nombre completo": name,
                "Correo electrónico": f"socio{index + 1}@correo.example",
                "Teléfono": f"600 000 {index:03}",
                "Fecha de nacimiento": date(1950 + index, 5, 20),
                "Matrícula": f"FC-{index + 101:04}",
                "Miembro desde": joined,
                "Aprendiz": joined,
            }
            if index % 3:
                row["Compañero"] = joined + relativedelta(years=1)
            if index % 3 == 2:
                row["Maestro"] = joined + relativedelta(years=2)
            if index == 5:
                row["Deuda anterior"] = 45.5
            if index == 6:
                row.update({"Estado": "En retirada temporal", "En este estado desde": TODAY - relativedelta(months=2), "En retirada hasta": TODAY + relativedelta(months=6)})
            rows.append(row)
        return rows

    def step_import(self):
        """Secretario: importa la lista, primero un ensayo con errores"""
        secretary = self.people["secretary"]
        form = secretary.menu("Fraternidad / Miembros / Importar una lista")
        # What each one owed on that day: the dues are charged from then on.
        form.set(balance_date=f"{TODAY.year - 1}-12-31")
        action = form.press("action_download_template")
        template = secretary.get(action["url"]).content
        rows = self._rows()
        wrong = [dict(row) for row in rows]
        wrong[4]["Miembro desde"] = "31/02/2020"
        wrong[7]["Nombre completo"] = None
        wrong[9]["Estado"] = "Raro"
        form.set_file("file", "socios.xlsx", self._fill_template(template, wrong))
        form.press("action_check")
        found = [(line["row"], line["message"]) for line in form.values["line_ids"] if line["level"] == "error"]
        check({row for row, _text in found} == {6, 9, 11}, f"errores en las filas {found}")
        before = len(secretary.menu("Fraternidad / Miembros / Miembros").records)
        form.press("action_back")
        form.set_file("file", "socios.xlsx", self._fill_template(template, rows))
        form.press("action_check")
        check(not form.values["error_count"], f"quedan errores: {form.values['line_ids']}")
        check(before == len(secretary.menu("Fraternidad / Miembros / Miembros").records), "el ensayo guardó algo")
        form.press("action_import")
        loaded, known = form.values["load_count"], form.values["known_count"]
        check((loaded, known) == (MEMBERS, 3), f"cargados {loaded}, ya estaban {known}")
        return f"el ensayo señala las filas {', '.join(str(row) for row, _text in found)}; después carga {loaded} y salta {known} que ya estaban"

    def step_candidate(self):
        """Secretario: un candidato, de la petición a la admisión"""
        secretary = self.people["secretary"]
        candidate = secretary.menu("Fraternidad / Candidatos").new()
        candidate.set(name="Nicanor Tilo Azucena", email="nicanor@correo.example", phone="600 111 222", birth_date="1990-04-02", occupation="Vidriero")
        sponsors = [self.member("secretary", number=code)["id"] for code in ("FC-0002", "FC-0003")]
        candidate.set(sponsor_ids=sponsors)
        candidate.press("action_investigate")
        candidate.add_line("report_ids", investigator_id=self.member("secretary", number="FC-0002")["id"], favourable="yes", content="<p>Buena impresión.</p>")
        candidate.press("action_ballot")
        candidate.press("action_accept")
        candidate.set(admission_date=str(TODAY), admission_degree_id="Aprendiz")
        try:
            candidate.press("action_admit")
        except Problem as error:
            refusal = str(error)
        else:
            raise Problem("se admitió sin matrícula")
        candidate.load(candidate.id)
        candidate.set(admission_date=str(TODAY), admission_degree_id="Aprendiz")
        wizard = candidate.press("action_open_number_wizard")
        wizard.set(number="FC-0200", reference="Carta 12")
        wizard.press("action_save")
        candidate.load(candidate.id)
        member = candidate.press("action_admit")
        check(isinstance(member, Form) and member.values["state"] == "active", "no quedó activo")
        check(member.label("degree_id") == "Aprendiz", "no tiene el primer grado")
        return f"sin matrícula no se puede ({refusal.split(': ', 1)[-1]}); con ella entra como Aprendiz"

    def step_degree(self):
        """Secretario propone un grado, quien preside lo aprueba y el secretario lo registra"""
        presiding = self.people["presiding"]
        member = self.open_member("secretary", number="FC-0101")
        wizard = member.press("action_award_degree")
        wizard.set(degree_ids=[wizard.search("degree_ids", "Compañero")])
        awards = wizard.press("action_propose")
        award_id = awards.records[0]["id"]
        award = awards.open(award_id)
        check(not self._can_press(award, "action_approve"), "el secretario puede aprobar su propia propuesta")
        approval = presiding.menu("Fraternidad / Registro / Grados recibidos").open(award_id)
        approval.press("action_approve")
        award.load(award_id)
        award.press("action_done")
        member.load(member.id)
        check(member.label("degree_id") == "Compañero", "el miembro no tiene el grado")
        return "propuesto, aprobado y recibido; el secretario no tiene el botón de aprobar"

    def _can_press(self, form, method):
        names = form.names()
        return any(node.get("name") == method and form._is_shown(node, names) for node in form.arch.iter("button"))

    # Treasurer -------------------------------------------------------------------

    def step_dues(self):
        """Tesorero: importe de la cuota y emisión del año"""
        treasurer = self.people["treasurer"]
        plans = treasurer.menu("Fraternidad / Tesorería / Conceptos de cuota")
        plan = plans.open(plans.records[0]["id"])
        plan.set(amount=DUES, period="yearly", date_start=f"{TODAY.year}-01-01")
        plan.save()
        run = treasurer.menu("Fraternidad / Tesorería / Emitir cuotas").new()
        run.set(date_from=f"{TODAY.year}-01-01")
        run.set(date_to=f"{TODAY.year}-12-31")
        run.press("action_prepare")
        proposed = run.values["member_count"]
        run.press("action_issue")
        check(run.values["state"] == "done" and run.values["invoice_count"] == proposed, "no salió una factura por miembro")
        self.run_id = run.id
        return f"{proposed} facturas, {money(run.values['amount_total'])}"

    def _invoice_of(self, name):
        treasurer = self.people["treasurer"]
        run = treasurer.menu("Fraternidad / Tesorería / Emitir cuotas").open(self.run_id)
        invoices = run.press("action_open_invoices")
        partner = [row for row in invoices.records if name in str(row.get("invoice_partner_display_name") or row.get("partner_id"))]
        check(len(partner) == 1, f"{len(partner)} facturas de {name}")
        return invoices.open(partner[0]["id"])

    def step_payments(self):
        """Tesorero: apunta un cobro en efectivo y otro parcial"""
        results = []
        for number_, amount in (("FC-0102", DUES), ("FC-0103", 50.0)):
            name = self.member("treasurer", number=number_)["member_name"]
            invoice = self._invoice_of(name)
            wizard = invoice.press("action_register_payment")
            wizard.set(journal_id="Caja")
            wizard.set(amount=amount)
            wizard.press("action_create_payments")
            pending, _status = self.balance(name)
            results.append(money(pending))
        check(results == [money(0), money(DUES - 50)], f"pendiente: {results}")
        return f"queda pendiente {results[0]} y {results[1]}"

    def step_statement(self):
        """Tesorero: importa un extracto inventado y concilia"""
        treasurer = self.people["treasurer"]
        first = self._invoice_of(self.member("treasurer", number="FC-0104")["member_name"])
        reference = first.values.get("payment_reference") or first.values["name"]
        second = self.member("treasurer", number="FC-0105")["member_name"]
        invoice = self._invoice_of(second)
        book = Workbook()
        sheet = book.active
        sheet.append(["Fecha", "Concepto", "Importe", "Saldo"])
        sheet.append([datetime.combine(TODAY, datetime.min.time()), reference, DUES, 1120.0])
        sheet.append([datetime.combine(TODAY, datetime.min.time()), "TRANSFERENCIA SIN REFERENCIA", DUES, 1240.0])
        sheet.append([datetime.combine(TODAY, datetime.min.time()), "COMISION DE MANTENIMIENTO", -3.5, 1236.5])
        stream = io.BytesIO()
        book.save(stream)
        wizard = treasurer.menu("Fraternidad / Tesorería / Banco y libros / Importar extracto bancario")
        wizard.set_file("statement_file", "extracto.xlsx", base64.b64encode(stream.getvalue()).decode())
        wizard.press("import_file_button")
        lines = treasurer.menu("Fraternidad / Tesorería / Banco y libros / Conciliar banco").show(domain=[])
        check(len(lines.records) == 3, f"{len(lines.records)} líneas en el extracto")
        pending = lines.show(domain=[("is_reconciled", "=", False)])
        by_text = {row["payment_ref"]: row["id"] for row in pending.records}
        automatic = [text for text in (reference,) if text not in by_text]
        # One line with an invoice, as the screen does: choose it and validate.
        for text, target in ((reference, first), ("TRANSFERENCIA SIN REFERENCIA", invoice)):
            if text in by_text:
                self._reconcile(by_text[text], target)
        for name in (second, self.member("treasurer", number="FC-0104")["member_name"]):
            check(self.balance(name)[0] == 0, f"{name} sigue debiendo")
        left = lines.show(domain=[("is_reconciled", "=", False)])
        check(len(left.records) == 1, f"quedan {len(left.records)} líneas")
        return f"{len(automatic)} casada sola por su referencia ({reference}) y {2 - len(automatic)} a mano; queda la comisión del banco"

    def _reconcile(self, line_id, invoice):
        treasurer = self.people["treasurer"]
        action = {
            "type": "ir.actions.act_window",
            "res_model": "account.bank.statement.line",
            "views": [[self.reconcile_view(), "form"]],
            "context": {},
            "domain": [],
        }
        lines = treasurer.call(
            "account.move.line", "search",
            [("move_id", "=", invoice.id), ("account_type", "=", "asset_receivable"), ("reconciled", "=", False)],
        )  # fmt: skip
        form = Form(treasurer, action, line_id)
        form.set(add_account_move_line_id=lines[0])
        form.press("reconcile_bank_line")

    def reconcile_view(self):
        """The kanban of the menu names the form that opens each line."""
        return self.people["treasurer"].call(
            "account.bank.statement.line", "get_views", [[False, "form"]],
            context={"view_ref": "account_reconcile_oca.bank_statement_line_form_reconcile_view",
                     "form_view_ref": "account_reconcile_oca.bank_statement_line_form_reconcile_view"},
        )["views"]["form"]["id"]  # fmt: skip

    def step_reminder(self):
        """Tesorero: recordatorio a quien debe"""
        treasurer = self.people["treasurer"]
        row = self.member("treasurer", number="FC-0106")
        since = len(self.mailbox)
        screen = treasurer.menu("Fraternidad / Tesorería / Saldos de los miembros").show(domain=[("id", "=", row["id"])])
        answer = screen.press("action_send_dues_reminder", [screen.records[0]["id"]])
        mail = self.mailbox.wait("socio6@correo.example", since=since)
        again = screen.press("action_send_dues_reminder", [screen.records[0]["id"]])
        check(again["params"]["type"] == "warning", "se envió dos veces")
        pending, status = self.balance(row["member_name"])
        check(pending == DUES + 45.5 and status == "debt", f"debe {pending}, {status}")
        return f"“{answer['params']['message']}” El correo se titula “{mail.subject}”. Debe {money(pending)}, con la deuda anterior"

    def step_report(self):
        """Informe del tesorero, y factura en PDF"""
        treasurer = self.people["treasurer"]
        report = treasurer.menu("Fraternidad / Tesorería / Informe del tesorero")
        report.set(date_from=f"{TODAY.year}-01-01")
        action = report.press("action_print")
        self.save("informe_tesorero.pdf", report.print(action))
        text = re.sub(r"<[^>]+>", " ", report.values["content"])
        check(money(2 * DUES + DUES + 50).split()[0] in text, "el informe no enseña lo cobrado")
        read = self.people["presiding"].menu("Fraternidad / Tesorería / Informe del tesorero")
        check(read.values["content"], "quien preside no ve el informe")
        return "PDF hecho; quien preside también lo ve"

    # Meeting -------------------------------------------------------------------------

    def step_portal_open(self):
        """Secretario: abre el portal a los miembros"""
        secretary = self.people["secretary"]
        members = secretary.menu("Fraternidad / Miembros / Miembros")
        since = len(self.mailbox)
        ids = [row["id"] for row in members.records]
        summary = members.press("action_portal_open", ids)
        opened = summary["res_id"]
        texts = secretary.call(summary["res_model"], "read", [opened], ["opened", "problems"])[0]
        login = "socio1@correo.example"
        self.accept_invitation(login, since)
        self.people["member"] = self.person(login)
        self.accept_invitation("nicanor@correo.example", since)
        return f"{texts['opened']} invitaciones{'; ' + texts['problems'] if texts['problems'] else ''}"

    def _period(self, begin):
        end = begin + timedelta(hours=2)
        return {"date_begin": begin.strftime("%Y-%m-%d %H:%M:%S"), "date_end": end.strftime("%Y-%m-%d %H:%M:%S")}

    def step_meeting(self):
        """Secretario: convoca una reunión, con un punto reservado"""
        secretary = self.people["secretary"]
        begin = datetime.now(timezone.utc).replace(tzinfo=None) + timedelta(seconds=45)
        self.meeting_begins = begin
        meeting = secretary.menu("Fraternidad / Reuniones / Reuniones").new()
        meeting.set(meeting_type_id="Tenida ordinaria", **self._period(begin))
        meeting.set(has_dinner=True)
        meeting.add_line("part_ids", name="Lectura del acta anterior")
        meeting.add_line("part_ids", name="Presupuesto del año", content="<p>Propuesta del tesorero.</p>")
        meeting.add_line("part_ids", name="Asunto de la cámara tercera", degree_id="Maestro")
        since = len(self.mailbox)
        meeting.press("action_summon")
        self.meeting_id = meeting.id
        self.mailbox.wait("socio1@correo.example", since=since)
        action = meeting.press("action_print_summons")
        self.save("convocatoria.pdf", meeting.print(action))
        return f"{meeting.values['summoned_count']} convocados, aviso neutro por correo y una hoja por miembro en PDF"

    # Member ---------------------------------------------------------------------------

    def step_member(self):
        """Miembro: entra en el portal y ve lo suyo"""
        member = self.people["member"]
        home = member.page("/my")
        self.save("portal_inicio.html", home)
        for address in ("/my/fraternity", "/my/fraternity/meetings", "/my/fraternity/documents", "/my/invoices"):
            check(home.xpath(f"//a[starts-with(@href, '{address}')]"), f"la portada no enlaza {address}")
        page = member.page("/my/fraternity")
        self.save("portal_afiliacion.html", page)
        text = page.text_content()
        for word in (LODGE, "FC-0101", "Aprendiz", "Compañero"):
            check(word in text, f"la página no dice {word}")
        card = member.page("/my/fraternity/card")
        self.save("portal_carnet.html", card)
        check(card.xpath("//img[starts-with(@src, 'data:image/svg')]"), "el carnet no tiene código")
        invoices = member.page("/my/invoices")
        self.save("portal_facturas.html", invoices)
        links = invoices.xpath("//a[contains(@href, '/my/invoices/')]/@href")
        check(links, "no ve su factura")
        invoice = member.page(links[0])
        self.save("portal_factura.html", invoice)
        pdf = member.get(links[0].split("?")[0] + "?report_type=pdf&download=true").content
        check(pdf.startswith(b"%PDF"), "la factura no es un PDF")
        self.save("factura.pdf", pdf)
        return "afiliación, carnet con código y factura en PDF"

    def step_answer(self):
        """Miembro: responde a la convocatoria"""
        member = self.people["member"]
        page = member.page("/my/fraternity/meetings")
        self.save("portal_reuniones.html", page)
        page = member.page(f"/my/fraternity/meetings/{self.meeting_id}")
        self.save("portal_reunion.html", page)
        text = page.text_content()
        check("Presupuesto del año" in text, "no ve el orden del día")
        check("cámara tercera" not in text and "Maestro" not in text, "ve un punto reservado a Maestro")
        page = member.submit(page, "/answer", answer="attend", dinner="1")
        check("Asistirás" in page.text_content() or "Asistirá" in page.text_content(), "la respuesta no queda")
        meeting = self.people["secretary"].menu("Fraternidad / Reuniones / Reuniones").open(self.meeting_id)
        check((meeting.values["coming_count"], meeting.values["dinner_count"]) == (1, 1), "el secretario no ve la respuesta")
        return "confirma con cena; no ve el punto reservado a Maestro"

    def step_document(self):
        """Secretario publica un documento, quien preside lo ve y el miembro acusa recibo"""
        secretary = self.people["secretary"]
        document = secretary.menu("Fraternidad / Biblioteca / Documentos").new()
        document.set(name="Normas de uso del local", category_id=self._first_category(document), needs_ack=True, summary="Horarios y llaves.")
        document.save()
        file_id = secretary.call(
            "ir.attachment", "create", [{"name": "normas.txt", "datas": base64.b64encode(b"Cerrar al salir.").decode()}]
        )[0]
        document.set(attachment_ids=[file_id])
        since = len(self.mailbox)
        document.press("action_publish")
        mail = self.mailbox.wait("socio1@correo.example", since=since)
        member = self.people["member"]
        page = member.page("/my/fraternity/documents")
        self.save("portal_documentos.html", page)
        link = page.xpath("//a[contains(., 'Normas de uso')]/@href")
        check(link, "el miembro no ve el documento")
        page = member.page(link[0])
        self.save("portal_documento.html", page)
        content = member.get(page.xpath("//a[contains(@href, '/file/')]/@href")[0]).content
        check(content == b"Cerrar al salir.", "el archivo no es el mismo")
        page = member.submit(page, "/acknowledge")
        document.load(document.id)
        check(document.values.get("read_count") == 1, "el acuse no llega al secretario")
        return f"aviso “{mail.subject}”, lo descarga y acusa recibo"

    def _first_category(self, form):
        found = form.client.call(form.fields()["category_id"]["relation"], "web_name_search", "", {"display_name": {}}, domain=[], limit=8)
        return found[0]["id"]

    # Minutes ----------------------------------------------------------------------------

    def step_attendance(self):
        """Secretario: pasa lista, cierra la asistencia y escribe el acta"""
        secretary = self.people["secretary"]
        left = (self.meeting_begins - datetime.now(timezone.utc).replace(tzinfo=None)).total_seconds()
        if left > 0:
            time.sleep(left + 1)
        meeting = secretary.menu("Fraternidad / Reuniones / Reuniones").open(self.meeting_id)
        for row in list(meeting.values["member_registration_ids"])[:9]:
            meeting.press_line("member_registration_ids", row["id"], "action_set_done")
        meeting.add_line("visitor_registration_ids", name="Visitante Inventado", visitor_body="Otra logia", visitor_checked=True)
        meeting.save()
        meeting.press("action_held")
        check(meeting.values["quorum_reached"], "no hay quórum")
        minutes = meeting.press("action_prepare_minutes")
        check(len(minutes.records) == 2, f"{len(minutes.records)} actas preparadas")
        self.minutes = [row["id"] for row in minutes.records]
        for position, minutes_id in enumerate(self.minutes, start=1):
            form = minutes.open(minutes_id)
            form.set(number=f"{position}/{TODAY.year}", content=(form.values["content"] or "") + "<p>Texto inventado.</p>")
            form.press("action_read")
        return f"{meeting.values['present_count']} presentes y {meeting.values['visitor_count']} visitante, con quórum; un acta general y otra de Maestro"

    def step_minutes(self):
        """El acta se aprueba en otra reunión y la firman secretario y quien preside"""
        secretary = self.people["secretary"]
        begin = datetime.now(timezone.utc).replace(tzinfo=None) + timedelta(days=15)
        following = secretary.menu("Fraternidad / Reuniones / Reuniones").new()
        following.set(meeting_type_id="Tenida ordinaria", **self._period(begin))
        following.add_line("part_ids", name="Aprobación del acta")
        following.press("action_summon")
        for minutes_id in self.minutes:
            form = secretary.menu("Fraternidad / Reuniones / Actas").open(minutes_id)
            form.set(approved_event_id=following.id)
            form.press("action_approve")
            form.press("action_sign")
            other = self.people["presiding"].menu("Fraternidad / Reuniones / Actas").open(minutes_id)
            other.press("action_sign")
            check(other.values["state"] == "signed" and not other.values["altered"], "el acta no queda firmada")
        page = self.people["member"].page(f"/my/fraternity/meetings/{self.meeting_id}")
        links = page.xpath("//a[contains(@href, '/my/fraternity/minutes/')]/@href")
        check(len(links) == 1, f"el miembro ve {len(links)} actas, y le corresponde una")
        self.save("portal_acta.html", self.people["member"].page(links[0]))
        return "dos actas firmadas; el miembro solo lee la general"

    # Changes -------------------------------------------------------------------------------

    def step_menus(self):
        """Todos los menús de cada acceso se abren sin error"""
        problems = []

        def walk(role):
            client = self.people[role]
            menus = client.load_menus()
            self.save(f"menus_{role}.txt", "\n".join(menus).encode())
            for path, action in menus.items():
                try:
                    client.check_menu(path, action)
                except Problem as error:
                    problems.append(f"{role}: {path}: {error}")
            return f"{role} {len(menus)}"

        with ThreadPoolExecutor() as pool:
            counts = list(pool.map(walk, self.roles))
        if problems:
            raise Problem("\n    " + "\n    ".join(problems))
        return ", ".join(counts)

    def step_succession(self):
        """Relevo del secretario: el anterior deja de entrar"""
        secretary = self.people["secretary"]
        successor = self.member("secretary", number="FC-0106")
        old_password, mailbox = self.passwords[OFFICES["secretary"][1]], OFFICES["secretary"][1]
        term = secretary.menu("Fraternidad / Registro / Oficiales").new()
        term.set(membership_id=successor["id"], office_id="Secretario")
        term.save()
        since = len(self.mailbox)
        try:
            term.press("action_install")
        except Problem:
            pass  # the button closes the session of whoever presses it
        try:
            secretary.menu("Fraternidad / Miembros / Miembros")
        except (Problem, ValueError):
            pass
        else:
            raise Problem("la sesión del anterior sigue abierta")
        try:
            Client(self.server.url, self.mailbox).sign_in(mailbox, old_password, code_by_email=True)
        except Problem as error:
            refusal = str(error).split(": ", 1)[-1]
        else:
            raise Problem("la contraseña del anterior sigue valiendo")
        self.accept_invitation(mailbox, since)
        self.people["secretary"] = self.person(mailbox)
        officers = self.people["secretary"].menu("Fraternidad / Registro / Oficiales")
        check(any(row["state"] == "active" and row["membership_id"]["id"] == successor["id"] for row in officers.records), "no consta el relevo")
        return f"al anterior se le corta la sesión y su contraseña no entra ({refusal}); el nuevo elige la suya"

    def step_leaves(self):
        """Un miembro se va debiendo dinero"""
        member = self.open_member("secretary", number="FC-0110")
        name = member.label("member_id")
        movement = member.press("action_new_movement")
        movement.set(type_id="Baja voluntaria")
        try:
            movement.press("action_confirm")
        except Problem as error:
            refusal = str(error).split(": ", 1)[-1]
        else:
            raise Problem("se va con deuda y nadie lo dice")
        movement = member.press("action_new_movement")
        movement.set(type_id="Baja por impago", reason="Cuota sin pagar")
        movement.press("action_confirm")
        member.load(member.id)
        check(member.values["state"] == "ended", f"queda {member.values['state']}")
        pending, _status = self.balance(name)
        check(pending == DUES, f"su deuda es {pending}")
        try:
            page = self.person("socio10@correo.example")
        except (Problem, KeyError):
            page = None
        check(page is None, "sigue entrando en el portal")
        self.debtor = "FC-0110"
        return f"la baja voluntaria se rechaza ({refusal}); la baja por impago vale y siguen constando {money(pending)}"

    def step_mails(self):
        """Ningún correo nombra la logia, la orden ni un grado"""
        pattern = re.compile("|".join(rf"(?<!\w){re.escape(word)}s?(?!\w)" for word in self.reserved), re.IGNORECASE)
        bad = []
        # The test of the connection sends one without anything.
        mails = [mail for mail in self.mailbox.mails if mail.raw.strip()]
        for position, mail in enumerate(mails, start=1):
            self.save(f"correo_{position:03}.eml", mail.raw)
            if found := pattern.search(mail.everything):
                bad.append(f"“{mail.subject}” a {mail.recipients}: {found.group()}")
            if mail.files:
                bad.append(f"“{mail.subject}” lleva archivos: {mail.files}")
            if "example.com" not in mail.sender or "odoobot" in mail.sender.lower():
                bad.append(f"“{mail.subject}” sale de {mail.sender}")
        check(not bad, "\n    " + "\n    ".join(dict.fromkeys(bad)))
        senders = sorted({mail.sender for mail in mails})
        subjects = sorted({mail.subject for mail in mails})
        return f"{len(mails)} correos; remitentes: {', '.join(senders)}; asuntos: {', '.join(subjects)}"

    # Copy ------------------------------------------------------------------------------------

    MODELS = {
        "treasurer": ("fraternity.membership", "fraternity.dues.charge", "account.move", "account.payment", "account.bank.statement.line"),
        "secretary": ("fraternity.member", "fraternity.movement", "fraternity.degree.award", "fraternity.office.term", "event.registration", "fraternity.minutes", "fraternity.document", "fraternity.document.receipt"),
    }  # fmt: skip

    def _picture(self, people):
        counts = {model: people[role].call(model, "search_count", []) for role, models in self.MODELS.items() for model in models}
        rows = people["treasurer"].call("fraternity.membership", "search_read", [], ["number", "dues_balance"], order="number", context={"active_test": False})
        return counts, {row["number"]: row["dues_balance"] for row in rows}

    def step_copy(self):
        """Copia de seguridad cifrada y restauración en otra base"""
        before = self._picture(self.people)
        what_he_sees = "string(//div[@name='membership'])"
        page = self.people["member"].page("/my/fraternity").xpath(what_he_sees).split()
        with tempfile.TemporaryDirectory() as folder:
            password = Path(folder) / "clave"
            password.write_text(secrets.token_urlsafe(24))
            self.server.backup(f"{folder}/copias", str(password))
            [copy] = Path(folder, "copias").iterdir()
            size = copy.stat().st_size
            self.other = self.server.restore(str(copy), str(password))
        self.other.start()
        people = {}
        for role in ("secretary", "treasurer"):
            login = OFFICES[role][1]
            people[role] = Client(self.other.url)
            people[role].sign_in(login, self.passwords[login])
        after = self._picture(people)
        check(before == after, f"no coincide: {before[0]} y {after[0]}")
        member = Client(self.other.url)
        member.sign_in("socio1@correo.example", self.passwords["socio1@correo.example"])
        check(page and member.page("/my/fraternity").xpath(what_he_sees).split() == page, "el miembro ve otra cosa")
        pdf = member.page("/my/fraternity/documents").xpath("//a[contains(., 'Normas de uso')]/@href")
        link = member.page(pdf[0]).xpath("//a[contains(@href, '/file/')]/@href")[0]
        check(member.get(link).content == b"Cerrar al salir.", "falta un archivo adjunto")
        return (
            f"copia cifrada de {size / 1e6:.1f} MB; {sum(after[0].values())} registros de {len(after[0])} modelos y los saldos de "
            f"{len(after[1])} miembros son iguales (el que se fue debe {money(after[1][self.debtor])}); se abre un archivo adjunto"
        )

    # -----------------------------------------------------------------------------------------

    def save(self, name, content):
        if not self.out:
            return
        if not isinstance(content, bytes):
            from lxml import html  # noqa: PLC0415

            content = html.tostring(content, encoding="utf-8", doctype="<!DOCTYPE html>")
        (self.out / name).write_bytes(content)

    STEPS = (
        "mail_server", "two_factor", "bodies", "treasury", "first_officers", "import", "candidate", "degree", "dues",
        "payments", "statement", "reminder", "report", "portal_open", "meeting", "member", "answer", "document",
        "attendance", "minutes", "succession", "leaves", "mails", "menus", "copy",
    )  # fmt: skip

    def run(self):
        start = time.monotonic()
        self.other = None
        for index, name in enumerate(self.STEPS, start=1):
            step = getattr(self, f"step_{name}")
            began = time.monotonic()
            print(f"{index:2}. {step.__doc__.strip()}", flush=True)
            try:
                result = step()
            except Exception as error:  # noqa: BLE001 - whatever it is, it is reported here
                print(f"    FALLO: {error}")
                if trace := getattr(error, "trace", ""):
                    print("\n".join(trace.splitlines()[-24:]))
                elif not isinstance(error, Problem):
                    traceback.print_exc()
                return False
            print(f"    Bien ({time.monotonic() - began:.0f} s): {result}", flush=True)
        errors = self.server.errors()
        if errors:
            print(f"FALLO: el servidor escribió {len(errors)} errores en su registro:")
            print("\n".join(errors[:10]))
            return False
        print(f"\nTodo bien en {time.monotonic() - start:.0f} s.")
        return True


def main(kind=Trial, description=__doc__):
    parser = argparse.ArgumentParser(description=description, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--template", help="database with the modules already installed")
    parser.add_argument("--template-data", help="filestore/ folder of that database")
    parser.add_argument("--docker", help="docker/ folder of an installation for tests")
    parser.add_argument("--restore-into", help="docker/ folder of the one that receives the copy")
    parser.add_argument("--out", type=Path, help="folder for the PDF and the pages")
    parser.add_argument("--keep", action="store_true", help="do not delete the databases")
    options = parser.parse_args()
    if options.out:
        options.out.mkdir(parents=True, exist_ok=True)
    server = DockerServer(options.docker, options.restore_into) if options.docker else SourceServer(keep=options.keep)
    trial = kind(server, options.out)
    good = False
    try:
        began = time.monotonic()
        login, password = server.install(kind.modules, template=options.template, template_data=options.template_data)
        server.start()
        print(f"Instalación lista en {time.monotonic() - began:.0f} s: {server.url}", flush=True)
        trial.admin_login = login
        trial.passwords[login] = password
        trial.people["admin"] = Client(server.url, trial.mailbox)
        trial.people["admin"].sign_in(login, password)
        good = trial.run()
    finally:
        for item in (server, getattr(trial, "other", None)):
            if item:
                item.remove()
    return 0 if good else 1


if __name__ == "__main__":
    sys.exit(main())
