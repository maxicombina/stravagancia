# garage-051 · Más estadísticas: ritmo, medias y máximos por salida, sensores, semanas, objetivo y tendencia (22 nov 2026)

> **Estado: implementada y verificada el 23 nov 2026 (§13); commit y push el 24 nov, sin fusionar.** Aprobada
> para implementar el 22 nov 2026. Rondas 1 y 2 de la crítica adversarial
> aplicadas (§12). El usuario eligió la recomendada en P1, P2 y P3 (§5). Escrita sobre la rama
> `garage-051-estadisticas`, nacida de `garage-053-posponer` en `f4dbd01` («Anillos», las
> fricciones de garage-047 y posponer de garage-053, terminados y sin fusionar; no se fusiona).
> La `0013` va sin la columna `trainer` (P3, recomendada).

Origen: `bd show garage-051`. El 3 nov el usuario dijo «siento que me faltan estadísticas»
y enseñó la pantalla Estadísticas de ProBikeGarage; pidió sumar lo de los paneles de
Grafana del legado («% de subida por km, cosas así»).

**Alcance decidido por el usuario** (3 y 20 nov 2026; no se vuelve a preguntar). Antes de
prod:
1. sin migración: velocidad media, % de subida por km, metros de subida por hora, promedio
   y máximo por salida de distancia, tiempo y desnivel, y una vista semanal además de la
   mensual;
2. migración `0013` y nueva descarga de Strava: velocidad máxima, cadencia media,
   temperatura media, pulsaciones media y máxima;
3. energía y potencia media: guardar la estimación de Strava marcada «≈», sólo en
   estadísticas, nunca en reglas de mantenimiento;
4. se muestra en Estadísticas por período y también en la ficha de bici y de pieza;
5. objetivo semanal de km y línea de tendencia, los dos.

Potencia máxima y normalizada: se ocultan si no hay dato. Después de prod (fuera): calorías,
por la cuota de la API.

**Lo mejor de Garage que no se pierde:** nunca presentar como medido lo que es estimado;
nunca usar lo estimado para el mantenimiento; un uso desconocido nunca oculta un aviso;
«sin dato» no es «cero».

**Regla de decisión.** Cada decisión va como D1–D34 con la recomendada, las alternativas y
por qué se descartan. Las tres que el usuario tiene que confirmar **antes de implementar**
están en §5 (P1–P3), en lenguaje llano: la forma de la `0013` (P1, P2) y una que no se
deduce de lo decidido porque ProBikeGarage y Grafana hacen cosas distintas (P3). Las demás
se aplican con la recomendada y llevan la marca **[052]** para el repaso con el usuario
antes de prod.

**Rutas.** Las que llevan carpeta son relativas a la raíz del repositorio. Las que no: los
`*.py` sin carpeta están en `garage/`, salvo los de servicio, que están en
`garage/services/` (`statistics.py`, `monthly.py`, `strava_sources.py`, `strava_sync.py`,
`rides.py`, `usage.py`, `export.py`, y los nuevos `ride_summary.py`, `weekly.py` y
`goals.py`); `garage_ui.py`, en `garage/templatetags/`; `garage.css` y `garage.js`, en
`garage/static/garage/`; las plantillas (`*.html`), en `garage/templates/garage/`.

**Migración.** Una, la `0013`, sólo aditiva y en su propio bloque (B7): siete columnas nulas
en `Ride` y `ActivitySource` y una tabla nueva para el objetivo semanal (§6.2). `0001`–`0008`
están en Neon y no se tocan; `0009`–`0012` siguen siendo sólo locales; nunca se aplica nada
en Neon.

---

## 1. Punto de partida (código en `f4dbd01`)

### 1.1 Estadísticas por período

- `statistics()` (`statistics.py:157-250`): una instantánea de lectura bajo el cerrojo del
  dueño (`:167-169`), con la suma **en Python**. Carga todas las salidas del dueño, **sin
  filtro de fecha**, con `.only("id", "started_at", "bike_id", "distance_m",
  "moving_time_s", "elevation_gain_m")` (`:175`), y todo `ItemUsage`, lecturas previas,
  intervenciones y montajes hasta el corte (`:180-187`). La llaman Estadísticas
  (`statistics_views.py:86`, `:103`), la ficha de pieza (`views.py:162`) y el uso de
  servicio (`service_usage.py:88`, `:155`). `METRICS` = km, tiempo en movimiento, salidas y desnivel (`:21`), con el
  comentario «Average power is not additive over a period and is left out» (`:20`).
- Período semiabierto `[desde, hasta)` por `started_at`; las salidas sin inicio no cuentan
  (`_select`, `:95-97`). `_select` no mira la modalidad: los totales cuentan cualquier
  salida con inicio, sea del deporte que sea (una salida manual admite cualquier modalidad,
  texto libre, `history_forms.py:95`). `_observed` (`:100-108`): un conjunto vacío es cero observado; si
  todos los valores son nulos, el total es desconocido; `missing_values` cuenta los nulos
  («los km son un mínimo»).
- Bici: sus salidas por `bike_id`. Pieza: sus filas `ItemUsage` (una por salida resuelta por
  montajes o perfiles, con el valor **íntegro** de la salida), y sólo con el uso calculado
  (`:176`, `:195`). Montajes recortados al período (`:209-219`). `overall` y `no_bike`: todas
  las salidas con inicio conocido (`:248-250`).
- Vista (`statistics_views.py:66-121`): chips «12 meses», «Este año», «Año pasado», «Todo»
  (`:21`) y «Personalizado» (formulario con bici, categoría, objeto, desde, hasta y zona).
  Los límites van en la zona del que mira (`period_bounds`, `:28-43`; `user_time_zone`,
  cookie `garage_tz`, por defecto `Europe/Madrid`, `timezones.py:12`, `:24-27`).
- Plantilla (`statistics.html`): cuatro tarjetas, km · h en movimiento · salidas · ↑ desnivel
  (la cuarta, sólo si hay desnivel; `:14-22`), nota de mínimos, gráfico mensual (`:24-31`),
  «Por bici», «Material más usado», «Gasto en mantenimiento» e informe detallado, con la nota
  «La potencia media no se suma entre salidas y no se muestra aquí» (`:76`).
- En Estadísticas y en las fichas de bici y de pieza **no hay** velocidad media, % de subida,
  subida por hora, medias ni máximos por salida, agrupación semanal, objetivo ni tendencia.
  **Sí hay** velocidad media **por salida**: `presentation.ride_speed`
  (`presentation.py:399-403`; `None` sin distancia o sin tiempo en movimiento, o con
  alguno de los dos a 0), que usan `review_views.py:56` y `usage_views.py:143-145`, y que
  `_ride_measures.html:4` pinta como «km/h media», con «—» si no hay dato, en
  `ride_review.html` y `usage_ride.html`. No existe ningún modelo de ajustes por usuario: el
  tema y la zona son cookies de `garage.js`.

### 1.2 Gráfico mensual

- `monthly_usage` (`monthly.py:50-103`): un período por mes local, del más antiguo al actual.
  Los límites son medianoches locales, así que el cambio de hora no los descuadra (docstring,
  `:56-60`). Abre `transaction.atomic()` y toma el cerrojo del dueño (`:79-80`) antes de su
  consulta `values_list("started_at", campo)` (`:93-94`): con `all_rides=True` son **5
  consultas capturadas** (savepoint, actor, cerrojo, filas y release; medido el 22 nov con
  una prueba desechable fuera del repositorio; `tests_mobile_item.py:109-112` cuenta las de
  una pieza). Un mes sin salidas vale 0 y uno con todo nulo es desconocido (`:100`); el mes
  en curso va `partial` (`:101-102`).
- `line_chart` (`charts.py:59-116`): SVG en el servidor, con funciones puras y sin consultas
  (`:1`). Escala 1-2-2,5-5 sobre el máximo de los valores (`:45-52`, `:66-71`). Un mes
  desconocido corta la línea y el mes en curso va discontinuo (`.chart .dash`,
  `stroke-dasharray: 3 4`, `garage.css:291`). Etiquetas sólo en el máximo y en el último.
  `empty = maximum <= 0` sólo con los valores (`:70`). Resumen accesible con «por mes» fijo
  (`:113-114`) y, vacío, «Aún no hay salidas en estos meses.» (`:111`). `_chart.html`:
  `data-chart`, `data-tip` por punto, `aria-label` «… Usa las flechas para ver cada mes.»
  (`:2`) y una tabla `sr-only` con cabecera «Mes» que recorre `monthly.buckets` (`:17`). La
  interacción la pone `garage.js` (`[data-chart]`, `:109`).
- Estadísticas suma «Km» o «Desnivel» (`?chart=elevation`, `CHARTS`, `statistics_views.py:23`).
  Su mensaje de vacío también está en meses (`statistics.html:28`). Los chips de período
  (`statistics.html:5`) conservan `chart`; los de «Km · Desnivel» (`:27`), `period`.

### 1.3 Ficha de bici

`bike_dashboard` (`views.py:246-302`): «Registrado en Garage» con km, h, salidas y ↑ desnivel
en una sola consulta `aggregate` (`:275-278`) y la nota de mínimos (`bike_detail.html:17-26`),
y «Km por mes» de los últimos 12 meses (`bike_detail.html:37-42`). Además carga una vez la
lista de las salidas de la bici con `.only(...)` para el uso entre intervenciones
(garage-036). Tope: `<= 34` consultas (`tests_mobile_bike.py:40`).

### 1.4 Ficha de pieza

`item_dashboard` (`views.py:151-191`) usa `statistics(item=…, started_to=now)` (`:162`) para
km, h, salidas y ↑ (`item_detail.html:40-51`), lecturas previas, montajes, intervenciones y
coste por km, y `monthly_usage` para «Km por mes» (`:164`). Sin el uso calculado dice «Uso
pendiente de calcular». Tope: `<= 47` y constante al crecer (`tests_mobile_item.py:196`,
`:211-219`). Los anillos de la ficha son el progreso del **mantenimiento**, no estadística de
uso.

### 1.5 Cómo se guarda una salida

- Tuplas (`ride_values.py:11-23`): `CORE_METRICS` (distancia y tres tiempos; sólo ellas
  deciden «pendiente»); `USAGE_METRICS` = CORE + desnivel (lo que pasa a `ItemUsage` y al
  mantenimiento); `POWER_METRICS` (las cuatro de potencia y energía); `RIDE_METRICS` = USAGE
  + POWER; `SOURCE_FIELDS` = inicio, nombre, deporte y `RIDE_METRICS`; `RIDE_FIELDS` =
  SOURCE + bici y notas.
- `RideValues` (`models.py:573-628`): base abstracta de `Ride` y `ActivitySource`. Las nueve
  medidas son `Decimal(20,3)` nulas, con un CHECK `[0, MAX_USAGE_VALUE]` por campo (lista
  explícita, `:589-595`). `clean()` pasa cada `RIDE_METRICS` por `exact_usage_value`, que
  **rechaza negativos** y más de tres decimales (`validators.py:33-50`).
- Precedencia (`rides.py:98-154`, `_recalculate`): campo a campo por `RIDE_FIELDS` (`:111`),
  manual > FIT > Strava > desconocido, y dentro de una clase la fuente más reciente; el nulo
  de una fuente deja pasar a la siguiente (`:119-128`). `field_provenance[campo] = {kind,
  source_id, updated_at}`. Un campo nuevo de `RIDE_FIELDS` obtiene precedencia y procedencia
  sin más código.
- `ItemUsage` sólo copia `USAGE_METRICS` y la procedencia entera de la salida
  (`usage.py:77-81`): la potencia **no** se materializa. Ninguna regla de mantenimiento usa la
  potencia (`THRESHOLD_FIELDS`, `models.py:324-325`).

### 1.6 Strava

- `parse_activity` (`strava_sources.py:104-127`) trata igual el listado y el detalle.
  `OBSERVED` (`:64-66`): distancia, movimiento, transcurrido, desnivel, `average_watts`,
  `max_watts`, `weighted_average_watts` y `kilojoules`. `_metric` (`:82-89`): cualquier cosa
  que no sea un `Decimal` o un entero exacto, no negativo y con ≤ 3 decimales es desconocida.
  Después pasa por `plausible` (`ride_values.py:44-49`; sólo topes superiores,
  `PLAUSIBLE_MAX`, `:27-28`). **La potencia y los kJ sólo se guardan si `device_watts is
  True`** (`:123-126`). Devuelve todas las claves de `SOURCE_FIELDS` (`:127`): una clave que
  no viene en el JSON se guarda como nula.
- Volver a observar una actividad (`StravaBatch.store` → `_update`, `:388-426`): si todo
  coincide, «unchanged» sin escribir; si no, **se sobrescriben todas las observaciones**
  (también a nulo), se recalcula la salida y se reconstruye su uso. Las correcciones a mano
  se respetan porque `_recalculate` las aplica antes. Una fuente retirada a mano no se toca;
  una que dejó de ser ciclismo se borra. Precedente probado de un campo nuevo que se rellena:
  `test_observing_a_phase_two_source_again_fills_elevation_and_power`
  (`tests_elevation_power.py:202-222`).
- «Sincronizar ahora» y `sync-all`: listado de los últimos 7 días. «Importar histórico»:
  listado desde una fecha, por pasos de hasta 4 páginas de 50 (`strava_sync.py:79`,
  `:598-656`). Repetirlo a ≤ 7 días de otro completo pide marcar «Importar de nuevo
  igualmente» (`strava_views.py:50-51`, `:177-180`). El aviso del webhook se confirma con el
  **detalle** (`strava_sync.py:816-849`).
- Cuota (https://developers.strava.com/docs/rate-limits/): por aplicación, 100 lecturas cada
  15 min y 1.000 al día. Garage y el legado comparten aplicación (`strava_client.py:3-5`).

### 1.7 FIT y manual

- FIT (`garage/importers/fit.py`): sólo campos nativos de la sesión; desde la fase 3, también
  potencia, desnivel y trabajo (`:35`). `PARSER_VERSION = 'fitdecode-0.11.0-m2'` (`:30`). El
  docstring dice que la salud se descarta (`:1-9`). Los FIT no se guardan.
- Manual (`history_forms.py:19-26`): `FORM_FIELDS` son los `RIDE_FIELDS` con etiqueta en
  `FIELD_LABELS`, y cada `RIDE_METRICS` recibe un `ExactUsageDecimalField` (`:99`), un
  `forms.DecimalField` de Django (`forms.py:206-209`) sin coma decimal: «-3,5» no valida.
  El campo de la app que sí lee la coma es `DecimalInput` (`maintenance_forms.py:188-211`),
  con `inputmode="decimal"`, cuyo teclado del móvil no tiene signo menos. Las unidades van en
  bruto («Distancia (metros)», «Movimiento (segundos)»). `ride_fields` lo comparten «Nueva
  salida manual» y «Corregir salida». Al crear, `ManualRideForm.save` manda **todos** los
  `FORM_FIELDS`, también los vacíos (`history_forms.py:133`), y `create_manual_ride` los
  guarda como correcciones: un vacío es un «desconocido explícito» que tapa cualquier
  fuente posterior (`rides.py:157-163`, `:166-167`), también la de Strava si `LinkIndex`
  la une después a esa salida. «Corregir salida» sólo manda los campos en modo «Corregir»
  (`history_forms.py:170-180`). `encode_manual` sólo acepta claves de `RIDE_FIELDS` y pasa
  las métricas por `exact_usage_value` (`ride_values.py:52-73`).

### 1.8 Potencia: la decisión de garage-037

`.claude/specs/2026-10-18-garage-strava-fase3-spec.md:41`: la potencia estimada de Strava «no
es una medida»; se guarda como desconocida, sin columna extra. Las estadísticas de potencia
quedaron «para más adelante» (`:46`). Lo fijan `test_strava_power_only_from_a_power_meter`
(`tests_elevation_power.py:182-189`) y el final de `:202-222`. Leen las columnas de potencia
`power_figures` («Ø», «máx», «NP», kJ; `presentation.py:406-419`, `_ride_measures.html:7-9`),
la exportación, el formulario manual y la precedencia.

### 1.9 Reglas escritas que esta tarea toca

- «Nada de GPS, mapa ni salud»: Strava (`docs/garage-data-sources.md`, filas «Actividades
  Strava» y «GPS, salud y seriales de sensores»;
  `.claude/specs/2026-10-18-garage-strava-oauth-sync-spec.md:160`), contrato
  (`docs/garage-context.md:206`) y exportación (`docs/garage-export.md:98`). Guardar las
  pulsaciones (decidido por el usuario el 3 nov) la cambia.
  `test_observation_is_minimal_exact_and_honest` (`tests_strava_sources.py:69-77`) fija hoy
  que `average_heartrate` **no** se guarda.
- Exportación: `ADDED_METRICS = RIDE_METRICS − CORE_METRICS` (`export.py:29`) y las columnas
  de `sources` son `SOURCE_FIELDS` (`:219`), pese al comentario «Adding a model field cannot
  silently expand the portable format» (`:32`). En JSON, `_ride` escribe cada campo de
  `RIDE_FIELDS` cuya procedencia se conoce (`:94-115`): un campo nuevo de `RIDE_FIELDS` sale
  solo en el JSON y, en `rides.csv`, iría **en medio** de las columnas si no se pone al final
  a propósito.
- `MEASUREMENT_FIELDS` (`strava_sources.py:60`) usa `RIDE_METRICS`: una corrección a mano de
  esas medidas conserva la salida tras «Quitar lo sincronizado».

### 1.10 Pruebas que fijan lo actual (guardas)

- `tests_statistics.py` (`statistics()` con 17 destinos en `<= 14` consultas, `:240`; sin
  escrituras), `tests_mobile_stats.py` (consultas constantes al crecer, `:124-132`,
  `:281-297`), `tests_elevation_screens.py` (gráfico de desnivel), `tests_mobile_bike.py`
  (`<= 34`), `tests_mobile_item.py` (`<= 47`; gráfico) y `tests_usage_query_budget.py`.
- `tests_elevation_power.py`, `tests_strava_sources.py`, `tests_strava_client.py`
  (`FakeStrava`), `tests_export.py` y `tests_elevation_migration.py` (patrón de prueba de
  migración, con `MigrationExecutor`, ida y vuelta).
- `tests_mobile_shell.py:54-55`: el único `<script>` es `garage.js`, diferido.

### 1.11 Producción y datos reales

- `garage.0001`–`0008` están en Neon; `0009`–`0012`, sólo en local. La siguiente libre es la
  `0013` (garage-053 no añadió ninguna).
- **En Neon no puede haber ninguna fuente de Strava** (comprobado en el repositorio). En Neon
  sólo están `0001`–`0008`. La `0004` crea `garage_activitysource_kind_fit`, un CHECK que
  obliga a `source_kind = 'fit'` (`0004_importrun_ride_activitysource_and_more.py:153`), y
  es la `0010` la que lo quita y crea `StravaAccount`, `StravaEvent` y `StravaGear`
  (`0010_strava_source.py:19-79`). Con el esquema de Neon, estén o no vacías las tablas,
  allí no hay nada de Strava que volver a descargar; lo que hubiera de FIT o manual no
  ganaría nada (D16).
- Dato secundario: «en Neon las tablas de Garage están vacías» (CLAUDE.md;
  `docs/garage-handoff.md`, aviso de las migraciones y notas de despliegue) es **inferido,
  nunca consultado**. Lo apoya que la rama `main`, la que despliega Render, no contiene la
  app `garage` (`git ls-tree main`).
- Los datos reales del usuario sólo están en un portátil congelado (una base local con sus
  salidas de Strava, anteriores a la `0013`). En esta máquina, las bases de demo sólo tienen
  el usuario ficticio `demo` (unas 80 salidas manuales inventadas, `tools/garage_demo_seed.py`),
  sin fuentes de Strava. El ayudante de Strava real (`tools/handoff/garage_local_strava.py`)
  espera rutas de macOS y una base de nombre fijo (`:15-33`): aquí no funciona tal cual. Saca
  el repositorio de su propia ruta (`:19`), así que desde un worktree ejecuta el código de
  ese worktree; su `run` deja pasar cualquier orden de `manage.py` salvo `test`, `shell`,
  `dbshell`, `diffsettings` y `runserver` (`DENIED`, `:41`), y no arranca sin las tres
  claves de Strava (`:176-177`), que lee de la shell o del `.env` **de ese árbol**, salvo que
  `GARAGE_LOCAL_ENV_FILE` nombre otro (`:22`; §10.1.4). El
  ayudante de la demo (`tools/handoff/garage_demo_pg.py`), en cambio, fija el repositorio al
  checkout principal (`:10`) y ejecuta con ese directorio (`:22-23`): migraría con el código
  de la rama abierta allí. Los dos leen el estado del clúster de `/private/tmp`
  (`garage_demo_pg.py:13`, `garage_local_strava.py:21`), que macOS vacía al reiniciar (ya
  pasó el 29 oct y el 1 nov). La rama `garage-051-estadisticas` sólo existe en esta máquina:
  no tiene remoto.

### 1.12 Cómo se comprobó

Código leído en `f4dbd01`, con las líneas citadas. Dos informes previos de investigación
(fuera del repositorio): ProBikeGarage y Grafana, y Strava y el código de importación. Lo que
aquí se usa de ellos se comprobó contra el código. En la ronda 1 de la crítica se ejecutó una
sola prueba desechable, fuera del repositorio, para contar las consultas de `monthly_usage`
(§1.2), y se comprobaron fechas y duraciones de semana con Python. En la ronda 2, sólo
lectura: el código citado en §12 y `showmigrations garage` sobre la base ficticia de esta
copia (está en la `0012`). No se tocó Neon, Strava ni ProBikeGarage, ni se escribió en
ninguna base.

---

## 2. ProBikeGarage, Grafana y Strava

### 2.1 ProBikeGarage

Fuente: su aplicación web pública, leída como texto, sin sesión y sin ejecutarla (21–22 nov).
Aquí sólo hay comportamiento y textos de interfaz; nada de su código.

**OBSERVADO**
- Estadísticas **sólo por bici, por componente y por actividad**: ninguna global, sin
  períodos, sin semanas ni meses, sin gráficos.
- Cabecera de bici y de componente: «Distancia», «Tiempo en mov.» y «Des. positivo», con una
  flecha a «Estadísticas».
- «Estadísticas» de bici y de componente: «Distancia», «Tiempo en mov.» y «Des. positivo»;
  «Energía» (kJ) y «Actividades»; «Vel. media», «Velocidad máxima» y «Potencia media».
  Después, una tabla «Actividades» con «Promedio» y «Máximo» de distancia, tiempo, desnivel,
  energía, potencia y potencia normalizada, y sólo el promedio de cadencia y temperatura.
- De pago (difuminado): la energía, la velocidad máxima, la potencia media y toda la tabla.
  Libres: los totales, el número de actividades y la velocidad media.
- Un nulo se pinta «-»: no se oculta la fila.
- En una actividad, la velocidad media se calcula como distancia / tiempo en movimiento, y
  vale **0** cuando el tiempo es 0.
- No marca lo estimado: ni «≈», ni «estimado», ni nada parecido a `device_watts`.
- No tiene pulsaciones, calorías, objetivo ni tendencia.
- Traducciones literales: «Fuerza» por potencia, «Norma. poder», «ºC» con el ordinal.

**INFERIDO**
- Enseña la potencia media y la energía que Strava estima como si fueran medidas; la máxima y
  la normalizada salen «-» sin potenciómetro (encaja con la nota de garage-051 sobre la
  captura del usuario y con la API de Strava).
- El «Promedio» de distancia, tiempo y desnivel es el total entre el número de actividades, y
  el «Máximo», el de la mayor.
- El uso de un componente cuenta sus actividades mientras estuvo montado.

**NO SE SABE**
- Si la velocidad media del conjunto es una razón de sumas o una media de medias; si las
  medias de potencia, cadencia y temperatura cuentan como cero las actividades sin dato o las
  dejan fuera; si se ponderan por tiempo; si el uso inicial manual entra en medias y máximos.

### 2.2 Grafana del legado (`grafana/generate_dashboards.py`)

**OBSERVADO** (en el generador; los JSON del repositorio coinciden con lo que genera):
- Tres tableros con los mismos paneles: semanal, mensual y uno de cubo variable. Leen la tabla
  de actividades del legado, sólo con `activity_type = 'Ride'` (`RIDE_FILTER`, `:27`), y
  `activity_type` es el `type` heredado de Strava (`strava_integration/services.py:108`,
  `models.py:34`). Así quedan fuera `VirtualRide` (Zwift y parecidas) y `EBikeRide`, pero una
  salida de rodillo que Strava guarda como «Ride» (con `trainer: true`) **entra**. El
  generador no dice por qué filtra así.
- Semana = `date_trunc('week', start_date_local)`: lunes 00:00 de la hora del lugar de la
  salida. Un período sin salidas **no aparece**; el período en curso entra como uno más, sin
  marcar.
- Paneles que entran en esta tarea: km y número de salidas, con objetivo y tendencia;
  desnivel; horas; velocidad máxima (`MAX`); pulsaciones máximas (`MAX`); medias por salida
  de km, horas y desnivel (`AVG`); velocidad media `AVG(average_speed)` (**media de las
  medias, sin ponderar**); pulsaciones medias (`AVG`, sin ponderar, sin las nulas); «Elevation
  gain per hour» y «Elevation per km» como **media de los cocientes de cada salida**.
- Objetivo: dos constantes del generador, 65 km por semana y 260 km por mes, que su
  comentario llama «the user's minimum per bucket» y, la mensual, «their chosen monthly
  target» (`:128-135`), pintadas como una línea horizontal de puntos. No cuenta las semanas
  cumplidas.
- Tendencia: regresión lineal por mínimos cuadrados sobre los km de cada cubo, con el
  **número de orden de los cubos con salidas** como eje x, en todo el rango del tablero.
- No tiene cadencia, temperatura, potencia, energía ni máximos por salida.

**INFERIDO** (de la fórmula): una racha de semanas sin salir no baja la tendencia, porque esas
semanas no existen para ella; el período en curso, a medias, la tira hacia abajo; con un solo
cubo no hay recta; con pocos puntos, una semana rara la mueve mucho. Que 260 sea 4 × 65 es una
coincidencia de cifras; el comentario dice que el mensual se eligió aparte.

**NO SE SABE**: la zona de la sesión con la que Grafana consulta Neon (no se mira Neon). Decide
si la semana se corta exactamente a medianoche local. Tampoco por qué filtraba `type = 'Ride'`,
ni qué `type` heredado pone Strava a `GravelRide`, `MountainBikeRide` y `EMountainBikeRide`
(por conocimiento general, «Ride», «Ride» y «EBikeRide»; sin verificar aquí).

### 2.3 Strava: qué trae cada llamada

Fuentes públicas: la referencia y el swagger de la API
(https://developers.strava.com/docs/reference/) y dos hilos del foro de desarrolladores.
Ninguna llamada con credenciales.
- El **listado** (`GET /athlete/activities`) documenta `max_speed` (m/s), `average_watts`,
  `kilojoules` y `device_watts` («false if estimated»). `max_watts` y
  `weighted_average_watts`, «sólo con potenciómetro». `weighted_average_watts` es la
  ponderación propia de Strava, no la NP de Garmin (`strava_sources.py:62-63`).
- `average_heartrate`, `max_heartrate`, `has_heartrate`, `average_cadence` y `average_temp`
  **no están documentados en ningún modelo**. Los ejemplos oficiales sí los traen: el del
  listado, cadencia, `has_heartrate: true` y pulsaciones, **sin temperatura**; el del
  detalle, cadencia y temperatura, y `has_heartrate: false` sin pulsaciones. `has_heartrate`
  sale, pues, en los dos.
- Las calorías sólo vienen en el detalle (fuera de alcance: después de prod).
- `trainer` (booleano, «rodillo») viene documentado en el listado y en el detalle. Garage no lo
  lee (`OBSERVED`, §1.6) ni lo guarda; FIT da siempre `cycling` (`importers/fit.py:180`), y
  `indoor_cycling` sólo sale si se escribe a mano. Hoy Garage sólo sabe que una salida es de
  rodillo si su modalidad es `virtual_ride` o `indoor_cycling`.
- **NO SE SABE** si el listado trae pulsaciones, cadencia y temperatura en las actividades del
  usuario, qué devuelve sin sensor (clave ausente o nula), ni qué trae en salidas manuales, de
  rodillo o de e-bike. Lo dirá su primera descarga real (§10).

---

## 3. Lo mismo y mejor

| Aspecto | ProBikeGarage | Grafana | Garage con garage-051 |
|---|---|---|---|
| Dónde | Bici, componente, actividad | Global, por semana o mes | Por período (Estadísticas), bici y pieza; cada salida enseña sus medidas |
| Velocidad media | No se sabe (en una actividad, d/t, y 0 si t = 0) | Media de medias, sin `VirtualRide` ni `EBikeRide` | Σ distancia / Σ tiempo, sólo con salidas que tienen los dos (sin las virtuales ni las de e-bike, por su modalidad, P3); nunca «0» por falta de dato |
| % de subida y m/h | No | Media de cocientes | Razón de sumas |
| Medias y máximos por salida | De pago | Medias, sin máximos | Media y máxima, también de la potencia normalizada; la máxima enlaza a su salida |
| Pulso, cadencia, temperatura | Cadencia y temperatura | Pulso | Los tres, medias ponderadas por tiempo, y en cuántas salidas hay dato |
| Potencia y energía estimadas | Como medidas | No | Aparte, con «≈», nunca en mantenimiento; energía total del período y por salida |
| Sin dato | «-» | Hueco | No se pinta; si falta en parte, se dice en cuántas salidas |
| Semanas | No | Lunes, sin semanas vacías, la actual sin marcar | Lunes a domingo en tu zona; semanas vacías a 0; la actual marcada |
| Objetivo | No | Constantes en el código, 65 km por semana y 260 por mes, para todo el histórico | Semanal: ajuste tuyo, con historial (P2; el primero vale también hacia atrás), y cuántas semanas lo cumpliste. Mensual: no, de momento ([052], §9) |
| Tendencia | No | Recta sobre los cubos con salidas, con el período en curso | Recta en el tiempo real, sin el período en curso, sin los incompletos ni los que empiezan antes de tu primera salida |
| Precio | Lo bueno, de pago | — | Incluido |

---

## 4. Decisiones (D1–D34)

### Qué se calcula

- **D1 · Qué salidas cuentan: las mismas que los totales de hoy, salvo en «Ritmo».**
  Período: todas tus salidas con inicio conocido en `[desde, hasta)`, de cualquier modalidad
  (como los totales, §1.1) y con o sin bici. Bici: las suyas. Pieza: sus filas `ItemUsage`
  (montajes y perfiles, sin las excluidas a mano); en una pieza que pasó por dos bicis
  cuentan sólo las salidas mientras estuvo en cada una. Duplicados: cuentan como en los
  totales (se arreglan con «Unir con…»). **«Ritmo»** (las cuatro cifras: velocidad media,
  velocidad máxima, % de subida y subida por hora) **deja fuera las salidas por su
  modalidad**: `virtual_ride` (las que Strava marca como virtuales, de Zwift y parecidas),
  `indoor_cycling` (sólo existe si se escribe a mano; las dos se ven como «rodillo»),
  `e_bike_ride` y `e_mountain_bike_ride` (`garage/sports.py:11-16`); una modalidad vacía o
  desconocida cuenta. **Garage no sabe nada más del rodillo** (§2.3): una salida de rodillo
  que Strava guarda como salida normal (con `trainer: true`) o que llega por FIT es
  `cycling` y **sí cuenta** en «Ritmo». Cuántas hay así entre las del usuario: **NO SE SABE**.
  Si alguna salida del conjunto queda fuera, la nota de «Ritmo» lo dice («6 salidas de rodillo
  o e-bike (por su modalidad) no cuentan aquí.»). La misma regla en las fichas: una bici con
  sólo salidas de esas modalidades no tiene «Ritmo», y la nota lo explica. Medias y máximas
  por salida, sensores, potencia, energía y el objetivo semanal cuentan todas. **Requiere al
  usuario (P3)**, sólo en lo del rodillo y la e-bike.
  - *Por qué:* los km virtuales de una app de rodillo y la asistencia de la e-bike suben la
    velocidad y la subida por hora sin decir nada de cómo pedaleas. Grafana también dejaba
    fuera `VirtualRide` y `EBikeRide` (`activity_type = 'Ride'`,
    `grafana/generate_dashboards.py:27`), y también dejaba dentro el rodillo guardado como
    «Ride»; no dice por qué filtraba así (§2.2). El objetivo, en cambio, mide volumen y
    cuadra con los km de arriba si las cuenta todas. Que el ritmo use otro conjunto que las
    tarjetas no es nuevo: D2 ya deja fuera las salidas sin distancia o sin tiempo.
  - *Alternativa (P3):* rodillo y e-bike también en «Ritmo». Más simple, pero la velocidad
    media y la subida por hora salen más altas con las virtuales y las de e-bike.
  - *Alternativa (P3):* sin rodillo ni e-bike en todo lo nuevo, como Grafana (también en el
    objetivo, las medias por salida y los sensores): el objetivo no cuadraría con los km de
    arriba.
  - *Alternativa (P3):* dejar fuera de verdad todo el rodillo: guardar también la marca
    `trainer` de Strava, una columna más en la `0013` (P1 cambia) y en las tuplas de D13, que
    sólo rellena Strava. Las salidas de rodillo por FIT o a mano seguirían sin marca. No se
    recomienda sin saber si el usuario tiene salidas así: Grafana, que usaba, las contaba.
  - *Descartada:* el argumento anterior de esta spec, «los km entre las horas de las tarjetas
    dan la velocidad media que se ve»: es falso en el caso del rodillo sin sensor. Con 2 h y
    60 km fuera y 1 h de rodillo con 0 km, las tarjetas dicen 60 km y 3 h (20 km/h) y la
    velocidad media de D2, 30 km/h.
- **D2 · Velocidad media = Σ distancia / Σ tiempo en movimiento**, sobre las salidas de
  «Ritmo» (D1) con distancia > 0 **y** tiempo en movimiento > 0: la misma regla con la que
  `ride_speed` (`presentation.py:399-403`) da hoy la velocidad de una salida, así que una
  salida sola **que entra en «Ritmo»** da la misma cifra en su ficha y en el resumen. Una de
  las modalidades que D1 deja fuera enseña su velocidad en su ficha y no la tiene en el
  resumen (la nota de D1 lo explica). Una salida de 0 km no tiene velocidad y no cuenta.
  **[052]**
  - *Descartada:* media de las medias (Grafana): una salida de 10 minutos pesaría lo mismo que
    una de 5 horas.
  - *Descartada:* contar las de 0 km: bajarían la media con salidas que no tienen velocidad.
- **D3 · % de subida = 100 × Σ desnivel / Σ distancia**, sobre las salidas de «Ritmo» (D1)
  con desnivel conocido y distancia > 0, y al lado los mismos metros por km. Un desnivel 0
  conocido cuenta (llano); uno nulo, no. **[052]**
  - *Descartada:* media de los cocientes (Grafana), por lo mismo que D2.
- **D4 · Subida por hora = Σ desnivel / Σ horas en movimiento**, sobre las salidas de «Ritmo»
  (D1) con desnivel conocido y tiempo > 0. **[052]**
- **D5 · Media y máxima por salida de distancia, tiempo en movimiento y desnivel** (y, desde
  B12, de la energía y la potencia normalizada: D10, D33, D7). Media = suma / número de
  salidas con el dato (un 0 conocido cuenta; un nulo, no). Máxima = el mayor valor, que
  enlaza a la revisión de esa salida. Empate: la de inicio más antiguo y, si coinciden, la de
  menor `id`. **[052]**
  - *Descartada:* dividir entre todas las salidas, contando el nulo como 0: contradice «sin
    dato no es cero».
  - *Alternativa:* sin enlace, como ProBikeGarage: se pierde «¿cuál fue?».
- **D6 · Sin dato no es cero.** Una cifra que ninguna salida del conjunto tiene **no se
  pinta**: ni «0» ni «—». Si sólo la tienen algunas, se pinta y una nota dice en cuántas
  («Pulso en 40 de 80 salidas.»). Un grupo entero sin datos (por ejemplo, «Sensores y
  potencia») no sale. Las tarjetas de hoy (km, horas, salidas, desnivel) no cambian. **[052]**
  - *Alternativa:* «—», como ProBikeGarage: ocupa sitio a 320 px y se lee como «no lo tengo»
    cuando quizá es «no lo mides».
- **D7 · Pulso, cadencia, temperatura y potencia media: media ponderada por el tiempo en
  movimiento**, Σ(valor × tiempo) / Σ tiempo, sobre las salidas con el dato y tiempo > 0. Las
  máximas (velocidad, pulso, potencia) son la mayor de las salidas. Una salida sin sensor no
  cuenta. **La potencia normalizada no se junta en una cifra del período**: va en la tabla
  «Por salida», con la media de las salidas que la tienen y la máxima, como hace
  ProBikeGarage (§2.1). **[052]**
  - *Descartada:* media simple (Grafana) en pulso, cadencia, temperatura y potencia media:
    una salida de 20 minutos pesaría como una de 5 horas.
  - *Descartada:* una «potencia normalizada del período» como Σ(np × t) / Σt: la normalizada
    es una media de cuarta potencia, y la media aritmética de las de varias salidas no es la
    del conjunto (la subestima en cuanto difieren). Además, lo que se guarda es el
    `weighted_average_watts` de Strava, que no es la NP de Garmin (`strava_sources.py:62-63`).
  - *Alternativa:* una cifra del período como (Σ np⁴ × t / Σt)^¼, con una etiqueta que lo
    diga. Seguiría mezclando la ponderación de Strava con la de los FIT; queda para el
    repaso si el usuario la pide.
- **D8 · Topes de plausibilidad de lo nuevo**, como `PLAUSIBLE_MAX`: fuera de rango es
  desconocido, nunca un error, y sólo al leer de Strava (las correcciones a mano sólo pasan el
  formato, como hoy). Velocidad máxima en (0, 150 km/h], es decir (0, 41,667] m/s; pulso medio
  y máximo en (0, 250] ppm; cadencia en (0, 200] rpm; temperatura en [−50, 60] °C (el 0 vale);
  potencia estimada en (0, 2.500] W; energía estimada en (0, 50.000] kJ. El 0 es desconocido
  salvo en la temperatura: una velocidad máxima 0 con distancia es una salida manual, y un
  pulso 0, que no hay pulsómetro. **[052]**
  - *Descartada:* sin topes: un pico de GPS de 300 km/h sería la máxima del año.
  - *No se hace:* cruzar campos (máxima menor que la media → desconocida). Queda anotado.

### Lo estimado

- **D9 · Potencia y energía estimadas en columnas aparte**, `estimated_average_power_w` y
  `estimated_energy_kj`. Sólo las rellena Strava, cuando `device_watts` no es verdadero; con
  potenciómetro, los valores van como hoy a las columnas medidas y las estimadas quedan nulas.
  Las columnas medidas, sus pruebas (`tests_elevation_power.py:182-189`, `:218-222`), su
  pantalla y su exportación no cambian. **Requiere al usuario (P1).**
  - *Alternativa (P1):* las mismas columnas con una marca «estimada». Cada lector de hoy
    (ficha de la salida, exportación, formulario, precedencia) la presentaría como medida si
    se olvida la marca, y una salida con FIT sin potencia tomaría la estimada de Strava por
    precedencia.
  - *Descartada:* calcular una estimación propia (peso, pendiente…): sería inventar datos.
- **D10 · Mezcla de medido y estimado.** Por salida manda lo medido: la potencia de una
  salida es la medida si la hay y, si no, la estimada; lo mismo la energía. La potencia media
  del conjunto lleva «≈» si alguna salida que entra es estimada, y la nota dice cuántas («≈:
  estimada por Strava (sin potenciómetro) en 25 de 30 salidas.»). La energía total (D33) y la
  media por salida, igual. La energía máxima lleva «≈» si la de esa salida es estimada; su
  enlace sigue llevando a esa salida (para saber cuál fue), y como la ficha de la salida no
  enseña lo estimado (D11), la nota de la tabla lo dice: «≈: estimada por Strava; la ficha de
  la salida no la muestra.» Potencia máxima y potencia normalizada, **sólo medidas**, y
  ocultas sin dato (decidido). **[052]**
  - *Alternativa (repaso):* que una máxima estimada no enlace: se pierde «¿cuál fue?».
  - *Alternativa (repaso):* una línea «≈ 1.180 kJ, estimada por Strava» en la ficha de la
    salida; va más allá de D11 y es una línea si el usuario la pide.
  - *Alternativa:* dos cifras, medida y estimada: el doble de sitio para un caso (la mezcla)
    que hoy no se da.
  - *Descartada:* si hay alguna medida, sólo las medidas: con un potenciómetro nuevo, la media
    del año saldría de unas pocas salidas sin decirlo.
- **D11 · Lo estimado nunca va al mantenimiento, ni a la ficha de la salida, ni se corrige a
  mano.** Queda fuera de `USAGE_METRICS`, `ItemUsage`, reglas, aplazamientos,
  `maintenance_due`, `power_figures` y el formulario de corrección; `encode_manual` rechaza
  sus claves. Sólo lo leen las estadísticas y la exportación (marcado). Se deduce de «sólo en
  estadísticas, nunca en reglas de mantenimiento». **[052]**
  - *Alternativa:* enseñarlo también en la salida, con «≈»: iría más allá de lo decidido. Es
    una línea si el usuario lo pide en el repaso.

### Modelo de datos

- **D12 · Forma de la 0013.** a) Siete columnas en `RideValues` (`Ride` y `ActivitySource`):
  `max_speed_mps`, `average_heart_rate_bpm`, `max_heart_rate_bpm`, `average_cadence_rpm`,
  `average_temperature_c` y las dos estimadas de D9. Son `Decimal(20,3)` nulas como las
  demás, con CHECK de formato (no negativas y acotadas; la temperatura en [−100, 100]) y las
  unidades de Strava (m/s y no km/h: por 3,6 haría falta un cuarto decimal). b) Una tabla
  `WeeklyGoal` (D21). Nada en `ItemUsage`, reglas ni aplazamientos. Sólo aditiva (§6.2).
  **Requiere al usuario (P1 y P2).**
  - *Descartada:* una tabla aparte uno a uno (`RideSensors`): perdería la precedencia y la
    procedencia campo a campo que da `RideValues`, y cada lectura añadiría una unión.
  - *Descartada:* guardar km/h, décimas de grado, etc.: rompe el «exacto y sin redondeo» de
    `exact_usage_value`.
  - *Alternativa (P2):* el objetivo como un único valor por usuario.
- **D13 · Dónde entran los campos nuevos.** Al final de `SOURCE_FIELDS` (y, con ello, de
  `RIDE_FIELDS`): precedencia, procedencia, validación de procedencia y la comparación de la
  exportación funcionan sin código nuevo. **No** en `RIDE_METRICS`, `USAGE_METRICS` ni
  `CORE_METRICS`: no deciden «pendiente», no van al uso ni al mantenimiento, no son
  `MEASUREMENT_FIELDS` (una salida cuyo único arreglo a mano es el pulso se borra con «Quitar
  lo sincronizado», como hoy una con sólo el nombre corregido) y la exportación los añade a
  propósito (D29). Tuplas nuevas en `ride_values.py`: `SENSOR_METRICS` (las cuatro no
  negativas: velocidad máxima, pulso medio y máximo, cadencia), `SIGNED_METRICS` (la
  temperatura) y `ESTIMATED_METRICS` (las dos). **[052]**
  - *Descartada:* meterlos en `RIDE_METRICS`: entrarían solos en `MEASUREMENT_FIELDS`, en la
    exportación por en medio y en el `exact_usage_value` que rechaza la temperatura negativa.
  - Llamadores que hay que tocar (`grep` de `RIDE_METRICS`, `SOURCE_FIELDS`, `RIDE_FIELDS`):
    `models.py:597-628` (`clean_fields` y `clean` de `RideValues`), `ride_values.py:52-103`
    (`encode_manual` y `decode_manual`: un `Decimal` de un campo nuevo caería hoy en la rama
    de texto y daría error), `rides.py:196-217` (`_snapshot`), `history_forms.py:14`, `:26`,
    `:99` (un campo con etiqueta y sin campo de formulario daría `KeyError`) y `:133`
    (`ManualRideForm.save`, D15),
    `strava_sources.py:48`, `:60`, `:126-127`, `:574-589`, y `export.py:17`, `:29-31`, `:94`,
    `:111`, `:159`, `:219`. `usage.py` no se toca (sólo `USAGE_METRICS`). Dos de ellos se
    rompen en cuanto los siete entran en `SOURCE_FIELDS`, así que cambian **en el mismo
    bloque** (B8): `parse_activity` (`strava_sources.py:127`) daría `KeyError` en cada
    lectura de Strava, y `RIDE_COLUMNS` (`export.py:30-31`) los pondría en medio de
    `rides.csv`.

### Strava y la nueva descarga

- **D14 · Una clave que Strava no manda no borra lo guardado** (sólo en los siete campos
  nuevos). La observación incluye cada campo nuevo **sólo si su clave viene** en el JSON (con
  valor; nula o inválida, como desconocido). Si no viene, ni se compara ni se sobrescribe. Así
  el listado de «Sincronizar ahora» no borra lo que trajo el detalle de un aviso. Los campos
  de hoy siguen como hoy. Las dos estimadas «vienen» si vienen `average_watts` y
  `kilojoules`, respectivamente. **Excepción, el pulso:** `has_heartrate` viene en el listado
  y en el detalle (§2.3); si viene y es `false`, los dos campos de pulso van en la
  observación como **nulos**, vengan o no sus claves, y borran lo guardado. Así, si el atleta
  quita el pulso de una actividad en Strava, Garage no se queda con el viejo para siempre (un
  riesgo mayor mientras D32 siga sin leer). Con `has_heartrate` ausente o `true`, el pulso
  sigue la regla general. La cadencia y la temperatura no tienen indicador y siguen la regla
  general. **[052]**
  - *Alternativa:* «ausente = nulo» en todo salvo la temperatura (la única que el ejemplo del
    listado no trae): no se sabe si el listado del usuario trae la cadencia (§2.3), y si no
    la trae, aparecería con cada aviso y desaparecería con la siguiente sincronización.
  - *Descartada:* clave ausente = nula, como hoy: lo que sólo trae el detalle (quizá la
    temperatura) aparecería con cada aviso y desaparecería con la siguiente sincronización.
  - *Descartada:* leerlos sólo del detalle: con el histórico no llegaría nada.
- **D15 · Los cinco medidos nuevos se corrigen a mano** (velocidad máxima, pulso medio y
  máximo, cadencia, temperatura) en «Corregir salida», con las unidades de la base, como el
  resto del formulario: «Velocidad máxima (m/s)», «Pulso medio (ppm)», «Pulso máximo (ppm)»,
  «Cadencia media (rpm)» y «Temperatura media (°C)». Sirve para quitar un pico de GPS por
  debajo del tope. La corrección manda sobre Strava y sobrevive a la nueva descarga (D17).
  **[052]**
  - *Campos:* los cuatro no negativos, `ExactUsageDecimalField` como el resto (§1.7). La
    temperatura, un campo propio que lee como `DecimalInput` (coma o punto, hasta tres
    decimales, sin redondeo, de −100 a 100) y acepta también el signo «−» tipográfico; su
    caja de texto **no** lleva `inputmode="decimal"`, cuyo teclado del móvil no tiene signo
    menos: lleva el teclado normal, que en la capa de números sí lo tiene.
  - *«Nueva salida manual»* comparte `ride_fields` y también ofrece los cinco. Al crear,
    los cinco **nuevos** que se dejan vacíos **no** se guardan como corrección (sin clave en
    `manual_overrides`), para que una fuente posterior que `LinkIndex` una a esa salida los
    rellene; los que se escriben, sí. Los campos de hoy siguen como hoy (un vacío es un
    «desconocido explícito», §1.7): cambiarlo es otro comportamiento y queda anotado para el
    repaso.
  - *Alternativa:* los cinco sólo en «Corregir salida»: hace falta una bandera en
    `ride_fields`, y una salida manual con pulsómetro pide dos pasos.
  - *Descartada:* no editables: un pico de 140 km/h quedaría para siempre como la máxima.
  - *Descartada:* la velocidad en km/h en el formulario: no se guarda exacta en m/s con tres
    decimales.
- **D16 · FIT no lee los campos nuevos en esta tarea.** Sus fuentes los dejan desconocidos
  (`_snapshot` pone nulo lo que no trae, `rides.py:196-217`). En una salida con FIT y Strava,
  la precedencia toma el de Strava (el nulo deja pasar). Las salidas sólo de FIT quedan sin
  ellos. **[052]**
  - *Alternativa:* leer los campos nativos de la sesión (velocidad 14/15 o 124/125, pulso
    16/17, cadencia 18, temperatura 57) con `PARSER_VERSION` `-m3`. Es poco código, pero obliga
    a volver a subir cada FIT y no lo pidió el usuario. Queda anotado como siguiente paso.
- **D17 · La nueva descarga es la «Importar histórico» de hoy.** Ninguna orden nueva. Con la
  fecha de la primera salida, o una anterior, relee el listado; cada fuente de Strava cuyo
  listado traiga algo distinto se actualiza (§1.6) y se rellenan los campos nuevos (con D14,
  sólo los que trae el listado). No toca lo corregido a mano (manda), las fuentes retiradas a
  mano, el nombre, la bici ni las notas corregidos, ni las salidas de FIT o manuales.
  Repetirla da «sin cambios». Cuota: ⌈N/50⌉ lecturas para N actividades de cualquier deporte
  desde la fecha; para el orden de 350 salidas en bici (cifra de la tarea), ≥ 7 lecturas en
  ≥ 2 pulsaciones: nada frente a 100 cada 15 min. En producción no hay nueva descarga: con el
  esquema de Neon (`0001`–`0008`) no puede existir ninguna fuente de Strava (§1.11), y la
  `0010`–`0013` llegan en el mismo despliegue, así que la primera «Importar histórico» ya trae
  los campos. Sólo hace falta en una base con salidas de Strava anteriores a la `0013` (la del
  portátil) o si el despliegue copiara una base local (sin decidir, garage-023). **[052]**
  - *Descartada:* una orden «rellenar campos nuevos»: duplicaría «Importar histórico» con más
    código y la misma cuota.
  - *Descartada:* contar las «rellenadas» en la pantalla del trabajo: haría falta otro campo
    en `ImportRun`. La comprobación se hace con la orden de cobertura (D34, §10).
- **D18 · Lo que sólo trae el detalle no se rellena salida a salida en esta tarea.** Si la
  primera descarga real muestra que el listado no trae la temperatura (o el pulso, o la
  cadencia), las salidas pasadas se quedan sin ese dato; las nuevas lo traen con el aviso
  (detalle), que producción ya pide (§1.6) y que D14 conserva. Pedir el detalle de cada salida
  pasada (una lectura por salida, del orden de 350, en varias ventanas de 15 min y un tercio
  del cupo diario) cuesta lo mismo que se aplazó para las calorías: va con ellas, después de
  prod. **[052]**
  - *Alternativa:* hacerlo ya, con pausas: el usuario aplazó las calorías justo por este
    coste.

### Semanas, objetivo y tendencia

- **D19 · La semana va del lunes 00:00 al lunes siguiente 00:00 (ISO), en la zona del que
  mira** (cookie `garage_tz`; por defecto, Madrid), como los meses de hoy. Los límites son
  medianoches locales convertidas a instantes: la semana del cambio de hora dura 167 o 169 h
  y no se descuadra. Una semana sin salidas vale 0; una cuyas salidas no tienen ninguna el
  dato, desconocida; la actual va marcada «en curso». Una salida hecha en otra zona se cuenta
  por la hora de quien mira, como los meses. **[052]**
  - *Descartada:* la hora del lugar de la salida (Grafana): habría que guardar
    `start_date_local` o la zona de Strava, y FIT y manual no la tienen.
  - *Descartada:* UTC: la semana empezaría el lunes a la 1 o las 2 en España.
- **D20 · Vista semanal: chips «Por mes · Por semana» en el gráfico de Estadísticas**
  (`?group=week`). Por semana: las **12 últimas semanas**, acabando en la actual, en «12
  meses», «Este año» y «Todo» (los períodos que acaban hoy). En «Año pasado» sólo hay meses y
  los chips no salen; «Personalizado» no tiene gráfico, como hoy (`statistics_views.py:81-95`
  no calcula serie ni gráfico), y sigue sin él. Las cifras de arriba siguen siendo las del
  período. Etiquetas: el día del lunes («9», «16») y, en la primera semana de cada mes,
  el mes («nov»); el punto dice «16–22 nov 2026: 42 km». «Km · Desnivel» vale para las dos.
  **Todos los chips conservan la vista:** los de período y los de «Km · Desnivel» llevan
  `group=week` si está puesta, y los de «Por mes · Por semana» conservan `period` y `chart`.
  «Si está puesta» es lo pedido en la URL, no lo que se ve (aclarado al cerrar B6, B6-R1-01):
  en «Año pasado» el gráfico va por mes, pero sus chips la llevan y al volver sigue por semana.
  Los textos de vacío van por unidad: «Aún no hay salidas en estas semanas.» y «Aún no hay
  desnivel registrado en estas semanas.» (y los de meses, como hoy). Las fichas de bici y de
  pieza no cambian (siguen por mes), y su tabla accesible tampoco: `_chart.html` lee hoy
  `monthly.buckets` de su contexto (`:17`) y las fichas lo incluyen sin pasarle nada
  (`bike_detail.html:40`, `item_detail.html:56`), así que B6 les pasa la serie mensual a
  propósito (§6.6). **[052]**
  - *Alternativa:* un panel semanal aparte, siempre a la vista: alarga la página en el móvil.
  - *Descartada:* todas las semanas del período (hasta 53 puntos): ilegible a 320 px.
  - *Descartada:* un chip de período «Esta semana»: no es un gráfico semanal; el panel «Esta
    semana» (D22) ya cubre lo de ahora.
- **D21 · Objetivo semanal de km por usuario, con historial.** Tabla `WeeklyGoal`: dueño,
  `valid_from` (el lunes desde el que vale) y los km, o nulo para «sin objetivo»; uno por
  dueño y lunes. Cambiarlo escribe la fila del lunes de la semana en curso, en la zona del que
  mira y leída después del cerrojo; las semanas anteriores conservan el suyo. A la semana W le
  toca la fila con el mayor `valid_from` ≤ el lunes de W, comparando fechas, así que un cambio
  de zona no lo mueve de semana. **El primer objetivo vale también hacia atrás:** a una
  semana anterior a la primera fila le toca la primera fila. Así, el día que lo defines por
  primera vez, «Cumplido en N de M» y la línea del gráfico ya cubren las semanas anteriores,
  como el objetivo del legado, que valía para todo el histórico
  (`grafana/generate_dashboards.py:128-134`), y también las salidas que se importen después
  de fechas anteriores. **La primera fila siempre tiene km:** «Quitar objetivo» sin objetivo
  no escribe nada, y quitarlo cuando no hay ninguna fila anterior a esta semana (por ejemplo,
  la misma semana en que pusiste el primero) **borra** la fila de esta semana en vez de
  ponerla a nulo, así que se vuelve a «sin filas» y el siguiente primer objetivo vuelve a
  cubrir las semanas anteriores. Guardar o quitar en un lunes borra además las filas de lunes
  posteriores, que sólo existen si cambiaste de zona cerca de la medianoche del lunes: lo
  último que guardas manda desde esta semana. Se edita en una página propia, «Objetivo
  semanal» (`statistics/weekly-goal/`), con «Km por semana» (de 1 a 2.000, un decimal como
  mucho; `DecimalInput`, como el resto de cifras decimales de la app, §6.5) y «Quitar
  objetivo». Cuenta todas las salidas de la semana (D1). Sólo km (decidido); sin objetivo
  mensual en esta tarea. **Requiere al usuario (P2)** lo del historial y lo de hacia atrás.
  - *Alternativa (P2):* un único valor por usuario, como Grafana. Más simple, pero, al
    cambiarlo, el pasado se mide con el nuevo.
  - *Alternativa (P2):* el primer objetivo, sólo desde la semana en curso. Durante unos tres
    meses «Cumplido en N de M» tendría M < 11 (M = 0 la primera semana) y la línea empezaría
    en la semana en curso.
  - *Alternativa:* un campo «Desde» (esta semana o desde el principio) en la página: una
    pregunta más cada vez, para un caso que la regla de arriba ya resuelve.
  - *Descartada:* una cookie, como el tema: no seguiría al usuario de un aparato a otro ni
    se exportaría.
  - *Descartada:* un objetivo mensual derivado del semanal (× 4 o × 52/12): no se decidió,
    cuatro semanas no son un mes, y el de Grafana no era derivado: 260 km por mes era otra
    cifra elegida aparte (§2.2).
  - *Fuera de esta tarea, para el repaso:* un objetivo mensual propio. Grafana tenía uno
    (260 km por mes) y con garage-051 el gráfico mensual de Garage sigue sin línea de
    objetivo. El alcance decidido es el semanal; se anota en §9 y queda **[052]**.
- **D22 · Cómo se ve el objetivo.** Panel «Esta semana» arriba de Estadísticas, antes de los
  chips (no depende del período), con un anillo como los de las fichas: «42» y «de 65 km», el
  porcentaje, y «Quedan 23 km; la semana acaba el domingo 22.» u «Objetivo cumplido.».
  Sale en los cuatro chips de período y en «Personalizado» sin filtro; con filtro de bici,
  categoría u objeto, como hoy, sólo el informe detallado (D26); sin informe (formulario no
  válido, o el primer instante del año), no sale. Debajo, el recuento de las semanas
  anteriores (D23) y «Cambiar objetivo». **Redondeo, para que la pantalla nunca diga
  «cumplido» sin estarlo:** los km hechos, hacia abajo; «Quedan», hacia arriba
  (`quantity(…, up=True)`, `presentation.py:61-73`: un decimal por debajo de 100 km, así
  que con 64,96 de 65 dice «Quedan 0,1 km»); el porcentaje, hacia abajo, como los anillos de
  hoy (`_floor_percent`, `presentation.py:76-77`: 99,6 % se lee «99 %»). «Objetivo cumplido.»
  sólo cuando D23 da cumplida. El anillo usa el color de la marca, nunca los de aviso, porque
  no es un vencimiento; al 100 % queda lleno y, más allá, se intensifica con **los mismos
  umbrales que el mantenimiento**: a partir del 150 % y del 200 % del porcentaje mostrado
  (`over_class`, `presentation.py:234-240`; `garage.css:51-52`, `.st-due.over-150` y
  `.over-200`; la regla viene de las notas de garage-050 en Beads, no de la spec de Anillos,
  que no tiene ningún D21), con dos tonos más intensos de la marca en los dos temas. **Con
  salidas sin distancia en la semana en curso** (`missing` > 0), lo hecho es un mínimo y se
  dice como en las tarjetas de hoy (`statistics.html:21`): «≥ 42», «≥ 64 %», «Quedan como
  mucho 23 km; la semana acaba el domingo 22.» y la nota «1 sin distancia: los km son un
  mínimo.»; «Objetivo cumplido.» sólo si la suma conocida ya llega (la nota sigue). Sin
  objetivo: «42 km esta semana · 3 salidas» (con «≥» y la nota si falta alguna distancia),
  «Sin objetivo semanal.» y «Definir objetivo semanal». «Cambiar objetivo» y «Definir
  objetivo semanal» son enlaces sueltos de 44 px de alto, como los de garage-047
  (`.link.solo`, `garage.css:539`). En el gráfico por semana de km, el objetivo es una línea
  en escalón (cada semana el suyo; una semana «sin objetivo» no lleva línea), y el punto dice
  «… · objetivo 65 km». Sólo en Estadísticas: ni en Inicio ni en las fichas, porque es de
  todas las bicis. **[052]**
  - *Alternativa:* intensificar ya al pasar del 100 %: el texto «Objetivo cumplido» ya lo
    dice, y el color seguiría otra regla que la de los anillos de mantenimiento.
  - *Alternativa:* debajo de las cifras del período: en el móvil quedaría a dos pantallas.
  - *Descartada:* en Inicio: no entra en el punto 4 del alcance.
- **D23 · Semana cumplida, no cumplida o «sin saber».** Cumplida si la suma conocida llega al
  objetivo (comparando metros exactos); no cumplida si no falta ninguna distancia y la suma
  no llega; «sin saber» si faltan distancias y la suma conocida no llega, y se dice («1 sin
  saber: hay salidas sin distancia.»). M = las semanas completas de las 11 anteriores que
  tienen objetivo y **empiezan** en tu primera salida o después (de antes, Garage no sabe
  nada, como en D24: la semana que contiene tu primera salida, si esta no fue el lunes a las
  00:00, tampoco cuenta, porque de sus días anteriores Garage no sabe nada); N = las
  cumplidas. La semana en curso no cuenta, aunque ya lo esté. Textos:
  con M ≥ 2, «Cumplido en 7 de las 11 semanas anteriores.»; con M = 1, «Semana anterior:
  cumplido.», «Semana anterior: no cumplido.» o «Semana anterior: sin saber (hay salidas sin
  distancia).»; con M = 0, no se pinta ninguna línea de recuento. **[052]**
- **D24 · Tendencia: recta de mínimos cuadrados sobre los períodos completos del gráfico**
  (semanas o meses), con su posición en el tiempo como eje x: los períodos vacíos valen 0 y
  cuentan. Quedan fuera el período en curso, los desconocidos, **los que tienen salidas sin
  el dato** (`missing` > 0: su valor es un mínimo, como avisa ya el gráfico de desnivel,
  `statistics.html:29`; «sin dato no es cero») y los que **empiezan** antes de la primera
  salida con inicio del dueño: de antes, Garage no sabe nada, así que tampoco entra el
  período que la contiene, que tendría uno o dos días de datos y tiraría de la recta hacia
  abajo (con un histórico largo apenas se nota; con un usuario nuevo o la demo, sí). Hacen
  falta 4 puntos; con menos no hay
  recta, y una nota dice la causa real, en este orden: «Sin tendencia: el gráfico tiene menos
  de 4 meses completos.» (por ejemplo, «Este año» hasta abril: `period_bounds` da tantos
  meses como el mes actual, `statistics_views.py:35`); «Sin tendencia: hacen falta al menos
  4 meses completos desde tu primera salida.»; «Sin tendencia: hay salidas sin desnivel en
  demasiados meses.» (o «sin distancia»); y lo mismo con «semanas». Texto con recta:
  «Tendencia: sube 3 km por semana», «baja 20 km por mes» o «estable» (si la pendiente
  redondea a 0 en la unidad del gráfico). Cálculo exacto con `Decimal`. En los dos gráficos
  de Estadísticas (por mes y por semana, km y desnivel); no en las fichas. **[052]**
  - *Alternativa:* dejar los incompletos y rotular la tendencia como «mínimo»: con el
    desnivel, muy incompleto hasta la nueva descarga, la pendiente saldría torcida y el
    rótulo no diría cuánto.
  - *Descartada:* la de Grafana (orden de los cubos con salidas, el en curso incluido): los
    defectos de §2.2.
  - *Descartada:* una media móvil de 4 semanas: es una curva, no dice «sube N por semana».
- **D25 · Dibujo de la tendencia y el objetivo.** `line_chart` admite una tendencia y una
  referencia por período (el objetivo). La escala cubre también el objetivo y los extremos de
  la recta: si no, un objetivo de 65 no se vería con semanas de 40. `empty` cuenta también la
  referencia: doce semanas a 0 con objetivo pintan el gráfico con su línea de objetivo, no el
  mensaje de vacío. Si la recta cruza el 0, se corta ahí. **Tres estilos distintos por el
  trazo, no sólo por el color**, porque con colores forzados todos los tokens del SVG pasan
  a `CanvasText` (`garage.css:630-635`) y la línea de datos es continua: el período en
  curso, como hoy (`.dash`, trazos cortos `3 4`, color de la línea); el objetivo (`.goal`),
  escalón de trazos largos (`6 4`) en un color propio; la tendencia (`.trend`), **de puntos**
  (trazo 0 con extremos redondos, `0 5`), fina y en otro color. Así se distinguen también
  sin color (WCAG 1.4.1), y se comprueba con colores forzados (§11.5). Debajo va una leyenda
  en HTML con la muestra de cada línea («Objetivo: 65 km», «Tendencia: …»). Todo es SVG del
  servidor; ni script nuevo ni cambios en `garage.js`. Sin tendencia ni referencia, el SVG
  sale idéntico al de hoy (las fichas). **[052]**

### Pantallas, consultas y documentos

- **D26 · Pantallas.** Estadísticas: «Esta semana» → chips → lede y tarjetas de hoy → «Ritmo»
  (cuatro tarjetas: km/h media, km/h máxima, % de subida y m de subida por hora) → gráfico →
  «Por salida» (tabla Media | Máxima) → «Sensores y potencia» (tarjetas) → «Por bici»,
  «Material más usado», «Gasto» e informe detallado (sin cambios, salvo su nota de la
  potencia). Con filtro de bici, categoría u objeto (Personalizado), como hoy: sólo el informe
  detallado. Fichas de bici y de pieza: «Ritmo» bajo las tarjetas de «Registrado en Garage» o
  «Uso registrado en Garage», y un desplegable «Medias, máximos y sensores» con la tabla y las
  tarjetas de sensores, con las mismas reglas de ocultar. Un parcial común,
  `_ride_summary.html`. **Rejilla de tarjetas según cuántas salen** (D6 oculta las que no
  tienen dato), como hace `_ride_measures.html` con `four` y `two`: 4 → `.stats.four` (en
  Estadísticas son `.card`, y con `.card` el paso de 2 a 4 columnas está en **640 px**,
  `garage.css:618-619`; en las fichas, sin `.card`, en 480 px, `:611-612`); 3 → `.stats` sin
  clase (tres en fila, como las tarjetas de hoy sin desnivel); 2 → `.stats` sin clase (la
  regla `:has(> :nth-child(2):last-child)` las pone de dos, `garage.css:266`); 1 →
  `.stats.two` (media fila, nunca un tercio). Lo mismo en «Sensores y potencia», en filas de
  hasta cuatro. Una tabla de tres columnas que no desborda a 320 px. **[052]**
  - *Alternativa:* una pantalla «Estadísticas» por bici y por pieza, como ProBikeGarage: una
    página más; el desplegable deja la ficha corta y sin navegar.
- **D27 · La ficha de la salida enseña los medidos nuevos que tenga**: velocidad máxima,
  pulso medio y máximo, cadencia y temperatura, en una fila nueva que, como la de potencia de
  hoy (`power_figures`, `_ride_measures.html:7-9`), sólo pinta lo que hay: sin ningún dato,
  la fila no sale. No los estimados (D11). Hace falta para que el enlace de una máxima medida
  (D5) lleve a una página donde se ve esa cifra; la de una máxima estimada lo dice su nota
  (D10). La tarjeta «km/h media» de hoy (`_ride_measures.html:4`) **no cambia**: sigue con
  «—» sin dato, porque su fila es fija (tres o cuatro tarjetas) y cambiarla es otro
  comportamiento de una pantalla que ya se usa. **[052]**
  - *Alternativa (repaso):* ocultar también esa tarjeta sin dato, como D6: cambia la rejilla
    de la fila de hoy.
- **D28 · Cálculo en Python sobre las filas que ya se cargan**, en la misma instantánea y bajo
  el cerrojo. `statistics()` ya carga todas las salidas del dueño sin filtro de fecha
  (`statistics.py:175`): añade a su `.only(...)` la modalidad y los campos nuevos, y de esas
  filas salen, **sin ninguna consulta**, el resumen del período, la serie semanal (D20, D22),
  `first_start` (D24) y los datos de cada salida de una pieza, que se unen en Python por
  `ItemUsage.ride_id` (`models.py:972`) con las salidas ya cargadas (nada de
  `select_related` ni de leer `row.ride`, que haría una consulta por fila). El resumen de un
  **destino** sólo se calcula con el filtro de objeto, el único caso que lo pinta (la ficha
  de pieza, `views.py:162`; `service_usage.py:88` también filtra por objeto y lo recibe sin
  usarlo, sin consultas); en Estadísticas, los 17 destinos no lo llevan. Los objetivos
  semanales los lee `statistics()` dentro de la misma instantánea, sólo si se le pide
  (`weekly_goals=True`, el caso de Estadísticas): +1 consulta. La ficha de bici usa la lista
  que ya carga. **Con `group=week` la vista no llama a `monthly_usage`**, porque no se pinta
  la serie mensual: son sus 5 consultas menos (§1.2). Consultas: fichas, +0; Estadísticas por
  mes, +0 hasta B16 y +1 desde B16 (los objetivos); por semana, menos que por mes (sin las de
  `monthly_usage`) y también +1 desde B16; todo constante al crecer las salidas, las semanas
  o los objetivos. `monthly_usage` y el gráfico mensual no cambian. **[052]**
  - *Descartada:* un `weekly_usage` aparte, como `monthly_usage`: con su atomic y su cerrojo
    son 5 consultas más (medido, §1.2), y otras tantas para leer los objetivos con el suyo.
  - *Descartada:* agregados en la base (`Avg`, `Max`, `Sum` con filtros): una consulta o un
    `GROUP BY` por destino, sin la salida de cada máxima, y la regla «desconocido no es cero»
    repartida entre SQL y Python.
- **D29 · Exportación y la regla «nada de salud».** Los siete campos nuevos van al final de
  `rides.csv` y `sources.csv` (después de los de la fase 3), con su unidad en `units`
  («metres per second», «beats per minute», «revolutions per minute», «degrees Celsius»,
  «watts, estimated by Strava», «kilojoules, estimated by Strava»), y una tabla nueva
  `weekly_goals` (`valid_from`, `distance_m`). La regla escrita pasa a ser: «de salud, sólo el
  pulso medio y máximo de cada salida (decidido por el usuario el 3 nov 2026); nada de
  series, zonas ni calorías». Se enmiendan los documentos de §1.9. **La temperatura es la
  primera cifra que puede ser negativa**, y `csv_cell` antepone un apóstrofo a todo valor que
  empieza por «-» (protección de fórmulas, `export.py:194-206`): en CSV, −3,5 sale como
  `'-3.500`. Se dice en `docs/garage-export.md` («en CSV, una temperatura negativa lleva el
  apóstrofo de la protección; el JSON es la referencia», que ya es la autoridad,
  `export.py:215`) y lo prueba B10. **[052]**
  - *Descartada:* no exportar el pulso: la exportación es la copia del propio usuario, y
    dejar fuera un dato suyo contradice su fin.
- **D30 · Formatos.** Coma decimal (`presentation.number`), redondeo sólo al pintar, nunca al
  guardar. km/h y % con un decimal; m/km, m/h, ppm, rpm, W y kJ, enteros; temperatura con un
  decimal y signo; tiempo «3 h 41» (`duration`, que trunca al minuto: no se redondea, §6.1). «%» con un **espacio normal** delante
  («1,2 %»), como el resto de la app (`presentation.py:152-153`, «Vencido · 108 %»); «°C» con
  el signo de grado, no «º»; «≈» delante de la cifra, con «estimada» para lectores de
  pantalla. Nombres españoles normales: «Potencia normalizada», «Potencia máxima», «Pulso»,
  «Cadencia». El objetivo redondea hacia abajo lo hecho y el porcentaje, y hacia arriba lo que
  queda (D22). **[052]**
  - *Descartada:* un espacio fino delante del «%»: habría que cambiarlo en toda la app, en un
    bloque propio, y no entra en esta tarea.
- **D31 · Datos ficticios de la demo** (B14). El seed (`tools/garage_demo_seed.py`) añade a
  sus salidas manuales velocidad máxima, pulso en las de los últimos cuatro meses («con
  pulsómetro»), cadencia en las de carretera y temperatura según la estación (algunas bajo
  cero), y un objetivo de 120 km desde hace diez semanas y de 140 desde hace cuatro (para ver
  el escalón). Añade además unas pocas salidas manuales ficticias de `virtual_ride` y de
  `e_bike_ride` (hoy las 80 son `cycling`), en una bici «Rodillo» propia y en las de siempre,
  para que salgan la nota de D1 y una ficha de bici sin «Ritmo» (y, si P3 eligiera guardar la
  marca de rodillo, alguna fuente sintética con `trainer: true`). La potencia «≈» necesita
  fuentes de Strava: unas 15 actividades sintéticas con
  la forma de los ejemplos oficiales (`device_watts: false`, `average_watts`, `kilojoules`),
  guardadas con el mismo `store_activity` que la sincronización y una cuenta ficticia **sin
  guardar** (sólo para la identidad), que se unen a salidas de gravel por inicio y distancia.
  Si el código necesitara la fila de la cuenta, se crea con un atleta ficticio y revocada, para
  que la demo no ofrezca sincronizar, y se dice. Para la base de esta copia, que ya tiene el
  seed, el mismo script tiene un modo «completar» idempotente: sólo el usuario `demo` y sólo
  sus salidas sin esos datos. **Guarda de la base:** el seed completo sigue como hoy
  (`settings_test` y exactamente `stravagancia_test_demo`, `tools/garage_demo_seed.py:41`;
  se invoca igual). El modo «completar» exige el nombre de la base como argumento explícito
  (`--complete --database <nombre>`), que tiene que ser igual al de los ajustes y estar en una
  lista cerrada del script con sólo la copia de esta tarea, `stravagancia_test_demo_051`: se
  niega con cualquier otra, también `_047`, `_053` y la demo principal. La comprobación es
  una función pura (nombre pedido, nombre de los ajustes) que se prueba sin base. **[052]**
  - *Descartada:* aceptar cualquier sufijo, `stravagancia_test_demo_<nombre>`: dejaría
    completar `_047` o `_053`, que no se tocan nunca; sólo lo impediría la disciplina de quien
    lo ejecuta.
  - *Descartada:* dar los datos de alta por la interfaz: no hay forma de crear lo estimado.
  - *Descartada:* sin «≈» en la demo: las capturas no lo enseñarían.
- **D32 · Política de la API de Strava sobre guardar pulso y temperatura: no se ha leído para
  esta tarea (NO SE SABE).** Se comprueba antes de desplegar, en garage-023 o en el repaso de
  garage-052. **[052]**
- **D33 · Energía total del período.** En «Sensores y potencia», una tarjeta «kJ de energía»
  con Σ E, con E por salida como en D10 (la medida o, si no, la estimada). La energía, a
  diferencia de la potencia media, sí se suma, y ProBikeGarage la da como primera cifra de
  la segunda fila de sus Estadísticas (§2.1). Lleva «≈» si alguna salida que entra es
  estimada; si no llega a todas, la nota de cobertura lo dice y el total es un mínimo
  («Energía en 30 de 80 salidas: el total es un mínimo.»). Sin ninguna salida con energía, no
  sale (D6). También en las fichas, dentro del desplegable. Nunca en el mantenimiento (D11).
  **[052]**
  - *Alternativa:* sólo media y máxima por salida, como estaba: falta la cifra que
    ProBikeGarage pone delante.
- **D34 · Cómo sabe la IA qué trajo la descarga, sin ver valores: una orden de sólo
  lectura.** `garage_sensor_coverage --owner <id>` (`manage.py`; en
  `garage/management/commands/`, como `garage_probikegarage_verify`, y con su mismo `owner`)
  imprime, por cada campo nuevo y por modalidad, en cuántas salidas del dueño hay dato y en
  cuántas fuentes de Strava activas hay dato, de cuántas; nunca un valor, un nombre ni una
  fecha. No escribe nada (prueba: ninguna escritura capturada). El usuario la ejecuta con
  `garage_local_strava.py run garage_sensor_coverage --owner 2`, que no la bloquea (`DENIED`,
  §1.11), y le pega a la IA la salida (§10). Hace falta porque la pantalla no puede decirlo:
  una cifra que no tiene ninguna salida no se pinta (D6), y la nota de cobertura nombra sólo
  las que no llegan a todas (§6.1), así que nunca dirá «temperatura en 0». **[052]**
  - *Alternativa:* que el informe detallado diga «Sin temperatura en ninguna salida.»: una
    línea de pantalla para un uso de una sola vez, y sin el desglose por modalidad ni por
    fuente.

---

## 5. Lo que requiere al usuario (antes de implementar)

**Respuesta del usuario, 22 nov 2026: la recomendada en P1, P2 y P3.** Lo estimado va aparte
de lo medido; el objetivo semanal va en escalón (la primera vez vale también hacia atrás; un
cambio vale desde la semana en curso); el ritmo, sin virtuales ni e-bike, y el objetivo, con
todas. La `0013` no lleva `trainer`.

**P1 · La potencia y la energía que estima Strava** (D9, D12).

> Cuando no llevas potenciómetro, Strava calcula una potencia y una energía aproximadas. Hoy
> Garage las tira. Con esta tarea las guarda, marcadas con «≈», sólo para las estadísticas.
> ¿Dónde las guardamos?

- **Recomendada:** aparte de las medidas. Lo medido sigue exactamente igual que hoy (lo que
  enseña la salida, lo que exportas, lo que corriges a mano). Lo estimado sólo sale en las
  estadísticas, con «≈», y nunca cuenta para el mantenimiento. Si un día pones potenciómetro,
  en esa salida manda lo medido.
- **Alternativa:** en el mismo sitio que lo medido, con una marca de «estimada». Habría que
  revisar cada pantalla que hoy enseña la potencia para que no la presente como medida, y es
  más fácil que se cuele.

**P2 · El objetivo semanal: cuando lo pones por primera vez y cuando lo cambias** (D21).

> Pongamos que hoy pones por primera vez un objetivo de 65 km por semana. ¿Las semanas de
> antes de hoy se miden con 65 o se quedan sin objetivo? Y si en marzo lo subes a 80, ¿las
> semanas de enero se miden con 65 o con 80?

- **Recomendada:** la primera vez, 65 vale también para todas las semanas de antes, así que
  desde el primer día ves «cumplido en 7 de las 11 semanas anteriores» y la línea del
  objetivo en todo el gráfico. Cuando lo cambias, el nuevo vale desde la semana en curso y las
  de antes conservan el que tenían: en marzo subes a 80 y enero se sigue midiendo con 65. El
  gráfico dibuja el objetivo en escalón, y subir el listón no convierte en no cumplidas las
  semanas que cumpliste. Si lo quitas en la misma semana en que lo pusiste por primera vez,
  es como si no lo hubieras puesto.
- **Alternativa:** la primera vez, sólo desde esta semana. Las semanas de antes no tienen
  objetivo: durante unos tres meses el recuento dice «de 3 semanas», «de 4»… (la primera
  semana, ninguno) y la línea empieza hoy.
- **Alternativa:** un solo objetivo para todas las semanas, como en Grafana. Es algo más
  simple, pero al subirlo, semanas que cumpliste pasan a salir como no cumplidas.

**P3 · Rodillo y e-bike** (D1).

> ¿Cuentan las salidas en rodillo y en e-bike en la velocidad media, la velocidad máxima, el %
> de subida y la subida por hora? ¿Y en el objetivo semanal?

Antes, lo que Garage sabe: reconoce una salida de rodillo o de e-bike **sólo por su tipo**.
Las que Strava marca como virtuales (Zwift y parecidas), las de e-bike y las que escribes a
mano como «rodillo», sí. Una salida de rodillo que Strava guarda como salida normal, o que
subes en un FIT, para Garage es una salida más. No sabemos cuántas tienes así.

- **Recomendada:** el ritmo sin las virtuales ni las de e-bike; el objetivo, con todas. Los
  km de una app de rodillo y la ayuda del motor de la e-bike suben la velocidad y la subida por
  hora sin decir nada de cómo pedaleas; tu Grafana también dejaba fuera las virtuales y las de
  e-bike, y dentro el rodillo guardado como salida normal. El objetivo mide cuánto ruedas, así
  que cuenta todas, igual que los km de arriba. Cuando alguna salida queda fuera del ritmo,
  una nota lo dice; la ficha de una bici que sólo tiene salidas de esos tipos no tiene ritmo.
- **Alternativa:** sí, todas, también en el ritmo. Es lo más simple, pero tu velocidad media y
  tu subida por hora salen más altas por las virtuales y la e-bike.
- **Alternativa:** sin rodillo ni e-bike en nada nuevo, ni siquiera en el objetivo, como hacía
  Grafana. Los km del objetivo no cuadrarían con los de arriba.
- **Alternativa:** dejar fuera del ritmo también el rodillo que Strava guarda como salida
  normal. Garage tendría que guardar la marca de «rodillo» que da Strava (un dato más en esta
  migración); lo que subes por FIT o escribes a mano seguiría sin ella.

Si P1 cambia: una columna menos por campo estimado y una marca booleana; cambian §6.2, B7, B8,
B11, B12 y B15, y hay que revisar cada lector de las columnas de potencia (§1.8). Si P2 cambia:
con «sólo desde esta semana», `goal_of_week` no devuelve nada antes de la primera fila y B13 y
B16 cambian sus pruebas; con «un solo objetivo», `WeeklyGoal` pasa a una fila por usuario, sin
`valid_from`, B13 y B16 se simplifican y la línea del objetivo es recta. Si P3 cambia: con
«todas», «Ritmo» no filtra por modalidad y no lleva nota; con «sin ellas en nada nuevo», el
filtro de `virtual_ride`, `indoor_cycling`, `e_bike_ride` y `e_mountain_bike_ride`
(`garage/sports.py:11-16`) se aplica también a las medias por salida, los sensores, la energía
y el objetivo (y a «Esta semana»), con la nota de D1 junto a cada grupo. En los dos casos
cambian B1, B12 y B16. Con «guardar la marca de rodillo», la `0013` gana una columna
`trainer` nula en `RideValues` (sólo la rellena Strava, en las tuplas de D13 y en D14), el
filtro de «Ritmo» la mira además de la modalidad y cambian §6.2, B7, B8, B11, B1 y B14.

---

## 6. Diseño

### 6.1 Definiciones

Para un conjunto S de salidas (D1), con d = distancia (m), t = tiempo en movimiento (s), e =
desnivel (m). «Con el dato» quiere decir no nulo. Todo se calcula con `Decimal` (precisión 50)
y se redondea al pintar (`ROUND_HALF_UP`, D30). **Salvo el tiempo** (aclarado al cerrar B2,
B2-R1-02): se pinta con `duration`, igual que la ficha de la salida, que trunca al minuto;
así la media, la máxima y la ficha a la que lleva la máxima dicen lo mismo. Las tres primeras filas usan un mismo
conjunto de ejemplo, el de B1 y B2: (10 km, 1.800 s, 500 m) y (90 km, 10.800 s, 900 m), que dan
100 km en 3,5 h con 1.400 m, es decir, 28,571… km/h, 1,4 % (14 m/km) y 400 m/h.

| Cifra | Fórmula | Salidas que entran | Se pinta como | No se pinta si |
|---|---|---|---|---|
| Velocidad media | (Σd / 1000) / (Σt / 3600) | de «Ritmo» (D1), d > 0 y t > 0 | «28,6» · «km/h media» | ninguna entra |
| % de subida | 100 × Σe / Σd | de «Ritmo», e con dato y d > 0 | «1,4 %» · «de subida · 14 m/km» (m/km = 1000 × Σe / Σd) | ninguna entra |
| Subida por hora | Σe / (Σt / 3600) | de «Ritmo», e con dato y t > 0 | «400» · «m de subida por hora» | ninguna entra |
| Media por salida (d, t, e) | Σx / nº de salidas con x | x con dato (un 0 cuenta) | km con un decimal; «2 h 05»; «↑ 640 m» | ninguna tiene x |
| Máxima por salida (d, t, e) | max x, con su salida | x con dato | igual, con enlace | ninguna tiene x |
| Velocidad máxima | max s × 3,6 | de «Ritmo», s con dato | «68,4» · «km/h máxima» | ninguna |
| Pulso medio | Σ(h × t) / Σt | h con dato y t > 0 | «142» · «ppm de pulso medio» | ninguna |
| Pulso máximo | max hmax | hmax con dato | «187» · «ppm de pulso máximo» | ninguna |
| Cadencia media | Σ(c × t) / Σt | c con dato y t > 0 | «86» · «rpm de cadencia media» | ninguna |
| Temperatura media | Σ(T × t) / Σt | T con dato y t > 0 | «-3,2» · «°C de media» | ninguna |
| Potencia media | Σ(p × t) / Σt, con p = la medida o, si no, la estimada | p con dato y t > 0 | «≈ 165» o «165» · «W de potencia media» | ninguna |
| Potencia máxima | max `max_power_w` | medida con dato | «812» · «W de potencia máxima» | ninguna medida |
| Potencia normalizada por salida (fila de «Por salida», D7) | media = Σnp / nº de salidas con np; máxima = max np, con su salida | `weighted_power_w` medida | «210 W» y «265 W», con enlace | ninguna medida |
| Energía total (D33) | ΣE, con E = la medida o, si no, la estimada | E con dato | «≈ 48.200» · «kJ de energía» | ninguna |
| Energía por salida | media y máxima de E | E con dato | «≈ 1.180 kJ» | ninguna |

- El «≈» de una media se pone si al menos una salida que entra usa la estimada; el de una
  máxima, si la usa esa salida (D10).
- Cobertura: cada cifra sabe en cuántas salidas de S se calculó. La nota bajo cada grupo
  nombra sólo las que no llegan a todas («Velocidad media de 78 de 80 salidas; pulso en 40;
  cadencia en 12.»). En «Ritmo», además, cuántas quedan fuera por su modalidad de rodillo o
  e-bike (D1). Una cifra que no tiene ninguna salida no sale, y su nota tampoco: el recuento a 0 lo
  da la orden de D34.
- Empates de una máxima: inicio más antiguo y, después, menor `id` (D5). La salida de una
  máxima es la `Ride`, también desde una fila `ItemUsage` (`ride_id`, unida en Python con las
  salidas ya cargadas, D28).
- Las cifras de ritmo (velocidad media, % de subida, subida por hora) pueden valer 0 sólo si
  el dato es un 0 conocido (salidas llanas: 0 % de subida). La velocidad media nunca vale 0
  (d > 0).

### 6.2 Modelo de datos: la 0013 (B7)

En `RideValues` (por tanto en `Ride` y `ActivitySource`), todas `Decimal(max_digits=20,
decimal_places=3, null=True, blank=True)`:

| Campo | Viene de (Strava) | CHECK de la base | Tope al leer de Strava (D8) |
|---|---|---|---|
| `max_speed_mps` | `max_speed` (m/s) | nulo o [0, `MAX_USAGE_VALUE`] | (0, 41,667] |
| `average_heart_rate_bpm` | `average_heartrate` | igual | (0, 250] |
| `max_heart_rate_bpm` | `max_heartrate` | igual | (0, 250] |
| `average_cadence_rpm` | `average_cadence` | igual | (0, 200] |
| `average_temperature_c` | `average_temp` | nulo o [−100, 100] | [−50, 60] |
| `estimated_average_power_w` | `average_watts` sin potenciómetro | nulo o [0, `MAX_USAGE_VALUE`] | (0, 2.500] |
| `estimated_energy_kj` | `kilojoules` sin potenciómetro | igual | (0, 50.000] |

- Los CHECK siguen el nombre de hoy, `garage_%(class)s_<campo>_valid`
  (`models.py:589-595`): `garage_ride_<campo>_valid` y `garage_activitysource_<campo>_valid`.
- `WeeklyGoal(OwnedResource)`: `valid_from` (`DateField`, el lunes desde el que vale) y
  `distance_m` (`Decimal(20,3)`, nulo = sin objetivo desde ese lunes). Restricciones:
  `UniqueConstraint(owner, valid_from)` («garage_weeklygoal_one_per_week»); CHECK `distance_m`
  nulo o en [1.000, 2.000.000] m («garage_weeklygoal_distance_valid»); CHECK de que
  `valid_from` es lunes, día ISO 1 («garage_weeklygoal_monday»). Si Django no pudiera
  expresar este último como CHECK, se valida en `clean()` y se dice en el bloque. Orden por
  `valid_from`.
- Sólo aditiva: columnas nulas, CHECK nuevos y una tabla nueva. Ningún dato se lee ni se
  cambia. Las filas de antes quedan con los campos nuevos a nulo, y su `field_provenance` sin
  esas claves, cosa que `validate_provenance` admite (es un subconjunto de `RIDE_FIELDS`) y
  que la exportación trata como desconocido (`export.py:94-95`, `.get(field, unknown)`).
- Nada en `ItemUsage`, `MaintenanceRule` ni `MaintenanceSnooze`.
- Prueba (`garage/tests_statistics_migration.py`, como `tests_elevation_migration.py`): ida
  desde la `0012` con filas de `Ride`, `ActivitySource` (FIT y Strava) e `ItemUsage`; las
  filas sobreviven con lo nuevo a nulo y lo viejo intacto; los CHECK rechazan un pulso −1, una
  temperatura −100,001 y 100,001, y aceptan −30; `WeeklyGoal` rechaza 0 km, 2.000,001 km, un
  martes y dos filas del mismo dueño y lunes, y acepta el nulo; vuelta a la `0012` sin las
  columnas ni la tabla, y con los datos de antes intactos.

### 6.3 Lectura de Strava y la nueva descarga (B11)

- `OBSERVED` crece con `max_speed` → `max_speed_mps`, `average_heartrate` →
  `average_heart_rate_bpm`, `max_heartrate` → `max_heart_rate_bpm`, `average_cadence` →
  `average_cadence_rpm` y `average_temp` → `average_temperature_c`. Las estimadas salen de
  `average_watts` y `kilojoules` cuando `device_watts` no es `True` (el mismo criterio de hoy,
  `strava_sources.py:123-126`); con `True`, las estimadas son nulas y lo medido va a sus
  columnas como hoy.
- Formato: lo de `_metric` (sólo `Decimal` o entero exactos, ≤ 3 decimales); la temperatura,
  con signo, por un validador propio. Después, los topes de D8.
- D14: la observación sólo lleva la clave de un campo nuevo si su clave de Strava viene en el
  JSON, salvo el pulso con `has_heartrate: false`, que lleva los dos campos de pulso a nulo.
  `_update` ya compara y escribe sólo las claves de la observación
  (`strava_sources.py:410-426`), y `_insert` deja a nulo las que faltan: el cambio está en
  `parse_activity`, no en el guardado.
- La nueva descarga (D17) actualiza los campos nuevos de cada fuente de Strava que el listado
  traiga. Lo que no toca: correcciones a mano (`manual_overrides` manda en `_recalculate`),
  fuentes retiradas a mano, salidas que ya no son ciclismo (se borran como hoy), FIT y manual.
  Idempotente: la misma observación dos veces da «unchanged» sin escribir. Al cambiar la
  procedencia de la salida, `ItemUsage` se reescribe (`usage.py:115-121`), como en la fase 3.
- El aviso del webhook trae el detalle: rellena lo que el detalle traiga (D14 lo conserva
  frente al listado siguiente).

### 6.4 Semanas (B4)

- `weekly.py`: `weekly_buckets(rides, *, metric="distance_m", weeks=12, tz, at)` →
  `WeeklySeries(buckets, trusted=True)`. **Función pura, sin consultas** (como `charts.py`):
  recibe las salidas que `statistics()` ya cargó (todas las del dueño, `report.rides`, D28)
  y suma `started_at` y el campo de cada una entre el primer lunes y `min(fin, at)`. Métrica
  distancia o desnivel. `weeks` entre 1 y 60 (como `months`). Una salida sin inicio no
  cuenta.
- `statistics()` expone esas salidas (`rides`: las del dueño con inicio conocido, con los
  campos de su `.only`) y `first_start` (la más antigua; `None` sin salidas). La vista hace
  la serie semanal con ellas: ninguna consulta más. Que `statistics()` cargue todas las
  salidas sin filtro de fecha (§1.1) pasa a ser un contrato, y lo fija una prueba (B6).
- Cada `WeekBucket`: `start` y `end` (instantes de las medianoches locales del lunes y del
  lunes siguiente; **la semana en curso acaba en `at`**, como dicen §7 y el detalle de B4:
  aclarado al cerrar B4), `monday` (fecha local), `label`, `name`, `value`, `missing` y
  `partial` (contiene `at`). Valor: suma de los conocidos; semana sin salidas = 0; todas nulas =
  desconocida.
- `label`: el mes corto («nov») si el lunes cae entre el 1 y el 7; si no, el día («16»).
  `name`: «16–22 nov 2026», «26 oct – 1 nov 2026», «28 dic 2026 – 3 ene 2027» (comprobados
  con `datetime.isocalendar`: todos van de lunes a domingo).
- Cambio de hora (Madrid): la semana del lunes 19 al domingo 25 de octubre de 2026 dura 169 h,
  y la del 23 al 29 de marzo de 2026, 167 h (comprobado con `zoneinfo`, pasando los límites a
  UTC).

### 6.5 Objetivo semanal (B13)

- `goals.py`:
  - `set_weekly_goal(actor, km, *, tz, at=None)`: toma el cerrojo del dueño, lee «ahora»
    después (nunca en el futuro), calcula el lunes local L de la semana en curso en `tz` y
    lee las filas del dueño. Si `goal_of_week(filas, L)` ya es `km` y no hay filas
    posteriores a L, no escribe nada (sin filas, quitar no escribe). Si no: borra las filas
    con `valid_from` > L (sólo existen tras un cambio de zona cerca de la medianoche del
    lunes; lo último que se guarda manda desde L) y, con `km`, crea o cambia la fila de L.
    `km=None` quita el objetivo desde esta semana: si hay alguna fila anterior a L, pone la de
    L a nulo; si no la hay, **borra** la de L, y quedan cero filas. Invariante: la primera
    fila nunca es nula (D21).
  - `goal_of_week(goals, monday)`: función pura sobre las filas ya leídas, ordenadas por
    `valid_from`; devuelve los metros (`Decimal`) o `None`: la fila con el mayor
    `valid_from` ≤ `monday`; antes de la primera fila, la primera (D21); sin filas, `None`.
  - Las filas las lee `statistics(…, weekly_goals=True)` dentro de su instantánea (una
    consulta, D28). La página del objetivo lee el vigente con su propio servicio
    (`current_weekly_goal(actor, *, tz, at=None)`, bajo el cerrojo; su tope se mide en B13).
- Página `statistics/weekly-goal/` (`garage:statistics-goal`), con sesión, `GET` y `POST`.
  Título «Objetivo semanal». Campo «Km por semana»: `DecimalInput`
  (`maintenance_forms.py:188-211`, el de las demás cifras decimales de la app, que lee la
  coma, «65,5», y los miles delante de una coma, «1.500,5», y rechaza «2.000» por ambiguo),
  con `min_value` 1, `max_value` 2.000 y un decimal como mucho; la vista lo pasa a metros.
  Con la ayuda «De lunes a domingo, con todas tus salidas. Vale desde esta semana; las
  anteriores conservan el objetivo que tenían. El primero vale también para las semanas
  anteriores.» Mismo patrón que `lifespan.html:26-32`: el `form.form` con `POST` lleva la
  barra fija `.actionbar` con «Guardar objetivo» y «Cancelar» (vuelve a Estadísticas); si hay
  objetivo, una sección aparte `sec card danger-zone` «Quitar», con su nota («Desde esta
  semana no tendrás objetivo; las anteriores conservan el suyo.») y su propio formulario
  `POST` con `data-busy` (`garage.js:210` sólo protege del doble envío a `form.form` y
  `form[data-busy]`) y el botón `btn danger` «Quitar objetivo». Al guardar, vuelve a
  Estadísticas con «Objetivo semanal: 65 km desde esta semana.» o «Sin objetivo semanal desde
  esta semana.». Error de rango o de precisión: «Escribe los km de una semana, de 1 a 2.000,
  con un decimal como mucho.»; «2.000» da el error de ambigüedad propio de `DecimalInput`
  («¿Miles o decimales? …»). Sin `pk` en la ruta: sólo se edita el propio. `GET` no escribe.

### 6.6 Tendencia (B5)

- `charts.trend(buckets, *, since)`: puntos (i, yᵢ) con i = posición del período en el
  gráfico (0…n−1) e yᵢ = su valor, sólo para los períodos completos (no `partial`), con valor
  conocido, **sin salidas sin el dato** (`missing == 0`) y con `start >= since` (`since` es
  la primera salida con inicio del dueño, que `statistics()` devuelve como `first_start`; el
  período que la contiene queda fuera salvo que empiece justo en ella, D24). Con k ≥ 4
  puntos: pendiente b = Σ(i − ī)(yᵢ − ȳ) / Σ(i − ī)² y ordenada a = ȳ − b·ī, exactas; si no,
  `None` y la causa (D24: pocos períodos completos en el gráfico, pocos desde la primera
  salida o demasiados incompletos). Con todos los puntos en el mismo i no puede pasar (cada
  período tiene su i).
- La recta va del primer punto que entra al último; si cruza el 0, se corta donde lo cruza.
- Texto: b redondeado a entero en la unidad del gráfico (km o m): «sube N km por semana»,
  «baja N m por mes» o «estable» si redondea a 0. Sin recta, los textos de D24 según la
  causa.
- `line_chart(buckets, …, per="mes", trend=None, reference=None)`: `per` cambia el resumen, el
  `aria-label` («por semana», «cada semana») y el texto de vacío («en estas semanas»); el
  máximo de la escala es el de los valores, la referencia y los extremos de la recta; `empty`
  es «ningún valor ni referencia por encima de 0» (D25). `_chart.html` recibe la serie que
  pinta (no siempre `monthly`) y su cabecera de tabla («Mes» o «Semana») como parámetros del
  `include`, **en todos sus llamadores**: `statistics.html:28` y también las fichas,
  `bike_detail.html:40` e `item_detail.html:56`, que hoy lo incluyen sin pasarle nada y le
  pasan a propósito su serie mensual y «Mes». Si no, la tabla accesible de las fichas
  saldría vacía sin ningún error (Django pinta vacía una variable que no existe) y ninguna
  prueba de hoy lo vería. Con `trend=None` y `reference=None` el resultado es idéntico al de
  hoy.

### 6.7 Pantallas y textos

**Estadísticas** (de arriba abajo, D26):
1. «Esta semana» (B16; cuándo sale, D22): `h2` «Esta semana» y «lun 16 – dom 22 nov». Con
   objetivo: anillo con «42» y «de 65 km», chip «64 %» (hacia abajo, D22), «Quedan 23 km; la
   semana acaba el domingo 22.» u «Objetivo cumplido.» (con «112 %»; el anillo, lleno, se
   intensifica a partir del 150 % y del 200 %); el recuento de D23 («Cumplido en 7 de las 11
   semanas anteriores.», «Semana anterior: cumplido.» o nada, y «1 sin saber: hay salidas sin
   distancia.»); enlace «Cambiar objetivo». Sin objetivo: «42» y «km esta semana», «3
   salidas», «Sin objetivo semanal.» y «Definir objetivo semanal». Con alguna salida de esta
   semana sin distancia: «≥ 42», «≥ 64 %», «Quedan como mucho 23 km; …» y «1 sin distancia:
   los km son un mínimo.» (D22). Los dos enlaces, de 44 px de alto.
2. Chips del período (los mismos; conservan `group=week`, D20).
3. Lede, tarjetas y nota de hoy (sin cambios).
4. «Ritmo» (`h2` oculto para lectores: «Ritmo»): hasta cuatro tarjetas, «km/h media», «km/h
   máxima» (desde B15), «de subida · 14 m/km» y «m de subida por hora», con la clase de D26
   según cuántas salen. Nota de cobertura si hace falta, y la de D1 si alguna salida queda
   fuera por su modalidad de rodillo o e-bike.
5. Gráfico: chips «Km · Desnivel» y «Por mes · Por semana» (cada uno conserva lo demás, D20);
   título «Km por mes», «Km por semana», «Desnivel por mes» o «Desnivel por semana»;
   subtítulo de hoy, o «Últimas 12 semanas · la actual, en curso»; leyenda con la muestra de
   cada línea (D25): «Objetivo: 65 km» (sólo por semana y en km) y «Tendencia: sube 3 km por
   semana», o el texto sin recta de D24.
6. «Por salida»: tabla con cabecera «Media» y «Máxima» y filas «Distancia», «Tiempo en
   movimiento», «Desnivel» y, desde B15, «Energía» y «Potencia normalizada» (sólo medida,
   D7). La máxima enlaza a la revisión de su salida (con `?next=` de vuelta), con «Salida del
   12 jun 2026» para lectores de pantalla; cada enlace de la columna «Máxima» mide 44 px de
   alto como mínimo (hasta cinco, uno encima de otro; la regla de 44 px de garage-047,
   `garage.css:539`, no cubre una celda de tabla y hay que añadirla). Nota: «Media de las
   salidas con el dato; la máxima
   lleva a su salida.» y, si la energía máxima es estimada, «≈: estimada por Strava; la ficha
   de la salida no la muestra.» (D10).
7. «Sensores y potencia» (B15): tarjetas «ppm de pulso medio», «ppm de pulso máximo», «rpm de
   cadencia media», «°C de media», «W de potencia media» (con «≈» si toca), «W de potencia
   máxima» y «kJ de energía» (D33, con «≈» si toca), en filas de hasta cuatro (D26). Notas: la
   cobertura (con «el total es un mínimo» para la energía), y «≈: estimada por Strava (sin
   potenciómetro) en 25 de 30 salidas. No cuenta para el mantenimiento.»
8. «Por bici», «Material más usado», «Gasto» e informe detallado, sin cambios. La nota del
   informe pasa a «… La potencia media no se suma entre salidas: arriba va ponderada por el
   tiempo. …».

**Ficha de bici y de pieza**: tras las tarjetas de «Registrado en Garage» / «Uso registrado
en Garage», las de «Ritmo»; después `<details class="more">` con el resumen «Medias, máximos
y sensores», la tabla «Por salida» y las tarjetas de sensores. En la pieza, sólo con el uso
calculado. La nota dice el ámbito: «Salidas con esta bici e inicio conocido.» (como hoy) o
«Salidas mientras estuvo montada o en un perfil de uso.».

**Ficha de la salida** (revisión, `_ride_measures.html`): una fila de tarjetas más, sólo con
lo que tenga (sin dato, la fila no sale; la clase según cuántas, D26): «km/h máxima», «ppm de
pulso medio», «ppm de pulso máximo», «rpm de cadencia», «°C». Nada estimado. La fila de hoy
(«km/h media» con «—») no cambia (D27).

**Móvil y escritorio**: la rejilla de D26 (en Estadísticas, `.card`, de dos en dos por debajo
de 640 px; en las fichas, por debajo de 480 px); la tabla «Por salida» con la etiqueta a la
izquierda y dos columnas numéricas alineadas a la derecha, sin desbordar a 320 px; el anillo
de «Esta semana» con el tamaño del de las fichas. Colores nuevos (`.goal`, `.trend`, el anillo
del objetivo y sus dos tonos más intensos) en los dos temas, con contraste de 3:1 o más frente
al fondo; objetivo, tendencia y período en curso, con los tres trazos de D25, distinguibles
en las capturas a 320 px y también con colores forzados (por CDP, §11.5). Enlaces de la tabla
y del panel «Esta semana», 44 px de alto como mínimo, medidos en las capturas (§11.5).

### 6.8 Rendimiento y consultas

| Página o servicio | Hoy | Con garage-051 | Prueba |
|---|---|---|---|
| `statistics()` | `<= 14` con 17 destinos | igual sin `weekly_goals` (campos en `.only`; la pieza, unida en Python por `ride_id`); +1 con `weekly_goals=True` | `tests_statistics.py:240` (guarda) y una nueva para `weekly_goals` |
| Estadísticas | constante al crecer (`<= 32`, `tests_mobile_stats.py:88`) | por mes, N₀ medido en B2 como tope; por semana (B6), menos que N₀, porque no llama a `monthly_usage` (D28); desde B16, +1 en las dos (N₀ + 1 y la semanal + 1); constante al crecer salidas, semanas y objetivos | `tests_mobile_stats.py` |
| Ficha de bici | `<= 34` | igual | `tests_mobile_bike.py:40` |
| Ficha de pieza | `<= 47`, constante | igual | `tests_mobile_item.py:196`, `:211-219` |
| Objetivo semanal | — | tope medido en B13 | nueva |

### 6.9 Exportación y documentos (B8, B10, B17)

- `export.py`: las siete columnas al final de `RIDE_COLUMNS` y de las de `sources`, en el
  orden de §6.2, **en B8**, el bloque que las mete en `SOURCE_FIELDS`: hoy `RIDE_COLUMNS`
  pone delante de `notes` y `bike_id` todo campo de `RIDE_FIELDS` que no sea
  `ADDED_METRICS` (`:30-31`) y `sources.csv` termina en `SOURCE_FIELDS` (`:219`), así que,
  sin ese cambio en el mismo bloque, `rides.csv` ganaría columnas en medio. En B10, `units`
  con las de D29 y la tabla `weekly_goals` al final de `TABLES`. La comparación de
  procedencia (`:94-115`) ya cubre los campos nuevos de `RIDE_FIELDS`.
- Documentos: `docs/garage-data-sources.md` (filas de Strava: campos nuevos, clave ausente y
  la regla de salud nueva), `docs/garage-export.md` (columnas, unidades, `weekly_goals`, el
  apóstrofo de una temperatura negativa en CSV), `docs/garage-context.md:206`,
  `docs/garage-domain.md` (definiciones de §6.1, semana, objetivo, tendencia),
  `docs/garage-vs-probikegarage.md` y TESTING.md (la receta de §10: push autorizado y
  worktree, base, copia antes de migrar, migración desde el worktree con
  `GARAGE_LOCAL_ENV_FILE` apuntando al `.env` del checkout principal, descarga,
  `garage_sensor_coverage` y vuelta atrás). En `tools/handoff/garage_local_strava.py`, sólo el
  comentario de `ENV_FILE` (`:22`, «override only to test this helper»): pasa a decir que
  también sirve para leer las tres claves del `.env` de otro checkout desde un worktree.

### 6.10 Lo que no cambia

- Totales, «Por bici», «Material más usado», «Gasto», informe detallado (salvo su nota),
  gráficos de las fichas y su tabla accesible (B6 les pasa la serie a propósito, §6.6),
  `monthly_usage`, `ItemUsage`, reglas, aplazamientos,
  `maintenance_due`, anillos de mantenimiento, «pendiente», «Quitar lo sincronizado» y las
  pantallas de potencia medida.
- `garage.js`: ni una línea. Ningún `<script>` en línea; ninguna dependencia nueva.

---

## 7. Casos límite, permisos y zonas horarias

- **Vacío:** sin salidas, ninguna cifra nueva se pinta y no hay sección «Sensores y potencia»;
  «Esta semana» dice «0» y, con objetivo, «de 65 km»; doce semanas a 0 con objetivo pintan el
  gráfico semanal con su línea de objetivo (D25). Una semana en curso con salidas sin
  distancia dice «≥» y «Quedan como mucho» (D22).
- **Nulos y ceros:** distancia 0 (no entra en la velocidad, sí en la media por salida);
  tiempo 0 (no entra en nada ponderado); desnivel 0 conocido (entra) frente a nulo (no
  entra); temperatura 0 (vale); velocidad máxima, pulso o cadencia 0 de Strava (desconocidos,
  D8); un período con alguna salida sin el dato no entra en la tendencia (D24).
- **Modalidad:** una salida de `virtual_ride`, `indoor_cycling`, `e_bike_ride` o
  `e_mountain_bike_ride` entra en los totales, las medias por salida, los sensores y el
  objetivo, y no en «Ritmo» (D1, si P3 se queda con la recomendada); una modalidad vacía o
  escrita a mano que no es de esas cuatro, sí entra, y también una salida de rodillo que
  Strava guarda como «Ride» o que llega por FIT (`cycling`): Garage no sabe que es de rodillo.
  Una salida sola de esas cuatro modalidades tiene velocidad en su ficha y no en el resumen
  (D2).
- **Divisiones por cero:** imposibles por construcción (todo denominador exige > 0). Prueba
  con una salida de t = 0 y otra de d = 0 solas.
- **Duplicados:** dos `Ride` de una misma actividad cuentan dos veces, como en los totales.
  `duplicates` en la lista de observaciones de Strava: la misma actividad dos veces en una
  página da «unchanged» la segunda.
- **Límites de período y de semana:** semiabiertos `[inicio, fin)`. Una salida a las 23:59:59
  del domingo local es de esa semana; a las 00:00:00 del lunes, de la siguiente. La semana en
  curso termina en `at`, no en el lunes siguiente.
- **Zonas y cambio de hora:** semanas de 167 y 169 h; la misma salida cae en semanas
  distintas con Madrid y con Buenos Aires; el lunes del objetivo se calcula en la zona del que
  mira (el domingo a las 23:30 de Madrid es aún la semana que acaba; el lunes a las 00:30 de
  Madrid, que en UTC aún es domingo, ya es la nueva).
- **Reimportación e idempotencia:** la misma observación dos veces, «unchanged» sin
  escribir; detalle y después listado sin la clave, el valor se queda; listado con la clave a
  nulo, se borra; `has_heartrate: false` sin claves de pulso, el pulso se borra (D14);
  corrección a mano, sobrevive; fuente retirada, no se toca; el objetivo guardado dos veces,
  una fila; puesto y quitado en la misma semana que el primero, cero filas (D21); el seed en
  modo «completar» dos veces, la segunda no cambia nada.
- **Redondeos del objetivo:** 64,96 de 65 km no está cumplido: «Quedan 0,1 km», «99 %» y sin
  «Objetivo cumplido»; 65,000 de 65, cumplido y «100 %» (D22).
- **Primera vez y semanas sin historia:** el primer objetivo cubre las semanas anteriores
  (D21), pero las que empiezan antes de tu primera salida (también la que la contiene, si no
  fue el lunes a las 00:00) no cuentan en el recuento (D23) ni en la tendencia (D24); un
  usuario cuya primera salida es de esta semana o de la anterior no ve recuento.
- **Otro usuario:** sus salidas no entran en nada; su objetivo no se lee; la página del
  objetivo no tiene `pk`; sus fuentes de Strava no se unen a las del dueño (como hoy).
- **Sin uso calculado:** la ficha de pieza no enseña ritmo ni sensores, como hoy con el resto.
- **Uso desconocido y avisos:** los campos nuevos no entran en `maintenance_due`; una prueba lo
  fija (el mismo `wear` con y sin pulso, cadencia, temperatura ni estimados).
- **Precisión:** más de tres decimales o un número no exacto de Strava, desconocido; en el
  formulario, error de formato (como hoy).

---

## 8. Bloques

Orden por dependencias. Cada bloque es un diff revisable (orientativo: hasta ~300 líneas de
producción), sin refactor mezclado con comportamiento. Las líneas son estimaciones.

**Reglas comunes a todos los bloques:**
- un solo escritor (agente Opus), de uno en uno, y hasta 3 rondas de revisión;
- **pruebas primero**: las nuevas se ven fallar antes del cambio (se guarda la salida) y las
  guardas se ven pasar antes y después; derivadas del comportamiento, no de la
  implementación; casos límite de §7;
- una prueba que sólo afirma una **ausencia o un tope que el código de hoy ya cumple** («no
  sale X», «sigue en `<= 14`», «no se toca») pasa antes del cambio y no se puede anotar como
  vista fallar: o va **en pareja** dentro de la misma prueba (con el dato se ve, sin el dato
  no se ve: falla antes por su parte positiva), o va en *Guardas nuevas* (se ve pasar antes y
  después). Las listas de abajo ya están escritas así;
- `grep` de llamadores antes de tocar nada (D13, `statistics` —también `service_usage.py:88`
  y `:155`—, `line_chart`, `monthly_usage`, `_chart.html` —también `bike_detail.html:40` e
  `item_detail.html:56`—, `bike_dashboard`, `item_dashboard`, `parse_activity`,
  `encode_manual`, `ride_fields`, `RIDE_COLUMNS`, `PLAUSIBLE_MAX`);
- una guarda de hoy que el bloque rompe por diseño va en *Prueba que cambia a propósito*, con
  la línea citada, y se ve fallar con el código nuevo antes de cambiarla;
- sin SPA, sin dependencias, sin scripts en línea (`tests_mobile_shell.py:54-55`);
- `manage.py check` limpio y `makemigrations --check --dry-run` sin cambios (salvo en B7, que
  crea la `0013`, y después sin cambios);
- `suite-gate <B·n>` al cerrar cada bloque. Referencia en `f4dbd01`: 4103 passed, 720
  subtests, 0 fallos;
- **mutaciones** (§11): cada regla nueva o cambiada se rompe a mano, una a una, y se anota
  cuántas detectan las pruebas («9/9»); cada superviviente es una prueba que falta, salvo que
  sea equivalente, y se dice;
- en Beads, una nota por bloque (la escribe quien orquesta).

| Bloque | Qué | Archivos | Líneas | Depende de |
|---|---|---|---|---|
| **B1** · Cálculo del ritmo y de las medias y máximas por salida | D1–D6, D28 | `ride_summary.py` (nuevo), `statistics.py` | ~130 | P3 |
| **B2** · Estadísticas: «Ritmo» y «Por salida» | D6, D26, D30 | `statistics_views.py`, `statistics.html`, `_ride_summary.html` (nuevo), `garage.css` | ~110 | B1 |
| **B3** · Fichas de bici y de pieza: «Ritmo» y desplegable | D1, D26, D28 | `views.py`, `bike_detail.html`, `item_detail.html` | ~80 | B2 |
| **B4** · Semanas (función pura) | D19 | `weekly.py` (nuevo) | ~90 | — |
| **B5** · Tendencia en los gráficos y en el gráfico mensual | D24, D25 | `charts.py`, `_chart.html`, `statistics.py` (`rides`, `first_start`), `statistics_views.py`, `statistics.html`, `garage.css` | ~170 | — (si B1 ya está, sobre él; si no, B1 va después sobre B5) |
| **B6** · Gráfico por semana en Estadísticas | D20, D28 | `statistics_views.py`, `statistics.html`, `_chart.html`, `bike_detail.html` y `item_detail.html` (sólo el `include`), `charts.py` (textos por unidad) | ~95 | B4, B5 |
| **B7** · Migración `0013` (aditiva) | D12 | `models.py`, `migrations/0013_*.py` | ~60 + migración | P1, P2 |
| **B8** · Los campos nuevos en el dominio | D11, D13, D29 (columnas) | `ride_values.py`, `validators.py`, `models.py`, `rides.py`, `strava_sources.py` (`parse_activity`, sólo las claves de hoy), `export.py` (columnas al final) | ~140 | B7 |
| **B9** · Corrección a mano y ficha de la salida | D15, D27 | `history_forms.py`, `forms.py`, `_ride_measures.html`, `presentation.py` | ~80 | B8 |
| **B10** · Exportación: unidades, objetivos y temperatura negativa | D29 | `export.py` | ~30 | B8 |
| **B11** · Strava: leer los campos nuevos | D8, D9, D14, D17 | `strava_sources.py`, `ride_values.py` | ~90 | B8 |
| **B12** · Cálculo de sensores, potencia y energía | D7, D10, D28, D33 | `ride_summary.py`, `statistics.py`, `views.py` | ~150 | B1, B8 |
| **B13** · Objetivo semanal: servicio y página | D21 | `goals.py` (nuevo), `statistics.py` (`weekly_goals`), `statistics_views.py`, `statistics_forms.py`, `urls.py`, `weekly_goal.html` (nueva) | ~200 | B7 |
| **B14** · Datos ficticios de la demo y del seed | D31 | `tools/garage_demo_seed.py`, `garage/tests_demo_seed.py` (nueva, la guarda de la base) | ~130 | B11, B13 |
| **B15** · Pantallas de sensores, potencia y energía | D6, D10, D26, D30, D33 | `_ride_summary.html`, `statistics.html`, `garage.css` | ~120 | B12, B14 |
| **B16** · «Esta semana» y el objetivo en el gráfico | D22, D23, D25 | `statistics_views.py`, `statistics.html`, `_week_goal.html` (nuevo), `charts.py` (referencia), `garage.css` | ~180 | B6, B13, B14 |
| **B17** · Documentación | D29, D32, D34 y el resumen | `docs/…`, `TESTING.md`, el comentario de `ENV_FILE` en `tools/handoff/garage_local_strava.py` | (docs) | B16, B18 |
| **B18** · Orden de cobertura de los campos nuevos | D34 | `garage/management/commands/garage_sensor_coverage.py` (nueva), `garage/tests_sensor_coverage.py` (nueva) | ~70 | B11 |

### Detalle por bloque

**B1.** Cálculo puro, sin migración.
- *Cambio:* `ride_summary.py` con `summarize(rides)` → un resumen con, por cifra, su valor
  (`Decimal` o `None`) y en cuántas salidas se calculó; para la media y la máxima por salida,
  también la salida de la máxima; para «Ritmo», cuántas quedan fuera por modalidad (D1).
  Funciones puras, sin consultas; la velocidad, con la misma regla que `ride_speed` (D2).
  `statistics()` añade `sport_type` a su `.only(...)` y `summary` al informe (las salidas del
  período) y, **sólo con filtro de objeto**, al destino (sus filas `ItemUsage`, unidas en
  Python por `ride_id` con las salidas ya cargadas; D28).
- *Pruebas que fallarán antes* (`garage/tests_ride_summary.py`; filas como objetos simples,
  salvo las de integración):
  - `test_speed_is_total_distance_over_total_moving_time`: el conjunto de §6.1, (10 km,
    1.800 s, 500 m) y (90 km, 10.800 s, 900 m) → 100 km / 3,5 h = 28,571… km/h, no 25 (la
    media de 20 y 30);
  - `test_speed_leaves_out_rides_without_both_figures_or_with_zero`: más (0 km, 3.600 s),
    (nulo, 3.600 s), (20 km, nulo) y (20 km, 0 s) → la misma cifra, calculada en 2 salidas;
  - `test_nothing_to_compute_is_unknown_not_zero`: sólo salidas excluidas → `None` en las
    tres cifras de ritmo y 0 salidas;
  - `test_climb_percent_and_per_km_are_ratios_of_sums`: el mismo conjunto → 1,4 % y 14 m/km
    (la media de cocientes daría 3 %);
  - `test_known_flat_ride_counts_unknown_elevation_does_not`: añadir (50 km, 0 m) baja el %;
    añadir (50 km, nulo) no lo cambia;
  - `test_climb_per_hour_is_a_ratio_of_sums`: el mismo conjunto → 1.400 m / 3,5 h = 400 m/h
    (la media de cocientes, 1.000 y 300, daría 650);
  - `test_per_ride_average_divides_by_rides_with_the_value`: distancias 10, 90 y nula → 50 km
    en 2; una de 0 km cuenta;
  - `test_per_ride_maximum_names_its_ride_and_ties_go_to_the_earliest`;
  - `test_exact_decimals`: tres salidas de 1 km en 1 h, 1 h y 1 h → 1 km/h exacto, sin
    `float`;
  - `test_one_ride_gives_the_same_speed_as_its_own_page`: con una sola salida de una
    modalidad que entra en «Ritmo» (`cycling`, `gravel_ride`, vacía), el resumen y
    `ride_speed` de esa salida coinciden, también con 0 km o 0 s (los dos, `None`); con una de
    `virtual_ride`, `ride_speed` da su velocidad y el resumen `None`, con 1 fuera por
    modalidad (D2);
  - `test_pace_leaves_out_virtual_and_e_bike_and_says_how_many` (P3): una de `virtual_ride`,
    una de `indoor_cycling`, una de `e_bike_ride` y una de `e_mountain_bike_ride` no cambian
    la velocidad, el % ni la subida por hora, y el resumen dice 4 fuera; sí cuentan en la
    media por salida; una de modalidad vacía y una de `cycling`, sí cuentan;
  - `test_report_summary_covers_its_period_only` (base de datos): una salida un segundo antes
    del inicio, fuera; justo en el inicio, dentro; en el fin, fuera; sin inicio, fuera; de
    otro dueño, fuera;
  - `test_piece_summary_counts_only_rides_while_mounted`: la cadena de Gravel a Carretera; las
    salidas de Gravel después de moverla no cuentan; una salida excluida a mano
    (`UsageOverride`) tampoco;
  - `test_only_the_item_filter_carries_a_target_summary`: con filtro de objeto, el destino
    lleva su resumen; sin filtro, los destinos no (y el informe, sí).
- *Guardas nuevas:* `statistics()` con 17 destinos sigue en `<= 14` (la de
  `tests_statistics.py:240`, ahora también con el resumen) y constante al crecer las salidas
  y las filas de uso.
- *Guardas:* `tests_statistics.py`, `tests_mobile_stats.py`, `tests_usage_query_budget.py`.
- *Aceptación:* las cifras de §6.1 para ritmo y por salida; ninguna consulta más.
- *Capturas:* ninguna.
- *Riesgos:* que las filas de `ItemUsage` y de `Ride` se traten distinto (la salida de la
  máxima es `ride_id` en una y `pk` en la otra): lo cubre la prueba de la pieza. Leer un
  campo que no está en el `.only(...)` haría una consulta por salida: lo detecta la guarda
  de consultas constantes al crecer.

**B2.** Estadísticas: «Ritmo» y «Por salida».
- *Pruebas que fallarán antes* (`tests_mobile_stats.py`):
  - `test_pace_cards_show_speed_climb_and_climb_per_hour`: con el conjunto de §6.1 (dos
    salidas de `cycling` en el período, con los tres datos), «28,6» y «km/h media», «1,4 %» y
    «de subida · 14 m/km», «400» y «m de subida por hora»;
  - `test_pace_card_appears_only_with_qualifying_rides` (en pareja): con una salida con
    distancia y tiempo sale «km/h media»; con las mismas salidas sin tiempos, no sale ni un
    «0» ni un «—»;
  - `test_pace_grid_class_follows_the_number_of_cards`: 4 → `four`, 3 y 2 → sin clase, 1 →
    `two` (D26);
  - `test_coverage_note_names_only_partial_figures`: «Velocidad media de 2 de 3 salidas.»; con
    todas, ninguna nota; con una de `virtual_ride`, la nota de D1 («1 salida de rodillo o
    e-bike (por su modalidad) no cuenta aquí.»);
  - `test_per_ride_table_and_its_links`: «Por salida», «Media», «Máxima», y el enlace a la
    revisión de la salida más larga, con `next` y con la clase que le da 44 px de alto (la
    medida real, en las capturas, §11.5);
  - `test_per_ride_elevation_row_only_with_elevation` (en pareja): con desnivel en alguna
    salida, la fila «Desnivel» sale; sin desnivel en ninguna, no;
  - `test_the_summary_is_shown_unfiltered_and_hidden_filtered` (en pareja): las mismas
    salidas, en «Personalizado» sin filtro sale «Ritmo»; con filtro de bici, no.
- *Guardas nuevas:* `test_statistics_query_bound`: se mide el número de hoy (N₀, «12 meses» y
  «Todo») antes de tocar nada y se fija como tope, constante al crecer; pasa antes y después
  por definición.
- *Guardas:* todo `tests_mobile_stats.py` y `tests_elevation_screens.py`.
- *Aceptación:* textos de §6.7 (puntos 4 y 6), sin «0» ni «—» de relleno; consultas ≤ N₀ y
  constantes.
- *Capturas:* `estadisticas` (12 meses y Todo).
- *Riesgos:* desbordes de la tabla a 320 px con «Tiempo en movimiento»: la etiqueta puede
  partirse en dos líneas, las cifras no.

**B3.** Fichas.
- *Cambio:* `bike_dashboard` añade al `.only(...)` de la lista que ya carga lo que pida
  `summarize` y calcula el resumen sobre ella; `item_dashboard` usa el `summary` de su fila.
  Las dos plantillas incluyen `_ride_summary.html`.
- *Pruebas que fallarán antes:*
  - `test_bike_pace_and_details_count_only_its_rides` (`tests_mobile_bike.py`): las salidas
    de otra bici no cambian sus cifras;
  - `test_item_pace_counts_rides_while_mounted` (`tests_mobile_item.py`);
  - `test_item_summary_only_with_current_usage` (en pareja): con el uso calculado, la pieza
    enseña «Ritmo»; la misma pieza sin el uso calculado, no;
  - `test_a_virtual_only_bike_has_no_pace_and_says_why` (P3): la bici con sólo salidas de
    `virtual_ride` no tiene «Ritmo» y lleva la nota de D1; sí tiene el desplegable;
  - `test_bike_details_are_folded`: el resumen «Medias, máximos y sensores» va en un
    `<details>` cerrado.
- *Guardas:* `tests_mobile_bike.py:40` (`<= 34`) y constante; `tests_mobile_item.py:196`,
  `:211-219`; `tests_mobile_shell.py`.
- *Aceptación:* las mismas cifras que Estadísticas con el mismo conjunto; ninguna consulta
  más.
- *Capturas:* `bici`, `pieza` (con el desplegable abierto: `--url` con `#` no lo abre; la
  comprobación abierta va por CDP, §11).
- *Riesgos:* que el resumen de la bici salga de la consulta `aggregate` y no de la lista: dos
  fuentes; la prueba compara salidas y coberturas con las tarjetas.

**B4.** Semanas (función pura sobre salidas ya cargadas, §6.4).
- *Pruebas que fallarán antes* (`garage/tests_weekly.py`; salidas como objetos simples, salvo
  la de consultas):
  - `test_weeks_start_on_local_monday_midnight`: con Madrid, una salida el domingo a las
    23:59:59 local es de esa semana; el lunes a las 00:00:00, de la siguiente;
  - `test_weeks_with_a_clock_change_keep_exact_bounds`: 169 h (semana del lunes 19 de
    octubre de 2026) y 167 h (la del lunes 23 de marzo de 2026), con salidas el domingo a las
    23:30 local;
  - `test_the_viewers_zone_decides_the_week`: la misma salida, Madrid frente a Buenos Aires;
  - `test_empty_week_is_zero_unknown_week_is_unknown_and_missing_counts`;
  - `test_the_current_week_is_partial_and_last` (y su fin es `at`);
  - `test_labels_and_names`: lunes 9 y 16 de noviembre de 2026 → «9» y «16»; lunes 2 de
    noviembre → «nov»; nombres «16–22 nov 2026», «26 oct – 1 nov 2026» y «28 dic 2026 – 3 ene
    2027»;
  - `test_rides_without_start_are_left_out` (en pareja: la misma salida con inicio, cuenta);
  - `test_weeks_argument` (0, 61 y `True` → error);
  - `test_no_queries`: con salidas de la base ya cargadas, `weekly_buckets` no hace ninguna
    consulta (`CaptureQueriesContext` a 0).
- *Guardas:* `tests_mobile_stats.py` (los meses no cambian).
- *Aceptación:* §6.4.
- *Capturas:* ninguna.
- *Riesgos:* calcular el lunes con `at` en UTC; lo detecta la prueba del lunes a las 00:30
  de Madrid.

**B5.** Tendencia.
- *Pruebas que fallarán antes* (`garage/tests_trend.py`):
  - `test_least_squares_over_complete_periods`: 10, 20, 30, 40 y un 5 en curso → pendiente 10
    («sube 10 km por mes»); el 5 no cuenta;
  - `test_empty_periods_count_as_zero_and_keep_their_place`: 10, 0, 30, 40 con x = 0, 1, 2, 3
    (no 0, 1, 2 sin el vacío);
  - `test_periods_before_the_first_ride_and_unknown_ones_are_left_out`: también el período
    que contiene la primera salida (un sábado) queda fuera; si la primera salida es justo el
    primer instante del período (lunes 00:00, o día 1 a las 00:00), entra;
  - `test_periods_with_missing_values_are_left_out`: 10, 20, 30, 40 y un 50 con una salida
    sin el dato → la misma recta que sin el 50; con el 50 completo, otra;
  - `test_four_points_are_needed` (3 → `None`) y `test_the_reason_without_a_line`: «Este año»
    en marzo (2 meses completos) → «el gráfico tiene menos de 4 meses completos»; primera
    salida hace 2 meses en «12 meses» → «desde tu primera salida»; 8 meses con desnivel a
    medias → «hay salidas sin desnivel en demasiados meses»; y lo mismo con «semanas»;
  - `test_stable_up_and_down`: pendiente 0,4 → «estable», 0,6 → «sube 1», −2 → «baja 2»;
    unidades «km por semana», «m por mes»;
  - `test_the_line_stops_at_zero`;
  - `test_the_scale_covers_the_reference_and_the_trend`;
  - `test_a_reference_alone_is_not_empty`: doce valores a 0 con referencia 65 → `empty` falso
    y la escala llega a 65; sin referencia, `empty` verdadero;
  - `test_the_report_knows_the_first_ride` (`first_start`: la primera salida con inicio del
    dueño, también fuera del período; `None` sin salidas);
  - `test_the_monthly_chart_draws_its_trend` (Estadísticas: la línea, su clase `.trend` y su
    texto).
- *Guardas nuevas:* `test_a_chart_without_trend_or_reference_is_unchanged`: la salida de
  `line_chart` con los datos de las pruebas de las fichas, guardada **antes** del cambio, es
  idéntica después (pasa antes y después por definición).
- *Guardas:* `tests_mobile_item.py` (gráfico), `tests_elevation_screens.py`,
  `tests_mobile_stats.py`.
- *Aceptación:* §6.6; los gráficos de las fichas, idénticos.
- *Capturas:* `estadisticas` (Km y Desnivel), `bici` y `pieza` (sin cambios).
- *Riesgos:* que la escala nueva mueva las etiquetas de los gráficos de hoy: la prueba de
  identidad lo impide.

**B6.** Gráfico por semana.
- *Cambio:* la vista hace la serie semanal con `weekly_buckets(report.rides, …)` (§6.4), sin
  consulta, y con `group=week` no llama a `monthly_usage` (D28); `_chart.html` recibe la serie
  que pinta y la cabecera de su tabla como parámetros del `include`, también en
  `bike_detail.html:40` e `item_detail.html:56`, que le pasan su serie mensual y «Mes»
  (§6.6).
- *Pruebas que fallarán antes:*
  - `test_group_chips_and_their_links` (conservan `period` y `chart`);
  - `test_every_chip_keeps_the_weekly_view`: con `group=week`, los chips de período y los de
    «Km · Desnivel» llevan `group=week`;
  - `test_the_weekly_chart_has_twelve_weeks_ending_now`;
  - `test_weekly_chips_only_for_periods_that_end_now` (en pareja): salen en «12 meses»,
    «Este año» y «Todo»; no en «Año pasado», y `?group=week` se ignora allí («Personalizado»
    no tiene gráfico ni antes ni después, D20, y no entra en la prueba);
  - `test_the_weekly_table_and_aria_say_week` («Semana», «cada semana»);
  - `test_the_weekly_empty_texts_say_weeks`: sin salidas en las 12 semanas, «Aún no hay
    salidas en estas semanas.»; con salidas sin desnivel, «Aún no hay desnivel registrado en
    estas semanas.»;
  - `test_weeks_outside_the_period_still_count_their_rides`: en «Este año», a mediados de
    enero, las semanas de diciembre del gráfico cuentan sus salidas, que están fuera del
    período de las cifras: fija que `statistics()` las carga sin filtro de fecha (§6.4).
  - `test_the_weekly_chart_needs_no_monthly_query`: con `group=week`, menos consultas que por
    mes (no llama a `monthly_usage`; falla antes, cuando `group` se ignora y el número es el
    mismo), y constante al crecer las salidas y las semanas.
- *Guardas nuevas:* `test_the_detail_charts_keep_their_accessible_table`: en las fichas de
  bici y de pieza, la tabla `sr-only` del gráfico tiene la cabecera «Mes» y 12 filas, con
  «(en curso)» en la última (hoy ninguna prueba de las fichas mira esa tabla; pasa antes y
  después).
- *Guardas:* `tests_mobile_stats.py`, `tests_elevation_screens.py`, `tests_mobile_bike.py`,
  `tests_mobile_item.py`.
- *Capturas:* `--url estadisticas-semana=/garage/statistics/?group=week` y su versión de
  desnivel.

**B7.** Migración `0013`. Sólo con P1 y P2 respondidas.
- *Cambio:* los siete campos y sus CHECK en `RideValues`; `WeeklyGoal`; la migración generada
  (revisada a mano: sólo `AddField`, `AddConstraint` y `CreateModel`).
- *Pruebas que fallarán antes:* `garage/tests_statistics_migration.py` (§6.2), con
  `test_existing_rows_survive_new_checks_apply_and_it_reverses` y
  `test_weekly_goal_constraints`.
- *Guardas:* `tests_elevation_migration.py`, `tests_strava_migration.py`, toda la suite.
- *Aceptación:* `makemigrations --check --dry-run` limpio después; nada más usa los campos
  todavía.
- *La demo de esta copia:* su base ficticia está en la `0012` (`showmigrations`, 22 nov) y
  `demo-restart` no migra, así que desde aquí la demo 8771 falla hasta migrarla. Al cerrar
  B7, quien implementa migra **sólo esa base**, desde la raíz del worktree y con el wrapper
  de esta copia, que fija la base `_051`: `garage-demo manage.py migrate garage
  --settings=strava_app.settings_test`, y después `demo-restart`. Nunca las bases `_047`,
  `_053` ni la demo principal, ni sus wrappers. Es ficticia: no hace falta copia; si hubiera
  que deshacer, `migrate garage 0012` con el mismo wrapper.
- *Capturas:* ninguna.
- *Riesgos:* que la migración generada toque algo más (un `AlterField`): se revisa a mano.

**B8.** Los campos nuevos en el dominio.
- *Cambio:* tuplas de D13; validador con signo para la temperatura (−100 a 100, tres
  decimales, sin redondeo); `RideValues.clean_fields` y `clean`; `encode_manual` y
  `decode_manual` (los cinco medidos sí, los dos estimados no); `_snapshot`. **Y, en el mismo
  bloque, los dos lectores de `SOURCE_FIELDS` que se rompen al crecer:**
  - `parse_activity` (`strava_sources.py:127`) devuelve hoy `{campo: values[campo] for campo
    in SOURCE_FIELDS}`, y `values` sólo tiene las claves de hoy: con los siete en
    `SOURCE_FIELDS`, cualquier lectura de Strava daría `KeyError`. Pasa a devolver sólo las
    claves que ha leído (hasta B11, las de hoy), que es ya la regla de D14: una clave nueva
    que no está en la observación ni se compara ni se sobrescribe (`_update`,
    `strava_sources.py:410-426`, sólo recorre las de la observación);
  - `RIDE_COLUMNS` (`export.py:30-31`) pondría los siete en medio de `rides.csv`, delante de
    `notes` y `bike_id`, y `sources.csv` terminaría en ellos: las siete columnas van al final
    de las dos, después de las de la fase 3, en el orden de §6.2 (§6.9). Así el CSV nunca
    tiene una forma intermedia.
- *Pruebas que fallarán antes* (`garage/tests_ride_sensors.py`, salvo la de la exportación):
  - `test_new_fields_follow_source_precedence_and_provenance`: FIT nulo y Strava con valor →
    Strava; manual gana a Strava; `field_provenance` con la clase de cada uno;
  - `test_new_columns_go_last_in_rides_and_sources` (`tests_export.py`; antes en B10): las
    columnas de hoy, en su sitio; las cinco de la fase 3, en el suyo; las siete, al final de
    `rides.csv` y de `sources.csv`;
  - `test_temperature_may_be_negative_the_others_may_not`;
  - `test_estimated_fields_cannot_be_corrected_by_hand` (en pareja: el pulso sí se corrige;
    una energía estimada, no);
  - `test_a_ride_kept_only_by_a_heart_rate_correction_is_removed_with_strava`
    (`MEASUREMENT_FIELDS` no cambia);
  - `test_a_fit_snapshot_leaves_them_unknown_and_reimporting_is_unchanged`.
- *Guardas nuevas:* `test_usage_and_maintenance_ignore_the_new_fields`: `ItemUsage` igual y el
  mismo `wear` con y sin los campos nuevos (tras B7 ya pasa, porque nada los usa: fija que
  B8 no los meta en el uso).
- *Prueba que cambia a propósito:* `test_export_adds_elevation_and_power_last_with_units`
  (`tests_elevation_power.py:378-381`) compara la cabecera exacta de `rides.csv` con
  `RIDE_COLUMNS` y exige `headers['sources'][-5:] == NEW_FIELDS`: pasa a exigir que las
  columnas de hoy y las cinco de la fase 3 sigan en sus posiciones y que las siete vengan
  detrás. Se ve fallar con el código nuevo antes de cambiarla.
- *Guardas:* el resto de `tests_elevation_power.py` (también
  `test_metric_tuples_split_usage_from_power`,
  `:70-77`, que no cambia: los siete no entran en `RIDE_METRICS` ni en `ADDED_METRICS`),
  `tests_strava_sources.py` (toda: con el `KeyError` fallaría entera), `tests_export.py`, las
  de salidas, uso, revisión e historial.
- *Riesgos:* olvidar un llamador de D13; el `grep` se adjunta a la revisión.

**B9.** Corrección a mano y ficha de la salida.
- *Pruebas que fallarán antes:*
  - `test_the_correction_form_offers_the_five_measured_and_no_estimated` (en pareja: las
    etiquetas de D15 están; ningún campo estimado);
  - `test_the_temperature_field_accepts_negatives_and_a_comma`: «-3,5», «−3,5» (signo
    tipográfico) y «-3.5» → −3,500; «-100,001» y «3,5555» → error;
  - `test_the_temperature_input_has_a_minus_sign_keyboard`: su caja no lleva
    `inputmode="decimal"`; las de los otros cuatro, como las de hoy;
  - `test_a_new_manual_ride_leaves_blank_new_fields_to_its_sources`: crear una salida manual
    con los cinco vacíos no guarda sus claves en `manual_overrides`; con el pulso escrito,
    sólo el pulso; y si después Strava se une a esa salida, trae sus cinco (los campos de
    hoy, como hoy);
  - `test_the_ride_review_shows_measured_sensors_not_estimated` (en pareja: con pulso, la
    fila sale; sin ningún medido nuevo, no sale; un estimado nunca).
- *Guardas:* pruebas del formulario manual y de la revisión; la fila de hoy con «km/h media»
  y «—» (D27).
- *Capturas:* `--url salida=<revisión de una salida de la demo con pulso>` (tras B14) y el
  formulario de corrección.

**B10.** Exportación.
- *Pruebas que fallarán antes* (`tests_export.py`): `test_units_name_the_estimated_values`,
  `test_weekly_goals_table`, que un valor estimado sale en su columna y no en la medida, y
  `test_a_negative_temperature_in_csv_and_json`: con −3,5 °C, el JSON dice `"-3.500"` y el CSV
  `'-3.500` (el apóstrofo de la protección de fórmulas, D29). Las columnas nuevas ya las probó
  B8.
- *Prueba que cambia a propósito:* `graph()` de `tests_export.py` crea también un
  `WeeklyGoal`: `test_full_graph_privacy_and_reconstruction` exige que ninguna tabla salga
  vacía (`:65`) y, con la tabla nueva, fallaría sin él. Así cubre además la privacidad: el
  `id` del objetivo del otro usuario entra en `foreign_ids` (recorre `TABLES`) y no puede
  aparecer en la exportación.
- *Guardas:* el resto de `tests_export.py`.

**B11.** Strava.
- *Pruebas que fallarán antes* (`garage/tests_strava_sensors.py`, con cargas sintéticas con la
  forma de los ejemplos oficiales; ningún valor real):
  - `test_a_list_shaped_activity` (velocidad máxima, pulso, cadencia; sin `average_temp`, la
    temperatura no está en la observación);
  - `test_a_detail_shaped_activity` (temperatura 4; `has_heartrate: false` sin claves de
    pulso → los dos campos de pulso, nulos en la observación);
  - `test_absent_keys_keep_what_the_detail_brought` (detalle y después listado: la
    temperatura se queda y da «unchanged»);
  - `test_a_present_null_clears` (primero con valor y después con la clave a nulo);
  - `test_has_heartrate_false_clears_the_pulse`: una fuente con pulso; después, una
    observación con `has_heartrate: false` y sin claves de pulso → el pulso se borra; con
    `has_heartrate` ausente y sin claves, se queda;
  - `test_estimated_power_only_without_a_power_meter` (`true` → medida y estimada nula;
    `false`, ausente o `"true"` → estimada, y la medida nula como hoy);
  - `test_plausibility_bounds` (§6.2; el 0 de la temperatura vale; uno negativo de potencia
    estimada no);
  - `test_observing_an_old_source_again_fills_the_new_fields` (como
    `tests_elevation_power.py:202-222`: «updated», procedencia `strava`, después «unchanged»);
  - `test_a_hand_correction_survives_the_new_download`;
  - `test_a_withdrawn_source_is_not_touched_an_active_one_fills` (en pareja: dos fuentes
    viejas, una retirada a mano; la misma carga rellena la activa y deja la retirada sin
    tocar; hoy ya se cumple la mitad de la retirada, `strava_sources.py:400-402`).
- *Prueba que cambia a propósito:* `test_observation_is_minimal_exact_and_honest`
  (`tests_strava_sources.py:69-77`): el mapa sigue sin guardarse; `average_heartrate` ahora
  sí (decisión del usuario del 3 nov). Se ve fallar con el código nuevo antes de cambiarla.
- *Guardas:* `tests_elevation_power.py` sin tocar (en particular `:182-189` y
  `test_metric_tuples_split_usage_from_power`, `:76`, que exige `set(PLAUSIBLE_MAX) ==
  NEW_FIELDS`: los topes de D8, con mínimo y máximo, van en un diccionario propio y no en
  `PLAUSIBLE_MAX`, que sólo tiene máximos), `tests_strava_client.py`, `tests_strava_sync*.py`.

**B12.** Cálculo de sensores, potencia y energía.
- *Cambio:* `summarize` añade los sensores, la potencia, la energía total (D33) y la fila de
  potencia normalizada por salida (D7); `statistics()` y `bike_dashboard` añaden los campos
  nuevos a sus `.only(...)`; la pieza los toma de las salidas ya cargadas por `ride_id`.
- *Pruebas que fallarán antes* (`tests_ride_summary.py` y de integración):
  - `test_heart_rate_is_time_weighted`: 1 h a 120 y 3 h a 160 → 150 (la media simple da 140);
  - `test_rides_without_sensor_or_time_do_not_count_and_coverage_says_so`;
  - `test_maxima_of_speed_heart_rate_and_power`;
  - `test_a_negative_average_temperature`;
  - `test_measured_power_wins_per_ride_and_estimated_marks_the_figure`;
  - `test_max_and_normalized_power_only_measured`;
  - `test_normalized_power_is_per_ride_not_a_period_figure`: dos salidas con NP 200 y 300 →
    media 250 y máxima 300 con su salida; el resumen no tiene ninguna NP del período;
  - `test_energy_total_average_and_maximum_marks`: 1.000 medidos y 500 estimados (y una
    tercera salida sin energía) → total «≈ 1.500», cobertura 2 de 3, media «≈ 750» (entra una
    estimada, D10) y máxima 1.000 sin «≈» (la de esa salida es medida); con la máxima
    estimada, con «≈»;
  - `test_piece_sensors_come_from_its_rides_only`.
- *Guardas nuevas:* presupuestos sin cambios (`statistics()` `<= 14` con 17 destinos, bici
  `<= 34`, pieza `<= 47`) y constantes al crecer (300 salidas × 20 objetos,
  `tests_usage_query_budget.py`).
- *Riesgos:* leer en una salida un campo que no está en el `.only(...)` haría una consulta
  por salida: lo detectan las guardas de consultas constantes al crecer.

**B13.** Objetivo semanal.
- *Pruebas que fallarán antes* (`garage/tests_weekly_goal.py`):
  - `test_setting_writes_this_weeks_monday_in_the_viewers_zone` (los dos casos de §7);
  - `test_changing_twice_in_a_week_keeps_one_row` y `test_a_double_submit_writes_one_row`;
  - `test_a_change_next_week_keeps_the_history`;
  - `test_clearing_means_no_goal_from_this_week` (y quitar sin objetivo no escribe nada);
  - `test_clearing_the_first_goal_in_its_week_leaves_no_rows`: poner 65 y quitarlo en la
    misma semana deja **cero filas**; poner después 70, ocho semanas más tarde, cubre otra vez
    las semanas anteriores (`goal_of_week` de la semana del 65 da 70, no `None`); en pareja,
    poner 65 una semana y quitarlo la siguiente deja dos filas, 65 y nula;
  - `test_a_later_row_from_another_zone_is_superseded`: con una fila del lunes siguiente
    (escrita con otra zona) y guardando desde una zona en la que aún es la semana anterior,
    queda sólo la fila de esa semana anterior;
  - `test_the_goal_of_each_week`: `goal_of_week` con ≤; antes de la primera fila, el de la
    primera (D21); sin filas, `None`; una fila nula, «sin objetivo» desde su lunes;
  - `test_bounds_and_precision`, con el texto tal como se teclea en `DecimalInput`: «1»,
    «2000», «1.500,5» y «65,5» → bien (65,5 km son 65.500 m); «0», «-1», «2000,1», «2.000,1» y
    «65,25» → el error de rango o de precisión de §6.5; «2.000» → el error de ambigüedad
    («¿Miles o decimales? …»);
  - `test_another_users_goal_is_never_read`;
  - `test_statistics_reads_the_goals_only_when_asked`: `weekly_goals=True` → las filas del
    dueño y una consulta más; sin él, ninguna;
  - `test_the_page` (con sesión; `GET` no escribe; `POST` redirige con el mensaje; CSRF;
    «Guardar objetivo» y «Cancelar» en `.actionbar`; la sección «Quitar» con su `btn danger`
    y `data-busy`, sólo con objetivo; tope de consultas medido).
- *Capturas:* `--url objetivo=/garage/statistics/weekly-goal/`, con y sin objetivo.

**B14.** Datos ficticios (D31). Sin cambios de comportamiento de la app.
- *Cambio:* el seed añade los campos nuevos, las actividades sintéticas de Strava, unas pocas
  salidas de `virtual_ride` y `e_bike_ride` (D31) y el objetivo; modo «completar» idempotente,
  con `--complete --database <nombre>` y la guarda de
  D31 (una función pura; las comprobaciones de hoy, a nivel de módulo, pasan a ejecutarse al
  arrancar el script, no al importarlo, para poder probar la guarda).
- *Pruebas que fallarán antes* (`garage/tests_demo_seed.py`, sin base): la guarda acepta
  `stravagancia_test_demo_051` con los ajustes en `_051`, y se niega con `_047` (con los
  ajustes en `_047`), con `_053`, con `stravagancia_test_demo`, con un nombre distinto del de
  los ajustes y con otros ajustes que `settings_test`.
- *Comprobación:* ejecutarlo sobre la base ficticia de esta copia, dos veces (la segunda no
  cambia nada) y, con la orden de D34 (B18) o una consulta de sólo lectura, contar salidas con
  cada campo, salidas por modalidad (alguna de `virtual_ride` y de `e_bike_ride`) y fuentes
  de Strava del usuario `demo`. Nunca contra las bases de las otras copias.
- *Mutaciones:* quitar la comprobación de la base, la de la lista cerrada y la del usuario
  `demo` (las detectan las negativas).
- *Riesgos:* que `store_activity` necesite la cuenta guardada (D31 dice qué hacer).

**B15.** Pantallas de sensores, potencia y energía.
- *Pruebas que fallarán antes:*
  - `test_sensor_cards_with_coverage`;
  - `test_estimated_power_is_marked_and_explained`;
  - `test_sensor_section_only_with_data` (en pareja: con pulso en una salida, la sección
    sale; sin ningún dato de sensores, potencia ni energía, no);
  - `test_max_power_card_only_when_measured` (en pareja: con una potencia máxima medida, la
    tarjeta sale; con sólo estimadas, no); igual la fila «Potencia normalizada»;
  - `test_energy_total_card_and_its_minimum_note` (D33: «≈», «el total es un mínimo»);
  - `test_an_estimated_maximum_says_the_ride_page_does_not_show_it` (D10);
  - `test_bike_and_item_sensor_details`; `test_max_speed_card_and_energy_row`.
- *Capturas:* `estadisticas`, `bici`, `pieza`.

**B16.** «Esta semana» y el objetivo en el gráfico.
- *Pruebas que fallarán antes:*
  - `test_this_week_with_a_goal` («42», «de 65 km», «64 %», «Quedan 23 km»);
  - `test_this_week_with_rides_without_distance_is_a_minimum` (en pareja): las mismas salidas
    más una sin distancia → «≥ 42», «≥ 64 %», «Quedan como mucho 23 km» y «1 sin distancia:
    los km son un mínimo.»; sin ella, ni «≥» ni «como mucho» ni la nota; con 66 km conocidos
    y una sin distancia, «Objetivo cumplido.» y la nota;
  - `test_rounding_never_says_met_too_early`: 64,96 de 65 → «Quedan 0,1 km», «99 %» y sin
    «Objetivo cumplido»; 65 de 65 → «Objetivo cumplido.» y «100 %»;
  - `test_goal_met_and_past_150_and_200`: 112 % → lleno, sin clase de más; 150 % → `over-150`;
    200 % → `over-200`; el color, siempre el de la marca, nunca `st-due`;
  - `test_without_goal_it_offers_to_define_one` (y los dos enlaces del panel llevan la clase
    de 44 px de alto, D22);
  - `test_weeks_met_count_only_complete_weeks_with_a_goal` (y «sin saber»; las semanas que
    empiezan antes de la primera salida no cuentan, tampoco la que la contiene si la primera
    salida es de un sábado; si es de un lunes a las 00:00, esa semana sí cuenta);
  - `test_the_count_texts_for_one_and_none`: M = 1 → «Semana anterior: …»; M = 0 → ninguna
    línea de recuento;
  - `test_the_first_goal_covers_earlier_weeks`: el primer objetivo, puesto esta semana, da
    «Cumplido en N de las 11 semanas anteriores» y la línea en las doce semanas;
  - `test_the_goal_line_steps_and_a_week_without_goal_has_none`;
  - `test_the_goal_line_only_on_weekly_km` (en pareja: sale por semana en km; no por mes ni
    en desnivel);
  - `test_this_week_shows_in_last_year_too`: en «Año pasado», «Esta semana» cuenta las salidas
    de esta semana; con filtro de bici, no sale;
  - `test_goal_trend_and_current_week_have_distinct_styles` (`.goal`, `.trend` y `.dash`,
    cada uno con su `stroke-dasharray` distinto en `garage.css`, y la leyenda con la muestra
    de cada una).
- *Pruebas que cambian a propósito:* los topes de `test_statistics_query_bound` (B2) y de
  `test_the_weekly_chart_needs_no_monthly_query` (B6) suben en 1, por mes (N₀ → N₀ + 1) y por
  semana, y siguen constantes al crecer salidas, semanas y objetivos
  (`test_statistics_queries_plus_one_and_constant`): desde aquí los objetivos se leen
  siempre, para «Esta semana». Se ven fallar con el código nuevo (una consulta más que el
  tope) antes de subirlos; la de B6 sigue exigiendo menos consultas por semana que por mes.
- *Capturas:* `estadisticas` y `estadisticas-semana`, con y sin objetivo.

**B17.** Documentación (§6.9), la receta de §10 en TESTING.md (con `GARAGE_LOCAL_ENV_FILE`,
§10.1.4) y el comentario de `ENV_FILE` en el ayudante de Strava (sólo el comentario: el
ayudante ya lee esa variable, `garage_local_strava.py:22`).

**B18.** Orden de cobertura de los campos nuevos (D34).
- *Cambio:* `garage_sensor_coverage --owner <id>`, de sólo lectura: por cada campo nuevo y por
  modalidad, «salidas con dato / salidas» y «fuentes de Strava activas con dato / fuentes»;
  al final, el total de salidas y de fuentes de Strava activas del dueño. Nunca valores,
  nombres ni fechas.
- *Pruebas que fallarán antes* (`garage/tests_sensor_coverage.py`):
  - `test_counts_per_field_and_sport`: con salidas sintéticas (pulso en 2 de 3 de `cycling`,
    temperatura en ninguna, una de `virtual_ride`) → las líneas esperadas, «0/3» incluido;
  - `test_prints_no_values_names_or_dates`: la salida no contiene ningún valor, nombre de
    salida ni fecha de las salidas de la prueba;
  - `test_writes_nothing_and_ignores_other_owners`: ninguna escritura capturada; las salidas
    de otro dueño no cuentan; un `--owner` que no existe, error claro;
  - `test_withdrawn_sources_do_not_count`.
- *Mutaciones:* contar fuentes retiradas; contar salidas de otro dueño; imprimir un valor;
  contar un nulo como dato.

---

## 9. Fuera de alcance

- Calorías (después de prod) y pedir el detalle de cada salida pasada (D18).
- Que FIT lea los campos nuevos (D16).
- Potencia y energía estimadas en la ficha de la salida (D11).
- Objetivo mensual o por bici; objetivo en Inicio o en las fichas (D21, D22). El mensual,
  **[052]**: Grafana tenía uno, 260 km por mes, elegido aparte del semanal (§2.2), y con
  garage-051 el gráfico mensual de Garage sigue sin línea de objetivo. No se pregunta ahora:
  el alcance decidido es el semanal.
- Guardar la marca `trainer` de Strava para dejar fuera del ritmo el rodillo que Strava
  guarda como salida normal (D1), salvo que P3 la elija.
- Tendencia en los gráficos de las fichas (D24); más métricas por semana además de km y
  desnivel.
- Máxima cadencia o temperatura; cruzar campos (D8).
- Adaptar el ayudante de Strava real a esta máquina (§1.11).
- Contar «rellenadas» en el trabajo de importación (D17).
- Una potencia normalizada del período (D7) y la energía estimada en la ficha de la salida
  (D10, D11): sólo si el usuario las pide en el repaso.
- Que los campos de hoy dejados vacíos en «Nueva salida manual» dejen de ser un «desconocido
  explícito» (D15), y ocultar el «—» de «km/h media» en la ficha de la salida (D27): son
  comportamientos de pantallas que ya se usan.
- El espacio fino delante del «%» en toda la app (D30).

---

## 10. Lo que queda para el usuario: la descarga real

La IA nunca llama a Strava ni ve sus valores. La descarga la hace el usuario, con sus
credenciales, cuando tenga una base con sus datos:

1. **En el portátil, cuando vuelva** (la base local con sus salidas de Strava, anteriores a la
   `0013`), en este orden. Nada de esto se ha ejecutado; las órdenes exactas se comprueban
   contra `docs/garage-handoff.md` y TESTING.md antes de dárselas, y nunca contra Neon.
   1. **Que el código llegue al portátil.** La rama sólo existe en esta máquina (§1.11): hace
      falta que el usuario **autorice un push** de `garage-051-estadisticas` a `origin` (el
      repositorio es público: revisión de fugas antes, como en cada push; sin fusionar
      nada). En el portátil, desde el checkout principal y sin cambiar su rama ni tocar sus
      cambios locales: `git fetch origin garage-051-estadisticas` y `git worktree add
      --track -b garage-051-estadisticas ../stravagancia-garage-051
      origin/garage-051-estadisticas`.
   2. **Que la base exista.** Si el portátil se reinició, el clúster 55433 y su estado de
      `/private/tmp` ya no están (§1.11). Se recrea como dice `docs/garage-handoff.md`
      («Sesión del 29 oct» y «1 nov ~19:50 UTC»), desde el checkout principal y con el
      `GARAGE_TEST_PYTHON` de la receta: `garage_demo_pg.py start` (clúster vacío) →
      `pg_restore` de la copia más reciente de la demo de la carpeta de copias que nombra ese
      documento («1 nov, tarde»: `garage-demo-2026-11-01-post-strava.dump`, o una posterior
      si la hay), comprobando antes su sha256 con el `.sha256` de al lado → `migrate` (debe
      decir que no hay nada que aplicar). Si el clúster sigue en marcha, este paso se salta.
   3. **Una copia antes de migrar**, la única base con datos reales: `pg_dump -Fc` de
      `stravagancia_test_demo` del clúster 55433, con el `pg_dump` del mismo PostgreSQL y las
      credenciales sintéticas de la demo (`garage_demo_pg.py`, `ENV`), a la misma carpeta de
      copias, como `garage-demo-<fecha>-pre-0013.dump`, con su sha256 al lado (como las del 1
      nov).
   4. **Migrar con el código de la rama**, desde el worktree (`garage_local_strava.py` toma el
      repositorio de su propia ruta y deja pasar `migrate`, §1.11; `garage_demo_pg.py` no
      sirve, porque migraría con el código del checkout principal). El worktree **no tiene
      `.env`** (está sólo en el checkout principal y no se sigue en git). Las claves **no se
      teclean ni se exportan**: el ayudante lee el `.env` que nombra `GARAGE_LOCAL_ENV_FILE`
      (`garage_local_strava.py:22`), sólo sus tres claves de Strava, y no pasa esa variable
      al hijo (no está en `ALLOWED`). En esa shell, desde la raíz del worktree: `export
      GARAGE_LOCAL_ENV_FILE="$PWD/../stravagancia/.env"` (una ruta, no un secreto), junto con
      `GARAGE_TEST_PYTHON` y `GARAGE_STRAVA_USER=maxi`. Después: `python3
      tools/handoff/garage_local_strava.py check` (cada clave, «definida (de .env)»; si dice
      «.env: no existe …», la ruta está mal) y `python3 tools/handoff/garage_local_strava.py
      run migrate garage` (debe aplicar sólo la `0013`).
      - *Por qué no exportarlas:* en zsh, el shell por defecto de macOS, la opción
        `HIST_IGNORE_SPACE` en la que confía TESTING.md (el espacio delante) viene
        desactivada salvo que la configuración la active, y desde aquí no se puede
        comprobar la del usuario; además, lo tecleado queda en el historial visible del
        terminal.
      - *Por qué no un enlace `.env` en el worktree:* `manage.py` usa por defecto
        `strava_app.settings` (`manage.py:20`), que llama a `load_dotenv()`
        (`strava_app/settings.py:12`): con un `.env` en el worktree, un `manage.py migrate`
        sin `--settings` leería las credenciales de Neon desde un árbol que tiene la `0013`.
        `GARAGE_LOCAL_ENV_FILE` no deja ningún `.env` en el worktree.
      - Los pasos 5 a 7 se hacen en esa misma shell: `run` y `serve` no arrancan sin las tres
        claves (`:176-177`). Mientras la base tenga la `0013`, no arrancar contra ella la
      demo 8766 del checkout principal (su código no conoce la `0013`; no se ha probado).
   5. **La descarga**, desde el mismo worktree y la misma shell (con el mismo
      `GARAGE_LOCAL_ENV_FILE`): la receta de TESTING.md «garage-044»: `serve`, «Sincronizar
      ahora» y **una sola vez** «Importar histórico» con la
      fecha de su primera salida o anterior. Si sale el aviso de que ya se importó hace ≤ 7
      días, marcar «Importar de nuevo igualmente». «Continuar importación» hasta
      «completado»; ante un `rate_limited`, esperar 15 minutos. Al terminar, parar `serve`.
   6. **Qué trajo, sin valores:** `python3 tools/handoff/garage_local_strava.py run
      garage_sensor_coverage --owner 2` (D34, B18), y pegarle a la IA la salida. Por cada
      campo nuevo y modalidad trae «salidas con dato / salidas» y «fuentes de Strava activas
      con dato / fuentes». Lo que concluye la IA: un campo con dato en casi todas las fuentes
      de Strava → el listado lo trae; la temperatura (o el pulso, o la cadencia) en 0 fuentes
      cuando el usuario sabe que su aparato la mide → sólo llega con el detalle, y las salidas
      pasadas se quedan sin ella (D18); las estimadas en 0 salidas sin potenciómetro → revisar
      `device_watts` antes de seguir. El usuario no tiene que decir valores, sólo pegar esos
      recuentos.
   7. **Volver atrás, si hace falta:** desde el mismo worktree, `python3
      tools/handoff/garage_local_strava.py run migrate garage 0012` (la `0013` es reversible,
      §6.2: quita las columnas nuevas y la tabla del objetivo, con lo que la descarga trajo en
      ellas; lo de antes queda). Último recurso: clúster nuevo y `pg_restore` de la copia del
      paso 3.
2. **En producción, tras desplegar** (garage-023): no hay nueva descarga. Con el esquema de
   Neon no puede existir ninguna fuente de Strava (§1.11), y la `0010`–`0013` llegan en el
   mismo despliegue, así que la primera «Importar histórico» ya trae los campos nuevos. Las
   salidas nuevas llegan por el aviso (detalle). La misma orden de cobertura, si hace falta.
3. **En esta máquina**: no hay datos reales; nada que descargar.

Lo que comprueba la IA sin ver datos reales: las pruebas con cargas sintéticas con la forma de
los ejemplos oficiales (B11), la orden de cobertura con salidas sintéticas (B18), la demo
ficticia (B14) y, después de la descarga del usuario, sólo los recuentos que él le pegue.

---

## 11. Plan de verificación

1. **Por bloque:** las pruebas nuevas, vistas fallar antes del cambio, y las guardas, vistas
   pasar antes y después (se guarda la salida). Desde la raíz del árbol: `garage-test -m pytest
   -q -p no:cacheprovider <archivos>`, nunca dos `pytest` a la vez. `manage.py check` y
   `makemigrations --check --dry-run`.
2. **Al cerrar cada bloque:** `suite-gate <B·n>` (unos 8 min, en segundo plano), 0 fallos
   frente a la referencia (4103 passed, 720 subtests) y la cifra nueva anotada.
3. **Mutaciones** (una a una, a mano; se anota «detectadas/hechas»):
   - B1: media de medias en la velocidad; contar las de 0 km; contar las de 0 s; % sin el 100;
     subida por hora en segundos; media por salida entre todas las salidas; empate a la más
     reciente; nulo como 0 en el desnivel; devolver 0 en vez de `None` sin datos; la salida de
     la máxima de otra fila; rodillo y e-bike dentro del ritmo; una de las cuatro modalidades
     (por ejemplo `indoor_cycling`) dentro; una modalidad vacía fuera del ritmo; el resumen de
     destino también sin filtro de objeto; `row.ride` en vez de la unión por `ride_id`;
   - B2: ocultar al revés; quitar la nota de cobertura; nota con todas las cifras; enlace a
     otra salida; enseñar el ritmo con filtro; una consulta por cifra; `four` con tres
     tarjetas; sin la nota de rodillo y e-bike; el enlace de la máxima sin los 44 px;
   - B3: la bici con todas las salidas del dueño; la pieza con las salidas de su bici actual;
     enseñar el resumen sin el uso calculado; el desplegable abierto;
   - B4: lunes en UTC; semana desde el domingo; fin incluido; semana vacía desconocida;
     `partial` en la anterior; salidas sin inicio; etiqueta del día en el martes; una consulta
     dentro de la función;
   - B5: con el período en curso; con los anteriores a la primera salida; con los
     desconocidos; con los de `missing` > 0; eje x por orden de los no vacíos; mínimo 3; signo
     del texto; umbral de «estable»; sin cortar en 0; escala sin la referencia; `empty` sin la
     referencia; la causa sin recta cambiada; cambiar la salida sin tendencia; `end > since`
     en vez de `start >= since` (entra el período que contiene la primera salida);
   - B6: chips en «Año pasado»; enlace que pierde `period` o `chart`; chip de período o de
     «Desnivel» que pierde `group`; cabecera «Mes»; `aria-label` «cada mes»; vacío «en estos
     meses» por semana; la serie semanal con una consulta propia (como `monthly_usage`);
     `statistics()` con las salidas filtradas por fecha; llamar a `monthly_usage` también con
     `group=week`; una ficha que no pasa su serie a `_chart.html` (tabla accesible vacía);
   - B7: CHECK de temperatura sin el límite inferior; pulso negativo admitido; sin el CHECK
     del lunes; sin la unicidad;
   - B8: los campos en `RIDE_METRICS`; la temperatura por `exact_usage_value`; estimados
     editables a mano; `_snapshot` sin poner a nulo; los campos en `ItemUsage`;
     `parse_activity` con todas las claves de `SOURCE_FIELDS` (el `KeyError`); los siete en
     medio de `rides.csv`; los siete fuera de `sources.csv`;
   - B9: sin etiqueta; temperatura sin negativos; temperatura sin coma o sin el «−»
     tipográfico; `inputmode="decimal"` en la temperatura; estimados en el formulario o en la
     ficha; guardar como corrección los cinco vacíos al crear; fila de sensores con «—»;
   - B10: sin unidades; sin `weekly_goals`; `weekly_goals` con el objetivo de otro usuario;
     la temperatura negativa sin el apóstrofo en CSV, o con él en el JSON;
   - B11: estimada con `device_watts: true`; medida sin él; clave ausente que borra; nula que
     no borra; `has_heartrate: false` que no borra; `has_heartrate` ausente que borra; topes
     ±1 milésima; 0 de pulso guardado; temperatura negativa desconocida; re-descarga que pisa
     lo corregido; re-descarga que toca la retirada; los topes de D8 en `PLAUSIBLE_MAX`;
   - B12: media simple; contar las salidas sin tiempo; «≈» sin mezcla o con todas; máxima de
     potencia con la estimada; normalizada con la estimada; una NP del período ponderada por
     tiempo; energía total sin las estimadas o sin «≈»; media de la energía sin «≈» con una
     estimada dentro; máxima medida con «≈» porque otra salida es estimada; cobertura mal
     contada; sensores de la pieza con salidas de otra pieza;
   - B13: lunes en UTC; dos filas en una semana; pisar la fila anterior en vez de la de esta
     semana; borrar el historial al quitar; `<` en vez de `≤`; el primer objetivo sin cubrir
     las semanas anteriores; objetivo de otro usuario; `GET` que escribe; los objetivos
     leídos sin `weekly_goals`; quitar sin objetivo que escribe; quitar el primero en su
     semana escribiendo nulo en vez de borrar; no borrar las filas de lunes posteriores;
     `forms.DecimalField` en vez de `DecimalInput` («65,5» no valida y «2.000» son 2 km);
     sin el máximo o sin el límite de un decimal;
   - B14: quitar la guarda de la base; aceptar cualquier sufijo; aceptar un nombre distinto
     del de los ajustes; completar otro usuario que `demo`;
   - B15: «—» en vez de ocultar; sin «≈»; sin la nota de lo estimado; normalizada sin dato
     pintada; energía total sin la nota de mínimo; enlace de la máxima estimada sin su nota;
   - B16: anillo con color de aviso; intensificar al pasar del 100 %; sin `over-150` u
     `over-200`; «Quedan» redondeado al más cercano; porcentaje redondeado al más cercano;
     «cumplido» sin comparar metros exactos; contar la semana en curso; contar semanas sin
     objetivo o anteriores a la primera salida; «sin saber» como no cumplida; texto en plural
     con M = 1; recuento con M = 0; línea en una semana sin objetivo; línea en desnivel;
     «Esta semana» con filtro; una consulta por semana; estilo de la tendencia igual que el del
     objetivo o que el del período en curso; sin «≥» ni «como mucho» con salidas sin
     distancia; «Objetivo cumplido» con salidas sin distancia y la suma conocida sin llegar;
     contar la semana que contiene la primera salida; los enlaces del panel sin los 44 px;
   - B18: ver su bloque.
4. **Revisión:** hasta 3 rondas por bloque, con un revisor sin el contexto de la
   implementación y un caso reproducible por hallazgo (idealmente, una prueba que falle).
5. **CDP y capturas** (demo de esta copia, puerto 8771, usuario `demo`, base ficticia de esta
   copia; `demo-restart` tras cada cambio de código; nunca los puertos 8768, 8769 ni 8770, ni
   sus bases). `demo-restart` no migra: **desde B7**, la base de esta copia se migra una vez
   con el wrapper de esta copia (`garage-demo manage.py migrate garage
   --settings=strava_app.settings_test`, desde la raíz del worktree; B7), antes del siguiente
   `demo-restart`, y nunca otra base:
   - en el gráfico por semana, las flechas recorren las 12 semanas y el aviso dice «16–22 nov
     2026: 42 km · objetivo 140 km» (o el nombre de la semana en curso del día en que se
     compruebe, siempre de lunes a domingo); el foco se ve; objetivo, tendencia y semana en
     curso se distinguen a 320 px;
   - en «Objetivo semanal», un doble clic en «Guardar objetivo» (y otro en «Quitar
     objetivo», con `data-busy`) hace una sola petición, con la petición
     interceptada y fallada en CDP (`Fetch`) para no escribir; después, con escritura (sólo en
     la base ficticia de esta copia), cambiar el objetivo y volver a dejarlo como estaba, y
     decir que la fila de esta semana queda en esa base;
   - el desplegable «Medias, máximos y sensores» abierto por CDP a 320 px: sin desbordes;
   - tamaño táctil, medido por CDP como en F23 de garage-047: los enlaces «Máxima» de la tabla
     «Por salida» y los de «Esta semana» («Cambiar objetivo», «Definir objetivo semanal»)
     miden 44 px de alto o más a 320, 390 y 1280 px;
   - colores forzados (`Emulation.setEmulatedMedia` con `forced-colors: active`, por CDP:
     `capture.mjs` no tiene ese modo): en el gráfico por semana de km con objetivo y
     tendencia, la línea de datos, el período en curso, el objetivo y la tendencia se
     distinguen por su trazo (continua, `3 4`, `6 4` y puntos), con una captura a 320 px;
   - la nota de D1 en «Ritmo» y una ficha de bici sin «Ritmo», con las salidas virtuales y de
     e-bike de la demo (D31);
   - `capture.mjs` con `--out` en la carpeta de capturas de esta copia (por defecto apunta a la
     de garage-050): las 12 pantallas y las de cada bloque (`--url`), a los 6 tamaños y en los
     2 temas; criterio **0 desbordes** (`scrollWidth ≤ clientWidth`) y **0 errores de
     consola** en `report.json`.
6. **No verificable en local**, y se dice así al cerrar: qué trae el listado de Strava en las
   actividades del usuario (§2.3, §10); cómo lo hace ProBikeGarage en lo que «no se sabe»
   (§2.1); la política de Strava sobre pulso y temperatura (D32); el aspecto en un teléfono
   real.

---

## 12. Registro de la crítica

Cada hallazgo se intentó refutar antes de aplicarlo, leyendo el código citado (y, en R1-01,
contando las consultas con una prueba desechable fuera del repositorio; en R1-03, con
`datetime.isocalendar` y `zoneinfo`). Ninguno se pudo refutar. La numeración D y B se mantiene;
se añaden D33, D34 y B18.

**Ronda 2.** Igual: cada hallazgo, leyendo el código citado en `f4dbd01` y, en R2-15, con
`showmigrations garage` (sólo lectura) sobre la base ficticia de esta copia. Ninguno se pudo
refutar; los diecisiete se aplican. Al reproducirlos salieron dos cosas más, del mismo tipo, que
se corrigen con ellos y se anotan en su fila: `test_metric_tuples_split_usage_from_power`
exige `set(PLAUSIBLE_MAX) == NEW_FIELDS` (R2-01, B11), y una fila de un lunes posterior tras un
cambio de zona haría que «Quitar» no quitara nada (R2-04, §6.5). Ninguna D ni B se retira ni
se renumera; ninguna D nueva.

| Ronda | Id | Severidad | Resultado | Motivo (una línea) |
|---|---|---|---|---|
| 1 | R1-01 | importante | aplicado | Medido: un `weekly_usage` como `monthly_usage` son 5 consultas, no 1; la serie semanal y `first_start` salen de las salidas que `statistics()` ya carga (función pura, +0) y los objetivos se leen en su instantánea (+1); B4 prueba 0 consultas; B6, «igual con y sin `group=week`»; B16 sube a propósito el tope a N₀ + 1 (D28, §6.4, §6.5, §6.8). |
| 1 | R1-02 | importante | aplicado | Esas pruebas pasan con el código de hoy; regla común nueva en §8 y cada una reescrita en pareja o movida a *Guardas nuevas* (y lo mismo con dos más que no estaban en la lista: los chips semanales de B6 y `test_usage_and_maintenance_ignore_the_new_fields` de B8). |
| 1 | R1-03 | importante | aplicado | El 17 nov y el 27 oct de 2026 son martes; nombres y etiquetas corregidos a «16–22 nov 2026», «26 oct – 1 nov 2026», «9» y «16», también en la prueba y en la comprobación CDP. |
| 1 | R1-04 | importante | aplicado | D6 oculta la cifra sin datos y la nota nombra sólo las parciales: la pantalla nunca dice «en 0»; nueva orden de sólo lectura `garage_sensor_coverage` (D34, B18) y la salida que espera la IA en §10. |
| 1 | R1-05 | importante | aplicado | Confirmados la rama sin remoto, `REPO` fijo de `garage_demo_pg.py`, el estado en `/private/tmp` y la falta de copia; §10.1 con los siete pasos (push autorizado, worktree, base, copia, migración desde el worktree con las claves exportadas porque allí no hay `.env`, descarga, cobertura y vuelta atrás). |
| 1 | R1-06 | importante | aplicado | El argumento «km entre horas» es falso con el rodillo sin sensor, y los totales cuentan cualquier modalidad; P3 reescrita con las dos caras y la recomendada pasa a «ritmo sin rodillo ni e-bike; objetivo con todas» (D1, §6.5, §7). |
| 1 | R1-07 | importante | aplicado | La media ponderada de las NP no es la NP del conjunto, y lo guardado es la ponderación de Strava; la normalizada sale de las tarjetas y pasa a la tabla «Por salida» con media y máxima (D7, §6.1, §6.7). |
| 1 | R1-08 | importante | aplicado | La energía se suma y ProBikeGarage la da primero; nueva D33, total del período con «≈» y nota de mínimo, con pruebas y mutaciones en B12 y B15. |
| 1 | R1-09 | importante | aplicado | Con «desde esta semana», el primer objetivo dejaba M < 11 durante tres meses; el primero vale también hacia atrás (D21, `goal_of_week`), P2 lo cuenta y D23 define M = 0 y M = 1. |
| 1 | R1-10 | menor | aplicado | `ride_speed` y «km/h media» con «—» ya existen por salida; §1.1 corregido, D2 usa su misma regla, B1 lo prueba y D27 deja la fila de hoy como está (la fila nueva sólo pinta lo que hay). |
| 1 | R1-11 | menor | aplicado | La ficha de la salida no enseña lo estimado; una energía máxima estimada sigue enlazando y lleva la nota «la ficha de la salida no la muestra» (D10, D27, B15). |
| 1 | R1-12 | menor | aplicado | `number()` redondea al más cercano: hecho y porcentaje hacia abajo (`_floor_percent`), «Quedan» hacia arriba (`quantity(up=True)`), y el caso 64,96 de 65 en B16 y §7. |
| 1 | R1-13 | menor | aplicado | Confirmados el vacío fijo en meses, `empty` sin referencia y chips sin `group`; textos por unidad, `empty` con la referencia y todos los chips conservan la vista (D20, D25, B5, B6). |
| 1 | R1-14 | menor | aplicado | Los períodos con `missing` > 0 quedan fuera de la recta y el texto sin recta dice la causa real («Este año» con pocos meses, la primera salida o los incompletos) (D24, §6.6, B5). |
| 1 | R1-15 | menor | aplicado | La regla real es `over_class` (150 % y 200 %, `presentation.py:234-240`, `garage.css:51-52`, notas de garage-050) y la spec de Anillos no tiene D21; el anillo del objetivo usa esos umbrales con la marca (D22, B16). |
| 1 | R1-16 | menor | aplicado | La app usa espacio normal delante del «%» (`presentation.py:152-153`); D30 lo fija y el espacio fino queda fuera (§9). |
| 1 | R1-17 | menor | aplicado | `ExactUsageDecimalField` no lee la coma y `inputmode="decimal"` no tiene menos; la temperatura tiene campo y teclado propios, y «Nueva salida manual» no guarda como corrección los cinco nuevos vacíos (D15, §1.7, B9). |
| 1 | R1-18 | menor | aplicado | La pieza se une en Python por `ride_id` con las salidas ya cargadas, sin `select_related`; el resumen de destino, sólo con filtro de objeto (D28, B1, B12). |
| 1 | R1-19 | menor | aplicado | La `0004` obliga a `source_kind = 'fit'` y sólo la `0010` lo quita: con el esquema de Neon no puede haber fuentes de Strava; «tablas vacías» queda como dato secundario (§1.11, D17, §10.2). |
| 1 | R1-20 | menor | aplicado | `has_heartrate` sale en el listado y en el detalle; `false` borra el pulso, y la cadencia y la temperatura siguen con «ausente = conservar» (D14, §6.3, B11). |
| 1 | R1-21 | menor | aplicado | Aceptar cualquier sufijo dejaba completar `_047` o `_053`; el modo «completar» exige `--database` igual a los ajustes y en una lista cerrada con sólo `_051`, con prueba pura (D31, B14). |
| 1 | R1-22 | menor | aplicado | La página del objetivo sigue `lifespan.html` (`.actionbar` y sección «Quitar» con `data-busy`), la rejilla de tarjetas depende de cuántas salen (640 px con `.card`) y objetivo, tendencia y período en curso tienen estilos distintos (§6.5, §6.7, D25, D26). |
| 2 | R2-01 | importante | aplicado | Reproducido leyendo `strava_sources.py:118-127` y `export.py:30-31`, `:219`: con los siete en `SOURCE_FIELDS`, `parse_activity` da `KeyError` y `rides.csv` gana columnas en medio; B8 cambia también `parse_activity` (sólo las claves leídas, que ya es D14) y las columnas (al final), `tests_elevation_power.py:378-381` y `graph()` de `tests_export.py` (`:65`, con un `WeeklyGoal`) cambian a propósito, y los topes de D8 van fuera de `PLAUSIBLE_MAX` (`tests_elevation_power.py:76`). |
| 2 | R2-02 | importante | aplicado | `HIST_IGNORE_SPACE` viene desactivada en zsh y no se puede comprobar la del usuario; §10.1.4 usa `GARAGE_LOCAL_ENV_FILE` (el ayudante ya la lee, `:22`, y no la pasa al hijo). El enlace `.env` del hallazgo se descarta: `manage.py` usa por defecto `strava_app.settings`, que hace `load_dotenv()`, y daría Neon a un árbol con la `0013`. |
| 2 | R2-03 | importante | aplicado | Garage no guarda `trainer` y FIT da siempre `cycling`; Grafana filtraba por el `type` heredado (dentro el rodillo guardado como «Ride») y no dice por qué. D1, D2, P3, §2.2, §2.3, §3, §7 y B1–B3 dicen lo que de verdad se filtra (por modalidad) y «NO SE SABE» cuántas; P3 ofrece guardar `trainer` como alternativa, sin recomendarla. |
| 2 | R2-04 | menor | aplicado | Poner y quitar el primero en la misma semana dejaba la primera fila nula; al quitar sin filas anteriores se borra la de esta semana (cero filas), y guardar o quitar borra también las de lunes posteriores (cambio de zona); pruebas y mutaciones en B13, frase en P2. |
| 2 | R2-05 | menor | aplicado | Con salidas sin distancia en la semana en curso, «≥ 42», «≥ 64 %», «Quedan como mucho» y la nota de `statistics.html:21`; «Objetivo cumplido» sólo si la suma conocida llega (D22, §6.7, §7, B16). |
| 2 | R2-06 | menor | aplicado | `_chart.html:17` lee `monthly` del contexto y las fichas lo incluyen sin parámetros; B6 pasa la serie y la cabecera en los tres llamadores, con una guarda nueva de la tabla accesible de las fichas y su mutación (D20, §6.6, §6.10, §8). |
| 2 | R2-07 | menor | aplicado | Con el mismo conjunto, 1.400 m / 3,5 h = 400 m/h, no 350; §6.1 da el conjunto de ejemplo y B1 y B2 lo usan en las tres cifras. |
| 2 | R2-08 | menor | aplicado | Comprobado en `maintenance_forms.py:188-211`: el campo es `DecimalInput` y la prueba de B13 va en texto tecleado («2000», «65,5», «1.500,5» bien; «0», «-1», «2000,1», «2.000,1», «65,25» error; «2.000» ambiguo). |
| 2 | R2-09 | menor | aplicado | `csv_cell` (`export.py:194-206`) antepone el apóstrofo a «-3.500»; D29 y `docs/garage-export.md` lo dicen y B10 lo prueba en CSV y JSON. |
| 2 | R2-10 | menor | aplicado | La media de la energía con una estimada dentro lleva «≈» (D10); la prueba de B12 lo dice así y se añade la mutación. |
| 2 | R2-11 | menor | aplicado | `generate_dashboards.py:128-135`: 260 km/mes es «their chosen monthly target», no 4 × 65; §2.2, §3 y D21 corregidos y el objetivo mensual anotado en §9 con [052], sin preguntarlo. |
| 2 | R2-12 | menor | aplicado | `statistics_views.py:81-95` no calcula gráfico en «Personalizado»; D20 lo dice y la prueba en pareja de B6 queda en «Año pasado» frente a los otros tres. |
| 2 | R2-13 | menor | aplicado | B5 no necesita el resumen de B1: B5 pasa a no depender de nada (B1 se hace antes o después) y la cabecera dice que B4–B6 no esperan a ninguna pregunta. |
| 2 | R2-14 | menor | aplicado | Con `group=week` la vista no llama a `monthly_usage` (D28, B6): la prueba exige menos consultas que por mes; `test_statistics_query_bound` pasa a *Guardas nuevas* en B2 y B16 sube los dos topes en 1. |
| 2 | R2-15 | menor | aplicado | `showmigrations` da la `0012` en la base de esta copia y `demo-restart` no migra; B7 y §11.5 dicen quién migra, con qué wrapper y sólo esa base, y D31 y B14 añaden salidas ficticias de `virtual_ride` y `e_bike_ride`. |
| 2 | R2-16 | menor | aplicado | La regla de 44 px (`garage.css:539`) no cubre celdas ni el panel nuevo, y con colores forzados todo es `CanvasText` (`:630-635`); 44 px en esos enlaces, tendencia de puntos (`0 5`) y comprobación por CDP de los dos (D22, D25, §6.7, §11.5, B2, B16). |
| 2 | R2-17 | menor | aplicado | `end > since` dejaba como completo el período que contiene la primera salida; pasa a `start >= since` en D23, D24 y §6.6, con pruebas y mutación en B5 y B16. |

## 13. Implementación (22–23 nov 2026)

Los 18 bloques están cerrados y la verificación final (§11.5) hecha: última entrada de esta
sección. Suite final: 4502 + 728 subcasos, 0 fallos (base: 4103 + 720). Commit y push el
24 nov; nada fusionado.

Escrita al cerrar cada bloque: qué se hizo distinto de lo escrito arriba y por qué. Las
cifras de pruebas son de la suite completa al cerrar el bloque.

### B1 · Ritmo y medias y máximos por salida (22 nov)

Suite 4130 + 720. Mutaciones 39/39 al implementar y 6/6 en la ronda de revisión. Una ronda
de revisión: tres hallazgos menores, ninguno bloqueante.

- **Prueba que cambia a propósito y que §8 no listaba:** `tests_mobile_item.py`,
  `test_statistics_item_filter_gives_the_same_row`. Por D28 sólo la fila filtrada por pieza
  lleva resumen; ahora exige resumen en la filtrada, ninguno en la otra, y el resto de la fila
  idéntico.
- El resumen de una pieza sólo se calcula si su uso está calculado (misma regla que
  `distribution`; §7). Consecuencia para B3: la mutación «enseñar el resumen sin el uso
  calculado» puede ser equivalente en la plantilla.
- La modalidad se compara como en `sports.profile_covers` (sin espacios y en minúsculas).
- `PACE_LEFT_OUT` vive en `services/ride_summary.py`, no en `sports.py`.
- Sin consultas nuevas: 12 sin filtro y 16 con filtro de pieza, constantes al crecer.
- **B1-R1-01, arreglado aparte («B1b»):** `presentation.ride_speed` dividía antes de
  multiplicar con 28 dígitos y, en mitades exactas (18,125 km en 1.800 s = 36,25 km/h), la
  ficha de la salida pintaba «36,2» y el resumen «36,3». D2 promete la misma cifra, así que se
  corrige `ride_speed` (una sola división). Es el único cambio de D27 «no cambia»: la tesela
  «km/h media» de la ficha puede subir una décima en esas mitades, que es el redondeo correcto.
  Pruebas primero (4 en rojo), mutaciones 10/10, ninguna expectativa anterior cambia; pasó la
  suite completa con el cierre de B3.

### B2 · Estadísticas: «Ritmo» y «Por salida» (22 nov)

Suite 4154 + 722. Mutaciones 42/42 al implementar y 17/17 en la ronda de revisión. Una
ronda: dos hallazgos menores (faltaban pruebas de los redondeos de D30; el tiempo medio).

- `statistics_views.py` no cambia: lo que se pinta sale de filtros puros en
  `templatetags/garage_ui.py` (`stats_class`, `pace_cards`, `pace_note`, `per_ride_rows`),
  como `power_figures`, para que B3 reutilice el parcial.
- **Prueba que cambia a propósito y que §8 no listaba:** `TestAnillos.figures`
  (`tests_mobile_stats.py`) exigía un único `div.stats`; ahora mira las teselas de fuera de
  «Ritmo».
- La nota de cobertura cuenta sobre las salidas que entran en «Ritmo», no sobre todas las del
  período (la spec no fijaba el denominador). Con varias cifras parciales: «% de subida en X
  de N salidas; subida por hora en X.».
- Si todas las salidas quedan fuera de «Ritmo», sale la sección sólo con la nota de D1.
- `_ride_summary.html` tiene dos partes (`pace` y `per_ride`); el título lo pone quien incluye.
- Los enlaces de «Máxima» miden 44 px con margen negativo: la fila queda en 45 px.
- El tiempo se trunca al minuto (§6.1 y D30 aclarados arriba; B2-R1-02 refutado con prueba).
- Consultas de la página: 29, constantes («12 meses» y «Todo»).
- **[052]** A 390 px la tesela «de subida · 15 m/km» parte en dos líneas.
- Sin verificar: la nota de D1 en la demo (no hay salidas virtuales ni de e-bike hasta B14).

### B3 · Fichas de bici y de pieza (22 nov)

Suite 4170 + 722 (con B1b dentro). Mutaciones 26/27 al implementar (la que queda es
equivalente, abajo) y 8/8 en la ronda de revisión. Una ronda: un hallazgo menor, visual.

- **«Ritmo» va dentro de la tarjeta de uso**, no como sección propia: las guardas de las fichas
  (`TestSectionsInCards`, `TestColumns`) no admiten otro `h2` ni otra sección con nombre. El
  parcial `_ride_summary.html` (fuera de la lista de archivos de B3) gana el modo
  `nested=True`: un `div.sec` con un `h3` oculto «Ritmo». Estadísticas no lo pasa y no cambia.
- Dentro del desplegable «Medias, máximos y sensores», la tabla lleva su `h3` «Por salida»:
  en B15 los sensores necesitarán su propio nombre en el mismo desplegable.
- **Nota de ámbito de la pieza** (§6.7 no decía dónde): «Salidas mientras estuvo montada o en
  un perfil de uso.» es la primera frase de la nota bajo las teselas, como la de la bici; la
  del desnivel que falta, si toca, sigue en el mismo párrafo. Sale siempre que el uso esté
  calculado, también con 0 salidas (antes ese párrafo sólo salía si faltaba desnivel).
- Orden en la tarjeta de uso de la pieza: teselas, nota de ámbito, nota de lecturas, «Ritmo»
  y el desplegable.
- **Pruebas que cambian a propósito y que §8 no listaba** (`tests_mobile_item.py`):
  `TestActionsInSight.details` y `TestMountTimes.notes` daban por hecho un solo
  `details.more`; ahora eligen el que empieza por «Detalles», como ya hacía
  `TestRetireInSight` en la bici. Pasan igual con el código anterior.
- `item_dashboard` pasa `summary` en el contexto, con la misma clave que la bici.
  `bike_dashboard` calcula el resumen sobre la lista que ya cargaba para `bike_spans` (con
  `sport_type` en su `.only`): «Ritmo», «Por salida» y las teselas cuentan las mismas salidas.
- Mutación equivalente: «enseñar el resumen sin el uso calculado» en la plantilla, porque
  `statistics()` ya devuelve `summary=None` (lo cubre la prueba de B1); quitar las dos
  condiciones a la vez sí se detecta.
- **B3-R1-01, arreglado:** dentro del desplegable la nota quedaba pegada a la tabla (0 px;
  12 px en Estadísticas). Una regla acotada en `garage.css`
  (`details.more > .per-ride + .note`), con dos pruebas.
- Sin consultas nuevas: 34 en la bici y 47 en la pieza (48 con perfil de uso), como antes.
- Sin verificar: la nota de D1 y una bici sin «Ritmo» en la demo (hasta B14 no hay salidas
  virtuales; lo cubren pruebas). Las teselas de la bici salen de un `aggregate` y el resumen
  de la lista: con una sincronización a la vez podrían diferir en una salida por un instante;
  ya era así antes de B3.

### B4 · Semanas (22 nov)

Suite 4197 + 722. Mutaciones 30/30 al implementar y 6/6 en la ronda de revisión. Una ronda:
un hallazgo menor (faltaba una prueba con la semana en curso en domingo; el código estaba bien).

- El módulo es `garage/services/weekly.py`, junto a `monthly.py`; nadie lo llama hasta B6.
- **Fin de la semana en curso:** `at` (§6.4 aclarado arriba). `partial` es «su lunes es el
  lunes actual». Si `at` es justo el lunes a las 00:00, la semana nueva sale vacía y en curso.
  Ojo: `MonthBucket.end` del mes en curso es el límite del mes siguiente, así que `end` no
  significa lo mismo en las dos series.
- `start` y `end` se guardan como instantes en UTC y `monday` como fecha local: así nunca se
  comparan relojes de pared.
- Errores con `InventoryWriteError`, como `monthly_usage`: `weeks` fuera de 1–60, booleano o
  no entero; métrica distinta de distancia o desnivel; `at` sin zona. `tz` admite un
  `ZoneInfo` o el nombre de la zona.
- Pruebas de más: lunes 00:30 en Madrid, duplicados, la serie de desnivel, `at` en la
  medianoche del lunes, 1 y 60 semanas, y domingo (B4-R1-01) con una semana normal y la de
  169 h.
- **Para B16:** «la semana acaba el domingo 22» sale de `monday + 6 días`, no de `end`; y
  `WeekBucket` no cuenta salidas, así que «42 km esta semana · 3 salidas» (D22) las contará
  aparte.
- Sin verificar: zonas cuyo cambio de hora cae en la medianoche de un lunes (se resuelve como
  en `monthly_usage`, sin prueba; en Madrid no puede pasar). Sin prueba de rendimiento: el
  coste es salidas × semanas.

### B5 · Tendencia (22 nov)

Suite 4233 + 722. Mutaciones 42/42 al implementar (tres sobrevivieron al principio y cada una
dio una prueba) y 9/9 en la revisión. Dos rondas: un hallazgo importante en la primera,
ninguno en la segunda.

- `charts.trend(buckets, *, since)` devuelve un objeto `Trend` (pendiente, ordenada, primer y
  último punto, causa); sin línea, la pendiente es `None` y la causa es `periods`,
  `first_ride` o `missing`, en el orden de D24.
- **La leyenda va en `_chart.html`**, no en `statistics.html`: un `p.note.chart-key` tras el
  gráfico («Tendencia: sube 7 km por mes» o «Sin tendencia: …»). Sólo sale si se pasa una
  tendencia, así que las fichas no cambian.
- Textos que la spec no fijaba: «4 semanas completas» y «en demasiadas semanas» (concordancia
  de D24 para semanas); con línea y pendiente 0, «Tendencia: estable».
- Sin color nuevo: la tendencia usa `--ink-2` (ya comprobado a 4,5:1 y con colores forzados);
  trazo de 1,5 px, puntos (`0 5`) y extremos redondos. La tabla de contraste no cambia.
- `line_chart` gana `per` y `measure` para las palabras de la tendencia, y `reference` sólo
  para la escala y para `empty`. **La línea del objetivo se pinta en B16.**
- En un gráfico vacío (todo a 0 y sin referencia) no se pinta tendencia.
- La guarda de identidad guarda los campos de `LineChart` de antes del cambio para los cinco
  juegos de datos de `TestChart` y uno de desnivel, y el SVG de un caso.
- **B5-R1-01, arreglado:** con referencia, `line_chart` reventaba si todos los períodos eran
  desconocidos y decía «Máximo … con 0 km» si todos eran 0. Latente hasta B16, que pasa el
  objetivo como referencia. Ahora hay etiquetas de valor y frase del máximo sólo si algún valor
  conocido pasa de 0; sin referencia, nada cambia.
- **[052]** Por encima de unos 460 px el gráfico va centrado y la leyenda, a la izquierda. En
  el tema oscuro la tendencia y la línea de datos tienen casi la misma luminancia: se
  distinguen por el trazo y el tono, que es lo que pide D25.
- Sin verificar: colores forzados por CDP (§11.5 lo pide para el gráfico semanal con objetivo,
  B16).

### B6 · Gráfico por semana (22 nov)

Suite 4254 + 722. Mutaciones 42/42. Una ronda: un hallazgo menor, arreglado aparte («B6b»).

- Las pruebas van en un archivo nuevo, `garage/tests_weekly_chart.py`.
- `_chart.html` recibe `buckets` y `head` de quien lo incluye; el final del `aria-label`
  («cada semana» / «cada mes») sale de `head`. `LineChart` no gana campos: la guarda de
  identidad de B5 lo impide.
- La vista pasa `series` a la plantilla en vez de `monthly`; las fichas siguen con `monthly`.
- Textos que la spec no fijaba: `aria-label="Agrupar"` en los chips «Por mes · Por semana»;
  «Qué se suma por semana»; la nota de desnivel «N salidas de estas semanas no registran
  desnivel: …»; los títulos de la tabla accesible «Km por semana» y «Desnivel por semana (m)».
- Cualquier valor de `group` que no sea `week` es «por mes».
- La prueba de consultas es más estricta que la de la spec: por semana = por mes menos las de
  `monthly_usage`, medidas en la propia prueba (29 → 24).
- Pruebas de más: la zona de quien mira decide la semana (Madrid y Buenos Aires un lunes a
  las 00:30), la tendencia por semana, la nota de desnivel sólo con las salidas de las 12
  semanas.
- **[052]** Los chips «Km · Desnivel» y «Por mes · Por semana» van en dos filas, también en
  escritorio. A 320 px, si el máximo cae en el primer punto, su cifra queda pegada a la
  etiqueta superior del eje. En los extremos, la burbuja tapa la cifra de la semana en curso
  (igual que por mes).
- Sin verificar: zonas cuyo cambio de hora cae en la medianoche de un lunes (heredado de B4).

### B6b · Arreglo aparte tras B6 (22 nov)

Mutaciones 16/16. Sin migración.

- **B6-R1-01:** pasar por «Año pasado» perdía la vista por semana, aunque conservaba
  «Desnivel». D20 era ambigua («si está puesta») y queda aclarada arriba: la vista calcula lo
  pedido (`asked_group`) aparte de lo que se ve (`group`); los chips de período y los de «Km ·
  Desnivel» llevan lo pedido. Consecuencia: en «Personalizado», un `group=week` escrito a mano
  en la URL también se conserva en sus chips, como ya pasaba con `chart`.
- **Prueba que cambia a propósito:** `tests_weekly_chart.py`,
  `test_weekly_chips_only_for_periods_that_end_now`: los chips de «Año pasado» con
  `?group=week` ya no son idénticos a los de sin él; difieren sólo en `&group=week` (seis
  veces).
- Dos renders directos de `_chart.html` en `tests_trend.py` seguían pasando `monthly`: ahora
  pasan `buckets` y `head`, y comprueban la tabla accesible.
- **Cálculo exacto de la tendencia (D24):** bajar la precisión a 6 dígitos sobrevivía a todas
  las pruebas (visto en la revisión de B5). Tres pruebas nuevas con metros no redondos cuya
  pendiente cae justo en medio km. La precisión por defecto de Python (28) da lo mismo que 50
  con datos reales: es una mutación equivalente.
- Sin cambiar: el formulario de «Personalizado» no lleva ni `chart` ni `group`, así que al
  filtrar y volver se vuelve a Km y por mes (ya era así con `chart`).

### B7 · Migración `0013` (22 nov)

Suite 4263 + 722. Mutaciones 22/23 (la que sobrevive es equivalente) y 4/4 en la ronda. Una
ronda: dos hallazgos menores, uno arreglado con pruebas y otro aceptado.

- La migración se llama `0013_sensors_and_weekly_goal`: crea `WeeklyGoal` y sólo añade (14
  columnas nulas sin valor por defecto, sus 14 CHECK y los tres de `WeeklyGoal`). Ningún
  `AlterField`; `0001`–`0012` no cambian. Las pruebas la aplican y la deshacen.
- El lunes de `valid_from` es un CHECK de la base (`EXTRACT(ISODOW …) = 1`), no una regla
  sólo de Python.
- `WeeklyGoal` ordena por (`valid_from`, `id`), con el desempate que usa el resto del
  repositorio, y tiene su propio `__str__` (el heredado lee un `name` que este modelo no
  tiene).
- Prueba de más: `full_clean()` del modelo rechaza lo mismo que la base (un martes, un
  domingo, menos de 1 km, más de 2.000 km, un lunes repetido).
- **Mutación equivalente:** quitar la rama `distance_m IS NULL OR` del CHECK de la distancia.
  En PostgreSQL un CHECK que da nulo pasa, y Django lo trata igual.
- **B7-R1-01 (arreglado, sólo pruebas):** nada fijaba que `valid_from` es obligatorio; con
  un nulo no saltan ni el CHECK del lunes ni la unicidad. Dos pruebas: la base rechaza el
  nulo y `full_clean()` también.
- **B7-R1-02 (aceptado):** cada CHECK nuevo cuesta 3 consultas en cada validación completa
  de una salida o de una fuente. Salida manual, de 51 a 72 consultas; corrección, de 50 a
  71; sesión FIT nueva, de 129 a 192 (un paso de 20 sesiones, unas 1.260 más). La
  sincronización de Strava no cambia: valida por la vía de lotes. La spec no fija ningún
  presupuesto de escritura y la `0012` ya seguía este patrón. **[023]** Medirlo contra la
  base de producción al desplegar, junto con la latencia de posponer en bloque.
- **Para B13:** `WeeklyGoal` no está en la lista de modelos de `ownership.scoped_inventory`
  / `get_inventory`; hay que añadirlo si el servicio usa esos helpers.
- Observaciones de la revisión que se quedan como están: `repr()` de un objetivo sin
  `valid_from` falla (igual que `ServiceEvent`); nada fija el ancho de las columnas nuevas
  (`max_digits`), igual que en las antiguas.
- La base ficticia de 8771 quedó en la `0013` (se deshace con `migrate garage 0012` y el
  mismo wrapper); las de Anillos, 047 y 053 siguen en la `0012`.
- Sin verificar: la migración sobre una base con datos reales.

### B8 · Campos nuevos en el dominio (22 nov)

Suite 4275 + 722. Mutaciones 30/30 y 6/6 en la ronda. Una ronda: un hallazgo menor,
arreglado. Sin migración.

- Además de las tres tuplas de D13, `ride_values.py` gana `STATISTICS_METRICS` (las siete,
  en el orden de §6.2), `DECIMAL_FIELDS` (todas las decimales), `MANUAL_FIELDS` (lo que se
  puede corregir a mano: todo menos las dos estimadas) y `exact_ride_value(campo, valor)`,
  que elige el validador: la temperatura va a `validators.exact_temperature_value` y el
  resto a `exact_usage_value`.
- La temperatura «-0» se guarda como «0.000»: si no, la exportación le pondría el apóstrofo
  de protección a un cero.
- `parse_activity` devuelve sólo las claves que ha leído (D14): una lectura sin las claves
  nuevas ni las compara ni las borra. Las claves nuevas de Strava se leen en B11.
- Las siete columnas van al final de `rides.csv` (27 columnas) y de `sources.csv`.
- **Prueba que cambia a propósito:** `tests_elevation_power.py`, la de las columnas de la
  exportación: las 20 primeras de `rides.csv` siguen igual y ahora exige las 27.
- Pruebas de más: el contrato de D13 (las siete son campos de fuente pero no medidas de
  uso), D14 al guardar, y que `clean()` las valida aunque un formulario las excluya.
- La guarda «el uso y el mantenimiento no las leen» escribe las siete con el ORM y compara
  filas enteras de `ItemUsage`, lo que vence y el desgaste: pasa antes y después.
- **B8-R1-01 (arreglado):** una instantánea de FIT podía traer las dos estimadas y dejarlas
  con procedencia «fit». Ahora `_snapshot` las rechaza (D9: sólo las rellena Strava), por
  presencia de la clave, también con valor nulo. El lector FIT nunca las envía, así que
  ningún camino real cambia.
- Sin cambiar: `clear_manual_corrections` admite el nombre de una estimada y no hace nada,
  porque no puede existir esa corrección.
- **Para B9:** `history_forms` ofrece los campos de `RIDE_FIELDS` que tienen etiqueta en
  `FIELD_LABELS`; las nuevas aún no la tienen, así que el formulario no las ofrece. «Unir
  con…» mostraría la clave cruda de una corrección de sensor; hasta B9 esa corrección sólo
  se puede hacer por el servicio, no por la interfaz.
- Sin consultas nuevas: nada lee todavía los campos nuevos en las pantallas.
- Sin verificar: Strava real (B11).

### B9 · Corrección a mano y ficha de la salida (22–23 nov)

Suite 4286 + 726. Mutaciones 30/31 (la que sobrevive es equivalente) y 6/6 en la ronda. Una
ronda: dos hallazgos menores, arreglados. Sin migración ni consultas nuevas.

- «Corregir salida» y «Nueva salida manual» ofrecen los cinco medidos con las etiquetas de
  D15; las dos estimadas no salen en ningún formulario ni en la ficha.
- El campo de la temperatura (`TemperatureInput`) vive en `history_forms.py`, no en
  `forms.py` como decía §8: `forms.py` no puede importar `DecimalInput` (importación
  circular con `maintenance_forms.py`). Su caja es de texto y sin `inputmode`, para que el
  teléfono dé un teclado con signo menos.
- **B9-R1-01 (arreglado):** la temperatura rechazaba «21.500» y «-3.500» por «¿Miles o
  decimales?», y el aviso proponía un valor fuera de rango. Dentro de ±100 un punto nunca
  separa miles: ahora un punto ante tres cifras es decimal en este campo.
  `DecimalInput` gana el atributo `dot_may_group_thousands` (por defecto, como antes) y la
  temperatura lo apaga; el resto de los campos sigue rechazando «3.000», también el
  objetivo semanal de B13. **Prueba que cambia a propósito:**
  `test_the_temperature_field_accepts_negatives_and_a_comma` ya no espera ese rechazo.
- Texto nuevo que la spec no fijaba: el error de rango, «Escribe una temperatura de -100 a
  100 °C.» (en `SPANISH`, `maintenance_forms.py`).
- **Texto que cambia en campos de antes:** «Acción para …» ponía toda la etiqueta en
  minúsculas y dejaba «(°c)». Ahora sólo baja la primera letra, así que también cambian
  «potencia media (w)» → «(W)», las otras dos potencias y «energía (kj)» → «(kJ)».
  Ninguna prueba fijaba los textos viejos.
- La ficha de la salida pinta los sensores en filas de hasta cuatro (D26), no en «una fila»
  como dice §6.7: con los cinco salen 4 + 1. Cada fila es un grupo con
  `aria-label="Velocidad máxima y sensores"`; con cinco, dos grupos con el mismo nombre.
  Precisión como en §6.1: km/h máxima y °C con un decimal, ppm y rpm enteros; un 0 conocido
  se pinta. La tarjeta «km/h media» con «—» no cambia.
- Dos filtros de plantilla nuevos en `garage_ui.py`: `sensor_figures` y `tile_rows`.
- `FORM_FIELDS` sale de `MANUAL_FIELDS`, como segunda guarda: una etiqueta sola nunca
  ofrece una estimada. De ahí la mutación equivalente.
- **B9-R1-02 (arreglado):** el comentario de `RideValues` decía que las estimadas salen en
  la ficha de la salida; ahora dice lo que manda D11.
- Pruebas de más: los cuatro sensores rechazan negativos; una corrección escrita se guarda
  exacta, se enseña y se reenvía sin cambios; «Unir con…» nombra la corrección de un sensor
  en español; dos casos nuevos en el barrido de `tests_spanish_forms.py`.
- **[052]** La ayuda de la temperatura es la de las demás medidas y no dice que admite
  negativos ni su rango. «Corregir salida» ya tiene diecinueve pares de «Acción para …» y
  valor: es un formulario muy largo en el móvil. A 320 px el desplegable «Mantener valor y
  procedencia» se corta (ya pasaba con los campos de antes).
- Sin verificar: la ficha de una salida con sensores en el navegador (la demo no tiene
  ninguna hasta B14), el teclado de un teléfono real y cómo anuncia un lector de pantalla
  los dos grupos con el mismo nombre.

### B10 · Exportación (23 nov)

Suite 4290 + 726. Mutaciones 13/13. Una ronda sin hallazgos. Sin migración.

- `TABLES` acaba en `weekly_goals` (`valid_from`, `distance_m`), filtrada por dueño como
  las demás; `units` gana las siete unidades de D29.
- Dos de las cuatro «pruebas que fallarán antes» ya pasaban, porque B8 trajo las columnas y
  `csv_cell` ya ponía el apóstrofo: la estimada en su columna y la temperatura negativa en
  CSV y JSON. Quedan como guardas nuevas.
- **Prueba que cambia a propósito y la spec no listaba:**
  `test_query_budget_no_writes_or_n_plus_one` pasa de 22 a 23 consultas como máximo (una por
  tabla, y ahora hay 18). No crece con los datos.
- `graph()` pone su objetivo en el lunes siguiente al último del dueño, porque una prueba la
  llama dos veces y el par dueño + lunes es único.
- De más: toda decimal de `DECIMAL_FIELDS` tiene unidad, y la potencia y la energía medidas
  conservan las suyas.
- **Para B17:** la entradilla de Exportar no nombra el objetivo semanal ni el pulso;
  `valid_from` es un lunes de calendario local aunque la página dice «las fechas se expresan
  en UTC» (ya pasaba con `acquired_on`); la entradilla de Strava dice «nada de … datos de
  salud» y B11 empieza a leer el pulso.
- En la demo, `weekly_goals` sale la última y vacía (los objetivos ficticios llegan en B14).
- Incidencia de herramientas: el primer cierre respondió con la suite al 6 % y el harness la
  mató; la segunda suite terminó bien. Las instrucciones del cierre ya dicen que hay que
  esperar el aviso de fin.
- Sin verificar: datos reales y estimaciones reales de Strava.

### B11 · Strava lee los campos nuevos (23 nov)

Suite 4305 + 726. Mutaciones 34/34 y 7/7 en la ronda. Una ronda: un hallazgo menor,
arreglado. Sin migración, sin consultas nuevas, sin textos de interfaz. Ninguna llamada
HTTP: cargas sintéticas con las claves de los ejemplos oficiales del listado y del detalle.

- §6.3 decía «`OBSERVED` crece». Las siete van en un mapa propio, `STATISTICS_OBSERVED`
  (mismos pares campo → clave): las de `OBSERVED` siguen la regla de siempre (clave ausente
  = desconocido) y las siete siguen D14 (sólo cuando llega su clave).
- Los topes de D8 van en `ride_values.PLAUSIBLE_RANGE`, con mínimo y máximo, y la función
  `plausible_statistic`. El rango es (mín, máx]; el de la temperatura, cerrado por los dos
  lados: −50 y 0 °C son lecturas. `PLAUSIBLE_MAX` no cambia. Los topes son sólo para lo que
  trae Strava: una corrección a mano de 300 ppm o −75 °C se queda.
- `has_heartrate` borra el pulso sólo cuando es el `false` de JSON; una cadena «false»,
  nulo, 0, `true` o la clave ausente siguen la regla general.
- **B11-R1-01 (arreglado):** con potenciómetro (`device_watts: true`), una estimación
  antigua sobrevivía si no llegaban `average_watts` o `kilojoules`. Ahora, con
  potenciómetro, las dos estimadas van siempre a nulo en la observación, lleguen o no sus
  claves (D9), igual que la excepción de `has_heartrate: false`. La frase de D14 «las
  estimadas vienen si vienen sus claves» vale sólo sin potenciómetro.
- **Prueba que cambia a propósito** (la que §8 anunciaba):
  `test_observation_is_minimal_exact_and_honest` ahora espera el pulso medio; el mapa sigue
  sin guardarse.
- Pruebas de más: la temperatura negativa se lee exacta; un valor inexacto o de otro tipo
  queda desconocido pero presente; un potenciómetro convierte la estimada en medida y al
  revés; los topes no tocan lo corregido a mano.
- **[052]** Sin potenciómetro, D14 también conserva una estimada cuando su clave deja de
  llegar. Si Strava dejara de estimar la potencia de una actividad ya guardada (por
  ejemplo, al pasarla a e-bike), la estimación antigua se quedaría. Sin comprobar contra
  Strava real.
- La procedencia de un campo que se conserva toma la fecha de la última lectura de la
  fuente, aunque esa lectura no trajera su clave: es la marca por fuente de siempre.
- **Para B17:** la entradilla de la página de Strava dice «nada de GPS, mapas ni datos de
  salud» y ya se guarda el pulso.
- Sin verificar: Strava real. Nadie sabe aún qué trae el listado del usuario: si hay pulso,
  cadencia o temperatura, si un sensor que falta llega como clave ausente o como nulo, ni
  qué llega en actividades manuales, de rodillo o de e-bike.

### B12 · Cálculo de sensores, potencia y energía (23 nov)

Suite 4324 + 726. Mutaciones 41/41 y 4/4 en la ronda. Una ronda: un hallazgo menor,
arreglado sólo con pruebas. Sin migración ni consultas nuevas. Sólo cálculo: ninguna
plantilla cambia (las pantallas son B15).

- Forma de los datos, que la spec no fijaba. `RideSummary` gana `heart_rate`, `cadence`,
  `temperature`, `power`, `max_speed` (en km/h), `max_heart_rate`, `max_power`,
  `energy_total`, `energy` y `normalized_power` (estas dos, por salida). `Figure` gana
  `estimated`: cuántas de sus salidas usaron la estimada («≈» si es más de 0). `PerRide`
  gana `estimated` (para la media) y `maximum_estimated` (para la máxima).
- «Con el dato» es «no nulo»: una potencia o energía medida igual a 0 cuenta como medida y
  gana a la estimada, y un 0 conocido cuenta como máxima. Sólo puede llegar corregido a
  mano, porque Strava lee el 0 como desconocido (D8).
- `views.py` sólo cambia el `.only(...)` de `bike_dashboard`. La pieza no necesita nada: su
  resumen viene de `statistics()`, que une por `ride_id` las salidas ya cargadas. Los campos
  entran en los `.only` como `*POWER_METRICS, *STATISTICS_METRICS`.
- La guarda de 300 salidas × 20 objetos va en `tests_ride_summary.py`, no en
  `tests_usage_query_budget.py`. Consultas medidas antes y después, idénticas:
  `statistics()` 12 sin filtro y 14 con pieza; bici 28 y pieza 41 en ese montaje.
- **B12-R1-01 (arreglado, sólo pruebas):** la comprobación de 50 dígitos de las medias
  ponderadas no podía fallar: sus valores daban lo mismo con un `float`. Ahora usa medias
  que un `float` no guarda (422/3 y tiempos con decimales), y dos pruebas nuevas: 0,1 y
  0,2 °C dan 0,15, que se pinta «0,2»; y la media por salida de la energía y de la potencia
  normalizada conserva los 50 dígitos.
- **Para B15:**
  - la cobertura de la velocidad máxima se cuenta sobre las salidas de «Ritmo»: su nota
    usa `summary.rides - summary.pace_left_out`, como la de B2;
  - `energy_total.rides < summary.rides` es el caso «el total es un mínimo» (D33);
  - `estimated > 0` lleva «≈» en la potencia media, la energía total y su media por
    salida; `maximum_estimated`, en la máxima;
  - una temperatura media negativa muy pequeña (−0,04) se pintaría «-0,0» con un decimal:
    hay que decidir cómo pintarla (D30).
- Las estimadas que ahora carga la ficha de bici no llegan al mantenimiento: lo que vence
  sólo lee km, tiempo, salidas y desnivel.
- Sin verificar: datos reales, estimaciones reales de Strava y cómo se ve en pantalla (B15).

### B13 · Objetivo semanal: servicio y página (23 nov)

Suite 4374 + 726. Mutaciones 45/45; la revisión hizo 41 propias (38 detectadas, 1
equivalente, 2 supervivientes, que son B13-R1-02) y la ronda 12/12. Una ronda: dos
hallazgos menores, arreglados. Sin migración.

- Archivos: `services/goals.py` (nuevo), `services/statistics.py`, `services/weekly.py`,
  `statistics_forms.py`, `statistics_views.py`, `urls.py`, `weekly_goal.html` (nuevo) y
  `tests_weekly_goal.py` (nuevo, 50 pruebas). La página está en
  `statistics/weekly-goal/` (`statistics-goal`).
- Fuera de la lista del bloque: `current_monday(at, zone)` en `services/weekly.py`, para
  no repetir el cálculo del lunes. `weekly_buckets` lo usa; su comportamiento no cambia.
- El servicio recibe metros: `set_weekly_goal(actor, distance_m, *, tz, at=None)`. La vista
  pasa los km a metros. Admite `Decimal` o entero; un `float` o un booleano se rechazan.
  `None` quita el objetivo desde esta semana.
- «Nunca en el futuro»: un `at` posterior a ahora se rechaza. «Ahora» se lee después del
  bloqueo del dueño. La vista nunca pasa `at`.
- `statistics(..., weekly_goals=True)` suma una consulta y deja las filas del dueño en
  `StatisticsReport.weekly_goals`, ordenadas por lunes. Sin pedirlo vale `None`, no una
  tupla vacía: quien olvide pedirlo falla en vez de pintar «sin objetivo». Estadísticas
  todavía no lo pide (es B16), así que sus presupuestos de consultas no cambian.
- `goal_of_week(goals, monday)` es la función pura que da el objetivo de una semana: la
  fila más reciente con lunes ≤ el pedido; si no hay ninguna, la primera (el primer objetivo
  vale hacia atrás, P2).
- La página del objetivo hace 7 consultas, las mismas con 1 fila que con 20.
- El campo es `GoalKmInput`, una subclase de `DecimalInput` que junta el rango y los
  decimales en el único mensaje de §6.5: «0,25» falla una vez, no dos. «2.000» sigue
  siendo ambiguo («¿Miles o decimales?»), como pide §6.5.
- `WeeklyGoal` no entra en `ownership.scoped_inventory` ni en `get_inventory`: el servicio
  filtra por el dueño bloqueado, como `services/statistics.py`.
- Quitar el primer objetivo en su misma semana borra la fila en vez de dejarla nula: así
  el siguiente primer objetivo vuelve a valer hacia atrás.
- **B13-R1-01 (arreglado; regla nueva respecto a §6.5).** §6.5 manda borrar las filas con
  lunes posterior al de esta semana porque «sólo existen tras un cambio de zona». Con un
  `at` pasado esa premisa no se cumple y el servicio borraba semanas de historial. Ahora:
  - sólo se borra la fila del lunes siguiente (una zona mueve el lunes una semana como
    mucho);
  - si hay una fila más de una semana por delante y guardar cambiaría algo, el servicio
    lo rechaza («Ya hay un objetivo desde una semana posterior; el historial no se
    reescribe.») y no escribe nada;
  - antes de rechazar mira si el objetivo pedido ya vale esa semana: repetir la misma
    historia no escribe nada.
  La página no ve nunca ese rechazo, porque guarda siempre «ahora».
- **B13-R1-02 (arreglado, sólo pruebas):** ninguna prueba hacía un GET con los campos del
  POST (`?action=remove`, `?km=80`). El código era correcto; ahora hay prueba.
- **[052]:**
  - «65,50» se rechaza: el cero final cuenta como segundo decimal;
  - a 320 px «Guardar objetivo» ocupa dos líneas;
  - «Cancelar» y el aviso tras guardar vuelven a Estadísticas sin el período ni la vista
    (mes o semana) que se estaba mirando;
  - la página no tiene entradilla: sólo el título, el campo con su ayuda y «Quitar».
- **Para B16:** Estadísticas no enlaza aún la página («Definir objetivo semanal» y
  «Cambiar objetivo» son de B16). Hasta entonces sólo se llega por la dirección.
- Visto en la comprobación con CDP, y anterior a B13: si el envío falla por red, el botón
  se queda en «Guardando…» hasta recargar. Pasa igual en «Vida útil».
- Sin verificar: teléfono real; zonas cuyo cambio de hora cae en la medianoche del lunes.
  Las pruebas usan fechas de marzo a septiembre de 2026, que tienen que ser pasadas.

### B14 · Datos ficticios de la demo (23 nov)

Suite 4408 + 726. Mutaciones 51/52 (la que sobrevive es equivalente); la revisión hizo 32
propias (28 detectadas, 2 equivalentes, 2 supervivientes, que son R1-02 y R1-03) y la
ronda 9/9. Una ronda: tres hallazgos menores, arreglados. Sin migración. Sólo cambian
`tools/garage_demo_seed.py` y `garage/tests_demo_seed.py` (nuevo, 34 pruebas).

- La guarda es una función pura, `refusal(...)`, y se ejecuta al arrancar el script
  (`main`), no al importarlo. El seed completo sigue igual: `settings_test` y exactamente
  `stravagancia_test_demo`. El modo nuevo, `--complete --database <base>`, exige que la
  base sea la de los ajustes y que esté en una lista cerrada, que sólo tiene
  `stravagancia_test_demo_051`.
- «Completar» sólo toca al usuario `demo` y sólo lo que le falta. Una segunda pasada no
  escribe nada (comprobado con una huella sha256 de todas las filas, antes y después).
  - Sensores sólo en salidas con inicio manual. Un valor que venga de un archivo, o
    corregido a mano (también a vacío), no se pisa.
  - El pulso entra siempre como pareja (medio y máximo) y sólo en los últimos 120 días.
  - Seis salidas que «Ritmo» deja fuera: cuatro `virtual_ride` (tres en una bici nueva,
    «Rodillo», y una en Carretera) y dos `e_bike_ride` en Gravel. Sólo se crean si la
    demo no tiene ninguna.
  - Quince actividades sintéticas de Strava, unidas a las quince salidas de gravel más
    recientes por inicio y distancia. Llevan `device_watts: false`, potencia y energía
    estimadas, y nada de pulso, cadencia ni bici de Strava. No se guarda ninguna cuenta
    de Strava. Si una no se une a su salida, se deshace todo.
  - Dos objetivos, sólo si la demo no tiene ninguno: 120 km desde hace diez semanas y
    140 km desde hace cuatro.
- El seed completo añade estos datos por el mismo camino (`complete_user`), no al crear
  las salidas. Un solo camino de código; una prueba comprueba que el resultado es el
  mismo.
- La velocidad máxima va en décimas de km/h para que la demo enseñe «54,7 km/h máxima».
- El rodillo no lleva potencia medida (D31 no la pide).
- **B14-R1-01 (arreglado):** cerca de la medianoche de un lunes, con un cambio de hora por
  medio, el escalón del objetivo caía una semana antes o después. Ahora se calcula por
  calendario: el lunes de esta semana menos diez y menos cuatro semanas, a mediodía.
- **B14-R1-02 y R1-03 (arreglados, sólo pruebas):** faltaban la prueba de que «completar»
  no coge al primer usuario cuando no es `demo`, y la de que sin la bici Carretera se
  niega limpiamente en vez de fallar con un `KeyError`.
- Estado de la base ficticia de esta copia (`stravagancia_test_demo_051`) tras ejecutarlo:
  86 salidas (80 de ciclismo, 4 virtuales, 2 de e-bike); velocidad máxima y temperatura en
  85, pulso en 40, cadencia en 43, estimadas en 15; 3 temperaturas bajo cero; 15 fuentes
  de Strava y 1 FIT; objetivos de 120 km desde el 14 sep y de 140 km desde el 26 oct; tres
  bicis. El uso se recalculó: la cadena pasa del 96 % al 97 % de su umbral, sigue en
  «Revisar». Las otras bases de demo no se tocaron: siguen en la 0012.
- Capturas (36, sin desbordes ni errores): la revisión de «Puerto corto» pinta los cinco
  sensores (54,7 km/h máxima, 137 y 170 ppm, 84 rpm, 7,5 °C); Estadísticas pinta la nota
  de D1 («6 salidas de rodillo o e-bike (por su modalidad) no cuentan aquí.»); la bici
  Rodillo no tiene tarjetas de «Ritmo», sólo la nota.
- **[052]:** una temperatura de 6,0 °C se pinta «6», como el resto de cifras (B9). En la
  demo, la página de Strava dice «Todavía sin sincronizar» junto a «15 salidas con datos
  de Strava»: sólo pasa con estos datos ficticios, que no guardan cuenta.
- **Para B16:** la semana en curso de la demo (desde el lunes 23 nov) tiene 0 km; la
  anterior, 70 km. El ejemplo «42 km esta semana» de §11.5 no se cumple sin una salida
  nueva.
- **Para B17:** el comentario del seed «so the demo's Strava page stays as it was» no es
  exacto: el contador pasa de 0 a 15.
- Sin verificar: el seed completo contra `stravagancia_test_demo` (prohibido tocarla; sólo
  corrió en la base de pruebas); cuántas temperaturas quedan bajo cero en un seed nuevo
  (depende de la fecha); Strava real.

### B15 · Pantallas de sensores, potencia y energía (23 nov)

Suite 4435 + 726. Mutaciones 51/51 (48/51 en la primera pasada; las tres supervivientes
trajeron sus pruebas); la revisión hizo las 6 de §11.3 y 30 propias (35 detectadas; la
familia superviviente es B15-R1-02) y la ronda 11/11. Una ronda: dos hallazgos menores,
arreglados; queda un resto para decidir en el repaso. Sin migración, sin consultas nuevas
y sin tocar el seed ni los datos de la demo.

- Archivos: `templatetags/garage_ui.py`, `_ride_summary.html`, `statistics.html`,
  `bike_detail.html`, `item_detail.html`, `garage.css` y `tests_sensor_screens.py` (nuevo,
  27 pruebas).
- Fuera de la lista del bloque: `garage_ui.py` (filtros `sensor_cards`, `sensor_notes` y
  `_approx`; `per_ride_rows` gana «Energía» y «Potencia normalizada»; `pace_cards` gana la
  velocidad máxima) y las dos fichas, sólo su desplegable: se abre con `per_ride_rows or
  sensor_cards`, el h3 «Por salida» sale sólo con su tabla y le sigue un h3 «Sensores y
  potencia».
- La nota del informe detallado (§6.7, punto 8) cambia en este bloque, aunque la tabla de
  bloques no se la asigna: B15 es el que pinta arriba la potencia ponderada.
- Textos que la spec no fijaba:
  - la cobertura de «Sensores y potencia» se cuenta sobre todas las salidas del conjunto,
    también las que «Ritmo» deja fuera, con los nombres «pulso medio», «pulso máximo»,
    «cadencia», «temperatura», «potencia media» y «potencia máxima», y un solo «pulso»
    cuando el medio y el máximo cubren las mismas salidas;
  - «Energía en N de M salidas: el total es un mínimo.» va tras la cobertura, en el mismo
    párrafo;
  - la nota de «≈» es un párrafo aparte; si la potencia y la energía tienen recuentos
    distintos, nombra cada una. Termina en «No cuenta para el mantenimiento.»;
  - en «Ritmo», la cobertura de la velocidad máxima dice «Velocidad máxima en N»;
  - para lectores de pantalla, tras la cifra va « (estimada)», oculto a la vista.
- En Estadísticas la sección tiene un h2 visible «Sensores y potencia» y sus tarjetas son
  `.card`; en las fichas no son tarjetas. Con un filtro de bici, categoría u objeto la
  sección no sale.
- **Temperatura (D30), decidido en el bloque:** un decimal, redondeo hacia arriba en el
  medio. Una media que redondea a cero (−0,04) se pinta «0», nunca «-0» ni «-0,0»; −0,05
  es «-0,1». Sin «+» en las positivas. Un 0 conocido se pinta «0».
- **B15-R1-01 (arreglado):** en la tarjeta de energía, «≈» quedaba solo en una línea y la
  cifra en la siguiente, a 320, 360 y 390 px. Ahora los une un espacio de no separación.
  Un `span` dentro de la cifra no vale: hereda el estilo del pie de la tarjeta (`.stats
  span`); hay una guarda que lo impide.
- **B15-R1-02 (arreglado, sólo pruebas):** ninguna prueba medía la cobertura ni el
  «mínimo» de la energía con salidas que «Ritmo» deja fuera.
- **[052], a decidir con el usuario:** una cifra estimada de seis dígitos («≈ 452.310») no
  cabe en una tarjeta de un tercio de fila en el teléfono: sobresale de 2 a 6 px en
  Estadísticas y hasta 16 px en una ficha a 320 px. No pasa con la demo. Con datos reales
  es probable en «Todo» (unas 350 salidas con energía pasan de 100.000 kJ); no se ha leído
  ningún dato real para saberlo. Opciones: dejarlo; reducir la cifra larga; poner esa fila
  de dos en dos en el teléfono (se aparta de D26, y arregla también el punto siguiente).
- **[052]:** en la fila de tres, «W de potencia media» y «W de potencia máxima» ocupan
  tres líneas a 320 y 390 px; las filas de tarjetas de sensores distan 10 px y las
  tarjetas de una fila 12 px; a 1280 px la fila de tres no se alinea con la de cuatro
  (es D26 tal cual).
- Lo que pinta la demo: Ritmo 22,1 · 66,9 km/h máxima · 1,5 % · 332; sensores 137 · 182 ·
  85 · 12,1 · ≈ 154 · 629 · ≈ 53.352; Gravel «≈ 146» y «≈ 29.920» («en 15 de 15
  salidas»); Carretera sin «≈»; Rodillo con sensores y sin «Ritmo».
- Sin verificar: datos reales y estimaciones reales de Strava; cómo lee un lector de
  pantalla «≈ 154 (estimada)»; teléfono real (el glifo «≈» sale de la fuente del sistema
  y su ancho puede variar en iOS o Android).

### B16 · «Esta semana» y el objetivo en el gráfico (23 nov)

Suite 4486 + 728. Mutaciones 49/49; rondas 18/18 y 15/15. Dos rondas: la primera, cinco
hallazgos (uno importante); la segunda, dos menores. Todos arreglados. Los arreglos de la
segunda ronda no los revisó otro agente (el flujo sólo repite la revisión tras un
hallazgo importante): pasaron la suite, y la sesión principal miró las capturas finales.
Sin migración; `garage.js` no cambia.

- Archivos: `charts.py`, `statistics_views.py`, `_week_goal.html` (nuevo),
  `statistics.html`, `_chart.html`, `garage.css`, `tests_this_week.py` (nuevo, 51 pruebas),
  `tests_mobile_stats.py` y `tests_trend.py`.
- Consultas de Estadísticas: por mes 29 → 30 y por semana 24 → 25, por la lectura de los
  objetivos. No crece con salidas, semanas ni objetivos. Con filtro de bici, categoría u
  objeto no se leen (el panel no sale): +0.
- `LineChart` gana `reference_lines` y `reference_text` (B6 decía que no ganaría campos).
  La guarda de identidad de B5 cambia a propósito: sin tendencia ni referencia, los campos
  extra valen exactamente `None`, `''`, `()` y `''`.
- `_chart.html` cambia aunque no estaba en la lista: pinta la línea del objetivo y su
  leyenda. Sin referencia, su salida es idéntica byte a byte.
- El número de salidas de la semana (D22) se cuenta en `statistics_views.this_week` desde
  `report.rides`, no en `WeekBucket`.
- Sin objetivo, el panel es una línea («42 km esta semana · 3 salidas»), no tarjetas.
- «Queda 1 km» en singular cuando lo que falta redondea a 1.
- La leyenda del gráfico trae muestras del objetivo y de la tendencia, no de la semana en
  curso. «Objetivo: X km» nombra el último objetivo que la línea pinta.
- «Esta semana» usa siempre la zona de quien mira, también en «Personalizado» con otra
  zona.
- Colores nuevos: `--primary-150`, `--primary-200` y `--goal`, en los tres bloques de tema
  y en colores forzados. Su contraste (≥ 3:1) lo comprueba una prueba del bloque; no
  entran en la tabla de Anillos.
- **B16-R1-01 (importante, arreglado):** a 320 px el globo del gráfico semanal ya no cabía
  con « · objetivo N km» y desbordaba la página. Ahora el globo puede partir línea, sólo
  tras «·»: «objetivo 140 km» va siempre entero.
- **B16-R1-02 (arreglado):** el objetivo se pinta como se guardó, con su decimal también
  desde 100 km («de 150,5 km»), en el anillo, la leyenda y los globos.
- **B16-R1-03 (arreglado; texto nuevo, [052]):** con una sola semana contada, «Semana
  anterior: …» sólo si es de verdad la anterior. Si no (hubo semanas sin objetivo por
  medio), se nombra por su lunes: «Semana del 28 sep: cumplido.».
- **B16-R1-04 (arreglado):** sin objetivo esta semana no sale el recuento de semanas
  anteriores, como dice §6.7.
- **B16-R1-05 y B16-R2-02 (arreglados, sólo pruebas):** con objetivo y sin ninguna salida
  no hay recuento; el número de salidas de la semana respeta sus bordes (lunes 00:00
  dentro, el instante actual fuera).
- **B16-R2-01 (arreglado):** junto a su objetivo, los km de una semana se redondean hacia
  abajo en el globo, las etiquetas y el resumen del gráfico, como en el panel: 64,96 de 65
  ya no se lee «65 km · objetivo 65 km». Si una salida de esa semana no tiene distancia,
  la cifra lleva «≥». Las semanas sin objetivo, el gráfico mensual, el de desnivel y los
  de las fichas no cambian.
- En la demo se registró por el formulario una salida inventada de esta semana («Salida
  ficticia B16», 42 km, bici Carretera) para la captura con progreso: «42 de 140 km»,
  «30 %», «Quedan 98 km; la semana acaba el domingo 29.» y «Cumplido en 8 de las 11
  semanas anteriores.». Los objetivos ficticios no se tocaron.
- Comprobado con CDP: las flechas recorren las 12 semanas; en colores forzados a 320 px
  las cuatro líneas se distinguen por su trazo; «Cambiar objetivo» mide 44 px; sin
  desbordes.
- **[052]:**
  - «Quedan 98 km; la semana acaba el domingo 29.» parte línea en el teléfono;
  - a 1280 px el panel ocupa toda la columna, con mucho hueco;
  - en colores forzados desaparece la pista del anillo (como en los de mantenimiento);
  - la tabla del gráfico para lectores de pantalla no da el objetivo de cada semana y
    redondea al más cercano: puede decir «140» donde el globo dice «139 km · objetivo
    140 km»;
  - un globo partido conserva el ancho máximo y deja hueco a la derecha;
  - con dos o más semanas contadas y semanas sin objetivo por medio, «de las M semanas
    anteriores» no dice que no son seguidas;
  - sin objetivo esta semana, la leyenda del gráfico sigue nombrando el último objetivo.
- Sin verificar: el panel «sin objetivo» en la demo (no se capturó, para no tocar los
  objetivos ficticios; sólo lo cubren pruebas de página); teléfono real; lector de
  pantalla; zonas cuyo cambio de hora cae en la medianoche del lunes.

### B18 · Orden de cobertura `garage_sensor_coverage` (23 nov)

Suite 4500 + 728. Mutaciones 27/27; ronda 16/16. Una ronda, dos hallazgos menores,
arreglados. Sin migración. No tiene pantalla: no hay capturas.

- Archivos: `management/commands/garage_sensor_coverage.py` (nuevo) y
  `tests_sensor_coverage.py` (nuevo, 14 pruebas).
- Sólo lee: el dueño más una consulta agrupada por tabla (3 en total, las mismas con 2
  salidas que con 14). Una prueba captura el SQL y exige que todo sea `SELECT`.
- Salida (los textos no los fijaba D34): una cabecera, dos tablas (salidas y fuentes de
  Strava activas) con una línea por campo, en el orden de `STATISTICS_METRICS`, y el
  total. Cada línea: `<campo>: todas X/N · <modalidad> x/n · …`. La columna «todas» es
  un añadido.
- Los campos salen con su nombre de columna (los de la exportación), no con etiquetas.
- Una salida cuenta por su modalidad y una fuente por la suya (la de Strava). En la demo
  difieren: las salidas de gravel son `cycling` y sus fuentes, `gravel_ride`.
- Las modalidades se comparan como en «Ritmo» (sin espacios, en minúsculas). Sólo se
  imprime una clave de ciclismo de Garage; cualquier otra sale como «otra modalidad» (una
  escrita a mano es texto del usuario) y una vacía, «sin modalidad».
- «Activa» es no retirada (`withdrawn_at` nulo), como en `strava_views` y `strava_sync`.
  Un posible duplicado sigue siendo activa. Las fuentes FIT no cuentan.
- No imprime el id ni el nombre del dueño. `--owner` usa el mismo `owner()` que
  `garage_probikegarage_verify`: uno inexistente o inactivo da «Elige un propietario
  activo existente (--owner).».
- Cuenta todas las salidas del dueño, también una sin inicio (la que deja una fuente
  retirada sale como «sin modalidad»), no sólo las que pinta Estadísticas.
- **B18-R1-01 (arreglado, sólo prueba):** faltaba el caso del posible duplicado; la
  mutación que lo excluía sobrevivía.
- **B18-R1-02 (arreglado; añade algo a D34):** con las siete líneas no se distinguía
  «lleva potenciómetro» de «sin potenciómetro y sin estimada», y la regla de §10.1.6 no
  se podía aplicar. Cada tabla gana una octava línea, `average_power_w (medida, con
  potenciómetro)`, contada igual y en la misma consulta. Las fuentes sin potenciómetro
  son el total menos esas.
- Contra la demo (usuario `demo`, sólo lectura; repetido por la sesión principal): 87
  salidas (81 `cycling`, 4 `virtual_ride`, 2 `e_bike_ride`); velocidad máxima y
  temperatura en 85, pulso en 40, cadencia en 43, estimadas en 15, potencia medida en 14;
  15 fuentes activas, las 15 con las dos estimadas y la velocidad máxima, ninguna con
  pulso, cadencia, temperatura ni potencia medida. Es lo esperado.
- Sin verificar: la orden lanzada con `garage_local_strava.py run` (pide credenciales
  reales; el reenvío genérico ya lo cubren las pruebas del ayudante); datos reales;
  fuentes retiradas en la demo (no tiene: sólo pruebas). Las dos consultas no comparten
  instantánea: sólo importa si se lanza durante una sincronización.

### B17 · Documentación y tres textos (23 nov)

Suite 4502 + 728. Mutaciones 9/9; ronda 4/4 (sobre los hechos del código que cita el
texto nuevo). Una ronda, dos hallazgos menores de texto, arreglados. Sin migración.

- Documentos: `docs/garage-data-sources.md` (sección «Más estadísticas — garage-051» y
  la matriz), `docs/garage-export.md`, `docs/garage-context.md`, `docs/garage-domain.md`
  (§18 nueva y una enmienda en §15), `docs/garage-vs-probikegarage.md` y `TESTING.md`
  (sección «garage-051» con las pruebas nuevas, la demo, la orden de cobertura con su
  salida real y la receta de §10 en siete pasos). Describen el código, con lo que cambió
  en B2, B7, B11, B13, B14, B15 y B16.
- `TESTING.md` no lleva la cifra de la suite: remite a esta sección.
- Tres textos encargados por la sesión principal, con prueba primero
  (`tests_strava_views.py` y `tests_export.py`, una prueba nueva cada uno):
  - Entradilla de Más → Strava ([052]): «Garage lee de Strava tus salidas en bici y tus
    bicis con el mismo token que Stravagancia. Sólo ciclismo; nada de GPS ni mapas, y de
    salud sólo el pulso medio y máximo de cada salida: nada de series, zonas ni
    calorías.»
  - Entradilla de Exportar ([052]): «Descarga tu inventario e historial propio, con
    montajes, lecturas, intervenciones, reglas, perfiles, correcciones manuales y
    objetivos semanales. Los UUID conservan las relaciones; las fechas con hora se
    expresan en UTC y las fechas sin hora, tal cual.» La prueba comprueba además que la
    exportación lo cumple (`valid_from` y `acquired_on` como fecha; `created_at` con «Z»).
  - Comentario del seed: Más → Strava de la demo sigue en «Todavía sin sincronizar», pero
    cuenta 15 salidas con datos de Strava y ofrece «Quitar lo sincronizado». Sin tocar
    código.
- Comentario de `ENV_FILE` en `tools/handoff/garage_local_strava.py`: la variable sirve
  también para leer las tres claves del `.env` de otro checkout desde un worktree que no
  lo tiene, y nunca pasa al proceso hijo. El código del ayudante no cambia.
- **B17-R1-01 (arreglado):** el paso 6 de la receta era más estricto que §10.1.6 y daba
  falsas alarmas. Vuelve al umbral «en 0 fuentes» y dice que una diferencia parcial es
  normal (clave que no llega o estimada fuera de rango).
- **B17-R1-02 (arreglado):** la matriz de fuentes decía «No exportar» la salud; ahora
  dice que ese pulso sí se exporta. Se mantiene «ni usar comercialmente»: D32 sigue sin
  leerse.
- Capturas (`captures/B17`): Strava y Exportar a 320 y 390 px, claro y oscuro, 0
  desbordes y 0 errores; las dos entradillas parten línea bien (vistas por la sesión
  principal).
- Revisión de fugas de los documentos (repositorio público): 0 rutas de máquina, IP,
  nombres de máquina, correos o datos reales en lo añadido. `maxi`, `--owner 2`, el
  puerto 55433 y `/private/tmp` ya estaban en `TESTING.md`.
- **[052] / pendiente:**
  - la receta de §10 está escrita para el equipo que tiene la base con las salidas reales
    (macOS: `/private/tmp`, `shasum`); si los datos reales se montan en el VPS, hay que
    adaptarla;
  - la regla del paso 6 no detecta el fallo contrario: si el listado no trajera
    `device_watts`, una bici con potenciómetro saldría con la medida en 0 fuentes y la
    estimada en todas;
  - la nota de «Quitar lo sincronizado» sólo nombra «inicio, deporte, distancia o
    tiempos» como correcciones de medida; desde la fase 3 también conservan una salida el
    desnivel y la potencia (texto anterior a garage-051);
  - `docs/garage-context.md` aún dice que nadie ha probado Strava de verdad (el usuario
    sincronizó el 1 nov);
  - en la captura, la fecha de «Importar histórico desde» sale «03/13/2026»: es el
    formato del navegador de las capturas, no un texto de Garage.
- Sin verificar: la receta de §10 (la ejecuta el usuario con sus datos); Strava real;
  teléfono real.

### Verificación final · §11.5 (23 nov)

Hecha por la sesión principal en la demo 8771 (usuario `demo`, base ficticia de esta copia),
con el código final. No hizo falta ningún cambio de código tras B17: la suite que vale es
la de su cierre, 4502 + 728, 0 fallos. Tras ella sólo cambió una frase de
`docs/garage-context.md` (el usuario ya probó Strava real el 1 nov).

- **Capturas** (`captures/final-051` y `final-051-personalizado`): las 12 pantallas y 19
  más, a los 6 tamaños y en los 2 temas. 396 capturas, 0 no válidas, 0 desbordes, 0 errores
  de consola y 0 fallos de red. Las 19: Estadísticas en sus cuatro períodos, por semana,
  de desnivel y «Personalizado» con y sin filtro de bici; «Objetivo semanal»; las tres
  bicis; una pieza; dos fichas de salida; corregir y crear una salida; Exportar.
  - En `final-051`, las dos de «Personalizado» van sin `time_zone` y muestran el formulario
    con «Este campo es obligatorio.»; las buenas son las de `final-051-personalizado`.
- **Gráfico por semana a 320 px:** las flechas recorren las 12 semanas en los dos sentidos
  y el aviso dice «23–29 nov 2026 (en curso): 42 km · objetivo 140 km». El globo queda
  dentro de la página, el foco se ve (contorno de 3 px en la caja del gráfico) y la región
  viva repite el texto.
- **Trazos:** datos continuo, semana en curso `3 4`, objetivo `6 4` y tendencia `0 5`.
  También con colores forzados, en claro y en oscuro, con captura a 320 px
  (`captures/final-051-cdp`).
- **«Objetivo semanal», doble clic:** en «Guardar objetivo» y en «Quitar objetivo» sale una
  sola petición, y un tercer clic con el botón ocupado no envía nada. La petición se
  interceptó y se respondió con un 204 para no escribir: si se falla, el navegador cambia
  la página por la suya de error.
- **«Objetivo semanal», con escritura** (sólo en la base ficticia de esta copia): 140 → 150
  → 140 km, y después quitar → 140 km. Salen «Objetivo semanal: 150 km desde esta semana.» y
  «Sin objetivo semanal desde esta semana.». **En esa base queda la fila de esta semana**
  (lunes 23 nov, 140 km), además de las dos del seed.
- **Panel «sin objetivo»** (B16 no lo había visto en la demo): «42 km esta semana · 1
  salida», «Sin objetivo semanal.» y «Definir objetivo semanal», a 320, 390 y 1280 px, sin
  desbordes. La semana en curso no lleva objetivo en su globo.
- **Tamaño táctil:** los cinco enlaces «Máxima» de «Por salida», «Cambiar objetivo» y
  «Definir objetivo semanal» miden 44 px de alto a 320, 390 y 1280 px.
- **Desplegable «Medias, máximos y sensores»** abierto a 320 px en Carretera, Gravel,
  Rodillo y la cadena: sin desbordes; sus enlaces miden 44 px.
- **D1:** en «Todo», «6 salidas de rodillo o e-bike (por su modalidad) no cuentan aquí.». La
  bici Rodillo no tiene tarjetas de «Ritmo», sólo la nota («3 salidas …»).
- **Ficha de la salida:** los medidos que tiene y nunca «≈» ni lo estimado, también en una
  salida de gravel con fuente de Strava sintética.
- **«Personalizado»** con la petición completa: «Esta semana» sale sin filtro y no sale con
  filtro de bici. Con otra zona en el formulario, el panel sigue en la zona de quien mira.
- **Exportación JSON de la demo:** `version` 1, 18 tablas con `weekly_goals` la última, las
  siete unidades nuevas y las siete columnas en `rides`.
- **`garage_sensor_coverage`** contra la demo: lo esperado (entrada de B18).
- Las bases de Anillos, 047 y 053 y sus puertos no se tocaron (última escritura: 8 y
  21 nov).
- **[052], visto aquí:**
  - tras guardar o quitar el objetivo se vuelve a Estadísticas por mes, aunque se viniera
    de «Por semana» (ya anotado en B13);
  - sin objetivo esta semana, la leyenda sigue diciendo «Objetivo: 140 km» (ya anotado en
    B16);
  - a 320 px el globo ocupa dos líneas y tapa buena parte del gráfico mientras se recorre
    con las flechas;
  - `weekly_goals` sale en la exportación por identificador, como las demás tablas, no por
    fecha: quien la lea tiene que ordenar por `valid_from`.
- **No verificable en local** (§11.6): qué trae el listado real de Strava en las
  actividades del usuario; la `0013` sobre datos reales; cómo lo hace ProBikeGarage en lo
  que «no se sabe»; la política de Strava sobre guardar pulso y temperatura (D32); teléfono
  real, Safari, PWA instalada y lector de pantalla.
