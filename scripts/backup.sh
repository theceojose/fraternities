#!/usr/bin/env bash
# Copy the database and its files into one folder.
#
#   scripts/backup.sh <folder for the copies>
#
# With the Docker installation (docker/) it needs nothing else, and people may
# go on working. Each copy is a folder "<database>_<date>" with database.dump,
# filestore.tar.gz and SHA256SUMS. scripts/restore.sh puts it back.
#
# Environment:
#   KEEP_DAYS      remove the copies of this folder older than these days, once
#                  the new one is complete (default: none is removed)
#   PASSWORD_FILE  file with a password: the copy becomes a single file,
#                  encrypted with gpg. Without it anybody who gets the copy
#                  reads everything. Keep the password somewhere else.
#   DATABASE       default gestion
#   DATA_DIR       only without Docker: data directory of Odoo. The connection
#                  comes from PGHOST, PGPORT, PGUSER and PGPASSWORD.
set -euo pipefail
umask 077

[ $# -eq 1 ] || { sed -n '2,/^set /p' "$0" | sed '$d; s/^# \{0,1\}//'; exit 2; }
mkdir -p "$1"
folder=$(cd "$1" && pwd)
database=${DATABASE:-gestion}
compose=$(cd "$(dirname "${BASH_SOURCE[0]}")/../docker" && pwd)
if [ -n "${PASSWORD_FILE:-}" ] && [ ! -s "$PASSWORD_FILE" ]; then
    echo "$PASSWORD_FILE does not exist or is empty" >&2
    exit 1
fi

if [ -n "${DATA_DIR:-}" ]; then
    in_db() { "$@"; }
    in_data() { (cd "$DATA_DIR" && "$@"); }
else
    cd "$compose"
    in_db() { docker compose --progress quiet exec -T db env PGUSER=odoo "$@"; }
    # Works too when Odoo is stopped.
    in_data() { docker compose --progress quiet run --rm -T --no-deps -w /var/lib/odoo --entrypoint "$1" odoo "${@:2}"; }
fi

copy=$folder/${database}_$(date +%Y-%m-%d_%H%M%S)
partial=$copy.partial
trap 'rm -rf "$partial"' EXIT
mkdir "$partial"

# First the database: a file added later is left over, and none is missing.
in_db pg_dump --format=custom --no-owner "$database" > "$partial/database.dump"
in_data mkdir -p "filestore/$database" > /dev/null
in_data tar -cz -C filestore "$database" > "$partial/filestore.tar.gz"

# A copy that cannot be read must fail today, and not when it is needed.
in_db pg_restore --list < "$partial/database.dump" > /dev/null
tar -tzf "$partial/filestore.tar.gz" > /dev/null
(cd "$partial" && sha256sum database.dump filestore.tar.gz > SHA256SUMS)

if [ -n "${PASSWORD_FILE:-}" ]; then
    tar -c -C "$partial" database.dump filestore.tar.gz SHA256SUMS | gpg --batch --yes --quiet --pinentry-mode loopback \
        --passphrase-file "$PASSWORD_FILE" --symmetric --cipher-algo AES256 --output "$partial/copy.gpg"
    mv "$partial/copy.gpg" "$copy.tar.gpg"
    copy=$copy.tar.gpg
else
    mv "$partial" "$copy"
fi

if [ -n "${KEEP_DAYS:-}" ]; then
    find "$folder" -mindepth 1 -maxdepth 1 -name "${database}_20??-??-??_??????*" -mtime "+$KEEP_DAYS" -exec rm -rf {} +
fi
echo "Copy made: $copy ($(du -sh "$copy" | cut -f1))"
