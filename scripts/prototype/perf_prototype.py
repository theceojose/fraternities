"""Disposable performance prototype: 200 lodges as independent companies.

NOT an Odoo module. Run it step by step through ``odoo-bin shell``; see the
README next to this file. It fills a throwaway database with invented data and
then measures the operations that could make the design impossible.
"""

import json
import os
import statistics
import time

from lxml import etree
from psycopg2.errors import LockNotAvailable, SerializationFailure, UniqueViolation

# Limits in seconds. Written and committed BEFORE the first measurement: do not
# move them to make a result pass.
LIMITS = {
    "company_with_chart": 30.0,  # one more company with its chart of accounts
    "members_lodge_user": 1.0,  # list of 80 partners, user of one lodge
    "members_grand_one_active": 1.0,  # same list, 200 companies, 1 selected
    "members_grand_all_active": 1.0,  # same list, 200 companies selected
    "dues_30_invoices": 10.0,  # create and post the monthly dues of a lodge
    "invoices_grand_all_active": 1.0,  # invoice list, 200 companies selected
    # Not in the plan, but the first screens a Grand Lodge would open.
    "invoices_by_company": 2.0,  # invoices grouped by company
    "accounting_dashboard": 5.0,  # accounting overview, 200 companies
}

COMPANIES = int(os.environ.get("PROTO_COMPANIES", "200"))
MEMBERS = 30
LODGE_USERS = 20
CHART = "es_assec"  # l10n_es: "Non-profit entities (2008)"
DUES = 25.0
REPEAT = 5

env = env  # noqa: F821, PLW0127 - provided by odoo-bin shell
STEP = os.environ["PROTO_STEP"]
WORKER, WORKERS = (int(n) for n in os.environ.get("PROTO_WORKER", "0/1").split("/"))


def say(**values):
    print("PROTO " + json.dumps({"step": STEP, "worker": WORKER, **values}), flush=True)


def lodges():
    return env["res.company"].search([("name", "=like", "Lodge %")], order="name")


def mine(records):
    """Share of the records that belongs to this worker process."""
    return records[WORKER::WORKERS]


def commit_with_retry(func):
    """Parallel workers may collide; Odoo's HTTP layer retries in the same way."""
    for attempt in range(5):
        try:
            result = func()
            env.cr.commit()
            return result
        except (SerializationFailure, LockNotAvailable, UniqueViolation) as error:
            env.cr.rollback()
            env.invalidate_all()
            say(retry=attempt + 1, error=type(error).__name__)
            time.sleep(0.5 * (attempt + 1))
    raise RuntimeError("Too many collisions")


def load_chart(company):
    env["account.chart.template"].try_loading(CHART, company, install_demo=False)
    # The template brings a bank journal but no cash journal.
    env["account.journal"].create({"name": "Cash", "code": "CSH1", "type": "cash", "company_id": company.id})


def create_lodge(name):
    """Create a company with its chart of accounts.

    Both go in one transaction: when a company with a country is committed
    without a chart, Odoo loads the default one of the country by itself.
    """
    company = env["res.company"].create(
        {
            "name": name,
            "country_id": env.ref("base.es").id,
            "currency_id": env.ref("base.EUR").id,
        }
    )
    load_chart(company)
    return company


def step_first():
    """The first Spanish company, created with nothing but its country."""
    Module = env["ir.module.module"]
    installed = set(Module.search([("state", "=", "installed")]).mapped("name"))
    start = time.monotonic()
    company = env["res.company"].create({"name": "Lodge 001", "country_id": env.ref("base.es").id})
    company_id = company.id
    env.transaction.reset()
    env.cr.commit()
    seconds = time.monotonic() - start
    env.transaction.reset()
    now = set(env["ir.module.module"].search([("state", "=", "installed")]).mapped("name"))
    company = env["res.company"].browse(company_id)
    say(seconds=round(seconds, 1), chart=company.chart_template, new_modules=sorted(now - installed))
    company.currency_id = env.ref("base.EUR")
    start = time.monotonic()
    load_chart(company)
    env.cr.commit()
    say(chart=company.chart_template, change_seconds=round(time.monotonic() - start, 1))


def step_companies():
    """Create the other companies at once, without their chart.

    Creating a company writes on the user who creates it, so parallel processes
    would collide. ``install_mode`` keeps Odoo from loading the default chart.
    """
    existing = set(lodges().mapped("name"))
    start = time.monotonic()
    env["res.company"].with_context(install_mode=True).create(
        [
            {"name": name, "country_id": env.ref("base.es").id, "currency_id": env.ref("base.EUR").id}
            for n in range(1, COMPANIES + 1)
            if (name := f"Lodge {n:03d}") not in existing
        ]
    )
    env.cr.commit()
    say(companies=len(lodges()), seconds=round(time.monotonic() - start, 1))


def step_charts():
    times = []
    for company in mine(lodges()):
        if company.chart_template:
            continue
        start = time.monotonic()
        commit_with_retry(lambda company=company: load_chart(company))
        times.append(time.monotonic() - start)
        env.invalidate_all()
        if len(times) % 10 == 0:
            say(charts=len(times), last_10=round(statistics.mean(times[-10:]), 2))
    say(charts=len(times), total=round(sum(times), 1))


def step_people():
    start = time.monotonic()
    spain = env.ref("base.es").id
    companies = lodges()
    env["res.partner"].create(
        [
            {
                "name": f"Member {company.name[-3:]}-{n:02d}",
                "email": f"member{company.id}.{n}@example.com",
                "company_id": company.id,
                "country_id": spain,
            }
            for company in companies
            for n in range(1, MEMBERS + 1)
        ]
    )
    # No passwords: these users exist only to run queries with their rights.
    env["res.users"].create(
        [
            {
                "name": f"Treasurer {company.name[-3:]}",
                "login": f"treasurer{company.name[-3:]}",
                "company_id": company.id,
                "company_ids": [(6, 0, company.ids)],
                "group_ids": [
                    (4, env.ref("base.group_user").id),
                    (4, env.ref("base.group_partner_manager").id),
                    (4, env.ref("account.group_account_invoice").id),
                ],
            }
            for company in companies[:LODGE_USERS]
        ]
        + [
            {
                "name": "Grand Lodge reader",
                "login": "grand",
                "company_id": companies[0].id,
                "company_ids": [(6, 0, companies.ids)],
                "group_ids": [
                    (4, env.ref("base.group_user").id),
                    (4, env.ref("account.group_account_readonly").id),
                ],
            }
        ]
    )
    env.cr.commit()
    say(partners=len(companies) * MEMBERS, seconds=round(time.monotonic() - start, 1))


def issue_dues(company, user=None):
    """Create and post one invoice per member, as a monthly run would do."""
    Move = env["account.move"].with_user(user or env.user)
    Move = Move.with_context(allowed_company_ids=company.ids)
    members = Move.env["res.partner"].search([("company_id", "=", company.id), ("name", "=like", "Member %")])
    moves = Move.create(
        [
            {
                "move_type": "out_invoice",
                "partner_id": member.id,
                "invoice_date": "2026-12-01",
                "invoice_line_ids": [
                    (0, 0, {"name": "Monthly dues", "quantity": 1, "price_unit": DUES, "tax_ids": [(5,)]})
                ],
            }
            for member in members
        ]
    )
    moves.action_post()
    return moves


def step_invoices():
    times = []
    for company in mine(lodges()):
        start = time.monotonic()
        commit_with_retry(lambda company=company: issue_dues(company))
        times.append(time.monotonic() - start)
        env.invalidate_all()
    say(
        runs=len(times),
        total=round(sum(times), 1),
        median=round(statistics.median(times), 2),
        slowest=round(max(times), 2),
    )


def specification(model, view, view_type="list"):
    """Fields that the web client asks for when it opens this view."""
    views = model.get_views([(env.ref(view).id, view_type)])
    fields = views["models"][model._name]["fields"]
    arch = etree.fromstring(views["views"][view_type]["arch"])
    result = {}
    for node in arch.iter("field"):
        if any(parent.tag == "field" for parent in node.iterancestors()):
            continue
        name = node.get("name")
        kind = fields[name]["type"]
        result[name] = {"fields": {"display_name": {}}} if kind in ("many2one", "many2many") else {}
    return result


def timed(func):
    """First call with empty caches, then the median of REPEAT more calls.

    The ORM cache is emptied before each call, as a new HTTP request would find
    it. The registry caches (access rules, views) are only emptied for the
    first one.
    """
    env.registry.clear_all_caches()
    times = []
    queries = 0
    for _ in range(REPEAT + 1):
        env.invalidate_all()
        before = env.cr.sql_log_count
        start = time.monotonic()
        func()
        times.append(time.monotonic() - start)
        queries = env.cr.sql_log_count - before
    return {
        "first": round(times[0], 3),
        "median": round(statistics.median(times[1:]), 3),
        "queries": queries,
    }


def report(name, result):
    # Every figure must be under the limit, the first call included.
    seconds = max(result["first"], result["median"])
    say(measure=name, limit=LIMITS[name], ok=seconds < LIMITS[name], **result)


def open_list(user, companies, model, view, domain, order=None):
    Model = env[model].with_user(user).with_context(allowed_company_ids=companies.ids)

    def run():
        spec = specification(Model, view)
        found = Model.web_search_read(domain, spec, limit=80, order=order, count_limit=10001)
        assert len(found["records"]) == min(80, found["length"]), found["length"]
        run.length = found["length"]

    result = timed(run)
    result["records"] = run.length
    return result


def step_measure():
    say(load_average=os.getloadavg(), companies=len(lodges()), partners=env["res.partner"].search_count([]))
    all_lodges = lodges()
    treasurer = env["res.users"].search([("login", "=", "treasurer001")])
    grand = env["res.users"].search([("login", "=", "grand")])
    first = treasurer.company_id
    assert grand.company_ids == all_lodges, "The reader must have every lodge"

    contacts = ("res.partner", "base.view_partner_tree", [])
    report("members_lodge_user", open_list(treasurer, first, *contacts))
    report("members_grand_one_active", open_list(grand, first, *contacts))
    report("members_grand_all_active", open_list(grand, all_lodges, *contacts))

    invoices = (
        "account.move",
        "account.view_out_invoice_tree",
        [("move_type", "in", ["out_invoice", "out_refund", "out_receipt"])],
    )
    say(measure="invoices_lodge_user", limit=None, **open_list(treasurer, first, *invoices))
    report("invoices_grand_all_active", open_list(grand, all_lodges, *invoices))

    as_grand = {"allowed_company_ids": all_lodges.ids}
    Move = env["account.move"].with_user(grand).with_context(**as_grand)
    report(
        "invoices_by_company",
        timed(
            lambda: Move.web_read_group(
                invoices[2], ["company_id"], ["amount_total_signed:sum", "__count"], limit=80
            )
        ),
    )
    Journal = env["account.journal"].with_user(grand).with_context(**as_grand)
    report(
        "accounting_dashboard",
        timed(
            lambda: Journal.web_search_read(
                [("show_on_dashboard", "=", True)],
                specification(Journal, "account.account_journal_dashboard_kanban_view", "kanban"),
                limit=80,
            )
        ),
    )

    # Five lodges, each run rolled back: one month of dues as the treasurer.
    times, before = [], env.cr.sql_log_count
    treasurers = env["res.users"].search([("login", "=like", "treasurer%")], limit=5)
    for user in treasurers:
        env.invalidate_all()
        start = time.monotonic()
        moves = issue_dues(user.company_id, user)
        env.flush_all()
        times.append(time.monotonic() - start)
        assert len(moves) == MEMBERS and set(moves.mapped("state")) == {"posted"}
    queries = (env.cr.sql_log_count - before) // len(times)
    env.cr.rollback()
    report(
        "dues_30_invoices",
        {"first": round(times[0], 2), "median": round(statistics.median(times), 2), "queries": queries},
    )

    # Three more companies, committed one by one as an administrator would.
    times = []
    for n in range(1, 4):
        env.invalidate_all()
        start = time.monotonic()
        company = create_lodge(f"Extra {int(time.time())}-{n}")
        env.cr.commit()
        times.append(time.monotonic() - start)
    journals = env["account.journal"].search([("company_id", "=", company.id)])
    accounts = env["account.account"].search_count([("company_ids", "in", company.ids)])
    report("company_with_chart", {"first": round(times[0], 2), "median": round(statistics.median(times), 2)})
    say(accounts=accounts, journals=sorted(journals.mapped("type")), load_average=os.getloadavg())


{
    "first": step_first,
    "companies": step_companies,
    "charts": step_charts,
    "people": step_people,
    "invoices": step_invoices,
    "measure": step_measure,
}[STEP]()
