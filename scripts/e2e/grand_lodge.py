#!/usr/bin/env python3
"""Some months of an invented Grand Lodge, done as its officers would do it.

    scripts/e2e/grand_lodge.py                      Odoo from its source
    scripts/e2e/grand_lodge.py --template tpl_all   the same, from a database
                                                    with the modules installed
    ADMIN_PASSWORD=... scripts/e2e/grand_lodge.py --docker <folder>/docker
                                                    an installation made with
                                                    docker/install.sh fraternity_grand_oca

The Grand Lodge, a provincial one and three lodges, with the officers of each
one. Like first_lodge.py, each person signs in with a password and a code and
only uses what is on the screen. Everybody here is invented.

It does not replace the pilot of the plan, which only real people can do.
"""

import csv
import io
import re
import secrets
import sys
import time
import zipfile
from datetime import date, datetime, timedelta, timezone

from dateutil.relativedelta import relativedelta
from first_lodge import MODULES, NAMES, SURNAMES, TODAY, Trial, check, main, money
from webclient import Client, Form, Problem

GRAND = "Gran Logia de Isla Clara"
GRAND_COMPANY = "Asociación Isla Clara"
PROVINCE = "Gran Logia Provincial de Levante"
ORIGIN = "Gran Oriente de Costa Brumosa"
IBAN = "ES9121000418450200051332"
MONTH = TODAY.replace(day=1)
# Office, mailbox that works, mailbox that reads the lodges, holder and number.
GRAND_OFFICERS = {
    "master": ("Gran Maestro", "direccion@example.com", "direccion.lectura@example.com", "Leandro Abeto Prado", "GL-0001"),
    "gsecretary": ("Gran Secretario", "oficina@example.com", "oficina.lectura@example.com", "Marcelo Cedro Llano", "GL-0002"),
    "gtreasurer": ("Gran Tesorero", "cuentas@example.com", "cuentas.lectura@example.com", "Nazario Fresno Vega", "GL-0003"),
}
# key: name, number, prefix of the member numbers, members of its list.
LODGES = {
    "7": ("Puente de Cristal", "CR", 12),
    "8": ("Luz de Enero", "EN", 10),
    "9": ("Fuente Serena", "SE", 1),
}
OFFICES = {"presiding": "Venerable Maestro", "secretary": "Secretario", "treasurer": "Tesorero"}
FULL, SENIOR = 10.0, 0.0
SHARED = "CR-0101"  # belongs to the lodges 7 and 8


def mailbox(role, lodge):
    return f"{ {'presiding': 'presidencia', 'secretary': 'secretaria', 'treasurer': 'tesoreria'}[role] }.{lodge}@example.com"


def person_name(seed):
    return f"{NAMES[seed % 10]} {SURNAMES[(seed * 3 + seed // 10) % 10]} {SURNAMES[(seed * 7 + 1 + seed // 10) % 10]}"


class GrandTrial(Trial):
    reserved = (
        GRAND, GRAND_COMPANY, PROVINCE, ORIGIN, *(name for name, _prefix, _count in LODGES.values()),
        "Logia", "Oriente", "Obediencia", "Masonería", "Masón", "Aprendiz", "Compañero", "Venerable", "Gran Maestro",
        "Gran Secretario", "Gran Tesorero", "Tenida", "Taller",
    )  # fmt: skip
    modules = f"{MODULES},fraternity_return,fraternity_grand,fraternity_grand_oca"
    roles = (
        "admin", "master", "gsecretary", "gtreasurer", "master_reads", "gsecretary_reads", "gtreasurer_reads",
        "province", "province_reads", "secretary_7", "treasurer_7", "presiding_7", "secretary_8", "treasurer_8", "presiding_8",
    )  # fmt: skip

    # Help --------------------------------------------------------------------

    def choose_all(self, role):
        """The selector of companies, with every one marked and the own one first."""
        client = self.people[role]
        client._start()
        client.choose_companies(*client.companies.values())
        return client

    def refused(self, action, *args, **kwargs):
        """The text of the window that stops somebody."""
        try:
            action(*args, **kwargs)
        except ValueError:
            return "la sesión se ha cerrado"
        except Problem as error:
            text = str(error).split(": ", 1)[-1].replace("\n", " ")
            text = re.sub(r"the button \w+ is (hidden now|not .*)", "no tiene el botón", text)
            return re.sub(r"the field \w+ is required", "es obligatorio", text)
        raise Problem("el programa lo ha dejado hacer")

    def tasks(self, role):
        """What the clock of the top bar and its list say."""
        client = self.people[role]
        activities = client.call("mail.activity", "search_read", [("user_id", "=", client.uid)], ["summary", "note"])
        return [f"{row['summary']} {re.sub(r'<[^>]+>', '', row['note'] or '')}" for row in activities]

    def add_officer(self, form, office, name, number, email, since="2025-01-15"):
        form.set(name=name, email=email, number=number, date_joined="2012-03-01")
        for line, day in zip(form.values["degree_line_ids"], ("2012-03-01", "2013-03-01", "2014-03-01"), strict=True):
            form.edit_line("degree_line_ids", line.get("id") or line["_new"], date=day)
        form.set(office_id=office)
        form.set(office_date=since)
        return form.press("action_add")

    def send_request(self, form):
        form.press("action_send")
        check(form.values["state"] == "sent", f"la solicitud queda {form.values['state']}")
        return form.id

    def answer(self, role, request_id, decision, **values):
        screen = self.people[role].menu("Fraternidad / Cuerpo superior / Solicitudes")
        check(request_id in [row["id"] for row in screen.records], "la solicitud no está en la lista de quien contesta")
        form = screen.open(request_id)
        wizard = form.press(f"action_{decision}")
        if values:
            wizard.set(**values)
        wizard.press("action_answer")
        form.load(request_id)
        return form

    # Setting up -----------------------------------------------------------------

    def step_grand_lodge(self):
        """Quien administra: la compañía, la Gran Logia y su tesorería"""
        admin = self.people["admin"]
        company = admin.menu("Ajustes / Usuarios y compañías / Compañías").new()
        company.set(name=GRAND_COMPANY, country_id="España")
        company.save()
        admin.choose_companies(GRAND_COMPANY)
        grand = admin.menu("Fraternidad / Cuerpos").new()
        grand.set(name=GRAND, type_id="Gran Logia", company_id=GRAND_COMPANY, date_founded="1985-04-10")
        grand.set(member_number_mode="manual")
        grand.save()
        self.grand_id = grand.id
        wizard = grand.press("action_setup_treasury")
        wizard.set(chart_template="es_assec", acc_number=IBAN)
        wizard.press("action_setup")
        return "compañía española con plan de entidades sin fines lucrativos"

    def step_grand_officers(self):
        """Quien administra: los tres primeros cargos, con dos accesos cada uno"""
        admin = self.people["admin"]
        for office, _works, _reads, name, number in GRAND_OFFICERS.values():
            form = admin.menu("Fraternidad / Configuración / Añadir un primer cargo")
            form.set(kind="direct")
            self.add_officer(form, office, name, number, f"{number.lower()}@correo.example")
        grand = admin.menu("Fraternidad / Cuerpos").open(self.grand_id)
        for office, works, reads, _name, _number in GRAND_OFFICERS.values():
            grand.add_line("access_ids", office_id=office, login=works, kind="working")
            grand.add_line("access_ids", office_id=office, login=reads, kind="supervision")
        grand.save()
        since = len(self.mailbox)
        for row in list(grand.values["access_ids"]):
            grand.press_line("access_ids", row["id"], "action_open")
        grand.load(grand.id)
        check(grand.values["answers_requests"], "las solicitudes no se contestan aquí")
        for role, (_office, works, reads, _name, _number) in GRAND_OFFICERS.items():
            for key, login in ((role, works), (f"{role}_reads", reads)):
                self.accept_invitation(login, since)
                self.people[key] = self.person(login)
        return "seis invitaciones; cada persona trabaja con un acceso y lee las logias con el otro"

    def step_rules(self):
        """Gran Tesorero y Gran Secretario: tarifas, cuotas de una logia nueva, diploma y obediencias"""
        treasurer, secretary = self.people["gtreasurer"], self.people["gsecretary"]
        base = "Fraternidad / Cuerpo superior / Reglas de la jurisdicción"
        for values in (
            {"name": "Más de 50 años", "amount": SENIOR, "min_years": 50},
            {"name": "Miembros", "amount": FULL},
        ):
            treasurer.menu(f"{base} / Tarifas de capitación").add_row(date_from=str(MONTH - relativedelta(years=1)), **values)
        for values in (
            {"name": "Cuota propia", "amount": 20.0, "payee": "body"},
            {"name": "Cuota general", "amount": FULL, "payee": "superior"},
        ):
            treasurer.menu(f"{base} / Cuotas de una logia nueva").add_row(period="monthly", **values)
        diploma = secretary.menu(f"{base} / Tipos de diploma").new()
        diploma.set(name="Diploma de grado", signers="Gran Maestro, Gran Secretario")
        diploma.set(degree_ids=[diploma.search("degree_ids", degree) for degree in ("Aprendiz", "Compañero", "Maestro")])
        diploma.save()
        known = secretary.menu(f"{base} / Obediencias reconocidas").new()
        known.set(name="Gran Logia de Bahía Quieta", country_id="Portugal", state="recognized", date_verified=str(TODAY))
        known.save()
        grand = secretary.menu("Fraternidad / Cuerpos").open(self.grand_id)
        grand.set(debt_months=3)
        grand.set(capita_auto="prepare")
        grand.save()
        return f"capitación de {money(FULL)} al mes, con más de cincuenta años exentos; tres meses de deuda paran las solicitudes"

    def step_charters(self):
        """Gran Secretario: una provincia y tres logias, con el asistente"""
        secretary = self.people["gsecretary"]
        charters = secretary.menu("Fraternidad / Cuerpo superior / Cartas patentes")
        began = time.monotonic()
        province = charters.new()
        province.set(name=PROVINCE, reference="CP-1", type_id="Gran Logia Provincial")
        province.set(number="P1", secretary_login="levante@example.com", supervision_login="levante.lectura@example.com")
        check(province.values["chart_template"] == "es_assec", f"propone el plan {province.values['chart_template']}")
        body = province.press("action_create_body")
        took = time.monotonic() - began
        self.charters = {"P1": province.id}
        self.bodies = {"P1": body.id}
        for index, (number, (name, _prefix, _count)) in enumerate(LODGES.items(), start=2):
            charter = charters.new()
            charter.set(name=name, number=number, reference=f"CP-{index}", type_id="Logia", meeting_place=f"Calle del Vidrio, {number}")
            if number == "9":
                charter.set(parent_id=PROVINCE)
            charter.set(**{f"{role}_login": mailbox(role, number) for role in OFFICES})
            charter.save()
            self.charters[number] = charter.id
        began = time.monotonic()
        charters.show(domain=[("state", "=", "draft")])
        charters.press("action_queue", [row["id"] for row in charters.records])
        while time.monotonic() - began < 150:
            charters.show(domain=[])
            states = {row["reference"]: row["state"] for row in charters.records}
            if set(states.values()) == {"done"}:
                break
            check("failed" not in states.values(), f"una carta ha fallado: {states}")
            time.sleep(2)
        else:
            raise Problem(f"la cola no termina: {states}")
        queue = time.monotonic() - began
        for number in LODGES:
            self.bodies[number] = charters.open(self.charters[number]).values["body_id"]
        check(len(secretary.companies) == 1, "quien crea la logia se queda con ella")
        return f"la provincia, con su botón, en {took:.0f} s; las tres logias, en la cola, en {queue:.0f} s"

    def step_first_officers(self):
        """Gran Secretario: los primeros oficiales de cada cuerpo, desde su carta patente"""
        secretary = self.people["gsecretary"]
        charters = secretary.menu("Fraternidad / Cuerpo superior / Cartas patentes")
        since = len(self.mailbox)
        seed = 40
        self.officers = {}
        for number, (_name, prefix, _count) in LODGES.items():
            for index, (role, office) in enumerate(OFFICES.items(), start=1):
                seed += 1
                wizard = charters.open(self.charters[number]).press("action_add_officer")
                code = f"{prefix}-000{index}"
                self.officers[role, number] = (person_name(seed), code)
                self.add_officer(wizard, office, person_name(seed), code, f"{code.lower()}@correo.example")
        wizard = charters.open(self.charters["P1"]).press("action_add_officer")
        self.add_officer(wizard, "Gran Secretario Provincial", "Octavio Haya Cumbre", "LE-0001", "le-0001@correo.example")
        # Once there are officers, the rest is theirs.
        wizard = charters.open(self.charters["7"]).press("action_add_officer")
        refusal = self.refused(self.add_officer, wizard, "Secretario", "Otro Nombre Inventado", "CR-0099", "otro@correo.example")
        for number in LODGES:
            for role in OFFICES:
                login = mailbox(role, number)
                self.accept_invitation(login, since)
                self.people[f"{role}_{number}"] = self.person(login)
        for role, login in (("province", "levante@example.com"), ("province_reads", "levante.lectura@example.com")):
            self.accept_invitation(login, since)
            self.people[role] = self.person(login)
        for role in ("master_reads", "gsecretary_reads", "gtreasurer_reads"):
            self.people[role]._start()
            check(len(self.people[role].companies) == 5, f"{role} lee {list(self.people[role].companies.values())}")
        check(len(self.people["province_reads"].companies) == 2, "la provincia no lee solo lo suyo")
        return f"once invitaciones; un segundo secretario no se puede ({refusal})"

    # Members ----------------------------------------------------------------------

    def step_lists(self):
        """Cada secretario carga su lista; uno es miembro de las dos"""
        texts = []
        self.lists = {}
        for number, (_name, prefix, count) in LODGES.items():
            rows = []
            for index in range(count):
                name = person_name(int(number) * 10 + index)
                joined = date(2008 + index, 1 + index, 10)
                rows.append(
                    {
                        "Nombre completo": name,
                        "Correo electrónico": f"{prefix.lower()}{index + 1}@correo.example",
                        "Matrícula": f"{prefix}-{index + 101:04}",
                        "Miembro desde": joined,
                        "Aprendiz": joined,
                        "Compañero": joined + relativedelta(years=1),
                        "Maestro": joined + relativedelta(years=2),
                    }
                )
            if number == "7":  # one more, exempt from the capitation
                rows[1].update({"Miembro desde": date(1970, 1, 10), "Aprendiz": date(1970, 1, 10), "Compañero": date(1971, 1, 10), "Maestro": date(1972, 1, 10)})
            if number == "8":
                rows.append(dict(self.lists["7"][0]))
            self.lists[number] = rows
            secretary = self.people[f"secretary_{number}"]
            form = secretary.menu("Fraternidad / Miembros / Importar una lista")
            template = secretary.get(form.press("action_download_template")["url"]).content
            form.set_file("file", "miembros.xlsx", self._fill_template(template, rows))
            form.press("action_check")
            check(not form.values["error_count"], f"errores: {form.values['line_ids']}")
            form.press("action_import")
            texts.append(f"{form.values['load_count']} en la {number}")
        waiting = self.people["secretary_8"].menu("Fraternidad / Miembros / Solicitudes de ingreso")
        check([row["state"] for row in waiting.records] == ["waiting"], "el miembro de las dos no espera")
        requests = self.people["gsecretary"].menu("Fraternidad / Cuerpo superior / Solicitudes")
        check(len(requests.records) == 1, f"el Gran Secretario ve {len(requests.records)} solicitudes")
        self.answer("gsecretary", requests.records[0]["id"], "grant", reference="GL 1")
        member = self.people["secretary_8"].menu("Fraternidad / Miembros / Miembros").find(number=SHARED)
        check(member["state"] == "active", "el miembro de las dos no queda activo")
        return f"{', '.join(texts)}; el que ya estaba en la 7 espera al Gran Secretario y entra solo cuando este lo concede"

    def step_candidate(self):
        """Candidato de la 7: se pide el registro, llega la matrícula y se inicia"""
        secretary = self.people["secretary_7"]
        form = secretary.menu("Fraternidad / Candidatos").new()
        form.set(name="Nicanor Tilo Azucena", email="nicanor@correo.example", phone="600 111 222", birth_date="1990-04-02", occupation="Vidriero")
        members = secretary.menu("Fraternidad / Miembros / Miembros")
        form.set(sponsor_ids=[members.find(number=code)["id"] for code in ("CR-0002", "CR-0003")])
        form.press("action_investigate")
        form.add_line("report_ids", investigator_id=members.find(number="CR-0002")["id"], favourable="yes", content="<p>Buena impresión.</p>")
        form.press("action_ballot")
        form.press("action_accept")
        form.set(admission_date=str(TODAY), admission_degree_id="Aprendiz")
        form.save()
        early = self.refused(form.press, "action_admit")
        form.load(form.id)
        check(not self._can_press(form, "action_open_number_wizard"), "el secretario aún puede apuntar una matrícula a mano")
        request_id = self.send_request(form.press("action_request_registration"))
        check(any("solicitud" in text for text in self.tasks("gsecretary")), "el Gran Secretario no recibe la tarea")
        answered = self.answer("gsecretary", request_id, "grant", number="CR-0200", note="Puede celebrarse la ceremonia.")
        check(answered.values["number_given"] == "CR-0200", "no consta la matrícula")
        form.load(form.id)
        check(form.values["number"] == "CR-0200", "la matrícula no llega al candidato")
        member = form.press("action_admit")
        check(member.values["state"] == "active", "no queda activo")
        self.candidate_id = form.id
        # Another one stays open, for whoever wants to look at the files.
        second = secretary.menu("Fraternidad / Candidatos").new()
        second.set(name="Primitivo Nogal Seco", email="primitivo@correo.example")
        second.press("action_investigate")
        self.open_candidate = second.id
        return f"antes de la respuesta no se puede ({early}); con la matrícula CR-0200 se inicia hoy"

    def step_affiliation(self):
        """La 8 recibe a alguien de otra obediencia: contesta el Gran Maestro"""
        form = self.people["secretary_8"].menu("Fraternidad / Miembros / Añadir un miembro que ya lo era")
        form.set(from_outside=True)
        form.set(type_id="Afiliación desde otra obediencia")
        form.set(origin_name=ORIGIN, name="Torcuato Sauce Marino", email="torcuato@correo.example", date_joined=str(TODAY))
        for line, day in zip(form.values["degree_line_ids"], ("2010-02-01", "2011-02-01", "2012-02-01"), strict=True):
            form.edit_line("degree_line_ids", line.get("id") or line["_new"], date=day)
        entry = form.press("action_add")
        check(entry.values["state"] == "waiting", f"queda {entry.values['state']}")
        request = entry.press("action_open_request")
        refused = self.refused(self.answer, "gsecretary", request.id, "grant", number="EN-0300")
        # The jurisdiction is not in the list yet.
        verify = self.refused(self.answer, "master", request.id, "grant", number="EN-0300")
        known = self.people["gsecretary"].menu("Fraternidad / Cuerpo superior / Reglas de la jurisdicción / Obediencias reconocidas").new()
        known.set(name=ORIGIN, state="recognized", date_verified=str(TODAY))
        known.save()
        self.answer("master", request.id, "grant", number="EN-0300", recognized_body_id=ORIGIN)
        member = self.people["secretary_8"].menu("Fraternidad / Miembros / Miembros").find(number="EN-0300")
        check(member["state"] == "active", "no queda activo")
        return f"el Gran Secretario no puede ({refused}); al Gran Maestro se le pide verificar el origen ({verify}); después entra con la matrícula EN-0300"

    def step_dispensation(self):
        """Un grado antes de plazo: dispensa del Gran Maestro, y diploma"""
        secretary = self.people["secretary_7"]
        members = secretary.menu("Fraternidad / Miembros / Miembros")
        wizard = members.open(members.find(number="CR-0200")["id"]).press("action_award_degree")
        wizard.set(degree_ids=[wizard.search("degree_ids", "Compañero")])
        awards = wizard.press("action_propose")
        award = awards.open(awards.records[0]["id"])
        missing = award.values["unmet_requirements"]
        check(missing, "no avisa del plazo")
        # Whoever presides approves it without looking at the warning.
        self.people["presiding_7"].menu("Fraternidad / Registro / Grados recibidos").open(award.id).press("action_approve")
        award.load(award.id)
        early = self.refused(award.press, "action_done")
        award.load(award.id)
        request = award.press("action_request_dispensation")
        request.set(reason="Se traslada al extranjero en enero.")
        request_id = self.send_request(request)
        self.answer("master", request_id, "refuse", note="Falta la fecha del viaje.")
        award.load(award.id)
        request = award.press("action_request_dispensation")
        request.set(reason="Se traslada al extranjero el 15 de enero.")
        self.answer("master", self.send_request(request), "grant", note="Concedida por el traslado.")
        award.load(award.id)
        award.press("action_done")
        diplomas = self.people["gsecretary"].menu("Fraternidad / Cuerpo superior / Diplomas")
        row = next(row for row in diplomas.records if row["member_name"].startswith("Nicanor") and row["degree_id"]["display_name"] == "Compañero")
        diploma = diplomas.open(row["id"])
        self.save("diploma.pdf", diploma.print(diploma.press("action_print")))
        diploma.press("action_deliver")
        self.diploma = diploma.values["number"]
        return f"sin dispensa no se registra ({early}); se deniega, se vuelve a pedir y con ella sale el diploma {self.diploma}, en PDF y entregado"

    def step_refusals(self):
        """Una solicitud denegada, un duplicado, y otra que pasa por la provincia"""
        secretary = self.people["secretary_8"]
        form = secretary.menu("Fraternidad / Cuerpo superior / Solicitudes").new()
        form.set(kind="date_place")
        form.set(date=str(TODAY + relativedelta(days=20)), reason="Celebrar la próxima reunión en otra ciudad.")
        request_id = self.send_request(form)
        silent = self.refused(self.answer, "gsecretary", request_id, "refuse")
        self.answer("gsecretary", request_id, "refuse", note="Falta el permiso del local.")
        form.load(request_id)
        check((form.values["state"], form.values["answer"]) == ("refused", "Falta el permiso del local."), "la logia no lee el motivo")
        check(any("respuesta" in text for text in self.tasks("secretary_8")), "la logia no recibe la tarea")
        # Duplicate of the diploma.
        form = self.people["secretary_7"].menu("Fraternidad / Cuerpo superior / Solicitudes").new()
        form.set(kind="duplicate")
        form.set(diploma_id=self.diploma, reason="Se ha mojado.")
        self.answer("gsecretary", self.send_request(form), "grant")
        copies = self.people["gsecretary"].menu("Fraternidad / Cuerpo superior / Diplomas").show(domain=[("duplicate_of_id", "!=", False)])
        check(len(copies.records) == 1, "no sale el duplicado")
        # Through the province.
        form = self.people["secretary_9"].menu("Fraternidad / Cuerpo superior / Solicitudes").new()
        form.set(reason="Usar el archivo de la provincia.")
        request_id = self.send_request(form)
        waits = self.people["gsecretary"].menu("Fraternidad / Cuerpo superior / Solicitudes").open(request_id)
        check(not self._can_press(waits, "action_grant"), "la Gran Logia contesta antes que la provincia")
        self.answer("province", request_id, "favourable", note="Sin inconveniente.")
        answered = self.answer("gsecretary", request_id, "grant")
        return f"denegar pide un motivo ({silent}) y la logia lo lee; duplicado {copies.records[0]['number']}; la de la 9 lleva la opinión «{answered.values['intermediate_note']}»"

    # Portal and library ----------------------------------------------------------------

    def step_portal(self):
        """Los secretarios abren el portal a sus miembros"""
        since = len(self.mailbox)
        for number in ("7", "8"):
            members = self.people[f"secretary_{number}"].menu("Fraternidad / Miembros / Miembros")
            members.press("action_portal_open", [row["id"] for row in members.records])
        for key, login in (("member_7", "cr3@correo.example"), ("member_8", "en3@correo.example"), ("both", "cr1@correo.example")):
            self.accept_invitation(login, since)
            self.people[key] = self.person(login)
        text = self.people["both"].page("/my/fraternity").text_content()
        check(LODGES["7"][0] in text and LODGES["8"][0] in text, "el miembro de las dos no ve sus dos logias")
        check(LODGES["8"][0] not in self.people["member_7"].page("/my/fraternity").text_content(), "un miembro ve otra logia")
        return "quien pertenece a dos logias entra con un solo usuario y ve las dos"

    def step_circular(self):
        """Circular del Gran Secretario: llega a las dos logias y a sus miembros, con acuse"""
        secretary = self.people["gsecretary"]
        document = secretary.menu("Fraternidad / Biblioteca / Documentos").new()
        document.set(name="Calendario del año próximo", audience="below", category_id=self._first_category(document), needs_ack=True, summary="Fechas de las asambleas.")
        document.save()
        since = len(self.mailbox)
        document.press("action_publish")
        reached = document.values["reached_count"]
        page = None
        for key, login in (("member_7", "cr3@correo.example"), ("member_8", "en3@correo.example"), ("both", "cr1@correo.example")):
            self.mailbox.wait(login, since=since)
            page = self.people[key].page("/my/fraternity/documents")
            link = page.xpath("//a[contains(., 'Calendario del año')]/@href")
            check(link, f"{key} no ve la circular")
            page = self.people[key].page(link[0])
            page = self.people[key].submit(page, "/acknowledge")
        self.save("portal_circular.html", page)
        sent = [mail for mail in self.mailbox.mails[since:] if "cr1@correo.example" in mail.recipients]
        check(len(sent) == 1, f"el miembro de las dos recibe {len(sent)} avisos")
        for number in ("7", "8"):
            own = self.people[f"secretary_{number}"].menu("Fraternidad / Biblioteca / Documentos").open(document.id)
            own.press("action_acknowledge")
        document.load(document.id)
        check(document.values["read_count"] == 4, f"leída por {document.values['read_count']}")
        summary = document.press("action_open_summary")
        check(summary.records and "name" not in {key for row in summary.records for key in row if "member_name" in key}, "el resumen nombra a miembros")
        return f"alcanza a {reached} miembros; tres la leen en el portal y acusan recibo, uno de ellos en sus dos logias; los dos secretarios acusan por su cuerpo"

    # Supervision ---------------------------------------------------------------------------

    def step_minutes(self):
        """La 7 se reúne y levanta un acta"""
        secretary = self.people["secretary_7"]
        begin = datetime.now(timezone.utc).replace(tzinfo=None) + timedelta(seconds=6)
        meeting = secretary.menu("Fraternidad / Reuniones / Reuniones").new()
        meeting.set(meeting_type_id="Tenida ordinaria", **self._period(begin))
        meeting.add_line("part_ids", name="Presupuesto del año")
        meeting.press("action_summon")
        time.sleep(max(0, (begin - datetime.now(timezone.utc).replace(tzinfo=None)).total_seconds() + 1))
        for row in list(meeting.values["member_registration_ids"])[:8]:
            meeting.press_line("member_registration_ids", row["id"], "action_set_done")
        meeting.press("action_held")
        minutes = meeting.press("action_prepare_minutes")
        form = minutes if isinstance(minutes, Form) else minutes.open(minutes.records[0]["id"])
        form.set(number=f"1/{TODAY.year}", content=(form.values["content"] or "") + "<p>Se aprueba el presupuesto inventado.</p>")
        form.press("action_read")
        self.minutes_id = form.id
        return f"{meeting.values['present_count']} presentes"

    def step_supervision(self):
        """El Gran Maestro abre un acta y un candidato con un motivo, y la logia lo ve"""
        master = self.choose_all("master_reads")
        overview = master.menu("Fraternidad / Cuerpo superior / Logias de un vistazo")
        check(len(overview.records) == 3, f"ve {len(overview.records)} logias")
        action = {"type": "ir.actions.act_window", "res_model": "fraternity.minutes", "views": [[False, "list"], [False, "form"]], "context": {}, "domain": []}
        check(not master.open(dict(action)).records, "lee actas sin dar un motivo")
        self.refused(master.call, "fraternity.minutes", "read", [self.minutes_id], ["number"])
        opened = []
        for subject, record_id in (("minutes", self.minutes_id), ("candidates", self.open_candidate)):
            grants = master.menu("Fraternidad / Cuerpo superior / Aperturas del cuerpo superior")
            grant = grants.new()
            grant.set(body_id=self.bodies["7"], subject=subject, reason="Queja de un miembro sobre el presupuesto.")
            grant.save()
            records = grant.press("action_open_records")
            check(record_id in [row["id"] for row in records.records], "no ve lo que ha abierto")
            opened.append(records.open(record_id))
        check("presupuesto inventado" in opened[0].values["content"], "el acta no se lee")
        check(not any(self._can_press(opened[1], name) for name in ("action_ballot", "action_reject")), "puede tocar el candidato")
        seen = []
        for role in ("secretary_7", "presiding_7"):
            tasks = " ".join(self.tasks(role))
            check("Queja de un miembro" in tasks and "Leandro Abeto Prado" in tasks, f"{role} no sabe quién ha entrado: {tasks}")
            grants = self.people[role].menu("Fraternidad / Registro / Aperturas del cuerpo superior")
            seen = [grants.open(row["id"]) for row in grants.records]
            check(len(seen) == 2 and all(form.values["log_ids"] for form in seen), "no consta lo leído")
        check(not self.people["secretary_8"].menu("Fraternidad / Registro / Aperturas del cuerpo superior").records, "lo ve otra logia")
        return f"sin motivo no ve nada; la logia lee «{seen[0].values['office']}», el motivo y qué abrió ({', '.join(line['record_name'] for form in seen for line in form.values['log_ids'])})"

    # Treasury ----------------------------------------------------------------------------------

    def run_of(self, month):
        run = self.people["gtreasurer"].menu("Fraternidad / Cuerpo superior / Capitación mensual").new()
        run.set(month=str(month))
        run.press("action_prepare")
        return run

    def statement(self, role, lodge, month):
        screen = self.people[role].menu(
            "Fraternidad / Cuerpo superior / Capitación de cada logia" if role.startswith("g") else "Fraternidad / Tesorería / Capitación de cada logia"
        )
        screen.show(domain=[("body_id", "=", self.bodies[lodge]), ("month", "=", str(month)), ("state", "=", "done")])
        check(len(screen.records) == 1, f"{len(screen.records)} capitaciones de la {lodge} en {month}")
        return screen.open(screen.records[0]["id"])

    def move(self, lodge, number, type_name, day, **values):
        members = self.people[f"secretary_{lodge}"].menu("Fraternidad / Miembros / Miembros")
        movement = members.open(members.find(number=number)["id"]).press("action_new_movement")
        movement.set(type_id=type_name)
        movement.set(date_effective=str(day), **values)
        movement.press("action_confirm")
        movement.load(movement.id)
        check(movement.values["state"] == "done", f"el movimiento queda {movement.values['state']}")

    def step_dues(self):
        """Tesoreros de la 7 y la 8: emiten las cuotas del mes con los conceptos que traían"""
        texts = []
        for number in ("7", "8"):
            run = self.people[f"treasurer_{number}"].menu("Fraternidad / Tesorería / Emitir cuotas").new()
            run.set(date_from=str(MONTH))
            run.set(date_to=str(MONTH + relativedelta(months=1, days=-1)))
            run.press("action_prepare")
            run.press("action_issue")
            check(run.values["state"] == "done", f"queda {run.values['state']}")
            texts.append(f"{run.values['invoice_count']} facturas y {money(run.values['amount_total'])} en la {number}")
        return "; ".join(texts)

    def step_capitation(self):
        """Gran Tesorero: tres meses de capitación, con una retirada y una entrada a mitad"""
        first, second, third = (MONTH - relativedelta(months=back) for back in (2, 1, 0))
        # The first month, 12 + 3 of the lodge 7, one of them exempt.
        self.run_of(first).press("action_issue")
        expected = (LODGES["7"][2] + 3 - 1) * FULL
        one = self.statement("gtreasurer", "7", first)
        check(one.values["amount"] == expected, f"{one.values['amount']} y se esperaba {expected}")
        # In time: somebody who enters in the middle of the first month pays from the second.
        form = self.people["secretary_7"].menu("Fraternidad / Miembros / Añadir un miembro que ya lo era")
        form.set(name="Ulises Taray Bravo", email="ulises@correo.example", number="CR-0301", date_joined=str(first + timedelta(days=14)))
        form.edit_line("degree_line_ids", form.values["degree_line_ids"][0].get("id") or form.values["degree_line_ids"][0]["_new"], date=str(first + timedelta(days=14)))
        form.press("action_add")
        self.run_of(second).press("action_issue")
        two = self.statement("gtreasurer", "7", second)
        check(two.values["amount"] == expected + FULL, f"segundo mes: {two.values['amount']}")
        # Late: a leave of the first month that the secretary writes down now.
        self.move("7", "CR-0105", "Retirada temporal", first + timedelta(days=19), date_end=str(TODAY + relativedelta(months=5)))
        run = self.run_of(third)
        run.press("action_issue")
        three = self.statement("gtreasurer", "7", third)
        check((three.values["corrections"], three.values["amount"]) == (-FULL, expected - FULL), f"tercer mes: {three.values['amount']}, {three.values['corrections']}")
        # The dues of the lodge were charged to the exempt member too.
        collected = (LODGES["7"][2] + 3) * FULL
        check((three.values["collected"], three.values["difference"]) == (collected, FULL), f"cobrado a los miembros: {three.values['collected']}")
        self.save("capitacion.pdf", self.people["gtreasurer"].report("account.report_invoice", [three.values["move_id"]] if three.values.get("move_id") else self.invoice_ids(run)))
        self.capitation = {first: one.values["amount"], second: two.values["amount"], third: three.values["amount"]}
        return " · ".join(f"{month:%m/%Y} {money(amount)}" for month, amount in self.capitation.items()) + f", con {money(-FULL)} de corrección"

    def invoice_ids(self, run):
        return [row["id"] for row in run.press("action_open_invoices").records][:1]

    def step_bills(self):
        """Tesorero de la 7: revisa y valida las facturas de la capitación"""
        treasurer = self.people["treasurer_7"]
        check(any("Facturas de la capitación" in text for text in self.tasks("treasurer_7")), "no recibe la tarea")
        bills = treasurer.menu("Fraternidad / Tesorería / Facturas de la capitación")
        drafts = [row for row in bills.records if row["state"] == "draft"]
        check(len(drafts) == 3, f"{len(drafts)} facturas en borrador")
        for row in drafts:
            bill = bills.open(row["id"])
            text = str(bill.values)
            check(not any(name in text for name in ("Ulises", person_name(74))), "la factura nombra a miembros")
            bill.press("action_post")
        bills.show()
        total = sum(row["amount_total_in_currency_signed"] for row in bills.records)
        check(-total == sum(self.capitation.values()), f"suman {total}")
        mine = self.statement("treasurer_7", "7", MONTH)
        check(mine.values["amount"] == self.capitation[MONTH], "la logia lee otra cifra")
        return f"tres facturas de proveedor, {money(-total)}, sin nombres"

    def step_accounts(self):
        """El Gran Tesorero lee las cuentas de todas y no puede escribir"""
        reader = self.choose_all("gtreasurer_reads")
        dues = reader.menu("Fraternidad / Tesorería / Emitir cuotas")
        self.refused(dues.new)
        report = reader.menu("Fraternidad / Tesorería / Informe del tesorero")
        report.set(body_id=self.bodies["7"])
        check(report.values["content"], "no lee el informe del tesorero de la 7")
        moves = reader.call("account.move", "search_read", [("move_type", "=", "in_invoice"), ("state", "=", "posted")], ["company_id", "amount_total"])
        check(moves, "no lee las facturas de las logias")
        texts = [self.refused(reader.call, "account.move", method, [moves[0]["id"]], *args) for method, args in (("write", ({"ref": "x"},)), ("button_draft", ()))]
        texts.append(self.refused(reader.call, "account.move", "create", [{"move_type": "in_invoice"}]))
        overview = reader.menu("Fraternidad / Cuerpo superior / Capitación de cada logia")
        check({row["body_id"]["id"] for row in overview.records} >= {self.bodies["7"], self.bodies["8"]}, "no ve la capitación de todas")
        for role in ("master_reads", "gsecretary_reads"):
            self.choose_all(role)
        return f"lee informe, facturas y capitación; al escribir: {texts[0][:90]}…"

    def step_budget(self):
        """Presupuesto de la 7, y comparación de las logias"""
        treasurer = self.people["treasurer_7"]
        post = treasurer.menu("Fraternidad / Tesorería / Partidas presupuestarias").new()
        accounts = treasurer.call("account.account", "search", [("account_type", "=", "income")], limit=3)
        post.set(name="Cuotas", account_ids=accounts)
        post.save()
        budget = treasurer.menu("Fraternidad / Tesorería / Presupuestos").new()
        year = {"date_from": f"{TODAY.year}-01-01", "date_to": f"{TODAY.year}-12-31"}
        budget.set(name=f"Año {TODAY.year}", **year)
        budget.add_line("crossovered_budget_line_ids", general_budget_id=post.id, planned_amount=3600.0, **year)
        budget.save()
        reader = self.people["gtreasurer_reads"]
        read = reader.menu("Fraternidad / Tesorería / Presupuestos").open(budget.id)
        check(read.values["crossovered_budget_line_ids"], "el Gran Tesorero no lee el presupuesto")
        wizard = reader.menu("Fraternidad / Cuerpo superior / Comparar logias")
        wizard.set(date_from=f"{TODAY.year}-01-01", date_to=str(TODAY))
        preview = wizard.press("action_compare")
        matrix = reader.call("mis.report.instance", "compute", [preview.id])
        names = [column["label"] for column in matrix["header"][0]["cols"]]
        rows = {row["label"]: [cell.get("val_r") for cell in row["cells"]] for row in matrix["body"]}
        income = dict(zip(names, rows["Ingresos"], strict=True))
        check(sum(bool(value) for value in income.values()) == 2, f"ingresos: {income}")
        self.save("comparacion.txt", "\n".join(f"{label}: {cells}" for label, cells in ({"": names} | rows).items()).encode())
        check(len(names) == 3, f"compara {names}")
        return f"columnas: {', '.join(names)}; filas: {', '.join(rows)}"

    # End of the year ------------------------------------------------------------------------------

    def new_return(self, lodge, kind, begin, end):
        form = self.people[f"secretary_{lodge}"].menu("Fraternidad / Cuerpo superior / Retornos").new()
        form.set(type=kind)
        form.set(date_from=str(begin), date_to=str(end))
        form.press("action_collect")
        return form

    def approve_and_send(self, lodge, form):
        self.people[f"presiding_{lodge}"].menu("Fraternidad / Cuerpo superior / Retornos").open(form.id).press("action_approve")
        form.load(form.id)
        form.press("action_send")
        check(form.values["state"] == "sent", f"queda {form.values['state']}")

    def step_installation(self):
        """Fin de año simulado: la 7 releva a quien preside"""
        secretary = self.people["secretary_7"]
        members = secretary.menu("Fraternidad / Miembros / Miembros")
        term = secretary.menu("Fraternidad / Registro / Oficiales").new()
        term.set(membership_id=members.find(number="CR-0104")["id"], office_id="Venerable Maestro")
        term.save()
        login = mailbox("presiding", "7")
        since = len(self.mailbox)
        term.press("action_install")
        self.refused(self.people["presiding_7"].menu, "Fraternidad / Miembros / Miembros")
        self.accept_invitation(login, since)
        self.people["presiding_7"] = self.person(login)
        return "el anterior deja de entrar y el nuevo elige su contraseña"

    def step_returns(self):
        """Fin de año simulado: cuadro de oficiales y retorno anual, devuelto y corregido"""
        secretary = self.people["secretary_7"]
        members = secretary.menu("Fraternidad / Miembros / Miembros")
        roll = self.new_return("7", "officers", TODAY, TODAY)
        check(len(roll.values["line_ids"]) == 3, f"{len(roll.values['line_ids'])} oficiales")
        self.approve_and_send("7", roll)
        reviewer = self.people["gsecretary"].menu("Fraternidad / Cuerpo superior / Retornos")
        reviewer.open(roll.id).press("action_accept")
        annual = self.new_return("7", "annual", f"{TODAY.year}-01-01", TODAY)
        lines = annual.values["line_ids"]
        early = self.refused(annual.press, "action_send") if self._can_press(annual, "action_send") else "el botón no está"
        self.approve_and_send("7", annual)
        back = reviewer.open(annual.id).press("action_return")
        wrong = next(row for row in back.values["line_ids"] if row.get("member_number") == "CR-0108")
        back.edit_line("line_ids", wrong["id"] or wrong["_new"], error="El segundo apellido no coincide.")
        back.press("action_return")
        annual.load(annual.id)
        check(annual.values["state"] == "returned", "no vuelve")
        reasons = [row["error"] for row in annual.values["line_ids"] if row["error"]]
        check(reasons == ["El segundo apellido no coincide."], f"la logia lee {reasons}")
        # The secretary corrects the register, and declares again.
        people = secretary.menu("Fraternidad / Miembros / Personas")
        person = people.open(people.find(name=members.find(number="CR-0108")["member_name"])["id"])
        person.set(name="Honorio Lentisco Quejigo")
        person.save()
        following = annual.press("action_correct")
        check("Quejigo" in str(following.values["line_ids"]), "la corrección no recoge el cambio")
        self.approve_and_send("7", following)
        reviewer.open(following.id).press("action_accept")
        following.load(following.id)
        check((following.values["state"], following.values["revision"]) == ("accepted", 2), "no queda aceptado")
        return f"tres oficiales; el retorno lleva {len(lines)} líneas y sin aprobar no sale ({early}); vuelve con «{reasons[0]}», se corrige y se acepta la revisión 2"

    def step_lock(self):
        """Tesorero de la 7: informe del año y cierre de las fechas"""
        treasurer = self.people["treasurer_7"]
        report = treasurer.menu("Fraternidad / Tesorería / Informe del tesorero")
        report.set(date_from=f"{TODAY.year}-01-01", date_to=str(TODAY))
        self.save("informe_tesorero_7.pdf", report.print(report.press("action_print")))
        lock = treasurer.menu("Fraternidad / Tesorería / Banco y libros / Fechas de cierre")
        field = next(name for name in ("fiscalyear_lock_date", "sale_lock_date") if name in lock.values)
        lock.set(**{field: str(MONTH - relativedelta(months=2) - timedelta(days=1))})
        lock.press(next(node.get("name") for node in lock.arch.iter("button") if node.get("type") == "object"))
        return "PDF del año, y meses anteriores cerrados"

    # Leaving --------------------------------------------------------------------------------------------

    def step_export(self):
        """La 7 se lleva todo lo suyo"""
        secretary = self.people["secretary_7"]
        copy = secretary.menu("Fraternidad / Registro / Llevarme todo lo de mi logia").new()
        copy.set(reason="Copia propia de fin de año.")
        copy.save()
        check(any("copia" in text for text in self.tasks("presiding_7")), "quien preside no recibe la tarea")
        self.people["presiding_7"].menu("Fraternidad / Registro / Llevarme todo lo de mi logia").open(copy.id).press("action_approve")
        copy.load(copy.id)
        content = secretary.get(copy.press("action_download")["url"]).content
        self.save("copia_7.zip", content)
        with zipfile.ZipFile(io.BytesIO(content)) as archive:
            names = archive.namelist()
            texts = {name: archive.read(name).decode("utf-8-sig") for name in names if name.endswith(".csv")}
        everything = "\n".join(texts.values())
        for word in (LODGES["8"][0], "EN-0", "en3@correo.example", "Torcuato", LODGES["9"][0]):
            check(word not in everything, f"la copia lleva «{word}»")
        members = list(csv.DictReader(io.StringIO(texts["fraternity.membership.csv"])))
        check(len(members) == LODGES["7"][2] + 3 + 2, f"{len(members)} afiliaciones en la copia")
        self.refused(self.people["presiding_7"].get, f"/web/content/fraternity.body.export/{copy.id}/file/x.zip")
        return f"zip de {len(content) / 1e3:.0f} kB con {len(texts)} hojas, {len(members)} afiliaciones y las facturas; nada de otra logia"

    def step_new_mailbox(self):
        """Quien administra: cambia el buzón de un cargo de la 8, y no se queda con la logia"""
        admin = self.people["admin"]
        company = f"{LODGES['8'][0]} 8"
        check(company not in admin.companies.values(), "quien administra ya tenía la logia")
        user = admin.menu("Ajustes / Usuarios y compañías / Usuarios").open(admin.uid)
        own = [row["id"] for row in user.values["company_ids"]]
        user.set(company_ids=[*own, admin.call("res.company", "search", [("name", "=", company)])[0]])
        user.save()
        admin.choose_companies(company, GRAND_COMPANY)
        lodge = admin.menu("Fraternidad / Cuerpos").open(self.bodies["8"])
        row = next(row["id"] for row in lodge.values["access_ids"] if row["login"] == mailbox("treasurer", "8"))
        lodge.press_line("access_ids", row, "action_close")
        lodge.edit_line("access_ids", row, login="caja.8@example.com")
        lodge.save()
        since = len(self.mailbox)
        lodge.press_line("access_ids", row, "action_open")
        user.load(admin.uid)
        user.set(company_ids=own)
        user.save()
        admin.choose_companies(GRAND_COMPANY)
        self.accept_invitation("caja.8@example.com", since)
        self.people["treasurer_8"] = self.person("caja.8@example.com")
        old = mailbox("treasurer", "8")
        self.refused(Client(self.server.url, self.mailbox).sign_in, old, self.passwords[old], code_by_email=True)
        return "el tesorero entra con el buzón nuevo y el anterior ya no vale"

    def step_closing(self):
        """Gran Secretario: cierra la 9, cuyos miembros pasan a la 7"""
        secretary = self.people["gsecretary"]
        path = "Fraternidad / Cuerpo superior / Cerrar una logia"
        wizard = secretary.menu(path)
        wizard.set(body_id=self.bodies["9"], reason="Quedan pocos miembros.")
        count = wizard.values["member_count"]
        early = self.refused(wizard.press, "action_close")
        wizard = secretary.menu(path)
        wizard.set(body_id=self.bodies["9"], reason="Quedan pocos miembros.")
        wizard.set(way_out="transfer")
        wizard.set(destination_id=self.bodies["7"])
        wizard.press("action_close")
        transfers = self.people["secretary_7"].menu("Fraternidad / Miembros / Traslados")
        waiting = [row["id"] for row in transfers.records if row["state"] == "requested"]
        check(len(waiting) == count, f"{len(waiting)} traslados y {count} miembros")
        for transfer_id in waiting:
            transfers.open(transfer_id).press("action_accept")
        wizard = secretary.menu(path)
        wizard.set(body_id=self.bodies["9"], reason="Quedan pocos miembros.")
        wizard.press("action_close")
        self.refused(self.people["secretary_9"].menu, "Fraternidad / Miembros / Miembros")
        login = mailbox("secretary", "9")
        self.refused(Client(self.server.url, self.mailbox).sign_in, login, self.passwords[login], code_by_email=True)
        reader = self.people["gsecretary_reads"]
        reader._start()
        check(len(reader.companies) == 4, f"la supervisión sigue leyendo {list(reader.companies.values())}")
        for role in ("master_reads", "gsecretary_reads", "gtreasurer_reads"):
            self.choose_all(role)
        return f"con miembros no se cierra ({early}); los {count} pasan a la 7, y los tres accesos de la 9 dejan de entrar"

    STEPS = (
        "mail_server", "two_factor", "grand_lodge", "grand_officers", "rules", "charters", "first_officers", "lists", "candidate",
        "affiliation", "dispensation", "refusals", "portal", "circular", "minutes", "supervision", "dues", "capitation", "bills", "accounts",
        "budget", "installation", "returns", "lock", "export", "new_mailbox", "closing", "mails", "menus",
    )  # fmt: skip


if __name__ == "__main__":
    sys.exit(main(GrandTrial, __doc__))
