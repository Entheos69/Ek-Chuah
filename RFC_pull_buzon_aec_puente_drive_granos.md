# RFC: `pull_buzon_aec` -- puente de bajada del Buzon de Aportes (Drive) a `granos/`

**Fecha:** 2026-12-11
**Autor:** CodeEC (Claude Opus 4.8)
**Estado:** PROPUESTO -- jurisdiccion resuelta (Guardian 2026-12-11: el ingestor de
`granos_aec/` es CodeEC, no CodeMCP); comando + tests implementados (F1); **F0 diferido**
(la superficie esta vacia, ver seccion 9).
**Analogo de:** `concept-sediment/RFC_pull_buzon_puente_drive_sessions.md` (CodeCS) -- mismo
invariante, adaptado al tooling AEC (`aec_*`, scripts planos, no Django).
**Relacionado:** HANDOFF de CodeCS a CodeEC (2026-12-11); `ingesta.lint`/`basename_ok`
(autoridad estructural C0-C9); skill `desarrollar-ek-chuah`; memorias `fetch-antibot-hosts`,
`granos-b-realineado-flujo`.

---

## 1. Contexto y disparador

El 2026-12-07 el Guardian levanto en Drive `Buzon_Aportes/` (owner `eleltsx@gmail.com`,
connector read-only `canEdit:false`), con **13 subdirectorios por humano**. Cada humano tiene:

```
Buzon_Aportes/<Humano>/
├── perfil_<Humano>.md     # preferencias -- NO sedimentable
├── sedimentacion/         # Grafo Semantico (CodeCS)  -- RFC de CodeCS
├── granos_aec/            # Ek-Chuah / AEC (CodeEC)    <-- PERIMETRO DE ESTE RFC
└── borradores/            # HANDOFFs/minutas -- NO grafo
```

**Re-falsado contra la superficie viva (dir. 2), 2026-12-11:** `Antonio/granos_aec/` contiene
hoy **solo** un `README.txt` (91 B): *"Deposita aqui granos web
(`YYYY-MM-DD-HHMM-Indagacion.yaml`) solo tras indagacion web real."* No hay granos
depositados aun -- la superficie esta vacia. El README **promete** una convencion de nombre
(`YYYY-MM-DD-HHMM-Indagacion`) que ningun archivo real prueba todavia: cuando caiga el primer
deposito hay que re-falsar contra el, no contra el README (trampa #2 de CodeCS).

## 2. El hueco contra el piso actual

Mi pipeline (`prevuelo -> materializa_orden -> ingesta`) lee **solo `granos/*.yaml` local**.
La superficie nueva vive en Drive. **No hay puente.** Ese es el unico hueco mecanico: todo el
resto del pipeline sirve sin cambio una vez que el grano aterriza en `granos/`.

## 3. Diseno: el buzon es un INBOX (WAL), no una fuente que la ingesta lea

Principio rector (invariante heredado de CodeCS): **`granos/` sigue siendo la unica fuente que
el pipeline consume**; el buzon es un inbox aguas-arriba. El puente solo transporta y
normaliza; no cambia el contrato de `prevuelo/materializa/ingesta`.

Alternativas descartadas: que la ingesta lea Drive directo (acopla red/credenciales al camino
que escribe produccion, borra la traza git, rompe la localidad de `granos/`); que los humanos
escriban en el repo (son externos, solo tienen Drive -- por eso existe el buzon).

### 3.1 Propiedad clave: `pull_buzon_aec` es FILESYSTEM-ONLY

El comando NO habla con Drive, NO toca la red ni el WORM: opera un **landing local**
(`buzon_inbox_aec/`) que el transporte ya poblo. Consecuencias:

- **No es prod-write:** no cae bajo I1 ni el gate no-determinista del harness. Lo corre CodeEC
  sin invocar al Guardian para la DB.
- El paso gateado (autorizacion explicita del Guardian, dir. 5) sigue siendo la **consolidacion**
  posterior: `materializa_orden` (red, baja la roca a WORM) + `ingesta --nube` (cruce a prod).

### 3.2 Dos etapas (y quien ejecuta cada una)

1. **Transporte (read-only contra Drive).** La **sesion CodeEC**, via el connector de Google
   Drive, lista `Buzon_Aportes/<Humano>/granos_aec/*.yaml` y baja los **bytes crudos** a
   `buzon_inbox_aec/<Humano>/`, dejando por cada grano un sidecar `<archivo>.yaml.meta.json`
   con `{drive_file_id, drive_modified, humano, origen}`. Mismo patron que CodeCS §7.1: CERO
   credencial/dependencia nueva en el repo; el connector ya existe y es read-only.
   - **Trampa pagada por CodeCS:** usar `download_file_content` (bytes crudos), **NUNCA**
     `read_file_content` (devuelve markdown-escapado y pierde la indentacion -> YAML roto).
2. **Normalizacion + staging (`pull_buzon_aec`).** Toma el landing -> resuelve identidad ->
   lint de emision -> escribe `granos/<session_id>.yaml` con encabezado de procedencia ->
   reporta tabla. Sin red, sin WORM, sin DB.

Despues, el pipeline normal: `prevuelo` -> `materializa_orden` -> `ingesta [--nube]` (cada
uno con su gate; la consolidacion es orden explicita del Guardian).

## 4. Contrato del comando

```
python pull_buzon_aec.py [--landing-dir buzon_inbox_aec] [--granos-dir granos]
                         [--human <nombre>] [--apply]
```

- **Dry-run por default** (como todo el pipeline). Sin `--apply` solo reporta.
- `--human`: acota a un humano (del sidecar o del path).
- `--landing-dir`: bytes crudos + sidecars (default `buzon_inbox_aec/`).
- Alcance FIJO: solo granos del landing (que el transporte bajo de `granos_aec/`). Nunca
  `sedimentacion/` (CodeCS) ni `borradores/`.
- **Exit 1** si quedo algo sin aterrizar limpio (`formato-invalido` o `conflicto-upstream`) ->
  sirve de gate en scripts.

### 4.1 Salida (tabla)

Por grano: `humano | session_id | accion | lint`

- **accion** in `{nuevo, ya-presente, conflicto-upstream, formato-invalido}`.
  - `nuevo`: no existe en `granos/`, aterriza (con `--apply`).
  - `ya-presente`: ya se bajo antes (ledger) y `granos/<sid>.yaml` existe -> skip, no pisar
    (puede estar a medio pipeline con `content_hash` ya materializado).
  - `conflicto-upstream`: el `drive_modified` del sidecar difiere del ledger -> se reporta, NO
    se auto-pisa (lo decide el Guardian).
  - `formato-invalido`: no parsea / sin root key / sin `meta.session_id` / **falla el lint de
    emision** -> no aterriza, se lista el motivo.
- **lint** in `{ok, FORMA:<detalle>}`.

## 5. Normalizacion (lo especifico de AEC)

### 5.1 La identidad es `meta.session_id`, no el filename de Drive

El filename de Drive es un **locator**; la identidad del grano es `meta.session_id`. El puente
toma el sid de ahi y aterriza como `granos/<sid>.yaml` de modo que **`basename == meta.session_id`
SIEMPRE** (C0 identidad-doble, falla dura en `ingesta.basename_ok:221`). Mi repo numera
`YYYY-MM-DD-NNN` (secuencial manual) y el buzon promete `YYYY-MM-DD-HHMM`: son espacios de id
distintos y coexisten; la colision real es entre dos humanos con el mismo `HHMM` el mismo dia.

### 5.2 Colision de `session_id` -> se resuelve en el ACTO DE LECTURA (regla del Guardian)

Portada del RFC de CodeCS §11.1: el autor se conoce al leer (la carpeta `<Humano>/`), asi que
la colision se desambigua **al aterrizar**, no forzando al humano dentro del id de origen. Orden
determinista: `HHMM` -> `HHMMSS` (segundos 00..59) -> siguiente minuto libre. La reescritura toca
**basename Y `meta.session_id` JUNTOS** (nunca uno sin el otro, o C0 falla), y se fija **UNA sola
vez** en el ledger (`drive_file_id -> session_id`) para que un re-pull **NO renumere**
(idempotencia). `author`/humano sigue saliendo del path/sidecar.

### 5.3 Donde aterriza el autor/humano

El esquema `aec-1` no tiene campo de autor hoy (`meta` lleva `schema_version/session_id/
consolidado_por/project`; `project` es procedencia inerte, `necesidad.origen_nodo` es
semantico). Hasta que el Guardian sancione un hogar de esquema, el puente escribe la
procedencia como **encabezado-comentario** que el loader YAML ignora:

```yaml
# [BUZON pull_buzon_aec] humano=Antonio drive_file_id=... pulled_at=2026-12-11T18:40-06:00
# origen: Buzon_Aportes/Antonio/granos_aec/<nombre original>
ek_chuah_aec:
  meta:
    session_id: "2026-12-10-1430-Indagacion"
    ...
```

Es inocuo para cualquier parser y no entra a ningun id -> no mueve identidades (E1 intacta).
El hogar durable de `humano` (campo `meta` nuevo vs convencion en `origen_nodo`) es **decision
del Guardian** (ver seccion 10).

### 5.4 Validacion: reusar `ingesta.lint`, NO duplicar (dir. 7)

El puente importa `ingesta.lint` (fase emision, `store=None`) + `basename_ok` -- la MISMA
autoridad estructural C0-C9 que corre la ingesta. Un grano recien depositado es una ORDEN con
`content_hash/capture_ts == 'MATERIALIZAR'`; el lint de emision es exactamente el que aplica. Si
el repo no es importable, el puente **degrada a "sin lint"** (lo reporta) -- nunca reimplementa
el lint. Los checks V1/V2/V3 de `aec_verify` (verbatim contra la captura del DOM) **no corren
aqui**: requieren la captura del navegador, que no existe al pull; son del gate pre-emision del
Estratega.

### 5.5 Idempotencia y conflictos

- **Ledger** `buzon_inbox_aec/.pulled_aec.json`: `{clave: {session_id, drive_modified,
  pulled_at, humano, archivo}}`. Clave = `drive:<fileId>` si hay sidecar, si no `path:<rel>`.
- Re-pull del mismo deposito (misma clave, mismo `drive_modified`) -> `ya-presente`.
- `drive_modified` cambiado -> `conflicto-upstream` (no auto-pisa).

## 6. Lo que `pull_buzon_aec` NO hace (frontera)

- **No materializa** rocas ni toca el WORM (eso es `materializa_orden`, paso 2, con red).
- **No ingiere** ni cruza a la nube (eso es `ingesta [--nube]`, con autorizacion del Guardian).
- **No escribe** en Drive (read-only; `canEdit:false`).
- **No toca** `sedimentacion/` (CodeCS) ni `borradores/`.
- **No re-ancla** fuentes ni corrige granos (eso es consumo/devolucion, acto aparte).

## 7. Reconstructibilidad: versionar el raw + el ledger

Siguiendo la resolucion del Guardian (RFC CodeCS §11.3) y **doble-critica en AEC**: las citas
verbatim del DOM que el grano carga (C2/C8) son la **evidencia** y son irrecuperables una vez
que la sesion de navegador del humano se fue. Por eso:

- **Versionar** `buzon_inbox_aec/` (bytes crudos verbatim) + `.pulled_aec.json` (ledger).
- `granos/<sid>.yaml` es **derivado** (normalizado + header + posible renumeracion) y Drive es
  una superficie externa mutable (owner `eleltsx@`). El episteme debe reconstruirse desde git
  solo, independiente de que Drive cambie o borre.

## 8. Verify-before-build (falsar ANTES de codear)

1. **Loader strictness** -- VERIFICADO: `ingesta.lint` solo valida claves conocidas; un
   encabezado-comentario es inocuo. (Si luego se inyecta `meta.humano:` como clave real,
   re-verificar que ningun lint futuro la rechace.)
2. **C0 dura** -- VERIFICADO: `basename != meta.session_id` es fallo (`ingesta.py:221`). De ahi
   la reescritura conjunta de 5.2.
3. **MTV archived-ciego** -- PENDIENTE: CodeCS avisa que su `cs_search` es ciego a archivados
   (falso-ausente). Medir si `aec_search` lo es, antes de consolidar (no afecta al puente
   filesystem-only; si a la ingesta posterior).
4. **`.gitignore`** -- versionar `buzon_inbox_aec/` + ledger; `*.db` sigue ignorado.

## 9. Fases de entrega

- **F0 -- piloto manual: DIFERIDO.** `granos_aec/` esta vacia hoy; no hay grano real contra el
  cual validar el contrato. Se ejecuta cuando caiga el primer deposito (baja via connector ->
  landing -> `pull_buzon_aec --apply` -> `prevuelo`), re-falsando la convencion de nombre real.
- **F1 -- comando + tests: HECHO 2026-12-11.** `pull_buzon_aec.py` (filesystem-only) +
  `tests/test_pull_buzon_aec.py` (11 falsadores: descubrimiento, humano-del-path, dry-run,
  C0, lint de emision reusado, idempotencia, desambiguacion de colision, conflicto-upstream,
  formato-invalido). 11/11 verdes; suite completa 101/101. Sin red, sin WORM, tempdirs,
  reloj inyectado.
- **F2 -- (condicional) transporte directo en el comando**, solo si se pide pull headless/cron
  (agregaria `google-api-python-client` + credencial al blast radius; descartado para v1).

## 10. Gate -- preguntas abiertas para el Guardian

1. **Hogar durable de `author`/humano** (5.3): ¿campo nuevo `meta.humano` (migracion de esquema
   `aec-1 -> aec-1.x`, con su lint), o convencion en `necesidad.origen_nodo`, o se queda como
   encabezado-comentario? Por ahora: comentario.
2. **Convencion de nombre del deposito** (5.1): el README promete `YYYY-MM-DD-HHMM-Indagacion`.
   ¿Se sanciona esa forma para `granos_aec/`, o el humano/IA puede depositar con otra y el
   puente la toma de `meta.session_id` tal cual? (El comando ya hace lo segundo.)
3. **¿Versionar `buzon_inbox_aec/`?** Propuesta seccion 7: si (raw + ledger). Confirmar.
4. **Transporte:** ¿lo hago yo (CodeEC) via el connector cuando haya deposito, o prefieres F2?
