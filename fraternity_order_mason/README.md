# Fraternity: Masonería (`fraternity_order_mason`)

Catálogo de una jurisdicción masónica para `fraternity`. Son solo datos: tipos de cuerpo, grados,
cargos, trámites, tipos de reunión y vocabulario. Contiene únicamente nombres administrativos; no
hay textos, signos ni nada propio de los rituales.

Al instalarlo aparece la orden «Masonería» en **Fraternity > Configuración**. Todo se puede
cambiar ahí y una actualización del módulo no pisa los cambios. Falta crear los cuerpos: primero la
Gran Logia y después sus logias, cada una con su compañía.

## Trámites

| Trámite | Qué pide |
|---|---|
| Iniciación | La matrícula, antes de la ceremonia |
| Afiliación dentro de la obediencia | Solo se comunica |
| Afiliación desde otra obediencia, regularización, reincorporación | Autorización del Gran Maestro |
| Baja voluntaria | Vale al momento, salvo deuda |
| Retirada temporal | Hasta un año, prorrogable una vez, sin cuota |
| Suspensión y su fin | Autorización de la Gran Logia |
| Irradiación | Aprobación de la Gran Asamblea |

Lo que pide autorización queda en espera y no tiene efecto hasta anotar la carta recibida.

**Quien llega de otra obediencia** es una persona nueva en el registro. El secretario usa
**Miembros > Añadir un miembro que ya lo era**, marca «Llega de otra jurisdicción», elige el
trámite y escribe sus grados con las fechas en que los recibió. Se abre una solicitud de ingreso; el
miembro se crea al anotar la autorización, con la matrícula que haya dado la Gran Logia.

## De dónde sale cada valor

El modelo son las
[Constituciones y Reglamentos Generales de la Gran Logia de España](https://www.gle.org/masoneria/constituciones-gle/),
consultados por partes el 31 de diciembre de 2026. Este módulo no es de la Gran Logia de España ni
tiene su aval.

| Valor | Fuente pública |
|---|---|
| Logia: mínimo de 7 miembros | Constitución, art. 9 (para pedir la carta patente hacen falta 9 Maestros, Reglamentos, art. 1) |
| Gran Logia Provincial: mínimo de 100 miembros | Constitución, art. 10 (y además 6 logias, que el módulo no comprueba) |
| Triángulo: mínimo de 3 Maestros, adscrito a una logia | Reglamentos, art. 29 |
| Mayoría de edad | Reglamentos, art. 13 |
| Matrícula antes de la ceremonia | Reglamentos, art. 14 |
| Tres meses en cada grado, que el Gran Maestro puede cambiar | Reglamentos, art. 16 |
| Afiliación desde otra obediencia, regularización y reincorporación, con el Gran Maestro | Reglamentos, art. 13 |
| Afiliación a otras logias con una sola matrícula | Reglamentos, art. 17 |
| Baja voluntaria; baja por tres capitaciones o seis meses de ausencia; exclusión | Constitución, art. 6; Reglamentos, art. 20 |
| Retirada temporal de un año, prorrogable otro, sin capitación, y después pase a sueños | Reglamentos, sección sobre la retirada temporal |
| La irradiación la aprueba la Gran Asamblea | Constitución, arts. 3 y 12 |
| Cargos de logia; Venerable Maestro y Tesorero electivos; un solo oficio por logia, y ser Maestro | Reglamentos, arts. 9 a 11 |
| Gran Maestro, Gran Orador y Gran Tesorero electivos; Diputado Gran Maestro; Gran Secretario | Constitución, arts. 12 y 15 a 19 |
| Gran Maestro Provincial, designado; Gran Secretario Provincial | Constitución, art. 10; Reglamentos, art. 29 |
| Tenida ordinaria, extraordinaria (dos días hábiles de aviso) y blanca | Reglamentos, arts. 5 y 8 |

**Lo tiene que validar alguien de la orden**, porque no aparece en lo consultado o es una
interpretación:

- el quórum de 7 en una logia y de 3 en un triángulo;
- que un triángulo tenga los mismos cargos que una logia;
- que la suspensión y su fin los autorice la Gran Logia;
- que la retirada temporal valga solo en la logia que la concede, y no en las demás del miembro;
- que quien está en retirada temporal conserve el portal;
- el Gran Tesorero Provincial, y que los Grandes Oficiales restantes sean de designación;
- la tenida magna y la fúnebre;
- los nombres de los trámites, el nombre «Experto» para los dos Diáconos o Expertos, y el
  vocabulario («Hermano», «Taller»).

**Reglas públicas que el programa no comprueba:** que un afiliado secundario no sea Venerable
Maestro ni Vigilante (art. 17), los dos cursos seguidos como máximo del Venerable Maestro (art. 9),
los cuatro quintos de los votos de una exclusión (art. 20), los dos iniciados por tenida (art. 14)
y que cinco de los siete miembros sean Maestros. La dispensa para tener dos cargos (art. 10) se
aplica quitando la incompatibilidad en la ficha del cargo.

## Datos de demostración

Solo se cargan en una base creada con `--with-demo`. Todo es inventado: la Gran Logia de Farolandia,
las logias Faro del Norte n.º 1 y Cumbre Serena n.º 2 con 12 miembros cada una, uno de ellos en las
dos, y un candidato. Las listas de `demo/` son las mismas que se importan y sirven de ejemplo.

| Usuario | Acceso |
|---|---|
| `venerable.logia1@example.com`, `venerable.logia2@example.com` | Quien preside |
| `secretario.logia1@example.com`, `secretario.logia2@example.com` | Secretario |
| `tesorero.logia1@example.com`, `tesorero.logia2@example.com` | Tesorero |
| `supervision.granlogia@example.com` | Supervisión, solo lectura |

La contraseña de todos es `demo`. Es pública: no cargue estos datos en un servidor accesible desde
internet.
