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
   clave del contexto, porque el contexto lo puede enviar cualquiera.
8. **Cada módulo registra sus textos en la prueba de fugas** con `register_canary`
   (`fraternity/tests/common.py`).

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

## Puntos de extensión

| Método | Para qué |
|---|---|
| `movement._get_problems()` | Añadir motivos que impiden registrar, por ejemplo una deuda |
| `movement._is_authorized()`, `_after_waiting()` | Que conteste la Gran Logia |
| `movement.action_confirm()` / `_record()` / `_apply()` | Pasos de un movimiento |
| `candidate._is_registered()` | Registro previo en la Gran Logia |
| `degree.award._is_dispensed()`, `_get_attendance_rate(desde)`, `_after_done()` | Dispensa, asistencia y diploma |
| `membership._bears_dues_on(fecha)`, `_fold(fecha)` | Saber cómo estaba en un mes pasado |
| `membership._after_refresh()` | Abrir o cerrar el portal |
| `membership._notify_officers(rol, texto)` | Dejar una tarea a un cargo |
| `access._get_roles()` | Añadir un tipo de acceso |
| `member._block()`, `member._purge()` | Bloquear y destruir los datos de cada módulo |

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
