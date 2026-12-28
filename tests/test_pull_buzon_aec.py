"""
test_pull_buzon_aec.py -- Falsadores del puente Buzon(Drive landing) -> granos/ (AEC).

Prueba que pull_buzon_aec:
  - descubre granos en el landing e ignora README, sidecars y el ledger;
  - toma el humano del sidecar o del PATH, NUNCA del filename;
  - dry-run no escribe nada; --apply aterriza en granos/ y fija el ledger;
  - el grano aterrizado cumple C0 (basename == meta.session_id) y pasa el lint de EMISION;
  - es idempotente: re-pull del mismo deposito NO renumera (ledger) -> ya-presente;
  - una colision de session_id entre humanos se desambigua (HHMM->HHMMSS), fija en ledger,
    reescribiendo basename Y meta.session_id JUNTOS (ambos C0-validos);
  - un cambio aguas-arriba (drive_modified) se reporta como conflicto-upstream, no auto-pisa;
  - un grano que no parsea / sin root key / que falla el lint de emision NO aterriza.

FILESYSTEM-ONLY: no toca red ni WORM. Tempdirs. Reloj inyectado (sello fijo).
Correr: python tests/test_pull_buzon_aec.py -v
"""
from __future__ import annotations
import json
import os
import sys
import shutil
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import yaml                                                      # noqa: E402
import pull_buzon_aec as pb                                      # noqa: E402
from ingesta import lint as _lint, basename_ok, session_id_de   # noqa: E402

STAMP = "2026-12-11T18:40-06:00"


def grano_valido(sid: str) -> dict:
    """Un grano-ORDEN minimo que pasa el lint de EMISION (store=None):
    tripleta + inferidor + necesidad con gatillo + referencia MATERIALIZAR + afirmacion anclada."""
    return {
        "ek_chuah_aec": {
            "meta": {"schema_version": "aec-1", "session_id": sid},
            "necesidad": {"pregunta": "pregunta de prueba", "gatillo": "explicito:test"},
            "inscripciones": [{
                "local_id": "i1",
                "premisa": "premisa de prueba",
                "busqueda": ["query de prueba"],
                "resultados_crudos": [{"fuente": "https://example.org", "texto": "dato breve"}],
                "inferidor": {"model": "gemini-test", "ts": "2026-12-11T18:00-06:00"},
            }],
            "consultas": [{
                "formulacion": "query de prueba",
                "referencias": [{
                    "local_id": "r1",
                    "url": "https://example.org",
                    "content_hash": "MATERIALIZAR",
                    "capture_ts": "MATERIALIZAR",
                }],
            }],
            "afirmaciones": [{
                "txt": "afirmacion de prueba",
                "survived_from": "r1",
                "inferida_por": "i1",
            }],
        }
    }


def escribir_grano(landing: Path, nombre: str, doc: dict, sidecar: dict = None):
    """Deja un grano crudo (+ sidecar opcional) en el landing, como haria el transporte."""
    p = landing / nombre
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(yaml.safe_dump(doc, allow_unicode=True, sort_keys=False), encoding="utf-8")
    if sidecar is not None:
        Path(str(p) + pb.SIDECAR_SUFFIX).write_text(
            json.dumps(sidecar, ensure_ascii=False), encoding="utf-8")
    return p


class PullBuzonAecTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.landing = self.tmp / "buzon_inbox_aec"
        self.granos = self.tmp / "granos"
        self.landing.mkdir(parents=True)
        self.granos.mkdir(parents=True)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _procesar(self, apply=False, humano=None):
        return pb.procesar(self.landing, self.granos, humano_filtro=humano,
                           apply=apply, now_iso=STAMP)

    # -- descubrimiento --------------------------------------------------
    def test_descubre_ignora_readme_sidecar_ledger(self):
        escribir_grano(self.landing, "Antonio/2026-12-10-1430-Indagacion.yaml",
                       grano_valido("2026-12-10-1430-Indagacion"),
                       sidecar={"drive_file_id": "FID1", "humano": "Antonio"})
        (self.landing / "Antonio" / "README.txt").write_text("no soy un grano", encoding="utf-8")
        (self.landing / pb.LEDGER_NAME).write_text("{}", encoding="utf-8")
        hallados = pb.descubrir(self.landing)
        self.assertEqual([p.name for p in hallados], ["2026-12-10-1430-Indagacion.yaml"])

    # -- humano del sidecar vs del path ----------------------------------
    def test_humano_sidecar_y_path(self):
        p = escribir_grano(self.landing, "Veronica/g.yaml", grano_valido("x"),
                           sidecar={"humano": "Veronica-SC"})
        self.assertEqual(pb.humano_de(p, pb.cargar_sidecar(p), self.landing), "Veronica-SC")
        p2 = escribir_grano(self.landing, "Mariana/g.yaml", grano_valido("x"))  # sin sidecar
        self.assertEqual(pb.humano_de(p2, {}, self.landing), "Mariana")

    # -- dry-run no escribe ----------------------------------------------
    def test_dry_run_no_escribe(self):
        escribir_grano(self.landing, "Antonio/2026-12-10-1430-Indagacion.yaml",
                       grano_valido("2026-12-10-1430-Indagacion"),
                       sidecar={"drive_file_id": "FID1", "humano": "Antonio"})
        filas = self._procesar(apply=False)
        self.assertEqual(filas[0]["accion"], "nuevo")
        self.assertEqual(list(self.granos.glob("*.yaml")), [])
        self.assertFalse((self.landing / pb.LEDGER_NAME).exists())

    # -- apply aterriza, C0 valido, header, ledger, pasa lint de emision --
    def test_apply_aterriza_c0_y_lint(self):
        escribir_grano(self.landing, "Antonio/2026-12-10-1430-Indagacion.yaml",
                       grano_valido("2026-12-10-1430-Indagacion"),
                       sidecar={"drive_file_id": "FID1", "drive_modified": "2026-12-10T10:00:00Z",
                                "humano": "Antonio"})
        filas = self._procesar(apply=True)
        self.assertEqual(filas[0]["accion"], "nuevo")
        self.assertEqual(filas[0]["lint"], "ok")
        dest = self.granos / "2026-12-10-1430-Indagacion.yaml"
        self.assertTrue(dest.exists())
        texto = dest.read_text(encoding="utf-8")
        self.assertIn("# [BUZON pull_buzon_aec] humano=Antonio", texto)
        # C0: basename == meta.session_id, y pasa el lint de emision (autoridad unica)
        doc = yaml.safe_load(texto)
        self.assertEqual(session_id_de(doc), "2026-12-10-1430-Indagacion")
        self.assertEqual(basename_ok("2026-12-10-1430-Indagacion", doc), [])
        self.assertEqual(_lint(doc, store=None), [])
        # ledger fijado con el sid
        ledger = json.loads((self.landing / pb.LEDGER_NAME).read_text(encoding="utf-8"))
        self.assertEqual(ledger["drive:FID1"]["session_id"], "2026-12-10-1430-Indagacion")

    # -- idempotencia: re-pull no renumera -------------------------------
    def test_idempotente_no_renumera(self):
        escribir_grano(self.landing, "Antonio/2026-12-10-1430-Indagacion.yaml",
                       grano_valido("2026-12-10-1430-Indagacion"),
                       sidecar={"drive_file_id": "FID1", "drive_modified": "M1", "humano": "Antonio"})
        self._procesar(apply=True)
        filas2 = self._procesar(apply=True)
        self.assertEqual(filas2[0]["accion"], "ya-presente")
        self.assertEqual(len(list(self.granos.glob("*.yaml"))), 1)

    # -- colision entre humanos: desambigua y fija, ambos C0-validos ------
    def test_colision_desambigua(self):
        sid = "2026-12-10-1430-Indagacion"
        escribir_grano(self.landing, "Antonio/g.yaml", grano_valido(sid),
                       sidecar={"drive_file_id": "FID_A", "humano": "Antonio"})
        escribir_grano(self.landing, "Veronica/g.yaml", grano_valido(sid),
                       sidecar={"drive_file_id": "FID_V", "humano": "Veronica"})
        filas = self._procesar(apply=True)
        sids = sorted(f["session_id"] for f in filas)
        self.assertEqual(sids, ["2026-12-10-1430-Indagacion", "2026-12-10-143000-Indagacion"])
        # ambos aterrizados y C0-validos (basename == session_id interno)
        for sidf in sids:
            dest = self.granos / f"{sidf}.yaml"
            self.assertTrue(dest.exists())
            doc = yaml.safe_load(dest.read_text(encoding="utf-8"))
            self.assertEqual(session_id_de(doc), sidf)
            self.assertEqual(basename_ok(sidf, doc), [])

    # -- conflicto-upstream: drive_modified cambio -> no auto-pisa --------
    def test_conflicto_upstream(self):
        sid = "2026-12-10-1430-Indagacion"
        escribir_grano(self.landing, "Antonio/g.yaml", grano_valido(sid),
                       sidecar={"drive_file_id": "FID1", "drive_modified": "M1", "humano": "Antonio"})
        self._procesar(apply=True)
        # el transporte re-bajo una version nueva (otro drive_modified)
        escribir_grano(self.landing, "Antonio/g.yaml", grano_valido(sid),
                       sidecar={"drive_file_id": "FID1", "drive_modified": "M2", "humano": "Antonio"})
        filas = self._procesar(apply=True)
        self.assertEqual(filas[0]["accion"], "conflicto-upstream")

    # -- formato-invalido: no aterriza -----------------------------------
    def test_sin_root_key_no_aterriza(self):
        escribir_grano(self.landing, "Antonio/g.yaml", {"otra_cosa": 1},
                       sidecar={"drive_file_id": "FID1", "humano": "Antonio"})
        filas = self._procesar(apply=True)
        self.assertEqual(filas[0]["accion"], "formato-invalido")
        self.assertEqual(list(self.granos.glob("*.yaml")), [])

    def test_lint_emision_rechaza_hash_real(self):
        # content_hash != MATERIALIZAR en emision cruza la membrana D2 -> C3 -> no aterriza.
        doc = grano_valido("2026-12-10-1430-Indagacion")
        doc["ek_chuah_aec"]["consultas"][0]["referencias"][0]["content_hash"] = "deadbeef"
        escribir_grano(self.landing, "Antonio/g.yaml", doc,
                       sidecar={"drive_file_id": "FID1", "humano": "Antonio"})
        filas = self._procesar(apply=True)
        self.assertEqual(filas[0]["accion"], "formato-invalido")
        self.assertIn("C3", filas[0]["lint"])
        self.assertEqual(list(self.granos.glob("*.yaml")), [])

    def test_session_id_vacio_no_aterriza(self):
        doc = grano_valido("x")
        doc["ek_chuah_aec"]["meta"]["session_id"] = ""
        escribir_grano(self.landing, "Antonio/g.yaml", doc,
                       sidecar={"drive_file_id": "FID1", "humano": "Antonio"})
        filas = self._procesar(apply=True)
        self.assertEqual(filas[0]["accion"], "formato-invalido")

    # -- filtro por humano -----------------------------------------------
    def test_filtro_humano(self):
        escribir_grano(self.landing, "Antonio/a.yaml", grano_valido("2026-12-10-1430-Indagacion"),
                       sidecar={"drive_file_id": "FA", "humano": "Antonio"})
        escribir_grano(self.landing, "Veronica/v.yaml", grano_valido("2026-12-10-1500-Indagacion"),
                       sidecar={"drive_file_id": "FV", "humano": "Veronica"})
        filas = self._procesar(apply=False, humano="Veronica")
        self.assertEqual(len(filas), 1)
        self.assertEqual(filas[0]["humano"], "Veronica")


if __name__ == "__main__":
    unittest.main(verbosity=2)
