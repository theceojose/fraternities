#!/usr/bin/env python3
"""Check that the tests notice when a security rule is missing.

It copies a database where the modules are installed, switches off or weakens
one record rule or one line of access rights, and runs the tests. A change
that no test notices ("SURVIVES") is a rule that nobody is watching. One that
could not be tried is "BROKEN", with the last lines of Odoo.

    KEEP_DB=1 scripts/run_tests.sh fraternity          # leaves the database
    scripts/mutate_rules.py DATABASE -- ODOO_COMMAND   # odoo-bin with --addons-path and the connection

Options: --module, --tags (tests to run, the quick ones first; separate the
stages with a space), --rules (without the access rights), --quick (a rule of
all the operations is only taken out of reading), --jobs, --only TEXT. It uses
the PG* variables of psql.
"""

import argparse
import concurrent.futures
import re
import socket
import subprocess
import sys
import threading
import time


def psql(database, sql):
    command = ["psql", "-X", "-q", "-A", "-t", "-F", "\t", "-v", "ON_ERROR_STOP=1", "-d", database, "-c", sql]
    return [line.split("\t") for line in subprocess.run(command, check=True, capture_output=True, text=True).stdout.splitlines()]


def rule_mutations(database, module, quick=False):
    rows = psql(
        database,
        f"""SELECT r.id, d.name, r.perm_read, r.perm_write, r.perm_create, r.perm_unlink, replace(r.domain_force, E'\\n', ' ')
              FROM ir_rule r JOIN ir_model_data d ON d.model = 'ir.rule' AND d.res_id = r.id
             WHERE d.module = '{module}' ORDER BY d.name""",
    )
    for rule_id, name, *perms, domain in rows:
        yield f"{name}: off", f"UPDATE ir_rule SET active = false WHERE id = {rule_id}"
        operations = [op for op, on in zip(("read", "write", "create", "unlink"), perms) if on == "t"]
        if len(operations) > 1:
            for operation in operations[:1] if quick else operations:
                yield f"{name}: not on {operation}", f"UPDATE ir_rule SET perm_{operation} = false WHERE id = {rule_id}"
        # Each condition on its own, replaced by one that is always true.
        for term in re.findall(r"\('[\w.]+', '[^']+', (?:\([^()]*\)|[^()]+)\)", domain):
            weaker = domain.replace(term, "(1, '=', 1)", 1).replace("'", "''")
            if weaker != "[(1, ''='', 1)]":
                yield f"{name}: without {term}", f"UPDATE ir_rule SET domain_force = '{weaker}' WHERE id = {rule_id}"


def access_mutations(database, module):
    rows = psql(
        database,
        f"""SELECT a.id, d.name, a.perm_read AND a.perm_write AND a.perm_create AND a.perm_unlink
              FROM ir_model_access a JOIN ir_model_data d ON d.model = 'ir.model.access' AND d.res_id = a.id
             WHERE d.module = '{module}' ORDER BY d.name""",
    )
    for access_id, name, full in rows:
        if full != "t":
            yield (
                f"{name}: every right",
                f"UPDATE ir_model_access SET perm_read = true, perm_write = true, perm_create = true, perm_unlink = true WHERE id = {access_id}",
            )
        yield f"{name}: removed", f"DELETE FROM ir_model_access WHERE id = {access_id}"


def free_port():
    with socket.socket() as server:
        server.bind(("127.0.0.1", 0))
        return server.getsockname()[1]


COPYING = threading.Lock()  # a database is copied once at a time


def drop(database):
    for _attempt in range(5):
        try:
            return psql("postgres", f'DROP DATABASE IF EXISTS "{database}" WITH (FORCE)')
        except subprocess.CalledProcessError:
            time.sleep(2)  # the server was cleaning it, and only the administrator stops that
    return print("NOT DROPPED", database, flush=True)


def run(database, index, name, sql, stages, odoo):
    """:return: name, the tests that noticed it (None if it could not be tried), and what Odoo said."""
    copy = f"{database}_m{index}"
    try:
        with COPYING:
            drop(copy)
            psql("postgres", f'CREATE DATABASE "{copy}" TEMPLATE "{database}"')
        psql(copy, sql)
        for tags in stages:
            command = [*odoo, "-d", copy, "--test-tags", tags, "--stop-after-init", "--http-interface=127.0.0.1", "--http-port", str(free_port())]
            result = subprocess.run(command, capture_output=True, text=True, check=False)
            if result.returncode:
                output = result.stdout + result.stderr
                # Also "ERROR: setUpClass (module.TestX)": the whole class needs what is missing.
                failed = re.findall(r"(?:FAIL|ERROR): (?:Subtest )?(setUpClass \([\w.]+\)|\w+\.\w+)", output)
                return name, failed or None, output[-2000:]
        return name, [], ""
    except (subprocess.CalledProcessError, OSError) as error:
        return name, None, f"{error} {getattr(error, 'stderr', '')}"
    finally:
        drop(copy)


def main():
    argv = sys.argv[1:]
    if "--" not in argv:
        sys.exit(__doc__)
    split = argv.index("--")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("database")
    parser.add_argument("--module", default="fraternity")
    parser.add_argument("--tags", default="")
    parser.add_argument("--jobs", type=int, default=2)
    parser.add_argument("--only", default="")
    parser.add_argument("--rules", action="store_true")
    parser.add_argument("--quick", action="store_true")
    options = parser.parse_args(argv[:split])
    stages = options.tags.split() or [f"/{options.module}"]
    mutations = [*rule_mutations(options.database, options.module, options.quick)]
    if not options.rules:
        mutations += access_mutations(options.database, options.module)
    mutations = [(name, sql) for name, sql in mutations if options.only in name]
    survivors = broken = 0
    with concurrent.futures.ThreadPoolExecutor(options.jobs) as pool:
        jobs = [pool.submit(run, options.database, index, name, sql, stages, argv[split + 1 :]) for index, (name, sql) in enumerate(mutations)]
        for job in concurrent.futures.as_completed(jobs):
            name, failed, output = job.result()
            if failed is None:
                broken += 1  # it does not hide the result of the rest
                print("BROKEN  ", name, output, flush=True)
                continue
            survivors += not failed
            print("SURVIVES" if not failed else "noticed ", name, "" if not failed else f"({', '.join(sorted(set(failed))[:3])})", flush=True)
    print(f"{survivors} of {len(mutations)} changes were noticed by no test, and {broken} could not be tried")
    return 1 if survivors or broken else 0


if __name__ == "__main__":
    sys.exit(main())
