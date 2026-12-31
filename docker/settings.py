"""Settings of a new database, before anybody uses it.

    odoo shell < settings.py

It reads DOMAIN, MAIL_FROM, NEUTRAL_NAME, ADMIN_EMAIL, ADMIN_PASSWORD and
TIMEZONE from the environment. Running it again changes nothing else.
"""

import os
import sys

env = globals()["env"]  # given by the shell of Odoo


def read(name):
    value = os.environ.get(name, "").strip()
    if not value:
        sys.exit(f"{name} is empty")
    return value


domain, mail_from, neutral_name = read("DOMAIN"), read("MAIL_FROM"), read("NEUTRAL_NAME")
params = env["ir.config_parameter"]

# Links of the emails. Frozen, or the administrator would change them by
# signing in through another address.
params.set_param("web.base.url", domain if "://" in domain else f"https://{domain}")
params.set_param("web.base.url.freeze", "True")
# The PDF are made inside the container, which may not reach the public name.
params.set_param("report.url", os.environ.get("REPORT_URL", "http://127.0.0.1:8069"))

# Whatever leaves by email carries this name and this sender.
params.set_param("fraternity.neutral_name", neutral_name)
local_part, _at, mail_domain = mail_from.partition("@")
sender = env["mail.alias.domain"].search([("name", "=", mail_domain)], limit=1)
sender = sender or env["mail.alias.domain"].create({"name": mail_domain, "catchall_alias": local_part})
sender.write({"default_from": local_part, "catchall_alias": local_part})
env["res.company"].search([]).write({"alias_domain_id": sender.id})
env.ref("base.partner_root").write({"name": neutral_name, "email": mail_from})

# The sign-in page shows the first company: it is not a lodge.
company = env.ref("base.main_company")
company.write({"name": neutral_name, "email": mail_from})

# Nothing about this installation goes to Odoo's servers, and nobody gets the
# weekly figures of Odoo by email.
for cron in ("mail.ir_cron_module_update_notification", "base_vat.vies_iap_check_update"):
    if record := env.ref(cron, raise_if_not_found=False):
        record.active = False
params.set_param("digest.default_digest_emails", False)
env["digest.digest"].search([]).write({"state": "deactivated", "user_ids": [(5,)]})

admin = env.ref("base.user_admin")
timezone = os.environ.get("TIMEZONE") or "Europe/Madrid"
admin.write({"name": "Soporte técnico", "email": read("ADMIN_EMAIL"), "lang": "es_ES", "tz": timezone})
admin.write({"login": read("ADMIN_EMAIL"), "password": read("ADMIN_PASSWORD")})
# New people: Spanish, and the same time zone.
for field, value in (("lang", "es_ES"), ("tz", timezone)):
    env["ir.default"].set("res.partner", field, value)

env.cr.commit()
print("Settings saved.")
