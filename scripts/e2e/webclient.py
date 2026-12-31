"""Use Odoo as a person does, without a browser.

It signs in with a password (and the code that arrives by email), opens the
menus that the user has, and fills in the same forms: a field or a button that
is not on the screen, or is read only there, cannot be used. Nothing here uses
a right that the person lacks.

What it does not do: run JavaScript. The look of a page is not checked.
"""

import datetime
import difflib
import email
import email.policy
import html
import itertools
import re
import socketserver
import threading
import time
from urllib.parse import urlsplit, urlunsplit

import lxml.html
import requests
from dateutil.relativedelta import relativedelta
from lxml import etree


class Problem(Exception):
    """Something that the person would see as a failure."""


class ServerError(Problem):
    """Odoo answered with an error window."""

    def __init__(self, error):
        data = error.get("data") or {}
        self.name = data.get("name", "")
        self.trace = data.get("debug", "")
        super().__init__(f"{self.name.rsplit('.', 1)[-1]}: {data.get('message') or error.get('message')}")


# Six digits that are not a color.
CODE = r"(?<![\w#])\d{6}(?!\w)"


# Mail -------------------------------------------------------------------------


class _Smtp(socketserver.StreamRequestHandler):
    def _say(self, text):
        self.wfile.write(text.encode() + b"\r\n")

    def handle(self):
        self._say("220 test")
        recipients = []
        while line := self.rfile.readline():
            verb = line[:4].upper()
            if verb == b"EHLO" or verb == b"HELO":
                self._say("250 test")
            elif verb == b"RCPT":
                recipients.append(re.search(rb"<([^>]*)>", line).group(1).decode().lower())
                self._say("250 ok")
            elif verb == b"DATA":
                self._say("354 go on")
                lines = []
                while (part := self.rfile.readline()) not in (b".\r\n", b""):
                    lines.append(part[1:] if part.startswith(b"..") else part)
                self.server.mailbox._deliver(recipients, b"".join(lines))
                recipients = []
                self._say("250 ok")
            elif verb == b"QUIT":
                self._say("221 bye")
                return
            else:
                self._say("250 ok")


class Mail:
    def __init__(self, recipients, raw):
        self.recipients = recipients
        self.raw = raw
        self.message = email.message_from_bytes(raw, policy=email.policy.default)
        self.subject = str(self.message["subject"] or "")
        self.sender = str(self.message["from"] or "")
        self.parts = [
            part.get_content() for part in self.message.walk() if part.get_content_maintype() == "text"
        ]
        self.files = [part.get_filename() for part in self.message.walk() if part.get_filename()]
        headers = "\n".join(f"{name}: {value}" for name, value in self.message.items())
        self.text = "\n".join(self.parts)
        self.everything = f"{headers}\n{self.text}"

    def link(self, pattern):
        for part in self.parts:
            for link in re.findall(r"https?://[^\s\"'<>]+", part):
                if re.search(pattern, link):
                    return html.unescape(link)
        raise Problem(f"The email “{self.subject}” has no link like {pattern}")


class Mailbox:
    """Mail server that delivers nothing: it keeps what Odoo sends."""

    def __init__(self, host="127.0.0.1"):
        self.mails = []
        self._news = threading.Condition()
        server = type("Server", (socketserver.ThreadingTCPServer,), {"allow_reuse_address": True, "daemon_threads": True})
        self.server = server((host, 0), _Smtp)
        self.server.mailbox = self
        self.port = self.server.server_address[1]
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def _deliver(self, recipients, raw):
        with self._news:
            self.mails.append(Mail(recipients, raw))
            self._news.notify_all()

    def __len__(self):
        return len(self.mails)

    def wait(self, address, pattern="", since=0, seconds=60):
        """First email for this address, after position ``since``, that has the pattern."""

        def find():
            for mail in self.mails[since:]:
                if address.lower() in mail.recipients and re.search(pattern, mail.text):
                    return mail
            return None

        with self._news:
            mail = self._news.wait_for(find, timeout=seconds)
        if not mail:
            raise Problem(f"No email arrived for {address} in {seconds} s")
        return mail


# Expressions of the views --------------------------------------------------------


class _Names(dict):
    """Names of an expression; a dotted ``parent.x`` works too."""

    def __getattr__(self, name):
        return self[name]


def evaluate(expression, names):
    if not isinstance(expression, str):
        return expression
    text = expression.strip()
    if not text:
        return None
    scope = {
        "context_today": datetime.date.today,
        "datetime": datetime,
        "relativedelta": relativedelta,
        "time": time,
        "true": True,
        "false": False,
        "len": len,
        "set": set,
        **names,
    }
    return eval(text, {"__builtins__": {}}, scope)  # noqa: S307 - the views of our own server


def is_true(expression, names):
    if expression in (None, "", "0", "False", "false"):
        return False
    if expression in ("1", "True", "true"):
        return True
    return bool(evaluate(expression, names))


# Client -------------------------------------------------------------------------


class Client:
    """A person with a browser."""

    def __init__(self, url, mailbox=None, language="es-ES"):
        self.url = url.rstrip("/")
        self.mailbox = mailbox
        self.http = requests.Session()
        self.http.trust_env = False
        self.http.headers["Accept-Language"] = language
        self.http.headers["User-Agent"] = "Mozilla/5.0 (X11; Linux x86_64) Chrome/140.0"
        self.context = {}
        self.uid = None
        self._ids = itertools.count(1)

    # Pages

    def local(self, link):
        """The same link, on the server that is being tried."""
        parts, here = urlsplit(link), urlsplit(self.url)
        return urlunsplit((here.scheme, here.netloc, parts.path, parts.query, ""))

    def get(self, path, status=200, **kwargs):
        response = self.http.get(self.local(path), timeout=180, **kwargs)
        if status and response.status_code != status:
            text = " ".join(lxml.html.fromstring(response.text or "<p/>").text_content().split())[-300:]
            raise Problem(f"{path} answers {response.status_code}, and {status} was expected: {text}")
        return response

    def page(self, path, status=200):
        response = self.get(path, status=status)
        document = lxml.html.fromstring(response.text)
        document.address = response.url
        return document

    def submit(self, page, action, status=200, **values):
        """Fill in the form of the page that goes to ``action`` and send it."""
        forms = [form for form in page.iter("form") if action in (form.get("action") or page.address)]
        if not forms:
            raise Problem(f"The page {page.address} has no form for {action}")
        form = forms[0]
        data = {
            node.get("name"): node.get("value") or ""
            for node in form.iter("input")
            if node.get("name") and node.get("type") not in ("submit", "checkbox", "radio")
        }
        names = {node.get("name") for node in form.iter("input", "textarea", "select", "button")}
        if missing := values.keys() - names:
            raise Problem(f"The form {action} has no field {', '.join(missing)}")
        data.update(values)
        response = self.http.post(self.local(form.get("action") or page.address), data=data, timeout=180)
        if response.status_code != status:
            raise Problem(f"The form {action} answers {response.status_code}")
        document = lxml.html.fromstring(response.text)
        document.address = response.url
        return document

    # Sign in

    def sign_in(self, login, password, code_by_email=False):
        page = self.page("/web/login")
        since = len(self.mailbox) if self.mailbox else 0
        page = self.submit(page, "/web/login", login=login, password=password)
        if "/web/login/totp" in page.address:
            if not code_by_email:
                raise Problem("The sign-in asks for a code, and it was not expected")
            mail = self.mailbox.wait(login, CODE, since=since)
            code = re.search(CODE, mail.text).group()
            page = self.submit(page, "", totp_token=code)
            code_by_email = False
        if "/web/login" in page.address:
            alert = page.xpath("string(//*[contains(@class, 'alert')])").strip()
            raise Problem(f"The sign-in was refused: {alert}")
        if code_by_email:
            raise Problem("The sign-in asked for no code")
        self._start()
        return page

    def choose_password(self, mail, password):
        """Open the link of the invitation and choose the password."""
        page = self.page(mail.link(r"token="))
        page = self.submit(page, "", password=password, confirm_password=password)
        if errors := page.xpath("//*[contains(@class, 'alert-danger')]"):
            raise Problem(errors[0].text_content().strip())

    def _start(self):
        info = self.rpc("/web/session/get_session_info")
        self.uid = info["uid"]
        self.is_internal = info.get("is_internal_user")
        self.context = dict(info["user_context"])
        companies = info.get("user_companies")
        if companies:
            self.companies = {int(key): value["name"] for key, value in companies["allowed_companies"].items()}
            self.context["allowed_company_ids"] = [companies["current_company"]]

    def choose_companies(self, *names):
        """The selector at the top of the screen. The first one is the main one."""
        self._start()
        self.context["allowed_company_ids"] = [
            next(key for key, name in self.companies.items() if name == wanted) for wanted in names
        ]

    # Calls

    def rpc(self, path, **params):
        response = self.http.post(
            f"{self.url}{path}",
            json={"jsonrpc": "2.0", "method": "call", "id": next(self._ids), "params": params},
            timeout=300,
        )
        if response.status_code != 200:
            raise Problem(f"{path} answers {response.status_code}")
        answer = response.json()
        if "error" in answer:
            raise ServerError(answer["error"])
        return answer.get("result")

    def call(self, model, method, *args, context=None, **kwargs):
        kwargs["context"] = {**self.context, **(context or {})}
        return self.rpc(f"/web/dataset/call_kw/{model}/{method}", model=model, method=method, args=list(args), kwargs=kwargs)

    def press(self, model, method, ids, context=None):
        """A button of type object."""
        kwargs = {"context": {**self.context, **(context or {})}}
        return self.rpc(f"/web/dataset/call_button/{model}/{method}", model=model, method=method, args=[ids], kwargs=kwargs)

    def report(self, name, ids):
        response = self.get(f"/report/pdf/{name}/{','.join(map(str, ids))}")
        if not response.content.startswith(b"%PDF"):
            raise Problem(f"{name} is not a PDF")
        return response.content

    # Menus and actions

    def load_menus(self):
        """Menus with an action: {"Fraternity / Miembros / …": action id}."""
        tree = self.http.get(f"{self.url}/web/webclient/load_menus", timeout=180).json()
        found = {}

        def walk(menu, path):
            if menu.get("actionID"):
                found.setdefault(" / ".join(path), menu["actionID"])
            for child in menu["children"]:
                walk(tree[str(child)], [*path, tree[str(child)]["name"]])

        for app in tree["root"]["children"]:
            walk(tree[str(app)], [tree[str(app)]["name"]])
        return found

    def menu(self, path):
        menus = self.load_menus()
        if path not in menus:
            near = difflib.get_close_matches(path, menus, 4, 0.4)
            raise Problem(f"The menu “{path}” is not on the screen. Similar: {', '.join(near)}")
        return self.open(menus[path])

    def open(self, action, context=None, **names):
        """Follow an action as the client does: a List, a Form or something else."""
        if isinstance(action, int | str):
            loaded = self.rpc("/web/action/load", action_id=action, context={**self.context, **(context or {})})
            if not loaded:
                raise Problem(f"The action {action} cannot be opened")
            action = loaded
        if action["type"] == "ir.actions.server":
            action = self.rpc("/web/action/run", action_id=action["id"], context={**self.context, **(context or {})})
        if not action or action["type"] != "ir.actions.act_window":
            return action
        scope = {"uid": self.uid, "active_id": False, "active_ids": [], **self.context, **names}
        given = evaluate(action.get("context") or "{}", scope) or {}
        action["context"] = {**given, **(context or {})}
        action["domain"] = evaluate(action.get("domain") or "[]", {**scope, **action["context"]}) or []
        modes = [mode for mode in action.get("view_mode", "list,form").split(",") if mode]
        action.setdefault("views", [[False, mode] for mode in modes])
        if action["views"][0][1] == "form":
            return Form(self, action, action.get("res_id") or None)
        return List(self, action)

    def get_views(self, action):
        """What the client asks for before it shows anything."""
        views = [[view or False, kind] for view, kind in action["views"]]
        if not any(kind == "search" for _view, kind in views):
            search = action.get("search_view_id") or [False]
            views.append([search[0] if isinstance(search, list | tuple) else search, "search"])
        options = {"toolbar": True, "load_filters": action.get("target") != "new", "action_id": action.get("id") or False}
        return self.call(action["res_model"], "get_views", views, options=options, context=action["context"])

    def check_menu(self, path, action_id):
        """Open a menu, its first records and every view. Returns what it is."""
        if self.rpc("/web/action/load", action_id=action_id, context=self.context).get("res_model") == "board.board":
            return "client"  # the dashboard of each user, which the client builds
        screen = self.open(action_id)
        if isinstance(screen, dict) or screen is None:
            return "client" if screen and screen["type"] == "ir.actions.client" else "other"
        if isinstance(screen, Form):
            return "form"
        for kind in screen.kinds:
            screen.show(kind)
        screen.check_filters()
        if "form" in screen.kinds:
            if screen.records:
                screen.open(screen.records[0]["id"])
            arch = screen.archs[screen.kinds[0]]
            if screen.context.get("create", True) and is_true(arch.get("create", "1"), {}):
                screen.open(None)
        return screen.kinds[0]


# Screens ------------------------------------------------------------------------


def field_nodes(arch):
    """Fields of a view, without those of the lists inside it."""
    for node in arch:
        if node.tag == "field":
            yield node
        elif isinstance(node.tag, str) and node.tag != "groupby":
            yield from field_nodes(node)


def specification(arch, model, models, depth=0):
    """What the client asks to read, from the fields of the view."""
    result = {}
    for node in field_nodes(arch):
        name = node.get("name")
        field = models[model]["fields"].get(name)
        if field is None:
            raise Problem(f"The view of {model} shows a field without its description: {name}")
        result.setdefault(name, {})
        if field["type"] in ("many2one", "reference"):
            result[name] = {"fields": {"display_name": {}}}
        elif field["type"] in ("one2many", "many2many"):
            inner = [child for child in node if child.tag in ("list", "kanban", "form")]
            nested = {}
            for child in inner:
                nested.update(specification(child, field["relation"], models, depth + 1))
            result[name] = {"fields": nested or {"display_name": {}}}
    return result


class Screen:
    def __init__(self, client, action):
        self.client = client
        self.action = action
        self.model = action["res_model"]
        self.context = action["context"]
        loaded = client.get_views(action)
        self.models = loaded["models"]
        self.archs = {kind: etree.fromstring(view["arch"]) for kind, view in loaded["views"].items()}
        self.kinds = [kind for _view, kind in action["views"] if kind != "search"]

    def fields(self, model=None):
        return self.models[model or self.model]["fields"]


class List(Screen):
    def __init__(self, client, action):
        super().__init__(client, action)
        self.records = []
        self.show(self.kinds[0])

    def _names(self):
        context = {**self.client.context, **self.context}
        return {"uid": self.client.uid, **context, "context": context, "active_id": False, "active_ids": []}

    def _filters(self):
        return {node.get("name"): node for node in self.archs["search"].iter("filter") if node.get("name")}

    def _default_domain(self):
        """The filters that the action turns on."""
        domain = list(self.action["domain"])
        filters = self._filters()
        for key, value in self.context.items():
            name = key.removeprefix("search_default_")
            if name == key or not value:
                continue
            if name in filters:
                domain += evaluate(filters[name].get("domain") or "[]", self._names()) or []
            elif name in self.fields():
                domain.append((name, "=", value))
        return domain

    def show(self, kind=None, domain=None, limit=80):
        kind = kind or self.kinds[0]
        arch = self.archs[kind]
        domain = self._default_domain() if domain is None else [*self.action["domain"], *domain]
        if kind in ("list", "kanban"):
            spec = specification(arch, self.model, self.models)
            answer = self.client.call(
                self.model, "web_search_read", domain=domain, specification=spec, limit=limit,
                count_limit=10001, order=arch.get("default_order") or "", context=self.context,
            )  # fmt: skip
            self.records = answer["records"]
            self.count = answer["length"]
        elif kind == "calendar":
            names = {arch.get("date_start"), arch.get("date_stop") or arch.get("date_start"), "display_name"}
            names |= {node.get("name") for node in field_nodes(arch)}
            self.client.call(self.model, "search_read", domain, sorted(names), context=self.context)
        elif kind in ("graph", "pivot"):
            measures = [node.get("name") for node in field_nodes(arch) if node.get("type") == "measure"]
            groups = [node.get("name") for node in field_nodes(arch) if node.get("type") in ("row", "col") or not node.get("type")]
            self._read_groups(domain, groups[0] if groups else None, measures)
        return self

    def _read_groups(self, domain, group, measures):
        kind = self.fields().get((group or "").split(":")[0], {}).get("type")
        if group and kind in (None, "properties"):
            return
        if kind in ("date", "datetime") and ":" not in group:
            group += ":month"
        aggregates = ["__count", *(f"{name}:sum" for name in measures)]
        self.client.call(
            self.model, "formatted_read_group", domain, groupby=[group] if group else [], aggregates=aggregates, context=self.context
        )

    def check_filters(self):
        """Press each filter and each grouping of the search box."""
        for name, node in self._filters().items():
            if is_true(node.get("invisible"), self._names()) or not node.get("domain"):
                group = (evaluate(node.get("context") or "{}", self._names()) or {}).get("group_by")
                if group:
                    self._read_groups(self.action["domain"], group if isinstance(group, str) else group[0], [])
                continue
            domain = evaluate(node.get("domain"), self._names())
            try:
                self.client.call(self.model, "search_count", [*self.action["domain"], *domain], context=self.context)
            except ServerError as error:
                raise Problem(f"Filter {name}: {error}") from error

    def find(self, **values):
        """The only row with these values."""
        self.show(domain=[(name, "=", value) for name, value in values.items()])
        if len(self.records) != 1:
            raise Problem(f"{len(self.records)} rows with {values}")
        return self.records[0]

    def open(self, record_id):
        """Click on a row. The form asks for its own view if there is another."""
        action = {**self.action, "views": [view for view in self.action["views"] if view[1] == "form"] or [[False, "form"]]}
        return Form(self.client, action, record_id)

    def new(self):
        if not is_true(self.archs[self.kinds[0]].get("create", "1"), {}):
            raise Problem(f"{self.model}: the list has no “New” button")
        return self.open(None)

    def add_row(self, **values):
        """“New” in a list that is written in its place."""
        arch = self.archs[self.kinds[0]]
        if not arch.get("editable") or not is_true(arch.get("create", "1"), {}):
            raise Problem(f"{self.model}: the list is not written in its place")
        row = Form.__new__(Form)
        row.client, row.action, row.model, row.context, row.models = self.client, self.action, self.model, self.context, self.models
        row.arch, row.spec = arch, specification(arch, self.model, self.models)
        return row.load(None).set(**values).save()

    def press(self, method, ids):
        """Mark some rows and press a button of the header."""
        nodes = [node for node in self.archs["list"].xpath("header/button") if node.get("name") == method]
        if not nodes:
            raise Problem(f"{self.model}: the button {method} is not on the list")
        extra = evaluate(nodes[0].get("context") or "{}", {**self._names(), "active_ids": ids}) or {}
        return self.client.press(self.model, method, ids, {**self.context, **extra, "active_ids": ids, "active_id": ids[0], "active_model": self.model})


class Form(Screen):
    def __init__(self, client, action, record_id=None):
        super().__init__(client, action)
        self.arch = self.archs["form"]
        self.spec = specification(self.arch, self.model, self.models)
        self.load(record_id)

    # Reading

    def load(self, record_id):
        self.id = record_id
        self.changes = {}
        if record_id:
            records = self.client.call(self.model, "web_read", [record_id], specification=self.spec, context=self.context)
            if not records:
                raise Problem(f"{self.model} {record_id} is not there")
            self.values = {name: self._read(name, value) for name, value in records[0].items() if name != "id"}
        else:
            if not is_true(self.arch.get("create", "1"), {}):
                raise Problem(f"{self.model}: this form does not create")
            self.values = {name: self._empty(name) for name in self.spec}
            answer = self.client.call(self.model, "onchange", [], {}, [], self.spec, context=self.context)
            self._update(answer.get("value") or {})
        return self

    def _empty(self, name):
        return [] if self.fields()[name]["type"] in ("one2many", "many2many") else False

    def _read(self, name, value, model=None):
        """many2one as its id; x2many as the list of rows."""
        field = self.models.get(model or self.model, {"fields": {}})["fields"].get(name, {"type": "char"})
        if field["type"] == "many2one":
            if isinstance(value, dict):
                self.labels = getattr(self, "labels", {})
                self.labels[field["relation"], value["id"]] = value.get("display_name")
                return value["id"]
            return value or False
        return value

    def _update(self, values):
        for name, value in values.items():
            field = self.fields()[name]
            if field["type"] in ("one2many", "many2many"):
                self._apply_commands(name, value)
                self.changes[name] = True
            else:
                self.values[name] = self._read(name, value)
                self.changes[name] = True

    def _apply_commands(self, name, commands):
        relation = self.fields()[name]["relation"]
        rows = [dict(row) if isinstance(row, dict) else {"id": row} for row in self.values[name]]
        for command in commands:
            code, key, *rest = command
            values = rest[0] if rest else False
            if code == 0:
                clean = {k: self._read(k, v, relation) for k, v in values.items()}
                rows.append({**clean, "id": False, "_new": key or f"virtual_{next(self.client._ids)}", "_changes": set(clean)})
            elif code == 1:
                for row in rows:
                    if key in (row.get("id"), row.get("_new")):
                        clean = {k: self._read(k, v, relation) for k, v in values.items()}
                        row.update(clean)
                        row.setdefault("_changes", set()).update(clean)
            elif code in (2, 3):
                rows = [row for row in rows if key not in (row.get("id"), row.get("_new"))]
            elif code == 4:
                rows.append({**(values or {}), "id": key, "_linked": True})
            elif code == 5:
                rows = []
            elif code == 6:
                rows = [{"id": item, "_linked": True} for item in values]
        self.values[name] = rows

    def label(self, name):
        """Name of the record that a many2one shows."""
        field = self.fields()[name]
        return self.labels.get((field["relation"], self.values[name]))

    def names(self):
        """Values for the conditions of the view."""
        values = {}
        for name, value in self.values.items():
            field = self.fields()[name]
            values[name] = [row.get("id") if isinstance(row, dict) else row for row in value] if field["type"] in ("one2many", "many2many") else value
        return _Names({"uid": self.client.uid, "context": {**self.client.context, **self.context}, "active_id": self.id, "id": self.id or False, **values})

    # What is on the screen

    def _is_shown(self, node, names):
        for item in (node, *node.iterancestors()):
            if item is not node and item.tag == "field":
                break  # the rest is about the record that contains this one
            if is_true(item.get("invisible"), names) or is_true(item.get("column_invisible"), names):
                return False
        return True

    def _nodes(self, name):
        return [node for node in field_nodes(self.arch) if node.get("name") == name]

    def shows(self, name):
        names = self.names()
        return any(self._is_shown(node, names) for node in self._nodes(name))

    def _check_editable(self, name):
        names = self.names()
        field = self.fields().get(name)
        # The end of a period is written in the box of its start.
        nodes = [node for node in field_nodes(self.arch) if f"'end_date_field': '{name}'" in node.get("options", "")] or self._nodes(name)
        if not nodes:
            raise Problem(f"{self.model}: the field {name} is not in the form")
        shown = [node for node in nodes if self._is_shown(node, names)]
        if not shown:
            raise Problem(f"{self.model}: the field {name} is hidden now")
        for node in shown:
            readonly = node.get("readonly")
            if not (is_true(readonly, names) if readonly is not None else field.get("readonly")):
                return node
        raise Problem(f"{self.model}: the field {name} is read only now")

    # Writing

    def set(self, **values):
        for name, value in values.items():
            node = self._check_editable(name)
            kind = self.fields()[name]["type"]
            if kind == "many2many":
                value = [{"id": item, "_linked": True} for item in value]
            elif kind == "many2one" and isinstance(value, str):
                value = self.search(name, value)
            self.values[name] = value
            self.changes[name] = True
            if is_true(node.get("on_change"), {}):
                self._onchange(name)
        return self

    def set_file(self, name, filename, content):
        """The file field writes the name of the file in another one."""
        node = self._check_editable(name)
        if node.get("filename"):
            self.values[node.get("filename")] = filename
            self.changes[node.get("filename")] = True
        return self.set(**{name: content})

    def search(self, name, text, node=None, model=None, names=None):
        """Type in a many2one and choose the only answer."""
        field = self.fields(model)[name]
        node = node if node is not None else self._nodes(name)[0]
        names = names or self.names()
        domain = node.get("domain") or field.get("domain") or "[]"
        domain = evaluate(domain, {**self.client.context, **names}) or []
        context = {**self.context, **(evaluate(node.get("context") or "{}", {**self.client.context, **names}) or {})}
        found = self.client.call(field["relation"], "web_name_search", text, {"display_name": {}}, domain=domain, limit=8, context=context)
        exact = [row for row in found if row["display_name"] == text]
        found = exact or found
        if len(found) != 1:
            found = found or self.client.call(field["relation"], "web_name_search", "", {"display_name": {}}, domain=domain, limit=8, context=context)
            raise Problem(f"{self.model}.{name}: “{text}” is not one of {[row['display_name'] for row in found]}")
        return found[0]["id"]

    def _is_sent(self, nodes, field, names):
        """The client does not save what is read only on the screen."""
        for node in nodes:
            readonly = node.get("readonly")
            fixed = is_true(readonly, names) if readonly is not None else field.get("readonly")
            if not fixed or is_true(node.get("force_save"), names):
                return True
        return False

    def _to_send(self, only_changes, for_save=False):
        result = {}
        names = self.names()
        for name, value in self.values.items():
            if only_changes and name not in self.changes:
                continue
            field = self.fields()[name]
            if for_save and not self._is_sent(self._nodes(name), field, names):
                continue
            result[name] = self._commands(name, for_save) if field["type"] in ("one2many", "many2many") else value
        return result

    def _commands(self, name, for_save=False):
        relation = self.fields()[name]["relation"]
        relations = self.fields(relation) if relation in self.models else {}
        inner = [child for node in self._nodes(name) for child in node if child.tag in ("list", "form", "kanban")]
        parent = self.names()
        commands = []
        for row in self.values[name]:
            values = {}
            scope = _Names({**row, "parent": parent, "context": self.context})
            for key in row.get("_changes", ()):
                value = row[key]
                nodes = [node for arch in inner for node in field_nodes(arch) if node.get("name") == key]
                if for_save and not self._is_sent(nodes, relations.get(key, {}), scope):
                    continue
                if relations.get(key, {}).get("type") in ("one2many", "many2many"):
                    value = [[4, item["id"] if isinstance(item, dict) else item] for item in value or [] if not isinstance(item, list | tuple)] or [
                        item for item in value or [] if isinstance(item, list | tuple)
                    ]
                values[key] = value
            if row.get("_new"):
                commands.append([0, row["_new"], values])
            elif values:
                commands.append([1, row["id"], values])
            elif row.get("_linked"):
                commands.append([4, row["id"], False])
        return commands

    def _onchange(self, *names):
        values = self._to_send(only_changes=bool(self.id))
        ids = [self.id] if self.id else []
        answer = self.client.call(self.model, "onchange", ids, values, list(names), self.spec, context=self.context)
        self.warning = answer.get("warning")
        self._update(answer.get("value") or {})

    def add_line(self, name, /, **values):
        """“Add a line” of a list inside the form."""
        node = self._check_editable(name)
        relation = self.fields()[name]["relation"]
        views = [child for child in node if child.tag in ("form", "list")]
        editable = [child for child in views if child.tag == "list" and child.get("editable")]
        arch = (editable or [child for child in views if child.tag == "form"] or views)[0]
        spec = specification(arch, relation, self.models)
        parent = self.names()
        given = evaluate(node.get("context") or "{}", {**self.client.context, **parent}) or {}
        context = {**self.context, **given}
        inverse = self.fields()[name].get("relation_field")
        answer = self.client.call(relation, "onchange", [], {}, [], spec, context=context)
        row = {key: self._read(key, value, relation) for key, value in (answer.get("value") or {}).items()}
        for key, value in values.items():
            nodes = [item for item in field_nodes(arch) if item.get("name") == key]
            scope = _Names({**dict.fromkeys(spec, False), **row, "parent": parent, "id": False, "context": context})
            nodes = [
                item for item in nodes
                if self._is_shown(item, scope) and not is_true(item.get("readonly"), scope)
            ]  # fmt: skip
            if not nodes:
                raise Problem(f"{relation}: {key} cannot be written in the line")
            field = self.fields(relation)[key]
            if field["type"] == "many2one" and isinstance(value, str):
                value = self.search(key, value, nodes[0], relation, scope)
            elif field["type"] == "many2many":
                value = [{"id": item} for item in value]
            row[key] = value
        row.pop(inverse, None)
        self.values[name].append({**row, "id": False, "_new": f"virtual_{next(self.client._ids)}", "_changes": set(row)})
        self.changes[name] = True
        self._onchange(name)
        return self

    def edit_line(self, name, row_id, /, **values):
        node = self._check_editable(name)
        relation = self.fields()[name]["relation"]
        arch = next(child for child in node if child.tag == "list")
        row = next(row for row in self.values[name] if row_id in (row["id"], row.get("_new")))
        scope = _Names({**row, "parent": self.names(), "context": self.context})
        for key, value in values.items():
            nodes = [item for item in field_nodes(arch) if item.get("name") == key]
            if not nodes or is_true(nodes[0].get("readonly"), scope):
                raise Problem(f"{relation}: {key} cannot be written in the line")
            row[key] = value
            row.setdefault("_changes", set()).add(key)
        self.changes[name] = True
        return self

    def save(self):
        names = self.names()
        for node in field_nodes(self.arch):
            name = node.get("name")
            required = node.get("required")
            field = self.fields()[name]
            needed = is_true(required, names) if required is not None else field.get("required")
            readonly = is_true(node.get("readonly"), names) if node.get("readonly") is not None else field.get("readonly")
            if needed and not readonly and self.values.get(name) in (False, None, "", []) and field["type"] not in ("boolean", "integer", "float", "monetary"):
                raise Problem(f"{self.model}: the field {name} is required")
        values = self._to_send(only_changes=bool(self.id), for_save=True)
        answer = self.client.call(
            self.model, "web_save", [self.id] if self.id else [], values, specification=self.spec, context=self.context
        )
        self.id = answer[0]["id"]
        self.changes = {}
        self.values = {name: self._read(name, value) for name, value in answer[0].items() if name != "id"}
        return self

    # Buttons

    def press(self, method, **after):
        """Press a button of the form: it saves first, as the client does."""
        nodes = [node for node in self.arch.iter("button") if node.get("name") == str(method) and not any(p.tag == "field" for p in node.iterancestors())]
        if not nodes:
            raise Problem(f"{self.model}: the button {method} is not in the form")
        names = self.names()
        shown = [node for node in nodes if self._is_shown(node, names)]
        if not shown:
            raise Problem(f"{self.model}: the button {method} is hidden now")
        if self.changes or not self.id:
            self.save()
        names = self.names()
        extra = evaluate(shown[0].get("context") or "{}", {**self.client.context, **self.context, **names}) or {}
        context = {**{k: v for k, v in self.context.items() if not k.startswith("search_default_")}, **extra}
        if shown[0].get("type") == "action":
            return self.client.open(int(method), context={**extra, "active_id": self.id, "active_ids": [self.id], "active_model": self.model}, active_id=self.id)
        action = self.client.press(self.model, method, [self.id], context)
        if self.action.get("target") != "new" and not (isinstance(action, dict) and action.get("target") == "new"):
            self.load(self.id)
        return self.follow(action)

    def save_settings(self):
        """The Save button of the settings, which the client adds by itself."""
        self.save()
        return self.client.press(self.model, "execute", [self.id], self.context)

    def press_line(self, name, row_id, method):
        """Press the button of a row of a list inside the form."""
        node = next(node for node in self._nodes(name) if self._is_shown(node, self.names()))
        relation = self.fields()[name]["relation"]
        row = next(row for row in self.values[name] if row["id"] == row_id)
        scope = _Names({**row, "parent": self.names(), "context": self.context})
        buttons = [
            button for button in node.iter("button")
            if button.get("name") == method and not is_true(button.get("invisible"), scope) and not is_true(button.get("column_invisible"), scope)
        ]  # fmt: skip
        if not buttons:
            raise Problem(f"{relation}: the button {method} is not in the row")
        action = self.client.press(relation, method, [row_id], self.context)
        self.load(self.id)
        return self.follow(action)

    def follow(self, action):
        if not isinstance(action, dict) or not action.get("type"):
            return action
        if action["type"] == "ir.actions.act_window":
            action.setdefault("context", {})
            if (action["res_model"], action.get("res_id")) == (self.model, self.id):
                return self.load(self.id)  # a wizard that opens itself again
            return self.client.open(action, active_id=self.id)
        return action

    def print(self, action):
        """Download the PDF of a report action."""
        if action.get("type") != "ir.actions.report":
            raise Problem("The button does not print")
        ids = (action.get("context") or {}).get("active_ids") or [self.id]
        return self.client.report(action["report_name"], ids)
