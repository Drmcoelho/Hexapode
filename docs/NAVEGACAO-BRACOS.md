# Navegação entre os braços — ajustes pendentes (não implementados aqui)

Levantamento feito em 2026-12-10 lendo o HTML publicado de cada repositório (`main`). Nada disso foi alterado
neste PR: cada item é uma mudança no repositório do braço e depende de decisão do dono.

## Estado atual (verificado)

| Página | hexnav | Aponta Respira → | Aponta Choca → | Aponta Filtra → | CAD | Raiz `drmcoelho.github.io/` |
|---|---|---|---|---|---|---|
| Respira/index.html | sim | (ativo) | `Choca/choca.html` | `Filtra/filtra.html` | não | não |
| Respira/ventila.html | sim | (ativo) | `Choca/choca.html` | `Filtra/filtra.html` | não | não |
| Respira/atlas.html | **não** | — | — | — | não | não |
| Choca/index.html | sim | `Respira/` | (ativo) | `Filtra/` | não | não |
| Choca/choca.html, perfunde.html | sim | `Respira/` | (ativo) | `Filtra/filtra.html` | não | não |
| Filtra/index.html, filtra.html, dialisa.html | sim | `Respira/` | `Choca/` | (ativo) | não | não |
| CAD/index.html, CAD/app/index.html | **não** | — | — | — | — | não |

A página raiz ("OCTO · Dr. M. Coelho") linka apenas `CAD/`; os demais destinos dos hotspots não foram
legíveis sem executar o JavaScript da página (repositório `Drmcoelho.github.io` não está anexado ao projeto).

## Ajustes necessários

1. **Link de volta à raiz em todo hexnav** (Respira, Choca, Filtra, CAD): um primeiro item "OCTO" ou
   "Início" → `https://drmcoelho.github.io/`. Hoje nenhum braço volta à página inicial.
2. **CAD no hexnav dos três braços** e **hexnav no CAD** (`CAD/index.html`, `CAD/app/index.html`), com o
   mesmo padrão de pílulas. Hoje o CAD é ilha: só a raiz chega até ele, e ele não sai para lugar nenhum.
3. **Um destino por braço.** Respira manda para `Choca/choca.html` e `Filtra/filtra.html` (índices
   internos); Choca e Filtra mandam um para o hub do outro (`Choca/`, `Filtra/`), exceto choca.html/perfunde.html
   que mandam para `Filtra/filtra.html`. Escolher: hub (`/Choca/`, `/Filtra/`, `/Respira/`) para todos.
4. **Nome e contagem de braços.** A raiz diz OCTO (8), os hexnav dizem Hexápode (3 vivos + Alimenta,
   Metaboliza, Consciência "em breve"), o README do Hexapode lista 9 atlas (Cardio, Trauma, Neuro, USG…).
   Definir a lista canônica e pôr no `manifests/arms.yml` do Hexapode; os hexnav passam a derivar dela.
5. **`Respira/atlas.html` sem hexnav** — é a página que credita "Hexápode Project"; deveria ter a mesma
   navegação.
6. **Atlas das 600 imagens.** O "Atlas anatômico · 600 imagens ↗" da raiz não tem destino visível, e o
   Hexapode não publica página (`/Hexapode/` não existe). Ou se cria `Hexapode/index.html` (galeria a partir
   de `manifests/assets.yml`, com PNG/WebP exportados), ou o link sai até haver exportação.

## Como evitar regressão

Quando a lista canônica existir, o mesmo padrão de `check_arm_integration.py` pode conferir o hexnav: cada
página-hub de cada braço deve conter os links de `manifests/arms.yml` (campo `pages`) e o link da raiz.
