"""Testes do portão: python -m unittest discover -s tests"""
import contextlib
import io
import json
import os
import shutil
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(REPO, "scripts"))
import validate_assets as va  # noqa: E402
import check_arm_integration as ca  # noqa: E402

GATES_PENDING = "{visual_consistency: pending, clinical_accuracy: pending, didactic_function: pending, accessibility: pending, responsive_legibility: pending, metadata_completeness: complete, no_duplication: pending}"
GATES_OK = "{visual_consistency: approved, clinical_accuracy: approved, didactic_function: approved, accessibility: approved, responsive_legibility: approved, metadata_completeness: complete, no_duplication: approved}"


def svg(label, shape="<rect width='10' height='10'/>"):
    pad = "<!--" + "x" * 1400 + "-->"
    return f"<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 1600 1200' role='img'><title>{label}</title>{shape}<text>{label}</text>{pad}</svg>"


class Fixture:
    """Mini-repo com 2 ciclos G001 (1–10) e as configs reais do Hexápode."""

    def __init__(self):
        self.root = tempfile.mkdtemp()
        os.makedirs(os.path.join(self.root, "manifests"))
        for f in ("asset-schema.yml", "arms.yml"):
            shutil.copy(os.path.join(REPO, "manifests", f), os.path.join(self.root, "manifests", f))
        with open(os.path.join(self.root, "manifests/assets.yml"), "w") as fh:
            fh.write("production: {total_assets: 10}\ncycle_index:\n- {id: G001, theme: Teste, status: generated}\n")
        for n in range(1, 11):
            self.asset(n)

    def path(self, n):
        return os.path.join(self.root, "assets/canonical/G001", f"HEX-G001-{n:03d}")

    def asset(self, n, status="generated", gates=GATES_PENDING, extra="", art=None, exports=False, raw_yml=None):
        p = self.path(n)
        os.makedirs(p, exist_ok=True)
        yml = raw_yml or (
            f"id: HEX-G001-{n:03d}\ncycle: G001\nlayer: canonical\nconcept: Conceito {n}\nstatus: {status}\n"
            f"prompt: p\nalt: Descrição suficiente da figura {n}\noverlay: {{title: T{n}}}\nreview_gates: {gates}\n" + extra)
        open(os.path.join(p, "asset.yml"), "w").write(yml)
        open(os.path.join(p, "base-art.svg"), "w").write(art or svg(f"C{n}", f"<circle r='{n}'/><rect width='{n * 7}'/><path d='{'M0 0 ' * n}'/><g>{'<g/>' * n}</g>"))
        for f in ("base-art.png", "thumbnail.webp"):
            fp = os.path.join(p, f)
            if exports:
                open(fp, "wb").write(b"x")
            elif os.path.exists(fp):
                os.remove(fp)

    def run(self, *args):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = va.main(["--root", self.root, *args])
        return code, out.getvalue()

    def codes(self):
        rep, _ = va.validate(self.root)
        return rep.counts("error"), rep.counts("warning")

    def close(self):
        shutil.rmtree(self.root)


class ValidatorTests(unittest.TestCase):
    def setUp(self):
        self.fx = Fixture()

    def tearDown(self):
        self.fx.close()

    def test_clean_fixture_passes(self):
        errs, _ = self.fx.codes()
        self.assertEqual(dict(errs), {})
        self.assertEqual(self.fx.run()[0], 0)

    def test_invalid_yaml_is_error(self):
        self.fx.asset(2, raw_yml="id: HEX-G001-002\nconcept: Choque: vasoplegia\nstatus: generated\n")
        self.assertIn("YAML_INVALID", self.fx.codes()[0])

    def test_exact_duplicate_is_error(self):
        self.fx.asset(3, art=svg("igual"))
        self.fx.asset(4, art=svg("igual"))
        self.assertEqual(self.fx.codes()[0]["DUP_EXACT"], 2)

    def test_same_drawing_other_text_is_warning(self):
        self.fx.asset(3, art=svg("Dobutamina"))
        self.fx.asset(4, art=svg("Vasopressina"))
        errs, warns = self.fx.codes()
        self.assertNotIn("DUP_EXACT", errs)
        self.assertEqual(warns["DUP_SHAPE"], 2)

    def test_same_concept_same_layer_is_error(self):
        p = os.path.join(self.fx.path(6), "asset.yml")
        txt = open(p).read().replace("Conceito 6", "Conceito 5")
        open(p, "w").write(txt)
        self.assertEqual(self.fx.codes()[0]["DUP_CONCEPT"], 2)

    def test_approved_without_gates_is_error(self):
        self.fx.asset(1, status="approved", exports=True)
        self.assertIn("STATUS_GATE", self.fx.codes()[0])

    def test_approved_without_exports_is_error(self):
        self.fx.asset(1, status="approved", gates=GATES_OK)
        self.assertIn("STATUS_EXPORTS", self.fx.codes()[0])

    def test_integrated_needs_link(self):
        self.fx.asset(1, status="integrated", gates=GATES_OK, exports=True)
        self.assertIn("STATUS_INTEGRATION", self.fx.codes()[0])

    def test_integrated_with_valid_link_passes(self):
        self.fx.asset(1, status="integrated", gates=GATES_OK, exports=True,
                      extra="integrations:\n  - {arm: ventila, module: ventila17.html, fig: 3}\n")
        errs, _ = self.fx.codes()
        self.assertEqual(dict(errs), {})

    def test_link_on_unreviewed_asset_is_error(self):
        self.fx.asset(1, extra="integrations:\n  - {arm: ventila, module: ventila17.html, fig: 3}\n")
        self.assertIn("INTEGRATION_PREMATURE", self.fx.codes()[0])

    def test_bad_links(self):
        self.fx.asset(1, status="integrated", gates=GATES_OK, exports=True, extra=(
            "integrations:\n  - {arm: octo, module: x.html, fig: 1}\n"
            "  - {arm: ventila, module: ventila99.html, fig: 1}\n"
            "  - {arm: filtra, module: filtra25.html, fig: 1}\n"
            "  - {arm: dialisa, module: filtra25.html, fig: 0}\n"))
        errs, _ = self.fx.codes()
        self.assertEqual(errs["INTEGRATION_ARM"], 1)
        self.assertEqual(errs["INTEGRATION_MODULE"], 2)  # ventila99 e filtra25 (é Dialisa)
        self.assertEqual(errs["INTEGRATION_FIG"], 1)

    def test_ratchet_blocks_new_debt(self):
        self.assertEqual(self.fx.run("--update-baseline")[0], 0)
        self.fx.asset(7, art="<svg xmlns='http://www.w3.org/2000/svg'><rect/></svg>")
        code, out = self.fx.run()
        self.assertEqual(code, 1)
        self.assertIn("SVG_STUB", out)
        code, out = self.fx.run("--update-baseline")
        self.assertEqual(code, 1, "catraca não pode subir sem --force")

    def test_remote_reference_is_error(self):
        self.fx.asset(8, art=svg("r", "<image href='https://example.org/a.png'/>"))
        self.assertIn("SVG_REMOTE", self.fx.codes()[0])

    def test_manifest_cycle_status_cannot_exceed_assets(self):
        open(os.path.join(self.fx.root, "manifests/assets.yml"), "w").write(
            "production: {total_assets: 10}\ncycle_index:\n- {id: G001, theme: Teste, status: approved}\n")
        self.assertIn("MANIFEST_STATUS", self.fx.codes()[0])

    def test_deterministic(self):
        a, b = self.fx.run(), self.fx.run()
        self.assertEqual(a, b)


class ArmIntegrationTests(unittest.TestCase):
    def setUp(self):
        self.fx = Fixture()
        self.arm = tempfile.mkdtemp()
        self.fx.asset(1, status="integrated", gates=GATES_OK, exports=True,
                      extra="integrations:\n  - {arm: ventila, module: ventila17.html, fig: 3}\n")

    def tearDown(self):
        self.fx.close()
        shutil.rmtree(self.arm)

    def run_check(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = ca.main(["--root", self.fx.root, "--arm-repo", self.arm, "--arms", "respira,ventila"])
        return code, out.getvalue()

    def write(self, html):
        open(os.path.join(self.arm, "ventila17.html"), "w").write(html)

    def test_both_sides_agree(self):
        self.write('<figure class="fviva" data-hex="HEX-G001-001"><img alt="a"><figcaption>Fig. 3 — x</figcaption></figure>')
        self.assertEqual(self.run_check()[0], 0)

    def test_wrong_fig_number(self):
        self.write('<figure data-hex="HEX-G001-001"><figcaption>Fig. 4</figcaption></figure>')
        self.assertIn("ARM_FIG_MISMATCH", self.run_check()[1])

    def test_declared_but_not_shown(self):
        self.write("<p>sem figura</p>")
        self.assertIn("HEX_NOT_USED", self.run_check()[1])

    def test_used_but_not_declared_and_unknown(self):
        self.write('<figure data-hex="HEX-G001-001"><figcaption>Fig. 3</figcaption></figure>'
                   '<figure data-hex="HEX-G001-002"><figcaption>Fig. 4</figcaption></figure>'
                   '<figure data-hex="HEX-G009-999"><figcaption>Fig. 5</figcaption></figure>')
        out = self.run_check()[1]
        self.assertIn("ARM_UNDECLARED", out)
        self.assertIn("ARM_UNKNOWN_ID", out)

    def test_module_missing(self):
        self.assertIn("HEX_MODULE_MISSING", self.run_check()[1])


if __name__ == "__main__":
    unittest.main()
