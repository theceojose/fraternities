# Portal del miembro (`fraternity_portal`)

El miembro entra una vez en el portal y ve sus logias, su matrícula, sus grados y cargos, su carnet
y sus datos de contacto. Lo activa cada logia para los suyos.

## Para el secretario

- **Activar:** en la ficha del afiliado, «Activar portal». En la lista se marcan varios y se activan
  de una vez; un resumen dice a quién no se pudo y por qué. Si es la primera vez, el miembro recibe
  un correo neutro para elegir su contraseña.
- **Quitar:** «Quitar portal» retira solo esta logia. Quien está en otra sigue entrando en ella.
- **Al darse de baja** pierde esta logia el mismo día. Una suspensión en la orden cierra el portal de
  todas sus logias de esa orden. Reactivarlo es siempre manual.
- **Estados:** «Invitado» quiere decir que aún no ha entrado desde que esta logia lo activó. No dice
  si ya entraba por otra.
- **Correo:** «Cambiar correo» lo propone y el miembro lo acepta en el portal. Si todavía no usa el
  portal, se cambia al momento.
- **Carnet:** «Nuevo código del carnet» anula el anterior; «Anular carnet» lo deja sin código.

## Para el cuerpo superior

En su ficha, pestaña «Portal», puede exigir un grado mínimo o limitarlo a los activos. Si lo deja
vacío, decide cada logia.

## Para el miembro

| Página | Qué hay |
|---|---|
| `/my/fraternity` | Afiliaciones, grados, cargos y datos de contacto |
| `/my/fraternity/card` | Carnet con código QR |
| `/my/fraternity/email` | Cambio del correo de entrada: pide la contraseña, se confirma con un enlace en la dirección nueva y se avisa a la anterior |

El nombre y la matrícula los corrige el secretario.

## Leer un carnet

El QR lo abre un oficial de la misma jurisdicción que **ya haya iniciado sesión** en ese móvil. Ve
nombre, matrícula, logia, grado y si puede asistir, nunca el motivo. Cualquier otra persona ve la
página de «no encontrado», exista o no el carnet.

## Doble factor

`auth_totp_portal`, de Community, se instala solo y permite al miembro activar la verificación en
dos pasos en «Conexión y seguridad». La página de afiliación le enseña el enlace mientras no la use.
