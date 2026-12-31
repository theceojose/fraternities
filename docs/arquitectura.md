# Arquitectura

Resumen para quien programe un módulo más. El plan completo lo tiene Luis en su documento; aquí
está lo que el código da por hecho.

## Reglas que ningún módulo puede romper

1. **La pared es la compañía.** Todo modelo con datos de una logia lleva `company_id` guardado e
   indexado (`related="body_id.company_id", store=True`) y una regla global
   `[('company_id', 'in', company_ids)]`. Si puede quedar bloqueado, también
   `('blocked', '=', False)`.
2. **Quien escribe tiene una sola compañía.** La supervisión lee varias y no escribe en ninguna.
   Los grupos que escriben se declaran en `res.users._get_fraternity_writer_groups()` y los
   vedados a la supervisión, en `_get_fraternity_forbidden_for_supervisor()`.
3. **El portal no tiene permisos directos** sobre los modelos `fraternity.*`. Las páginas usan
   `sudo()` con un dominio explícito sobre `request.env.user.partner_id`.
4. **El contenido reservado a un grado** lleva una regla global que termina en
   `('degree_id.user_ids', 'in', user.id)`, nunca en un campo propio del usuario: Odoo guarda en
   caché ese otro resultado.
5. **Nada de texto en el miembro ni en su contacto.** Los comparten todas sus logias. Las notas y
   el historial van en la afiliación.
6. **Todo correo sale neutro.** Un modelo cuyo nombre no empieza por `fraternity.` pero lleva
   contenido reservado se añade a `RESERVED_MODEL_PREFIXES` (`models/mail_mail.py`).
7. **Un estado protegido solo cambia con su método.** `write` comprueba `self.env.su`, y nunca una
   clave del contexto, porque el contexto lo puede enviar cualquiera. El valor por defecto de un
   campo también lo elige el usuario, con el contexto o con «Establecer como predeterminado»:
   `create` pasa siempre por `self._with_protected_defaults(vals_list, campos)`.
8. **Quien escribe una referencia tiene que poder leerla.** Odoo enseña el nombre de un many2one
   con permisos de superusuario, así que quien guarda el número de un registro ajeno lee su
   nombre. `base_guard.py` lo impide en todos los modelos para los contactos, usuarios, compañías
   y `fraternity.*`, y tampoco deja escribir un campo calculado. Un método que enlaza registros de
   dos logias comprueba primero el acceso y después usa `sudo()`. **Un módulo que trae otros
   modelos con datos de una logia los añade a `REFERENCE_MODELS`**, como hace la tesorería con
   facturas, apuntes y cuentas bancarias. Un filtro que pasa por esos modelos también cumple sus
   reglas.
9. **Lo compartido no dice quién lo tocó.** El miembro, su situación, su afiliación, su contacto y
   su usuario ocultan `create_uid` y `write_uid`. Un aviso que cruza de una logia a otra se crea
   con `with_user(SUPERUSER_ID)`, porque la actividad guarda quién la creó.
10. **Los campos con las compañías de un registro compartido** llevan `groups="base.group_system"`:
   su número basta para saber que el miembro está en otra logia.
   Lo que Odoo calcula a partir de los usuarios de un contacto (si está conectado, cuándo entró)
   tampoco se calcula para un miembro. `TestTwins` compara campo a campo a quien está en una logia
   con quien está en dos.
11. **Los modelos de Odoo y de OCA que llegan sin pared** la reciben en
   `fraternity_account/models/ir_rule.py` (`WITHOUT_WALL`). Los presupuestos y los informes `mis.*`
   solo los lee quien tiene un permiso de contabilidad.
12. **Cada módulo registra sus textos en la prueba de fugas** con `register_canary`
   (`fraternity/tests/common.py`), escritos con el usuario de la logia B y con `_rpc`, que llama
   como el navegador. La prueba lee, busca, intenta poner el número de un registro ajeno en cada
   campo y pulsa los botones `action_*` de los modelos `fraternity.*`.

## Modelos de la base

| Modelo | Qué es | Compañía |
|---|---|---|
| `fraternity.order`, `.body.type`, `.track`, `.degree`, `.degree.rule`, `.office`, `.movement.type`, `.meeting.type` | Catálogo de la orden | No |
| `fraternity.body` | Cuerpo, en árbol | Sí |
| `fraternity.member` | Persona, una sola en toda la base | `company_ids`, las de sus logias |
| `fraternity.standing` | Situación en la orden y matrícula de la jurisdicción | Las del miembro |
| `fraternity.membership` | Un miembro en un cuerpo; pieza central | Sí |
| `fraternity.movement` | Hecho que cambia una afiliación | Sí |
| `fraternity.degree.award` | Grado recibido | Sí |
| `fraternity.office.term` | Cargo ejercido | Sí |
| `fraternity.access` | Usuario de un cargo | Sí |
| `fraternity.candidate`, `.candidate.report` | Expediente de candidato | Sí |
| `fraternity.transfer` | Traslado en dos pasos | Origen y destino |
| `fraternity.entry.request` | Ingreso de quien ya está en otro cuerpo o llega de fuera, a la espera de autorización | Sí |

Un acceso queda «En pausa» mientras su titular no puede asistir, aunque lo haya suspendido otra
logia, y se abre solo cuando se levanta. Si el titular causa baja en el cuerpo, su cargo termina.

## Cómo se calcula la situación

- **En el cuerpo**: el último movimiento registrado hasta la fecha. Uno con fecha pasada, o una
  anulación, se rechaza si deja sin sentido lo que vino después.
- **En la orden**: cada cuerpo solo termina lo que él registró, y manda lo más grave. Una
  reincorporación autorizada termina lo de todos; una defunción, solo si se anula.
- **Quien se fue a otra logia** no se sigue desde la anterior: esta conserva los grados que tenía
  al irse y deja de leer su ficha. Si ya no está en ninguna, la conservan todas las suyas, para
  poder bloquearla.

## Puntos de extensión

| Método | Para qué |
|---|---|
| `movement._get_problems()` | Añadir motivos que impiden registrar, por ejemplo una deuda |
| `movement._is_authorized()`, `_after_waiting()` | Que conteste la Gran Logia |
| `movement.action_confirm()` / `_record()` / `_apply()` | Pasos de un movimiento |
| `candidate._is_registered()` | Registro previo en la Gran Logia |
| `degree.award._is_dispensed()`, `_get_attendance_rate(desde)`, `_after_done()` | Dispensa, asistencia y diploma |
| `entry_request._is_authorized()`, `_after_waiting()` | Lo mismo para una solicitud de ingreso |
| `fraternity.member.loader`: `_import_opening_balance(afiliación, importe, fecha)` | Guardar la deuda anterior de una carga; devuelve `True` si la guarda |
| `fraternity.member.loader`: `_enter(..., balance_date, ...)` | Alta de una fila. La fecha dice hasta cuándo está todo en el saldo, aunque sea cero; `False` si nadie lo ha dicho |
| `fraternity.movement.type._available_for(orden)` | Tipos que usa una orden: los suyos sustituyen a los generales de su clase |
| `membership._bears_dues_on(fecha)`, `_fold(fecha)` | Saber cómo estaba en un mes pasado |
| `membership._after_refresh()` | Abrir o cerrar el portal |
| `membership._notify_officers(rol, texto)` | Dejar una tarea a un cargo |
| `access._get_roles()` | Añadir un tipo de acceso |
| `access._has_duty(tarea)` | Que un tipo nuevo haga además de secretario, tesorero o presidente de su cuerpo |
| `member._block()`, `member._purge()` | Bloquear y destruir los datos de cada módulo |
| `member._get_reserved_records()` | Añadir los registros cuyos mensajes se ocultan al bloquear |
| `standing._fold(fecha, ignoring=)` | Saber su situación en la orden en una fecha |

### Con un cuerpo superior (`fraternity_grand`)

| Pieza | Para qué |
|---|---|
| `access.kind` | Un cargo superior tiene dos accesos: `working` escribe en su compañía y `supervision` lee las de debajo. `_update_supervision()` la mantiene al día |
| `body._get_managing_body()` | El cuerpo que contesta aquí los trámites, o ninguno. Sin él, el secretario anota la carta a mano |
| `fraternity.authority.mixin` | Saber, por el nombre de la autoridad, si contesta el Gran Maestro o el Gran Secretario |
| `body._get_review_notes()` | Añadir un aviso a la lista de logias de la supervisión |
| `body._is_stopped_by_debt()` | Si la deuda de capitación para sus solicitudes, y el texto que lo explica |
| `fraternity.supervised.mixin` | Modelo reservado que la supervisión solo lee con un motivo. Declara `_supervised_subject`, y necesita su permiso de lectura y su regla con `('date_end', '>', 'now')` |
| `charter.action_add_officer()` | Quien crea un cuerpo pone a sus primeros cargos, uno por cargo con acceso, sin tener su compañía. Lo comprueba `member.add.wizard._check_first_officer()` |
| `treasury.report._get_reader_groups()` | Quién más lee el informe del tesorero |
| `charter._create_body()` | Crear un cuerpo listo para usar. Un módulo que añada ajustes a cada cuerpo nuevo lo hereda |

La palabra `now` de una regla la evalúa Odoo en cada consulta, después de su caché: por eso una
apertura termina a su hora. Una fecha calculada con `context_today()` en la regla se quedaría
guardada.

### Con otro Odoo (`fraternity_exchange`)

- **Un cuerpo trabaja en un solo sistema.** `body._works_here()` dice si sus cargos entran en este.
  Entonces no se le abre una conexión ni se carga un fichero suyo: una logia se contestaría a sí
  misma con un servidor propio, y la Gran Logia escribiría en el registro de una logia de la casa.
- **Nada se da por recibido antes de guardarlo.** El otro sistema borra lo que sabe que ha llegado,
  así que lo que se recoge en una llamada se confirma en la siguiente.
- **Un error imprevisto rechaza un documento, no para la cola.** Lo mismo con una línea de un
  retorno. Lo que se envía sin nadie delante va con `_queue(..., by_hand=False)`: si no se puede
  enviar queda como no entregado y el secretario recibe una tarea.
- **Lo que declara una logia vale para ella.** Un retorno solo anula grados que ella dio; una
  autorización, un número o una dispensa valen para la persona, el movimiento y el grado con que
  se pidieron; y como «carga inicial» solo entra lo anterior a su primer retorno (`_is_old`).
- **El identificador (`uuid`) no lo elige nadie**: solo lo escriben, como superusuario, los métodos
  que traen un registro de fuera.
- `from_outside`, `check_pending` y `register_note` los protege `_exchange_protected`.

### Capitación y supervisión

- El tipo de un miembro (principal, honorario…) se mira en el mes que se cobra, con
  `membership._kind_on(día)`: cambiarlo hoy no devuelve lo ya cobrado.
- Un usuario de supervisión tiene los grados del cargo que lo usa. Solo los tiene todos el que se
  crea a mano, sin cargo.
- Con un motivo abierto queda registrada también la búsqueda y el recuento, aunque no lean nada.

## Portal

`fraternity_portal` da la página `/my/fraternity`. Un módulo añade la suya así:

```python
from odoo.http import request, route
from odoo.addons.fraternity_portal.controllers.portal import FraternityPortal


class MeetingPortal(FraternityPortal):
    @route("/my/fraternity/meetings", type="http", auth="user", website=True)
    def fraternity_meetings(self, **kw):
        memberships = self._fraternity_get_memberships()
        meetings = request.env["..."].sudo().search([("company_id", "in", memberships.company_id.ids)])
        return self._fraternity_render("my_module.portal_meetings", {"meetings": meetings}, title=_("Meetings"))
```

| Pieza | Para qué |
|---|---|
| `_fraternity_memberships()` | Afiliaciones, en `sudo()`, de quien ha entrado y solo de las logias que le abrieron el portal. Todo `sudo()` de una página parte de aquí |
| `_fraternity_get_memberships(id=None)` | Lo mismo, o un 404. Un identificador ajeno responde igual que uno que no existe |
| `_fraternity_render(plantilla, valores, title=...)` | Página con migas de pan y sin caché |
| `_prepare_fraternity_values(memberships)` | Heredarlo para añadir valores a `/my/fraternity` |
| `fraternity_portal.portal_my_fraternity` | Plantilla que se hereda. Las tarjetas van en `//div[@id='fraternity_portal_cards']`, con `portal.portal_docs_entry` y `config_card`; las líneas de una logia, en `//div[@name='membership_extra']`, donde `membership` es la actual |

```xml
<template id="portal_my_fraternity" inherit_id="fraternity_portal.portal_my_fraternity">
    <xpath expr="//div[@id='fraternity_portal_cards']" position="inside">
        <t t-call="portal.portal_docs_entry">
            <t t-set="title">Meetings</t>
            <t t-set="text">Dates and answers</t>
            <t t-set="url" t-value="'/my/fraternity/meetings'"/>
            <t t-set="config_card" t-value="True"/>
        </t>
    </xpath>
</template>
```

- La compañía del cuerpo en `company_ids` del usuario es lo que abre una logia. `portal_state`
  cuenta al secretario cómo va, y solo lo cambian `_portal_open()`, `_portal_seen()` y
  `_portal_close()`.
- Una tarjeta con contador va en la página aunque esté oculta. Por eso la de `/my` no se envía a
  quien no es miembro.
- El usuario del portal lo comparten las logias del miembro, y Odoo enseñaría a cada una su compañía
  principal, quién lo creó y su última entrada. Una regla global lo oculta a los cargos; un módulo
  que lo necesite lo lee con `sudo()` y no lo enseña.
- Los correos sobre el acceso salen con `partner._fraternity_send_account_mail()`: no nombran nada.
- El correo del miembro no se escribe en ningún formulario propio: tiene su página, con contraseña
  y confirmación.
- El 404 de `/fraternity/check/<código>` tiene una sola salida en el código. Con dos, el modo de
  depuración diría cuál fue.

## Diferencias con el plan

- La separación va por compañía y no además por cuerpo. Un triángulo que comparte compañía con su
  logia comparte también su secretario; si quiere separarse, se le crea una compañía propia.
- El portal no recibe permisos sobre los modelos: así hay menos puertas que vigilar.
- `fraternity.standing` guarda la situación por orden, porque un miembro puede estar en varias.
