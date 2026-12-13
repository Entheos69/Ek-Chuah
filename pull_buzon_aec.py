#!/usr/bin/env python3
"""
pull_buzon_aec.py -- Puente de bajada del Buzon de Aportes (Drive) a granos/ (Ek-Chuah).

Analogo AEC del pull_buzon de CodeCS (que puebla sedimentacion/). FILESYSTEM-ONLY: opera
un LANDING local que el transporte (sesion CodeEC via el connector de Drive, read-only) ya
poblo con los bytes CRUDOS de cada grano + un sidecar '<archivo>.meta.json'. Este comando
NO habla con Drive, NO toca la red ni el WORM: Drive->landing lo hace el transporte; aqui
solo landing->granos/.

Membrana (por que lo corre CodeEC sin gate de nube): la bajada es puramente de sistema de
archivos -> NO es prod-write, no cae bajo I1 ni el gate no-determinista del harness. El
write gateado sigue siendo la consolidacion (materializa_orden + ingesta --nube), acto
aparte y con autorizacion explicita del Guardian cada vez.

Invariantes que respeta (no los reimplementa, dir. 7 -- una sola fuente de verdad):
  - La autoridad del lint estructural (C0-C9) es ingesta.lint / ingesta.basename_ok. Aqui
    se REUSA el lint de EMISION (store=None): un grano recien depositado es una ORDEN con
    content_hash/capture_ts == 'MATERIALIZAR'. No se re-lintea con copia propia.
  - C0 (identidad-doble): el grano aterriza como granos/<session_id>.yaml con
    basename == meta.session_id SIEMPRE. Si hay que desambiguar una colision, se reescriben
    basename Y meta.session_id JUNTOS, y se fija UNA sola vez en el ledger (idempotencia).
  - El autor/humano sale del PATH/sidecar (no del filename) y se escribe como
    encabezado-comentario (el loader lo ignora); su hogar durable de esquema lo decide el
    Guardian (ver RFC). El filename de Drive es un locator; meta.session_id es la identidad.

Solo stdlib + PyYAML. Sin emojis (encoding Windows).
"""
from __future__ import annotations

import argparse
import datetime as _dt
import json
import os
import sys
from pathlib import Path

try:
    import yaml
except ImportError:
    sys.exit("falta pyyaml: pip install pyyaml --break-system-packages")

# Autoridad estructural compartida: el MISMO lint/C0 que corre la ingesta local. Si el
# modulo no es importable, se degrada a "sin lint" (se reporta), nunca se reimplementa.
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
try:
    from ingesta import ROOT_KEY, lint as _lint, basename_ok as _basename_ok, session_id_de
    _HAS_INGESTA = True
except Exception:  # pragma: no cover - solo si el repo esta roto
    ROOT_KEY = "ek_chuah_aec"
    _HAS_INGESTA = False

LEDGER_NAME = ".pulled_aec.json"
SIDECAR_SUFFIX = ".meta.json"


# --------------------------------------------------------------------------
# Reloj (inyectable: los tests pasan un sello fijo, no dependen del reloj real)
# --------------------------------------------------------------------------
def _now_iso() -> str:
    """ISO-8601 local con offset numerico (dir. 13). Es un dato de encabezado-comentario
    (procedencia), NO un id ni carga de ninguna huella -> no re-mapea identidades."""
    t = _dt.datetime.now().astimezone()
    s = t.strftime("%Y-%m-%dT%H:%M%z")
    return s[:-2] + ":" + s[-2:] if len(s) >= 5 and (s[-5] in "+-") else s


# --------------------------------------------------------------------------
# Descubrimiento del landing + sidecar + ledger
# --------------------------------------------------------------------------
def descubrir(landing_dir: Path) -> list:
    """Granos crudos en el landing. Ignora README, sidecars, ledger y no-YAML."""
    out = []
    if not landing_dir.exists():
        return out
    for p in sorted(landing_dir.rglob("*")):
        if not p.is_file() or p.suffix.lower() not in (".yaml", ".yml"):
            continue
        if p.name.endswith(SIDECAR_SUFFIX) or p.name == LEDGER_NAME:
            continue
        if p.name.lower() == "readme.txt":
            continue
        out.append(p)
    return out


def cargar_sidecar(yaml_path: Path) -> dict:
    """<grano>.yaml.meta.json -> {drive_file_id, drive_modified, humano}. {} si no hay."""
    sc = Path(str(yaml_path) + SIDECAR_SUFFIX)
    if not sc.exists():
        return {}
    try:
        return json.loads(sc.read_text(encoding="utf-8")) or {}
    except (json.JSONDecodeError, OSError):
        return {}


def humano_de(yaml_path: Path, meta: dict, landing_dir: Path) -> str:
    """El autor sale del sidecar o del PATH (carpeta <Humano>/), NUNCA del filename
    (la superficie viva ya probo que el filename pierde al humano)."""
    if meta.get("humano"):
        return str(meta["humano"])
    try:
        rel = yaml_path.relative_to(landing_dir)
        if len(rel.parts) >= 2:
            return rel.parts[0]
    except ValueError:
        pass
    return "<desconocido>"


def clave_ledger(meta: dict, yaml_path: Path, landing_dir: Path) -> str:
    """Clave estable del deposito: drive:<fileId> si hay sidecar; si no, path:<rel>."""
    fid = meta.get("drive_file_id")
    if fid:
        return f"drive:{fid}"
    try:
        rel = yaml_path.relative_to(landing_dir).as_posix()
    except ValueError:
        rel = yaml_path.name
    return f"path:{rel}"


def cargar_ledger(landing_dir: Path) -> dict:
    p = landing_dir / LEDGER_NAME
    if not p.exists():
        return {}
    try:
        return json.loads(p.read_text(encoding="utf-8")) or {}
    except (json.JSONDecodeError, OSError):
        return {}


def guardar_ledger(landing_dir: Path, ledger: dict) -> None:
    p = landing_dir / LEDGER_NAME
    p.write_text(json.dumps(ledger, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
                 encoding="utf-8")


# --------------------------------------------------------------------------
# Desambiguacion de session_id (regla del Guardian, portada del RFC de CodeCS):
# la colision se resuelve en el ACTO DE LECTURA y se fija una sola vez en el ledger.
# HHMM -> HHMMSS (ss=00..59) -> siguiente minuto. basename y meta.session_id JUNTOS.
# --------------------------------------------------------------------------
def _partir_sid(sid: str):
    """'YYYY-MM-DD-HHMM-<resto>' -> (fecha, hh, mm, resto) o None si no matchea la forma."""
    partes = sid.split("-", 4)
    if len(partes) < 5:
        return None
    y, mo, d, hhmm, resto = partes
    if not (len(hhmm) == 4 and hhmm.isdigit()):
        return None
    return (f"{y}-{mo}-{d}", int(hhmm[:2]), int(hhmm[2:]), resto)


def candidatos_sid(sid_base: str):
    """Genera candidatos de session_id para desambiguar, en orden determinista."""
    yield sid_base
    partido = _partir_sid(sid_base)
    if partido is None:
        # No es la forma HHMM: desambigua con sufijo numerico (-2, -3, ...).
        n = 2
        while True:
            yield f"{sid_base}-{n}"
            n += 1
        return
    fecha, hh, mm, resto = partido
    for ss in range(60):
        yield f"{fecha}-{hh:02d}{mm:02d}{ss:02d}-{resto}"
    base_min = _dt.datetime(2000, 1, 1, hh, mm)
    for paso in range(1, 24 * 60):
        t = base_min + _dt.timedelta(minutes=paso)
        yield f"{fecha}-{t.hour:02d}{t.minute:02d}-{resto}"


def resolver_sid(sid_base: str, ocupado) -> str:
    """Primer candidato cuyo granos/<sid>.yaml no exista y no este reservado este run."""
    for cand in candidatos_sid(sid_base):
        if not ocupado(cand):
            return cand
    return sid_base  # inalcanzable en la practica


# --------------------------------------------------------------------------
# Normalizacion + staging de un grano
# --------------------------------------------------------------------------
def _encabezado(humano: str, meta: dict, origen: str, now_iso: str, sid_final: str,
                sid_base: str) -> str:
    fid = meta.get("drive_file_id", "")
    linea2 = f"# origen: {origen}"
    renom = "" if sid_final == sid_base else f" session_id_renombrado_de={sid_base}"
    return (f"# [BUZON pull_buzon_aec] humano={humano} drive_file_id={fid} "
            f"pulled_at={now_iso}{renom}\n{linea2}\n")


def lint_doc(doc) -> list:
    """Lint de EMISION reusando la autoridad unica (ingesta.lint). Lista vacia = limpio."""
    if not _HAS_INGESTA:
        return []  # degradado: se avisa aparte; nunca se reimplementa el lint
    errs = list(_lint(doc, store=None))
    sid = session_id_de(doc)
    if sid:
        errs += _basename_ok(sid, doc)  # C0 contra el nombre que TENDRA (== session_id)
    return errs


def procesar(landing_dir: Path, granos_dir: Path, humano_filtro: str = None,
             apply: bool = False, now_iso: str = None) -> list:
    """Corre el puente. Devuelve filas [{humano, archivo, session_id, accion, lint}].
    Sin apply: dry-run (no escribe nada). Con apply: aterriza en granos/ y fija el ledger."""
    landing_dir = Path(landing_dir)
    granos_dir = Path(granos_dir)
    now_iso = now_iso or _now_iso()
    ledger = cargar_ledger(landing_dir)
    reservados = set()  # session_ids tomados en ESTE run (aun no escritos a disco)

    def ocupado(sid):
        return (granos_dir / f"{sid}.yaml").exists() or sid in reservados

    filas = []
    for yaml_path in descubrir(landing_dir):
        meta = cargar_sidecar(yaml_path)
        humano = humano_de(yaml_path, meta, landing_dir)
        if humano_filtro and humano != humano_filtro:
            continue
        fila = {"humano": humano, "archivo": yaml_path.name,
                "session_id": "", "accion": "", "lint": "ok"}

        # 1. Parse + identidad interna (meta.session_id manda, no el filename de Drive)
        try:
            doc = yaml.safe_load(yaml_path.read_text(encoding="utf-8"))
        except (yaml.YAMLError, OSError) as e:
            fila.update(accion="formato-invalido", lint=f"parse: {str(e)[:50]}")
            filas.append(fila)
            continue
        if not isinstance(doc, dict) or not isinstance(doc.get(ROOT_KEY), dict):
            fila.update(accion="formato-invalido", lint=f"falta root key '{ROOT_KEY}'")
            filas.append(fila)
            continue
        sid_base = (session_id_de(doc) if _HAS_INGESTA
                    else ((doc[ROOT_KEY].get("meta") or {}).get("session_id") or ""))
        if not sid_base:
            fila.update(accion="formato-invalido", lint="meta.session_id vacio (sin identidad)")
            filas.append(fila)
            continue

        # 2. Idempotencia / colision por ledger (clave estable = drive_file_id o path)
        key = clave_ledger(meta, yaml_path, landing_dir)
        entry = ledger.get(key)
        drive_mod = meta.get("drive_modified")
        if entry:
            sid_final = entry.get("session_id", sid_base)
            if drive_mod and entry.get("drive_modified") and drive_mod != entry["drive_modified"]:
                accion = "conflicto-upstream"  # el deposito cambio aguas-arriba; no se auto-pisa
            elif (granos_dir / f"{sid_final}.yaml").exists():
                accion = "ya-presente"
            else:
                accion = "nuevo"  # el ledger lo conocia pero granos/ no lo tiene: re-aterriza con el MISMO sid
        else:
            sid_final = resolver_sid(sid_base, ocupado)
            accion = "nuevo"

        # 3. Normaliza la identidad: basename == meta.session_id (C0), juntos
        doc[ROOT_KEY].setdefault("meta", {})["session_id"] = sid_final
        fila["session_id"] = sid_final

        # 4. Lint de emision (autoridad unica). Falla -> no aterriza.
        errs = lint_doc(doc)
        if errs:
            fila.update(accion="formato-invalido", lint="FORMA: " + " | ".join(errs[:3]))
            filas.append(fila)
            continue
        if not _HAS_INGESTA:
            fila["lint"] = "SIN-LINT (ingesta no importable: corre 'ingesta.py --lint-only')"

        fila["accion"] = accion

        # 5. Aterriza (solo con --apply, y solo si la accion escribe)
        if apply and accion == "nuevo":
            reservados.add(sid_final)
            destino = granos_dir / f"{sid_final}.yaml"
            origen = str(meta.get("origen") or (f"Buzon_Aportes/{humano}/granos_aec/{yaml_path.name}"))
            cuerpo = yaml.safe_dump(doc, allow_unicode=True, sort_keys=False)
            head = _encabezado(humano, meta, origen, now_iso, sid_final, sid_base)
            granos_dir.mkdir(parents=True, exist_ok=True)
            destino.write_text(head + cuerpo, encoding="utf-8")
            ledger[key] = {"session_id": sid_final, "drive_modified": drive_mod,
                           "pulled_at": now_iso, "humano": humano, "archivo": yaml_path.name}
        elif accion == "nuevo":
            reservados.add(sid_final)  # reserva tambien en dry-run para no colisionar en el reporte

        filas.append(fila)

    if apply:
        guardar_ledger(landing_dir, ledger)
    return filas


# --------------------------------------------------------------------------
# CLI
# --------------------------------------------------------------------------
def _imprimir(filas: list, apply: bool) -> None:
    print(f"PULL_BUZON_AEC {'(apply)' if apply else '(dry-run)'}  granos encontrados: {len(filas)}")
    if not filas:
        print("  (landing vacio)")
        return
    w_h = max(6, max(len(f["humano"]) for f in filas))
    w_s = max(10, max(len(f["session_id"] or f['archivo']) for f in filas))
    print(f"  {'humano'.ljust(w_h)}  {'session_id'.ljust(w_s)}  accion              lint")
    for f in filas:
        sid = f["session_id"] or f"({f['archivo']})"
        print(f"  {f['humano'].ljust(w_h)}  {sid.ljust(w_s)}  {f['accion'].ljust(18)}  {f['lint']}")
    tot = {}
    for f in filas:
        tot[f["accion"]] = tot.get(f["accion"], 0) + 1
    print("resumen: " + ", ".join(f"{k}={v}" for k, v in sorted(tot.items())))


def _main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Puente filesystem-only Buzon(Drive landing)->granos/ (AEC).")
    ap.add_argument("--landing-dir", default="buzon_inbox_aec",
                    help="landing local con los bytes crudos + sidecars (default: buzon_inbox_aec)")
    ap.add_argument("--granos-dir", default="granos", help="destino canonico (default: granos)")
    ap.add_argument("--human", default=None, help="acota a un subdirectorio/sidecar humano")
    ap.add_argument("--apply", action="store_true", help="escribe (sin esto: dry-run)")
    args = ap.parse_args(argv)
    filas = procesar(Path(args.landing_dir), Path(args.granos_dir),
                     humano_filtro=args.human, apply=args.apply)
    _imprimir(filas, args.apply)
    # exit 1 si hay algo que no aterrizo limpio (sirve de gate en scripts)
    malos = sum(1 for f in filas if f["accion"] in ("formato-invalido", "conflicto-upstream"))
    return 1 if malos else 0


if __name__ == "__main__":
    sys.exit(_main(sys.argv[1:]))
