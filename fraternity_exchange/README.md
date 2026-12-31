# Fraternity Exchange

Une dos Odoo: el de una Gran Logia y el de una logia que lleva el suyo por su cuenta. Solo hace falta
en ese caso. Las logias que trabajan en la instalación central no lo necesitan.

## Conectar

1. **Gran Logia**: *Otros sistemas → Conexiones → Nuevo*, «Un cuerpo por debajo del nuestro», la logia,
   y «Dar un código». El código se enseña una sola vez, sirve una vez y caduca a las 48 horas.
2. **Logia**: *Conexiones → Nuevo*, «Nuestro cuerpo superior», la dirección (`https://odoo.ejemplo.org`)
   y «Conectar». Antes de escribir el código se lee la lista de los datos que van a salir.
3. Los dos secretarios se leen por teléfono los seis grupos de números. Tienen que ser iguales. Hasta que
   los dos pulsan «Los números coinciden» no se acepta nada.

La logia empieza declarando a todos sus miembros con un retorno de movimientos.

## Qué viaja

| Sube | Baja |
|---|---|
| Solicitudes y sus cancelaciones | Respuestas, con la matrícula |
| Retornos: movimientos y grados, oficiales, anual | Aceptación o devolución, con el motivo en cada línea |
| Copia de consulta, cada noche: contactos y saldos | Matrículas y situación, donde manda el registro superior |
| Quién ha leído cada publicación | Publicaciones, con su mismo grado mínimo |
| Un acta o un expediente, solo si se pide y la logia lo envía | La petición, con quién la hace y por qué |
| | Aviso de capitación, por categorías y sin nombres |

- La logia ve «Pendiente» hasta que llega el acuse. Si no hay red, se reintenta solo.
- La Gran Logia compara cada retorno con su registro al llegar, y propone el motivo en cada línea que
  no encaja. Nada entra en el registro hasta que lo acepta.
- La copia de consulta se guarda aparte y no cambia el registro. Un expediente o un acta se pueden
  abrir siete días.
- «Cortar la conexión» vale al momento. Para volver hace falta otro código.

Una logia **sin Odoo** rellena la plantilla de Excel, y la Gran Logia la carga en *Cuerpo superior →
Cargar el archivo de un cuerpo*. También admite el archivo `.json` que da el botón «Descargar como
archivo» de un retorno.

## Para quien administra el servidor

- Solo se abre `POST /fraternity/exchange/v1`, y solo por HTTPS. Con un proxy delante hay que poner
  `proxy_mode = True`, porque si no Odoo cree que la petición llega sin cifrar y la rechaza.
- El proxy debe admitir 12 MB en esa dirección y no guardar el contenido en sus registros.
- Los relojes de los dos servidores no pueden diferir más de diez minutos.
- La logia no tiene que abrir nada: es siempre ella la que llama, cada diez minutos.
- Las claves privadas no las lee nadie desde Odoo, tampoco un administrador. Quien puede leer la base de
  datos o el servidor sí las tiene.
- El límite es de 120 peticiones por minuto y dirección, y de 15 rechazadas, en cada proceso de Odoo.
  Un límite común a todos se pone en el proxy.
- El motivo de un rechazo está en el registro del servidor. Fuera, la respuesta es siempre la misma.

## Para programar

- Un tipo de documento se declara en `fraternity.exchange.registry._get_types()`: modelo, método que lo
  lee (`(payload, body)`), sentido y lista de campos. Lo que no está en la lista no sale ni entra.
- `fraternity.exchange.message._queue(peer, tipo, payload, registro)` lo deja en la cola.
- `peer._collect()` es el punto de extensión para lo que se busca en cada contacto en vez de encolarlo al
  ocurrir. Así viajan las publicaciones y la capitación, sin depender de esos módulos.
- `scripts/e2e/two_systems.sh` arranca dos servidores, los conecta y recorre el circuito completo con un
  intermediario que corta, repite y cambia las cartas.
