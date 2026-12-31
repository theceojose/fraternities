# Instalación

Para alguien con soltura en un servidor Linux y Docker, aunque no conozca Odoo. Al terminar habrá una
logia lista para que su secretario cargue la lista de miembros, o una Gran Logia lista para crear las suyas.

Lo marcado con **[sin probar]** no se ha ejecutado al escribir esta guía. El resto se hizo el 31 de
diciembre de 2026 en una máquina de pruebas, con datos inventados y sin dominio público. Los nombres
de menús y botones son los del programa en español.

## 1. Antes de instalar nada

**Hable con un abogado antes de meter datos reales.** Saber que alguien pertenece a una de estas
órdenes puede revelar sus creencias, y la ley protege ese dato más que otros. Lo que sigue es lo que
el diseño da por hecho, y es justo lo que el abogado tiene que confirmar:

- **Artículo 9 de la LOPDGDD (España).** El consentimiento, por sí solo, no basta para tratar datos
  cuyo fin principal es identificar creencias. La base propuesta es la excepción de las asociaciones
  filosóficas o religiosas, que cubre a miembros, antiguos miembros y contactos habituales. Comunicar
  datos fuera de la entidad sí pide consentimiento.
- **Artículo 32 de la LOPDGDD.** Borrar no es archivar: el dato se bloquea, no lo ve nadie, y se
  destruye al vencer el plazo. El programa lo hace así, pero el plazo lo fija usted (paso 6).
- Pregunte también si la Gran Logia cuenta como «fuera» cuando la logia es una asociación aparte,
  cómo tratar a los candidatos y qué debe firmar cada miembro.

**País y proveedor.** Busque un proveedor que aloje los datos en la Unión Europea si la logia está en
ella, y que firme un contrato de encargado del tratamiento. En otro país mire primero su ley: hay
lugares donde estas órdenes no están reconocidas.

**Quién lo administra.** Quien tiene el servidor puede leerlo todo, digan lo que digan los permisos.
Debe ser alguien de confianza, distinto del secretario y del Gran Secretario, y su acceso es solo para
mantener. No ocupa ningún cargo en el programa.

**Nombres neutros.** El dominio, el remitente de los correos y el nombre de la base salen en enlaces y
mensajes. Nada de «logia», ni el nombre ni el número. Sirve algo como `gestion.example.com`. La base ya
se llama `gestion`.

**Servidor.** La configuración de ejemplo está pensada para 2 CPU y 4 GB de memoria, que es un punto de
partida y no una medida. Hacen falta Docker con Compose, y los puertos 80 y 443 abiertos.

## 2. Instalar

```bash
git clone -b 19.0 https://github.com/theceojose/fraternities.git
cd fraternities/docker
cp .env.example .env               # rellénelo entero; cada valor lleva su explicación
cp odoo.conf.example odoo.conf     # ajuste «workers» a su servidor
docker compose build
./install.sh                       # pide la contraseña del administrador técnico (una Gran Logia: vea la tabla)
docker compose up -d
```

`install.sh` tardó entre dos y cuatro minutos. Además de crear la base:

- pone como administrador su `ADMIN_EMAIL` con la contraseña que escriba, así que `admin`/`admin` nunca
  queda abierto;
- desinstala lo que habla con servidores ajenos: el envío de cartas por correo postal (`snailmail`), los
  SMS, el buscador de empresas y las fotos en línea;
- desactiva el aviso semanal a Odoo (que incluye el nombre de la base y la dirección), la consulta de
  números de IVA y el resumen de cifras por correo;
- fija la dirección pública, el nombre neutro y el remitente.

### Qué módulos lleva cada caso

| Caso | Orden | Módulos |
|---|---|---|
| Una logia | `./install.sh` | `l10n_es`, `fraternity_order_mason`, `fraternity_account_oca`, `fraternity_portal`, `fraternity_event` y `fraternity_library`. Los demás (`fraternity`, `fraternity_account`) entran solos |
| Gran Logia con sus logias dentro | `./install.sh fraternity_grand_oca` | Los de arriba y `fraternity_grand_oca`, que trae `fraternity_grand` (supervisión, solicitudes, capitación), `fraternity_return` y los de OCA para presupuestos, comparación y registro de exportaciones |
| Logia con su propio Odoo, conectada a su Gran Logia | `./install.sh fraternity_exchange` | Los de una logia y `fraternity_exchange`, que trae `fraternity_return`. No lleva `fraternity_grand` |
| Gran Logia que además tiene logias conectadas | `./install.sh fraternity_grand_oca fraternity_exchange` | Los dos anteriores. Vale también añadir `fraternity_exchange` después |

El orden no importa: cada módulo instala antes lo que necesita. Para añadir otro después:

```bash
docker compose stop odoo
docker compose run --rm odoo odoo -i nombre_del_modulo --workers 0 --stop-after-init
docker compose up -d
```

Fuera de España, sustituya `l10n_es` en `install.sh` por el módulo contable de su país. **[sin probar]**

## 3. Abrirlo con HTTPS

Apunte el dominio a su servidor y arranque el proxy que viene incluido:

```bash
docker compose --profile https up -d
```

Es [Caddy](https://caddyserver.com): pide el certificado y lo renueva solo. Envía `/websocket` al puerto
8072 y el resto al 8069, y cierra las puertas que aquí no usa nadie (`/xmlrpc`, `/jsonrpc`, `/json`,
`/doc` y `/web/database`). Se probó con un certificado local; **pedir uno público está [sin probar]**.

Si ya tiene otro proxy, haga lo mismo que `docker/Caddyfile`. Odoo solo escucha en `127.0.0.1`.

## 4. Correo

1. En su proveedor de correo cree el buzón del remitente (`MAIL_FROM`) y uno por cargo, por ejemplo
   `secretario@`, `tesorero@` y `presidencia@` en el dominio neutro. Deben ser buzones de la logia, no de
   la persona: al cambiar el cargo, cambia quien los lee.
2. Entre como administrador, añada `?debug=1` a la dirección (`https://su-dominio/odoo?debug=1`) y abra
   **Ajustes > Técnico > Correo electrónico > Servidores de correo de salida > Nuevo**. Elija primero el
   cifrado, porque cambia el puerto, y después escriba el servidor, el usuario y la contraseña.
3. Pulse **Probar conexión**. Sin correo no funcionan las invitaciones ni el segundo paso.

Todos los mensajes salen con el nombre neutro y sin decir de qué se trata. En el ensayo salieron 189 y
ninguno nombraba la logia, la orden ni un grado, tampoco en las cabeceras. Configure en su dominio SPF,
DKIM y DMARC, o acabarán en la carpeta de spam. **[sin probar]**

## 5. Segundo paso para todos

Con el correo ya probado: **Ajustes > Ajustes generales**, marque **Forzar la autenticación de dos
factores**, elija **Todos los usuarios** y guarde. Desde entonces cada persona recibe un código por correo
al entrar, salvo que use una aplicación de códigos.

> No lo active antes de probar el correo: nadie podría entrar, tampoco usted.

## 6. Crear la logia

1. **La compañía.** **Ajustes > Usuarios y compañías > Compañías > Nuevo.** Nombre legal de la asociación,
   país y una imagen. Sin imagen propia, las facturas salen con un «Your logo» de muestra. La primera
   compañía española tarda unos 20 segundos: Odoo instala por su cuenta `account_peppol`, que
   necesita el paquete `phonenumbers` (la imagen de Docker lo trae). Hágalo antes de que entre nadie:
   con el servidor ocupado, Odoo puede repetir el paso y decir que el nombre ya existe. Si lo dice, busque
   la compañía en la lista antes de crear otra, porque puede estar ya creada.

   La compañía «Administración», que ya existe, es la que enseña la página de entrada. Déjela neutra.
2. **Elija las dos compañías** en el selector de arriba a la derecha, con la de la logia como principal. Si
   no, el programa dirá que no tiene permiso para tocar su contacto.
3. **El cuerpo superior.** **Fraternidad > Cuerpos > Nuevo:** la Gran Logia, con la compañía
   «Administración». En su pestaña **Jurisdicción** decida:
   - **Matrículas**: si se escriben al recibirlas o si las pone el programa;
   - **Meses de conservación**: cuánto se guardan los datos bloqueados antes de destruirlos (60 si no lo
     cambia; pregúntelo al abogado);
   - **Espera después de un rechazo (meses)**: 12 si no lo cambia.
4. **La logia.** Otro cuerpo, con su número, que depende de la Gran Logia y lleva su propia compañía. No
   se puede cambiar de compañía cuando ya tenga miembros.
5. **La tesorería.** En la ficha de la logia, **Preparar tesorería**. En España propone el plan contable de
   entidades sin fines lucrativos. Escriba el IBAN. El plan ya no cambia después del primer asiento.
6. **Los tres primeros cargos.** **Fraternidad > Configuración > Añadir un primer cargo**, una vez por
   persona: datos, matrícula, fechas de sus grados, cargo y desde cuándo. Hacen falta secretario, tesorero
   y quien preside. Los tres deben ser Maestros.
7. **Sus accesos.** En la ficha de la logia, pestaña **Accesos**, una línea por cargo con el buzón del
   cargo. Guarde y pulse **Abrir acceso** en cada una. Cada persona recibe un enlace y elige su contraseña.

A partir de aquí trabaja el secretario: [manual del secretario](manual-secretario.md),
[del tesorero](manual-tesorero.md), [de quien preside](manual-quien-preside.md) y
[del miembro](manual-miembro.md).

El nombre neutro de los correos se cambia, con `?debug=1`, en **Ajustes > Técnico > Parámetros > Parámetros
del sistema**, clave `fraternity.neutral_name`.

### Gran Logia

Aquí el administrador solo pone en marcha la Gran Logia. Las logias las crea después el Gran Secretario.

1. **La compañía y el cuerpo.** Siga los pasos 1, 2, 3 y 5 de arriba, con dos cambios: la Gran Logia lleva **su
   propia compañía** y no «Administración», y la tesorería que se prepara es la suya. El plan contable que elija
   será el que proponga a cada logia nueva.
2. **Los tres primeros cargos.** **Fraternidad > Configuración > Añadir un primer cargo**: Gran Maestro, Gran
   Secretario y Gran Tesorero. En **Clase** elija «Directa», que es quien pertenece a la Gran Logia y no a una
   logia desde aquí.
3. **Dos accesos por cargo, con dos buzones.** En la ficha de la Gran Logia, pestaña **Accesos**, dos líneas para
   cada uno. En **Uso**: «Trabaja en su cuerpo», que escribe solo en la Gran Logia, y «Lee los cuerpos de debajo»,
   que lee todas las logias y no escribe en ninguna. Son seis buzones. Guarde y pulse **Abrir acceso** en cada una.

   Al abrir el del Gran Secretario se marca sola la casilla **Contesta aquí las solicitudes** (pestaña
   **Jurisdicción**): desde entonces los secretarios ya no apuntan a mano las cartas de la Gran Logia.
4. **Las reglas**, que ya no son cosa del administrador. El Gran Tesorero escribe las tarifas de capitación y las
   cuotas de una logia nueva; el Gran Secretario, los tipos de diploma y las obediencias reconocidas. Mejor antes
   de crear la primera logia, porque recibe esas cuotas al nacer.

Siga con los manuales del [Gran Secretario](manual-gran-secretario.md), del
[Gran Maestro](manual-gran-maestro.md) y del [Gran Tesorero](manual-gran-tesorero.md).

**Cuánto tarda.** Crear una logia, con su compañía y su plan contable, llevó de seis a diez segundos en la máquina
de pruebas. Con la cola se crean una detrás de otra y nadie espera.

**Si más tarde hay que tocar los accesos de una logia** (un buzón nuevo, o un cargo que no estaba en su carta),
lo hace el administrador: en **Ajustes > Usuarios y compañías > Usuarios** añada la compañía de esa logia a su
propio usuario, elíjala arriba a la derecha, cambie la pestaña **Accesos** de la logia y vuelva a quitársela. Las
logias que crea el Gran Secretario no le dan acceso a nadie más, tampoco al administrador.

**Quién ve qué.** Lo que cada logia puede leer de las otras es nada. La Gran Logia lee miembros y cuentas, y los
candidatos y las actas solo con un motivo que la logia ve. Cuéntelo así a las logias antes de cargar datos, y
pregunte al abogado qué base tiene esa lectura cuando la logia es una asociación aparte.

### Logia con su propio Odoo

Para la logia que quiere su propio servidor. Las que trabajan dentro de la Gran Logia no lo necesitan.

**En la Gran Logia**

1. La logia tiene que existir como cuerpo. El Gran Secretario la crea con su carta patente, **sin buzones**: nadie
   entrará aquí por ella.
2. **Fraternidad > Otros sistemas > Conexiones > Nuevo:** «Un cuerpo por debajo del nuestro», la logia y **Dar un
   código**. Se enseña una sola vez, sirve una vez y caduca a las 48 horas. Dícteselo por teléfono al secretario.

**En la logia**

1. Instálela como una logia normal, con `fraternity_exchange`, y con el **mismo número** que en la Gran Logia. El
   cuerpo superior del paso 3 es la Gran Logia.
2. **Otros sistemas > Conexiones > Nuevo:** «Nuestro cuerpo superior», la dirección de la Gran Logia
   (`https://…`) y **Conectar**. Lea la lista de datos que van a salir, márquela y escriba el código.

**Los dos secretarios** se llaman y se leen los seis grupos de números que aparecen en la conexión. Si son iguales,
cada uno pulsa **Los números coinciden**. Si uno difiere, alguien está en medio: **Cortar la conexión**.

La logia empieza declarando a todos sus miembros: **Cuerpo superior > Retornos > Nuevo**, de tipo «Movimientos», desde
la fecha de su fundación.

**Para el administrador**

- La logia llama siempre a la Gran Logia, cada diez minutos. No tiene que abrir ningún puerto.
- En la Gran Logia solo hace falta que llegue `POST /fraternity/exchange/v1`, por HTTPS. El `Caddyfile` incluido ya la
  deja pasar. Con otro proxy: `proxy_mode = True` en `odoo.conf`, 12 MB por petición, y que no guarde el contenido en
  sus registros.
- Los relojes de los dos servidores no pueden diferir más de diez minutos. Active la hora por red.
- Si algo se rechaza, el motivo está solo en el registro del servidor. A quien llama se le contesta siempre lo mismo.

El circuito se probó con dos servidores en una misma máquina, sin HTTPS. **Entre dos dominios de verdad está [sin
probar].**

## 7. Copias de seguridad

```bash
openssl rand -base64 32 > /root/clave-copias && chmod 600 /root/clave-copias
PASSWORD_FILE=/root/clave-copias KEEP_DAYS=30 scripts/backup.sh /srv/copias
```

Guarda la base y los archivos juntos, cifrados, y comprueba que se pueden leer. No hace falta parar nada.
Prográmelo cada noche con `cron` y **lleve la copia a otro sitio**. Guarde la clave aparte, y nunca solo en
este servidor: sin ella la copia no se abre.

`KEEP_DAYS` borra de esa carpeta las copias más viejas. Importa por algo más que el espacio: lo que el
programa destruye sigue en las copias hasta que estas caducan.

### Ensayar la restauración

Una copia que nadie ha restaurado no es una copia. Hágalo antes de meter datos reales y una vez al
trimestre, en la instalación de pruebas:

```bash
docker compose up -d --wait db                     # solo la base, todavía sin Odoo
PASSWORD_FILE=/root/clave-copias ../scripts/restore.sh /srv/copias/gestion_....tar.gpg
docker compose up -d
```

En el ensayo tardó unos 10 segundos. La copia restaurada no envía correos ni ejecuta tareas, y no pide
código al entrar. **Los datos sí son los de verdad**: protéjala igual y bórrela al terminar, con
`docker compose down -v` *en la carpeta de pruebas*.

El script nunca sustituye una base que ya existe. Tras perder el servidor, haga lo mismo en el nuevo,
añadiendo `--real` y antes de ejecutar `install.sh`.

## 8. Instalación de pruebas y actualizaciones

La de pruebas es otra copia del repositorio, en otra carpeta, con su propio `.env`. Cambie ahí
`COMPOSE_PROJECT_NAME` (por ejemplo, `pruebas`), `HTTP_PORT` y `WEBSOCKET_PORT`. Así no comparte base,
archivos ni imagen con la real. Se entra por un túnel SSH y no se abre al público:
`ssh -L 8169:127.0.0.1:8169 servidor`.

Para actualizar, primero en la de pruebas, con una copia reciente restaurada, y después en la real:

```bash
scripts/backup.sh /srv/copias          # desde la raíz del repositorio
git pull
cd docker
docker compose build --no-cache --pull
docker compose stop odoo
docker compose run --rm odoo odoo -u all --workers 0 --stop-after-init
docker compose up -d
```

El paso de `-u all` tardó un minuto con una logia. Si algo falla, vuelva a la versión anterior de git y
restaure la copia. Actualice al menos una vez al mes, por los arreglos de seguridad de Odoo. Las versiones
de los módulos de OCA que lleva la imagen están en `/opt/addons/oca/versions.txt`.

## 9. Lista antes de meter datos reales

- [ ] El abogado ha dado su opinión por escrito, y los miembros tienen su hoja informativa.
- [ ] El dominio, el remitente y los buzones no dicen nada de la logia.
- [ ] La página abre con HTTPS y `https://su-dominio/web/database/manager` responde «no encontrado».
- [ ] La contraseña del administrador es larga, está en un gestor y no la tiene nadie más.
- [ ] El segundo paso está activado para todos y lo ha probado.
- [ ] Ha recibido un correo de prueba y no nombra nada. Mire también el remitente.
- [ ] La copia se hace sola cada noche, sale del servidor y **se ha restaurado una vez**.
- [ ] La clave de las copias está en otro sitio.
- [ ] Ha decidido los meses de conservación.
- [ ] Un asesor fiscal ha visto las cuentas, y que la cuota va sin IVA.
- [ ] El tesorero ha importado un extracto de verdad del banco y los importes coinciden.
- [ ] Alguien de la orden ha revisado grados, cargos y trámites en **Fraternidad > Configuración**.
- [ ] La lista de miembros usada para importar se ha borrado de los ordenadores.
- [ ] El servidor se actualiza solo, tiene cortafuegos y solo se entra por SSH con clave.
- [ ] El disco del servidor va cifrado, o lo garantiza el proveedor.

Si es una Gran Logia, además:

- [ ] El abogado ha dicho qué puede leer de cada logia, y con qué base.
- [ ] Cada logia sabe por escrito qué ve la Gran Logia y cómo se entera de una apertura.
- [ ] Cada cargo tiene sus dos buzones, y son de la Gran Logia.
- [ ] Las tarifas, las cuotas de una logia nueva y la lista de obediencias reconocidas están revisadas.
- [ ] Una logia de prueba ha recorrido una solicitud, un retorno y un mes de capitación.

## Comprobar la instalación entera

`scripts/e2e/first_lodge.py` hace en unos minutos el recorrido completo con una logia inventada: importa
socios, admite a un candidato, cobra, convoca, levanta acta, releva al secretario y restaura una copia. Solo
usa lo que cada persona tiene en pantalla. Vale para una instalación de Docker recién creada **y solo para
pruebas**, porque la llena de datos inventados:

```bash
ADMIN_PASSWORD='la de install.sh' python3 scripts/e2e/first_lodge.py \
    --docker /ruta/pruebas/docker --restore-into /ruta/pruebas2/docker
```

Para una instalación hecha con `./install.sh fraternity_grand_oca` hay otro, `scripts/e2e/grand_lodge.py`, que usa los
mismos argumentos (sin `--restore-into`). Pone en marcha una Gran Logia inventada, crea una provincia y tres logias con
su asistente, y recorre solicitudes, dispensas, retornos, una circular, tres meses de capitación, la copia de una logia
y el cierre de otra. **No es un piloto**: eso solo lo pueden hacer personas de la orden, durante semanas.

Necesitan los paquetes de Python `requests`, `lxml`, `openpyxl` y `python-dateutil`.
