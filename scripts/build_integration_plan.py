#!/usr/bin/env python3
"""Gera manifests/integration-plan.yml: para cada ativo, os vínculos que AINDA
FALTAM com os braços, com sugestão de módulo quando uma regra de
manifests/module-topics.yml casa.

Nada aqui é vínculo. O plano é a fila de trabalho editorial: cada entrada
`pending` pede a um humano que confirme o módulo, escolha o Fig. N, revise a
figura até `integrated` e só então grave `integrations` no asset.yml.

Uso:
  python scripts/build_integration_plan.py --write
  python scripts/build_integration_plan.py --check   # sai 1 se o arquivo está desatualizado
"""
from __future__ import annotations

import argparse
import os
import re
import sys
import unicodedata

import yaml

HEADER = """# GERADO por scripts/build_integration_plan.py — não editar à mão.
# Fila de vínculos pendentes Hexápode → braços. Ver docs/VALIDACAO.md.
#
#   arm_hints   braço citado no metadado antigo (consumers); pista, não vínculo
#   suggested   módulo sugerido por regra de manifests/module-topics.yml; precisa de
#               confirmação humana (a regra casa palavra, não intenção didática)
#   status      pending  → nada confirmado (módulo e Fig. N a decidir)
#               linked   → o asset.yml já declara `integrations` (copiado, não sugerido)
"""


def fold(s: str) -> str:
    s = unicodedata.normalize("NFKD", s)
    return "".join(c for c in s if not unicodedata.combining(c)).lower()


def build(root: str) -> dict:
    with open(os.path.join(root, "manifests/module-topics.yml"), encoding="utf-8") as fh:
        topics = yaml.safe_load(fh)
    rules, skip = topics["rules"], set(topics.get("skip_cycles") or [])
    compiled = [(re.compile(r["match"]), r["arm"], r["module"]) for r in rules]
    entries, n_sug, n_none = [], 0, 0
    for dp, dirs, files in sorted(os.walk(os.path.join(root, "assets"))):
        dirs.sort()
        if "asset.yml" not in files:
            continue
        with open(os.path.join(dp, "asset.yml"), encoding="utf-8") as fh:
            d = yaml.safe_load(fh)
        ov = d.get("overlay") or {}
        text = fold(" ".join(str(x) for x in (d.get("concept"), ov.get("subtitle")) if x))
        sug = []
        for rx, arm, mod in compiled:
            if d.get("cycle") in skip:
                break
            if rx.search(text) and {"arm": arm, "module": mod} not in sug:
                sug.append({"arm": arm, "module": mod})
        e = {"id": d["id"], "concept": d["concept"]}
        if d.get("arm_hints"):
            e["arm_hints"] = d["arm_hints"]
        if d.get("integrations"):
            e["status"] = "linked"
            e["linked"] = d["integrations"]
        else:
            e["status"] = "pending"
            if sug:
                e["suggested"] = sug
                n_sug += 1
            else:
                n_none += 1
        entries.append(e)
    return {"schema_version": 1,
            "summary": {"assets": len(entries),
                        "linked": sum(1 for e in entries if e["status"] == "linked"),
                        "pending_with_suggestion": n_sug,
                        "pending_without_suggestion": n_none},
            "assets": entries}


def render(plan: dict) -> str:
    return HEADER + yaml.safe_dump(plan, allow_unicode=True, sort_keys=False, width=10**6, default_flow_style=None)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--root", default=os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--check", action="store_true")
    g.add_argument("--write", action="store_true")
    a = ap.parse_args(argv)
    out = os.path.join(a.root, "manifests/integration-plan.yml")
    plan = build(a.root)
    text = render(plan)
    cur = None
    if os.path.exists(out):
        with open(out, encoding="utf-8") as fh:
            cur = fh.read()
    print("plano:", plan["summary"])
    if a.write:
        with open(out, "w", encoding="utf-8") as fh:
            fh.write(text)
        return 0
    if cur != text:
        print("integration-plan.yml desatualizado: rode scripts/build_integration_plan.py --write")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
