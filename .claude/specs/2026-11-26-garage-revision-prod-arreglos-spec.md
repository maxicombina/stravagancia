# garage-054 · Arreglos de la revisión del conjunto antes de producción (26 nov 2026)

> **Estado: implementada y verificada el 27 nov 2026; commit en su rama el 28 nov, sin fusionar (suite 4850 + 739 subcasos,
> 0 fallos). Lo que cambió al implementar está en «Implementación y verificación final», al
> final; donde esa sección y el resto de la spec no coinciden, manda esa sección. Las
> decisiones [052] las tomó quien orquesta y el dueño las revisa en el repaso.** Escrita en la rama
> `garage-054-revision-prod`, nacida de `garage-051-estadisticas` en `b8401e6`, sin cambios
> de código. La crítica adversarial y lo que cambió por ella están en la sección «Crítica»,
> al final.
>
> **27 nov 2026, quien orquesta confirma antes de implementar:** P1 (a), P2 (a) y P3 (a)
> (D4.2: 1.500.000 unidades); se acepta que la reconstrucción completa siga cargando los JSON,
> por trozos (B3). B2 se hace en dos pasos, B2a (el refactor: D2.2 y la partición de `clean`
> de D2.3) y B2b (el lote), cada uno cerrado con la suite completa. Donde esta spec dice «dos
> commits» se entiende «dos pasos»: no hay commits hasta que el dueño los pida.

Origen: la revisión del conjunto del 26 nov 2026 encontró defectos de Garage y los
verificó con pruebas que fallan en `b8401e6` (los informes de la revisión, fuera del repo).
Esta spec los arregla antes del repaso con el dueño (garage-052) y del despliegue
(garage-023). El dueño no está: cada decisión de producto lleva la marca **[052]** y se
aplica con la recomendada hasta que la revise.

**Rutas.** Los `*.py` sin carpeta están en `garage/`; los de servicio, en
`garage/services/` (`strava_sources.py`, `strava_sync.py`, `rides.py`, `usage.py`,
`statistics.py`, `photos.py` de servicio); `importers/fit.py` y `photos.py` (el de
procesado) en `garage/`. Todas las líneas citadas están comprobadas en `b8401e6`.

**Reglas comunes a todos los bloques.**
- Sin migración: `manage.py makemigrations garage --check --dry-run` sin cambios al cerrar
  cada bloque. Sin dependencias nuevas. `manage.py check` limpio.
- Pruebas primero: la prueba nueva se ve fallar antes del arreglo (las de la revisión ya
  fallan en `b8401e6`) y pasar después; se guarda la salida.
- Pruebas con el intérprete aislado de TESTING.md, sólo los archivos del bloque y sus
  vecinos (cada bloque los nombra), nunca dos pytest a la vez. La suite completa la pasa
  quien orquesta al cerrar el bloque.
- Mutaciones: cada regla nueva se rompe a mano, una a una, y se anota «n/m»; cada
  superviviente es una prueba que falta, salvo que sea equivalente, y se dice.
- Medidas con la CPU de producción emulada: `systemd-run --user --scope -p CPUQuota=10%`
  delante del intérprete (la revisión lo comprobó: 0,51 s de CPU tardan 5,1 s). Son medidas
  para el informe de validación, no pruebas de la suite.

---

## 0. Bloques, orden y dependencias

| Orden | Bloque | Defecto (revisión) | Archivos de producción | Depende de |
|---|---|---|---|---|
| 1 | B1 | DEP-01: retirar una bici en Strava recalcula todas sus salidas | `strava_sources.py`, `strava_sync.py` | — |
| 2 | B3 | DEP-03: Estadísticas y la reconstrucción cargan los JSON de cada ItemUsage | `statistics.py`, `usage.py`, `strava_sources.py` | — |
| 3 | B2 | DEP-02: vincular o cambiar la bici de un gear tras el histórico no termina | `rides.py`, `models.py` (sin esquema), `strava_sources.py` | B1, B3 |
| 4 | B4 | ENT-01: un FIT dentro de los topes cuesta 35 s de CPU (y un `TypeError` del decodificador da un 500, D4.4) | `importers/fit.py` | — |
| 5 | B5 | ENT-02: fotos procesadas sin almacenamiento y con cientos de MB | `photos.py` (servicio), `photos.py` (procesado) | — |
| 6 | B7 | ACC-05: páginas privadas sin `no-store` | `views.py`, `history_views.py`, `usage_views.py`, `strava_views.py`, `category_views.py` | — |
| 7 | B6 | ENT-03: notas sin longitud máxima | `maintenance_forms.py`, `history_forms.py` | B7 (reutiliza su recorrido de rutas) |
| 8 | B8 | Documentación | `docs/`, `TESTING.md` | B1–B7 |

B3 va antes que B2 porque B2 usa su tamaño de trozo y su reconstrucción por trozos. B2 se
entrega en dos commits: el refactor sin cambio de comportamiento (D2.2) y el lote (D2.1).

## 0.1 Decisiones [052]

1. **D4.2** — Presupuesto de un FIT: 1.500.000 unidades de decodificación (un campo
   decodificado, u 8 bytes del mensaje). Mensaje: «El FIT contiene demasiados datos para
   importarlo.» **No cumple a la vez los dos requisitos del encargo** («la salida de 24 h con
   25 campos pasa con margen» y «el archivo hostil se corta pronto»): con la CPU de producción
   no hay ningún número que cumpla los dos. La recomendada da prioridad al corte; la
   alternativa y su coste están en D4.2 y en la pregunta P3.
2. **D6.1** — Notas: como máximo 5.000 caracteres en todos los formularios, con el mensaje
   de longitud que ya usan («Como máximo 5000 caracteres.»), contando cada salto de línea
   como uno y sin atributo `maxlength` en la página. En la corrección de una salida, sólo
   cuando la acción de las notas es «Corregir manualmente».

---

## B1 · Retirar una bici en Strava no recalcula nada (DEP-01)

### 1. Defecto y medida

- `refresh_gear` (`strava_sources.py:315-328`) lee el `retired` anterior (:325) y, si cambia,
  recalcula todas las salidas del gear (:327-328) con `_recalculate_ids` (:309-312): salida a
  salida, por el camino no confiado, unas 60 consultas por salida.
- Lo llaman `_sync_owner` (`strava_sync.py:365-377`, «Sincronizar ahora» y sync-all) y
  `ensure_account` (:184-186), dentro de la transacción con el bloqueo del dueño.
- Medido por la revisión: con 40 salidas del gear, 2.411 consultas en `sync_now`. Con 350,
  20.690 consultas y 64,0 s con la CPU al 10 % y sin latencia.
- El servidor de producción corta la petición a los 60 s. La transacción se deshace, el
  `retired` nuevo no se guarda y cada sincronización siguiente vuelve a empezar (prueba de
  corte de la revisión: 2 recálculos empezados y `retired` sin guardar).
- Pasa en los dos sentidos: al retirar y al quitar la retirada.

### 2. Causa

El recálculo no sirve para nada. `_gear_bike` (`rides.py:84-94`) sólo filtra
`bike__isnull=False`, y ni `_recalculate` ni el uso leen `StravaGear.retired`. Ese campo sólo
se usa en la etiqueta «Retirada en Strava» de `strava.html`, en el orden de la lista y en la
exportación. La prueba de apoyo de la revisión lo confirma: tras retirar, las salidas, su
procedencia y sus ItemUsage quedan idénticas. La regla viene de garage-030 fases 1–2
(`.claude/specs/2026-10-18-garage-strava-fase1-2-spec.md`, punto 7) y de
`docs/garage-domain.md:609-610`.

### 3. Decisiones

- **D1.1** `refresh_gear` sólo guarda el nombre y `retired` con `ensure_gear`, que no cambia.
  No recalcula nada. Descartada: recalcular por lotes (B2) cuando cambia `retired`, porque
  sería un coste sin ningún efecto.
- **D1.2** `refresh_gear` pierde el parámetro `touched`. Sus dos llamadores pierden el
  `touched = set()` y el `rebuild_rides_locked(…, touched)` que sólo le servían a él
  (`strava_sync.py:184-186` y :367, :376-377). Descartada: dejar el parámetro sin uso, porque
  engaña al lector. Docstring nuevo: «`retired` refleja Strava y no decide ningún campo de la
  salida».
- **D1.3** La spec de fases 1–2 se queda como historia. Mandan esta y
  `docs/garage-domain.md` (B8).

### 4. Contrato y casos límite

- Cambiar en Strava `retired` (en cualquier sentido), el nombre o los dos: la siguiente
  sincronización guarda el gear y no toca ninguna salida ni ItemUsage. Su coste no depende
  del número de salidas del gear.
- `bikes` ausente, que no es una lista, vacía o con entradas inválidas, y `retired` ausente o
  no booleano: como hoy.
- Un gear nuevo que llega ya retirado: se crea como hoy (tampoco recalculaba).
- Otro dueño con el mismo `gear_id`: intacto (filtro por dueño, como hoy).
- Corte a mitad de la sincronización, después del bloque del gear: el gear ya está
  confirmado, porque su transacción (`strava_sync.py:365-377`) termina antes de leer las
  páginas. La siguiente sincronización no repite nada.
- Dos sincronizaciones a la vez: el bloqueo del dueño las ordena, como hoy.
- Efecto lateral que desaparece: si todas las salidas del dueño eran de ese gear,
  `rebuild_rides_locked` marcaba la materialización como inicializada
  (`strava_sources.py:338-339`). Ahora no se marca. Es lo conservador, y no cambia ningún
  total ya inicializado.

### 5. Pruebas

`garage/tests_strava_gear_cost.py`, que sale de `tests_zzrev_despliegue_ver01_gear.py`. Usa su
fixture `imported`: 40 salidas de Strava de un gear y dos bicis con dos piezas montadas cada
una.

| prueba | qué exige | hoy |
|---|---|---|
| `test_retiring_a_bike_on_strava_costs_what_a_sync_without_changes_costs` | tras una sincronización de calentamiento, Δ consultas (sincronizar tras retirar − sincronizar sin cambios) ≤ 12. Guardar el gear con su validación son unas 8 | Δ ≈ 2.400 |
| `test_unretiring_a_bike_on_strava_costs_what_a_sync_without_changes_costs` | lo mismo al quitar la retirada | Δ ≈ 2.400 |
| `test_retiring_on_strava_changes_no_ride` (la de apoyo de la revisión) | instantánea de salidas e ItemUsage idéntica, y `retired` guardado | pasa |
| `test_retiring_on_strava_never_starts_a_recalculation` (la de corte) | con la función de recálculo de `strava_sources` parcheada para lanzar `SystemExit` (`_recalculate_ids` hasta B2, su sustituta después), dos sincronizaciones: 0 llamadas y `retired` guardado | falla |

- La prueba de DEP-04 de ese archivo no se copia (Después).
- Prueba existente que cambia: `tests_strava_sources.py:286-312`
  (`test_gear_link_unlink_and_retire_rebuild_usage`). La llamada de :304 pasa a
  `refresh_gear(locked, …)`, y la aserción de :308 (`ride.pk in touched`) pasa a exigir que la
  salida y sus ItemUsage no cambian. Se renombra `test_gear_link_unlink_and_retire_on_strava`.
- Vecinos: `tests_strava_sources.py`, `tests_strava_sync.py`, `tests_strava_operation.py`,
  `tests_strava_views.py`.

### 6. Mutaciones

1. Volver a recalcular al cambiar `retired` → fallan las de coste y la de corte.
2. Recalcular sólo al retirar, no al quitar la retirada → falla la de quitarla.
3. `ensure_gear` sin guardar `retired` → fallan las cuatro, por `retired`.
4. Dejar de guardar el nombre → falla la existente (nombre «Gravel vieja»).

### 7. No verificable aquí

Que Strava mande `retired` en `GET /athlete`: nadie lo ha probado contra Strava real. Con el
arreglo da igual.

---

## B2 · Vincular o cambiar la bici de un gear, con coste acotado (DEP-02)

### 1. Defecto y medida

- `link_gear` (`strava_sources.py:490-509`) guarda el vínculo y llama a `_recalculate_ids`
  (:506). Esa función recorre las salidas del gear (:310-312) y llama a
  `_recalculate(owner, ride, rebuild=False)` (`rides.py:97-153`) por el camino no confiado:
  - `scoped_inventory` (:103) y `_bike` → `get_inventory` (:59-65, :141) vuelven a leer el
    usuario;
  - `_gear_bike` consulta los vínculos (:89);
  - `_validate` (:148) hace un `full_clean` completo: una consulta por FK, las de
    `OwnedResource.clean` y `Ride.clean` (`models.py:39`, :673, :680-682) y una por cada uno
    de los 16 CHECK de `Ride`;
  - un UPDATE de todos los campos (:149).
- Medido por la revisión: con 40 salidas, 2.393 consultas al vincular y 2.394 al cambiar de
  bici. Con 350, 20.685 y 20.686, que son 68,9 y 60,7 s con la CPU al 10 % y sin latencia.
  No termina en producción: se deshace y las salidas quedan sin bici, así que no cuentan
  para el material ni para los avisos.
- Es el camino normal: «Importar histórico» crea los gear sin vincular
  (`ensure_account` → `refresh_gear`) y la página ofrece vincularlos después.
- `separate_source` (:534) usa el mismo camino, con 2 salidas.

### 2. Causa

Recalcula salida a salida con la validación completa: O(salidas) consultas en una sola
petición y una sola transacción.

### 3. Decisiones

- **D2.1 Recálculo por lotes con el mismo código de resolución.** `_recalculate_ids` se
  sustituye por `_recalculate_rides(owner, ride_ids, touched)`, que usan `link_gear` y
  `separate_source`. Funciona así:
  - carga una vez los vínculos del dueño (`StravaGear` con bici) y sus bicis;
  - recorre los `ride_ids` en orden de pk, por trozos de `RIDE_CHUNK` (B3, 200);
  - en cada trozo carga las salidas (1 consulta) y sus fuentes activas (1 consulta,
    `order_by("ride_id", "-observations_updated_at", "-id")`, agrupadas por salida sin
    perder ese orden);
  - resuelve cada salida en memoria con la misma función que `_recalculate` (D2.2), la valida
    en memoria (D2.3) y escribe el trozo con `bulk_update` (D2.4);
  - después, como hoy, hace un solo `rebuild_rides_locked(owner, touched)`.
- **D2.2 Refactor previo, sin cambio de comportamiento y en su propio commit.**
  - El cuerpo de resolución de `_recalculate` (`rides.py:101-137`: correcciones manuales,
    fuentes por clase, excepción del deporte, bici por el vínculo y procedencia) pasa a una
    función pura, `_resolve_ride(ride, sources, links, now)`. Devuelve los valores y la
    procedencia.
  - `_gear_bike` se parte en su consulta y en `_gear_bike_from(sources, links)`.
  - La asignación de la bici sigue en cada llamador: `_bike` en el camino no confiado y
    `bike_id` en el confiado y en el lote.
  - `_recalculate` usa las dos funciones y conserva su carga, su validación y su guardado.
    Así el lote y el camino actual comparten una sola implementación, no una copia.
  - Toda la suite de salidas, Strava y uso tiene que pasar sin tocar ninguna prueba.
- **D2.3 Validación en lote sin consultas, con las mismas reglas.** Hoy hay tres niveles:
  - `_validate`: completo;
  - `_validate_trusted` (`rides.py:35-43`): formatos y `clean()`, sin UNIQUE ni CHECK, que
    deja a PostgreSQL;
  - el de la reconstrucción, `_validate_canonical_ride` (`usage.py:84-105`): bici y
    procedencia contra conjuntos ya cargados.

  El lote valida como `_validate_trusted`, pero sin las consultas de `clean()`:
  - El refactor de D2.2 parte también `RideValues.clean` (`models.py:633-646`) y `Ride.clean`
    (:664-693) en dos grupos. Uno son las comprobaciones sin consultas: instante con zona,
    valores exactos, JSON de correcciones y de procedencia, y bici manual igual a `bike_id`.
    El otro son las de pertenencia, que aceptan conjuntos ya cargados (bicis del dueño y
    fuentes activas de la salida) y, sin ellos, consultan como hoy.
  - El lote llama a `clean_fields(exclude=("owner", "bike"))` y a esas comprobaciones, con
    los conjuntos.
  - Sólo se salta la de dueño inmutable de `OwnedResource.clean` (`models.py:36-41`): las
    salidas se cargan filtradas por dueño bajo su bloqueo, y el lote nunca asigna `owner`.
  - Los CHECK los impone PostgreSQL en el UPDATE. Una violación lanza `IntegrityError` y
    `_mutate` lo deshace todo, como en el lote de Strava.
  - Una prueba de paridad fija que las dos validaciones aceptan y rechazan lo mismo.
- **D2.4 Escritura.** `Ride.objects.bulk_update(salidas_del_trozo, campos, batch_size=100)`.
  `campos` son los attname que cambian en alguna salida del trozo, más `field_provenance` y
  `updated_at`. `updated_at = timezone.now()` se pone a mano en todas las salidas
  recalculadas, porque hoy `save()` las actualiza todas, cambien o no, y `bulk_update` no
  aplica `auto_now`. Escribir sólo lo que cambia deja el mismo estado que reescribirlo todo y
  acota el SQL.
- **D2.5 Bloqueos.** El recálculo no bloquea las filas de las salidas, igual que hoy
  (`_recalculate_ids` tampoco lo hacía). El dueño ya está bloqueado, y `rebuild_rides_locked`
  bloquea las salidas en orden de pk.
- **Descartadas:**
  - (a) `trusted=True` salida a salida, el primer paso que propone la revisión: siguen siendo
    unas 6 consultas por salida (fuentes, vínculos, las tres de `clean()` y el UPDATE), unas
    2.100 con 350 salidas, y cada una cuesta un viaje a la base;
  - (b) actualizar sólo la bici con SQL (`UPDATE … FROM`): duplica la resolución en SQL y no
    garantiza la misma procedencia, ni repara una salida desfasada como hace hoy el recálculo;
  - (c) trocear en pasos reanudables, como el histórico: necesita estado de trabajo y
    pantalla, y con D2.1 cabe en una sola petición.

### 3 bis. Equivalencia: cómo se demuestra

**El oráculo es el camino actual, que sigue en el código**: bajo el bloqueo del dueño,
`_recalculate(owner, ride, rebuild=False)` salida a salida, en orden de pk, más
`rebuild_rides_locked(owner, ids)`.

**Límite del oráculo y prueba de referencia.** Después de D2.2, `_recalculate` usa el mismo
`_resolve_ride` y `_gear_bike_from` que el lote: un fallo del refactor estaría en los dos
lados y la equivalencia pasaría igual. Por eso, **antes del commit de D2.2**, se escribe
`test_gear_recalculation_reference` (en `tests_ride_batch_recalculation.py`) y se ve pasar
en `b8401e6`:
- usa los datos y las operaciones de abajo, por el camino de hoy (`link_gear`,
  `separate_source`);
- sus valores esperados se escriben a mano, por caso, a partir de las reglas de precedencia
  de `docs/garage-domain.md`, no copiando la salida del código: la bici, y el tipo
  (`kind`) y la fuente (`source_id`) de la procedencia de cada campo de `RIDE_FIELDS`, más
  el conjunto de ItemUsage de cada salida (pieza, bici e inicio);
- no se toca en D2.2 ni en D2.1, y tiene que seguir pasando después de cada uno.

**Cómo se compara.**
- Cada caso se ejecuta primero con el oráculo, en un savepoint que se deshace, y después con
  el código nuevo, sobre los mismos datos y con `timezone.now` fijo (con `patch`).
- Las instantáneas comparan todas las columnas de `Ride` salvo `created_at` y `updated_at`:
  los campos de `RIDE_FIELDS`, `bike_id`, `manual_overrides`, `field_provenance` y `notes`.
- También comparan las ItemUsage por (salida, pieza): bici, inicio, métricas, `resolution` y
  `field_provenance`.
- Y `UsageMaterializationState.initialized_at` del dueño: `rebuild_rides_locked` la marca
  cuando reconstruye todas sus salidas, y de ella dependen los contadores
  (`materialization_current`). El `now` fijo es posterior a todos los montajes.
- Además, `updated_at` tiene que haber avanzado en todas las salidas recalculadas.

**Datos.** Un dueño con todo esto, más otro dueño con el mismo `gear_id`. Se pueden reutilizar
`g`, `store` y `fit` de `tests_strava_sources.py`.
1. Salidas sólo de Strava, con el gear y sin bici.
2. Una salida con la bici corregida a mano (manda la manual), y otra con el nombre y las notas
   corregidos a mano.
3. Una con FIT y Strava: el FIT manda en lo que mide y la bici sale del gear. Otra con FIT
   `cycling` genérico y Strava `gravel_ride` (la excepción del deporte). Otra con dos FIT
   activos, unidos con `import_fit_session(…, ride_id=…)`, en la que manda el más reciente.
4. Una de rodillo (`VirtualRide` en Strava).
5. Una con la fuente de Strava retirada, que no es del gear y no se toca, y otra marcada
   `possible_duplicate`.
6. Una de otro gear y una de Strava sin gear.
7. Piezas montadas a mitad del histórico (una montada el día 10 y otra desmontada el día 20),
   un perfil de uso por modalidad y una excepción de uso «excluir» en una salida.
8. Una bici de Garage retirada a mitad del histórico, que en un caso es el destino del
   vínculo.
9. Una salida con el inicio corregido a mano.
10. Una salida con la bici corregida a mano a «desconocida» (la clave `bike` presente con
    `None`): en `_recalculate` manda la presencia de la clave, también con NULL, así que
    sigue sin bici aunque su gear se vincule.
11. Aparte, un tercer dueño cuyas salidas son todas del gear, una de ellas con la bici
    corregida a mano (no cambia de bici), y sin `initialized_at`: el camino de hoy recalcula
    y reconstruye todas, así que la marca.

**Operaciones.** Vincular (sin bici → A), cambiar (A → B), desvincular (A → ninguna),
vincular a la bici retirada y `separate_source`. Cada una, también con `RIDE_CHUNK = 2`.

**Aserciones de comportamiento**, además de la igualdad (son las de la prueba de
referencia, que no dependen del oráculo):
- las salidas sin corrección quedan con la bici del gear y con procedencia `strava` de su
  fuente;
- las corregidas a mano conservan la suya, también la del caso 10 (sin bici);
- las ItemUsage de las salidas del caso 1 coinciden con `resolve_ride_usage`.

### 4. Contrato y casos límite

- El resultado es idéntico al del oráculo en todos los casos de arriba.
- Gear sin salidas: guarda el vínculo y el lote no hace ninguna consulta de salidas (≤ 20
  consultas en total).
- La misma bici que ya tiene: sale antes, sin escribir nada (como hoy, :500-501).
  Repetirlo no cambia nada.
- Bici de otro dueño: `InventoryWriteError` en `bike` (como hoy, :496-499). Gear de otro
  dueño: 404.
- Corte (`SystemExit`) a mitad del `bulk_update` o de la reconstrucción: todo se deshace,
  vínculo incluido. Repetirlo deja el mismo estado que sin corte.
- Dos `link_gear` a la vez sobre el mismo gear, con bicis distintas: el bloqueo del dueño los
  ordena. El estado final es el de aplicar uno después del otro: la bici del gear es la del
  último, y las salidas y las ItemUsage son coherentes con ella.

### 5. Pruebas

`garage/tests_strava_gear_cost.py` (el mismo archivo de B1, de
`tests_zzrev_despliegue_ver01_gear.py`):

| prueba | presupuesto | hoy |
|---|---|---|
| `test_linking_a_gear_after_the_history_is_bounded` (40 salidas) | ≤ 60 consultas | 2.393 |
| `test_changing_the_bike_of_a_linked_gear_is_bounded` | ≤ 60 | 2.394 |
| `test_unlinking_a_gear_is_bounded` | ≤ 60 | ≈ 2.390 |
| `test_link_cost_does_not_grow_with_rides` (40 y 120 salidas, un solo trozo) | diferencia ≤ 4 | ≈ 4.800 |

`garage/tests_ride_batch_recalculation.py` (nueva):
- `test_gear_recalculation_reference` (§3 bis): escrita y vista pasar en `b8401e6` antes de
  D2.2.
- Equivalencia (§3 bis), parametrizada por operación y por `RIDE_CHUNK`.
- Paridad de validación (D2.3). Casos: bici de otro dueño; procedencia que apunta a una fuente
  retirada o de otra salida; bici manual distinta de la bici; inicio sin zona; distancia con 4
  decimales; clave desconocida en las correcciones; y una salida válida. Las dos validaciones
  dan las mismas claves de error.
- Corte y reintento.
- Concurrencia, con el patrón de `tests_ownership.py:304-327`: `Barrier`,
  `ThreadPoolExecutor` y `transaction=True`.
- Idempotencia.

Vecinos: `tests_rides.py`, `tests_strava_sources.py`, `tests_strava_sync.py`,
`tests_strava_operation.py`, `tests_strava_views.py`, `tests_strava_sensors.py`,
`tests_elevation_power.py`, `tests_ride_sensors.py`, `tests_sensor_corrections.py`,
`tests_usage_resolution.py` y `tests_probikegarage_import.py`.

**Medida para el informe** (no va en la suite): 350 salidas, vincular y cambiar de bici.
Consultas y tiempo de pared, sin cuota y con la CPU al 10 %. Objetivo: ≤ 70 consultas y
≤ 15 s con la cuota (hoy, 20.685 consultas y 61–69 s). Por lectura estimo unas 35 consultas y
unos 5 s con la cuota, la mayor parte en la reconstrucción. No está medido. El lote sigue
costando CPU proporcional al número de salidas (resolver, validar y reconstruir cada una), así
que el informe da también la CPU por salida del lote, con la cuota, y el número de salidas de
un gear con el que se llegaría a los 60 s del servidor.

### 6. Mutaciones

1. No agrupar las fuentes por salida (todas para todas) → falla la equivalencia.
2. Orden ascendente de `observations_updated_at` → falla el caso de los dos FIT.
3. Quitar el orden por clase → falla el caso FIT + Strava.
4. Ignorar las correcciones manuales → fallan las salidas corregidas.
5. No escribir `field_provenance` → falla la equivalencia.
6. No poner `updated_at` → falla su aserción.
7. Quitar la comprobación de bici del dueño en el lote → falla la paridad.
8. Quitar la de procedencia activa → falla la paridad.
9. Perder una salida al partir en trozos → falla la equivalencia con `RIDE_CHUNK = 2`.
10. Cargar también las fuentes retiradas → falla el caso 5.
11. No añadir a `touched` → fallan las ItemUsage.
12. No reconstruir → fallan las ItemUsage.
13. En `_resolve_ride` (D2.2), mirar el valor de la corrección en vez de la presencia de la
    clave → falla la prueba de referencia en el caso 10 (la equivalencia no lo ve, porque el
    oráculo usa la misma función).
14. Reconstruir sólo las salidas que cambian de bici → falla `initialized_at` en el caso 11
    (la corregida a mano no entra en la reconstrucción).

### 7. No verificable aquí

El tiempo real en producción: la CPU real y la latencia con la base, que la revisión no
conoce. La medida con cuota de CPU es una emulación sin latencia. Con un número de consultas
constante, la latencia ya no crece con las salidas.

---

## B3 · Estadísticas y la reconstrucción sin cargar los JSON de cada ItemUsage (DEP-03)

### 1. Defecto y medida

- `statistics.py:194` carga como modelos completos todas las ItemUsage del dueño anteriores al
  final del período, con `resolution` y `field_provenance` (JSON). Estadísticas no los lee.
- `usage.py:144`: `_rebuild_locked` carga completas las ItemUsage de todas las salidas que
  recibe.
  - `_rebuild_all_locked` (:188-193) le pasa todas las salidas del dueño, cargadas completas
    en :190.
  - A ella la llaman al montar, cerrar, sustituir o trasladar una pieza, al retirar o
    reactivar, al cambiar un perfil y al revisar una salida (`installations.py:43-44`,
    `ownership.py:169-170` y :241-242, `usage_profiles.py:34-35`, `ride_review.py:282`).
  - `rebuild_usage` (:205-239), que usan el comando y el importador de ProBikeGarage, hace lo
    mismo en :235.
- Medidas de la revisión:
  - 9,6 KiB por fila completa frente a 1,3 KiB sin los JSON. Con 18.510 filas, un pico de
    213,9 MiB frente a 26,0.
  - Pico de un proceso nuevo con 435, 1.285 y 3.085 salidas: Estadísticas 117, 195 y 359 MiB;
    montar una pieza 122, 207 y 390 MiB.
  - Dos Estadísticas a la vez con 3.085 salidas suman 566 MiB, por encima de los 512 MB de la
    instancia de producción.
  - Hoy, con unas 350–435 salidas, son unos 120 MiB por proceso.

### 2. Causa

Las consultas no usan `.only()`, y la reconstrucción completa va en un solo bloque.

### 3. Decisiones

- **D3.1** En `statistics.py:194`, `.only("item_id", "ride_id", "bike_id", "started_at",
  "distance_m", "moving_time_s", "elevation_gain_m")`. Son los campos que se leen de cada
  fila, y cada uno sólo en algunos casos:
  - `item_id`, `started_at` y las tres métricas, siempre (`usages[row.item_id]`, `_select`,
    `_observed` y `_total`);
  - `bike_id`, con el filtro de bici (`_select`), en el reparto por bici de una pieza con el
    uso materializado (:224-225) y en los bloques de montaje en una bici (:235);
  - `ride_id`, sólo con el filtro de pieza y el uso materializado: la búsqueda
    `by_id[row.ride_id]` de D28 (:214).
  - `ride_count` no va: nadie lo lee, porque `_observed` y `_total` cuentan cada fila como
    `Decimal(1)` (:114 y :139).
  - El `.only()` de `maintenance_due.py:196` es el mismo mecanismo, pero **no es un modelo
    que copiar**: allí no hacen falta `bike_id` ni `ride_id`, y aquí sí. Sin ellos, cada fila
    haría una consulta más en los casos de arriba (filtro de pieza o de bici, reparto por
    bici o montajes).
  - Descartada `.defer("resolution", "field_provenance")`: una columna nueva se cargaría sin
    que nadie lo decidiera.
  - Descartado agregar en SQL: Después.
- **D3.2** La reconstrucción va por trozos de `RIDE_CHUNK = 200` salidas, una constante nueva
  en `usage.py`.
  - `_rebuild_locked(owner, rides, *, dry_run=False, context=None)` carga el contexto una vez,
    o recibe el del llamador. Por cada trozo de `rides` carga sus ItemUsage y sus fuentes,
    planifica y escribe.
  - Un cargador nuevo, `_rebuild_ids_locked(owner, ride_ids, *, dry_run=False)`, lee las salidas
    por trozos con `select_for_update()` en orden de pk y comparte un solo contexto. Lo usan
    `_rebuild_all_locked`, `rebuild_usage` y `rebuild_rides_locked` (`strava_sources.py:331-340`),
    que así dejan de cargar todas las salidas de golpe.
  - `rebuild_rides_locked` sigue marcando la materialización cuando reconstruye todas las
    salidas del dueño.
  - La reconstrucción sigue comparando los JSON, porque los necesita.
  - **Desvío del encargo, a sabiendas.** El encargo pide que la reconstrucción completa no
    cargue los JSON de cada ItemUsage. Esta spec los sigue cargando, por trozos: lo pesado
    (las salidas del trozo y sus ItemUsage con sus JSON) queda acotado por el trozo. La memoria
    aún crece un poco con el histórico, por el plan de cada salida y los ids: medido al
    implementar, de 2 a 3 KB por salida (corregido el 27 nov tras la revisión de B8; antes
    decía «no por el histórico»). Motivo: para decidir si una ItemUsage
    cambia, la reconstrucción compara `resolution` y `field_provenance` con lo planificado.
    Alternativa descartada: comparar una huella (abajo). Quien orquesta lo acepta o lo
    rechaza antes de lanzar B3.
  - Por qué 200: con unas 6 piezas por salida (la media medida), un trozo son unas 1.200 filas,
    unos 11,5 MiB; con 20 piezas, unos 38 MiB.
  - Descartadas: comparar una huella en vez de los JSON (cambia la lógica de comparación) y
    confirmar cada trozo (rompe la atomicidad que esperan los llamadores).
- **D3.3** Los trozos no confirman nada por separado: todo sigue en la transacción del
  llamador y bajo el bloqueo del dueño. El orden de bloqueo no cambia: primero el dueño,
  después las salidas en orden de pk.

### 4. Contrato y casos límite

- Estadísticas: el mismo informe y las mismas consultas que hoy, sin ninguna consulta más por
  fila. Ninguna SELECT de `garage_itemusage` trae `resolution` ni `field_provenance`.
- Reconstrucción: los mismos planes y en el mismo orden, el mismo estado final y los mismos
  contadores (`created`, `updated`, `deleted`, `unchanged`) que con un solo trozo. `dry_run`
  no escribe.
- Casos límite:
  - 0 salidas: devuelve `()`;
  - exactamente 200 salidas, 201 y 401;
  - salidas sin inicio: no tienen ItemUsage y se limpian igual;
  - un trozo sin ninguna ItemUsage;
  - otro dueño: intacto;
  - un corte (`SystemExit`) en el segundo trozo: no queda nada escrito, y repetirla da el
    mismo resultado;
  - dos peticiones a la vez: el bloqueo del dueño las ordena.

### 5. Pruebas

`garage/tests_usage_memory.py`:

- `test_statistics_does_not_load_the_usage_json`, de
  `tests_zzrev_despliegue_ver03_estadisticas.py`. La prueba de DEP-06 de ese archivo no se
  copia (Después).
- `test_statistics_queries_do_not_grow_with_usage_rows`: con el uso materializado
  (`rebuild_usage`, que marca `initialized_at`) y una pieza montada en una bici, la misma
  cuenta de consultas con 5 y con 30 salidas por pieza, en tres llamadas: `statistics(owner)`,
  `statistics(owner, item=pieza)` y `statistics(owner, bike=bici)`. Caza un campo que falte
  en `.only()`, porque cada caso lee uno distinto (D3.1).
- `test_statistics_peak_memory_with_1000_rides`: con tracemalloc. Montaje: 1.000 salidas en
  bloque con la procedencia de sus 27 campos, 6 piezas montadas e ItemUsage creadas con
  `rebuild_usage`. El pico de `statistics(owner)` tiene que quedar por debajo de 30 MiB. La
  revisión midió unos 70 MiB con 1.000 salidas en `b8401e6`; el implementador lo vuelve a
  medir antes del arreglo y lo anota.
- `test_full_rebuild_peak_memory_stays_low_with_a_long_history` (antes
  `…_does_not_grow_with_history`; renombrada el 27 nov, porque crece un poco): tracemalloc de un
  `rebuild_usage(owner)` sin cambios, con 1.000 salidas: por debajo de 30 MiB. Hoy, unos 65 MiB
  estimados; se mide antes.
- `test_chunked_rebuild_equals_one_chunk`: 5 salidas con ItemUsage desfasadas (borradas,
  cambiadas y sobrantes) y una sin inicio. Con `RIDE_CHUNK = 2` y con `RIDE_CHUNK = 10_000`,
  cada uno en un savepoint que se deshace, dan los mismos planes, contadores y estado final.
- `test_each_rebuild_chunk_reads_only_its_rides`: con `RIDE_CHUNK = 2` y 5 salidas:
  - 3 SELECT de `garage_itemusage`, cada una con como mucho 2 ids;
  - cada SELECT de `garage_ride` del bucle lleva `FOR UPDATE`;
  - una sola SELECT de `garage_installation`, porque el contexto se carga una vez.
- `test_a_cut_in_the_second_chunk_writes_nothing`.
- Presupuestos existentes que tienen que seguir cumpliéndose:
  - `tests_usage_query_budget.py::test_rebuild_300_rides_20_items_has_bounded_queries_and_same_resolution`:
    ≤ 55 consultas al crear 6.000 ItemUsage y ≤ 30 sin cambios, ahora con 2 trozos;
  - `tests_statistics.py::test_readonly_get_auth_methods_render_and_query_budget`: ≤ 14.
- Vecinos: `tests_usage_rebuild.py`, `tests_usage_materialization.py`,
  `tests_rebuild_usage_command.py`, `tests_statistics.py`, `tests_mobile_stats.py`,
  `tests_installations.py`, `tests_usage_profiles.py` y `tests_strava_sources.py`.

### 6. Mutaciones

1. Quitar `.only()` → falla la del JSON.
2. Quitar `ride_id` de `.only()` → falla la de consultas, en el caso `item=`.
3. Quitar `bike_id` de `.only()` → falla la de consultas, en el caso materializado (reparto
   por bici) y en el caso `bike=`.
4. Quitar `item_id`, `started_at` o una métrica → falla la de consultas en los tres casos.
5. Saltarse el último trozo incompleto → falla la equivalencia.
6. Cargar en cada trozo las ItemUsage de todas las salidas → falla la de lectura por trozo.
7. Quitar `select_for_update()` del trozo → falla la de `FOR UPDATE`.
8. Recargar el contexto en cada trozo → falla la de una sola SELECT de `garage_installation`.

Añadir `ride_count` a `.only()` no es una mutación que haya que cazar: no cambia nada, porque
nadie lo lee.

### 7. No verificable aquí

Cómo cuenta la memoria la instancia de producción y cuándo la reinicia: tracemalloc mide la
memoria de Python, no el RSS. Repetir el ensayo de RSS de la revisión con 3.085 salidas es
opcional.

---

## B4 · Presupuesto de decodificación al leer un FIT (ENT-01)

### 1. Defecto y medida

- `parse_fit` (`importers/fit.py:211-246`) limita los bytes (`MAX_FILE_BYTES` = 15 MiB, :25),
  los mensajes (`MAX_FRAMES` = 500.000, :26, comprobado en :224-225) y las sesiones (:27,
  :241-243). No limita el trabajo: fitdecode decodifica todos los campos de todos los
  mensajes, también los `record` que Garage descarta.
- Lo llaman la previsualización, la ejecución y la reanudación (`import_history.py:65`, :120
  y :144). Cada una decodifica el archivo entero dentro de la petición.
- La revisión midió un FIT de 15.728.453 bytes con mensajes `record` de 255 campos de 1 byte
  y una sesión válida: se **acepta** tras 35,3 s de CPU (35,9 s por la vista).
- El servidor de producción tiene unas 0,1 CPU y corta la petición a los 60 s. La revisión
  comprobó el factor con una cuota del 10 %: 0,51 s de CPU tardan 5,1 s. La columna «con
  0,1 CPU» de abajo multiplica por 10 la CPU medida aquí.
- Medidas de esta spec, del 26–27 nov, en la misma máquina y con CPU de proceso. Las
  «unidades» son las de D4.1:

| archivo sintético | bytes | unidades (D4.1) | CPU hoy | con 0,1 CPU | resultado hoy |
|---|---|---|---|---|---|
| salida de 6 h a 1 Hz, 12 campos por registro, 1 sesión (el control de la revisión) | 734.508 | ≈ 0,37 M (estimado) | 0,7 s | ≈ 7 s | aceptado |
| salida de 9 h a 1 Hz, 25 campos, una vuelta cada 5 min, 3 sesiones (la de referencia, D4.2) | 1.720.551 | 1.070.883 | 2,0 s | ≈ 20 s | aceptado |
| la misma, de 12 h | 2.293.995 | 1.427.823 | 2,7 s | ≈ 27 s | aceptado |
| salida de 24 h a 1 Hz, 12 campos, una vuelta cada 5 min, 3 sesiones | 2.946.132 | 1.559.570 | 3,0 s | ≈ 30 s | aceptado |
| salida de 24 h a 1 Hz, 25 campos, una vuelta cada 5 min, 3 sesiones | 4.587.771 | 2.855.583 | 5,1–5,2 s | ≈ 52 s | aceptado |
| el de la revisión: 61.436 registros × 255 campos y una sesión, justo bajo el tope | 15.728.453 | ≈ 18 M | ≈ 35 s | ≈ 350 s (el servidor corta a los 60 s) | aceptado |
| sólo definiciones: 20.400 de 255 campos y una sesión | 15.728.466 | ≈ 5,2 M | 9,2 s | ≈ 92 s | aceptado |
| arrays: 241 mensajes con 255 campos `uint8[255]` | 15.672.103 | ≈ 2,0 M | 3,6–4,5 s | ≈ 36–45 s | aceptado |
| mixto, dentro de los dos topes: 11.282 registros anchos y 197 mensajes de arrays | 15.699.922 | ≈ 5,0 M | 10,1 s | ≈ 100 s | aceptado |

Con el recuento de D4.1, cada unidad cuesta aquí entre 1,7 y 2,3 µs, sea cual sea el archivo:
registros reales 1,80–1,91; campos anchos 1,90–1,97; definiciones 1,75; arrays 2,29–2,30;
arrays de bytes inválidos (0xFF) 1,71. Por eso un presupuesto de unidades acota la CPU de
cualquier archivo que se acepte: como mucho unos 2,3 µs por unidad aquí, y unos 23 µs con
0,1 CPU.

La salida de 24 h que usan las pruebas tiene estas partes (las de 9 y 12 h son iguales, con
menos registros):
- un `file_id` de actividad;
- `record` (20) con estos 25 campos (`def_num`, bytes, tipo base): (253,4,0x86) (0,4,0x85)
  (1,4,0x85) (2,2,0x84) (3,1,0x02) (4,1,0x02) (5,4,0x86) (6,2,0x84) (7,2,0x84) (13,1,0x01)
  (73,4,0x86) (78,4,0x86) (9,2,0x83) (29,4,0x86) (30,1,0x02) (31,1,0x02) (32,2,0x83)
  (33,2,0x84) (43,1,0x02) (44,1,0x02) (45,1,0x02) (46,1,0x02) (47,1,0x02) (53,1,0x02)
  (81,1,0x02); la de 12 campos usa los 12 primeros;
- un registro por segundo;
- un `lap` (19) de 10 campos cada 300 registros;
- 3 sesiones de ciclismo de 5 campos, como la de la revisión.

### 2. Causa

Los topes cuentan bytes y mensajes, pero el coste crece con los campos decodificados, que
pueden ser hasta 255 por mensaje, y con los bytes de los arrays, que ningún tope cuenta.

### 3. Decisiones

- **D4.1** Presupuesto de decodificación dentro del bucle de `parse_fit`, después de las
  comprobaciones que ya hace cada frame (:224-231).
  - Cada `FitDataMessage` suma `len(frame.fields) + len(frame.chunk.bytes) // 8`: sus campos
    decodificados, más una unidad por cada 8 bytes del mensaje (`chunk` ya existe, porque el
    lector va con `keep_raw_chunks=True`).
  - Cada `FitDefinitionMessage` suma `len(frame.field_defs) + len(frame.dev_field_defs or ())`.
  - Si el total pasa de `MAX_DECODE_UNITS`, llama a `fail('fit_resource_limit', …)`.
  - Por qué los bytes: un array cuesta por byte (0,22–0,30 µs), no por campo. Sin ellos, un
    archivo dentro de los dos topes y de un presupuesto de 3 M de campos costaba 1,95 veces
    la salida de 24 h (el mixto de la tabla). Con 8 bytes por unidad, todos los tipos de
    archivo cuestan lo mismo por unidad.
  - Por qué las definiciones: un archivo sólo de definiciones cuesta 9,2 s y pasaría un
    presupuesto que sólo contara datos.
  - Descartado contar los elementos de cada array (`len(raw_value)`): fitdecode entrega como
    `None` un array de tipo byte con todos los bytes inválidos, y como `str` una cadena, así
    que se colarían sin contar. Los bytes del mensaje no se pueden esconder.
- **D4.2 [052]** `MAX_DECODE_UNITS = 1_500_000`.

| presupuesto | lo peor que se acepta: aquí / con 0,1 CPU | lo más largo que cabe a 1 Hz: 25 campos / 12 campos |
|---|---|---|
| 1.200.000 | 2,8 s / ≈ 28 s | ≈ 10 h / ≈ 18 h |
| **1.500.000 (recomendada)** | 3,5 s / ≈ 35 s | ≈ 12,6 h / ≈ 23 h |
| 2.000.000 | 4,6 s / ≈ 46 s | ≈ 17 h / ≈ 31 h |
| 3.600.000 (la de 24 h y 25 campos, con un 25 % de margen) | 8,3 s / ≈ 83 s: el servidor corta antes | ≈ 30 h / ≈ 55 h |

  - «Lo peor que se acepta» es 2,3 µs por unidad, la más cara medida. Cortes medidos con
    1,5 M: el archivo de la revisión en 2,85 s, el de sólo definiciones en 2,62 s y el de
    arrays en 3,46 s. Con 3,6 M, el de la revisión en 6,88 s.
  - Por qué la recomendada: de estas, es la única que deja lo peor muy por debajo del corte
    de 60 s con la CPU de producción (unos 35 s, y queda sitio para el resto de la petición).
    Es lo que pide ENT-01.
  - Lo que cuesta: rechaza la salida de 24 h con 25 campos (2,86 M) y cualquier salida a
    1 Hz con 25 campos de más de unas 12 h. Pero esa salida tampoco se puede importar en
    producción con ningún presupuesto: sólo decodificarla cuesta unos 52 s con 0,1 CPU, y se
    decodifica dos veces, al previsualizar y al ejecutar, en dos peticiones al borde del
    corte. Para esas salidas queda Strava.
  - Salida de referencia de las pruebas: la de 9 h con 25 campos y 3 sesiones (1,07 M, el
    71 %), que pasa con un 25 % de margen.
  - **El encargo pedía las dos cosas a la vez** («la de 24 h pasa con margen» y «el hostil
    se corta pronto»). Con 0,1 CPU no se cumplen juntas con ningún número. La recomendada es
    la (a) de P3. Alternativas:
    - (b) 3.600.000: cumple la primera en el presupuesto, pero lo peor que se acepta cuesta
      unos 83 s con 0,1 CPU, así que el servidor mata la petición antes de que salte el
      presupuesto: ENT-01 sigue abierto en producción, y la propia salida de 24 h cuesta
      unos 52 s por decodificación.
    - (c) las dos exige bajar el coste por unidad: decodificar sólo los mensajes que usa
      Garage (`file_id` y `session`), saltando los `record` sin decodificarlos. Es cambiar
      el decodificador (un recorrido propio del formato binario junto a fitdecode). Queda en
      Después, salvo que quien orquesta lo haga requisito.
  - Mensaje: «El FIT contiene demasiados datos para importarlo.»
- **D4.3 Descartadas:**
  - cortar por tiempo con `time.monotonic()`: el mismo archivo se aceptaría o no según la
    carga de la máquina, y las pruebas dependerían del reloj;
  - bajar `MAX_FILE_BYTES`: no acota el trabajo por byte (5 MiB de campos anchos son unos
    12 s).
- **D4.4 Un `TypeError` del decodificador es un FIT corrupto, no un 500.** Es una
  ampliación pequeña que trajo la crítica, no un hallazgo de la revisión; quien orquesta la
  puede pasar a Después.
  - fitdecode lanza `TypeError` («can only concatenate str (not "int") to str», en
    `_apply_compressed_accumulation`) cuando un campo de `record` con acumulación, por
    ejemplo el 18, se declara como cadena. Reproducido con un campo de 4 bytes.
  - `decoded_frames` (`importers/fit.py:203-206`) no lo captura y `fit_preview` sólo captura
    `ValidationError` (`history_views.py:54-58`): hoy es un 500 en las tres vistas.
  - Se añade `TypeError` a las excepciones que pasan a `fit_decode_error`. `decoded_frames`
    sólo envuelve el `next()` de la biblioteca, así que no esconde errores de Garage.
    `KeyError` e `IndexError` no se han reproducido y no se añaden.

### 4. Contrato y casos límite

- Un FIT que decodifica como mucho `MAX_DECODE_UNITS` unidades se trata como hoy.
- Uno que pasa de ahí recibe `fit_resource_limit` con ese mensaje, en las tres vistas, y no se
  escribe nada: la previsualización y la ejecución validan antes de escribir, y la reanudación
  no avanza el trabajo.
- En la frontera, exactamente `MAX_DECODE_UNITS` se acepta y una más se rechaza (comparación
  estricta).
- El corte llega durante la decodificación: lo que se rechaza cuesta como mucho
  `MAX_DECODE_UNITS` unidades más un mensaje. Con la recomendada, unos 3,5 s de CPU aquí y
  unos 35 s con 0,1 CPU (estimado con el factor 10; la CPU de producción no está medida). Eso
  es «pronto» en esta spec, y no menos.
- Los errores que se detectan antes de decodificar (vacío, cabecera, tamaño) no cambian.
  Los que se detectan al final del flujo (CRC del archivo, sin sesiones, sin declaración de
  actividad) sólo llegan si el archivo no pasa antes del presupuesto: uno que pasa recibe
  `fit_resource_limit`. Entre los que se detectan a mitad del flujo (demasiados mensajes o
  sesiones, un mensaje que atraviesa el final, un error del decodificador), gana el primero.
- Un `TypeError` del decodificador (D4.4): `fit_decode_error` con su mensaje, y la
  previsualización responde 200, no 500.
- El mismo archivo dos veces, o dos peticiones a la vez: cada una paga como mucho lo mismo,
  porque `parse_fit` no guarda estado.

### 5. Pruebas

`garage/tests_fit_work_budget.py`, que sale de `tests_zzrev_entrada_01_fit_cpu.py`. Usa sus
generadores sintéticos y añade los de las salidas de 9 y 24 h descritas arriba. Cada archivo se
construye una sola vez (`lru_cache`). La CPU de referencia es la de decodificar la salida de
9 h: se mide una sola vez por módulo (con caché), y es la misma decodificación que la prueba
del margen.

| prueba | qué exige |
|---|---|
| `test_the_reference_ride_fits_with_margin` | la de 9 h con 25 campos se acepta con sus 3 sesiones con `MAX_DECODE_UNITS` parcheado a `int(0.8 * MAX_DECODE_UNITS)` (margen de al menos un 25 %); una sola decodificación |
| `test_a_real_six_hour_ride_still_imports_quickly` | el control de la revisión |
| `test_a_24_hour_ride_of_25_fields_is_refused_with_the_message` | `fit_resource_limit` y el mensaje: fija la decisión [052]; cambia si se elige otra |
| `test_the_widest_file_under_the_cap_is_refused_early` | `fit_resource_limit`, con una CPU (`time.process_time`) de como mucho 2 veces la de referencia |
| `test_a_file_of_definitions_only_is_refused_early` | lo mismo |
| `test_a_mixed_file_of_fields_and_arrays_is_refused_early` | registros de 255 campos de 1 byte hasta un 90 % del presupuesto, y después arrays de tipo byte con todos los bytes a 0xFF hasta `MAX_FILE_BYTES`: lo mismo |
| `test_the_decode_budget_boundary` | con `MAX_DECODE_UNITS` parcheado a las unidades exactas de un FIT pequeño válido, calculadas a mano según D4.1 y desglosadas en la prueba, se acepta; con una menos, se rechaza |
| `test_a_string_in_an_accumulated_record_field_is_a_decode_error` (D4.4) | `parse_fit` da `fit_decode_error`; por la vista de previsualización, 200 y el mensaje |
| `test_a_signed_in_preview_of_the_widest_file_answers_with_the_error` (la de la vista de la revisión) | 200, el mensaje en la página y una CPU de como mucho 2 veces la de referencia |

- Por qué 2 veces: el corte medido frente a la referencia es de 1,45 con el archivo de la
  revisión, 1,33 con el de sólo definiciones y 1,76 con el de arrays. Sin presupuesto, el de
  la revisión cuesta unas 18 veces.
- La prueba de la revisión exigía menos de 5 s absolutos. Pasa a la comparación con la salida
  de referencia, que no depende de la máquina.
- Coste: unos 20 s de CPU en total (estimado). Se anota en TESTING.md (B8).
- Vecinos: `tests_fit_import.py`, `tests_history.py` y `tests_import_runs.py`.

### 6. Mutaciones

1. Quitar el presupuesto → fallan las del archivo ancho, el de sólo definiciones, el mixto, la
   de 24 h y la de la vista.
2. Contar sólo los datos → falla la de sólo definiciones.
3. No sumar los bytes, o contar los elementos de los arrays en vez de los bytes → falla la del
   mixto.
4. Cambiar `>` por `>=` → falla la frontera.
5. Contar por mensaje en vez de acumular → fallan las de los archivos hostiles.
6. Otro código de error → fallan las que lo comprueban.
7. Bajar `MAX_DECODE_UNITS` a 1.300.000 → falla la del margen (el 80 % es 1,04 M, menos que
   1,07 M).
8. Subirlo a 3.000.000 → falla la de 24 h.
9. Quitar `TypeError` de las excepciones capturadas → falla la de la cadena.

### 7. No verificable aquí

- La CPU de producción. Las cifras «con 0,1 CPU» multiplican por 10 la CPU de esta máquina,
  el factor que midió la revisión con la cuota. No son una medida en producción, y no
  incluyen la latencia ni el resto de la petición.
- Con la recomendada, el presupuesto acota lo peor que se acepta a unos 35 s con esa CPU,
  pero no lo hace barato. La salida de referencia de 9 h cuesta unos 20 s por decodificación,
  y se decodifica dos veces (al previsualizar y al ejecutar).
- Los FIT reales más largos del dueño no están en el repositorio. Hay que probar su
  previsualización antes de prod (garage-052); si alguno se rechaza, es el dato para revisar
  D4.2.

---

## B5 · Fotos: almacenamiento antes de procesar y menos memoria (ENT-02)

### 1. Defecto y medida

- `photos.py` (servicio), :213-214: `upload_photo` procesa la foto (`process_photo`) antes de
  entrar en `_storage(storage)`, que es donde descubre que no hay almacenamiento
  (`photo_storage_unavailable`).
  - Hoy no hay bucket (garage-010), así que cada subida paga el procesado y luego falla.
  - La prueba de la revisión lo muestra: sin almacenamiento, `process_photo` se ejecuta una
    vez.
- `photos.py` (procesado), :96-108:
  - carga la imagen entera (`image.load()`, :99);
  - `exif_transpose` la copia (:100);
  - `convert` la vuelve a copiar (:104);
  - y sólo después la reduce a 2.000 px (:107-108).
  - `MAX_DECODED_PIXELS` vale 25 MP (:17).
- Medidas de esta spec (crecimiento del VmHWM de un proceso nuevo, en MB). «Reordenado» es el
  orden de D5.2 con un `thumbnail` en sitio, probado en una copia fuera del repo. La versión
  final de D5.2 reduce con `resize` a un tamaño calculado, en el mismo orden; el implementador
  vuelve a medir antes de fijar los umbrales.

| foto sintética | hoy | reordenado | umbral de la prueba |
|---|---|---|---|
| JPEG 6.000 × 4.000 (24 MP) | +317 | +61 (+134 sin `draft`) | ≤ 100 |
| JPEG 4.000 × 3.000 (12 MP) | +174 | +82 (lo mismo sin `draft`, que no la reduce) | ≤ 120 |
| PNG RGB 5.000 × 5.000 | +341 | +150 | ≤ 220 |
| PNG RGBA 4.000 × 3.000 | +219 | +127 | ≤ 170 |
| PNG RGBA 5.000 × 5.000 (110 KB) | +436 | +245 | ≤ 320 |
| WebP RGBA 4.000 × 4.000 | +418 | +295 | ≤ 360 |
| PNG de paleta 5.000 × 5.000 | +293 | +293 (mismo orden) | ≤ 330 (guarda: pasa hoy) |

Con el `thumbnail` en sitio, algunas dimensiones cambiaban en 1 px: 4.000 × 2.667 con
orientación 6 daba 1.334 × 2.000 en vez de 1.333 × 2.000, 4.000 × 3.001 con orientación 6
daba 1.501 en vez de 1.500, y 4.001 × 4.000 daba 2.000 × 1.999 en vez de 2.000 × 2.000. La
versión final de D5.2 da las dimensiones de hoy. Se comprobó en un prototipo fuera del repo
con esos casos, con 6.000 × 4.000 en las orientaciones 3, 5, 6 y 8, y con 2.400 × 1.601 en la
7: mismas dimensiones y mismos colores en las esquinas.

### 2. Causa

El orden de las operaciones.

### 3. Decisiones

- **D5.1** En `upload_photo`, después de la autorización (`_target` y `_replacement`, como
  hoy) y antes de leer la imagen, se comprueban `_limits()` (la configuración de las cuotas)
  y `with _storage(storage) as backend:`. `process_photo(source)` pasa dentro del `with`, antes
  de `_reserve`. La respuesta y el mensaje son los de hoy: «El almacenamiento de fotos no está
  disponible.» Descartada: no ofrecer el formulario mientras no haya almacenamiento, porque
  cambia la pantalla (Después, con garage-010).
- **D5.2** En `process_photo`, después de `_validate_size(image)`:
  - Se guardan el tamaño original y la orientación EXIF, leída como la lee `exif_transpose`:
    `image.getexif().get(ExifTags.Base.Orientation, 1)`.
  - `image.draft(None, (MAX_LONG_EDGE, MAX_LONG_EDGE))`, que devuelve `(modo, caja)` o
    `None`. Sólo lo usa JPEG: decodifica a 1/2, 1/4 o 1/8 sin bajar de 2.000 px por lado, y
    con `None` no cambia el modo. Una JPEG de 4.000 × 3.000 no se reduce, porque la escala es
    `min(4000 // 2000, 3000 // 2000) = 1`.
  - `image.load()`.
  - **Reducción temprana**, si el modo es `RGB`, `RGBA`, `L`, `LA` o `CMYK` **y**
    `'transparency' not in image.info`:
    - el tamaño final se calcula sobre el original ya orientado (ancho y alto cambiados con
      las orientaciones 5–8), con `_fitted_size(width, height)`. Es una copia de la regla de
      `Image.thumbnail` de Pillow (`preserve_aspect_ratio`), con una prueba de paridad;
    - ese tamaño se vuelve a cambiar de orden para la imagen sin girar y, si hay que reducir,
      `image.resize(tamaño, LANCZOS, box=caja del draft, reducing_gap=2.0)`, como hace
      `thumbnail` por dentro;
    - después, `exif_transpose` y `convert` sobre la imagen ya reducida. `resize` conserva
      `info`, así que la orientación sigue ahí.
  - Siguen el orden de hoy, con el `thumbnail` de :107-108, la paleta (`P` y `PA`), el modo
    `1`, `RGB` o `L` con color transparente (el `tRNS` de PNG, que Pillow deja en
    `info['transparency']`) y cualquier otro modo. El motivo es la regla de :105-106 (alfa
    suave):
    - Pillow redimensiona la paleta con NEAREST;
    - reducir antes un RGB o un L con color transparente mezcla ese color con sus vecinos, y
      los píxeles mezclados dejan de ser transparentes después de `convert('RGBA')`: queda un
      borde opaco oscuro en vez del alfa suave (medido: hoy hay alfa intermedio; reduciendo
      antes, ninguno, y píxeles opacos como (4,2,1,255));
    - `tests_photos.py::test_large_palette_transparency_uses_smooth_alpha_resampling` lo fija
      para la paleta, y una prueba nueva para RGB y L.
  - Por qué no `thumbnail` sobre la imagen sin girar: redondea sobre las dimensiones que
    tiene en ese momento. La regla de Pillow no es simétrica al cambiar ancho por alto, y
    sobre la imagen que deja `draft` (que redondea hacia arriba) tampoco da lo mismo.
- **D5.3** No hay tope de píxeles nuevo: qué fotos se aceptan es una decisión de producto que
  va con el bucket (P1). Lo que queda después de D5.2 está en la tabla: PNG y WebP RGBA
  grandes, y la paleta.

### 4. Contrato y casos límite

- Sin almacenamiento, o con las cuotas mal configuradas: `photo_storage_unavailable` sin leer
  ni decodificar la imagen, y nada guardado.
  - Con un destino ajeno, 404 antes, como hoy.
  - Sin almacenamiento, una foto inválida recibe ahora «no disponible» en vez del error de la
    imagen. Es lo esperado.
- Con almacenamiento:
  - el mismo formato que hoy (WebP sin metadatos) y las mismas dimensiones que hoy en
    cualquier foto, no sólo en las de las pruebas existentes: orientaciones EXIF 1–8,
    reescalado, panorámicas, transparencias, color transparente, paleta, gris y CMYK;
  - los píxeles de una foto reducida pueden cambiar un poco, por el escalado DCT de JPEG y
    porque la reducción va antes del giro.
- Una foto de 2.000 px o menos no se reduce, como hoy.
- Dos subidas a la vez: cada proceso paga su pico, que D5.2 baja (tabla).

### 5. Pruebas

`garage/tests_photo_cost.py`, que sale de `tests_zzrev_entrada_02_fotos.py`. Lleva
`django_db(transaction=True)`, porque `upload_photo` se niega a ejecutarse dentro de una
transacción.
- `test_without_storage_the_upload_is_refused_before_decoding_the_image`: la de la revisión.
- `test_invalid_quota_config_refuses_before_decoding`: con `process_photo` parcheado. Amplía
  `tests_photos_domain.py:311-316`.
- `test_one_photo_stays_under_its_memory_budget`: parametrizada con los umbrales de la tabla.
  Mide el VmHWM en un proceso nuevo, no `ru_maxrss`: un hijo de pytest hereda el pico del
  padre, una trampa que documentó la revisión.
- `test_a_rotated_24_mp_jpeg_keeps_orientation_and_size`: una JPEG de 6.000 × 4.000 con
  orientación 6 da 1.333 × 2.000, con los cuadrantes en su sitio. Pasa por `draft`, la
  reducción y el giro.
- `test_output_size_is_todays`, parametrizada, con los valores de hoy escritos a mano:
  4.000 × 2.667 con orientación 6 da 1.333 × 2.000; 4.000 × 3.001 con orientación 6,
  1.500 × 2.000; 4.001 × 4.000, 2.000 × 2.000.
- `test_fitted_size_follows_pillow`: `_fitted_size` frente a `Image.thumbnail` sobre imágenes
  de modo `1` (baratas), en una muestra de tamaños de 1.990 a 6.200 px de ancho con varias
  proporciones, panorámicas y de 1 px de alto.
- `test_every_orientation_of_a_large_photo_by_quadrant`: una JPEG de 2.400 × 1.601 con
  cuadrantes de colores, en las orientaciones 1 a 8. Pasa por la reducción temprana (la
  prueba de hoy usa 80 × 60, que no se reduce), y los cuadrantes y las dimensiones son los de
  hoy.
- `test_rgb_and_grey_png_with_a_transparent_colour_keep_smooth_alpha`: PNG RGB y L de
  4.000 × 40 guardados con `transparency=`: en el borde hay alfa intermedio y ningún píxel
  opaco oscuro.
- Vecinos: `tests_photos.py`, `tests_photos_domain.py`, `tests_photo_views.py`,
  `tests_photo_cleanup.py` y `tests_storage.py`.

### 6. Mutaciones

1. Procesar antes de comprobar el almacenamiento → falla la del orden.
2. Quitar el `_limits()` previo → falla la de las cuotas.
3. Quitar el `draft` → falla la JPEG de 24 MP (+134 MB frente a 100). En la de 12 MP es
   equivalente: `draft` no la reduce.
4. Volver a reducir después de `convert` → fallan PNG RGB 5.000² y RGBA 12 MP.
5. Reducir antes también la paleta → falla la prueba existente de la paleta.
6. Reducir antes también con color transparente → falla la de `tRNS`.
7. `thumbnail` en vez de `resize` al tamaño calculado → falla `test_output_size_is_todays`.
8. Calcular el tamaño sin cambiar ancho por alto en las orientaciones 5–8 → fallan la de
   tamaño con orientación 6 y la de las orientaciones.
9. Otra regla de redondeo en `_fitted_size`, por ejemplo `round` → falla la de paridad.
10. `draft("L", …)` → la JPEG en color sale gris: fallan
    `test_all_exif_orientations_by_quadrant_pixels`, la de las orientaciones y la de 24 MP
    girada.

### 7. No verificable aquí

La memoria de la instancia de producción y cómo la cuenta, y un bucket real (garage-010).

---

## B6 · Longitud máxima de las notas (ENT-03)

### 1. Defecto y medida

- Ningún campo `notes` de los formularios web tiene longitud máxima, salvo «Montar pieza»
  (`part_forms.py:22`, 500) y «Posponer» (`snooze_forms.py:78`, 200).
- Los de `ModelForm` salen de `models.TextField(blank=True)` (`models.py:49`, :86, :162, :236,
  :285, :346, :499 y :838; `Ride`, :651).
- Los declarados a mano tampoco tienen límite: `web_forms.py:236` (montaje), `usage_forms.py:25`
  (perfil) y `history_forms.py:128` (salida manual y su corrección).
- El único tope es el de Django para el cuerpo de la petición: 2,5 MiB.
- Medido por la revisión: 2.000.000 de caracteres aceptados en las cuatro rutas probadas. Un
  envío guardó 2,5 MB de notas, sin comprimir. Unos 209 envíos llenan 0,5 GiB.

### 2. Causa

El formulario hereda el `TextField` sin límite, y nadie le puso uno.

### 3. Decisiones

- **D6.1 [052]** Como máximo 5.000 caracteres.
  - Se cuentan después de quitar los espacios de los extremos, como en todo `CharField`.
  - Cada salto de línea cuenta como uno, aunque el navegador envíe `\r\n`.
  - El mensaje es el de longitud en español que ya pone `spanish_fields`
    (`maintenance_forms.py:93`): «Como máximo 5000 caracteres.»
  - Sin atributo `maxlength` en la página: el navegador cortaría sin avisar un texto pegado
    más largo, y cuenta los saltos de línea de otra forma que el servidor. Con el error, el
    texto vuelve entero para que la persona lo acorte.
  - Alternativa: `maxlength`, como en los campos de nombre. Es coherente con ellos, pero pierde
    texto sin avisar.
- **D6.2 Un solo sitio.** `NOTES_MAX_LENGTH = 5000` y `limit_notes(form)`, en
  `maintenance_forms.py`, junto a `spanish_fields`.
  - Si el formulario tiene un campo `notes` que es un `forms.CharField` sin `max_length`, le
    pone el `max_length` y un validador propio: un `MaxLengthValidator` que cuenta `\r\n` como
    uno, con el código `max_length`.
  - Lo llaman `SpanishWebMixin.__init__` (:167-169) y `ManualRideForm.__init__`, después de
    `ride_fields` (`history_forms.py:142-147`), porque esos campos se añaden después del mixin.
  - Los límites propios menores (500 y 200) no se tocan.
  - No pone `maxlength` en el widget: cambia `max_length` después de construir el campo, así
    que `widget_attrs` ya no actúa. Un `forms.CharField(max_length=5000)` nuevo sí lo pondría;
    una prueba lo vigila (§5).
- **D6.5 La corrección de una salida sólo limita las notas que corrige.**
  `RideCorrectionForm` (`history_forms.py:172-199`) rellena `notes` con la nota guardada y
  valida todos los campos, sea cual sea su acción. Con el límite tal cual, una nota guardada
  de más de 5.000 caracteres impediría corregir cualquier otro campo de la salida (la
  distancia, por ejemplo) aunque la acción de las notas fuera «Mantener valor y procedencia».
  - Por eso, en ese formulario, el límite sólo se aplica cuando `notes_mode == 'set'`. Con
    «Mantener» o «Quitar corrección manual», el texto enviado no se guarda, así que no se
    valida su longitud.
  - Cómo se hace queda para quien implementa (por ejemplo, comprobar la longitud en `clean()`
    según la acción, en vez de dejar el validador en el campo), con el mismo mensaje y código.
- **D6.3 Sin migración y sin tocar los modelos.** Descartados: `TextField(max_length=5000)` en
  el modelo, porque Django genera una migración `AlterField` aunque no tenga SQL, y un
  `CheckConstraint`, que también la necesita.
- **D6.4 Otros caminos que escriben notas, y por qué quedan fuera:**
  - el importador de ProBikeGarage (`probikegarage_import.py:248`, :257, :283 y :311): es un
    comando del operador sobre la exportación del propio dueño y se usa una vez; recortar
    perdería sus datos;
  - la semilla de la demo: datos sintéticos;
  - el admin: sólo lo usa personal de confianza, y limitarlo exige el límite en el modelo, con
    migración;
  - los servicios llamados desde código.

  Strava y FIT no escriben notas. `Ride.notes` sólo sale de una corrección manual: en
  `_recalculate` (`rides.py:110-143`), `notes` no es un campo de fuente. Ni `OBSERVED` ni
  `STATISTICS_OBSERVED` (`strava_sources.py:64-73`) leen la descripción de Strava, y el FIT
  sólo lee campos de la sesión.

### 4. Contrato y casos límite

- Rutas con notas (22):
  - `bike-create`, `bike-edit`, `item-create`, `item-edit`, `item-used-create`;
  - `category-create`, `category-edit`;
  - `installation-create`, `installation-edit`, `baseline-create`, `baseline-edit`;
  - `service-type-create`, `service-type-edit`, `service-event-create`, `service-event-edit`,
    `maintenance-rule-create`, `maintenance-rule-edit`;
  - `usage-profile-create`, `usage-profile-revise`, `usage-profile-history`;
  - `history-manual-create`, `history-manual-edit`.
- Con límite propio: `item-part-create` (500), y `maintenance-rule-snooze`, `bike-snooze` e
  `item-snooze` (200).
- En todas: 5.000 caracteres se guardan. Con 5.001, la página vuelve con el error bajo
  «Notas», y ninguna fila se guarda ni cambia. 5.000 caracteres con saltos `\r\n` se guardan.
  Las notas vacías siguen permitidas.
- Una nota ya guardada de más de 5.000 caracteres obliga a acortarla al editar ese objeto
  (P2). Puede venir de antes de 054 (los formularios no tenían límite, y la base local de la
  demo tiene datos dados de alta así), del importador o del admin.
- En la corrección de una salida (`history-manual-edit`), sólo si se corrigen las notas
  (D6.5): con «Mantener», una nota guardada de 6.000 caracteres no impide corregir la
  distancia y se conserva tal cual; con «Corregir manualmente», 5.001 caracteres se rechazan
  y 5.000 se guardan.
- 5.000 emojis se guardan: se cuentan caracteres, no bytes, así que ocupan como mucho
  20.000 bytes.

### 5. Pruebas

`garage/tests_notes_limit.py`, que sale de `tests_zzrev_entrada_03_notas.py`. Usa datos válidos
de cada ruta (los helpers de las suites vecinas; para editar, el objeto del recorrido de B7):
- `test_notes_of_5001_characters_are_refused`: parametrizada por las 22 rutas; en
  `history-manual-edit`, con la acción de las notas en «Corregir manualmente».
- `test_notes_of_5000_characters_are_saved`: las mismas rutas, y otra vez con `\r\n`.
- `test_a_ride_correction_keeping_a_long_note_is_not_blocked` (D6.5): una salida con una nota
  de 6.000 caracteres guardada con el ORM; corregir su distancia con la acción de las notas en
  «Mantener» se guarda, y la nota no cambia. Con «Quitar corrección manual», tampoco hay error
  de longitud.
- `test_what_one_request_can_store`: la de la revisión, ≤ 20.000 bytes según
  `pg_column_size`.
- `test_every_page_with_notes_is_covered`: el recorrido de B7 junta las rutas cuyo HTML tiene
  un control `name="notes"`. Ese conjunto tiene que ser igual a las 22 más las 4 con límite
  propio, así que una página nueva con notas y sin prueba hace fallar esta. Además, el control
  de notas de las 22 no lleva `maxlength` (D6.1).
- `test_own_lower_limits_are_kept`: montar pieza sigue en 500 y posponer en 200. Envía 5.001
  caracteres y exige exactamente un error, «Como máximo 500 caracteres.» (o el de 200): si el
  límite de 5.000 se aplicara también a esos campos, aparecería un segundo error.
- Vecinos: `tests_spanish_forms.py`, `tests_forms.py`, `tests_secondary_forms.py`,
  `tests_baseline_forms.py`, `tests_usage_views.py`, `tests_history.py`, `tests_maintenance.py`,
  `tests_parts.py` y `tests_snoozes.py`.

### 6. Mutaciones

1. Quitar la llamada del mixin → fallan las rutas de `ModelForm`, montaje y perfil.
2. Quitar la de `ManualRideForm` → fallan las dos de salida manual.
3. Poner 5.001 o 4.999 → falla una de las dos fronteras.
4. Contar `\r\n` como dos → falla la de saltos de línea.
5. Poner `max_length` sin el validador → fallan todas las de rechazo.
6. Aplicar el límite también al campo que ya tiene uno → falla la de límites propios, por el
   segundo error. (Con sólo 501 caracteres sería equivalente: el validador de 500 sigue ahí.
   En posponer lo es siempre, porque `SnoozeForm` no usa el mixin y nunca llama a
   `limit_notes`; la caza el caso de montar pieza.)
7. Declarar el campo como `forms.CharField(max_length=5000)` nuevo → falla la de cobertura,
   por el `maxlength`.
8. Validar las notas de la corrección sea cual sea su acción → falla la de la nota larga
   conservada.
9. No validarlas tampoco con «Corregir manualmente» → falla la de 5.001 en
   `history-manual-edit`.

### 7. No verificable aquí

- La cuota real de la base de producción.
- Si alguna nota importada de ProBikeGarage pasa de 5.000 caracteres: los datos reales no se
  miran en esta tarea. Lo puede comprobar quien tenga permiso con un
  `SELECT max(length(notes))` de sólo lectura en cada tabla de la base local de la demo.

---

## B7 · `no-store` en todas las páginas privadas (ACC-05)

### 1. Defecto y medida

- De las 65 páginas privadas que responden 200 al dueño, 38 no llevan `Cache-Control` y salen
  de 20 funciones de vista (prueba de la revisión). En un navegador compartido, «Atrás»
  después de salir puede enseñar la página de la persona anterior.
- Otras 10 vistas que sólo admiten POST tampoco lo llevan, ni en sus redirecciones ni en sus
  errores.

### 2. Causa

El mecanismo que ya existe es `@never_cache` vista a vista. Lo llevan 23 vistas de Garage: 21
privadas (el panel, Más, Añadir, la exportación, piezas, vida útil, revisión, posponer,
Estadísticas, la página de Strava, mantenimiento y fotos), más `appearance`
(`app_views.py:75`, sin sesión) y `sync_all` (`strava_views.py:139`, con token). A estas 30
no se les puso.

En 12 de las 21 privadas va encima de `@login_required`. En las otras 9 va debajo: las 4 de
mantenimiento (`maintenance_views.py:28-29`, …), las 3 de fotos (`photo_views.py:23-24`, …) y
las 2 de Estadísticas (`statistics_views.py:197-198`, …). En esas 9, la redirección al login
sin sesión sale sin `no-store`. No lleva datos privados, y no se reordenan: sería alcance de
más.

### 3. Decisiones

- **D7.1** `@never_cache` en las 30 vistas, justo encima de `@login_required`, como en
  `views.index` (`views.py:73-76`) y `strava_page`.
  - Con GET (20):
    - `views.py`: :83 `inventory_list`, :121 `inventory_detail`, :312 `inventory_edit`,
      :363 `retire`, :414 `installation_edit`, :434 `installation_action` y :500
      `baseline_edit`;
    - `history_views.py`: :28 `history`, :49 `fit_preview`, :103 `import_run`, :135
      `bike_batch`, :153 `manual_ride` y :172 `source_withdraw`;
    - `usage_views.py`: :30 `profile_list`, :39 `profile_detail`, :48 `profile_edit`, :87
      `ride_list` y :127 `ride_detail`;
    - `strava_views.py`: :231 `source_separate` y :268 `source_merge`.
  - Sólo POST (10): `category_views.py:24` `starter`; `history_views.py:67` `fit_execute` y
    :122 `import_cancel`; `strava_views.py:104` `strava_sync`, :165 `strava_import`, :199
    `gear_link`, :218 `strava_remove` y :294 `source_keep`; `usage_views.py:154`
    `override_delete`; y `views.py:401` `reactivate`.
  - Las líneas son las del `def`.
- **D7.2** Una prueba de guarda recorre todas las rutas, así que una página nueva sin la
  cabecera la hace fallar.
- **Alternativa, no elegida: un middleware** que añada la cabecera a toda respuesta de
  `/garage/` con sesión.
  - A favor: un solo sitio, imposible de olvidar.
  - Coste: una clase nueva y su alta en `MIDDLEWARE` de los tres módulos de ajustes, uno de
    ellos el de producción, que esta tarea no toca.
  - Tiene que excluir los archivos públicos de la app y el endpoint con token.
  - Deja dos mecanismos a la vez, porque 21 vistas privadas ya lo llevan.
  - Con la prueba de guarda, olvidarlo ya no pasa en silencio.

### 4. Contrato y casos límite

- Toda respuesta de una vista privada de Garage **a una petición con sesión** lleva
  `no-store`: el 200, el 302, el 405 y el 200 de un formulario con errores.
- Los archivos públicos de la app (`manifest`, `service-worker` y `offline`) conservan su
  caché.
- `photo-content` conserva `private, no-store` y `no-referrer`.
- `strava-sync-all` (con token y sin sesión) ya lo lleva.
- El 404 de un objeto ajeno no cambia.
- Sin sesión, la redirección al login lo lleva en las 30 vistas nuevas y en las 12 que ya lo
  tenían encima de `@login_required`, porque allí el decorador va por encima. En las 9 que lo
  tienen debajo, no (§2). Ni el contrato ni la prueba de guarda lo exigen sin sesión.

### 5. Pruebas

`garage/tests_private_cache.py`, que sale de `tests_zzrev_acceso_05_cache.py`. Usa un helper
nuevo, `garage/test_routes.py`, con el fixture de un objeto de cada tipo y el recorrido; B6 lo
reutiliza. pytest no lo recoge como prueba, porque `python_files` sólo toma `tests.py` y
`tests_*.py`.
- `test_every_private_garage_route_says_no_store`:
  - hace un GET como dueño a todas las rutas, salvo las públicas;
  - las rutas con pk llevan un objeto real, también de foto (`PhotoStorageObject` y `Photo`
    creados con el ORM), de gear de Strava y de excepción de uso;
  - toda respuesta tiene que llevar `no-store`;
  - una ruta que responde 404 o 500, o que no tiene objeto en el mapa, hace fallar la prueba
    con su nombre, así que una página nueva no se salta en silencio;
  - sólo `strava-sync-all` queda fuera, con su motivo: responde 404 sin token por diseño y ya
    lleva `never_cache`;
  - recorre al menos 60 rutas.
- `test_public_app_files_stay_cacheable`: el manifest, `sw.js` y la página sin conexión no
  llevan `no-store`.
- Los 5 ejemplos de la revisión no se copian, porque el recorrido ya los cubre.
- Vecinos: `tests_views.py`, `tests_mobile_*.py`, `tests_history.py`, `tests_usage_views.py`,
  `tests_strava_views.py`, `tests_ui_guards.py` y cualquier prueba que mire cabeceras.

### 6. Mutaciones

1. Quitar `@never_cache` de una vista con GET, por ejemplo `inventory_detail` → falla.
2. Quitarlo de una vista sólo POST, como `gear_link` → falla (el 405 sale sin la cabecera).
3. Poner `never_cache` al `manifest` → falla la de los archivos públicos.
4. Quitar una entrada del mapa de objetos → falla (404).

### 7. No verificable aquí

Lo que hace cada navegador con la caché de «Atrás» (bfcache) ante `no-store`: el cliente de
pruebas sólo ve la cabecera.

---

## B8 · Documentación

Qué cambia a la vista del usuario o de quien opera, y dónde se documenta:

| cambio | mensaje | documento |
|---|---|---|
| Retirar una bici en Strava ya no recalcula sus salidas; vincular, desvincular o cambiar la bici recalcula por lotes | ninguno nuevo; «Sus salidas y contadores se recalcularon.» sigue siendo cierto | `docs/garage-domain.md:607-610` («Precedencia») |
| Estadísticas y la reconstrucción usan menos memoria | ninguno | `docs/garage-domain.md`, junto a la materialización del uso |
| FIT: presupuesto de 1.500.000 unidades de decodificación (un campo, u 8 bytes del mensaje); lo más largo que cabe a 1 Hz son unas 12 h con 25 campos por registro o unas 23 h con 12; un `TypeError` del decodificador ya no da un 500 | «El FIT contiene demasiados datos para importarlo.» y, para el `TypeError`, el de hoy de FIT corrupto | `docs/garage-context.md:219` (límites del parser) y el apartado FIT de `docs/garage-data-sources.md` (:44) |
| Fotos: sin almacenamiento no se procesan; las JPEG se decodifican reducidas | «El almacenamiento de fotos no está disponible.» (el texto de hoy, que ahora llega antes) | `docs/garage-context.md:71-72` y el flujo de subida de `docs/garage-storage.md` |
| Notas: como máximo 5.000 caracteres en los formularios, no en la base | «Como máximo 5000 caracteres.» | `docs/garage-domain.md`, en la tabla de entidades |
| Páginas privadas con `no-store` | ninguno | `docs/garage-domain.md` (una línea) |

- En TESTING.md, una sección «garage-054» con:
  - los archivos de prueba nuevos;
  - los lentos: unos 20 s de CPU los del FIT (estimado), y los subprocesos de fotos;
  - el comando de las medidas con la CPU limitada;
  - el informe `docs/validation/garage-054.json`.
- Comprobación final: buscar en `docs/` que ningún texto diga ya que retirar en Strava
  recalcula las salidas.

---

## Después

- «Quitar lo sincronizado» y la purga a 30 días: borrar en bloque. Hoy son unas 5 consultas
  por salida en una sola transacción.
- Estadísticas, fichas y panel: agregar en SQL, porque su CPU crece con el histórico.
- FIT de muchas sesiones: dejar de abrir sesiones pasado un tope de tiempo, y continuar
  después.
- Posponer en bloque: validar y crear los aplazamientos en lote.
- Ficha mensual de una pieza (`monthly.py:84`): `.only()`, como en B3.
- FIT: decodificar sólo los mensajes que se usan. Es lo único que permitiría importar en
  producción una salida de 24 h a 1 Hz con 25 campos por registro (D4.2, alternativa c).
- Fotos: un tope de píxeles para PNG y WebP, y no ofrecer «Añadir foto» sin almacenamiento
  (con garage-010).
- Notas: límite también en el admin o en la base (migración aditiva), y cuotas de filas o de
  bytes por usuario.

## Preguntas al dueño

- **P1 (B5). ¿Un tope de píxeles para PNG y WebP?**
  - (a) **Recomendada:** decidirlo con el bucket (garage-010). Después de B5, sin
    almacenamiento no se procesa ninguna foto.
  - (b) 12 MP ya para PNG y WebP; JPEG sigue en 25 MP. Baja el peor caso medido de +245 y
    +295 MB a unos +130, pero rechaza capturas de pantalla grandes: una de 5K tiene 14,7 MP.
- **P2 (B6). ¿Qué pasa con una nota ya guardada de más de 5.000 caracteres?**
  - (a) **Recomendada:** al editar el objeto, hay que acortarla. Es una sola regla.
  - (b) Aceptarla sin cambios mientras no se toque. El validador tendría que comparar con el
    valor guardado: más código, y una regla con excepción.
  - Con cualquiera de las dos, en la corrección de una salida la nota sólo se valida si se
    corrige (D6.5): no impide corregir otro campo.
- **P3 (B4). ¿Qué FIT largos tiene que aceptar Garage?** Con la CPU de producción no se
  puede a la vez aceptar una salida de 24 h a 1 Hz con 25 campos por registro y cortar pronto
  un archivo hostil (D4.2).
  - (a) **Recomendada:** 1.500.000 unidades. Lo peor que se acepta cuesta unos 35 s con
    0,1 CPU; caben unas 12 h con 25 campos, o unas 23 h con 12. Lo más largo, por Strava.
  - (b) 3.600.000 unidades: la de 24 h y 25 campos cabe en el presupuesto, pero en producción
    tarda unos 52 s por decodificación, y lo peor que se acepta, unos 83 s: el servidor corta
    antes y ENT-01 sigue abierto.
  - (c) Decodificar sólo los mensajes que se usan, como requisito antes de prod: permite las
    dos cosas, con un decodificador propio del formato junto a fitdecode. Es una tarea
    aparte.

---

## Crítica

Crítica adversarial del borrador, el 26–27 nov 2026, con pruebas de medida fuera de la suite
(no se copian al repo). Cada hallazgo se intentó refutar primero contra el código de
`b8401e6`. En esta pasada se volvió a medir lo que cambia las decisiones, también fuera del
repo: el recuento de D4.1 sobre los archivos sintéticos de B4 (CPU por unidad y cortes), el
color transparente y las dimensiones de B5 con un prototipo, y el `TypeError` de fitdecode.
Ningún hallazgo quedó refutado; dos se aceptan con otro remedio o con el alcance a decidir.

| id | gravedad | qué decía | aceptado o refutado | qué cambió |
|---|---|---|---|---|
| C-01 | bloqueante | Con 0,1 CPU, 3 M de campos no cortan el FIT hostil antes de los 60 s del servidor (unos 63 s), y la salida de 24 h llega casi a ellos (unos 52 s por decodificación). D4.2 lo daba por resuelto | Aceptado: salía de las cifras de la propia §7 | D4.2 reescrita como compromiso [052], con la columna «con 0,1 CPU» en §1 y una tabla de opciones. Recomendada: 1.500.000 unidades (lo peor que se acepta, unos 35 s con 0,1 CPU). La salida de 24 h con 25 campos se rechaza; la de referencia pasa a ser una de 9 h. Alternativas (b) 3,6 M y (c) decodificar sólo lo que se usa. Pregunta P3 nueva. §4 dice qué es «pronto» y con qué CPU |
| C-02 | importante | Los arrays no cuentan por elemento: un FIT dentro de los dos topes cuesta 1,95 veces la salida de 24 h, no 1,2. Las pruebas costaban unos 45–50 s, no 30 | Aceptado, con otro remedio: contar los bytes (8 bytes, una unidad), no los elementos, porque un array de tipo byte con todos los bytes inválidos llega como `None` y una cadena como `str`. Medido: todos los tipos de archivo cuestan entre 1,7 y 2,3 µs por unidad | D4.1 suma `len(frame.chunk.bytes) // 8` por mensaje de datos. Prueba nueva del archivo mixto con arrays a 0xFF y mutación 3. La CPU de referencia se mide una vez por módulo, y la prueba del margen decodifica una sola vez. Coste estimado de las pruebas: unos 20 s |
| C-03 | importante | Un PNG RGB o L con color transparente (`tRNS`) pierde el alfa suave y queda con un borde opaco oscuro | Aceptado: reproducido, con píxeles como (4,2,1,255); con la guarda vuelve el alfa intermedio | D5.2 sólo reduce antes si `'transparency' not in image.info`. Prueba nueva para RGB y L, y mutación 6 |
| C-04 | importante | La prueba de consultas de Estadísticas no caza un `ride_id` que falte; el `.only()` de `maintenance_due.py` no es un modelo; `ride_count` no se lee | Aceptado | D3.1 dice qué campo se lee y cuándo, quita `ride_count` y advierte sobre `maintenance_due.py`. La prueba compara 5 y 30 salidas con el uso materializado, con `item=` y con `bike=`. Mutaciones 2–4, y la de `ride_count` dicha como sin efecto |
| C-05 | menor | El orden nuevo cambia en 1 px las dimensiones de algunos tamaños | Aceptado: reproducido con 4.000 × 2.667 y 4.000 × 3.001 (orientación 6) y con 4.001 × 4.000 | D5.2 calcula el tamaño sobre el original ya orientado (`_fitted_size`, copia de la regla de Pillow) y redimensiona con la caja de `draft`. Un prototipo fuera del repo da las dimensiones y las esquinas de hoy. Pruebas de tamaño, de paridad con Pillow y de las orientaciones 1–8 en grande; mutaciones 7–9 |
| C-06 | menor | La mutación 3 (quitar `draft`) no hace fallar la JPEG de 12 MP, y el umbral de la de 24 MP va justo | Aceptado: con 4.000 × 3.000 la escala de `draft` es 1 | El umbral de la JPEG de 24 MP baja a 100 MB (+134 sin `draft`). La mutación 3 dice que es equivalente en la de 12 MP |
| C-07 | menor | La mutación 6 es equivalente, y ninguna prueba fija que no haya `maxlength` | Aceptado | `test_own_lower_limits_are_kept` envía 5.001 caracteres y exige un solo error. La prueba de cobertura exige que las notas de las 22 rutas no lleven `maxlength`. D6.2 explica por qué no lo pone. Mutaciones 6 (y por qué en posponer es equivalente) y 7 |
| C-08 | menor | En la corrección de una salida, una nota larga bloquea aunque se elija «Mantener»; y no sólo el importador o el admin crean notas así | Aceptado | D6.5: en ese formulario el límite sólo se aplica con «Corregir manualmente». Prueba de la nota larga conservada y mutaciones 8–9. Corregidos §4 y P2 |
| C-09 | menor | El oráculo de la equivalencia ya está refactorizado; faltan `initialized_at` y la bici manual a NULL; el lote sigue costando CPU por salida | Aceptado | Prueba de referencia con valores escritos a mano, vista pasar en `b8401e6` antes de D2.2. `initialized_at` en la instantánea, casos 10 y 11, mutaciones 13–14. La medida del informe da la CPU por salida del lote y las salidas con las que se llegaría a los 60 s |
| C-10 | menor | Un FIT con un campo de cadena en un `record` lanza un `TypeError` que nadie captura: un 500 | Aceptado: reproducido con un campo de 4 bytes, sin hacer falta 2 MB. El alcance lo decide quien orquesta | D4.4 dentro de B4, como ampliación pequeña que se puede pasar a Después. Sólo `TypeError`, porque `KeyError` e `IndexError` no se reproducen. Prueba y mutación 9 |
| C-11 | menor | La reconstrucción completa sigue cargando los JSON, contra el encargo, sin marcarlo como desvío | Aceptado | Línea explícita de desvío en D3.2, con su motivo y la alternativa descartada |
| C-12 | menor | La redirección al login no siempre lleva `no-store`, y las «23 vistas privadas» son 21 | Aceptado: recontado, 23 = 21 privadas + `appearance` + `sync_all`; 9 de las 21 llevan `never_cache` debajo de `login_required` | B7 §2 y §4 corregidos. El contrato se limita a las peticiones con sesión, y los decoradores de hoy no se reordenan |

---

## Implementación y verificación final (27 nov 2026)

Los ocho bloques se implementaron en el orden de §0 (B2 en dos pasos), cada uno con pruebas
primero, mutaciones, revisión independiente y la suite completa. Después, una verificación
final independiente del presupuesto del FIT y del cambio entero. El informe con las cifras
es `docs/validation/garage-054.json`. Sin migración. Commit y push de la rama el 28 nov 2026, a petición del dueño; sin fusionar.

| bloque | mutaciones detectadas | hallazgos de revisión (todos corregidos) | suite al cerrar |
|---|---|---|---|
| B1 | 13/13 | 0 | 4524 + 728 |
| B3 | 26/29 (3 equivalentes) | 2 menores | 4542 + 728 |
| B2a | 29/31 (2 equivalentes) | 1 menor | 4586 + 728 |
| B2b | 35/38 (3 equivalentes) | 0 | 4615 + 728 |
| B4 | 18/18 | 3 rondas: 2 bloqueantes, 2 importantes y 1 menor | 4646 + 739 |
| B5 | 17/20 (3 equivalentes) | 2 menores | 4730 + 739 |
| B7 | 73/73 | 0 | 4749 + 739 |
| B6 | 16/16 | 0 | 4850 + 739 |
| B8 | sólo documentación | 4 menores, de texto | 4850 + 739 |
| verificación final | 4/4 | 8: 4 corregidos, 4 decididos (abajo) | 4850 + 739 |

### Lo que cambió respecto a lo escrito arriba

- **B2.** El lote `_recalculate_rides` vive en `garage/services/rides.py` y `_recalculate_ids`
  desaparece. `Ride.clean` no se parte en dos métodos: queda `clean_ride(bike_ids, sources)`,
  que con conjuntos ya cargados no consulta. Un solo `now` por lote. Medido con 350 salidas y
  el 10 % de una CPU: vincular 47 consultas y 2,6 s; cambiar de bici 49 y 3,2 s; desvincular 43
  y 2,7 s (el objetivo era 70 consultas y 15 s).
- **B3 (D3.2).** La reconstrucción bloquea las salidas por trozos, en orden de pk, no todas
  al empezar. La memoria crece un poco con el histórico (ya corregido en D3.2). Medido con
  1.000 salidas: Estadísticas 8,9 MiB (antes 78,5) y reconstrucción 19,4 MiB (antes 88,0).
- **B4 (D4.1).** El recuento que se implementó es mayor que el de D4.1, porque cada ronda de
  revisión encontró una forma de archivo que costaba mucho más por unidad. Además de los
  campos y de una unidad por cada 8 bytes, cada mensaje de datos suma 2 unidades y cada
  definición 3, y cada definición añade a sus mensajes el trabajo de fitdecode al resolver
  subcampos, componentes y tuplas (`resolution_units` en `garage/importers/fit.py`). Con él,
  la forma aceptada más cara que se ha encontrado cuesta 1,9 veces la salida de referencia
  (unos 3,7 s aquí y unos 37 s con el 10 % de una CPU).
- **B4 (D4.2, P3).** Con ese recuento caben unas 11,9 h a 1 Hz con 25 campos y unas 20,8 h
  con 12, no «unas 12 h y unas 23 h». **[052]** Archivos sintéticos con la forma de un
  ciclocomputador que además escribe campos de Connect IQ, `hrv` o `gps_metadata` cada
  segundo se rechazan entre unas 5,3 y unas 8 h (tabla en `docs/garage-data-sources.md`).
  No es un fallo del recuento: esos archivos cuestan esa CPU. No se ha probado ningún FIT
  real del dueño. Si alguno de los suyos no entra, las salidas son las de P3: subir el
  presupuesto (b) o no decodificar los `record` (c).
- **B4 (D4.4, C-10).** Además de `TypeError` se captura `KeyError`: fitdecode lo lanza con
  un `field_description` cuyo tipo base no existe, y era un 500. Tiene su prueba.
- **B4, pruebas.** Cuestan unos 65 s de CPU, no 20.
- **B5.** `image.close()` tras reducir, para soltar los píxeles originales. La orientación
  EXIF de un PNG se lee después de cargar los píxeles. El presupuesto de la JPEG de 12 MP
  queda en 100 MB.
- **B6.** El límite de 5.000 caracteres vale en las 22 páginas cuyo campo de notas es un
  área de texto. «Montar pieza» y las de posponer conservan su tope anterior (500 y 200),
  con `maxlength`.
- **B7.** La prueba de guarda recorre 83 rutas con un mapa explícito de objetos
  (`garage/test_routes.py`). El 404 de un objeto ajeno sale sin `no-store`, como antes.
- **B3, prueba renombrada:** `test_full_rebuild_peak_memory_stays_low_with_a_long_history`.

### Verificación final

- **Corregido:** una prueba de B2 que fallaba al azar una de cada 21 veces (dependía del
  orden de dos UUID aleatorios); el nombre de la prueba de memoria de B3; y dos textos de
  la documentación sobre cuántas horas caben y cuánto cuesta lo peor que se acepta.
- **Decidido por quien orquesta, sin tocar el código:**
  - Las formas de FIT que ningún dispositivo real produce y que cuestan hasta 1,9 veces la
    referencia quedan como límite conocido. No se añaden más términos al recuento ni una
    prueba de CPU con un margen tan estrecho, que fallaría al azar.
  - La spec y la documentación siguen citando la capacidad del plan de alojamiento. El
    `README.md` público ya dice dónde corre el servicio y la capacidad de ese plan es
    pública: no añade nada nuevo.
- **Para el repaso [052]:** probar los FIT largos reales del dueño contra el presupuesto, y
  P1 y P2.
- **Sin verificar:** la CPU, la memoria y la latencia reales de producción; un bucket real;
  qué hace la caché «Atrás» de cada navegador con `no-store`; fitdecode distinto de 0.11.0.
