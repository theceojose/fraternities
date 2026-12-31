# Desarrollo y pruebas

## Qué comprueba el CI

`.github/workflows/tests.yml` se ejecuta en cada push a `19.0` y en cada pull request hacia `19.0`:

| Trabajo | Qué hace |
|---|---|
| `lint` | Compila el Python, comprueba que el XML está bien formado y revisa cada manifiesto: versión `19.0.x.y.z`, autor, licencia (LGPL-3; AGPL-3 en los módulos `*_oca`), README, los textos del código traducidos en `i18n/es.po` y ninguna dependencia de `crm`, `sale`, `hr` o `website` |
| `test <módulo>` | Uno por módulo: lo instala **solo** en una base vacía, sin datos de demostración, y ejecuta sus pruebas |
| `test --all` | Todos los módulos juntos, con datos de demostración, y las pruebas de todos |
| `result` | Resume los anteriores. Es el que conviene exigir en la protección de la rama |

La lista de módulos sale de las carpetas con `__manifest__.py`, así que un módulo nuevo entra sin tocar el workflow. Sin módulos solo se ejecutan `lint`, `prepare` y `result`.

Una prueba se da por mala si falla un test, si Odoo escribe un `ERROR` en el log, si un módulo tiene carpeta `tests` y no ejecutó ninguna, o si al instalarlo solo arrastra `crm`, `sale`, `hr` o `website`. Un test que provoca un error a propósito debe capturarlo con `assertLogs` o `mute_logger`.

En GitHub, el código de Odoo y de OCA se guarda en caché y se renueva cada semana, o antes si cambia `oca_dependencies.txt`.

## Hacer lo mismo en local

Hace falta Python 3.12, git, PostgreSQL 16 con un usuario que pueda crear bases (no vale `postgres`: Odoo lo rechaza) y, en Debian o Ubuntu, los paquetes `libldap2-dev libpq-dev libsasl2-dev`.

```bash
scripts/setup_odoo.sh .ci          # una vez: Odoo, OCA y entorno de Python
python3 scripts/lint.py
scripts/run_tests.sh fraternity    # un módulo, solo
scripts/run_tests.sh --all         # todos juntos, con demo
```

Los valores por defecto se cambian con variables de entorno:

| Variable | Por defecto | Uso |
|---|---|---|
| `ODOO_HOME` | `.ci` | Carpeta creada por `setup_odoo.sh` |
| `ODOO_DIR` | `$ODOO_HOME/odoo` | Código de Odoo |
| `OCA_ADDONS` | `$ODOO_HOME/oca-addons` | Módulos de OCA |
| `ODOO_PYTHON` | `$ODOO_HOME/venv/bin/python` | Intérprete |
| `PGHOST`, `PGPORT`, `PGUSER`, `PGPASSWORD` | `localhost`, `5432`, `odoo`, vacío | Conexión |
| `DEMO` | `0` con un módulo, `1` con `--all` | Datos de demostración |
| `TEST_TAGS` | `/módulo` | Para ejecutar solo algunas pruebas, por ejemplo `/fraternity:TestMember` |
| `KEEP_DB` | vacío | `1` conserva la base para inspeccionarla |
| `LOG_DIR` | `$ODOO_HOME/logs` | Logs completos |

Desde Odoo 19 las bases se crean **sin** datos de demostración; se piden con `--with-demo`.

Si creas a mano una compañía española en el entorno local, Odoo intenta instalar `account_peppol` y falla porque necesita el paquete `phonenumbers`, que no está en `requirements.txt`. En las pruebas no ocurre: Odoo desactiva esa instalación automática. Para trabajar a mano con compañías españolas usa la imagen de `docker/`, que sí lo trae.

## El recorrido de una logia entera

`scripts/e2e/first_lodge.py` arranca un servidor de verdad y hace el año de una logia inventada como lo
harían sus cargos: cada uno entra con su contraseña y el código del correo, y solo puede usar los campos y
botones que tiene en pantalla. Encuentra lo que las pruebas de un módulo no ven, porque estas suelen preparar
los datos como superusuario. No está en el CI: tarda entre tres y siete minutos.

```bash
scripts/e2e/first_lodge.py --out /tmp/salida       # con las mismas variables que run_tests.sh
```

`--out` guarda los PDF, las páginas del portal, los correos y los menús de cada cargo. `--template BASE` parte
de una base con los módulos ya instalados. `webclient.py` y `servers.py` sirven para escribir otros
recorridos. Para crear la compañía española hace falta el paquete `phonenumbers`. No ejecuta JavaScript, así
que el aspecto y los componentes de la pantalla hay que mirarlos en un navegador.

`scripts/e2e/grand_lodge.py` hace lo mismo con una Gran Logia, una provincia y tres logias, en unos siete minutos, y abre
todos los menús de quince accesos. `scripts/e2e/two_systems.sh` arranca dos servidores y los conecta. Con
`--template`, los módulos de la base de partida se actualizan antes de empezar.

## Módulos de OCA

`oca_dependencies.txt` lista cada repositorio, la rama o el commit y los módulos que usamos, incluidas sus dependencias dentro de OCA. Para fijar una versión basta con poner el commit completo en lugar de `19.0`. `setup_odoo.sh` se detiene si un módulo de la lista no existe.

## ¿Vigila alguna prueba cada regla?

`scripts/mutate_rules.py` copia una base instalada, quita o afloja una regla de acceso cada vez y ejecuta las pruebas. Una regla que se puede quitar sin que falle nada («SURVIVES») no la vigila nadie. Tarda unos veinte minutos con tres procesos, así que se usa al cambiar `security/`, no en el CI. `--module` elige el módulo, `--rules` deja fuera los permisos de `ir.model.access.csv` y `--only TEXTO` limita los cambios.

```bash
KEEP_DB=1 scripts/run_tests.sh fraternity
scripts/mutate_rules.py BASE --jobs 3 --tags "/fraternity:TestWall,/fraternity:TestAccessMatrix /fraternity" -- \
    .ci/venv/bin/python .ci/odoo/odoo-bin --addons-path=.ci/odoo/addons,.ci/oca-addons,.
```
