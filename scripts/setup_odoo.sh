#!/usr/bin/env bash
# Download Odoo and the OCA modules listed in oca_dependencies.txt.
#
#   scripts/setup_odoo.sh <dir>
#
# Result:
#   <dir>/odoo         Odoo source
#   <dir>/oca          OCA repositories
#   <dir>/oca-addons   links to the OCA modules we use, ready for --addons-path
#   <dir>/venv         Python environment with Odoo's requirements.txt
#   <dir>/versions.txt commit of every repository
#
# What is already in <dir> is kept, so a second run is cheap. Remove <dir> to
# get newer versions.
#
# Environment:
#   ODOO_REF   branch or commit of Odoo (default 19.0)
#   PYTHON     interpreter used for the environment (default python3.12)
#   SKIP_ODOO  1: only the OCA modules (used by docker/Dockerfile)
#   SKIP_VENV  1: do not create the Python environment
set -euo pipefail

if [ $# -ne 1 ]; then
    sed -n '2,/^set /p' "$0" | sed '$d; s/^# \{0,1\}//'
    exit 2
fi

repo_root=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
mkdir -p "$1"
target=$(cd "$1" && pwd)

# fetch <url> <ref> <dir>: shallow copy of a branch, tag or commit.
fetch() {
    local url=$1 ref=$2 dir=$3 try
    [ -f "$dir/.complete" ] && return 0
    rm -rf "$dir"
    git init -q "$dir"
    for try in 1 2 3; do
        if git -C "$dir" fetch -q --depth 1 "$url" "$ref"; then
            git -C "$dir" checkout -q FETCH_HEAD
            git -C "$dir" log -1 --format='%H %cs' > "$dir/.complete"
            return 0
        fi
        echo "Could not fetch $url $ref (try $try of 3)" >&2
        sleep $((try * 5))
    done
    return 1
}

: > "$target/versions.txt"
record() { printf '%-30s %s\n' "$1" "$(cat "$2/.complete")" >> "$target/versions.txt"; }

if [ "${SKIP_ODOO:-}" != 1 ]; then
    fetch https://github.com/odoo/odoo "${ODOO_REF:-19.0}" "$target/odoo"
    record odoo "$target/odoo"
fi

rm -rf "$target/oca-addons"
mkdir -p "$target/oca" "$target/oca-addons"
while read -r name ref modules; do
    case $name in '' | '#'*) continue ;; esac
    fetch "https://github.com/OCA/$name" "$ref" "$target/oca/$name"
    record "OCA/$name" "$target/oca/$name"
    for module in $modules; do
        if [ ! -f "$target/oca/$name/$module/__manifest__.py" ]; then
            echo "OCA/$name ($ref) has no module $module" >&2
            exit 1
        fi
        ln -s "../oca/$name/$module" "$target/oca-addons/$module"
    done
done < "$repo_root/oca_dependencies.txt"

if [ "${SKIP_VENV:-}" != 1 ]; then
    [ -x "$target/venv/bin/python" ] || "${PYTHON:-python3.12}" -m venv "$target/venv"
    # Odoo's own list also covers what the OCA modules above import.
    "$target/venv/bin/pip" install -q --disable-pip-version-check -r "$target/odoo/requirements.txt"
fi

cat "$target/versions.txt"
