# HANDOFF -- Estratega: re-emitir granos 2026-12-01-001 y 2026-12-01-002

- De: CodeEC (substrato local AEC, `Ek-Chuah/`)
- Para: el Estratega (via el Guardian -- Flujo Tripartito)
- Fecha: 2026-12-11T14:44-06:00
- Motivo: bloqueantes load-bearing por degradacion (muro anti-bot / rate-limit). No re-anclo
  unilateralmente por politica de ancla (Guardian 2026-11-18): la sustitucion de un catalogo
  comercial o un plano OEM es trazo epistemico del Estratega, no del actor local.

## Que paso

Ambos granos (misma `necesidad`: especificaciones OEM, conectores/redes, fallas, precios y
viabilidad comercial de los modulos PACCAR P21-1012/P21-1019, Kenworth ICU/CECU NAMUX y
Freightliner/Detroit Diesel CPC4) traen refs load-bearing que el substrato NO baja. El
pre-flight y `devolucion.py` las clasificaron **todas como `degradacion`** (DNS resuelve, host
vivo) con `sospecha_fabricacion=false`: no son alucinaciones, son hosts que rechazan al fetcher.
El bloque `reevaluacion:` ya quedo escrito in-place en cada grano (read-only vs WORM; materializa
e ingesta lo ignoran).

Los 6 granos del lote 2026-12-08 SI se consumieron (local + cruce a nube); estos 2 quedaron
fuera por los bloqueantes.

## Bloqueantes a resolver

### 2026-12-01-001-Indagacion.yaml

| ref | URL | HTTP | sostiene (resumen) |
|-----|-----|------|--------------------|
| r1 | https://www.thetruckersreport.com/truckingindustryforum/attachments/p21-1012-pdf.350946/ | 403 | Specs OEM del modulo PACCAR P21-1012 (rango 9-16 VDC, conectores 21/12 vias, 33 pines, destello 85 cpm, proteccion de corto) y detalles del plano P21-1012-01 (escalera resistiva, respaldos de alimentacion, errata de masa comun). |
| r4 | https://partsfinderq.com/products/q21-1029-1-130-genuine-paccar-cab-control-module | 429 | Trazabilidad comercial del numero de parte PACCAR Q21-1029-1-130 (familia ICU). |

### 2026-12-01-002-Indagacion.yaml

| ref | URL | HTTP | sostiene (resumen) |
|-----|-----|------|--------------------|
| r1 | https://www.thetruckersreport.com/truckingindustryforum/attachments/p21-1012-pdf.350946/ | 403 | (igual que 001 r1) |
| r4 | https://partsfinderq.com/products/q21-1029-1-130-genuine-paccar-cab-control-module | 429 | (igual que 001 r4) |
| r6 | https://forcetruckparts.com/products/ra0034461002-genuine-detroit-diesel-%C2%AE-cpc-module-cpc4-nafta | 429 | Numero de parte OEM Detroit Diesel RA0034461002 (CPC4 Nafta) cruzado con catalogo comercial. |

## Que se pide

Por cada ref bloqueante (todas `degradacion`), re-evaluar el camino epistemico SIN re-investigar
de cero (el contexto vive en el grano) y, segun el caso:

- **Specs OEM (r1, el plano P21-1012-01)**: sustituir la URL por una **roca viva equivalente y
  descargable** que diga lo mismo (datasheet/manual OEM o mirror verificado que el substrato baje
  con `urllib`). El HTML de foro anti-bot es lectura, no ancla.
- **Catalogos comerciales (r4, r6)**: un precio/listado es una lectura fechada -> anclar a un
  distribuidor que el substrato **baje** (ficha que descargue), o retirar la afirmacion de
  trazabilidad comercial si no hay roca descargable equivalente. No consagrar por captura manual
  una pagina de precio volatil.

Al re-emitir, poner `content_hash`/`capture_ts = MATERIALIZAR` en las refs sustituidas.

## Observacion adicional (para el Estratega / Guardian)

**001 y 002 son casi gemelos**: identica `necesidad` y mismas refs r1-r8. 002 bloquea en r1/r4/r6;
001 en r1/r4. Conviene decidir si son dos granos legitimos (dos session_id distintos del mismo
tema) o una colision/duplicado a reconciliar antes de re-emitir -- para no consolidar dos veces el
mismo trazo.

## Ruta alternativa (si el Guardian la autoriza)

Si el dato canonico (p. ej. el plano P21-1012-01) solo vive tras el muro y se quiere conservar en
el AEC, existe la **via de captura local** (`origen_local`): el actor local (CodeEC via
Claude-in-Chrome, o el Guardian a mano) guarda el byte canonico en `granos/capturas/` y materializa
desde el archivo, conservando la URL como localizador y sellando la procedencia (`captura: manual`)
en el log (gate C9). Es la excepcion marcada, no el default. Requiere tu visto bueno.
