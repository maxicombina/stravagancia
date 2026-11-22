# garage-053 · Posponer una bici o una pieza entera de una vez (21 nov 2026)

> **Estado: aprobada para implementar (21 nov 2026).** Crítica adversarial en dos rondas
> (ronda 1: 14 hallazgos, los 14 aplicados, R1-02 y R1-08 con una corrección distinta de
> la propuesta en un punto; ronda 2: 9 hallazgos, todos menores, los 9 aplicados, R2-01 y
> R2-02 con un ajuste; registro en §12). **El usuario eligió la recomendada en P1, P2 y
> P3** (§5): sin migración, bloques B1–B6; B2a y B2b no se hacen.
> Escrita sobre la rama `garage-053-posponer`, nacida de `garage-047-fricciones` en
> `ff093a9` («Anillos» y las fricciones de garage-047 terminados y sin fusionar; no se
> fusiona). Sólo se ha escrito este archivo: ni código, ni plantillas, ni pruebas, ni
> Beads, ni git.

Origen: `bd show garage-053`. Pedido del usuario el 4 nov 2026, antes de prod: «si, lo
mismo que probikegarage y mejor, ese es el plan». Hoy Garage sólo pospone **por regla**
(garage-034, `.claude/specs/2026-10-17-garage-posponer-spec.md`). ProBikeGarage pospone
una bici, un componente o un intervalo.

**Regla de decisión.** Cada decisión va como D1–D20 con la recomendada, las alternativas
y por qué se descartan. Las tres que el usuario tiene que confirmar **antes de
implementar** están en §5 (P1–P3), en lenguaje llano. Las demás se aplican con la
recomendada y llevan la marca **[052]** para el repaso con el usuario antes de prod.

**Rutas.** Las que llevan carpeta son relativas a la raíz del repositorio. Las que no:
los `*.py` sin carpeta están en `garage/`, salvo los de servicio, que están en
`garage/services/` (`snoozes.py`, `maintenance_due.py`, `maintenance.py`, `parts.py`,
`home.py`, `workshop.py`, `retirement.py`, `installations.py`, `lifespan.py`,
`export.py`, `ownership.py`);
`garage_ui.py`, en `garage/templatetags/`; `garage.css` y `garage.js`, en
`garage/static/garage/`; las plantillas (`*.html`), en `garage/templates/garage/`.

**Migración.** Con las recomendadas, **ninguna**. Si el usuario elige la alternativa de
P1, hace falta la `0013`, sólo aditiva y en su propio bloque (§11). La `0009`–`0012`
siguen siendo sólo locales y nunca se aplica nada en Neon. garage-051 usará la
siguiente libre.

---

## 1. Punto de partida (código en `ff093a9`)

### 1.1 Modelo

- `MaintenanceSnooze` (`models.py:407-477`): pospone **una regla** (`rule`, FK con
  `CASCADE`, `:409`) desde `started_at`, con km, horas, salidas, días y desnivel
  (`SNOOZE_AMOUNTS = THRESHOLD_FIELDS`, `:404`, `:324`). Guarda la referencia de la
  regla al posponer (`reference_at`, `reference_event_id`, `:412-415`). `ended_at` nulo
  es un registro abierto, no uno activo (`:411`).
- Restricciones (`:425-431`): al menos una cantidad, cada una > 0 y acotada,
  `ended_at ≥ started_at` y **como mucho uno abierto por regla**
  (`garage_snooze_one_open_per_rule`, `:430`).
- Una regla apunta a **una bici o un objeto** (`ServiceTarget`, `models.py:253-261`).
  Un montaje (`Installation`, `models.py:153-189`) pone un objeto en una bici **o dentro
  de otro objeto** (`parent_item`): así se anidan las piezas (casete y disco en una
  rueda).

### 1.2 Servicio (`snoozes.py`)

- `snooze_rule` (`:47-83`): toma el cerrojo del dueño, lee «ahora» **después** del
  cerrojo y nunca en el futuro (`_when`, `:31-37`), exige referencia (`:61-63`), no deja
  empezar antes del último inicio o fin de esa regla (`:64-67`), **cierra el abierto de
  esa regla en ese instante** y crea el nuevo (`:68-77`). Un doble toque cierra el
  primero y abre otro igual (`tests_snoozes.py:103-108`).
- `end_snooze` (`:86-99`) cierra el abierto; devuelve si había uno.
- `close_moved` (`:102-106`): mover la regla a otro destino o tipo cierra su aplazamiento
  (`maintenance.py:42-45`).

### 1.3 Cálculo (`maintenance_due.py`)

- Por regla, el aplazamiento que cubre el instante, el más reciente (`:186-189`). Sólo
  vale si la referencia actual es la guardada (`:242-246`): **una intervención en esa
  regla, también con fecha anterior, lo deja sin efecto**; borrarla lo recupera.
- `_snooze_state` (`:144-163`) cuenta el uso desde el inicio con los hechos de la regla
  (uso del objeto; salidas de la bici en una regla de bici) y días de 24 h. Su estado
  (`SnoozeState.status`, `:90-96`): `reached` si alguna cantidad se alcanzó, `unknown`
  si alguna no tiene valor (uso del objeto sin calcular, `:148`; una salida sin
  desnivel, `:160-161`), `active` si no. **Uso desconocido nunca oculta un aviso.**

### 1.4 Presentación y pantallas

- `presentation.py`: `STATES["snoozed"] = ("Pospuesto", "clock")` (`:21`), detrás de
  Vencido, Revisar y Próximo (`SEVERITY`, `:23`). `Wear.snoozed` (`:269-272`): estado
  real que requiere atención y aplazamiento activo; `state` pasa a `snoozed` y
  `real_state` conserva el real. Lo que queda: `snooze_left` y `snooze_verb`
  (`:286-302`).
- Página de una regla, `maintenance-rule-snooze` (`urls.py:89`, `snooze_views.py:32-79`,
  `snooze.html`): estado real y «Registrar …»; panel del aplazamiento con «Dejar de
  posponer» (`snooze.html:16-27`); atajos «1 semana», «2 semanas», «1 mes», «10 % de la
  regla» en un formulario propio con `data-busy` (`:32-34`, `snooze_forms.py:30-50`);
  formulario km, horas, salidas, días (obligatorio, 30 por defecto) y desnivel, y nota
  (`:35-50`, `snooze_forms.py:53-97`).
- Ficha de pieza: un panel por regla con la nota del aplazamiento o «Posponer aviso»
  (`item_detail.html:13-36`, `_snooze_note.html:1-3`). La sección «Piezas» muestra el
  chip del estado más grave de cada pieza (`item_detail.html:68-78`,
  `views.py:173-178`).
- Ficha de bici: «Requiere atención», el grupo «Pospuestos» y el resto
  (`bike_detail.html:28-34`), sobre las reglas de la bici y de **todo lo montado en ella
  a cualquier profundidad** (`views.py:240-249`, `:273-275`). La insignia de la cabecera
  dice «N avisos» o «Sin avisos» (`bike_detail.html:12`).
- Inicio: los pospuestos salen de «Requiere atención» y del recuento por bici
  (`home.py:137-143`); una fila «N avisos pospuestos» lleva al Taller
  (`index.html:35-42`). La insignia de cada bici dice «Sin avisos» si todo lo suyo está
  pospuesto (`index.html:57`; Anillos D17, `.claude/specs/2026-11-01-garage-estilo-anillos-spec.md`).
- Taller: sección «Pospuestos» con lo que queda, cada fila a su página
  (`maintenance.html:16-29`, `workshop.py:58-63`); detalles técnicos
  (`maintenance_alerts.html:10-11`).
- Exportación: tabla `snoozes` (`export.py:43-44`). El importador de ProBikeGarage no
  trae sus aplazamientos (`garage/importers/probikegarage.py:605-606`).

### 1.5 Lo que ya existe para «una cosa y lo que lleva dentro»

- `parts._scope` (`parts.py:47-63`): el destino y lo montado en él en un instante, a
  cualquier profundidad, padres antes que piezas, sin retirados. `_rules` (`:66-74`):
  sus reglas, en ese orden. Ya lo usan «También en esta visita» (garage-035,
  `register_together`, `:99-128`) y retirar con lo montado (garage-038,
  `retirement.py:13`, `:108-127`).
- **Lista vista y lista al guardar:** `register_together` compara las reglas que la
  persona vio (`shown`) con las de ese momento y, si difieren, no guarda nada
  (`ScopeChanged`, `parts.py:32-33`, `:117-118`). `retire_with_parts` hace lo mismo con
  `expected` (`retirement.py:121-123`).

### 1.6 Pruebas que fijan lo actual (guardas)

- `tests_snoozes.py` entero (modelo, servicio, cálculo, presentación, pantallas,
  exportación).
- `tests_parts.py` (alcance), `tests_retire_parts.py:374-390` (atajos con `data-busy`),
  `tests_mobile_shell.py:54-55` (sólo `garage.js` diferido, ningún script en línea).
- Presupuestos de consultas: ficha de bici ≤ 34 (`tests_mobile_bike.py:40`), ficha de
  pieza ≤ 47 y constante al crecer (`tests_mobile_item.py:196`, `:211-219`), Inicio
  (`tests_mobile_home.py:192`, `:205`).
- **Fijan «Sin avisos» con todo pospuesto** (los toca P3):
  `tests_mobile_bike.py:143-145` y, sólo en cuanto a `alerts` y `worst`,
  `tests_mobile_home.py:301-307`.

### 1.7 Cómo se comprobó

- Código leído en `ff093a9`, con las líneas citadas.
- Demo de esta copia (puerto 8770, base ficticia, usuario `demo`): dos consultas de sólo
  lectura, dentro de una transacción deshecha, con `_scope`, `_rules` y
  `maintenance_due`. Carretera: 1 aviso (Cadena 11v · Cambio de cadena, Revisar) y 2 en
  curso. Gravel: 2 vencidos (Pastillas traseras y Disco 160 mm, éste dentro de Rueda
  trasera gravel) y 2 en curso o al día. Rueda trasera gravel: 1 aviso, el de su disco.
  Ningún aplazamiento. Ninguna escritura.
- ProBikeGarage: §2. No se ha creado ningún aplazamiento allí.

---

## 2. ProBikeGarage: posponer

Fuentes: el estudio del 17 oct (`docs/research/2026-10-17-probikegarage-rea.md`,
«Modelo de datos»: Snooze) y un análisis del 21 nov de su aplicación web pública, hecho
con sólo GET y sin sesión (material de investigación fuera del repositorio; aquí sólo
comportamiento y textos de interfaz, nada de su código). **Nadie ha pulsado «Posponer»
en ProBikeGarage:** lo que decide su servidor no se sabe y aquí no se inventa.

**OBSERVADO**
- Un aplazamiento tiene **un destino** (bici, componente o intervalo), **un tipo**
  (distancia, tiempo en movimiento, tiempo transcurrido en días, actividades, desnivel)
  y **una cantidad** entera ≥ 1, la misma para todo lo que cubre. El desnivel es
  Premium.
- Formulario «Posponer» con dos campos, «Tipo» y «Valor» (pista «100»), rellenos con un
  valor por defecto que da el servidor para ese destino. Sin nota ni fecha.
- Se ofrece en la ficha de bici, la de componente, el menú de cada componente de la
  bici, el de cada pieza de un componente y el intervalo. **Sólo si algo vence o vencerá
  pronto**, si no está retirado y si no tiene ya un aplazamiento (propio o, en un
  componente, el de su bici).
- Un intervalo con aplazamiento muestra «Pospuesto {valor} (quedan {restante})», y su
  anillo pasa a medir lo que queda del aplazamiento. Ese aplazamiento puede ser el suyo
  o el de su bici o su componente: la interfaz distingue los dos casos. En bicis y
  componentes, sólo un icono de despertador, y sólo cuando no tienen nada vencido ni
  próximo.
- «Dejar de posponer» actúa al momento, sin confirmación, y **sólo desde el destino**:
  un componente cubierto por su bici no lo ofrece.
- Filtro «Pospuesto» en la lista de componentes de Inicio.

**INFERIDO**
- Posponer un componente cubre sus piezas (sus filas ocultan su propio icono).
- El servidor pone el aplazamiento de una bici o un componente en cada intervalo que
  cubre, así que cada uno enseña «Pospuesto … (quedan …)» con la cifra de la bici.
- Guarda una **foto fija** de lo que cubre (`components_ids`, `service_intervals_ids`).
- Lo pospuesto sale de los recuentos de avisos.
- «Quedan» es la cantidad menos el uso de ese tipo desde que se creó, en el destino.

**NO SE SABE**
- Cómo calcula el valor por defecto.
- Si termina solo al agotarse, si lo termina una intervención y qué pasa al desmontar,
  mover o retirar.
- Si cubre lo que todavía no avisaba.
- Qué reglas impone el servidor sobre aplazamientos que se solapan.

---

## 3. Lo mismo y mejor

| Aspecto | ProBikeGarage | Garage con garage-053 |
|---|---|---|
| Qué se pospone | Bici, componente o intervalo | Bici, pieza (con sus piezas) o regla |
| Cuánto | Un tipo y una cantidad | Km, horas, salidas, desnivel y días a la vez, **lo primero que llegue**, siempre con máximo de días; o el 10 % de cada regla |
| Qué cubre | No se sabe (probablemente foto fija) | Lo que avisa en ese momento, **en una lista visible antes de guardar** (foto fija) |
| Cambios entre ver y guardar | No se sabe | Si cambia lo que avisa, no se guarda nada y se enseña la lista nueva |
| Cuánto queda | Sólo en intervalos | En cada aviso, y la bici dice cuántos tiene pospuestos (P3) |
| Uso desconocido | No se observó | Nunca oculta un aviso |
| Una intervención | No se sabe | Termina sólo el de esa regla; los demás siguen |
| Fin | «Dejar de posponer» en el destino | «Dejar de posponer todo» en la bici o la pieza; cada aviso termina solo con lo primero que llegue o con su intervención |
| Desnivel | Premium | Incluido |

---

## 4. Decisiones (D1–D20)

- **D1 · Modelo de datos: aplazamientos por regla creados de una vez, sin migración.**
  Posponer una bici o una pieza crea, en una sola transacción y con el mismo inicio,
  **un `MaintenanceSnooze` por cada aviso cubierto**. El cálculo, la presentación, la
  exportación y la página de cada regla no cambian. **Requiere al usuario (P1).**
  - *Alternativa:* un objeto nuevo «aplazamiento de la bici o pieza» (migración 0013,
    aditiva) del que cuelgan esos registros (§11). Recuerda qué se pospuso junto: «Dejar
    de posponer» termina sólo eso y lo pospuesto pieza a pieza queda aparte. Se descarta
    como recomendada porque añade migración, una tabla en la exportación y un estado de
    grupo que hay que mantener coherente con sus registros (un grupo abierto por destino;
    volver a posponerlo cierra el anterior; lo pospuesto con otro destino queda aparte), y
    lo que gana el usuario es poco (P1).
  - *Descartada:* un objeto que se evalúa en vivo, sin registros por regla («lo que esté
    montado mientras dure»). Ocultaría avisos de piezas o reglas añadidas después, que
    nadie vio; una intervención en una regla necesitaría excepciones; y habría que
    reescribir `maintenance_due`.
- **D2 · Qué cubre: lo que avisa ahora, como foto fija.** Las reglas del alcance (D4)
  cuyo **estado real** requiere atención (Vencido, Revisar o Próximo,
  `presentation.ATTENTION`), estén o no pospuestas ya. No se pospone lo que está en curso
  o al día, ni lo que está sin datos (no se puede saber cuándo vence). Es el principio de
  garage-034 (§2: posponer «todo» ocultaría avisos que la persona no miró) y encaja con
  ProBikeGarage, que sólo ofrece posponer si algo avisa. **Requiere al usuario (P2).**
  - **También la vida útil de cada pieza.** La regla «Sustitución» de una pieza
    (`is_life`, `lifespan.py:28-30`) es una regla más: `_rules` no filtra por tipo
    (`parts.py:66-74`) y hoy ya se pospone regla a regla (`tests_snoozes.py`,
    `test_life_links_to_its_own_editor`). Si está al 90 % o vencida, entra en la lista y
    se pospone con lo demás (en la fila, «Vida útil»). ProBikeGarage no tiene una vida útil
    aparte: la guarda como un intervalo de servicio más
    (`docs/garage-vs-probikegarage.md:27`), así que es de suponer que su aplazamiento de
    bici también la cubre (no se ha comprobado, §2). **[052]**
    - *Descartada:* dejar fuera la vida útil. Habría que posponerla aparte, y la lista
      tendría que explicar por qué falta un aviso que la persona ve. Es justo lo que se
      pospone antes de un viaje («cambio la cadena a la vuelta»).
  - *Alternativa:* también lo que aún no avisa, «por adelantado» (por ejemplo, antes de
    un viaje). Descartada como recomendada: un aviso que empiece durante el aplazamiento
    no se vería.
- **D3 · Lo ya pospuesto pieza a pieza: vuelve a contar desde ahora.** Un aviso que ya
  estaba pospuesto (activo, agotado o sin calcular) entra en la lista (el activo, con su
  chip «Pospuesto» y lo que le queda), y al
  guardar su aplazamiento se sustituye por el nuevo, como hace hoy «Volver a posponer
  desde ahora» (`snoozes.py:68-70`). Uno pospuesto **por adelantado** (regla que ahora no
  avisa, D2) no se toca. **Requiere al usuario (va con P1).**
  - *Alternativa:* dejar aparte lo pospuesto pieza a pieza (sólo con la migración de P1;
    sin ella, «Dejar de posponer» no sabría distinguirlo).
  - Con esta regla, un doble toque o volver atrás y elegir otro atajo sustituye lo
    recién guardado sin error (D9).
- **D4 · Alcance físico.** Bici: sus reglas y las de todo lo montado en ella ahora, a
  cualquier profundidad. Pieza: sus reglas y las de lo que lleva dentro ahora, a
  cualquier profundidad (posponer la rueda cubre casete y disco). Sin retirados. Es
  `parts._scope` y `parts._rules` (§1.5), el mismo alcance que «También en esta visita» y
  que retirar con lo montado. Posponer una pieza no cubre las reglas de la bici en que
  está. **[052]**
  - *Descartada:* sólo lo montado directamente. Dejaría fuera el casete de la rueda de
    una bici, que es justo el caso de las piezas anidadas.
- **D5 · Cuánto: una cantidad común, con el formulario de siempre.** Km, horas, salidas,
  días (obligatorio, 30 por defecto) y desnivel, **lo primero que llegue**, más una
  nota. Los mismos campos, límites y mensajes que `SnoozeForm` (`snooze_forms.py:53-97`).
  Cada aviso cuenta desde ahora **con su propio uso** (la pieza, el suyo; una regla de
  bici, las salidas de la bici), como hoy. **[052]**
  - *Descartada:* un solo tipo y una cantidad, como ProBikeGarage: pierde «lo primero que
    llegue» y el máximo de días, que es lo que impide un aviso oculto para siempre si se
    dejan de registrar salidas.
  - *Descartada:* una cantidad distinta por aviso en el formulario: para eso está la
    página de cada regla.
- **D6 · Atajos.** «1 semana», «2 semanas», «1 mes» (7, 14 y 30 días, comunes) y «10 %
  de cada regla» (cada regla, el suyo, con la misma regla que hoy, `snooze_forms.py:30-50`:
  redondeo hacia arriba, mínimo 1 salida, día o metro, y 30 días como máximo si la regla
  no tiene días). Un toque, como en la página de una regla. **[052]**
  - *Descartada:* un valor por defecto calculado, como el de ProBikeGarage: no se sabe
    cómo lo calcula y los atajos ya cubren el caso.
- **D7 · Sin casillas en esta versión.** Se pospone toda la lista que se ve. Para dejar
  uno fuera (los frenos, por ejemplo), después se deja de posponer desde su página, o se
  pospone regla a regla. **[052]**
  - *Descartada por ahora:* una casilla por aviso. Con los atajos de un toque en el mismo
    formulario, Intro en un campo de texto enviaría el primer atajo (el botón por defecto
    es el primero del formulario); evitarlo exige un paso más («Elegir cuáles») o un
    truco con un botón oculto. Puede venir después (§9).
- **D8 · Lista vista y lista al guardar.** La página manda la lista de avisos que
  enseña (`shown_rules`, como `_together.html:4`). Al guardar, bajo el cerrojo del dueño
  y con «ahora» leído después de tomarlo, se vuelve a calcular; si el conjunto difiere
  (una salida sincronizada, una intervención, una pieza montada o desmontada en otra
  pestaña), **no se guarda nada** y la página vuelve con la lista nueva y el aviso «Lo que
  avisa ha cambiado desde que abriste la página: revisa la lista y vuelve a posponer.».
  Mismo patrón y misma clase `ScopeChanged` que `register_together`. **[052]**
  - *Descartada:* posponer lo que haya al guardar, sin comparar: podría posponer algo que
    la persona no vio.
- **D9 · Reenvíos.** Los dos formularios de posponer y el de «Dejar de posponer todo»
  quedan ocupados al enviarse, con `garage.js` (los atajos y el fin con `data-busy`, el
  formulario con `form.form`): el botón pulsado gana `aria-disabled` y la clase `busy`, y
  un segundo toque no envía nada, como los atajos de hoy. **Ningún botón dice
  «Guardando…»:** `garage.js:223` sólo cambia el texto de los que empiezan por «Guardar»,
  y aquí son «1 semana», «2 semanas», «1 mes», «10 % de cada regla», «Posponer» y «Dejar
  de posponer todo» (lo mismo que hoy en `snooze.html`). Que digan algo mientras envían
  sería otra decisión sobre `garage.js`, fuera de B3. Sin JavaScript, un segundo envío
  igual es inocuo: sustituye lo recién creado (D3), deja un registro abierto por regla y
  no da error; un segundo «Dejar de posponer todo» no cierra nada. **[052]**
- **D10 · Una intervención en una sola regla.** No cambia nada: esa regla deja de estar
  pospuesta (su referencia cambió, `maintenance_due.py:242-246`) y las demás siguen. Lo
  mismo con «También en esta visita»: cada intervención libera la suya. **[052]**
- **D11 · Cómo termina todo de una vez.** «Dejar de posponer todo», en la página de la
  bici o de la pieza, cierra **todos los registros abiertos** de las reglas del alcance
  actual (también los pospuestos por adelantado, los agotados, los sin calcular o por
  revisar, que pueden volver a ocultar el aviso en cuanto se calcule el uso, y los que una
  intervención dejó sin efecto), en el mismo instante y sin confirmación (como hoy en una
  regla y como ProBikeGarage). La página enseña antes cada aplazamiento que se aplica,
  con su estado (§6.2, punto 4). **Requiere al usuario (va con P1).**
  - *Alternativa:* terminar sólo lo que se pospuso con la bici o la pieza (necesita la
    migración de P1).
- **D12 · Termina solo.** Cada aviso termina por su cuenta, como hoy: con lo primero que
  llegue de sus cantidades o con su intervención. Con las mismas cantidades, el máximo de
  días los termina a todos a la vez. Agotarse se calcula y no escribe nada. **[052]**
- **D13 · Lo que entra o sale del alcance durante el aplazamiento.** Es una foto fija:
  - una regla creada después, o una pieza montada después, avisa con normalidad;
  - una pieza desmontada o llevada a otra bici **sigue pospuesta** (el aplazamiento es de
    su regla y cuenta su propio uso, también en la otra bici) hasta que termine sola o se
    deje de posponer desde su página o desde lo que la lleve ahora. «Dejar de posponer
    todo» en la bici de origen ya no la alcanza;
  - una pieza retirada desaparece de las listas, como hoy; si se reactiva y su
    aplazamiento sigue activo, sigue pospuesta hasta que se agote.
  **[052]**
  - *Descartada:* terminar el aplazamiento de una pieza al desmontarla o moverla. Habría
    que tocar montar, desmontar, mover, reemplazar, editar o borrar un montaje y retirar,
    y cambiaría lo que hoy hace un aplazamiento por regla. Con la alternativa de P1 se
    podría limitar a lo pospuesto con la bici, pero no entra con ella: sería un bloque
    aparte, B2b, con su coste (§11).
- **D14 · Uso desconocido.** Heredado: un aplazamiento con alguna cantidad sin valor
  (km, horas, salidas o desnivel de una pieza con el uso sin calcular, o una salida sin
  desnivel) queda «sin calcular» y **no oculta el aviso**. Los días siempre se conocen:
  un aplazamiento sólo por días sí lo oculta, porque nada desconocido decide
  (`maintenance_due.py:153-155`). Una regla de pieza que sólo vence por km con el uso sin
  calcular ya sale «Sin datos» y no se ofrece (D2). La página lo dice antes de guardar
  (texto en §6.2). Garage no rechaza posponer en ese caso, igual que hoy en una regla.
  **[052]**
- **D15 · Desde dónde se pospone.** Ficha de bici (bajo «Requiere atención») y ficha de
  pieza (bajo sus paneles de reglas), con las condiciones de §6.3. La página de cada
  regla sigue igual. **No** en el Taller ni en Inicio. **[052]**
  - *Descartada:* un «Posponer» por bici en el Taller. El Taller agrupa por estado, no por
    bici, y el alcance se ve mejor en la ficha.
  - *Descartada:* «posponer todo el garaje»: demasiado amplio.
- **D16 · Cómo se ve una bici con todo pospuesto.** En Inicio y en la cabecera de su
  ficha, si no tiene nada que requiera atención pero sí avisos pospuestos, la insignia
  dice «1 aviso pospuesto» o «N avisos pospuestos» con el reloj y el color de Pospuesto
  (`st-snoozed`). Con algo que requiere atención, la insignia de hoy («N avisos», el más
  grave) gana, como en ProBikeGarage. Sin nada, «Sin avisos» neutro. Enmienda Anillos D17.
  **Requiere al usuario (P3):** cambia algo que ya usa.
  - *Alternativa:* dejar «Sin avisos».
- **D17 · Las piezas pospuestas.** Sin cambios: su chip «Pospuesto» en «Montado ahora»,
  en «Piezas» y en las filas, y la nota de cada panel. Las piezas de una bici pospuesta
  enseñan su propio estado (ProBikeGarage lo oculta): en Garage cada aviso tiene su
  propio «quedan». **[052]**
- **D18 · Retirados.** Una bici o pieza retirada no ofrece posponer **en bloque**. Sus
  avisos no salen en Inicio, el Taller ni la ficha de la bici, pero **la ficha de la
  propia pieza retirada sigue enseñando un panel por regla, y cada uno se puede posponer
  uno a uno**, como hoy (`item_detail.html:13-36`, `_snooze_note.html:3`; ni
  `snooze_edit`, `snooze_views.py:32-79`, ni `snooze_rule`, `snoozes.py:47-83`, miran el
  retiro). Eso no cambia aquí: quitar «Posponer aviso» de una pieza retirada sería otra
  tarea. Si se llega a la página de posponer en bloque, lo explica sin contradecir la
  ficha (texto en §6.2) y no tiene formularios; el servicio rechaza posponerla **y
  dejar de posponerla** en bloque. Retirar no cierra aplazamientos (`_close_for_retirement`,
  `installations.py:191-203`, sólo cierra montajes): los de la pieza retirada y los de lo
  que se desmontó con ella siguen abiertos, y decir «no tenía nada pospuesto» sería falso.
  Una retirada programada para el futuro no cuenta. **[052]**
- **D19 · Exportación.** Sin cambios en el formato: cada aviso pospuesto es una fila de
  `snoozes`; las que se pospusieron de una vez comparten el inicio y la nota y, salvo con
  el atajo del 10 % (cada regla, el suyo, D6), las cantidades. Se anota en
  `docs/garage-export.md`. **[052]**
- **D20 · Mensajes.** Al posponer, «{destino}: pospuestos 2 avisos, 7 días, lo primero
  que llegue.» (una: «pospuesto 1 aviso»; con el atajo del 10 %: «…, el 10 % de cada
  regla, lo primero que llegue.»), con el mismo formato de cantidades que hoy
  (`thresholds(..., separator=" o ")`). Al terminar, «{destino}: ya no queda nada
  pospuesto.», o «{destino} no tenía nada pospuesto.» si no había nada abierto (nunca con
  un destino retirado: entonces la página enseña su texto de retirada, D18). **[052]**

---

## 5. Lo que requiere al usuario (antes de implementar)

> **Respuesta del usuario, 21 nov 2026:** P1, la recomendada («Todo igual»); P2, la
> recomendada («Sólo lo que avisa»); P3, la recomendada (chip «N avisos pospuestos»).
> Sin migración; B5 se hace; §11 queda como registro de la alternativa descartada.

**P1 · Posponer la bici y lo que ya habías pospuesto pieza a pieza** (D1, D3, D11).

> Imagina que la semana pasada pospusiste sólo la cadena, un mes. Hoy pospones la bici
> entera una semana. ¿Qué quieres que pase?

- **Recomendada:** la bici lo trata todo igual. Al posponerla, la cadena también pasa a
  «una semana desde hoy»; y «Dejar de posponer todo» hace que vuelva a avisar todo lo
  que la bici lleva montado, también lo que pospusiste por separado. Antes de pulsar, la
  página te enseña qué se pospone y qué está pospuesto. No hay que cambiar la base de
  datos.
- **Alternativa:** lo pospuesto pieza a pieza va aparte. Posponer la bici no toca la
  cadena (sigue con su mes) y «Dejar de posponer» sólo termina lo que pospusiste con la
  bici. Lo que pospusiste con una pieza (la rueda, con su disco) también va aparte; y
  volver a posponer la bici sustituye lo que pospusiste con ella antes. Para recordar qué
  se pospuso junto, Garage necesita una tabla nueva (migración 0013) y algo más de
  trabajo.
- *Con la alternativa, y sólo si también lo pides (opcional, más trabajo):* que una
  pieza que te llevas a otra bici, desmontas o retiras deje de estar pospuesta al salir.
  Tocaría montar, desmontar, mover, reemplazar, editar o borrar un montaje y retirar, y
  va en un bloque aparte (§11).

**P2 · Qué se pospone al posponer una bici** (D2).

- **Recomendada:** sólo lo que avisa en ese momento (vencido, para revisar o próximo).
  Lo que está al día sigue igual: si empieza a avisar durante el aplazamiento (la
  cadena llega al 90 %, por ejemplo), avisará. ProBikeGarage sólo deja posponer cuando
  algo avisa.
- **Alternativa:** también lo que aún no avisa, «por adelantado», por ejemplo antes de
  un viaje, para que nada moleste. El riesgo: un aviso que empiece durante el viaje no
  lo verás hasta que termine el aplazamiento.

**P3 · Cómo se ve una bici con todos sus avisos pospuestos** (D16).

- **Recomendada:** en Garaje y en su ficha, un chip gris con el reloj: «1 aviso
  pospuesto» o «3 avisos pospuestos». Hoy dice «Sin avisos», que no es del todo cierto.
  ProBikeGarage pone un icono de posponer.
- **Alternativa:** dejar «Sin avisos». Lo pospuesto se sigue viendo en la fila «N avisos
  pospuestos» de Inicio, en el Taller y en la ficha de la bici.

Si P1 o P2 cambian, cambian §6.1, B2 y B3 (§11 para P1). Si P3 cambia, B5 no se hace y
B6 va tras B4.

---

## 6. Diseño

### 6.1 Servicio (`snoozes.py`, B2)

Importa `_scope`, `_rules` y `ScopeChanged` de `.parts` (como `retirement.py:13`),
`maintenance_due`, `wear` y `ATTENTION` de `presentation`, y `HomeAlert` de `.home` (como
`workshop.py:11`). No hay ciclo: `parts` importa `maintenance`, que importa `snoozes`
sólo dentro de una función (`maintenance.py:44`).

- **`target_alerts(actor, target, *, at=None) -> TargetAlerts`**, de sólo lectura, bajo
  el cerrojo del dueño (lectura coherente, como `home_snapshot`):
  - el destino se vuelve a leer como propio (`get_inventory`, 404 si es ajeno);
  - `retired`: retirado en `at` (`retired_at ≤ at`);
  - alcance `_scope(owner, target, at)` y sus reglas `_rules`; el vencimiento de cada una
    sale de **una** llamada a `maintenance_due(owner, at=at)`;
  - `offered`: `HomeAlert(wear, place)` de las reglas cuyo `real_state` está en
    `ATTENTION` (D2, D3), también la vida útil, en el orden de la ficha (`by_severity`).
    `place`, con el padre que da `_scope`: «bici» en una regla de bici; **vacío** en el
    propio destino y cuando el padre es `None` **o es el propio destino**; «sobre
    {padre}» a partir del segundo nivel. Ojo: con una pieza como destino, `_scope` da como
    padre de sus piezas directas **el propio destino** (`parts.py:62`; en la demo, el
    disco de «Rueda trasera gravel» tiene por padre la rueda), y «sobre Rueda trasera
    gravel» en la página de esa rueda repetiría su nombre, lo que `views.py:260-264` evita
    en la bici;
  - `postponed`: las del alcance con un aplazamiento **que se les aplica**
    (`wear.snooze` no nulo), sea cual sea su estado: activo, agotado, sin calcular o por
    revisar. Es lo que enseña hoy la página de una regla (`snooze.html:16-24`). Un
    registro abierto que una intervención dejó sin efecto no sale (tampoco allí,
    `maintenance_due.py:242-246`), aunque `end_target` también lo cierra. Se reparte en
    tres listas sin solape:
    - `snoozed`: las que se ven «Pospuesto» (`wear.state == "snoozed"`). Es el mismo
      criterio que el grupo «Pospuestos» de la ficha de la bici, la fila de Inicio
      (`Home.snoozed`) y la insignia de P3 (`HomeBike.snoozed`, §6.4). En una bici, su
      número es el de su insignia y el de su grupo «Pospuestos»; **no** el de la fila de
      Inicio, que cuenta todo el garaje (`home.py:153`: otras bicis, el material suelto y
      el de los perfiles);
    - `latent`: activas por adelantado, con `real_state` fuera de `ATTENTION` (en curso,
      al día o sin datos): **si vencen durante el aplazamiento, no avisarán**
      (`_snooze_note.html:2`);
    - `inactive`: las demás (agotado, sin calcular o por revisar), que **no ocultan nada
      ahora**; las sin calcular pueden volver a ocultar el aviso en cuanto se calcule el
      uso (D14);
  - `calm` (en curso o al día) y `nodata` (sin datos): recuentos **sin** las de `latent`,
    que se cuentan aparte;
  - `usage_pending`: alguna de `offered` es de un objeto y el uso está sin calcular
    (`due.materialization_current` falso);
  - `shown`: los id de `offered`.
  - Sin escrituras.
- **`snooze_target(actor, target, *, shown, amounts=None, each_tenth=False, notes="", at=None) -> tuple[MaintenanceSnooze, ...]`**:
  - exactamente uno de `amounts` (las claves de `SNOOZE_AMOUNTS`, al menos una no nula)
    o `each_tenth`; si no, el error de hoy («Indica cuántos km, horas, salidas, días o
    metros de desnivel quieres posponer.») antes de tomar el cerrojo;
  - una transacción; cerrojo del dueño; `at = _when(at)` después del cerrojo;
  - destino propio (404); retirado → «{nombre} está retirada: no se pospone en bloque.»
    (bici) o «{nombre} está retirado: no se pospone en bloque.» (pieza) (D18);
  - `current = target_alerts(owner, target, at=at)`; si `set(current.shown) !=
    set(shown)` → `ScopeChanged` con el texto de D8 (los duplicados de `shown` no
    cuentan); si `offered` está vacío → «Nada que posponer: no hay avisos vencidos, para
    revisar ni próximos.»;
  - por cada aviso de `offered`, `snooze_rule(owner, rule, at=at, notes=notes, **values)`,
    donde `values` es `amounts` o, con `each_tenth`, el «10 %» de esa regla
    (`presets(rule)["tenth"][1]`). Así se reutilizan, sin tocarlas, todas las reglas de
    hoy: referencia guardada, sin solapes, cierre del abierto (respeta
    `garage_snooze_one_open_per_rule`) y la traducción de su `IntegrityError`;
  - **todo o nada**: si una regla falla, nada se guarda, y el error lleva delante
    «{objeto} · {regla}: » (la regla, «Vida útil» si `is_life`, como `rule_name`).
- **`end_target(actor, target, *, at=None) -> int`**: una transacción; cerrojo; `at =
  _when(at)`; destino propio (404); retirado en `at` → «{nombre} está retirada: no se deja
  de posponer en bloque.» (bici) o «{nombre} está retirado: no se deja de posponer en
  bloque.» (pieza), **sin cerrar nada** (D18: retirar no cierra aplazamientos, y
  `_scope` da un alcance vacío para un destino retirado, `parts.py:51-52`, así que
  devolver 0 haría decir «no tenía nada pospuesto»); si no, cierra en `at` (nunca antes
  de su inicio) **todos** los registros abiertos de las reglas de `_rules(_scope(owner,
  target, at))` (D11) y devuelve cuántos.

Nada cambia en `maintenance_due`, `presentation`, el modelo ni la exportación.

### 6.2 Página «Posponer avisos» (B3)

- Rutas `bikes/<uuid>/snooze/` (`bike-snooze`) e `items/<uuid>/snooze/` (`item-snooze`),
  una vista `snooze_views.target_snooze(request, kind, pk)`: `login_required`,
  `never_cache`, GET y POST. Pestaña: la de las fichas (`tab_for` da «garage» a
  `bike-`/`item-`, `garage_ui.py:34-38`); volver, a la ficha.
- POST `action=end` → `end_target` → mensaje (D20) → ficha. Si `end_target` lo rechaza
  porque el destino está retirado (por ejemplo, retirado en otra pestaña entre abrir la
  página y pulsar), la vista no redirige ni da mensaje de éxito: vuelve a la página
  (200), que ya enseña el texto de retirada del punto 2, sin formularios, y nada se
  cierra. POST con `preset` (`week`, `fortnight`, `month`, `tenth`) o con el formulario
  → `snooze_target` con
  `shown_rules` (leídos con `maintenance_views._uuids`, `:72-76`: un id mal formado da
  «Elige una opción válida.», nunca un 500) → mensaje → ficha. `ScopeChanged` y los
  demás errores vuelven a la página con el aviso y la lista recalculada. **El formulario
  escrito vuelve ligado** (`SnoozeForm(request.POST)`), con sus valores y su nota, sea
  inválido o haya fallado el servicio, como hoy en `snooze_edit` (`snooze_views.py:52-64`);
  con un atajo, el formulario vuelve vacío, como allí. Un atajo desconocido: «Elige uno
  de los atajos.».
- Plantilla nueva `target_snooze.html`, en este orden:
  1. **Cabecera** (`hero`): glifo (bici, o el icono de la pieza), `h1` con el nombre y
     la entradilla «La bici y lo que lleva montado» o «La pieza y lo que lleva dentro».
     Título de la barra: «Posponer avisos».
  2. **Retirada:** sólo un texto, sin formularios. Bici: «{nombre} está retirada: sus
     avisos no se muestran y no se pospone ni se deja de posponer en bloque.» (cierto: la
     ficha de una bici retirada no enseña sus reglas, `views.py:247-249`). Pieza:
     «{nombre} está retirado: sus avisos no salen en Inicio ni en el Taller y no se
     pospone ni se deja de posponer en bloque. En su ficha, cada aviso se puede posponer
     uno a uno.» (D18: su ficha sí enseña sus paneles). Es también lo que se ve si se
     pulsa «Dejar de posponer todo» y el destino se ha retirado entretanto.
  3. **«Lo que avisa ahora»** (`sec card`, recuento): las filas de `offered` con
     `_wear_row.html` (anillo, chip del estado y, si ya está pospuesto, «Vencido ·
     quedan 5 días», como en la ficha de la bici; `here` es la bici). Vacía: «Nada
     vencido ni próximo en la bici ni en lo que lleva montado.» (el texto de
     `bike_detail.html:30`) o «Nada vencido ni próximo en la pieza ni en lo que lleva
     dentro.». Nota, con las partes que no sean cero (`calm` y `nodata` ya no cuentan lo
     de `latent`): «No se pospone lo que ahora no avisa (2 en curso o al día) ni lo que
     está sin datos (1): si empieza a avisar, avisará.». Si hay `latent`, otra frase:
     «Lo pospuesto por adelantado (1) sigue igual: si vence antes de que termine, no
     avisará.». Así la nota nunca promete un aviso que un aplazamiento por adelantado
     ocultaría.
  4. **«Pospuesto ahora»** (panel `st-snoozed`, sólo si `postponed` no está vacío, es
     decir, si algún aplazamiento se aplica en el alcance, también uno sin calcular): `h2`
     con el reloj, y después, cada parte sólo si no está vacía:
     - si hay `snoozed`: «1 aviso pospuesto en la bici y lo que lleva montado.» (o «N
       avisos pospuestos …», «… en la pieza y lo que lleva dentro.»). N es
       `len(snoozed)`: en una bici, **el mismo número que la insignia de P3 y el grupo
       «Pospuestos» de su ficha**. Nunca cuenta lo pospuesto por adelantado ni lo que
       está fuera del alcance; la fila de Inicio, con el mismo criterio, cuenta todo el
       garaje y puede dar más;
     - una línea por cada uno de `latent`: «Por adelantado (ahora no avisa): {objeto} ·
       {regla}, quedan 20 días; si vence antes, no avisará.»;
     - una línea por cada uno de `inactive`, con las palabras de `snooze.html:18-24`,
       literales: «Aplazamiento sin calcular: {objeto} · {regla}. El uso desde entonces
       está pendiente de calcular: el aviso se sigue mostrando.»; «Aplazamiento por
       revisar: {objeto} · {regla}. Alguna salida desde entonces no registra desnivel, así
       que no se sabe cuánto queda: el aviso se sigue mostrando.»; «Aplazamiento
       terminado: {objeto} · {regla}. Se llegó a 7 días: el aviso se muestra.». Las colas
       van sólo si la regla requiere atención, como allí: «: el aviso se muestra» en el
       terminado (`snooze.html:22`) y «: el aviso se sigue mostrando» en el por revisar y
       el sin calcular (`:23-24`); sin atención, la frase acaba en «Se llegó a 7 días.»,
       «… cuánto queda.» o «… pendiente de calcular.»;
     - un formulario POST con `data-busy` y `action=end`, botón secundario «Dejar de
       posponer todo»; nota: «Todo vuelve a avisar en cuanto lo dejes de posponer. Cada
       aviso se puede cambiar también desde su página.».
  5. **«Posponer desde ahora»** (`sec card`, sólo si `offered`): nota «Deja de avisar
     hasta que pasen los km, las horas, las salidas, el desnivel o los días que indiques:
     lo primero que llegue. Cada aviso cuenta desde ahora con su propio uso.»; si alguno
     de `offered` ya tenía aplazamiento: «Lo que ya estaba pospuesto vuelve a contar desde
     ahora.»; si `usage_pending`: «El uso de las piezas está pendiente de calcular: si
     pospones también por km, horas, salidas o desnivel, sus avisos se seguirán viendo
     hasta que se calcule.» (D14). Después, los atajos (formulario
     con `class="presets"` y `data-busy`, un botón por atajo con su detalle en `sr-only`,
     como `snooze.html:32-34`) y el formulario (`class="form"`, `novalidate`), los dos con
     los `shown_rules` ocultos. Los atajos y su detalle, literales: «1 semana» + «: 7
     días», «2 semanas» + «: 14 días», «1 mes» + «: 30 días» (el detalle, con
     `thresholds(..., separator=" o ")`, como hoy) y «10 % de cada regla» + «: de sus km,
     horas, salidas, días o desnivel, redondeado hacia arriba; 30 días como máximo si la
     regla no tiene días». El del 10 % no puede dar cifras porque cada aviso lleva las
     suyas (D6). Campos y textos de `snooze.html:37-47`, salvo la nota de
     los días: «Siempre hay un máximo de días: así ningún aviso queda oculto si dejas de
     registrar salidas.». Barra: «Posponer» y «Cancelar» (a la ficha).
- Sin scripts en línea ni `style=`; nada de CSS nuevo previsto (las clases ya existen).

### 6.3 Entradas desde las fichas (B4)

- **Ficha de bici** (`bike_detail.html`, en la sección «Requiere atención», tras sus
  listas): si hay algo en `attention`, `link solo` con el reloj «Posponer avisos de la
  bici»; si no, y alguna regla de la bici o de lo montado tiene un aplazamiento que se le
  aplica (`wear.snooze` no nulo, el criterio de `postponed`: también uno por adelantado o
  sin calcular), «Cambiar o dejar de posponer todo» (con «todo», como la de la pieza:
  lleva a la página en bloque, no a la de una regla, cuyo enlace dice «Cambiar o dejar de
  posponer», `_snooze_note.html:1-2`). Una sola línea. `bike_dashboard`
  (`views.py:226-280`) añade ese booleano, `any_snooze`, calculado con sus `wears`, **sin
  consultas nuevas**: con sólo `snoozed`, un aplazamiento por adelantado o uno sin
  calcular no harían salir la línea.
- **Ficha de pieza** (`item_detail.html`, tras los paneles de reglas): `item_dashboard`
  (`views.py:151-190`) añade `bulk_snooze`, calculado con lo que ya tiene (`wears`, el
  estado más grave de cada pieza, `parts`, y los `dues` de todas las reglas con los
  `part_ids` de sus piezas directas, `views.py:170-175`), **sin consultas nuevas**:
  - `"parts"` si alguna pieza directa requiere atención → «Posponer sus avisos y los de
    sus piezas»;
  - `"own"` si no, y la pieza tiene 2 o más avisos que requieren atención → «Posponer
    todos sus avisos de una vez». **Sin número:** con lo que tiene `item_dashboard` no
    se puede contar lo mismo que `offered`, que también lleva lo ya pospuesto (D3, por
    `real_state`) y lo de segundo nivel o más. Ejemplo: Rueda con 2 reglas propias
    vencidas y el disco vencido pero pospuesto; el chip del disco dice «Pospuesto», así
    que «sus 2 avisos» sería falso: la página pospone 3 (y reinicia el del disco);
  - `"postponed"` si no, y alguna regla de una pieza directa tiene un aplazamiento que se
    le aplica (`any(d.snooze is not None for d in dues if d.rule.item_id in part_ids)`,
    el criterio de `postponed` y de `any_snooze` de la bici: también uno por adelantado o
    sin calcular), o la pieza tiene 2 o más reglas propias con aplazamiento (`w.snooze`
    no nulo; con una, su panel ya tiene su enlace) → «Cambiar o dejar de posponer todo».
    **No** con el estado más grave de cada pieza (`worst`, `views.py:176-178`): una pieza
    directa con sólo un aplazamiento por adelantado en una regla al día tiene `worst` en
    curso o al día, y la línea no saldría aunque la página en bloque enseñe el panel
    «Pospuesto ahora» con «Dejar de posponer todo»;
  - nada si la pieza está retirada o en cualquier otro caso (con un solo aviso propio,
    su panel ya tiene «Posponer aviso»).
  - Límite aceptado: una pieza a dos niveles de profundidad con un aviso o un
    aplazamiento, sin nada en el primer nivel, no hace salir la línea en el destino de
    arriba (sí en el del medio). La página de posponer sí la incluye.

### 6.4 Inicio y cabecera de la bici (B5, si P3 sigue la recomendada)

- `HomeBike` gana `snoozed: int = 0` (al final, con valor por defecto), contado en el
  mismo bucle (`home.py:137-143`) con las de `state == "snoozed"` y bici conocida.
- Insignia (`index.html:57` y `bike_detail.html:12`): Vencido/Revisar/Próximo como hoy;
  si no, con pospuestos, `<span class="chip st-snoozed">` con `#i-clock` y «1 aviso
  pospuesto» o «N avisos pospuestos»; si no, «Sin avisos» neutro.

### 6.5 Lo que no cambia

La página de cada regla, el Taller, la fila «N avisos pospuestos» de Inicio, la revisión
de una salida, los detalles técnicos, el cálculo, el anillo (sigue el estado real, no el
aplazamiento, como decidió garage-034), el importador de ProBikeGarage y el admin.

---

## 7. Casos límite, permisos y zonas horarias

- **Vacío:** nada que avisa → la página lo dice y no tiene formulario de posponer; un
  POST da «Nada que posponer…» y no escribe. Sin cantidades → el error de hoy.
- **Duplicados:** `shown_rules` repetidos no cambian el conjunto; una regla sale una vez
  en el alcance (`_rules`).
- **Límites:** los del formulario de hoy (36.500 días, decimales exactos); el «10 %» con
  sus redondeos y mínimos.
- **Lista cambiada:** una pieza montada o desmontada, una regla creada o borrada, una
  intervención o una salida entre ver y guardar → nada guardado, lista nueva (D8). Si
  un aviso cruza el 90 % por el calendario en ese rato, pasa lo mismo (riesgo aceptado).
- **Reenvíos e idempotencia:** D9. Dos pestañas a la vez se serializan con el cerrojo
  del dueño; la segunda sustituye a la primera.
- **Todo o nada:** un fallo en una regla (por ejemplo, un aplazamiento con fin posterior
  a «ahora») no deja aplazamientos a medias, tampoco cuando la regla que falla es la
  última y las anteriores ya se habían pospuesto.
- **Un solo inicio:** todas las reglas de una vez empiezan en el mismo instante, aunque
  el reloj avance mientras se guardan.
- **Otro usuario:** bici o pieza ajena → 404 en GET y POST, sin escrituras; ids ajenos en
  `shown_rules` → lista distinta, nada guardado; el alcance y las reglas sólo leen del
  dueño (`_scope`, `_rules`, `get_inventory`).
- **Métodos y CSRF:** sólo GET y POST (otros, 405); POST sin token, 403; GET sin
  escrituras; `never_cache`.
- **Zonas horarias:** el inicio es «ahora» del servidor (UTC), leído tras el cerrojo; los
  días son de 24 h desde ese instante, también a través de un cambio de hora (D5); las
  fechas se muestran en la zona de la persona (`local_date`).
- **Uso desconocido:** D14. **Retirados:** D18. **Piezas que entran o salen:** D13.

---

## 8. Bloques

Orden por dependencias. Cada bloque es un diff revisable (orientativo: hasta ~300
líneas de producción), sin refactor mezclado con comportamiento. Las cifras de líneas
son estimaciones.

**Reglas comunes a todos los bloques:**
- un solo escritor (agente Opus), de uno en uno, hasta 3 rondas de revisión;
- **pruebas primero**: las nuevas se ven fallar antes del cambio (se guarda la salida)
  y las guardas se ven pasar antes y después; derivadas del comportamiento, no de la
  implementación; casos límite explícitos (§7);
- `grep` de llamadores antes de tocar nada (`snooze_rule`, `presets`, `item_dashboard`,
  `bike_dashboard`, `HomeBike`, `_wear_row.html`);
- sin SPA, sin dependencias, sin scripts en línea (sólo `garage.js` diferido;
  `tests_mobile_shell.py:54-55`);
- `manage.py check` limpio y `makemigrations --check --dry-run` sin cambios;
- `suite-gate <B·n>` al cerrar cada bloque. Referencia de la rama en `ff093a9`: 3973
  passed, 720 subtests, 0 fallos;
- **mutaciones** (§10): cada regla nueva o cambiada se rompe a mano, una a una, y se
  anota cuántas detectan las pruebas («9/9»); cada superviviente es una prueba que falta,
  salvo que sea equivalente, y se dice;
- en Beads, una nota por bloque (la escribe quien orquesta).

| Bloque | Qué | Archivos | Líneas | Depende de |
|---|---|---|---|---|
| **B1** · Atajos de días en una constante (refactor, sin cambio visible) | D6 | `snooze_forms.py` | ~8 | — |
| **B2** · Servicio: lo que avisa en una bici o pieza, posponerlo y dejar de posponerlo | D1–D4, D8, D10–D14, D18 | `snoozes.py` | ~135 | P1, P2 |
| **B3** · Página «Posponer avisos» | D5–D9, D14, D18, D20 | `snooze_views.py`, `snooze_forms.py`, `urls.py`, `target_snooze.html` (nueva) | ~190 | B1, B2 |
| **B4** · Entradas en las fichas | D15 | `bike_detail.html`, `item_detail.html`, `views.py` (`bike_dashboard`, `item_dashboard`) | ~30 | B3 |
| **B5** · Bici con todo pospuesto en Inicio y en su ficha | D16 | `home.py`, `index.html`, `bike_detail.html` | ~15 | P3; B4 (misma plantilla) |
| **B6** · Documentación | D19 y el resumen | `docs/garage-domain.md`, `docs/garage-vs-probikegarage.md`, `docs/garage-export.md` | (docs) | B5, o B4 si P3 deja «Sin avisos» (entonces B5 no se hace) |

Con la alternativa de P1, un **B2a** con la migración 0013 va antes de B2 (§11). El
B2b opcional de §11 (terminar al desmontar, mover o retirar) sólo si el usuario lo pide
además.

### Detalle por bloque

**B1.** Refactor puro.
- *Cambio:* los tres atajos de días (`snooze_forms.py:37-38`) pasan a una constante de
  módulo (`DAY_PRESETS`) que `presets(rule)` copia (copias nuevas de cada diccionario:
  la vista no debe poder mutar la constante).
- *Pruebas:* ninguna nueva y ninguna tocada. Guardas: `tests_snoozes.py` (atajos, página
  de una regla) y `tests_retire_parts.py:374-390`.
- *Aceptación:* el diff no cambia ningún texto ni ninguna prueba; `suite-gate` con las
  mismas cifras que antes.
- *Capturas:* ninguna.

**B2.** Servicio (§6.1). Pruebas nuevas en `garage/tests_snooze_targets.py`, con el
fixture `garage` de `tests_mobile_home.py` (Carretera con la cadena en Revisar; Zapatillas
con las calas dentro) y reglas de bici con `on_bike`.
- *Pruebas que fallarán antes* (no existen las funciones):
  - `test_a_bike_offers_what_needs_attention_on_it_and_in_what_it_carries`: con una
    regla de bici vencida en Carretera, una vida útil vencida en la cadena (D2) y las
    Zapatillas montadas en ella, `offered` son exactamente la regla de la bici, las dos
    de la cadena (su cambio y su vida útil) y las calas (dentro de las Zapatillas), con
    `place` «bici», vacío, vacío y «sobre Zapatillas»;
  - `test_a_piece_offers_itself_and_its_parts_at_any_depth`: Zapatillas → sus calas,
    con `place` **vacío** (su padre es el propio destino); con un tercer nivel montado
    dentro de las calas y vencido, también, con `place` «sobre Calas»;
  - `test_calm_nodata_and_retired_are_not_offered`: una regla al día y una sin datos no
    salen en `offered`; `calm == 1`, `nodata == 1`. Una pieza retirada vencida que sigue
    montada **sólo se puede crear con el ORM** (retirar con los servicios cierra sus
    montajes, `installations.py:191-203`): se crea así, como dato incoherente, y no sale
    (`_scope` no la sigue). Una pieza con la retirada **programada para el futuro** sí
    sale (D18);
  - `test_an_already_postponed_alert_is_offered_again`: pospuesta por regla y activa,
    sale en `offered`, en `postponed` y en `snoozed`, no en `latent`;
  - `test_a_latent_snooze_is_postponed_but_not_offered`: pospuesta por adelantado en una
    regla al día, sale en `postponed` y en `latent`, no en `snoozed`, y `calm` no la
    cuenta;
  - `test_postponed_lists_every_snooze_that_applies`: uno sin calcular (pieza con el uso
    pendiente, evaluado **después** de su inicio) y uno agotado salen en `postponed` y en
    `inactive`, no en `snoozed` ni en `latent`; uno que una intervención dejó sin efecto
    no sale en ninguna;
  - `test_reading_writes_nothing` (sin INSERT, UPDATE ni DELETE);
  - `test_postpones_each_alert_with_the_same_amounts_and_start`: tras posponer 7 días con
    la nota «Antes del viaje», cada regla de `offered` tiene **un** registro abierto con
    `calendar_days == 7`, `started_at == NOW`, `notes == "Antes del viaje"`, su referencia
    guardada, y su `wear.state == "snoozed"`; la al día y la sin datos no tienen ninguno;
  - `test_one_start_even_if_the_clock_moves`: sin `at` y con `timezone.now` parcheado
    para que **avance un microsegundo en cada lectura**, todos los registros creados
    tienen el mismo `started_at` (D1, «con el mismo inicio»). Con el reloj fijo del
    fixture (`tests_snoozes.py:36-38`), leer «ahora» una vez por regla daría lo mismo y no
    se notaría;
  - `test_each_tenth_is_each_rules_own`: la cadena (420 km) queda en 42 km y 30 días; las
    calas (100 días) en 10 días;
  - `test_a_changed_list_saves_nothing`, parametrizada: falta un id, sobra uno, uno
    ajeno, `shown` vacío, una pieza con un aviso vencido montada entre leer y guardar,
    una pieza con aviso desmontada entre leer y guardar, una intervención entre leer y
    guardar → `ScopeChanged` con el texto de D8 y ningún registro nuevo;
  - `test_duplicates_in_the_list_do_not_matter`;
  - `test_nothing_to_postpone` y `test_amounts_are_required`: errores de §6.1, sin
    escrituras; también con `amounts` **y** `each_tenth` a la vez, y sin ninguno de los
    dos;
  - `test_all_or_nothing`: con un registro cerrado de una regla cuyo fin es posterior a
    «ahora» (creado con el ORM), el error nombra «{objeto} · {regla}: » y ninguna otra
    regla queda pospuesta. **La regla que falla es la última de `offered`** (la menos
    grave, o la ya pospuesta, que `by_severity` pone detrás) y la prueba lo comprueba
    antes de posponer: si fuera la primera, nada se habría guardado aunque no hubiera
    transacción común, y la mutación sobreviviría;
  - `test_double_submit_is_harmless`: dos llamadas iguales → un abierto por regla, el
    primero cerrado en el inicio del segundo, sin error;
  - `test_it_replaces_a_used_up_or_an_individual_snooze` (D3): el anterior queda con
    `ended_at == NOW` y el nuevo abierto con las cantidades nuevas; uno por adelantado no
    se toca;
  - `test_foreign_and_retired_targets`: ajeno → `InventoryNotFound` en las tres
    funciones; retirado → el error de §6.1 en `snooze_target` y el suyo en `end_target`
    (no 0), y **nada se cierra**: con las calas pospuestas y las Zapatillas retiradas
    después con los servicios (que desmontan las calas, `installations.py:191-203`),
    `end_target(Zapatillas)` da el error y el registro de las calas sigue abierto;
  - `test_never_in_the_future`: `at` futuro → el error de `_when`;
  - `test_one_intervention_releases_only_its_rule` (D10);
  - `test_it_ends_by_itself_with_the_days`: a 7 días menos un segundo, pospuestos; a 7
    días justos, otra vez su estado real;
  - `test_days_are_24_hours_across_a_clock_change`: inicio el 24 oct 2026 a las 12:00
    UTC (la hora de Madrid cambia el 25); a las 11:59:59 UTC del 31 sigue pospuesto, a
    las 12:00:00 ya no;
  - `test_unknown_usage_never_hides` (D14): una regla de pieza vencida por días y con
    umbral de km, y una regla de bici vencida, pospuestas con km y días; al quedar el uso
    sin calcular, la de la pieza vuelve a su estado real (Vencido), no «Pospuesto», y la
    de bici (cuenta salidas de la bici) sigue pospuesta; tras `rebuild_usage`, las dos
    pospuestas. Con sólo días, la de la pieza sí queda pospuesta (nada desconocido
    decide). `usage_pending` es verdadero sin uso calculado y falso con él. **Todo se
    evalúa a `inicio + 1 s`, no en el instante del inicio:** en ese instante el
    aplazamiento de una pieza es de fiar aunque el uso esté sin calcular
    (`maintenance_due.py:148`, `start == at`), así que evaluar en `NOW` daría «Pospuesto»
    y la prueba fallaría contra un código correcto;
  - `test_later_rules_and_parts_are_not_covered` (D13);
  - `test_a_moved_part_keeps_its_snooze` (D13): tras `transfer_installation` de la cadena
    a Gravel, sigue pospuesta; `end_target(Carretera)` no la cierra y `end_target(Gravel)`
    sí;
  - `test_end_closes_everything_open_in_the_scope`: uno pospuesto con la bici, uno por
    adelantado, uno pieza a pieza, uno agotado, uno sin calcular y uno que una
    intervención dejó sin efecto → `end_target` devuelve 6, todos cerrados en `NOW`,
    ninguno abierto en el alcance; el de otra bici sigue abierto; un segundo `end_target`
    devuelve 0.
- *Guardas:* `tests_snoozes.py`, `tests_parts.py`, `tests_retire_parts.py`.
- *Aceptación:* §6.1 y §7 cubiertos; `maintenance_due.py`, `presentation.py` y
  `models.py` sin cambios en el diff.
- *Capturas:* ninguna (sin cambios visibles).
- *Riesgos:* consultas por regla al posponer (unas 7 por aviso, por reutilizar
  `snooze_rule`): aceptable en un POST; se mide y se anota con 2 y con 10 avisos.

**B3.** Página (§6.2).
- *Pruebas que fallarán antes* (en `tests_snooze_targets.py`, clase de vista):
  - `test_get_shows_the_list_presets_and_form_and_writes_nothing`: con algo pospuesto y
    algo que avisa: 200, sin escrituras, cabeceras de `never_cache`; las filas de
    `offered`; los `shown_rules` ocultos de los dos formularios son exactamente los id de
    `offered`; el formulario de atajos tiene `data-busy` y los cuatro atajos, cada uno
    con su texto y su detalle `sr-only` literales de §6.2 (también el del 10 %); el del
    fin también tiene `data-busy`; ningún `<script>` en línea ni `style=`;
  - `test_the_page_says_what_is_left_out_and_what_is_postponed`: con 2 reglas en curso o
    al día, 1 sin datos y otra al día pospuesta por adelantado, la nota dice «(2 en curso
    o al día)» y «sin datos (1)», **no** cuenta la pospuesta por adelantado (no dice «3»),
    y añade «Lo pospuesto por adelantado (1) sigue igual: si vence antes de que termine,
    no avisará.»; el panel «Pospuesto ahora» lleva la línea «Por adelantado (ahora no
    avisa): …; si vence antes, no avisará.»;
  - `test_the_count_is_the_bikes_own`: Gravel con un aviso vencido pospuesto y otra
    regla al día pospuesta por adelantado; **fuera de su alcance**, la cadena de
    Carretera y las calas (dentro de las Zapatillas, que no están montadas en ninguna
    bici) también pospuestas → el panel de Gravel dice «1 aviso pospuesto en la bici y lo
    que lleva montado.» más la línea de por adelantado, y es el mismo número que las
    filas del grupo «Pospuestos» de su ficha (`bike_dashboard(...)["snoozed"]`), mientras
    que `home_snapshot(...).snoozed` es 3 (cuenta todo el garaje): ni la cadena ni las
    calas salen en el panel;
  - `test_inactive_lines_use_the_words_of_the_rule_page`: un agotado que requiere
    atención → «Aplazamiento terminado: {objeto} · {regla}. Se llegó a 7 días: el aviso se
    muestra.»; uno agotado en una regla al día → «… Se llegó a 7 días.», sin cola; uno sin
    calcular que requiere atención → «…: el aviso se sigue mostrando.»; cada uno igual
    que la frase de su página de regla (`snooze.html:22-24`);
  - `test_an_uncalculated_snooze_alone_shows_the_panel`: con un único aplazamiento en el
    alcance, sin calcular, la página tiene el panel con «Aplazamiento sin calcular: …» y
    el botón «Dejar de posponer todo», y no dice «aviso pospuesto»;
  - `test_nothing_to_postpone_has_no_snooze_form` y `test_retired_targets_have_no_forms`:
    bici y pieza retiradas, cada una con su texto de §6.2 (la de pieza dice que en su
    ficha cada aviso se puede posponer uno a uno);
  - `test_a_preset_postpones_and_goes_back_with_the_message`: redirección a la ficha y el
    mensaje exacto de D20, en singular y en plural, también con «10 % de cada regla»;
  - `test_typed_amounts_postpone`: «12,5» km → 12.500 m y 10 días;
  - `test_invalid_amounts_keep_what_was_typed_and_save_nothing`: km «0», días vacíos →
    «Debe ser mayor que cero; déjalo vacío si no se usa.» e «Indica también un máximo de
    días.», cada uno una vez;
  - `test_a_changed_list_comes_back_with_the_new_list`: con el formulario válido (km
    «150», días «10» y la nota «Antes del viaje») y la lista cambiada → el aviso de D8,
    los `shown_rules` nuevos y **lo escrito de vuelta**: los `value` de km y días son
    «150» y «10», y la nota sigue escrita; nada guardado;
  - `test_end_ends_everything_and_says_so`: «{destino}: ya no queda nada pospuesto.» y,
    la segunda vez, «{destino} no tenía nada pospuesto.»;
  - `test_ending_a_target_retired_meanwhile_says_it_is_retired`: GET de la página de una
    pieza con aplazamientos abiertos; se retira con los servicios; POST `action=end` → 200
    con el texto de retirada de §6.2, **no** «no tenía nada pospuesto» ni otro mensaje de
    éxito, y todos sus registros siguen abiertos;
  - `test_foreign_is_404_on_get_and_post_and_writes_nothing`;
  - `test_post_needs_csrf` (cliente con `enforce_csrf_checks=True` → 403) y
    `test_other_methods_are_405`;
  - `test_a_malformed_id_or_an_unknown_preset_is_an_error_not_a_500`;
  - `test_the_item_page_speaks_of_the_piece`: entradilla y textos vacíos de pieza;
  - `test_queries_do_not_grow_with_the_rules`: mismo número de consultas en GET con 2 y
    con 6 reglas en el alcance.
- *Guardas:* `tests_snoozes.py` (la página de una regla no cambia),
  `tests_retire_parts.py:374-390`, `tests_mobile_shell.py`, `tests_ui_guards.py`.
- *Aceptación:* textos de §6.2 literales; los tres formularios POST con estado ocupado;
  la página funciona sin JavaScript.
- *Capturas:* `posponer-bici` (`--url`, Gravel en la demo 8770: «Pastillas traseras» y
  «Disco 160 mm», éste sobre «Rueda trasera gravel»), `posponer-pieza` (Rueda trasera
  gravel: su disco) y `posponer-nada` (una bici o pieza sin avisos, si la demo tiene
  una; si no, se dice).
- *Riesgos:* nombres largos en la fila a 320 px (se mira en las capturas).

**B4.** Entradas (§6.3).
- *Pruebas que fallarán antes:*
  - `test_the_bike_offers_postponing_when_something_needs_attention`: con atención, la
    línea «Posponer avisos de la bici» con `href` a `bike-snooze`; sin nada, ninguna;
    sólo con pospuestos, «Cambiar o dejar de posponer todo»; **también** con sólo un
    aplazamiento por adelantado en una regla al día, y con sólo uno sin calcular;
  - `test_the_piece_offers_it_for_its_parts_or_for_two_of_its_own`: los tres casos de
    §6.3, y ninguno con un solo aviso propio ni con la pieza retirada. Caso de la pieza
    pospuesta: Rueda con 2 reglas propias vencidas y el disco vencido pero pospuesto →
    «Posponer todos sus avisos de una vez», **sin número** (la página pospone 3). Caso
    de la pieza directa con **sólo un aplazamiento por adelantado** en una regla al día
    (su chip, en curso o al día) → «Cambiar o dejar de posponer todo», y lo mismo con sólo
    uno sin calcular.
- *Guardas:* `tests_mobile_bike.py` (≤ 34 consultas) y `tests_mobile_item.py` (≤ 47 y
  constante al crecer): **mismas cifras**.
- *Capturas:* `bici` con Gravel y `pieza` con Rueda trasera gravel (`--url`).

**B5.** Bici con todo pospuesto (§6.4; sólo si P3 sigue la recomendada).
- *Pruebas que fallarán antes:*
  - en Inicio, una bici con un aviso vencido pospuesto: `snoozed == 1`, insignia «1 aviso
    pospuesto» con `st-snoozed` y `#i-clock`; con dos, «2 avisos pospuestos»; con uno
    pospuesto y uno próximo, la insignia de hoy «1 aviso» (Próximo) gana;
  - en la cabecera de la ficha, lo mismo;
  - con el escenario de `test_the_count_is_the_bikes_own` (B3): `HomeBike.snoozed` de
    Gravel es 1 y su insignia dice «1 aviso pospuesto», el mismo número que el panel de
    su página de posponer (lo pospuesto por adelantado no cuenta en ninguno de los dos);
    el de Carretera es 1 (su cadena); y `Home.snoozed` es 3, porque la fila de Inicio
    cuenta también las calas, que no están en ninguna bici.
- *Pruebas que cambian* (y se dice): `tests_mobile_bike.py:143-145`
  (`test_a_snoozed_rule_does_not_count`) pasa a esperar «1 aviso pospuesto».
- *Guardas:* `test_no_alerts_is_a_neutral_chip` (Inicio y ficha), `TestBikeWorst`
  (`alerts` y `worst` no cambian), los presupuestos de Inicio.
- *Capturas:* `garaje` y `bici` (Gravel) con todo pospuesto (§10, punto 5).

**B6.** Documentación, sin código.
- `docs/garage-domain.md`: un apartado «14 ter» tras §14 bis con D1–D4, D8, D11–D14.
- `docs/garage-vs-probikegarage.md`: la fila «Posponer» y el punto 7 de lo que le
  faltaba.
- `docs/garage-export.md`: D19 en una frase («las filas que se pospusieron de una vez
  comparten el inicio y la nota y, salvo con el atajo del 10 %, las cantidades»).

---

## 9. Fuera de alcance

- Casillas para elegir qué se pospone (D7): posible después, con un paso «Elegir
  cuáles».
- Posponer desde el Taller o todo el garaje (D15).
- Un filtro «Pospuesto» en Material, como el de ProBikeGarage: el Taller ya agrupa los
  pospuestos.
- Terminar un aplazamiento al desmontar, mover o retirar (D13), salvo con la alternativa
  de P1 y su B2b opcional (§11).
- Quitar «Posponer aviso» de la ficha de una pieza retirada (D18): hoy se ofrece regla a
  regla y aquí no cambia.
- Que los botones de posponer digan algo mientras envían (D9): `garage.js` sólo lo hace
  con «Guardar».
- Que el anillo mida el aplazamiento en vez del estado real.
- Elegir la fecha de inicio; un valor por defecto calculado (D6).
- Avisos fuera de la app (garage-027), el admin y el importador de ProBikeGarage.

---

## 10. Plan de verificación

1. **Por bloque:** las pruebas nuevas, vistas fallar antes del cambio, y las guardas,
   vistas pasar antes y después (se guarda la salida). Desde la raíz del árbol:
   `garage-test -m pytest -q -p no:cacheprovider <archivos>`, nunca dos `pytest` a la
   vez. `manage.py check` y `makemigrations --check --dry-run` sin cambios.
2. **Al cerrar cada bloque:** `suite-gate <B·n>` (unos 8 min, en segundo plano), 0 fallos
   frente a la referencia (3973 passed, 720 subtests) y la cifra nueva anotada.
3. **Mutaciones** (una a una, a mano; se anota «detectadas/hechas»):
   - B2: `offered` por `state` en vez de `real_state`; incluir lo al día; incluir lo sin
     datos; quitar la comparación con `shown`; comparar sólo «shown ⊆ offered»; alcance
     sólo directo; olvidar el retiro; `end_target` sólo con los activos; `end_target`
     sólo con las reglas del propio destino; sin transacción común (la detecta
     `test_all_or_nothing` porque la regla que falla es la última); el 10 % de la
     primera regla para todas; un `at` por regla, es decir, leer «ahora» en cada
     `snooze_rule` (la detecta `test_one_start_even_if_the_clock_moves`; con el reloj
     fijo sería indetectable); la nota sin pasar (`notes=""`); aceptar `amounts` y
     `each_tenth` a la vez; `place` con el destino como padre («sobre {destino}»);
     `postponed` sólo con los activos; `calm` contando lo de `latent`; `snoozed` por
     `wear.snooze.active` en vez de `wear.state`; `end_target` con un destino retirado
     devuelve 0 (o cierra algo) en vez del error;
   - B3: preset sin `shown`; redirección a otra página; singular y plural del mensaje;
     quitar `data-busy` de atajos o fin; 500 con un id mal formado; GET que escribe;
     el panel «Pospuesto ahora» sólo con `snoozed`; la nota sin la frase de lo pospuesto
     por adelantado; el texto de pieza retirada en una bici; N con `Home.snoozed` (todo
     el garaje) en vez del alcance; el formulario vuelve vacío tras `ScopeChanged`; el fin
     con un destino retirado redirige con «no tenía nada pospuesto»; la cola del agotado
     con «se sigue mostrando»;
   - B4: condición invertida; «≥ 2» por «≥ 1»; línea con la pieza retirada; un número en
     la línea `"own"`; la línea de la bici sólo con `snoozed`; la línea de la pieza sólo
     con `worst.state == "snoozed"` en vez de `due.snooze` de sus piezas directas;
   - B5: insignia de pospuesto aunque haya atención; plural.
4. **Revisión:** hasta 3 rondas por bloque, revisor sin el contexto de la
   implementación y con un caso reproducible por hallazgo (idealmente, una prueba que
   falle).
5. **CDP y capturas** (demo de esta copia, puerto 8770, usuario `demo`, base ficticia de
   esta copia; reiniciar con `demo-restart` tras cada cambio de código; nunca los puertos
   8768 ni 8769 ni sus bases):
   - en `posponer-bici`: un doble toque en un atajo hace una sola petición, con la
     petición interceptada y fallada en CDP (`Fetch`) para no escribir nada; lo mismo en
     «Dejar de posponer todo»; al volver atrás, los botones vuelven a estar listos;
   - con escritura, **sólo en la base ficticia de esta copia**: «1 semana» en Gravel;
     capturas `bici` (Gravel), `garaje`, `taller` y `posponer-bici`; después «Dejar de
     posponer todo» y una consulta de sólo lectura que confirme que no queda nada abierto
     en su alcance (los registros cerrados se quedan en esa base, y se dice);
   - `capture.mjs`: las 12 pantallas y las de cada bloque (`--url`) a los 6 tamaños y los
     2 temas, salida fuera del repositorio; criterio **0 desbordes** (`scrollWidth ≤
     clientWidth`) y **0 errores de consola** en `report.json`.
6. **No verificable en local**, y se dice así al cerrar: cómo lo hace ProBikeGarage en lo
   que «no se sabe» (§2; no se crea ningún aplazamiento allí); el uso con los datos reales
   del usuario; el aspecto en un teléfono real.

---

## 11. Alternativa de P1: grupo con migración 0013

Sólo si el usuario la elige. Cambia B2 y añade B2a; el resto igual. B2b es opcional y
sólo va si el usuario lo pide además.

- **Modelo** `MaintenanceSnoozeGroup(OwnedResource)`: `bike` o `item` (FK **`CASCADE`**,
  exactamente uno, `CheckConstraint` `garage_snoozegroup_target_xor`), `started_at`,
  `ended_at` (nulo o ≥ inicio), `notes`. `MaintenanceSnooze.group`: FK nula,
  `SET_NULL`, `related_name="rows"`. Las cantidades siguen en cada registro (el «10 %»
  las tiene distintas). **Un grupo abierto por destino:** dos `UniqueConstraint`
  parciales en la 0013, `garage_snoozegroup_one_open_per_bike` (sobre `bike`) y
  `garage_snoozegroup_one_open_per_item` (sobre `item`), las dos con `ended_at` nulo;
  así «el grupo abierto del destino» nunca es ambiguo.
  - **Por qué `CASCADE` y no `PROTECT`.** `MaintenanceSnooze.rule` es `CASCADE`
    (`models.py:409`): al borrar las reglas de una pieza se borran sus registros, pero
    el grupo quedaría. Con `PROTECT`, ese grupo huérfano, que ya no significa nada,
    impediría borrar la pieza o la bici: `delete_inventory` (`ownership.py:176-184`)
    convierte el `ProtectedError` en «This resource is referenced by inventory or
    history.». Hoy una pieza o una bici sin reglas ni historia se puede borrar (desde el
    admin), y eso no debe cambiar. `CASCADE` no borra nada que importe: mientras el
    destino tenga reglas, ellas ya lo protegen (`ServiceTarget`, `PROTECT`); y si el
    grupo aún tiene registros de reglas de otras piezas (el disco de una rueda), esos
    registros se quedan, con `group` nulo, como aplazamientos pieza a pieza.
- **Migración `0013_maintenancesnoozegroup`** (B2a, aditiva): `CreateModel` y `AddField`
  nulo; los registros de hoy quedan con `group` nulo. Prueba de la migración: de 0012 a
  0013 con aplazamientos existentes (siguen igual y con grupo nulo) y vuelta atrás;
  `makemigrations --check`. Nunca en Neon; Docker Compose `web` migraría al arrancar:
  no se usa.
- **Comportamiento:** posponer crea el grupo y sus registros, y **se salta** los avisos
  con un aplazamiento activo pieza a pieza (quedan aparte, D3). **Volver a posponer el
  mismo destino** (un doble toque, D9, u otro atajo) cierra en `at` su grupo abierto y
  sustituye sus registros abiertos por los nuevos, en la misma transacción: sin error y
  sin dos grupos abiertos. Los registros activos **de un grupo de otro destino** (el disco
  pospuesto con su rueda, al posponer después la bici) se tratan como pieza a pieza: se
  saltan, se enseñan como tales y la bici no los cierra. «Dejar de posponer» cierra sólo
  los registros abiertos del grupo abierto del destino y el grupo; un grupo sin registros
  activos cuenta como terminado (cálculo, sin escritura).
- **Pruebas de B2 con la alternativa, además de las de §8:** posponer dos veces la
  bici → un solo grupo abierto, el primero cerrado en el inicio del segundo, y
  un registro abierto por regla, del segundo; con la rueda pospuesta como grupo (con su
  disco) y después la bici, el registro del disco sigue en el grupo de la rueda, la
  página de la bici lo enseña como pieza a pieza, y «Dejar de posponer» en la bici no lo
  cierra (en la rueda, sí).
- **Pruebas de B2a, además de la migración:** dos grupos abiertos del mismo destino,
  creados con el ORM → `IntegrityError` (la restricción), y uno abierto y otro cerrado,
  sin error; una pieza sin reglas, con un grupo antiguo cuyos registros se borraron con
  sus reglas, se puede borrar con `delete_inventory`, y el grupo desaparece; al borrar el
  destino de un grupo que aún tiene registros de otra pieza, esos registros se quedan,
  abiertos y con `group` nulo.
- **B2b, opcional (no entra con la alternativa salvo que el usuario lo pida):** cerrar
  los registros del grupo de una pieza al desmontarla, moverla, reemplazarla o retirarla
  (D13). Toca `installations.py` (`close_installation`, `_transition`, que usan mover y
  reemplazar, `update_installation`, que puede poner `ended_at` o cambiar la bici o el
  padre desde la edición del montaje, `installations.py:125-132`, `delete_installation`,
  `:150-154`, y `_close_for_retirement`) y `retirement.py` (retirar con lo montado).
  Pruebas por operación, también para la edición y el borrado de un montaje abierto:
  cada una cierra sólo los registros del grupo de esa pieza, en el instante de la
  operación (el `ended_at` puesto en la edición; «ahora» al borrar); lo pospuesto pieza a
  pieza no se toca; una operación con fecha pasada no cierra antes del inicio del
  registro; una edición que no saca la pieza (sólo la nota o la posición) no cierra
  nada. Depende de B2a y B2.
- **Exportación:** tabla `snooze_groups` y la columna `group_id` al final de `snoozes`
  (aditivo, `version: 1`).
- Estimación: B2a ~70 líneas y sus pruebas (con las dos restricciones); B2 ~+60 (cerrar
  el grupo anterior y saltar los de otro destino); B2b (opcional) ~70 líneas más sus
  pruebas, en un bloque propio tras B2.

---

## 12. Registro de la crítica

Cada hallazgo se intentó refutar antes de aplicarlo: leyendo el código en `ff093a9` y,
para R1-07, con una lectura de la demo de esta copia dentro de una transacción deshecha
(con «Rueda trasera gravel» como destino, `_scope` da como padre del casete y del disco
la propia rueda). Ninguno se pudo refutar.

Ronda 2: igual, leyendo el código en `ff093a9` (sin escribir nada ni tocar la demo) y,
para R2-07, resolviendo contra el árbol cada `*.py` citado con la regla de «Rutas»: sólo
fallaban los tres del hallazgo (los demás que no existen son archivos nuevos de esta
tarea o herramientas fuera del repositorio). Ninguno se pudo refutar.

| Ronda | Id | Severidad | Resultado | Motivo |
|---|---|---|---|---|
| 1 | R1-01 | importante | Aplicado | Reproducido en el código (`models.py:409` `CASCADE`, `ServiceTarget` `PROTECT`, `ownership.py:176-184`): con `PROTECT` un grupo huérfano impediría borrar la pieza; §11 pasa a `CASCADE`, con su motivo y dos pruebas en B2a. |
| 1 | R1-02 | menor | Aplicado, con ajuste | Reproducido (`maintenance_due.py:148`, `SnoozeState.status`): el panel salía sólo con activos. Sale si **algún aplazamiento se aplica** (`wear.snooze`), como `snooze.html:16-24`, y no por registro abierto en bruto: uno que una intervención dejó sin efecto no se enseña (tampoco hoy), aunque `end_target` lo cierra. Listas `inactive`, `any_snooze` en la ficha de la bici y pruebas en B2, B3 y B4. |
| 1 | R1-03 | menor | Aplicado | Reproducido (`presentation.py:270-276`, `_snooze_note.html:2`): `calm` ya no cuenta lo de `latent`, y la nota añade que lo pospuesto por adelantado no avisará; prueba en B3. |
| 1 | R1-04 | menor | Aplicado | Reproducido (`Wear.snoozed` exige `real_state` en `ATTENTION`): el recuento del panel es `snoozed`, el mismo que `Home.snoozed` y la insignia de P3; lo de por adelantado va en líneas aparte; pruebas en B3 y B5 con el mismo escenario. |
| 1 | R1-05 | menor | Aplicado | Reproducido (`views.py:171-178`: el chip del disco pospuesto es «Pospuesto», no cuenta como atención): la línea `"own"` va sin número; caso añadido a B4. |
| 1 | R1-06 | menor | Aplicado | Reproducido (`item_detail.html:13-36`, `_snooze_note.html:3`; `snooze_edit` y `snooze_rule` no miran el retiro): D18 y los textos de retirada ya no dicen que los avisos de la pieza no se muestran; quitar «Posponer aviso» de una pieza retirada, fuera de alcance (§9). |
| 1 | R1-07 | menor | Aplicado | Reproducido en el código (`parts.py:62`) y en la demo: `place` es vacío si el padre es `None` o el destino; prueba de pieza con `place` y tercer nivel. |
| 1 | R1-08 | menor | Aplicado, con ajuste en (2) | (1) evaluar a `inicio + 1 s`; (3) nota y `amounts` con `each_tenth`; (4) la regla que falla, la última; (5) la pieza retirada, sólo con el ORM y se dice, más la retirada programada. (2) No se quita la mutación: con el reloj fijo del fixture es indetectable, así que se añade `test_one_start_even_if_the_clock_moves`, con un reloj que avanza, que sí la detecta. |
| 1 | R1-09 | menor | Aplicado | Reproducido (`garage.js:223` sólo cambia los botones que empiezan por «Guardar»): D9 ya no promete «Guardando…»; queda fuera de alcance (§9). |
| 1 | R1-10 | menor | Aplicado | Reproducido (D6, `snooze_forms.py:39-49`): D19 y B6 dicen que se comparten el inicio y la nota y, salvo con el 10 %, las cantidades. |
| 1 | R1-11 | menor | Aplicado | El detalle `sr-only` del 10 % no tenía texto (cada aviso lleva sus cifras): fijados los cuatro atajos y su detalle en §6.2 y en la prueba de B3. |
| 1 | R1-12 | menor | Aplicado | Reproducido (`parts.py:66-74` no filtra; la demo tiene una vida útil en el casete de Gravel): D2 incluye la vida útil, [052], con la alternativa de excluirla descartada; prueba en B2. ProBikeGarage la guarda como un intervalo más (`docs/garage-vs-probikegarage.md:27`). |
| 1 | R1-13 | menor | Aplicado | Reproducido en el informe del 21 nov (§3): «en cada intervalo cubierto» era inferido; §2 lo separa en OBSERVADO e INFERIDO. |
| 1 | R1-14 | menor | Aplicado | §11 lo dejaba como «opcional» sin bloque ni coste: ahora es B2b, opcional, con archivos, pruebas y estimación; P1 lo separa como «opcional, más trabajo». |
| 2 | R2-01 | menor | Aplicado, con ajuste | Reproducido (`views.py:176-178`: `worst` guarda una fila por pieza; un aplazamiento por adelantado no la hace «snoozed»): `"postponed"` usa `due.snooze` de las piezas directas, sin consultas nuevas; las reglas propias siguen con «2 o más» (con una, su panel ya da el enlace). La línea de la bici dice «… todo»; caso y mutación en B4. |
| 2 | R2-02 | menor | Aplicado, con ajuste | Reproducido (`parts.py:51-52` alcance vacío; `_close_for_retirement` sólo cierra montajes): `end_target` rechaza el retirado sin cerrar nada, y la vista vuelve a la página con el texto de retirada. El error dice «no se deja de posponer en bloque» y el texto de retirada, «no se pospone ni se deja de posponer», en vez de repetir el de posponer. Pruebas en B2 y B3. |
| 2 | R2-03 | menor | Aplicado | Reproducido (`home.py:153` cuenta todas las `wears` no retiradas): N es el de la insignia y el grupo «Pospuestos» de la bici, no el de la fila de Inicio; la prueba de B3 (renombrada `test_the_count_is_the_bikes_own`) y la de B5 añaden lo pospuesto fuera del alcance. |
| 2 | R2-04 | menor | Aplicado | Reproducido (`snooze_views.py:52-64`: el formulario sigue ligado si falla el servicio): §6.2 lo dice para `ScopeChanged` y cualquier error; la prueba de B3 comprueba los `value` y la nota. |
| 2 | R2-05 | menor | Aplicado | Huecos reales (sin restricción de un grupo abierto; `update_installation` y `delete_installation`, `installations.py:125-132`, `:150-154`, no estaban en B2b): un grupo abierto por destino con dos restricciones parciales, volver a posponer cierra el anterior, los de otro destino van aparte; pruebas y estimación en §11; P1 lo dice en llano. |
| 2 | R2-06 | menor | Aplicado | Ninguna fuente lo observa (`docs/garage-vs-probikegarage.md`, «no se observó»; el informe del 21 nov no lo trata): «No se observó». |
| 2 | R2-07 | menor | Aplicado | `export.py` y `ownership.py` están en `garage/services/`, y el importador en `garage/importers/`: añadidos a la lista y ruta completa. |
| 2 | R2-08 | menor | Aplicado | Reproducido (`snooze.html:22` dice «: el aviso se muestra» en el terminado; «se sigue mostrando», sólo en `:23-24`): textos literales y prueba nueva en B3, con su mutación. |
| 2 | R2-09 | menor | Aplicado | Con la alternativa de P3 no hay B5: B6 depende de B5 o, si P3 deja «Sin avisos», de B4. |

---

## 13. Implementación (21 nov 2026)

Agentes Opus de uno en uno; por bloque: pruebas primero, mutaciones a mano, hasta 3 rondas
de revisión adversarial y `suite-gate` al cerrar. Sin commit; sin migración.

| Bloque | Mutaciones | Revisión | Suite al cerrar |
|---|---|---|---|
| B1 · `DAY_PRESETS` | 10/10 | 1 ronda: 1 menor (la desviación de abajo) | 3974 + 720 |
| B2 · Servicio | 46/46; 5/5 en la corrección | 1 ronda: 3 menores (2 mutaciones supervivientes cubiertas; B2-R1-01 pendiente) | 4021 + 720 |
| B3 · Página «Posponer avisos» | 53/53; 11/11 en la corrección | 1 ronda: 3 menores (mutaciones supervivientes cubiertas) | 4054 + 720 |
| B4 · Entradas en las fichas | 25/25 | 1 ronda: 3 menores (mutaciones supervivientes cubiertas) | 4080 + 720 |
| B5 · Chip «N avisos pospuestos» | 24/26 (2 equivalentes) | 1 ronda: sin hallazgos | 4103 + 720 |
| B6 · Documentación | — (sólo docs) | 1 ronda: 1 menor (nota de actualización del comparativo) | 4103 + 720 |

Comprobado además: CDP en la demo de esta copia (doble toque en un atajo y en «Dejar de
posponer todo» = una petición; volver atrás deja los botones listos); escritura real sólo
en la base ficticia de esta copia; capturas de B3, B4 y B5 a 6 tamaños y 2 temas, con 0
desbordes y 0 errores de consola; las consultas de las fichas no cambian (34, 34, 47, 48).

**Desviaciones, para el repaso con el usuario (garage-052):**
- B1: una prueba de guarda nueva (`TestForm::test_presets_are_fresh_for_every_caller`), que
  pasa con el código de antes y de después: sin ella sobrevivían 3 mutaciones (14 días,
  copia superficial y sin copia). La spec decía «ninguna nueva».
- B3: los errores de la página van en un bloque `role="alert"` tras la cabecera; el
  formulario se llama «Posponer los avisos de {nombre}»; con el destino retirado no se
  repite el mensaje del servicio junto al texto de retirada.
- B4: «requiere atención» de las líneas de la pieza es el estado mostrado (un aviso
  pospuesto no cuenta); con una sola regla propia con un aplazamiento agotado o sin
  calcular y sin atención, ni su panel ni la línea en bloque enlazan para cambiarlo.
- B5: `.bike-hero .chip { white-space: normal; }` en `garage.css`: a 320 px «2 avisos
  pospuestos» salía de la tarjeta (medido con CDP; `capture.mjs` sólo mira el desborde del
  documento). A 320 px el chip ocupa dos líneas.
- B6: el comparativo con ProBikeGarage sólo actualiza la fila «Posponer» y «Lo que aún
  falta», con una nota de fecha; el resto conserva el estado del 18 oct.

**Pendiente [052]/[023], B2-R1-01:** posponer en bloque reutiliza `snooze_rule` sin
tocarlo y cuesta unas 41 consultas por aviso (107 con 2, 435 con 10); dejar de posponer,
unas 28 por registro; `target_alerts`, 19 constantes. Correcto, pero hay que medir la
latencia contra la base de producción al desplegar; el remedio sería una variante interna
de `snooze_rule` sin repetir cerrojo, permisos y `full_clean`.
