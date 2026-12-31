# Run by odoo-bin shell: the invented data of each system.
import os
from datetime import date

from dateutil.relativedelta import relativedelta

side, password = os.environ["SIDE"], os.environ["E2E_PASSWORD"]
env = env(context={"tracking_disable": True, "no_reset_password": True, "lang": "en_US"})  # noqa: F821
ref = env.ref
order = ref("fraternity_order_mason.order_masonry")
types = {t.level: t for t in env["fraternity.body.type"].search([("order_id", "=", order.id)], order="id desc")}
companies = env["res.company"].create([{"name": "Great Light of Testland"}, {"name": "Lamp of the North"}])
grand = env["fraternity.body"].create({"name": "Great Light of Testland", "type_id": types["superior"].id, "company_id": companies[0].id})
lodge_type = env["fraternity.body.type"].search([("order_id", "=", order.id), ("level", "=", "local")], order="sequence, id", limit=1)
lodge = env["fraternity.body"].create(
    {"name": "Lamp of the North", "number": "12", "type_id": lodge_type.id, "parent_id": grand.id, "company_id": companies[1].id}
)
env["ir.config_parameter"].set_param("fraternity_exchange.allow_local_http", "True")
own = grand if side == "grand" else lodge
if "treasury_ids" in own._fields:  # with fraternity_account
    own._setup_treasury("generic_coa")


# With fraternity_grand, the officers of a Grand Lodge have their own accesses.
GRAND_GROUPS = {"secretary": "grand_secretary", "presiding": "grand_master", "treasurer": "grand_treasurer"}


def user(login, group):
    own_group = ref(f"fraternity.group_{group}")
    if side == "grand":
        own_group = ref(f"fraternity_grand.group_{GRAND_GROUPS[group]}", raise_if_not_found=False) or own_group
    return env["res.users"].create(
        {
            "name": f"{login} of {own.name}",
            "login": login,
            "password": password,
            "company_id": own.company_id.id,
            "company_ids": [(6, 0, own.company_id.ids)],
            "group_ids": [(6, 0, own_group.ids)],
        }
    )


for login, group in (("secretary", "secretary"), ("master", "presiding"), ("treasurer", "treasurer")):
    user(login, group)

if side == "grand":
    grand.member_number_mode = "auto"
else:
    today = date.today()
    degrees = env["fraternity.degree"].search([("order_id", "=", order.id)], order="sequence")
    offices = {o.access_role: o for o in env["fraternity.office"].search([("order_id", "=", order.id)], order="id desc") if o.access_role}
    people = ("Arturo Norte Vega", "Benito Norte Sanz", "Carlos Norte Rey", "Diego Norte Gil")
    for index, (name, role) in enumerate(zip(people, ("presiding", "secretary", "treasurer", None))):
        partner = env["res.partner"].create({"name": name, "email": f"m{index}@example.com", "phone": f"600 00{index}"})
        member = env["fraternity.member"].create({"partner_id": partner.id})
        membership = env["fraternity.membership"].create({"member_id": member.id, "body_id": lodge.id})
        membership._set_number(f"90{index}")
        env["fraternity.movement"].create(
            {"membership_id": membership.id, "type_id": ref("fraternity.movement_type_initial").id, "date_effective": date(2015, 1, 10)}
        ).action_confirm()
        for step, degree in enumerate(degrees if role else degrees[:1]):
            env["fraternity.degree.award"].create(
                {
                    "membership_id": membership.id,
                    "degree_id": degree.id,
                    "date": date(2015, 1, 10) + relativedelta(years=step),
                    "state": "done",
                    "initial_load": True,
                }
            )
        if role:
            env["fraternity.office.term"].create(
                {"membership_id": membership.id, "office_id": offices[role].id, "date_start": today - relativedelta(months=2)}
            ).action_install()
    candidate = env["fraternity.candidate"].create(
        {
            "name": "Elena Norte Paz",
            "email": "elena@example.com",
            "phone": "600 777 777",
            "body_id": lodge.id,
            "birth_date": "1990-05-04",
            "admission_date": today,
            "admission_degree_id": degrees[0].id,
            "state": "accepted",
        }
    )
    second = candidate.copy({"name": "Fausto Norte Ros", "email": "fausto@example.com", "state": "accepted"})
env.cr.commit()
with open(os.path.join(os.environ["WORK"], f"seed_{side}.ok"), "w") as done:
    done.write("seeded\n")
