# Fase 0: prototipo de rendimiento con 200 logias

**Resultado: las ocho operaciones medidas quedan por debajo de su límite.** Una base de Odoo 19 con 200 compañías independientes responde bien para lo que se midió. Lo que condiciona el diseño no es la velocidad, sino cómo se crean las compañías y qué contactos ve cada logia.

Medido el 31 de diciembre de 2026. El script es desechable y está en `scripts/prototype/`.

## Resultados

Tiempos en segundos. "Primera" es la primera llamada con las cachés del servidor vacías; "mediana", la de las llamadas siguientes. Para pasar, las dos deben estar bajo el límite.

Con un mes de cuotas (6.000 facturas):

| Operación | Límite | Primera | Mediana | Resultado |
|---|---|---|---|---|
| Crear una compañía más con su plan contable | 30 | 9,55 | 8,99 | Pasa |
| Lista de 80 contactos, tesorero de una logia | 1 | 0,61 | 0,08 | Pasa |
| Lista de 80 contactos, usuario con 200 compañías y una activa | 1 | 0,14 | 0,06 | Pasa |
| Lista de 80 contactos, usuario con 200 compañías activas | 1 | 0,17 | 0,07 | Pasa |
| Emitir las 30 cuotas del mes de una logia (crear y publicar) | 10 | 2,09 | 1,47 | Pasa |
| Lista de 80 facturas, usuario con 200 compañías activas | 1 | 0,10 | 0,06 | Pasa |
| Facturas agrupadas por compañía, 200 activas (80 grupos) | 2 | 0,04 | 0,02 | Pasa |
| Panel de contabilidad, 200 activas (80 diarios) | 5 | 0,59 | 0,22 | Pasa |

Con doce meses de cuotas (72.000 facturas) solo cambia de forma apreciable la lista de facturas:

| Operación | Límite | Primera | Mediana | Resultado |
|---|---|---|---|---|
| Lista de 80 facturas, 200 activas | 1 | 0,41 | 0,36 | Pasa |
| Lista de 80 facturas, tesorero de una logia | sin límite | 0,30 | 0,19 | Informativo |
| Facturas agrupadas por compañía | 2 | 0,10 | 0,08 | Pasa |
| Emitir 30 cuotas | 10 | 1,93 | 1,33 | Pasa |
| Crear una compañía más con su plan | 30 | 8,84 | 8,17 | Pasa |

La lista pasa de 9 a 89 consultas. No se investigó la causa; puede influir que las doce facturas de cada miembro sean idénticas, fecha incluida.

Por HTTP, con el servidor en un solo proceso y un mes de cuotas, el usuario de 200 compañías abre sesión en 0,6 s, carga la página de inicio en 0,1 a 0,2 s (29 KB, frente a 6 KB del tesorero) y pide cada lista en 0,05 s o menos.

## Cómo se midió

- **Máquina:** contenedor con 4 CPU (Intel Xeon a 2,8 GHz) y 15 GB de memoria, compartido con otros procesos. Carga media entre 1,3 y 3,1 durante las mediciones.
- **Programas:** imagen oficial `odoo:19.0` (19.0-20261223) y PostgreSQL 16.16 con `shared_buffers = 1GB`, `work_mem = 32MB` y **`fsync = off`**. Esto último acelera las escrituras: en un servidor real, crear compañías y emitir facturas tardará algo más.
- **Datos, todos inventados:** 200 compañías sin matriz, cada una con el plan español para entidades sin fines lucrativos (`es_assec`, unas 690 cuentas), siete diarios (banco y caja incluidos) y 30 contactos: 6.000 en total. 20 tesoreros con una sola compañía y un usuario de solo lectura con las 200. Cuotas de 25 € sin impuestos.
- **Medición:** desde `odoo-bin shell`, con los permisos de cada usuario y los mismos campos que pide la vista del cliente web. No incluye el tiempo del navegador. Las cuotas se midieron en cinco logias y las compañías nuevas, en tres.
- **Límites:** se escribieron y se guardaron en git (commit `df3065f`) antes de medir. Después hubo ensayos con una base vacía y con 20 compañías, que obligaron a cambiar cómo se cargan los datos, no los límites.

### Cómo se cargaron los 200 planes

Se intentó con tres procesos y **no se puede**: chocan entre sí (ver más abajo). Se cargaron uno a uno, sin clonar ninguno. Los últimos 181 tardaron 24 minutos, unos 8 s cada uno. Las facturas sí se emitieron con tres procesos sin choques: las 6.000 de un mes en minuto y medio.

Entre 20 y 50 compañías la carga subió a 10 u 11 s por plan. Más de un tercio era una sola consulta de Odoo sobre `account_group`, que no tiene índice por compañía. Con un índice añadido durante la carga bajó a unos 7 s. Con las 200 ya creadas se quitó el índice y el tiempo fue el mismo, así que todas las cifras de las tablas son de Odoo sin modificar salvo la carga inicial. No hace falta añadirlo; queda anotado por si la creación de logias se vuelve lenta.

## Módulos de OCA juntos

Los 16 módulos de `oca_dependencies.txt` **se instalaron juntos** con `account`, `event` y `l10n_es` en una base vacía, en minuto y medio, sin ningún `ERROR` ni avisos sobre los módulos en el log. El único aviso fue de configuración (una carpeta de módulos vacía). No se ejecutaron las pruebas propias de esos módulos ni se probaron sus pantallas con 200 compañías.

| Repositorio | Commit | Módulos |
|---|---|---|
| account-budgeting | `1b8dc8ca` | account_budget_oca 19.0.1.3.0 |
| account-financial-reporting | `5c895986` | account_financial_report 19.0.1.0.2 |
| account-financial-tools | `c0723ffb` | account_lock_date_update 19.0.1.0.0 |
| account-reconcile | `4866ab54` | account_reconcile_oca 19.0.1.2.4, account_statement_base 19.0.1.0.1 |
| bank-statement-import | `07eb9465` | account_statement_import_base 19.0.1.1.0, _file 19.0.1.0.1, _ofx 19.0.1.0.0, _sheet_file 19.0.2.0.6, _sheet_file_xlsx 19.0.2.0.0 |
| mis-builder | `ed6414a1` | mis_builder 19.0.1.2.2, mis_builder_budget 19.0.1.0.1 |
| multi-company | `3617774e` | account_invoice_inter_company 19.0.1.0.7 |
| reporting-engine | `8f62a3d5` | report_xlsx 19.0.1.0.4 |
| server-tools | `c302c1b8` | auditlog 19.0.2.0.2 |
| server-ux | `44155013` | date_range 19.0.1.0.4 |

Todos se declaran AGPL-3 salvo `account_budget_oca`, `account_statement_base`, `account_statement_import_base`, `account_statement_import_file` y `date_range`, que son LGPL-3.

## Qué significa para el diseño

1. **Crear la compañía y cargar `es_assec` en la misma transacción.** Si se guarda una compañía española sin plan, Odoo le carga por su cuenta el de pymes (`es_pymes`), y cambiarlo después costó otros 7 s.
2. **Crear las logias de una en una.** Dos altas a la vez del mismo usuario chocan, porque Odoo escribe en ese usuario. Dos cargas de plan a la vez también, porque escriben en productos compartidos de `l10n_es`. Un asistente para dar de alta muchas logias debe trabajar en cola, unos 9 s por logia.
3. **La primera compañía española instala módulos sola.** Al crearla, Odoo instala `account_peppol`, `account_peppol_response` y `account_edi_proxy_client`, y reinicia el registro (13 s). Conviene crearla durante la instalación y no con la gente dentro. `account_peppol` necesita el paquete de Python `phonenumbers`: la imagen oficial lo trae, pero `requirements.txt` de Odoo no, y sin él la creación falla.
4. **Un contacto no es privado por tener compañía.** El tesorero de una logia con 30 miembros ve 254 contactos. Los otros 224 son las fichas de las demás compañías y de todos los usuarios internos: la regla de Odoo sobre `res.partner` deja ver a cualquiera los contactos sin compañía y los de los usuarios internos. Quien tenga usuario interno en una logia aparece, con nombre y correo, ante las otras 199. Los datos de pertenencia deben ir en un modelo propio con su regla por compañía, no en `res.partner`, y los miembros deben usar el portal y no usuarios internos.
5. **El usuario de la Gran Logia puede tener las 200 compañías asignadas.** No hizo falta un mecanismo especial para que las listas respondan. Los modelos propios deben llevar `company_id` con índice y reglas simples por compañía.
6. **Emitir las cuotas en lote, por logia.** Con 30 facturas por lote hay margen de sobra. Las 200 logias seguidas serían unos cinco minutos en un solo proceso: es trabajo para una tarea programada que guarde logia a logia, no para un botón.

## Lo que no se midió

Varios usuarios a la vez, el envío de correos y la generación de PDF, los informes contables de OCA con 200 compañías, `auditlog` con reglas activas, la conciliación bancaria, varios años de historia y un servidor real con `fsync` activo.

## Medida con los módulos terminados

31 de diciembre de 2026, con los once módulos instalados, 200 logias y 6.000 miembros inventados, en
la misma máquina y con `odoo-bin shell`. Los límites son los de arriba: una lista, menos de 1 s.
Segundos, primera vez / mediana de cinco:

| Operación | Primera | Mediana |
|---|---|---|
| Lista de miembros, secretario | 0,015 | 0,007 |
| Lista de miembros, supervisión con 201 compañías | 0,033 | 0,026 |
| Miembros agrupados por logia, supervisión | 0,022 | 0,022 |
| Buscar por apellido, supervisión | 0,016 | 0,015 |
| Contactos, secretario | 0,036 | 0,017 |
| Lista de cuerpos, supervisión | 0,019 | 0,014 |
| Abrir una afiliación, secretario | 0,010 | 0,005 |

El secretario encuentra 33 contactos, los de su logia; con Odoo sin estos módulos veía 254.
Los datos se crearon directamente en la base, sin planes contables. No se midió con varias personas
a la vez.
