#!/usr/bin/env bash
# Create the database of a new installation. Run it once, from docker/.
#
#   ./install.sh [extra module...]
#
# Without arguments it installs what one lodge needs. For the rest:
#   ./install.sh fraternity_grand_oca      a Grand Lodge with its lodges inside
#   ./install.sh fraternity_exchange       a lodge connected to the Odoo of its Grand Lodge
# It asks for the password of the technical administrator, so that "admin"
# never stays open.
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")"

database=gestion
modules=(l10n_es fraternity_order_mason fraternity_account_oca fraternity_portal fraternity_event fraternity_library "$@")
# They come with Odoo and talk to servers outside: paid services (post, SMS,
# company search), pictures, the documentation of the API and the menu to ask for
# more applications.
unwanted=(iap web_unsplash api_doc base_install_request)

[ -f .env ] && [ -f odoo.conf ] || { echo "Copy first .env.example to .env and odoo.conf.example to odoo.conf" >&2; exit 1; }
odoo() { docker compose run --rm -T odoo odoo "$@" </dev/null; }

password=${ADMIN_PASSWORD:-}
if [ -z "$password" ]; then
    read -rsp "Password for the technical administrator (12 characters or more): " password; echo
    read -rsp "Again: " again; echo
    [ "$password" = "$again" ] || { echo "They are not the same" >&2; exit 1; }
fi
[ "${#password}" -ge 12 ] || { echo "The password is too short" >&2; exit 1; }

docker compose up -d --wait db
if docker compose exec -T db psql -U odoo -d postgres -Atc "SELECT 1 FROM pg_database WHERE datname = '$database'" | grep -q 1; then
    echo "The database $database already exists: this script is only for a new installation" >&2
    exit 1
fi

list=$(IFS=,; echo "${modules[*]}")
echo "Installing $list. It takes some minutes."
odoo -i "$list" --load-language es_ES --workers 0 --max-cron-threads 0 --stop-after-init
odoo module uninstall "${unwanted[@]}"

echo "Saving the settings."
# The password travels in the environment, not in the command line.
export ADMIN_PASSWORD=$password
docker compose run --rm -T -e ADMIN_PASSWORD odoo odoo shell --no-http --log-level warn < settings.py

echo "Done. Start it with: docker compose up -d"
