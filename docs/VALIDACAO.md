# Validação da biblioteca de ativos

O Hexápode só é fonte canônica se o que ele declara puder ser conferido. Este portão transforma o acervo em
estado verificável: o manifesto não pode dizer mais do que os ativos provam, e um braço não pode consumir uma
figura que não foi revisada nem declarada.

```bash
pip install pyyaml
python scripts/validate_assets.py                     # portão da biblioteca
python scripts/validate_assets.py --list DUP_SHAPE    # todas as ocorrências de um código
python -m unittest discover -s tests                  # testes do próprio portão
python scripts/check_arm_integration.py --arm-repo ../Respira --arms respira,ventila
python scripts/normalize_assets.py --check            # asset.yml na forma canônica (--write corrige)
python scripts/build_integration_plan.py --check      # plano de vínculos atualizado (--write regenera)
```

Configuração em um lugar só:

| Arquivo | Papel |
|---|---|
| `manifests/asset-schema.yml` | campos, aliases tolerados, status, portões de revisão, o que cada status exige |
| `manifests/arms.yml` | braços válidos e padrão de nome dos módulos de cada um |
| `manifests/validation-baseline.json` | catraca: contagem máxima de cada tipo de aviso |
| `manifests/audiences.yml` | vocabulário de `audiences` e grafias antigas fundidas |
| `manifests/module-topics.yml` | regras de sugestão de módulo por palavra-chave |
| `manifests/integration-plan.yml` | GERADO: fila de vínculos pendentes, com sugestão de módulo |

## Erro × aviso

**Erro quebra o CI sempre.** YAML inválido; pasta/ID/ciclo/camada incoerentes; número fora da faixa ou buraco
na numeração; status ou valor de portão fora do esquema; SVG inválido ou com referência remota; **SVG
idêntico byte a byte** (`DUP_EXACT`); **conceito repetido dentro da mesma camada** (`DUP_CONCEPT`); vínculo
`integrations` malformado ou apontando para braço/módulo inexistente; status acima do que os portões permitem;
manifesto declarando ciclo em status acima do pior ativo dele.

**Aviso é dívida conhecida, contida por catraca.** A contagem de cada código não pode subir em relação a
`validation-baseline.json`. Ao quitar dívida, rode `--update-baseline` para baixar a catraca (ela recusa
subir sem `--force`, que deve ser justificado no PR).

| Código | O que é |
|---|---|
| `META_ALIAS` | campo com nome divergente (`alt_text`, `canonical_prompt`, `source_asset`…) |
| `META_MISSING_*` | campo esperado ausente |
| `GATES_SHAPE` | `review_gates` como lista em vez de mapeamento |
| `DUP_SHAPE` | mesmo desenho, só o texto troca (ex.: A035-343…348) |
| `DUP_CONCEPT_XLAYER` | mesmo nome de conceito em G e A |
| `MATRIX_DRIFT` / `MATRIX_THEME` | o ativo ou o ciclo saiu da correspondência n → n+200 → n+400 |
| `ORIGIN_ID_FORMAT` | ID de origem sem zero à esquerda (`HEX-G008-71`) |
| `SVG_STUB` | SVG < 1,3 KB, provável esboço |
| `SVG_NO_TITLE` / `SVG_NO_VIEWBOX` | acessibilidade / escalabilidade |
| `CONSUMER_VARIANT` | grafias concorrentes no campo legado `consumers` |
| `MANIFEST_COMPLETED` | `production.completed_assets` ≠ ativos de fato aprovados |

## Portão de status

```text
generated   → sem exigência
reviewed    → nenhum dos 7 portões em pending
approved    → todos os portões em complete/approved + base-art.png e thumbnail.webp no disco
integrated  → approved + ≥1 vínculo válido em `integrations`
```

Um vínculo declarado num ativo que não está `integrated` é erro (`INTEGRATION_PREMATURE`): braço só consome
figura revisada.

## Vínculo com os braços

`consumers` foi aposentado (reaparecer é erro). Ele misturava disciplina e braço sem como conferir; virou:

- `audiences`: para quem a figura serve, em vocabulário controlado (`manifests/audiences.yml`);
- `arm_hints`: nome de braço que estava nos rótulos (hoje só Respira/Ventila) — pista, não vínculo.

O vínculo verificável é `integrations`:

```yaml
status: integrated
integrations:
  - {arm: ventila, module: ventila17.html, fig: 3}
```

No braço, a figura aparece com o mesmo ID e o mesmo número:

```html
<figure class="fviva" data-hex="HEX-X048-473"> … <figcaption>Fig. 3 — …</figcaption></figure>
```

`check_arm_integration.py` confere os dois sentidos contra um checkout do braço: o módulo existe e exibe
`data-hex`, o `Fig. N` bate, e nenhum braço usa HEX-ID não declarado ou inexistente. O CI roda isso contra
Respira, Choca, Filtra e CAD a cada push. Hoje há 0 vínculos, então o job passa vazio: ele passa a morder
quando a primeira figura for integrada.

Filtra e Dialisa moram no mesmo repo: `filtra0–18` é Filtra, `filtra19–39` é Dialisa.

## Fila de integração

Nenhuma das 600 figuras aparece hoje em módulo algum, então não há vínculo a declarar. O que existe é a fila
`manifests/integration-plan.yml`, gerada a partir do metadado: para cada ativo, `arm_hints` e, quando uma regra
de `manifests/module-topics.yml` casa com o conceito, uma sugestão `{arm, module}`. Sugestão é palavra-chave,
não decisão editorial: o caminho de uma figura até o braço é

```text
sugestão (plano) → humano confirma módulo e Fig. N → portões de revisão → status integrated
  → integrations no asset.yml + data-hex/"Fig. N" no módulo → CI confere os dois lados → plano vira linked
```

O job de braço também falha se uma sugestão apontar para módulo que não existe mais no repositório (renomeação).
