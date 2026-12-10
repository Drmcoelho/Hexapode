#!/usr/bin/env python3
"""Normaliza os asset.yml para o esquema canônico (manifests/asset-schema.yml).

Migração idempotente e auditável. NÃO altera status, conceito, prompt, alt,
rótulos nem SVG. Só reorganiza metadado:

  alt_text                          → alt
  canonical_prompt/prompt_canonical → prompt
  canonical_origin/canonical_source/source_canonical/source_asset/
  advanced_origin/advanced_source/links/source_links → origin (lista, IDs com zero à esquerda)
  review (lista ou mapa)/review_gates em lista → review_gates (mapa com os 7 portões;
      portão ausente entra como pending; valor 'present' vira 'ready')
  cycle/layer ausentes              → derivados da pasta; layer sempre no nome da pasta
  consumers                         → audiences (vocabulário de manifests/audiences.yml)
                                      + arm_hints (nomes de braço que estavam ali)
  overlay em string/lista           → mapa; chaves-fantasma geradas por vírgula sem aspas
      (ex.: {subtitle: Direção, velocidade e aliasing}) são recosturadas no valor anterior
  source/source_file/base_art/files → removidos SÓ se apontam para base-art.svg e
      pendências já cobertas por exports_pending (verificado; senão aborta)
  theme/title                       → removidos SÓ se idênticos ao tema do ciclo / overlay.title
      ou concept (senão viram overlay.title ou abortam)

Qualquer chave desconhecida ou redundância que não confira aborta a migração.

Uso:
  python scripts/normalize_assets.py --check   # sai 1 se algum arquivo mudaria
  python scripts/normalize_assets.py --write
"""
from __future__ import annotations

import argparse
import os
import re
import sys

import yaml

GATES = ["visual_consistency", "clinical_accuracy", "didactic_function", "accessibility",
         "responsive_legibility", "metadata_completeness", "no_duplication"]
ORIGIN_KEYS = ["origin", "canonical_origin", "canonical_source", "source_canonical", "source_asset",
               "advanced_origin", "advanced_source", "links", "source_links"]
ORDER = ["id", "concept", "cycle", "layer", "status", "origin", "theme", "prompt", "alt", "overlay",
         "audiences", "arm_hints", "exports_pending", "review_gates", "integrations"]
KNOWN = set(ORDER) | set(ORIGIN_KEYS) | {"alt_text", "canonical_prompt", "prompt_canonical", "review",
                                         "consumers", "source", "source_file", "base_art", "files", "title"}
EXPORTS = ["base-art.png", "thumbnail.webp"]


class Abort(Exception):
    pass


def pad_id(s):
    return re.sub(r"\b(HEX-[GAX]\d{3}-)(\d{1,3})\b", lambda m: m.group(1) + m.group(2).zfill(3), s)


def heal_flow_split(d: dict) -> dict:
    """{a: 'x', 'y': None} → {a: 'x, y'}: desfaz o corte que a vírgula sem aspas fez no mapa em fluxo."""
    out, last = {}, None
    for k, v in d.items():
        if v is None and last is not None and isinstance(out[last], str):
            out[last] = f"{out[last]}, {k}"
            continue
        out[k] = v
        last = k
    return out


def first(d, *keys):
    vals = [d[k] for k in keys if d.get(k) not in (None, "")]
    if len(set(map(str, vals))) > 1:
        raise Abort(f"valores divergentes em {keys}: {vals}")
    return vals[0] if vals else None


def normalize(d: dict, folder: str, cycle: str, aid: str, themes: dict, aud: dict) -> dict:
    unknown = set(d) - KNOWN
    if unknown:
        raise Abort(f"chaves desconhecidas: {sorted(unknown)}")
    n = {"id": d["id"], "concept": d["concept"], "cycle": d.get("cycle") or cycle,
         "layer": folder, "status": d["status"]}
    if n["cycle"] != cycle:
        raise Abort(f"cycle {n['cycle']} ≠ pasta {cycle}")

    origin = []
    for k in ORIGIN_KEYS:
        v = d.get(k)
        for x in (v if isinstance(v, list) else [v] if v else []):
            x = pad_id(str(x))
            m = re.fullmatch(r"assets/\w+/[GAX]\d{3}/(HEX-[GAX]\d{3}-\d{3})(?:/.*)?", x)
            if m:  # caminho da pasta de origem → só o ID
                x = m.group(1)
            if x not in origin:
                origin.append(x)
    if origin:
        n["origin"] = origin

    theme = d.get("theme")
    if theme is not None and theme != themes.get(cycle):
        n["theme"] = theme  # diverge do manifesto: preserva

    p = first(d, "prompt", "canonical_prompt", "prompt_canonical")
    if p is not None:
        n["prompt"] = p
    a = first(d, "alt", "alt_text")
    if a is not None:
        n["alt"] = a

    ov = d.get("overlay")
    if isinstance(ov, str):
        if ov not in ("embedded_svg", "embedded-svg"):
            raise Abort(f"overlay string inesperada: {ov!r}")
        ov = {"embedded": True}
    elif isinstance(ov, list):
        ov = {"labels": ov}
    elif isinstance(ov, dict):
        ov = heal_flow_split(ov)
        if "embedded_in" in ov:
            if ov["embedded_in"] != "base-art.svg":
                raise Abort(f"overlay.embedded_in inesperado: {ov['embedded_in']}")
            ov = {"embedded": True, **{k: v for k, v in ov.items() if k != "embedded_in"}}
    elif ov is not None:
        raise Abort(f"overlay de tipo {type(ov).__name__}")
    title = d.get("title")
    if title is not None:
        ov = ov or {}
        if ov.get("title") in (None, title):
            ov = {"title": title, **{k: v for k, v in ov.items() if k != "title"}}
        else:
            raise Abort(f"title {title!r} ≠ overlay.title {ov.get('title')!r}")
    if ov is not None:
        n["overlay"] = ov

    audiences, hints = [], []
    for c in d.get("consumers") or []:
        c = str(c)
        if c in aud["arm_names"]:
            h = aud["arm_names"][c]
            if h not in hints:
                hints.append(h)
            continue
        c = aud["aliases"].get(c, c)
        if c not in aud["vocabulary"]:
            raise Abort(f"rótulo fora do vocabulário: {c!r} (acrescente em manifests/audiences.yml)")
        if c not in audiences:
            audiences.append(c)
    for c in d.get("audiences") or []:
        if c not in audiences:
            audiences.append(c)
    for h in d.get("arm_hints") or []:
        if h not in hints:
            hints.append(h)
    if audiences:
        n["audiences"] = audiences
    if hints:
        n["arm_hints"] = hints

    # Redundâncias que só saem se conferirem.
    for k in ("source", "source_file", "base_art"):
        v = d.get(k)
        if v is None:
            continue
        path = v.get("file") if isinstance(v, dict) else v
        if not str(path).endswith("base-art.svg"):
            raise Abort(f"{k} aponta para {path!r}")
    ep = list(d.get("exports_pending") or [])
    files = d.get("files")
    if files is not None:
        if files.get("source") != "base-art.svg" or set(files) - {"source", "png", "thumbnail"}:
            raise Abort(f"files inesperado: {files}")
        for key, f in (("png", "base-art.png"), ("thumbnail", "thumbnail.webp")):
            if files.get(key) == "pending" and f not in ep:
                ep.append(f)
    if "exports_pending" not in d and files is None:
        ep = [f for f in EXPORTS if not os.path.exists(os.path.join("assets", folder, cycle, aid, f))]
    if ep:
        n["exports_pending"] = ep

    gates_src = d.get("review_gates", d.get("review"))
    if "review_gates" in d and "review" in d and d["review_gates"] != d["review"]:
        raise Abort("review e review_gates divergentes")
    gates = {}
    if isinstance(gates_src, dict):
        for g, v in gates_src.items():
            if g not in GATES:
                raise Abort(f"portão desconhecido {g}")
            gates[g] = "ready" if v == "present" else v
    elif isinstance(gates_src, list):
        for g in gates_src:
            if g not in GATES:
                raise Abort(f"portão desconhecido {g}")
    elif gates_src is not None:
        raise Abort(f"review_gates de tipo {type(gates_src).__name__}")
    n["review_gates"] = {g: gates.get(g, "pending") for g in GATES}

    if d.get("integrations"):
        n["integrations"] = d["integrations"]
    return {k: n[k] for k in ORDER if k in n}


class Dumper(yaml.SafeDumper):
    pass


def _list(dumper, data):
    flow = all(not isinstance(x, (dict, list)) for x in data)
    return dumper.represent_sequence("tag:yaml.org,2002:seq", data, flow_style=flow)


def _dict(dumper, data):
    return dumper.represent_mapping("tag:yaml.org,2002:map", data.items(), flow_style=False)


Dumper.add_representer(list, _list)
Dumper.add_representer(dict, _dict)


def dump(n: dict) -> str:
    # review_gates e integrations em fluxo numa linha só: mesmo visual do acervo.
    out = []
    for k, v in n.items():
        if k in ("review_gates",):
            out.append(f"{k}: " + yaml.dump(v, Dumper=yaml.SafeDumper, default_flow_style=True,
                                            allow_unicode=True, width=10**6, sort_keys=False).strip())
        else:
            out.append(yaml.dump({k: v}, Dumper=Dumper, allow_unicode=True, width=10**6,
                                 sort_keys=False).rstrip("\n"))
    return "\n".join(out) + "\n"


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--root", default=os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--check", action="store_true")
    g.add_argument("--write", action="store_true")
    a = ap.parse_args(argv)
    os.chdir(a.root)
    themes = {c["id"]: c.get("theme") for c in yaml.safe_load(open("manifests/assets.yml", encoding="utf-8"))["cycle_index"]}
    aud = yaml.safe_load(open("manifests/audiences.yml", encoding="utf-8"))
    changed, failed = [], []
    for dp, dirs, files in sorted(os.walk("assets")):
        dirs.sort()
        if "asset.yml" not in files:
            continue
        _, folder, cycle, aid = dp.replace(os.sep, "/").split("/")
        path = os.path.join(dp, "asset.yml")
        with open(path, encoding="utf-8") as fh:
            raw = fh.read()
        try:
            new = dump(normalize(yaml.safe_load(raw), folder, cycle, aid, themes, aud))
        except (Abort, yaml.YAMLError, KeyError) as e:
            failed.append(f"{aid}: {e}")
            continue
        if new != raw:
            changed.append(path)
            if a.write:
                with open(path, "w", encoding="utf-8") as fh:
                    fh.write(new)
    for f in failed:
        print("ABORTA", f)
    print(f"{len(changed)} arquivo(s) {'reescritos' if a.write else 'fora do esquema canônico'}; {len(failed)} com erro")
    return 1 if failed or (a.check and changed) else 0


if __name__ == "__main__":
    sys.exit(main())
