# Biblioteca (`fraternity_library`)

Publica un acta, una circular o un documento para la propia logia o para las que dependen de ella.
Se guarda una sola vez y llega a quien corresponde.

## Cómo se usa

1. **Preparar.** El secretario crea el documento en *Biblioteca > Documentos*: lo sube y elige a
   quién va dirigido (este cuerpo, todos los que dependen de él, una rama como una provincia, o
   algunos), si es solo para oficiales, el grado mínimo y si pide acuse.
2. **Publicar.** Lo aprueba el secretario o quien preside. Hasta entonces no lo ve nadie más. Después
   ya no se cambia.
3. **Avisar.** Cada miembro con portal recibe un solo correo que no dice de qué se trata. Lee el
   documento en `/my/fraternity/documents`, y al abrirlo queda como leído.
4. **Entregar en mano.** *Biblioteca > Por entregar* enseña a quienes no usan el portal. El
   secretario los marca como «entregado en mano» o «leído en reunión».
5. **Corregir o retirar.** Una versión nueva sustituye a la anterior, que queda en el historial de
   quien publica. Un documento retirado deja de verse en todas partes.

## Quién ve qué

- Los oficiales y los miembros de los cuerpos destinatarios, si tienen el grado. Quien no lo tiene
  no ve ni que el documento existe.
- Los miembros de una logia que llega después al árbol ven también lo publicado antes para todas.
- Quien publica ve cuántos miembros de cada logia lo han leído, sin nombres. Los nombres los ve la
  propia logia, y la supervisión en las logias que supervisa.
- Un miembro de dos logias recibe un solo correo y tiene un acuse en cada una. Al leerlo en el portal
  cuenta en las dos; una entrega en mano solo cuenta en la logia que la anota.
- Los archivos siguen el permiso de su documento: nunca son públicos y un enlace reenviado no abre
  nada. Quien ya ha descargado un archivo lo conserva, y eso ningún sistema lo evita.

## Para otros módulos

`fraternity.document._check_can_publish()` decide quién aprueba.
