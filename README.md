# Control de medicación para Home Assistant

Integración local para registrar medicamentos, recordar tomas y vigilar existencias.
No calcula ni recomienda tratamientos: introduce y verifica siempre la pauta prescrita.
Los avisos dependen de Home Assistant, la red y los dispositivos; no sustituyen a
un sistema médico ni garantizan que una toma se haya realizado.

## Instalación

El código usa la API de validación de Home Assistant 2026.12; no se ha
comprobado su compatibilidad con versiones anteriores.

1. Copia `custom_components/control_medicacion` a
   `/config/custom_components/control_medicacion` en Home Assistant.
2. Reinicia Home Assistant.
3. En **Ajustes → Dispositivos y servicios → Añadir integración**, busca
   **Control de medicación**. Crea primero los perfiles de personas y después
   añade un medicamento o una medición para cada destinatario.

También puedes instalarlo como repositorio personalizado de HACS:

1. En HACS, abre **Repositorios personalizados**.
2. Añade `https://github.com/diegoscorpions/hamedication` con categoría
   **Integración**.
3. Descarga **Control de medicación** y reinicia Home Assistant.
4. Añade la integración y configura los perfiles, medicamentos y mediciones.

Incluye `hacs.json` para esta distribución; no forma parte del catálogo oficial
de HACS. La instalación mediante HACS todavía debe verificarse en una instancia
real.

## Configuración

### Personas y stock

Los perfiles de persona no son cuentas de Home Assistant ni entidades `person`.
Solo necesitan un nombre; su ID estable es el ID de la configuración del perfil.
Cada tratamiento y medición debe seleccionar un perfil. El mismo medicamento
para dos personas se configura dos veces: conserva dosis, horarios y registro
de tomas independientes. Los nombres de los dispositivos y los avisos incluyen
la persona; los atributos y eventos incluyen `person_id` y `persona`.

Al crear cada tratamiento puedes elegir:

- `independent`: existencias exclusivas de ese tratamiento.
- `shared`: un suministro físico común. Usa el mismo `stock_group` (por ejemplo
  `frasco_compartido`) en los tratamientos que consuman ese mismo medicamento.
  La unidad y el contenido por envase deben coincidir. Las dosis pueden diferir.

El primer tratamiento de un grupo establece el stock inicial. Al unirse otro,
su stock inicial **no se suma**: utiliza el stock ya existente. Una compra o ajuste
hecho desde cualquier miembro modifica el stock de todos. Los registros de toma
siguen siendo individuales y se guardan junto con el stock común en una escritura
atómica. Los mínimos y destinatarios de los avisos se configuran por tratamiento.
No agrupes medicamentos distintos solo porque sus envases tengan la misma unidad.

El modo y grupo de stock no se cambian desde las opciones: crea un tratamiento
nuevo y ajusta explícitamente sus existencias si necesitas reorganizar suministros.
Tampoco se cambia la persona de un tratamiento existente, para no trasladar su
historial de tomas a otra persona.

**Actualizar desde 0.1:** crea perfiles y selecciona la persona en las opciones
de cada medicamento existente. Sin destinatario la configuración muestra un error
explícito; no se asigna automáticamente una persona ni se borra el stock anterior.
Los tratamientos existentes mantienen stock independiente.

Introduce el nombre, la unidad de stock (`ml`, `comprimidos`, `dosis`, etc.),
la cantidad por toma, el contenido de cada envase, las existencias iniciales,
el mínimo para comprar y las horas locales separadas por comas, por ejemplo
`08:00, 20:00`. El número de tomas diarias es el número de horas. La misma
cantidad se aplica a todas las horas de un medicamento; para pautas con cantidades
diferentes hace falta otra configuración y llevar el stock por separado.

Opcionalmente, introduce servicios existentes como
`notify.mobile_app_mi_telefono, notify.mobile_app_otro_telefono` para los
recordatorios y alertas de stock, y otros servicios para informar de las tomas
realizadas. Los servicios `notify` deben aceptar el campo `message`; los altavoces
que usan otras acciones o TTS requieren una automatización basada en los eventos.
Los fallos de envío se registran en Home Assistant. La configuración se puede
editar desde las opciones de la integración; el stock no se reinicia.

Ejemplos: un frasco de 100 ml con una toma de 2,5 ml se configura con
contenido `100` y dosis `2.5`. Un inhalador de 200 pulsaciones con dos
pulsaciones por toma se configura con contenido `200`, unidad `dosis` y
cantidad `2`. Para el separador decimal utiliza un punto.

Cada medicamento genera sensores de stock, próxima toma, última toma y número
de tomas diarias, además de un sensor binario de stock bajo. El identificador
`config_entry_id` aparece en los atributos del sensor de stock y permite
seleccionar el medicamento en las acciones. Los datos se guardan localmente;
eliminar la configuración elimina también su registro local de stock y tomas.
Trata esos datos y los destinatarios de los avisos como información sensible.

### Estado booleano de cada toma

Se crea un `binary_sensor` por horario de cada medicamento, por ejemplo
**Toma 08:00 realizada** y **Toma 20:00 realizada**:

- `on`: la toma de ese horario **de hoy** está registrada.
- `off`: la toma de ese horario de hoy todavía no está registrada.

Se actualizan al ejecutar `control_medicacion.registrar_toma` y vuelven a `off`
al cambiar de día, según la zona horaria de Home Assistant, sin borrar el historial.
Un reinicio conserva las tomas registradas del día. Registrar una toma de ayer
no activa el sensor de hoy. `off` no significa necesariamente que esté atrasada:
puede corresponder a un horario que aún no ha llegado.

Puedes añadir estos sensores a una tarjeta de entidades del panel o utilizarlos
en condiciones de automatizaciones. Sus atributos incluyen `config_entry_id`,
`hora` y `fecha`. Son indicadores de solo lectura; para marcar una toma utiliza
la acción de registro, que también descuenta el stock.

### Registrar tomas por voz

También se crea un `switch` por horario, por ejemplo **Registrar toma 08:00**.
Activarlo ejecuta el mismo registro que `control_medicacion.registrar_toma`:
marca únicamente ese medicamento y horario de hoy, descuenta stock y envía
los avisos configurados. Su estado refleja el registro real, incluso si se
registró mediante la acción en lugar del interruptor. Una toma duplicada
devuelve un error y no vuelve a descontar stock. Desactivar una toma registrada
devuelve un error: no borra el historial ni devuelve existencias.
Estos interruptores también vuelven a `off` al cambiar de día.

Expón únicamente los interruptores de registro que necesites:

- **Assist:** en **Ajustes → Asistentes de voz → Exponer**, selecciona cada
  interruptor. Usa nombres o alias que identifiquen medicamento y hora, como
  **Toma medicamento ejemplo de las ocho**, y un comando de activación.
- **Alexa / Google Assistant:** expón esos interruptores mediante sus respectivas
  integraciones, por ejemplo Home Assistant Cloud, y sincroniza los dispositivos.
  El enlace con esos servicios no está incluido en esta integración.
- Para decir **«He tomado el medicamento ejemplo de las ocho»**, configura una
  automatización con disparador de frase en Assist o una rutina en Alexa/Google
  que active el interruptor correspondiente. No se reconoce automáticamente esa
  frase solo por exponer la entidad.

Ejemplo para Assist; sustituye la frase y la entidad por las tuyas:

```yaml
alias: Registrar medicamento ejemplo de las ocho por voz
triggers:
  - trigger: conversation
    command:
      - "He tomado el medicamento ejemplo de las ocho"
actions:
  - action: switch.turn_on
    target:
      entity_id: switch.ejemplo_registrar_toma_08_00
  - set_conversation_response: "La toma del medicamento ejemplo de las ocho está registrada."
```

La confirmación solo se ejecuta si el registro termina sin errores. La voz
declara una toma realizada, no ordena ingerir una nueva dosis. Identifica siempre
el medicamento y horario y evita exponer estos interruptores a rutinas genéricas
que enciendan todos los dispositivos. La exposición a servicios externos puede
compartir información sobre tu medicación: usa alias discretos si lo necesitas.
La compatibilidad efectiva por voz debe comprobarse en tu instalación.

## Mediciones e historial

Añade una configuración de **medición** por persona y tipo o intervalo. Tipos
estándar:

| Tipo | Unidad | Intervalo |
| --- | --- | --- |
| `temperatura` | `°C` | 0 |
| `saturacion` | `%` | 0 |
| `frecuencia_cardiaca` | `lpm` | 0 |
| `tos` | `veces` | Por ejemplo 10 minutos |

También puedes crear tipos personalizados (`glucosa`, etc.) con su unidad.
La temperatura es un valor, no un diagnóstico de fiebre. No se calculan umbrales
clínicos ni se recomiendan tratamientos. En los recuentos, la fecha y hora
representan el **final del intervalo**, y el valor representa el número de
eventos durante ese intervalo; no un contador acumulado.

Cada medición tiene un sensor de último valor con fecha/hora e intervalo en sus
atributos, y otro de próxima medición. Las horas de recordatorio son opcionales
y locales a Home Assistant. Se envía el evento
`control_medicacion_recordatorio_medicion` y los avisos `notify` configurados;
no se inventa un valor si no registras la medición. Cada horario recuerda medir,
incluso aunque se haya anotado otro valor antes. No se recuperan recordatorios
perdidos mientras Home Assistant estaba apagado.

Para captura automática, selecciona un sensor existente. Se guarda una fila
cuando cambia su **valor**, no cuando solo cambian atributos. La unidad debe
coincidir exactamente (para frecuencia cardiaca se acepta también `bpm`,
equivalente a `lpm`); los valores inválidos o unidades incompatibles se
registran como errores. `unknown`/`unavailable` no producen una medición.
No se captura automáticamente el estado inicial ni se convierten unidades.
Para la tos, usa un sensor que ya proporcione recuentos por intervalo; no se
convierten contadores acumulados ni se detecta tos desde audio.

La base de datos SQLite está en `.storage/control_medicacion.sqlite3`, con una
fila por lectura, persona, configuración, tipo, unidad, intervalo, fecha UTC
y origen. Se conserva tras reinicios y no depende del historial de Recorder.
Las lecturas retroactivas no sustituyen el sensor de última medición por una
más antigua. Persona, tipo, unidad e intervalo son la identidad de una medición:
para cambiarlos crea otra configuración y conserva el significado del historial.

### Panel de tablas y gráficas

Los administradores disponen de **Medicación y mediciones** en la barra lateral.
Permite elegir persona y medición, filtrar fechas, introducir valores y consultar
una tabla paginada y una gráfica. Las fechas del formulario se interpretan en la
zona horaria del navegador y se convierten a UTC. La gráfica requiere seleccionar
una medición y representa los registros de la página visible, hasta 100 por página.
No mezcla tipos, unidades o intervalos ni interpreta resultados.

### Acciones de medición

Estas acciones y la API del panel requieren administrador. Las automatizaciones
internas de Home Assistant pueden utilizarlas. El ID de la configuración aparece
en los atributos del sensor de última medición y el ID de persona en `person_id`.

```yaml
action: control_medicacion.registrar_medicion
data:
  config_entry_id: "ID_DE_CONFIGURACION_DE_MEDICION"
  valor: 37.5
  fecha_hora: "2026-12-29T13:00:00+01:00"  # opcional; por defecto ahora
```

La fecha debe incluir zona horaria. Se emite
`control_medicacion_medicion_registrada` con la lectura y su persona.

```yaml
action: control_medicacion.consultar_mediciones
data:
  person_id: "ID_DEL_PERFIL"
  desde: "2026-12-01T00:00:00+01:00"
  hasta: "2026-12-31T23:59:59+01:00"
  limite: 100
  offset: 0
response_variable: historial
```

La respuesta incluye `items`, `total` y `has_more`. Puedes filtrar también por
`config_entry_id`. El máximo es 500 filas por consulta; utiliza `offset` para
recuperar páginas adicionales.

### Privacidad y eliminación

Los perfiles no autentican ni restringen por sí mismos a los usuarios de HA.
El panel y las consultas de mediciones son solo para administradores, pero
las entidades, eventos y avisos siguen las reglas generales de tu instalación.
Exponer entidades a asistentes externos puede compartir información de salud.
Protege también las copias de seguridad y los archivos locales.

Eliminar una configuración de medición no elimina sus lecturas históricas.
Para borrar todo el historial de una persona de forma explícita:

```yaml
action: control_medicacion.eliminar_mediciones
data:
  person_id: "ID_DEL_PERFIL"
  confirmar: true
response_variable: resultado
```

Devuelve `deleted` y actualiza los sensores de medición. La eliminación es
permanente en el historial activo, pero no purga copias de seguridad ni garantiza
el borrado forense de páginas SQLite. Para eliminar un perfil, elimina primero
los tratamientos y configuraciones de medición que lo referencian; al eliminarlo
se borra también su historial de mediciones. Si se elimina un perfil aún vinculado,
las configuraciones dependientes se recargan con un error de destinatario inválido;
Home Assistant no permite a esta integración vetar esa eliminación.
Eliminar un tratamiento compartido
no resta stock a los otros miembros; eliminar el último miembro elimina el
almacenamiento de ese grupo.

## Acciones de medicación

Se pueden ejecutar desde **Herramientas para desarrolladores → Acciones**,
automatizaciones o botones de un panel. Sustituye el identificador de ejemplo:

```yaml
action: control_medicacion.registrar_toma
data:
  config_entry_id: "ID_DEL_MEDICAMENTO"
  hora: "08:00"
  # fecha: "2026-12-29"  # opcional, fecha local de hoy o ayer; por defecto hoy
```

La hora debe coincidir con una de las configuradas. Una misma fecha y hora no
puede registrarse dos veces, incluso tras reiniciar. Si la toma supera el stock
registrado, se registra igualmente, el stock queda en cero y se escribe un aviso
en el registro: ajusta las existencias si no reflejan la realidad. La acción
registra lo que declara el usuario, no comprueba que se haya ingerido la dosis.

```yaml
action: control_medicacion.registrar_compra
data:
  config_entry_id: "ID_DEL_MEDICAMENTO"
  envases: 2
```

La compra suma el contenido configurado multiplicado por el número entero de
envases. Para corregir una discrepancia:

```yaml
action: control_medicacion.ajustar_stock
data:
  config_entry_id: "ID_DEL_MEDICAMENTO"
  cantidad: 35.5
```

## Avisos y automatizaciones

Se emiten los eventos `control_medicacion_recordatorio`,
`control_medicacion_toma_realizada` y `control_medicacion_stock_bajo`.
Incluyen `config_entry_id`, `medicamento`, `stock` y `unidad`; los eventos de
toma también incluyen `fecha`, `hora` y `dosis`. El evento de toma realizada
incluye `stock_insuficiente`. El aviso de compra se envía al iniciar la
integración con stock bajo, cuando el stock cruza el mínimo y diariamente a
las 09:00 mientras siga bajo.

La detección de ausencia se configura externamente. Ejemplo: al salir, avisar si
la próxima toma de un medicamento es en las siguientes tres horas. Sustituye las
entidades y el servicio por los de tu instalación:

```yaml
alias: Llevar medicación al salir
triggers:
  - trigger: state
    entity_id: person.ejemplo
    from: home
    to: not_home
conditions:
  - condition: template
    value_template: >
      {% set next_dose = as_timestamp(states('sensor.ejemplo_proxima_toma'), none) %}
      {{ next_dose is not none and 0 <= next_dose - as_timestamp(now()) <= 10800 }}
actions:
  - action: notify.mobile_app_mi_telefono
    data:
      message: "Recuerda llevar tu medicación; tienes una toma en las próximas tres horas."
```

Los recordatorios solo se ejecutan mientras Home Assistant está funcionando;
no se recuperan automáticamente los horarios perdidos durante una caída o un
reinicio. Durante cambios de hora se utiliza el horario local de Home Assistant;
una hora local inexistente no tiene recordatorio. Configura mecanismos alternativos
si necesitas garantías de aviso.

## Pruebas de desarrollo

`python3 -m unittest discover -s tests -v` ejecuta pruebas aisladas de cálculo
y estado con componentes de Home Assistant simulados. Si está instalado
`probatio`, también verifica los esquemas de configuración y acciones. Estas
pruebas no sustituyen a las de instalación en una instancia real.
