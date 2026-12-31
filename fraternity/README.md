# Fraternity (`fraternity`)

Base de todos los módulos: órdenes, cuerpos (logias, Gran Logia), miembros, afiliaciones,
movimientos, grados, cargos y candidatos. No menciona a ninguna orden concreta: los grados,
cargos y trámites los pone un módulo de orden, por ejemplo `fraternity_order_mason`.

- **El estado no se escribe a mano.** Sale de repasar los movimientos registrados. Un error se
  corrige cancelando el movimiento, y los dos quedan en el historial.
- **Cada logia es una compañía.** Las reglas de acceso comparan la compañía del registro con las
  del usuario. Una logia nunca ve a otra.
- **Cada cargo tiene su usuario**, distinto del acceso de miembro. Al instalar al sucesor se
  cambia la contraseña y dejan de valer las sesiones, claves y enlaces del anterior. Si el titular
  queda suspendido en la orden, aunque sea por otra logia, el acceso se pausa hasta que se levante.
- **Los correos no dicen nada.** Ni la logia, ni la orden, ni el grado.
- **Los datos se bloquean antes de borrarse.** Nadie los lee, tampoco la Gran Logia, hasta que
  vence el plazo y se destruyen.

## Cargar a quien ya era miembro

- **Miembros > Importar una lista.** Descargue la plantilla, rellénela y elija el archivo (.xlsx o
  .csv, hasta 1000 filas y 2 MB). Primero hay un ensayo que no guarda nada y señala los errores y
  los posibles duplicados con su fila. Después se carga todo o nada. Repetir la misma lista no
  duplica ni cambia nada: quien ya está se salta, también si sus datos son distintos.
- **Miembros > Añadir un miembro que ya lo era.** Lo mismo para una sola persona, y también para
  quien llega de otra jurisdicción.
- **Quien ya está en otro cuerpo** se reconoce por su matrícula y un apellido. No entra todavía:
  queda en **Solicitudes de ingreso** hasta anotar la autorización del cuerpo superior. Mientras
  tanto el secretario solo ve lo que él mismo escribió. Al rechazarla, esos datos se borran.
- **La deuda anterior** la guarda el módulo de tesorería. Sin él, queda anotada en el historial.
- Borre la lista de su equipo cuando termine: está llena de datos personales.

La instalación está en `docs/instalacion.md` y el diseño, en `docs/arquitectura.md`.
