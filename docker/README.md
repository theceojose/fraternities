# Instalación con Docker

Odoo 19 con los módulos de este repositorio, los de OCA que usan y PostgreSQL 16. La guía completa, con lo
que hay que decidir antes, está en [docs/instalacion.md](../docs/instalacion.md).

| Archivo | Para qué |
|---|---|
| `.env.example` | Copiar a `.env`: contraseñas, dominio, remitente y puertos |
| `odoo.conf.example` | Copiar a `odoo.conf`: procesos y nombre de la base |
| `install.sh` | Crea la base una sola vez, con los módulos y los ajustes |
| `settings.py` | Los ajustes que aplica `install.sh` |
| `Caddyfile` | HTTPS, solo con `docker compose --profile https up -d` |
| `Dockerfile`, `docker-compose.yml` | La imagen y los servicios |

`./install.sh` pone lo que necesita una logia. Con `./install.sh fraternity_grand_oca` prepara una Gran Logia con sus
logias dentro, y con `./install.sh fraternity_exchange`, una logia con su propio Odoo que se conecta a su Gran Logia.

Una instalación sirve una sola base, `gestion`. Los puertos de Odoo solo escuchan en `127.0.0.1`. Las
contraseñas de `.env` y los datos no van a git. Copias y restauración: `scripts/backup.sh` y
`scripts/restore.sh`.

Los datos viven en los volúmenes `db-data` y `odoo-data`. **`docker compose down -v` los borra.**
