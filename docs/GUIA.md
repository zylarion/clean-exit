# Guía de Clean Exit

Clean Exit prepara la salida de una persona de la empresa: busca todas sus cuentas, propone qué
hacer con cada una, espera la aprobación de alguien, ejecuta solo lo aprobado y vuelve a revisar.

Todos los datos son inventados. El código se escribió desde cero para este proyecto y no viene de
ningún empleador ni cliente.

## Probarlo

Necesita Python 3.11 o superior. No pide llaves ni cuesta nada.

```sh
pip install .
clean-exit demo --out informe.md   # una salida completa, sin navegador
clean-exit serve                   # la página, en http://127.0.0.1:8000
```

En la página: elige quién sale y quién decide, prepara el plan, aprueba o rechaza cada paso,
ejecuta lo aprobado, revisa de nuevo y abre el informe. Para empezar de cero, cierra la página y
corre `clean-exit seed`.

## La demo web

`site/` es una página fija: repite tres casos grabados, sin servidor, sin llave y sin costo. Quien
la visita aprueba o rechaza cada paso y ve qué queda abierto. Está en
https://zylarion.github.io/clean-exit/, que la sirve el repo del portafolio desde su carpeta
`clean-exit/`. No se publica sola: cuando cambies `site/`, copia la carpeta allá, cambia el enlace
del pie de `index.html` si hace falta y súbela. Para verla en tu computador:

```sh
python -m http.server -d site   # y abre http://localhost:8000
```

Si cambias las reglas o la empresa inventada, corre `clean-exit record` para grabar los casos de
nuevo. Una prueba compara la página con el programa usando decisiones al azar, así que si dejan de
coincidir, falla. Esa prueba necesita Node.

## Las trampas

La empresa inventada tiene 50 personas y seis aplicaciones: directorio, correo, chat, código, mesa
de ayuda y nube. Algunas personas traen problemas puestos a propósito:

- **Alias:** una cuenta con otro correo de la empresa, a veces sin registrar.
- **Correo personal:** una cuenta de código creada con un correo de fuera.
- **Dos identidades:** alguien que fue contratista y conserva la cuenta vieja.
- **Cuenta de administrador aparte:** no tiene correo, solo un usuario parecido.
- **Llave viva en una cuenta cerrada:** cerraron la cuenta, pero la llave sigue sirviendo.
- **Cuenta de servicio:** es un proceso, no una persona. No se cierra, se le cambia el responsable.
- **Repositorio con un solo dueño:** hay que sumar otro dueño antes de cerrar la cuenta.
- **Tocayos:** dos personas con el mismo nombre completo.
- **Seudónimo:** una cuenta sin ninguna pista. No se puede atribuir, así que el informe la muestra
  para que alguien la reconozca.

## Cómo está hecho

| Pieza | Archivo | Qué hace |
|---|---|---|
| Empresa inventada | `world.py` | Crea personas, cuentas y trampas. La respuesta correcta queda fuera de la base |
| Búsqueda | `discovery.py` | Decide de quién es cada cuenta, con su evidencia y su nivel de certeza |
| Plan | `planner.py` | Arma la lista de pasos. Un modelo puede comentarla, no cambiarla |
| Caso | `cases.py` | Aprobar, ejecutar, deshacer, revisar de nuevo y guardar el registro |
| Aplicaciones | `apps.py` | El único código que cambia las aplicaciones simuladas |
| Informe | `report.py` | La evidencia de la salida |
| Página, MCP y comandos | `api.py`, `mcp_server.py`, `cli.py` | Las tres formas de usarlo |

## Decisiones

- **Sin modelo por defecto.** Así corre gratis y siempre igual. El modelo es opcional y solo
  explica pasos o marca dudas.
- **La aprobación queda atada al paso exacto.** Si el paso cambia después, no se ejecuta.
- **El MCP no puede aprobar.** Un asistente prepara y ejecuta lo aprobado, nada más.
- **La segunda revisión usa otra lógica.** Para que algo se escape, las dos tendrían que fallar
  igual.
- **Revocar una llave no se deshace.** En la vida real tampoco: se crea una nueva.

## Resultados y límites

Los números y los límites están en el [README](../README.md). Se repiten con
`python -m evals.run`, que guarda los datos con `--json docs/eval.json`.

Al grabar la demo apareció un error de la primera versión: en 24 de las 1.000 salidas, la segunda
revisión le atribuía a la persona la cuenta vieja de un tocayo. Está corregido y la evaluación ahora
lo cuenta.

Lo que falta: medir calidad, costo y tiempo con un modelo real.
