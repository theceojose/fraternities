# Instalar con Docker

Odoo 19 con los módulos de este repositorio, los de OCA que usan y PostgreSQL 16. Una instalación sirve una sola base de datos, `fraternities`.

```bash
cd docker
cp .env.example .env                 # cambia las dos contraseñas
cp odoo.conf.example odoo.conf       # ajusta workers a tu servidor
docker compose build
docker compose up -d db

# Primera vez: crea la base. Añade a la lista los módulos que quieras.
docker compose run --rm odoo odoo -i l10n_es --load-language es_ES --workers 0 --stop-after-init

docker compose up -d
```

Antes de abrirla al público:

1. **Cambia la contraseña del usuario `admin`.** Odoo lo crea con la contraseña `admin`. Entra en `http://127.0.0.1:8069` desde el propio servidor o por un túnel SSH.
2. Pon delante un proxy inverso con HTTPS que envíe `/websocket` al puerto 8072 y el resto al 8069, y que fije las cabeceras `X-Forwarded-Host`, `X-Forwarded-For` y `X-Forwarded-Proto`. Los dos puertos solo escuchan en `127.0.0.1`. Este repositorio no trae el proxy.
3. Programa copias de los dos volúmenes: `db-data` (la base) y `odoo-data` (los archivos adjuntos). Este repositorio no las hace.

Para actualizar: copia de seguridad, `git pull`, `docker compose build --no-cache`, y después `docker compose run --rm odoo odoo -u all --workers 0 --stop-after-init` con el servicio `odoo` parado.

Las versiones exactas de OCA que lleva la imagen están en `/opt/addons/oca/versions.txt`.
