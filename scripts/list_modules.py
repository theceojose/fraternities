#!/usr/bin/env python3
"""Print the Odoo modules of this repository as a JSON list.

A module is a top-level directory with a ``__manifest__.py``. The list is
sorted, and it is ``[]`` when the repository has no modules yet.

    scripts/list_modules.py            ["fraternity", "fraternity_account"]
    scripts/list_modules.py --comma    fraternity,fraternity_account
"""

import json
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent


def list_modules(root=REPO):
    return sorted(p.parent.name for p in Path(root).glob("*/__manifest__.py"))


if __name__ == "__main__":
    modules = list_modules()
    print(",".join(modules) if "--comma" in sys.argv[1:] else json.dumps(modules))
