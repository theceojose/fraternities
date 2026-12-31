# Fraternity: Treasury (`fraternity_account`)

Tesorería de cada logia sobre la contabilidad de Odoo Community: cuotas, deuda, fondo de
beneficencia e informe del tesorero. Está en el menú **Fraternity > Tesorería**.

## Preparar la tesorería

En la ficha del cuerpo, quien configura el sistema pulsa **Preparar tesorería**. Carga el plan
contable si la compañía no tiene (en España, el de entidades sin fines lucrativos, `es_assec`; hace
falta `l10n_es`) y crea los diarios de banco, caja y beneficencia y un primer concepto de cuota.
Desde código es `body._setup_treasury(chart_template=None, acc_number=None)`.

## Cuotas

1. **Conceptos de cuota:** importe al mes, al trimestre o al año; a quién va (la logia, la Gran Logia
   Provincial o la Gran Logia); quién paga, y desde qué edad o antigüedad no se paga.
2. **Exenciones:** las que se conceden a un miembro concreto, con fechas.
3. **Emitir cuotas:** se eligen los meses, se revisa la propuesta y se emite una factura por miembro.
   Doce meses dan un recibo anual que no pierde la cuenta de los meses. Un mes ya emitido nunca se
   vuelve a emitir. En los ajustes se puede dejar que se emitan solas.

- Paga un mes quien es miembro **el día 1**. Quien entra el 10 de junio paga desde julio.
- Un importe anual se reparte por meses: quien entra a mitad de año paga su parte.
- **La cuota no lleva impuestos.** `es_assec` pondría un IVA del 21 % por defecto y aquí se quita.
  Un asesor fiscal debe confirmarlo, igual que la cuenta de las capitaciones que se cobran para otro
  cuerpo y la del fondo de beneficencia.
- Si alguien causa baja con meses cobrados por adelantado, el tesorero recibe una tarea y los
  devuelve con un botón.
- **Para corregir una factura de cuotas** (importe, meses o miembro), se cancela y se emiten las
  cuotas de nuevo. Una factura rectificativa hecha a mano perdona los meses: no se vuelven a emitir.

## «A plomo»

Se calcula, no se escribe: mira los plazos vencidos de esa afiliación, uno a uno. Un pago sin casar
con su factura sale como **pago por revisar**, no como deuda. El secretario y quien preside ven el
saldo, no los asientos. Las otras logias del miembro no ven nada. Con deuda no se registra una baja
voluntaria ni un traslado. Al llegar a tres meses impagados (se puede cambiar), el secretario recibe
la tarea de valorar la baja; nadie causa baja automáticamente.

## Quién puede hacer qué

| Acceso | Contabilidad |
|---|---|
| Tesorero | Factura, registra cobros y lee los asientos, solo de su logia |
| Secretario y quien preside | Ven el saldo de cada miembro. Quien preside ve también el informe y el fondo |
| Supervisión | Lee las cuentas de sus logias y no escribe |

La cuenta bancaria de un miembro es de la logia que la anotó: las demás no la ven.

Nadie con permiso de facturación puede tener varias compañías, salvo el administrador técnico.

## Correos y banco

Los correos y la referencia de pago no dicen la logia ni la orden. El remitente es el buzón del
tesorero: conviene que su dirección tampoco lo diga. La factura en PDF sí lleva el nombre; el
miembro la descarga en el portal y no va adjunta al correo. En el portal, quien está en dos logias
paga lo vencido de cada una por separado.

## Datos bloqueados y borrado

Al bloquear a un miembro, sus asientos siguen y el contacto sale como «Contacto bloqueado». Siguen
legibles para el tesorero el texto del extracto bancario y el PDF de la factura. Al destruir los
datos se borran también de ahí: quedan fechas, importes, cuentas y números.
