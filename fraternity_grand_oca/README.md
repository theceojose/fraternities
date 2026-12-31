# Cuerpo superior con OCA (`fraternity_grand_oca`)

Conecta `fraternity_grand` con cuatro módulos de OCA. Se instala solo cuando están todos.

## La capitación llega como gasto

Al emitir la capitación, cada logia con su contabilidad aquí recibe una **factura de proveedor en
borrador**, y su tesorero una tarea para revisarla y confirmarla en *Tesorería > Facturas de la capitación*. El importe no se puede
cambiar.

`account_invoice_inter_company` copia cualquier factura entre dos compañías, en los dos sentidos, y
contabiliza la copia. Entre cuerpos se limita a la capitación, solo hacia abajo y en borrador. Entre
compañías que no son cuerpos sigue como siempre.

Si la logia tiene un concepto de cuota que va al cuerpo superior con su propia cuenta, el gasto se
apunta en ella; si no, en la del diario de compras. La logia que no lleva su contabilidad aquí no
recibe factura y lee su capitación en Odoo.

## Presupuesto y comparación

- *Tesorería > Presupuestos*: lo escribe el tesorero de cada cuerpo; lo leen quien preside y la
  supervisión.
- *Cuerpo superior > Comparar logias*: ingresos, gastos, resultado, dinero y deudas de hasta veinte
  logias, una en cada columna. Es para la supervisión, y cada uno solo lee la comparación que ha
  hecho. Se borra al día siguiente.

## Registro de lecturas y exportaciones

Toda exportación de miembros, afiliaciones, candidatos, actas y contactos queda en
*Ajustes > Técnico > Audit*, que solo ve el administrador. Se guarda un año.

La lectura viene apagada porque cuesta: en una lista de 80 miembros, unas 165 consultas más y un
tiempo diez veces mayor (de unos 15 a unos 170 ms en la máquina de pruebas). Se enciende en cada regla
con *Log Reads*. Las lecturas de candidatos y actas por la supervisión se registran siempre, en
`fraternity_grand`.

El registro guarda quién, cuándo y qué número de registro, nunca lo que decía: una copia sobreviviría
al borrado de un miembro.
