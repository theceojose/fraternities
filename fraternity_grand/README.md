# Cuerpo superior (`fraternity_grand`)

Una Gran Logia con todas sus logias en el mismo Odoo: las crea, las supervisa, contesta sus trámites,
emite sus diplomas y les cobra la capitación. Sirve igual para el cuerpo superior de otra orden.

## Ponerlo en marcha

1. Se crea a mano el cuerpo superior, con su compañía y su tesorería, y se añaden sus primeros
   oficiales (*Configuración > Añadir un primer oficial*).
2. En su ficha, pestaña *Accesos*, cada cargo lleva **dos accesos con dos buzones**:
   *Trabaja en su cuerpo* escribe, y solo en la compañía de la Gran Logia; *Lee los cuerpos de
   debajo* lee todas sus logias y no escribe en ninguna. Este se actualiza solo cuando se crea o se
   cierra una, y el de una provincia solo alcanza las suyas.
3. Al abrir el acceso del Gran Secretario, los trámites de las logias empiezan a contestarse aquí
   (*Jurisdicción > Contesta aquí las solicitudes*) y sus secretarios ya no anotan cartas a mano.

Los cargos se reconocen por su código: `grand_master`, `grand_secretary`, `grand_treasurer`,
`provincial_grand_secretary`, `provincial_grand_treasurer`. `fraternity_order_mason` ya los trae.

Quien supervisa elige arriba, en el menú de compañías, qué logias quiere ver a la vez.

## Crear y cerrar una logia

*Cuerpo superior > Cartas patentes*. Con la carta (número, fecha, tipo, de quién depende) un botón
crea el cuerpo, su compañía independiente, su plan contable y sus diarios, los conceptos de cuota de
la plantilla y los accesos de sus oficiales. Tarda unos diez segundos. Para varias, *Poner en la
cola*: se crean solas, una detrás de otra.

- **Añadir un primer cargo**, en la misma carta, pone a quien preside, al secretario y al tesorero, una sola vez cada
  uno. Su acceso se abre y sale su invitación. A partir de ahí la logia registra a los suyos.
- Una provincia lleva además un segundo buzón para su secretario, el que lee sus logias.
- Quien pulsa el botón no se queda con acceso a la logia nueva.
- Si falta el módulo contable del país, se avisa y no se crea nada: hay que instalarlo antes.

*Cerrar una logia* exige que no quede nadie: puede dar de baja a sus miembros o pedir a otra logia que
los reciba. Después cierra los accesos y archiva la compañía. No borra nada; para volver a consultarla,
el administrador reactiva la compañía.

## Candidatos y actas, con un motivo

La supervisión no ve ni que existen. En *Aperturas del cuerpo superior* elige la logia y escribe por
qué; nadie lo aprueba, y tiene siete días. La logia recibe una tarea y ve quién entró, cuándo, por qué
y cada expediente o acta que leyó o exportó. El plazo termina a su hora, sin reiniciar nada.

## Trámites

Quien contesta sale del nombre de la autoridad que dice cada tipo de movimiento o regla de grado: si
coincide con el cargo de Gran Maestro, solo él; el resto, el Gran Secretario. Se puede cambiar en
*Contesta*. Quien llega de otra obediencia espera hasta que esta figure como reconocida en la lista.

Con capitación pendiente de más de seis meses se paran las solicitudes de la logia. Los meses y si solo
se avisa se eligen en la ficha de la Gran Logia.

## Capitación

- *Tarifas*: cada miembro cuenta en la **primera** que le corresponde. Una exención (cincuenta años en
  la orden, honorarios) es una tarifa de importe cero puesta por encima.
- Cada mes se cuentan los miembros activos **el día 1** y sale una factura por logia, con números por
  categoría y nunca nombres. Lo que una logia registra tarde se corrige solo en la siguiente, hasta
  doce meses atrás. Si las correcciones superan al mes, sale una factura rectificativa.
- Una provincia con tesorería propia tiene sus tarifas y emite la suya.
- *Capitación de cada logia* la compara con lo que la logia ha cobrado a los suyos para ese cuerpo.

La factura llega a la logia como gasto con `fraternity_grand_oca`. Sin él, la logia lee su
capitación en *Tesorería > Capitación de cada logia*.

## Diplomas, visitas y copia

- **Diplomas**: cada tipo lleva su texto, su numeración y la imagen de fondo que suba la organización.
  Se emiten solos al registrar el grado. Un duplicado se pide con una solicitud.
- **Visitas y distritos**: el informe lo leen quien lo escribe y los cuerpos de encima; quien preside
  la logia visitada, solo si se comparte.
- **Llevarse todo lo de mi logia**: lo pide el secretario y lo aprueba quien preside. Es un archivo
  con hojas CSV y los documentos, solo de esa logia, que se borra a los siete días.
- **Bloquear a un antiguo miembro** que pasó por varias logias: lo hace el Gran Secretario.

## Datos de demostración

En una base creada con `--with-demo` y con `fraternity_order_mason` instalado, la Gran Logia de Farolandia tiene a sus
tres cargos, dos solicitudes por contestar, una carta patente sin crear, la capitación del mes, una circular y una
reunión convocada en la logia n.º 1. Todo es inventado.

| Usuario | Acceso |
|---|---|
| `gransecretario@example.com`, `granmaestro@example.com`, `grantesorero@example.com` | Trabajan en la Gran Logia |
| `supervision.gransecretario@example.com`, `supervision.granmaestro@example.com`, `supervision.grantesorero@example.com` | Leen las logias |

La contraseña de todos es `demo`. No cargue estos datos en un servidor accesible desde internet.
