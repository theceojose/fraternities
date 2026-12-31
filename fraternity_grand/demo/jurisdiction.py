"""The invented jurisdiction of ``fraternity_order_mason``, with its superior body working."""

from dateutil.relativedelta import relativedelta

from odoo import fields

from .. import post_init_hook

PASSWORD = "demo"  # noqa: S105 - written in README.md: these data are never for a public server
OFFICERS = (
    ("grand_master", "granmaestro", "Leocadio Brisa Alta", "9001"),
    ("grand_secretary", "gransecretario", "Matías Dársena Clara", "9002"),
    ("grand_treasurer", "grantesorero", "Narciso Escollera Rubia", "9003"),
)


def load(env):
    ref = lambda name: env.ref(f"fraternity_order_mason.{name}", raise_if_not_found=False)  # noqa: E731
    grand, lodge_1, lodge_2 = ref("demo_grand_lodge"), ref("demo_lodge_1"), ref("demo_lodge_2")
    if not (grand and lodge_1 and lodge_2) or grand.access_ids:
        return
    post_init_hook(env)  # the demo data come before it, and the offices need their access
    # The invitations are not sent, and nobody follows what is created here.
    env = env(context={**env.context, "install_mode": True, "tracking_disable": True, "mail_create_nosubscribe": True})
    grand, lodge_1, lodge_2 = (body.with_env(env) for body in (grand, lodge_1, lodge_2))
    _add_officers(env, grand)
    _add_accounts(env, grand, lodge_1, lodge_2)
    _add_catalogue(env, grand)
    _add_requests(env, lodge_1, lodge_2)
    _add_meeting(env, lodge_1)
    _publish_circular(env, grand)


def _add_officers(env, grand):
    loader = env["fraternity.member.loader"]
    since = fields.Date.today() - relativedelta(months=6)
    degrees = loader._get_main_degrees(grand.order_id)
    offices = {office.code: office for office in env["fraternity.office"].search([("order_id", "=", grand.order_id.id)])}
    rows = [
        {
            **loader._new_row(),
            "row": index,
            "action": "new",
            "kind": "direct",
            "name": name,
            "number": number,
            "email": f"{name.split()[0].lower()}@example.com".replace("í", "i"),
            "date_joined": fields.Date.to_date("2001-03-10"),
            "degrees": {degree.id: fields.Date.to_date(f"{2001 + step}-03-10") for step, degree in enumerate(degrees)},
            "office_id": offices[code].id,
            "office_date": since,
        }
        for index, (code, _mailbox, name, number) in enumerate(OFFICERS, start=1)
    ]
    loader._load(grand, rows, since)
    accesses = env["fraternity.access"].create(
        [
            {"body_id": grand.id, "office_id": offices[code].id, "kind": kind, "login": f"{prefix}{mailbox}@example.com"}
            for code, mailbox, _name, _number in OFFICERS
            for kind, prefix in (("working", ""), ("supervision", "supervision."))
        ]
    )
    accesses.action_open()
    accesses.user_id.write({"password": PASSWORD})


def _add_accounts(env, grand, lodge_1, lodge_2):
    """A month of dues in the first lodge, and the capitation of both."""
    month = fields.Date.today().replace(day=1)
    for body in (grand, lodge_1, lodge_2):
        body._setup_treasury("generic_coa")
    env["fraternity.capita.rate"].create({"name": "Miembros", "body_id": grand.id, "amount": 8.0, "date_from": "2020-01-01"})
    env["fraternity.dues.template"].create(
        [
            {"name": "Cuota propia", "body_id": grand.id, "amount": 20.0},
            {"name": "Cuota general", "body_id": grand.id, "amount": 8.0, "payee": "superior"},
        ]
    )._copy_to(lodge_1, month)
    dues = env["fraternity.dues.run"].with_company(lodge_1.company_id).create(
        {"body_id": lodge_1.id, "date_from": month, "date_to": month + relativedelta(months=1, days=-1)}
    )
    dues.action_prepare()
    dues.action_issue()
    capita = env["fraternity.capita.run"].with_company(grand.company_id).create({"body_id": grand.id, "month": month})
    capita.action_prepare()
    if "auto_generated" not in env["account.move"]._fields:
        capita.action_issue()  # with account_invoice_inter_company, fraternity_grand_oca does it


def _add_catalogue(env, grand):
    env["fraternity.diploma.template"].create(
        {
            "name": "Diploma de grado",
            "body_id": grand.id,
            "degree_ids": [(6, 0, env["fraternity.degree"].search([("order_id", "=", grand.order_id.id), ("track_id.is_main", "=", True)]).ids)],
            "text": "%(issuer)s certifica que %(member)s recibió el grado de %(degree)s el %(date)s en %(body)s.",
            "signers": "Gran Maestro, Gran Secretario",
        }
    )
    env["fraternity.recognized.body"].create(
        [
            {"name": "Gran Logia de Marisma (demo)", "body_id": grand.id, "state": "recognized", "date_verified": fields.Date.today()},
            {"name": "Gran Oriente del Estuario (demo)", "body_id": grand.id},
        ]
    )
    env["fraternity.charter"].create(
        {
            "reference": "CP 3 (demo)",
            "name": "Ensenada Nueva",
            "number": "3",
            "grantor_id": grand.id,
            "type_id": env.ref("fraternity_order_mason.body_type_lodge").id,
            "secretary_login": "secretario.logia3@example.com",
        }
    )


def _add_requests(env, lodge_1, lodge_2):
    """One of each lodge, waiting for the Grand Secretary."""
    today = fields.Date.today()
    candidate = env["fraternity.candidate"].create(
        {
            "name": "Yago Remanso Aspirante",
            "body_id": lodge_1.id,
            "email": "yago.remanso@example.com",
            "birth_date": "1988-09-14",
            "admission_date": today + relativedelta(days=20),
            "admission_degree_id": env.ref("fraternity_order_mason.degree_apprentice").id,
        }
    )
    candidate.action_investigate()
    candidate.action_ballot()
    candidate.action_accept()
    env["fraternity.request"]._open_for(candidate, send=True)
    env["fraternity.request"].create(
        {
            "body_id": lodge_2.id,
            "kind": "date_place",
            "date": today + relativedelta(days=25),
            "reason": "Celebrar la reunión en el local de otra logia, por obras en el nuestro.",
        }
    ).action_send()


def _add_meeting(env, lodge):
    begin = fields.Datetime.now().replace(hour=18, minute=0, second=0, microsecond=0) + relativedelta(days=10)
    meeting = env["event.event"].with_company(lodge.company_id).with_context(fraternity_meeting=True).create(
        {
            "body_id": lodge.id,
            "company_id": lodge.company_id.id,
            "meeting_type_id": env.ref("fraternity_order_mason.meeting_type_ordinary").id,
            "date_begin": begin,
            "date_end": begin + relativedelta(hours=2),
            "has_dinner": True,
            "part_ids": [(0, 0, {"name": "Lectura del acta anterior"}), (0, 0, {"name": "Presupuesto del año"})],
        }
    )
    meeting.action_summon()


def _publish_circular(env, grand):
    env["fraternity.document"].with_company(grand.company_id).create(
        {
            "name": "Calendario de asambleas (demo)",
            "body_id": grand.id,
            "category_id": env["fraternity.document.category"].search([], limit=1).id,
            "audience": "below",
            "needs_ack": True,
            "summary": "Fechas inventadas de las próximas asambleas.",
        }
    ).action_publish()
