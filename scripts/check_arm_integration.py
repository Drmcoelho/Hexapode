#!/usr/bin/env python3
"""Confere o vínculo Hexápode ↔ braço nos dois sentidos.

Roda contra um checkout de um repositório de braço (Respira, Choca, Filtra, CAD).

Convenção no braço (HTML ou SVG):
    <figure class="fviva" data-hex="HEX-X048-473"> ... <figcaption>Fig. 3 — ...</figcaption></figure>

Regras (todas erro):
  ARM_UNKNOWN_ID      o braço cita um HEX-ID que não existe no Hexápode
  ARM_UNDECLARED      o braço usa a figura, mas o asset.yml não declara {arm, module, fig}
  ARM_FIG_MISMATCH    o elemento com data-hex não traz o "Fig. N" declarado
  HEX_MODULE_MISSING  o asset.yml declara um módulo que não existe no repo do braço
  HEX_NOT_USED        o asset.yml declara o vínculo, mas o módulo não exibe a figura

Uso:
  python scripts/check_arm_integration.py --arm-repo ../Respira --arms respira,ventila
"""
from __future__ import annotations

import argparse
import os
import re
import sys

import yaml

DATA_HEX = re.compile(r"""<(\w+)\b[^>]*\bdata-hex\s*=\s*["'](HEX-[GAX]\d{3}-\d{3})["'][^>]*>""", re.I)
FIG_RE = re.compile(r"Fig\.\s*(\d+)")


def hex_assets(root):
    out = {}
    for dp, _, files in os.walk(os.path.join(root, "assets")):
        if "asset.yml" in files:
            aid = os.path.basename(dp)
            try:
                with open(os.path.join(dp, "asset.yml"), encoding="utf-8") as fh:
                    data = yaml.safe_load(fh) or {}
            except yaml.YAMLError:
                data = {}
            out[aid] = data.get("integrations") or []
    return out


def element_text(html, start, tag):
    """Texto do elemento aberto em `start` até o fechamento correspondente (aproximação sem aninhamento do mesmo tag)."""
    end = html.find(f"</{tag}", start)
    return html[start: end if end != -1 else start + 4000]


def scan_arm(arm_repo, rel_paths):
    uses = []  # (module, hex_id, figs_in_element)
    for rel in rel_paths:
        p = os.path.join(arm_repo, rel)
        if not os.path.isfile(p):
            continue
        with open(p, encoding="utf-8", errors="replace") as fh:
            html = fh.read()
        for m in DATA_HEX.finditer(html):
            body = element_text(html, m.start(), m.group(1))
            uses.append((rel, m.group(2), {int(x) for x in FIG_RE.findall(body)}))
    return uses


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--root", default=os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    ap.add_argument("--arm-repo", required=True, help="caminho do checkout do braço")
    ap.add_argument("--arms", required=True, help="ids de manifests/arms.yml servidos por este repo, separados por vírgula")
    a = ap.parse_args(argv)

    with open(os.path.join(a.root, "manifests/arms.yml"), encoding="utf-8") as fh:
        registry = yaml.safe_load(fh)["arms"]
    arm_ids = [x.strip() for x in a.arms.split(",") if x.strip()]
    for x in arm_ids:
        if x not in registry:
            print(f"braço desconhecido: {x}")
            return 2

    # módulos do braço = arquivos do repo que casam com o padrão de algum dos arms
    modules = {}
    for dp, dirs, files in os.walk(a.arm_repo):
        dirs[:] = sorted(d for d in dirs if d not in (".git", "node_modules"))
        for f in sorted(files):
            rel = os.path.relpath(os.path.join(dp, f), a.arm_repo).replace(os.sep, "/")
            for arm in arm_ids:
                if re.search(registry[arm]["module_pattern"], rel):
                    modules.setdefault(rel, arm)

    assets = hex_assets(a.root)
    declared = {}  # (arm, module, hex) -> fig
    for aid, links in assets.items():
        for it in links:
            if isinstance(it, dict) and it.get("arm") in arm_ids:
                declared[(it["arm"], it.get("module"), aid)] = it.get("fig")

    errors = []
    uses = scan_arm(a.arm_repo, sorted(modules))
    used_keys = set()
    for rel, hid, figs in uses:
        arm = modules[rel]
        if hid not in assets:
            errors.append(("ARM_UNKNOWN_ID", f"{rel}: {hid} não existe no Hexápode"))
            continue
        # o módulo pode casar com mais de um arm do mesmo repo; aceite qualquer um que declare
        match = [k for k in declared if k[1] == rel and k[2] == hid]
        if not match:
            errors.append(("ARM_UNDECLARED", f"{rel}: usa {hid}, mas o asset.yml não declara {{arm: {arm}, module: {rel}}}"))
            continue
        for k in match:
            used_keys.add(k)
            if declared[k] not in figs:
                errors.append(("ARM_FIG_MISMATCH", f"{rel}: {hid} declarado como Fig. {declared[k]}, elemento traz {sorted(figs) or 'nenhum Fig. N'}"))
    for (arm, rel, hid), fig in sorted(declared.items(), key=str):
        if rel not in modules:
            errors.append(("HEX_MODULE_MISSING", f"{hid}: módulo {arm}/{rel} não existe no repo"))
        elif (arm, rel, hid) not in used_keys:
            errors.append(("HEX_NOT_USED", f"{hid}: declarado em {arm}/{rel} Fig. {fig}, mas o módulo não exibe data-hex=\"{hid}\""))

    plan_path = os.path.join(a.root, "manifests/integration-plan.yml")
    if os.path.exists(plan_path):
        with open(plan_path, encoding="utf-8") as fh:
            plan = yaml.safe_load(fh) or {}
        for e in plan.get("assets") or []:
            for s in e.get("suggested") or []:
                if s.get("arm") in arm_ids and s.get("module") not in modules:
                    errors.append(("PLAN_MODULE_MISSING", f"{e.get('id')}: sugestão {s['arm']}/{s['module']} não existe no repo"))

    print(f"Hexápode ↔ {','.join(arm_ids)}: {len(modules)} módulos, {len(uses)} usos no braço, {len(declared)} vínculos declarados")
    for code, msg in errors:
        print(f"ERRO    {code:20} {msg}")
    print("FALHOU" if errors else "OK")
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
