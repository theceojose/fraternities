#!/usr/bin/env bash
# Install modules on a new empty database and run their tests.
#
#   scripts/run_tests.sh <module>[,<module>...]
#   scripts/run_tests.sh --all
#
# One module is installed ALONE: only its dependencies, no auto-installed
# bridges, no demo data. With --all, every module of the repository goes into
# the same database, with demo data. The database is dropped at the end.
#
# Environment:
#   ODOO_HOME    directory made by setup_odoo.sh (default .ci); it provides the
#                defaults of the next three
#   ODOO_DIR     Odoo source ($ODOO_HOME/odoo)
#   OCA_ADDONS   OCA modules ($ODOO_HOME/oca-addons)
#   ODOO_PYTHON  interpreter ($ODOO_HOME/venv/bin/python)
#   PGHOST PGPORT PGUSER PGPASSWORD   PostgreSQL connection; the user must be
#                able to create databases and must not be called "postgres"
#   DEMO         1 or 0: force demo data on or off
#   TEST_TAGS    replaces the default "/module" tags
#   KEEP_DB      1: do not drop the database
#   LOG_DIR      where the full log is written (default $ODOO_HOME/logs)
set -euo pipefail

usage() { sed -n '2,/^set /p' "$0" | sed '$d; s/^# \{0,1\}//'; exit 2; }
[ $# -eq 1 ] || usage

scripts=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
repo_root=$(dirname "$scripts")
case $1 in
    -h | --help) usage ;;
    --all)
        modules=$(python3 "$scripts/list_modules.py" --comma)
        if [ -z "$modules" ]; then
            echo "The repository has no modules yet: nothing to test."
            exit 0
        fi
        name=all alone=0
        ;;
    *) modules=$1 name=${1//,/_} alone=0; [[ $1 == *,* ]] || alone=1 ;;
esac
demo=${DEMO:-$([ "$name" = all ] && echo 1 || echo 0)}

for module in ${modules//,/ }; do
    if [ ! -f "$repo_root/$module/__manifest__.py" ]; then
        echo "No module $module in $repo_root" >&2
        exit 2
    fi
done

home=${ODOO_HOME:-$repo_root/.ci}
odoo=${ODOO_DIR:-$home/odoo}
oca=${OCA_ADDONS:-$home/oca-addons}
python=${ODOO_PYTHON:-$home/venv/bin/python}
logs=${LOG_DIR:-$home/logs}
export PGHOST=${PGHOST:-localhost} PGPORT=${PGPORT:-5432} PGUSER=${PGUSER:-odoo}
mkdir -p "$logs"

# A neutral name, as in a real installation: the links of the emails carry it.
db=ci_$(date +%s)_$$
log=$logs/${name:0:40}_$db.log
data=$(mktemp -d)
cleanup() {
    rm -rf "$data"
    if [ "${KEEP_DB:-}" = 1 ]; then
        echo "Database kept: $db"
    else
        psql -q -d postgres -c "DROP DATABASE IF EXISTS \"$db\" WITH (FORCE)" || true
    fi
}
trap cleanup EXIT

options=(
    --addons-path="$odoo/addons,$oca,$repo_root"
    --data-dir="$data"
    --database="$db"
    --init="$modules"
    --test-tags="${TEST_TAGS:-/${modules//,/,/}}"
    --http-interface=127.0.0.1
    --http-port="$((20000 + $$ % 30000))"
    --max-cron-threads=0
    --stop-after-init
    --logfile="$log"
)
[ "$demo" = 1 ] && options+=(--with-demo)
[ "$alone" = 1 ] && options+=(--skip-auto-install)

echo "Testing $modules (alone=$alone demo=$demo), log in $log"
start=$SECONDS
status=0
# The password travels in the environment, not in the command line.
# ODOO_RC: a personal ~/.odoorc must not change the result.
ODOO_RC=/dev/null "$python" "$odoo/odoo-bin" "${options[@]}" || status=$?
echo "Odoo finished in $((SECONDS - start)) s with exit code $status"

check=("$log" "$modules")
[ "$alone" = 1 ] && check+=(--forbid)
touch "$log"
python3 "$scripts/check_test_log.py" "${check[@]}" || status=1
exit "$status"
