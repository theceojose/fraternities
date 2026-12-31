#!/usr/bin/env python3
"""Static checks that need neither Odoo nor a database.

* every Python file compiles;
* every XML file is well-formed;
* every top-level directory that looks like a module has a manifest, and every
  manifest has a 19.0 version, the expected license, an author, a README and
  no forbidden dependency;
* every text of the Python code is in i18n/es.po, marked as a text of the code:
  without the mark Odoo loads it for the fields and leaves the rest in English.

Exits with 1 and one line per problem when something is wrong.
"""

import ast
import re
import subprocess
import sys
from pathlib import Path
from xml.etree import ElementTree

from list_modules import REPO, list_modules

VERSION = re.compile(r"^19\.0\.\d+\.\d+\.\d+$")
# These applications must never be needed to install the modules.
FORBIDDEN = ("crm", "sale", "hr", "website")
READMES = ("README.md", "README.rst")


def is_forbidden(module):
    return any(module == app or module.startswith(app + "_") for app in FORBIDDEN)


def expected_license(module):
    # Only the bridges to OCA modules are AGPL-3; the rest is LGPL-3.
    return "AGPL-3" if module.endswith("_oca") else "LGPL-3"


def tracked_files():
    """Files known to git plus the new ones that are not ignored."""
    out = subprocess.run(
        ["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard"],
        cwd=REPO,
        check=True,
        capture_output=True,
        text=True,
    ).stdout
    return [p for name in out.split("\0") if name and (p := REPO / name).is_file()]


def check_module(module):
    path = REPO / module
    try:
        manifest = ast.literal_eval((path / "__manifest__.py").read_text("utf-8"))
        assert isinstance(manifest, dict)
    except (ValueError, SyntaxError, AssertionError):
        yield f"{module}: __manifest__.py is not a literal dictionary"
        return
    version = str(manifest.get("version", ""))
    if not VERSION.match(version):
        yield f"{module}: version {version!r} is not 19.0.x.y.z"
    if manifest.get("license") != expected_license(module):
        yield (
            f"{module}: license is {manifest.get('license')!r}, "
            f"expected {expected_license(module)!r}"
        )
    if not manifest.get("author"):
        yield f"{module}: no author"
    if not any((path / name).is_file() and (path / name).stat().st_size for name in READMES):
        yield f"{module}: no README.md or README.rst"
    if not (path / "__init__.py").is_file():
        yield f"{module}: no __init__.py"
    for dependency in manifest.get("depends", []):
        if is_forbidden(dependency):
            yield f"{module}: depends on {dependency}, which is not allowed"


def code_texts(path):
    """Literals in _("...") and env._("...")."""
    for node in ast.walk(ast.parse(path.read_text("utf-8"))):
        if isinstance(node, ast.Call) and node.args and isinstance(node.args[0], ast.Constant):
            name = getattr(node.func, "id", None) or getattr(node.func, "attr", None)
            if name in ("_", "_lt") and isinstance(node.args[0].value, str):
                yield node.args[0].value


def translated_texts(path):
    """Texts of a .po file that have a translation and the mark of the code."""
    found = set()
    for block in path.read_text("utf-8").split("\n\n"):
        texts = {"msgid": "", "msgstr": ""}
        current = None
        for line in block.splitlines():
            if match := re.match(r'(msgid|msgstr) (".*")$', line):
                current = match[1]
                texts[current] = ast.literal_eval(match[2])
            elif line.startswith('"') and current:
                texts[current] += ast.literal_eval(line)
        if texts["msgstr"] and re.search(r"^#\. odoo-(python|javascript)$", block, re.M):
            found.add(texts["msgid"])
    return found


def check_translations(module):
    path = REPO / module
    texts = {
        text
        for file in path.rglob("*.py")
        if file.relative_to(path).parts[0] not in ("tests", "demo")
        for text in code_texts(file)
    }
    po = path / "i18n" / "es.po"
    for text in sorted(texts - (translated_texts(po) if po.is_file() else set())):
        yield f"{module}: without Spanish translation in the code: {text[:80]!r}"


def main():
    problems = []
    python = xml = 0
    for path in tracked_files():
        name = path.relative_to(REPO)
        if path.suffix == ".py":
            python += 1
            try:
                compile(path.read_bytes(), str(name), "exec")
            except (SyntaxError, ValueError) as error:
                problems.append(f"{name}: {error}")
        elif path.suffix == ".xml":
            xml += 1
            try:
                ElementTree.parse(path)
            except ElementTree.ParseError as error:
                problems.append(f"{name}: {error}")
        # A module without its manifest would otherwise be skipped in silence.
        if len(name.parts) == 2 and name.parts[1] == "__init__.py":
            if not (path.parent / "__manifest__.py").is_file():
                problems.append(f"{name.parts[0]}: has __init__.py but no __manifest__.py")

    modules = list_modules()
    for module in modules:
        problems.extend(check_module(module))
        problems.extend(check_translations(module))

    for problem in problems:
        print(f"ERROR {problem}")
    print(
        f"{python} Python files, {xml} XML files, {len(modules)} modules: "
        f"{len(problems)} problem(s)"
    )
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
