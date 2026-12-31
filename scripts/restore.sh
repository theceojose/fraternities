#!/usr/bin/env bash
# Put a copy of scripts/backup.sh back into an installation WITHOUT that database.
#
#   scripts/restore.sh <copy>          a rehearsal: it sends no email and runs
#                                      no scheduled task
#   scripts/restore.sh <copy> --real   the real one, after losing the server
#
# With Docker, start only the database first ("docker compose up -d db") and
# start Odoo afterwards. It never replaces a database that exists.
#
# In a rehearsal the second step of the sign-in is off, because its code goes by
# email. The data is real: protect the server like the other one, and delete it
# when you finish.
#
# Environment: PASSWORD_FILE, DATABASE and DATA_DIR as in backup.sh. Without
# Docker, also ODOO: the command that runs odoo-bin, with its options.
set -euo pipefail
umask 077

usage() { sed -n '2,/^set /p' "$0" | sed '$d; s/^# \{0,1\}//'; exit 2; }
[ $# -eq 1 ] || { [ $# -eq 2 ] && [ "$2" = --real ]; } || usage
[ -e "$1" ] || { echo "There is no $1" >&2; exit 1; }
copy=$(cd "$(dirname "$1")" && pwd)/$(basename "$1")
real=${2:-}
database=${DATABASE:-gestion}
compose=$(cd "$(dirname "${BASH_SOURCE[0]}")/../docker" && pwd)

if [ -n "${DATA_DIR:-}" ]; then
    in_db() { "$@"; }
    in_data() { (cd "$DATA_DIR" && "$@"); }
    # On purpose without quotes: it is a command with its options.
    odoo() { ${ODOO:?the command that runs odoo-bin} "$@" -d "$database"; }
else
    cd "$compose"
    in_db() { docker compose --progress quiet exec -T db env PGUSER=odoo "$@"; }
    in_data() { docker compose --progress quiet run --rm -T --no-deps -w /var/lib/odoo --entrypoint "$1" odoo "${@:2}"; }
    odoo() { docker compose --progress quiet run --rm -T odoo odoo "$@" < /dev/null; }
fi

opened='' created=''
finish() {
    local status=$?
    [ -z "$opened" ] || rm -rf "$opened"
    if [ "$status" != 0 ] && [ -n "$created" ]; then
        # Half a database is worse than none: whoever tries again starts clean.
        in_db dropdb --force "$database" && echo "Not restored: the half-made database was removed" >&2
    fi
    exit "$status"
}
trap finish EXIT

if [ -f "$copy" ]; then
    opened=$(mktemp -d)
    gpg --batch --quiet --pinentry-mode loopback --passphrase-file "${PASSWORD_FILE:?the copy is encrypted}" \
        --decrypt "$copy" | tar -x -C "$opened"
    copy=$opened
fi
(cd "$copy" && sha256sum --quiet --check SHA256SUMS)

if in_db psql -d postgres -Atc "SELECT datname FROM pg_database" | grep -qxF "$database"; then
    echo "The database $database already exists here: this script does not replace it" >&2
    exit 1
fi

in_db createdb -T template0 -E UTF8 "$database"
created=1
in_db pg_restore --no-owner --exit-on-error --dbname "$database" < "$copy/database.dump"
# The folder inside the copy has the name of the original database.
in_data mkdir -p "filestore/$database"
in_data tar -xz --strip-components 1 -C "filestore/$database" < "$copy/filestore.tar.gz"

if [ "$real" != --real ]; then
    odoo neutralize
    in_db psql -q -d "$database" -c "DELETE FROM ir_config_parameter WHERE key = 'auth_totp.policy'"
    echo "Restored for a rehearsal: no emails, no scheduled tasks, no code at the sign-in."
else
    echo "Restored."
fi
