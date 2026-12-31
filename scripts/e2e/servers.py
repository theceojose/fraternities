"""Where the trial runs: Odoo from its source, or the Docker installation.

Both make the installation as docs/instalacion.md says, with the same
docker/settings.py, and use scripts/backup.sh and scripts/restore.sh.
"""

import os
import secrets
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import requests

REPO = Path(__file__).resolve().parents[2]
MODULES = "l10n_es,fraternity_order_mason,fraternity_account_oca,fraternity_portal,fraternity_event,fraternity_library"
UNWANTED = ["iap", "web_unsplash", "api_doc", "base_install_request"]
SETTINGS = {
    "MAIL_FROM": "avisos@example.com",
    "NEUTRAL_NAME": "Administración",
    "ADMIN_EMAIL": "tecnico@example.com",
    "TIMEZONE": "Europe/Madrid",
}


def free_port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def wait_for(url, seconds=120):
    limit = time.monotonic() + seconds
    while time.monotonic() < limit:
        try:
            if requests.get(f"{url}/web/login", timeout=30, proxies={"http": None}).status_code == 200:
                return
        except requests.ConnectionError:
            pass
        time.sleep(0.5)
    raise RuntimeError(f"{url} does not answer")


def real_errors(log):
    """A connection that a browser left open and idle is not an error."""
    return [
        line for line in log.splitlines()
        if (" ERROR " in line or " CRITICAL " in line) and "Request timed out: TimeoutError" not in line
    ]  # fmt: skip


def run(command, **kwargs):
    result = subprocess.run(command, text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, **kwargs)
    if result.returncode:
        sys.exit(f"{' '.join(map(str, command[:3]))}… failed:\n{result.stdout[-4000:]}")
    return result.stdout


class SourceServer:
    """Odoo from its source: the variables of scripts/run_tests.sh."""

    smtp_host = "127.0.0.1"
    smtp_bind = "127.0.0.1"

    def __init__(self, database=None, keep=False):
        home = Path(os.environ.get("ODOO_HOME", REPO / ".ci"))
        self.odoo = os.environ.get("ODOO_DIR", home / "odoo")
        self.oca = os.environ.get("OCA_ADDONS", home / "oca-addons")
        self.python = os.environ.get("ODOO_PYTHON", home / "venv/bin/python")
        self.env = {
            **os.environ,
            "PGHOST": os.environ.get("PGHOST", "localhost"),
            "PGPORT": os.environ.get("PGPORT", "5432"),
            "PGUSER": os.environ.get("PGUSER", "odoo"),
            "ODOO_RC": "/dev/null",
        }
        self.keep = keep
        self.database = database or f"e2e_{int(time.time())}_{os.getpid()}"
        self.data = Path(tempfile.mkdtemp(prefix="e2e_"))
        self.port = free_port()
        self.url = f"http://127.0.0.1:{self.port}"
        self.log = self.data / "odoo.log"
        self.process = None

    def command(self, *options):
        return [
            str(self.python),
            f"{self.odoo}/odoo-bin",
            *options,
            f"--addons-path={self.odoo}/addons,{self.oca},{REPO}",
            f"--data-dir={self.data}",
        ]

    def install(self, modules=MODULES, template=None, template_data=None):
        """New database with the modules and the settings of the guide.

        :param template: database with the modules already installed, to save
            the minute that they take. They are updated if the code is newer.
        """
        if template:
            run(["createdb", "-T", template, self.database], env=self.env)
            store = self.data / "filestore"
            store.mkdir()
            if template_data:
                shutil.copytree(Path(template_data) / template, store / self.database)
            self.update(",".join(name for name in modules.split(",") if name.startswith("fraternity")))
        else:
            options = [f"--database={self.database}", f"--init={modules}", "--load-language=es_ES", "--stop-after-init", "--no-http"]
            run(self.command(*options), env=self.env)
        run(
            [str(self.python), f"{self.odoo}/odoo-bin", f"--addons-path={self.odoo}/addons,{self.oca},{REPO}", "module",
             "uninstall", *UNWANTED, "-d", self.database, "-D", str(self.data)],
            env=self.env,
        )  # fmt: skip
        password = secrets.token_urlsafe(16)
        with open(REPO / "docker/settings.py") as settings:
            run(
                self.command("shell", "--no-http", f"--database={self.database}", "--log-level=warn"),
                env={**self.env, **SETTINGS, "DOMAIN": self.url, "REPORT_URL": self.url, "ADMIN_PASSWORD": password},
                stdin=settings,
            )
        return SETTINGS["ADMIN_EMAIL"], password

    def update(self, modules):
        run(self.command(f"--database={self.database}", f"--update={modules}", "--stop-after-init", "--no-http"), env=self.env)

    def start(self):
        options = [
            f"--database={self.database}",
            f"--db-filter=^{self.database}$",
            "--no-database-list",
            "--http-interface=127.0.0.1",
            f"--http-port={self.port}",
            "--max-cron-threads=1",
            f"--logfile={self.log}",
        ]
        with open(self.data / "output.log", "w") as output:
            self.process = subprocess.Popen(self.command(*options), env=self.env, start_new_session=True, stdout=output, stderr=output)
        wait_for(self.url)

    def stop(self):
        if self.process:
            self.process.send_signal(signal.SIGINT)
            try:
                self.process.wait(30)
            except subprocess.TimeoutExpired:
                self.process.kill()
            self.process = None

    def errors(self):
        text = self.log.read_text() if self.log.exists() else ""
        return real_errors(text)

    def backup(self, folder, password_file):
        env = {**self.env, "DATABASE": self.database, "DATA_DIR": str(self.data), "PASSWORD_FILE": password_file}
        run([REPO / "scripts/backup.sh", folder], env=env)

    def restore(self, copy, password_file):
        """Another server, with the copy inside."""
        other = SourceServer(database=f"{self.database}_copy", keep=self.keep)
        env = {**other.env, "DATABASE": other.database, "DATA_DIR": str(other.data), "PASSWORD_FILE": password_file}
        env["ODOO"] = f"{other.python} {other.odoo}/odoo-bin --addons-path={other.odoo}/addons,{other.oca},{REPO}"
        run([REPO / "scripts/restore.sh", copy], env=env)
        return other

    def remove(self):
        self.stop()
        if self.keep:
            print(f"  (se conservan la base {self.database} y {self.data})")
            return
        run(["dropdb", "--force", "--if-exists", self.database], env=self.env)
        shutil.rmtree(self.data)


class DockerServer:
    """An installation already made with docker/install.sh, for tests only."""

    smtp_bind = "0.0.0.0"  # noqa: S104 - the container has to reach it

    def __init__(self, folder, restore_folder=None):
        self.folder = Path(folder).resolve()
        self.restore_folder = restore_folder
        settings = dict(
            line.split("=", 1) for line in (self.folder / ".env").read_text().splitlines() if "=" in line and line[0] != "#"
        )
        self.url = f"http://127.0.0.1:{settings['HTTP_PORT']}"
        self.admin = settings["ADMIN_EMAIL"]
        self.project = settings["COMPOSE_PROJECT_NAME"]

    @property
    def smtp_host(self):
        network = run(["docker", "network", "inspect", f"{self.project}_default", "-f", "{{(index .IPAM.Config 0).Gateway}}"])
        return network.strip()

    def install(self, _modules=MODULES, **_options):
        return self.admin, os.environ["ADMIN_PASSWORD"]

    def start(self):
        run(["docker", "compose", "up", "-d"], cwd=self.folder)
        wait_for(self.url)

    def stop(self):
        run(["docker", "compose", "stop", "odoo"], cwd=self.folder)

    def errors(self):
        text = run(["docker", "compose", "logs", "--no-log-prefix", "odoo"], cwd=self.folder)
        return real_errors(text)

    def backup(self, folder, password_file):
        run([self.folder.parent / "scripts/backup.sh", folder], env={**os.environ, "PASSWORD_FILE": password_file})

    def restore(self, copy, password_file):
        if not self.restore_folder:
            sys.exit("--restore-into is missing: the docker/ folder of the installation that receives the copy")
        other = DockerServer(self.restore_folder)
        run(["docker", "compose", "up", "-d", "--wait", "db"], cwd=other.folder)
        run([other.folder.parent / "scripts/restore.sh", copy], env={**os.environ, "PASSWORD_FILE": password_file})
        return other

    def remove(self):
        self.stop()
