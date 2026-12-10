#!/usr/bin/env python3
"""Portão de integridade da biblioteca visual do Hexápode.

Lê manifests/asset-schema.yml, manifests/arms.yml e manifests/assets.yml e
confere cada pasta assets/<camada>/<ciclo>/<HEX-ID>/.

Dois níveis de achado:
  ERRO  — quebra o CI sempre (YAML inválido, ID/pasta incoerente, duplicata
          exata, vínculo inválido, status acima do que os portões permitem...).
  AVISO — dívida conhecida do acervo (alias de campo, alt ausente, esboço,
          desenho repetido...). Não quebra o CI enquanto a contagem por código
          não SUBIR em relação a manifests/validation-baseline.json (catraca).

Uso:
  python scripts/validate_assets.py                    # valida o repo
  python scripts/validate_assets.py --list SVG_STUB    # lista ocorrências
  python scripts/validate_assets.py --json out.json    # relatório completo
  python scripts/validate_assets.py --update-baseline  # grava a catraca (só desce)

Determinístico: a saída depende apenas do conteúdo do repositório.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
import unicodedata
import xml.etree.ElementTree as ET
from collections import Counter, defaultdict
from dataclasses import dataclass, field

import yaml

ID_RE = re.compile(r"^HEX-([GAX])(\d{3})-(\d{3})$")
REMOTE_RE = re.compile(r"""(?:href|src)\s*=\s*["']\s*(?:https?:)?//""", re.I)


@dataclass
class Finding:
    level: str  # "error" | "warning"
    code: str
    asset: str
    msg: str


@dataclass
class Report:
    findings: list = field(default_factory=list)
    assets: int = 0

    def err(self, code, asset, msg):
        self.findings.append(Finding("error", code, asset, msg))

    def warn(self, code, asset, msg):
        self.findings.append(Finding("warning", code, asset, msg))

    def counts(self, level):
        return Counter(f.code for f in self.findings if f.level == level)


def load_yaml(path):
    with open(path, encoding="utf-8") as fh:
        return yaml.safe_load(fh)


def norm_label(s: str) -> str:
    s = unicodedata.normalize("NFKD", str(s))
    s = "".join(c for c in s if not unicodedata.combining(c))
    return re.sub(r"[\s_\-]+", " ", s).strip().lower()


def svg_fingerprint(raw: bytes) -> str:
    """Hash do desenho sem texto e sem números: pega 'mesma arte, rótulo trocado'."""
    s = raw.decode("utf-8", "replace")
    s = re.sub(r"<(title|desc)>.*?</\1>", "", s, flags=re.S)
    s = re.sub(r">[^<]*<", "><", s)
    s = re.sub(r"-?\d+(?:\.\d+)?", "N", s)
    s = re.sub(r"\s+", " ", s)
    return hashlib.sha256(s.encode()).hexdigest()


def resolve(data: dict, key: str, schema: dict):
    """Valor do campo canônico, aceitando aliases. Retorna (valor, alias_usado)."""
    if data.get(key) not in (None, "", [], {}):
        return data[key], None
    for alias, canon in schema.get("aliases", {}).items():
        if canon == key and data.get(alias) not in (None, "", [], {}):
            return data[alias], alias
    return None, None


def check_integrations(rep, aid, items, arms):
    if items is None:
        return []
    if not isinstance(items, list):
        rep.err("INTEGRATION_SHAPE", aid, "`integrations` deve ser lista de {arm, module, fig}")
        return []
    ok, seen = [], set()
    for i, it in enumerate(items):
        where = f"integrations[{i}]"
        if not isinstance(it, dict) or set(it) - {"arm", "module", "fig", "note"} or not {"arm", "module", "fig"} <= set(it):
            rep.err("INTEGRATION_SHAPE", aid, f"{where}: esperado {{arm, module, fig}} (note opcional)")
            continue
        arm = arms.get(it["arm"])
        if arm is None:
            rep.err("INTEGRATION_ARM", aid, f"{where}: braço '{it['arm']}' não está em manifests/arms.yml")
            continue
        if not re.search(arm["module_pattern"], str(it["module"])):
            rep.err("INTEGRATION_MODULE", aid, f"{where}: módulo '{it['module']}' não é módulo válido de {it['arm']}")
            continue
        if not isinstance(it["fig"], int) or isinstance(it["fig"], bool) or it["fig"] < 1:
            rep.err("INTEGRATION_FIG", aid, f"{where}: fig deve ser inteiro >= 1")
            continue
        key = (it["arm"], it["module"], it["fig"])
        if key in seen:
            rep.err("INTEGRATION_DUP", aid, f"{where}: vínculo repetido {key}")
            continue
        seen.add(key)
        ok.append(key)
    return ok


def validate(root: str) -> tuple[Report, dict]:
    schema = load_yaml(os.path.join(root, "manifests/asset-schema.yml"))
    arms = load_yaml(os.path.join(root, "manifests/arms.yml"))["arms"]
    manifest = load_yaml(os.path.join(root, "manifests/assets.yml"))
    aud_path = os.path.join(root, "manifests/audiences.yml")
    vocab = set(load_yaml(aud_path)["vocabulary"]) if os.path.exists(aud_path) else None
    rep = Report()
    layers = schema["layers"]
    folder_to_layer = {v["folder"]: k for k, v in layers.items()}
    statuses = schema["statuses"]
    gate_names = schema["review_gates"]["names"]
    gate_values = set(schema["review_gates"]["values"])
    passing = set(schema["review_gates"]["passing"])
    exports_req = schema["exports_required_for_approval"]
    stub = schema.get("svg_stub_bytes", 0)

    by_sha, by_shape = defaultdict(list), defaultdict(list)
    by_concept = defaultdict(list)
    seen_ids, numbers = {}, Counter()
    consumer_forms = defaultdict(set)
    per_cycle_status = defaultdict(Counter)
    integrations_index = {}
    origins = {}

    assets_root = os.path.join(root, "assets")
    for dp, dirs, files in sorted(os.walk(assets_root)):
        dirs.sort()
        rel = os.path.relpath(dp, root).replace(os.sep, "/")
        parts = rel.split("/")
        if len(parts) != 4:
            if len(parts) > 4 or (len(parts) == 4 and files):
                rep.err("LAYOUT", rel, "pasta fora do padrão assets/<camada>/<ciclo>/<HEX-ID>")
            continue
        _, folder, cycle, aid = parts
        rep.assets += 1
        for req in ("asset.yml", "base-art.svg"):
            if req not in files:
                rep.err("MISSING_FILE", aid, f"falta {req}")
        m = ID_RE.match(aid)
        if not m:
            rep.err("ID_FORMAT", aid, "nome de pasta não segue HEX-<L><ccc>-<nnn>")
            continue
        L, cyc_num, num = m.group(1), int(m.group(2)), int(m.group(3))
        if folder_to_layer.get(folder) != L:
            rep.err("LAYER_FOLDER", aid, f"camada {L} na pasta '{folder}'")
        if cycle != f"{L}{cyc_num:03d}":
            rep.err("CYCLE_FOLDER", aid, f"ciclo do ID ≠ pasta '{cycle}'")
        if not ((cyc_num - 1) * 10 < num <= cyc_num * 10):
            rep.err("CYCLE_RANGE", aid, f"número {num} fora da faixa do ciclo {cyc_num}")
        lo, hi = layers[L]["range"]
        if not lo <= num <= hi:
            rep.err("LAYER_RANGE", aid, f"número {num} fora da faixa da camada {L} ({lo}-{hi})")
        if aid in seen_ids:
            rep.err("ID_DUP", aid, f"ID repetido em {seen_ids[aid]} e {rel}")
        seen_ids[aid] = rel
        numbers[num] += 1

        # ---- asset.yml
        data = None
        if "asset.yml" in files:
            try:
                data = load_yaml(os.path.join(dp, "asset.yml"))
                if not isinstance(data, dict):
                    raise yaml.YAMLError("raiz não é mapeamento")
            except yaml.YAMLError as e:
                rep.err("YAML_INVALID", aid, str(e).splitlines()[0])
                data = None
        if data is not None:
            for k in schema["required"]:
                if data.get(k) in (None, "", [], {}):
                    rep.err("META_REQUIRED", aid, f"campo obrigatório ausente: {k}")
            if data.get("id") not in (None, aid):
                rep.err("ID_MISMATCH", aid, f"id no yml = {data.get('id')}")
            if data.get("cycle") not in (None, cycle):
                rep.err("CYCLE_MISMATCH", aid, f"cycle no yml = {data.get('cycle')}")
            if data.get("layer") not in (None, L, folder):
                rep.err("LAYER_MISMATCH", aid, f"layer no yml = {data.get('layer')}")
            for k in schema["expected"]:
                val, alias = resolve(data, k, schema)
                if val is None:
                    rep.warn(f"META_MISSING_{k.upper()}", aid, f"campo esperado ausente: {k}")
                elif alias:
                    rep.warn("META_ALIAS", aid, f"'{alias}' em vez de '{k}'")
            origin, alias = resolve(data, "origin", schema)
            if alias:
                rep.warn("META_ALIAS", aid, f"'{alias}' em vez de 'origin'")
            if origin:
                origins[aid] = str(origin)

            status = data.get("status")
            if status not in statuses:
                rep.err("STATUS_UNKNOWN", aid, f"status '{status}' fora de {statuses}")
            per_cycle_status[cycle][status] += 1

            gates = data.get("review_gates")
            gate_ok = isinstance(gates, dict)
            if gates is not None and not gate_ok:
                rep.warn("GATES_SHAPE", aid, f"review_gates como {type(gates).__name__}, esperado mapeamento")
            if gate_ok:
                for g in gate_names:
                    if g not in gates:
                        rep.warn("GATES_INCOMPLETE", aid, f"portão ausente: {g}")
                for g, v in gates.items():
                    if g not in gate_names:
                        rep.err("GATE_UNKNOWN", aid, f"portão desconhecido: {g}")
                    elif v not in gate_values:
                        rep.err("GATE_VALUE", aid, f"{g}={v!r} fora de {sorted(gate_values)}")

            links = check_integrations(rep, aid, data.get("integrations"), arms)
            if links:
                integrations_index[aid] = links

            # ---- portão de status
            rule = schema["status_gates"].get(status)
            if rule:
                gv = {g: (gates or {}).get(g) if gate_ok else None for g in gate_names}
                if "gates_not" in rule and any(v in (None, *rule["gates_not"]) for v in gv.values()):
                    rep.err("STATUS_GATE", aid, f"status '{status}' com portão ainda pendente/ausente")
                if rule.get("gates_all_in_passing") and not all(v in passing for v in gv.values()):
                    falt = [g for g, v in gv.items() if v not in passing]
                    rep.err("STATUS_GATE", aid, f"status '{status}' sem aprovação em: {', '.join(falt)}")
                if rule.get("exports_on_disk"):
                    miss = [f for f in exports_req if f not in files]
                    if miss or data.get("exports_pending"):
                        rep.err("STATUS_EXPORTS", aid, f"status '{status}' sem exportações: {', '.join(miss or data.get('exports_pending'))}")
                if len(links) < rule.get("integrations_min", 0):
                    rep.err("STATUS_INTEGRATION", aid, f"status '{status}' sem vínculo {{arm, module, fig}} válido")
            if links and status != "integrated":
                rep.err("INTEGRATION_PREMATURE", aid, f"vínculo declarado com status '{status}': só ativo 'integrated' pode ser consumido")

            for c in data.get("consumers") or []:
                consumer_forms[norm_label(c)].add(str(c))
            for k in schema.get("deprecated", []):
                if k in data:
                    rep.err("META_DEPRECATED", aid, f"campo descontinuado: {k} (ver manifests/asset-schema.yml)")
            if vocab is not None:
                for c in data.get("audiences") or []:
                    if c not in vocab:
                        rep.err("AUDIENCE_UNKNOWN", aid, f"audience fora do vocabulário: {c!r}")
            for h in data.get("arm_hints") or []:
                if h not in arms:
                    rep.err("ARM_HINT_UNKNOWN", aid, f"arm_hint '{h}' não está em manifests/arms.yml")

            concept = str(data.get("concept") or "").strip()
            if concept:
                by_concept[norm_label(concept)].append((L, aid))

        # ---- base-art.svg
        if "base-art.svg" in files:
            with open(os.path.join(dp, "base-art.svg"), "rb") as fh:
                raw = fh.read()
            by_sha[hashlib.sha256(raw).hexdigest()].append(aid)
            by_shape[svg_fingerprint(raw)].append(aid)
            try:
                svg = ET.fromstring(raw)
                if not svg.tag.endswith("svg"):
                    rep.err("SVG_ROOT", aid, "raiz não é <svg>")
                if svg.find("{http://www.w3.org/2000/svg}title") is None and svg.find("title") is None:
                    rep.warn("SVG_NO_TITLE", aid, "SVG sem <title> acessível")
                if "viewBox" not in svg.attrib:
                    rep.warn("SVG_NO_VIEWBOX", aid, "SVG sem viewBox")
            except ET.ParseError as e:
                rep.err("SVG_INVALID", aid, f"XML inválido: {e}")
            if REMOTE_RE.search(raw.decode("utf-8", "replace")):
                rep.err("SVG_REMOTE", aid, "referência remota no SVG (precisa ser offline)")
            if len(raw) < stub:
                rep.warn("SVG_STUB", aid, f"{len(raw)} bytes (< {stub}): provável esboço")

    # ---- duplicatas
    for ids in by_sha.values():
        if len(ids) > 1:
            for a in ids:
                rep.err("DUP_EXACT", a, "SVG idêntico a " + ", ".join(x for x in ids if x != a))
    for ids in by_shape.values():
        if len(ids) > 1:
            for a in ids:
                rep.warn("DUP_SHAPE", a, "mesmo desenho (só o texto muda) que " + ", ".join(x for x in ids if x != a))
    for items in by_concept.values():
        if len(items) < 2:
            continue
        per_layer = defaultdict(list)
        for L, a in items:
            per_layer[L].append(a)
        for L, ids in per_layer.items():
            if len(ids) > 1:
                for a in ids:
                    rep.err("DUP_CONCEPT", a, f"conceito repetido na camada {L}: " + ", ".join(x for x in ids if x != a))
        if len(per_layer) > 1:
            allids = [a for _, a in items]
            for a in allids:
                rep.warn("DUP_CONCEPT_XLAYER", a, "mesmo nome de conceito em outra camada: " + ", ".join(x for x in allids if x != a))

    # ---- matriz G→A→X: conceito n ↔ n+200 ↔ n+400
    for aid, origin in origins.items():
        m = ID_RE.match(aid)
        L, num = m.group(1), int(m.group(3))
        if L == "G":
            continue
        expect = num - (200 if L == "A" else 400)
        found = [int(x) for x in re.findall(r"HEX-G\d{3}-(\d{1,3})", origin)]
        if found and expect not in found:
            rep.warn("MATRIX_DRIFT", aid, f"origem {origin} ≠ conceito G {expect:03d} previsto pela matriz")
        if re.search(r"HEX-[GAX]\d{3}-\d{1,2}(?!\d)", origin):
            rep.warn("ORIGIN_ID_FORMAT", aid, f"ID de origem sem zero à esquerda: {origin}")

    # ---- matriz no manifesto: tema do ciclo X(i+40)/A(i+20) deve derivar do G(i)
    themes = {c["id"]: c.get("theme", "") for c in manifest.get("cycle_index", [])}
    for i in range(1, 21):
        g = themes.get(f"G{i:03d}")
        if not g:
            continue
        root_words = norm_label(g).split()[:2]
        for cid in (f"A{i + 20:03d}", f"X{i + 40:03d}"):
            t = themes.get(cid)
            if t is not None and norm_label(t).split()[:len(root_words)] != root_words:
                rep.warn("MATRIX_THEME", cid, f"tema '{t}' não deriva de G{i:03d} '{g}'")

    # ---- rótulos legados de consumers com grafias concorrentes
    for forms in consumer_forms.values():
        if len(forms) > 1:
            rep.warn("CONSUMER_VARIANT", "-", "grafias concorrentes: " + " / ".join(sorted(forms)))

    # ---- numeração e manifesto
    prod = manifest.get("production", {})
    total = prod.get("total_assets")
    if total:
        missing = [n for n in range(1, total + 1) if numbers[n] == 0]
        if missing:
            rep.err("NUMBER_GAP", "-", f"números ausentes: {missing[:20]}{'...' if len(missing) > 20 else ''}")
        if rep.assets != total:
            rep.err("MANIFEST_TOTAL", "-", f"manifesto declara {total}, repo tem {rep.assets}")
    order = {s: i for i, s in enumerate(statuses)}
    for c in manifest.get("cycle_index", []):
        got = per_cycle_status.get(c["id"])
        if not got:
            rep.err("MANIFEST_CYCLE", c["id"], "ciclo no manifesto sem ativos no repo")
            continue
        floor = min((s for s in got if s in order), key=order.get, default=None)
        if c.get("status") in order and floor in order and order[c["status"]] > order[floor]:
            rep.err("MANIFEST_STATUS", c["id"], f"manifesto diz '{c['status']}', mas há ativo em '{floor}'")
    for k in ("completed_assets",):
        claimed = prod.get(k)
        if claimed is not None:
            real = sum(1 for cnt in per_cycle_status.values() for s, n in cnt.items() if s in ("approved", "integrated") for _ in range(n))
            if claimed != real:
                rep.warn("MANIFEST_COMPLETED", "-", f"production.completed_assets={claimed}, mas {real} ativo(s) approved/integrated")

    # ---- plano de integração (gerado): sugestões precisam apontar para braço/módulo válidos
    plan_path = os.path.join(root, "manifests/integration-plan.yml")
    if os.path.exists(plan_path):
        plan = load_yaml(plan_path) or {}
        for e in plan.get("assets") or []:
            pid = e.get("id")
            if pid not in seen_ids:
                rep.err("PLAN_UNKNOWN_ID", str(pid), "plano cita ativo inexistente")
            if e.get("status") not in ("pending", "linked"):
                rep.err("PLAN_STATUS", str(pid), f"status de plano inválido: {e.get('status')!r}")
            for s_ in e.get("suggested") or []:
                arm = arms.get(s_.get("arm"))
                if arm is None or not re.search(arm["module_pattern"], str(s_.get("module"))):
                    rep.err("PLAN_INVALID", str(pid), f"sugestão inválida: {s_}")
            if e.get("status") == "linked" and pid not in integrations_index:
                rep.err("PLAN_STALE", str(pid), "plano diz 'linked', mas o asset.yml não declara integrations")

    extra = {"integrations": {a: [list(x) for x in v] for a, v in sorted(integrations_index.items())}}
    return rep, extra


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--root", default=os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    ap.add_argument("--baseline", default="manifests/validation-baseline.json")
    ap.add_argument("--update-baseline", action="store_true", help="grava a contagem atual de avisos (só aceita descer)")
    ap.add_argument("--force", action="store_true", help="com --update-baseline, permite subir a catraca")
    ap.add_argument("--list", metavar="CODE", help="lista todas as ocorrências de um código")
    ap.add_argument("--json", metavar="PATH", help="grava relatório completo em JSON")
    a = ap.parse_args(argv)

    rep, extra = validate(a.root)
    errs, warns = rep.counts("error"), rep.counts("warning")
    bpath = os.path.join(a.root, a.baseline)
    base = {"warnings": {}}
    if os.path.exists(bpath):
        with open(bpath, encoding="utf-8") as fh:
            base = json.load(fh)
    bw = base.get("warnings", {})

    print(f"Hexápode · validate_assets — {rep.assets} ativos")
    print(f"  erros:  {sum(errs.values())}" + "".join(f"\n    {k}: {v}" for k, v in sorted(errs.items())))
    print(f"  avisos: {sum(warns.values())}")
    regress = []
    for k in sorted(set(warns) | set(bw)):
        cur, old = warns.get(k, 0), bw.get(k, 0)
        tag = "  ↑ SUBIU" if cur > old else ("  ↓ desceu" if cur < old else "")
        print(f"    {k}: {cur} (baseline {old}){tag}")
        if cur > old:
            regress.append(k)
    print(f"  vínculos braço/módulo/fig: {sum(len(v) for v in extra['integrations'].values())}")

    if a.list:
        for f in rep.findings:
            if f.code == a.list:
                print(f"{f.level.upper():7} {f.asset:14} {f.msg}")
    else:
        for f in rep.findings:
            if f.level == "error":
                print(f"ERRO    {f.code:20} {f.asset:14} {f.msg}")

    if a.json:
        with open(a.json, "w", encoding="utf-8") as fh:
            json.dump({"assets": rep.assets, "errors": dict(errs), "warnings": dict(warns),
                       "findings": [f.__dict__ for f in rep.findings], **extra}, fh, ensure_ascii=False, indent=1)

    if a.update_baseline:
        up = [k for k in warns if warns[k] > bw.get(k, 0)]
        if up and not a.force and os.path.exists(bpath):
            print(f"recusado: a catraca subiria em {up}. Corrija ou use --force com justificativa no PR.")
            return 1
        with open(bpath, "w", encoding="utf-8") as fh:
            json.dump({"schema_version": 1, "warnings": dict(sorted(warns.items()))}, fh, indent=1, ensure_ascii=False)
            fh.write("\n")
        print(f"baseline gravada em {a.baseline}")
        regress = []

    if errs:
        print("FALHOU: há erros.")
        return 1
    if regress:
        print(f"FALHOU: avisos subiram acima da baseline em {regress}.")
        return 1
    print("OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
