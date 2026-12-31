#!/usr/bin/env python3
"""Decide from an Odoo log whether a test run was good.

    scripts/check_test_log.py <log> <module>[,<module>...] [--forbid]

Odoo's exit code alone is not enough: it is 0 when no test ran at all, and
also when something logged an error outside a test. This fails when

* a line has level ERROR or CRITICAL;
* a test failed or raised an error;
* the run did not reach its end;
* a module with a ``tests`` directory ran no test;
* with ``--forbid``, a forbidden application was installed as an indirect
  dependency.
"""

import re
import sys
from collections import Counter

from lint import is_forbidden
from list_modules import REPO

LINE = re.compile(r"^\d{4}-\d\d-\d\d \d\d:\d\d:\d\d,\d+ \d+ (?P<level>[A-Z]+) \S+ (?P<logger>\S+): ")
STARTED = re.compile(r" odoo\.addons\.(\w+)\.tests\.\S+: Starting \w+\.test")
SUMMARY = re.compile(r"(\d+) failed, (\d+) error\(s\) of (\d+) tests")
LOADED = re.compile(r" odoo\.modules\.loading: Module (\w+) loaded in ")


def main(log, modules, forbid):
    problems, warnings = [], []
    started, installed = Counter(), set()
    summary = None
    finished = False
    with open(log, encoding="utf-8", errors="replace") as lines:
        for line in lines:
            if match := LINE.match(line):
                if match["level"] in ("ERROR", "CRITICAL"):
                    problems.append(line.rstrip()[:400])
                elif match["level"] == "WARNING":
                    warnings.append(line.rstrip()[:400])
            if match := STARTED.search(line):
                started[match[1]] += 1
            elif match := LOADED.search(line):
                installed.add(match[1])
            elif match := SUMMARY.search(line):
                summary = tuple(int(n) for n in match.groups())
            elif "odoo.registry: Registry loaded in" in line:
                finished = True

    if not finished:
        problems.append("Odoo did not finish loading the modules")
    if summary and (summary[0] or summary[1]):
        problems.append(f"{summary[0]} test(s) failed, {summary[1]} with error")
    for module in modules:
        if module not in installed:
            problems.append(f"{module}: was not installed")
        if (REPO / module / "tests").is_dir() and not started[module]:
            problems.append(f"{module}: has a tests directory but ran no test")
    if forbid:
        for module in sorted(filter(is_forbidden, installed)):
            problems.append(f"{module} was installed as a dependency, which is not allowed")

    for warning in warnings:
        print(f"WARNING {warning}")
    for problem in problems:
        print(f"ERROR {problem}")
    counts = ", ".join(f"{module} {started[module]}" for module in modules)
    print(f"{len(installed)} modules loaded; tests started: {counts}; {len(problems)} problem(s)")
    return 1 if problems else 0


if __name__ == "__main__":
    if len(sys.argv) < 3:
        sys.exit(__doc__)
    sys.exit(main(sys.argv[1], sys.argv[2].split(","), "--forbid" in sys.argv[3:]))
