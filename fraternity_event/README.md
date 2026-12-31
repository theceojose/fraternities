# Reuniones (`fraternity_event`)

Convocatoria, orden del día por grados, asistencia, quórum y actas, con su página en el portal.
Se apoya en `event` de Community; no usa el sitio web.

## Uso

1. **Reuniones > Reuniones > Nuevo.** Tipo, fecha, lugar y orden del día. Cada punto puede
   reservarse a un grado: quien no lo tiene no ve ni que existe. El nombre lo pone el sistema
   (tipo y fecha), así que no delata nada.
2. Si alguien va a recibir un grado, se le indica en el punto, con su **citación**. En el portal
   lee solo ese texto, no el punto.
3. **Enviar convocatoria.** Llega a los miembros que pueden asistir a algún punto. El correo dice
   solo que hay un aviso. A quien no tiene portal se le entrega en papel: *Imprimir convocatoria*
   saca una hoja por miembro, con los puntos de su grado.
4. **El día de la reunión**, *Leer códigos* para el QR del portal, o el botón *Presente* en la
   lista. Los visitantes se apuntan en su pestaña y no cuentan para el quórum.
5. **Cerrar asistencia** y **Preparar actas**: una general y otra por cada grado. Un secretario
   sin el grado no puede preparar la reservada.
6. El acta se lee, se aprueba en una reunión posterior y se firma. Desde la aprobación no se
   edita: se escribe una **enmienda**.

Una reunión pasada que no se convocó desde aquí se registra con *Preparar lista de asistencia*.

## Lo que conviene saber

- **La firma es interna.** Guarda quién firma, cuándo y una huella del texto, que avisa si alguien
  lo cambia después. No es una firma electrónica con valor legal.
- **Las actas no las lee la supervisión**, ni el tesorero desde su cargo.
- **La fecha, el lugar, el tipo y la lista de asistencia los ve todo el cuerpo.** No escriba ahí
  nada reservado. Un tipo de reunión no puede llevar el nombre de un grado.
- **Asistencia para un grado:** cuentan las reuniones cerradas de su cuerpo, de los tipos marcados
  como computables, mientras el miembro estuvo activo y pudo asistir a algún punto.
- **Ausencias:** a los seis meses sin asistir, el secretario recibe una tarea. Nada más es
  automático. El plazo se cambia en la ficha del cuerpo superior; con 0 no avisa.
- Cambiar el día o el lugar vuelve a avisar y borra las respuestas.

## Para otros módulos

- `event.event._get_portal_agenda(afiliación, usuario)`: lo que ese miembro puede leer.
- `membership._get_attendance(desde, hasta)`: reuniones, asistencias, excusas y porcentaje.
- `fraternity.minutes`: el módulo de Gran Logia es quien puede abrirlas a la supervisión, con motivo.
