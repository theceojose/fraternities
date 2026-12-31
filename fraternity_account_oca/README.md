# Fraternity: Treasury with OCA (`fraternity_account_oca`)

Une la tesorería de la logia con los módulos de OCA. Licencia AGPL-3. Añade a **Tesorería > Banco y
libros**:

- **Importar extracto bancario:** ficheros OFX, Excel y CSV. Para OFX, el diario de banco necesita el
  IBAN de la logia. Para Excel y CSV viene un formato con los títulos `Fecha`, `Concepto`, `Importe` y
  `Saldo` en la primera fila; si el banco usa otros, se crea otro formato en Facturación >
  Configuración y se elige al importar.
- **Conciliar banco:** casa cada línea con una factura o con un cobro ya registrado.
- **Libro mayor, balance de sumas y saldos, vencimientos y partidas abiertas.**
- **Fechas de cierre:** solo las de la propia logia. La fecha irreversible la pone quien administra
  el sistema.

El tesorero recibe aquí el grupo contable que piden esos módulos (`account.group_account_user`).

Se ha probado con extractos inventados, **no con los de ningún banco real**. Antes de usarlo hay que
importar uno de verdad y comprobar los importes.
