# Progreso

Para que otra sesión pueda seguir sin la conversación.

| Fase | Estado |
|---|---|
| 0. Preparación y prototipo | Hecha. Medidas en `fase0-prototipo.md` |
| 1. Base | Hecha |
| 2. Accesos y separación | Hecha. La revisó un agente que no la escribió |
| 3. Masonería e importación | Hecha. Falta que alguien de la orden valide los datos |
| 4. Tesorería | Hecha con extractos inventados. Falta probar uno real |
| 5. Portal y primera logia | Hecho el módulo. Faltan el servidor y las dos semanas de uso real |
| 6. Reuniones | Hecha |
| 7. Biblioteca y publicaciones | Hecha |
| 8. Gran Logia | Hecha |
| 9. Piloto de la Gran Logia | Sin empezar: solo lo pueden hacer personas. Hay un recorrido automático con datos inventados |
| 10. Envío entre sistemas | Hecha con dos servidores en la misma máquina. Falta entre dos dominios reales |

## Cómo comprobarlo

- `scripts/run_tests.sh <módulo>` y `scripts/run_tests.sh --all`: lo mismo que ejecuta GitHub.
- `scripts/e2e/first_lodge.py`: una logia, desde la instalación hasta restaurar una copia.
- `scripts/e2e/grand_lodge.py`: una Gran Logia con una provincia y tres logias.
- `scripts/e2e/two_systems.sh`: dos servidores que se emparejan y se envían documentos.
- `scripts/mutate_rules.py`: debilita cada regla de acceso y dice si alguna prueba lo nota.

## Pendiente de Luis

- Opinión de un abogado antes de meter datos reales, y de un asesor fiscal sobre el IVA de las cuotas.
- Alguien de la orden que valide grados, cargos, trámites, quórum y vocabulario
  (lista en `fraternity_order_mason/README.md`).
- Servidor, dominio neutro, buzones de los cargos y correo de salida.
- Un extracto bancario real y, si se quiere pago en línea, las claves de la pasarela.
- Dos semanas de uso con una logia y cuatro de piloto con una Gran Logia.

## Sin comprobar

- Las pantallas en un navegador real: solo se han probado como las pide el navegador, sin JavaScript.
- Leer un QR con la cámara, pagos en línea y envío por un servidor de correo real.
- Varias personas trabajando a la vez y un servidor con carga.

## Ideas que quedaron fuera

- Los diplomas no viajan entre dos sistemas, y la logia sin Odoo entrega su archivo a la Gran
  Logia, que lo carga; no hay página del portal para subirlo.
- Otras órdenes, gestión de casos de socorro, asambleas y voto de la Gran Logia y sitio público.
