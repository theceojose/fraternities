#!/usr/bin/env bash
# Two Odoo servers, two databases: a Grand Lodge and a lodge with its own Odoo.
#
#   scripts/e2e/two_systems.sh
#
# Installs both, starts them on localhost, connects them and runs the whole
# circuit, with a proxy in the middle that cuts, repeats and changes letters.
# Everything is invented and is deleted at the end.
#
# Environment: that of scripts/run_tests.sh, and
#   TEMPLATE_DB   database to clone instead of starting from an empty one
#   MODULES       what to install in both
set -euo pipefail

here=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
repo_root=$(cd "$here/../.." && pwd)
home=${ODOO_HOME:-$repo_root/.ci}
export ODOO_DIR=${ODOO_DIR:-$home/odoo}
export ODOO_PYTHON=${ODOO_PYTHON:-$home/venv/bin/python}
export ADDONS="$ODOO_DIR/addons,${OCA_ADDONS:-$home/oca-addons},$repo_root"
export PGHOST=${PGHOST:-localhost} PGPORT=${PGPORT:-5432} PGUSER=${PGUSER:-odoo}
export ODOO_RC=/dev/null PYTHONDONTWRITEBYTECODE=1
# Only this machine: no proxy of the system in the middle.
unset http_proxy https_proxy HTTP_PROXY HTTPS_PROXY all_proxy ALL_PROXY
modules=${MODULES:-fraternity_exchange,fraternity_library,fraternity_order_mason}

export WORK=$(mktemp -d)
suffix=$(date +%s)_$$
export DB_GRAND=e2e_grand_$suffix DB_LODGE=e2e_lodge_$suffix
export PORT_GRAND=$((21000 + $$ % 9000)) PORT_LODGE=$((31000 + $$ % 9000)) PORT_PROXY=$((41000 + $$ % 9000))
E2E_PASSWORD=$(head -c 18 /dev/urandom | base64 | tr -dc a-zA-Z0-9)
export E2E_PASSWORD

cleanup() {
    status=$?
    [ -f "$WORK/pids" ] && xargs -r kill 2>/dev/null <"$WORK/pids" || true
    sleep 1
    for db in "$DB_GRAND" "$DB_LODGE"; do
        psql -q -d postgres -c "DROP DATABASE IF EXISTS \"$db\" WITH (FORCE)" || true
    done
    if [ "$status" != 0 ]; then
        grep -hE " (WARNING|ERROR|CRITICAL) |^[A-Za-z_.]*(Error|Exception|Refuse)\b" "$WORK"/*.log 2>/dev/null | grep -v "endpoints are deprecated" | tail -n 30 || true
    fi
    rm -rf "$WORK"
}
trap cleanup EXIT

prepare() { # database, side
    psql -q -d postgres -c "CREATE DATABASE \"$1\" ${TEMPLATE_DB:+TEMPLATE \"$TEMPLATE_DB\"}"
    "$ODOO_PYTHON" "$ODOO_DIR/odoo-bin" -d "$1" --addons-path="$ADDONS" --data-dir="$WORK/data" -i "$modules" -u "$modules" \
        --without-demo=True --max-cron-threads=0 --http-interface=127.0.0.1 --stop-after-init --logfile="$WORK/install_$2.log"
    SIDE=$2 "$ODOO_PYTHON" "$ODOO_DIR/odoo-bin" shell -d "$1" --addons-path="$ADDONS" --data-dir="$WORK/data" --no-http \
        --logfile="$WORK/seed_$2.log" <"$here/seed.py"
    grep -q "^seeded$" "$WORK/seed_$2.ok"
}

echo "Installing both systems"
prepare "$DB_GRAND" grand &
first=$!
[ -n "${TEMPLATE_DB:-}" ] && wait "$first" # a template is copied one at a time
prepare "$DB_LODGE" lodge
wait "$first" || { echo "The Grand Lodge could not be installed" >&2; exit 1; }
"$ODOO_PYTHON" "$here/two_systems.py"
