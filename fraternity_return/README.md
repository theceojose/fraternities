# Fraternity Returns

Lo que un cuerpo pide y declara a su cuerpo superior, por ejemplo una logia a su Gran Logia.

## Solicitudes

*Cuerpo superior → Solicitudes.* El registro de un candidato, la autorización de un movimiento, la
entrada de alguien de otro cuerpo, una dispensa, un cambio de fecha o de lugar, un duplicado.

1. El secretario la abre desde el candidato («Pedir registro») o el grado («Pedir dispensa»), o la
   crea a mano. Un movimiento o una entrada que piden autorización la envían solos.
2. Si hay un cuerpo intermedio con compañía propia, da antes su opinión. Si vence el plazo sin que
   conteste, el superior puede decidir sin ella.
3. Quien contesta lee un resumen y no abre el expediente. Al conceder, lo que esperaba sigue solo:
   el candidato recibe su matrícula, y el movimiento se registra con su referencia.

## Retornos

*Cuerpo superior → Retornos.* Movimientos de un periodo, cuadro de oficiales y retorno anual.

1. «Rellenar» toma los datos del registro. Nadie escribe una línea: si algo está mal, se corrige en
   el registro y se rellena otra vez.
2. Lo aprueba quien preside y lo envía el secretario.
3. El cuerpo superior lo acepta o lo devuelve entero, con el motivo en cada línea. «Corregir» abre
   la revisión siguiente.
4. Lo aceptado no cambia. Un error descubierto después se declara con «Rectificar», que abre otro
   retorno que apunta al primero.

## Para programar

- `fraternity.request`: `action_send()`, `_grant(reference, values)`, `_refuse(reason)`, y los puntos
  de extensión `_check_can_answer()`, `_after_send()`, `_after_cancel()` y `_after_answer()`.
- `fraternity.return`: `_collect_lines()`, `_accept(note)`, `_return(reason, {línea: error})`, y los
  mismos puntos de extensión. Los campos de cada línea están en
  `fraternity.return.line._get_snapshot_fields()`.
- `fraternity.exchange.registry._get_types()` declara qué documentos pueden viajar a otro sistema y
  con qué campos. Un módulo añade los suyos heredándolo, y `_validate()` rechaza todo lo demás.
- `body._get_authority()` devuelve el cuerpo que contesta y el intermedio.
