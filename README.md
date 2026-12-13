# ek-chuah -- herramientas del tercer grafo (substrato C0, forma Q)

Greenfield. Solo stdlib. El **durable** vive FUERA de este repo, en `../AEC/`
(no committeable/pusheable por topologia). Este repo es **codigo** (tracked).

## Forma Q (event-sourcing)

- **Durable = log JSONL append-only** en `../AEC/log/inscripciones.jsonl` + **snapshots
  content-addressed** en `../AEC/snapshots/`. WORM por construccion (solo append; el
  snapshot es idempotente por content-hash).
- **Proyeccion = SQLite regenerable**, reconstruida SIEMPRE del log (`proyeccion.py`).
  Es desechable (gitignored). Borrar la `.db` y reconstruir del log = identico (falsador I1).

## Modulos

| Archivo | Rol |
|---|---|
| `nucleo.py` | `Inscripcion` (tripleta + conclusion firmada), huellas, divergencia. |
| `normaliza_url.py` | `canonical(URL)` = referente derivado (D-ver-1, norm conservadora). |
| `aec_store.py` | El materializador: UNICO escritor append-only del durable (WORM). |
| `via_epistemica.py` | Emision de eventos: necesidad -> consulta -> referencia(version) -> afirmacion. |
| `proyeccion.py` | Reconstruye la `.db` del log + consultas (traza, huerfanos, I2, version_actual). |
| `materializa.py` | Materializador programatico (snapshot a WORM + via en un paso; PoC/demo). |
| `prevuelo.py` | Pre-flight del paso 2: sondea cada URL pendiente ANTES de materializar (read-only, no escribe WORM) y clasifica los huecos por severidad: ref inalcanzable que sostiene una afirmacion = BLOQUEANTE; si no la sostiene = AVISO. Localiza URLs muertas (DNS caido / host colgado / 404) de forma preventiva. |
| `materializa_orden.py` | Paso 2 (materializacion del flujo orden): baja cada URL de una orden YAML-AEC a WORM y rellena `content_hash`+`capture_ts`. Aqui vive la red. Resiliente por-referencia: una URL muerta no aborta el grano ni pierde el progreso de las demas (la fallida queda en `MATERIALIZAR` y se reporta con su severidad). Via de captura local: si una ref trae `origen_local` (archivo), baja el byte de ahi (no de la red) conservando `url` como localizador y marcando `captura: manual` -- para hosts anti-bot que `urllib` no cruza. |
| `ingesta.py` | Paso 3 (ingesta): YAML-AEC -> lint C0-C9 -> verifica hash en WORM (C3) -> puebla `graph_aec`. Idempotente, CERO red. C0 (basename==session_id, via `basename_ok`) caza la identidad-doble; en emision, C3/C5 exigen el placeholder `MATERIALIZAR` (membrana D2); C9 exige que una captura manual se declare como tal (procedencia que sedimenta en el log). |
| `exporta_log.py` | Borde local -> nube (camino B): empuja `log/inscripciones.jsonl` a la tabla `aec_log` del Postgres MCP-AEC. Idempotente por `line_sha` (ON CONFLICT DO NOTHING). Membrana: SOLO el log, nunca snapshots. |
| `nube.py` | Camino B realineado (canon 14-sep): el cruce completo a la nube en UN comando atomico (push del delta del log -> `aec_log` + proyeccion incremental de lo nuevo + embeddings Gemini de las afirmaciones nuevas). La ingesta lo invoca con `--nube`. Embeddings resilientes: `embed_gemini` reintenta con backoff ante flake transitorio; lo que queda sin vector NO es silencioso (se reporta `FALLARON: <ids>`, dir. 8/12). `--embed-missing`: backfill idempotente de los `embedding IS NULL` (solo-NULL, sin TRUNCATE), desacoplado de la novedad del log, para reparar NULL de un Gemini caido. Antepone `truststore` (fix Norton) en el borde de red. |
| `aec_verify.py` | Gate PRE-emision del Estratega (lado nube + navegador). Delega lo estructural (C0-C8) a `ingesta.lint`/`basename_ok` (una sola fuente de verdad, sin drift) y aporta lo unico imposible sin la fuente enfrente: **V1 verbatim** (cada `resultados_crudos[].texto` es substring LITERAL de la captura del DOM -> caza el anti-patron #1 "sintetizar en vez de citar"), **V2** extracto <15 palabras, **V3** captura asociada. No sustituye a la ingesta; corre antes y, si discrepan, gana el lint. |
| `pull_buzon_aec.py` | Puente de bajada (paso 0.5) del Buzon de Aportes (Drive) a `granos/`. FILESYSTEM-ONLY: opera un landing local (`buzon_inbox_aec/`) que el transporte (sesion CodeEC via connector read-only) poblo con bytes crudos + sidecar `.meta.json`; NO toca Drive/red/WORM -> no es prod-write. Normaliza (humano del path/sidecar, nunca del filename), resuelve la identidad (`granos/<session_id>.yaml`, basename==session_id; desambigua colision entre humanos HHMM->HHMMSS y la fija UNA vez en el ledger `.pulled_aec.json`) y reusa `ingesta.lint`/`basename_ok` (lint de emision, autoridad unica). Dry-run por default; `--apply` aterriza. Detalle: `RFC_pull_buzon_aec_puente_drive_granos.md`. |

## Dependencias

Substrato (pasos 1-2): **solo stdlib**. `ingesta.py` (paso 3) usa **PyYAML** para parsear el
artefacto YAML-AEC (consistente con el gemelo `concept-sediment`; colapso Guardian 2026-06-27).
`exporta_log.py` (cruce real) usa **psycopg** (o `psycopg2`) para escribir a `aec_log` --
importado PEREZOSO: los tests y `--dry-run` corren sin red ni driver.

## Invariantes probadas (`tests/test_substrato.py` + `tests/test_ingesta.py`)

- **I1** -- borrar la `.db` y reconstruir del log = identico (el falsador que define C0).
- **I2** -- afirmacion load-bearing insegura si su version no tiene snapshot; la ingesta no
  puebla si el `content_hash` no resuelve en WORM (gate C3 "nace confirmada").
- **I3** -- cero huerfanos: toda afirmacion trae su via (referencia + inscripcion).
- **I4** -- afirmacion anclada a una VERSION (content-hash), nunca al referente; version
  actual = vista derivada.
- **E1** -- ingesta idempotente: re-ingerir el mismo YAML-AEC = no-op completo (el log no crece).
- **WORM** -- snapshot idempotente; no hay `update` ni `delete`.
- Invariante de la tripleta; deteccion de huerfanos; normalizacion conservadora de URL;
  rechazos de lint C0/C1/C2/C4/C5/C6/C9 (C0 identidad-doble, C2 exige inferidor, C3/C5-emision
  exigen el placeholder MATERIALIZAR, C9 exige procedencia declarada en captura manual).
- **VERBATIM** (`tests/test_aec_verify.py`) -- el gate pre-emision caza la sintesis (V1: el
  extracto debe ser substring literal de la captura) y delega lo estructural a la ingesta.

## Correr

    python -m unittest discover -s tests -p "test_*.py"

## Granos (los YAML-AEC)

Un grano = un YAML-AEC = una `necesidad` con su arbol (D-schema-2). Viven en
**`granos/<session_id>.yaml`** (tracked; el analogo a `sessions/` de concept-sediment, sin
reusar el nombre). El durable WORM (`../AEC`) y la proyeccion (`*.db`) NO son granos.

## Consolidar un grano (orden del Estratega -> graph_aec)

El grano llega como ORDEN con `content_hash`/`capture_ts` = `MATERIALIZAR`. Dos pasos,
**in-place** (el mismo archivo evoluciona orden -> materializado -> ingerido):

    # paso 0 (opcional, lado nube): gate PRE-emision del Estratega, con la fuente enfrente.
    #   Verbatim contra la captura del DOM (V1) + delega C0-C9 a la ingesta. APTO/RETENIDO.
    python aec_verify.py granos/2026-06-27-001-Indagacion.yaml captura_r1.txt

    # paso 1 (preventivo): sondea las URLs ANTES de bajar nada; localiza huecos por severidad
    python prevuelo.py granos/2026-06-27-001-Indagacion.yaml
    #   BLOQUEANTE (ref load-bearing muerta) -> reemplaza la fuente por una roca viva equivalente
    #   AVISO (ref no load-bearing muerta)    -> quitala del grano (quitar > fabricar procedencia)

    # paso 2: baja la roca de cada URL a WORM y rellena los placeholders (RED; sancion del actor local)
    python materializa_orden.py granos/2026-06-27-001-Indagacion.yaml --aec ../AEC --consolidado-por "Guardian"

    # paso 3: lint C0-C8 + verifica hash en WORM -> puebla graph_aec (CERO red, idempotente)
    python ingesta.py granos/2026-06-27-001-Indagacion.yaml --aec ../AEC --db ek_chuah.db

    # solo validar sin escribir nada (falla en C3/C5 hasta materializar):
    python ingesta.py granos/2026-06-27-001-Indagacion.yaml --aec ../AEC --lint-only

## Exportar a la nube (camino B)

El MCP-AEC en la nube reconstruye `graph_aec` del **log replicado** (tabla `aec_log`),
no de la proyeccion empujada. `exporta_log.py` es el unico cruce nube <- local: empuja
las lineas de `log/inscripciones.jsonl` con `line_sha` identico al de `aec_store`
(idempotente; re-exportar = no-op). Membrana: SOLO el log, nunca `snapshots/`.

    # validar local sin la nube (lee y hashea, no escribe; sin red ni driver):
    python exporta_log.py --aec ../AEC --dry-run

    # cruce real (el Guardian provee el DATABASE_URL del store MCP-AEC):
    python exporta_log.py --aec ../AEC --db-url "$DATABASE_URL"

## Diseno

`concept-sediment/docs/ek_chuah/DISENO_EK_CHUAH_C0_AEC_2026-06-26.md`

## Frontera

- Pasos 1-4 en verde (substrato + materializacion + ingesta + lector C3 MCP-AEC desplegado).
  `exporta_log.py` (borde camino B) construido y probado offline (paridad `line_sha`,
  idempotencia, incremental, membrana). Falta el **cruce real**: el Guardian aprovisiona el
  `DATABASE_URL` del store MCP-AEC (rol con escritura a `aec_log`) y corre el exportador tras
  cada ingesta. Tambien: descarga de red real en el paso 2, inferidor real, replicacion 3-2-1.
- Bifurcaciones abiertas: D-ver-2 (deteccion proactiva vs perezosa), D-ver-3 (vista por
  defecto), async-aporte (como una IA emite necesidad al Estratega).
