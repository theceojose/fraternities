# Prototipo de rendimiento (desechable)

Mide si Odoo 19 aguanta una Gran Logia con 200 compañías independientes en una sola base, antes de escribir el módulo base. No es un módulo, no se instala y nada del proyecto depende de él: se puede borrar cuando sus conclusiones estén aplicadas. Los datos son inventados.

Los límites están escritos al principio de `perf_prototype.py` y se fijaron antes de medir. Los resultados, en `docs/fase0-prototipo.md`.

El script se ejecuta por pasos con `odoo-bin shell` sobre una base **desechable** que ya tenga instalados `account`, `l10n_es` y los módulos de `oca_dependencies.txt`:

```bash
run() { odoo-bin shell -d prototipo --no-http --addons-path=... < scripts/prototype/perf_prototype.py; }

PROTO_STEP=first run                                                        # primera logia
PROTO_STEP=companies run                                                    # las demás, sin plan
PROTO_STEP=charts run                                                       # sus planes, de uno en uno
PROTO_STEP=people run
for i in 0 1 2; do PROTO_STEP=invoices PROTO_WORKER=$i/3 run & done; wait   # un mes de cuotas
PROTO_STEP=measure run
```

Hay que usar la imagen de `docker/` o un entorno con el paquete `phonenumbers`: al crear la primera compañía española, Odoo instala por su cuenta `account_peppol`, que lo necesita y no está en `requirements.txt`.

`PROTO_COMPANIES` cambia el número de logias (200 por defecto) para una prueba corta.
