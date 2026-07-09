#!/usr/bin/env python3
"""
generate_c4_modules.py

Varre programas COBOL (.cbl / .cob) em busca de PROGRAM-ID, CALL (estático e
dinâmico) e COPY, monta o grafo de dependências entre módulos e copybooks, e
gera diagramas C4 (sintaxe Mermaid) em Markdown, prontos para o MkDocs
(padrão Diátaxis -> seção "explanation").

Gera dois níveis de visão, pensados para sistemas grandes (centenas/milhares
de programas):

  1) CONTAINER (visão macro): agrupa módulos por prefixo do nome (ex: 3
     primeiras letras) e mostra as relações de CALL entre os grupos. Sempre
     gerado, independente do tamanho do sistema.

  2) COMPONENT (visão detalhada): um diagrama por cluster de módulos
     conectados via CALL. Só é gerado se o cluster tiver até --max-nodes
     módulos; clusters maiores recebem apenas uma nota apontando para a
     visão de container (evitar gerar Mermaid ilegível com milhares de nós).

Uso:
    python generate_c4_modules.py --src ./src --out ./docs/explanation/diagramas

Pensado para rodar na pipeline (GitHub Actions), junto com extract_copybook.py,
antes do `mkdocs build`.
"""

import argparse
import os
import re
import sys
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Set

COMMENT_LINE_RE = re.compile(r"^\s{0,6}\*")
PROGRAM_ID_RE = re.compile(r"PROGRAM-ID\.\s+([A-Za-z0-9\-]+)", re.IGNORECASE)
CALL_LITERAL_RE = re.compile(r"CALL\s+['\"]([A-Za-z0-9\-]+)['\"]", re.IGNORECASE)
CALL_DYNAMIC_RE = re.compile(r"CALL\s+([A-Za-z0-9\-]+)\b", re.IGNORECASE)
COPY_RE = re.compile(r"\bCOPY\s+([A-Za-z0-9\-]+)", re.IGNORECASE)


@dataclass
class Module:
    name: str
    file: Path
    calls_static: Set[str] = field(default_factory=set)
    calls_dynamic: Set[str] = field(default_factory=set)  # nomes de variável, não resolvidos
    copybooks: Set[str] = field(default_factory=set)


# ---------------------------------------------------------------------------
# Parsing
# ---------------------------------------------------------------------------

def read_statements(text: str) -> List[str]:
    """Remove comentários/colunas de sequência e junta continuações em 'sentenças' (terminadas em '.')."""
    buffer = ""
    statements = []
    for raw in text.splitlines():
        if COMMENT_LINE_RE.match(raw):
            continue
        line = raw.rstrip()
        if not line.strip():
            continue
        buffer += " " + line.strip()
        if buffer.strip().endswith("."):
            statements.append(buffer.strip())
            buffer = ""
    if buffer.strip():
        statements.append(buffer.strip())
    return statements


def parse_module(src_file: Path) -> Optional[Module]:
    text = src_file.read_text(encoding="latin-1", errors="replace")
    statements = read_statements(text)

    prog_id = None
    for stmt in statements:
        m = PROGRAM_ID_RE.search(stmt)
        if m:
            prog_id = m.group(1).upper()
            break
    if not prog_id:
        return None  # arquivo não contém PROGRAM-ID (provavelmente não é um programa principal)

    mod = Module(name=prog_id, file=src_file)

    for stmt in statements:
        lit = CALL_LITERAL_RE.search(stmt)
        if lit:
            mod.calls_static.add(lit.group(1).upper())
        else:
            dyn = CALL_DYNAMIC_RE.search(stmt)
            if dyn:
                mod.calls_dynamic.add(dyn.group(1).upper())

        for cp in COPY_RE.finditer(stmt):
            mod.copybooks.add(cp.group(1).upper())

    return mod


def scan_source(src_dir: Path, exts: List[str]) -> Dict[str, Module]:
    modules: Dict[str, Module] = {}
    for path in src_dir.rglob("*"):
        if path.suffix.lower() not in exts:
            continue
        try:
            mod = parse_module(path)
        except Exception as e:
            print(f"AVISO: falha ao ler {path}: {e}", file=sys.stderr)
            continue
        if mod:
            if mod.name in modules:
                print(f"AVISO: PROGRAM-ID {mod.name} duplicado em {path} "
                      f"(já visto em {modules[mod.name].file})", file=sys.stderr)
            modules[mod.name] = mod
    return modules


# ---------------------------------------------------------------------------
# Agrupamento em clusters (componentes conexos via CALL estático)
# ---------------------------------------------------------------------------

class UnionFind:
    def __init__(self, items):
        self.parent = {i: i for i in items}

    def find(self, x):
        while self.parent[x] != x:
            self.parent[x] = self.parent[self.parent[x]]
            x = self.parent[x]
        return x

    def union(self, a, b):
        ra, rb = self.find(a), self.find(b)
        if ra != rb:
            self.parent[ra] = rb


def build_clusters(modules: Dict[str, Module]) -> Dict[str, List[str]]:
    """Agrupa módulos conectados entre si (direta ou indiretamente) por CALL estático."""
    uf = UnionFind(modules.keys())
    for name, mod in modules.items():
        for target in mod.calls_static:
            if target in modules:
                uf.union(name, target)

    clusters: Dict[str, List[str]] = defaultdict(list)
    for name in modules:
        clusters[uf.find(name)].append(name)
    # normaliza chave do cluster para o menor nome (determinístico entre execuções)
    result: Dict[str, List[str]] = {}
    for members in clusters.values():
        key = sorted(members)[0]
        result[key] = sorted(members)
    return result


# ---------------------------------------------------------------------------
# Geração dos diagramas Mermaid C4
# ---------------------------------------------------------------------------

def sanitize_id(name: str) -> str:
    """IDs do Mermaid C4 não podem ter hífen; usamos alias sanitizado e mantemos o nome real no label."""
    return "m_" + re.sub(r"[^A-Za-z0-9_]", "_", name)


def render_component_diagram(cluster_name: str, members: List[str], modules: Dict[str, Module]) -> str:
    lines = ["```mermaid", "C4Component", f'  title Componentes — cluster {cluster_name}',
              f'  Container_Boundary(b_{sanitize_id(cluster_name)}, "Cluster {cluster_name}") {{']

    member_set = set(members)
    for name in members:
        mod = modules[name]
        desc_parts = []
        if mod.copybooks:
            desc_parts.append(f"usa {len(mod.copybooks)} copybook(s)")
        if mod.calls_dynamic:
            desc_parts.append(f"{len(mod.calls_dynamic)} CALL dinâmico(s) não resolvido(s)")
        desc = "; ".join(desc_parts) if desc_parts else "Programa COBOL"
        lines.append(f'    Component({sanitize_id(name)}, "{name}", "Programa COBOL", "{desc}")')

    lines.append("  }")

    for name in members:
        mod = modules[name]
        for target in sorted(mod.calls_static):
            if target in member_set:
                lines.append(f'  Rel({sanitize_id(name)}, {sanitize_id(target)}, "CALL")')
            # chamadas para fora do cluster (raro, já que cluster = componente conexo,
            # mas pode ocorrer se o alvo não tiver PROGRAM-ID mapeado)

    lines.append("```")
    return "\n".join(lines)


def render_container_diagram(modules: Dict[str, Module], prefix_len: int) -> str:
    """Visão agregada: agrupa módulos por prefixo do nome e soma as chamadas entre grupos."""
    group_of = {}
    for name in modules:
        group_of[name] = name[:prefix_len] if len(name) >= prefix_len else name

    groups = sorted(set(group_of.values()))
    edges: Dict[tuple, int] = defaultdict(int)
    group_members: Dict[str, List[str]] = defaultdict(list)
    for name, mod in modules.items():
        group_members[group_of[name]].append(name)
        for target in mod.calls_static:
            if target in modules:
                g_src, g_dst = group_of[name], group_of[target]
                if g_src != g_dst:
                    edges[(g_src, g_dst)] += 1

    lines = ["```mermaid", "C4Container", "  title Visão macro do sistema — grupos de módulos por prefixo",
              '  System_Boundary(sys, "Sistema COBOL") {']
    for g in groups:
        count = len(group_members[g])
        lines.append(f'    Container({sanitize_id(g)}, "{g}*", "Grupo de programas", "{count} módulo(s)")')
    lines.append("  }")
    for (src, dst), n in sorted(edges.items()):
        lines.append(f'  Rel({sanitize_id(src)}, {sanitize_id(dst)}, "{n} chamada(s)")')
    lines.append("```")
    return "\n".join(lines)


def render_dynamic_calls_section(modules: Dict[str, Module]) -> str:
    rows = []
    for name, mod in sorted(modules.items()):
        if mod.calls_dynamic:
            targets = ", ".join(f"`{t}`" for t in sorted(mod.calls_dynamic))
            rows.append(f"| {name} | {targets} |")
    if not rows:
        return ""
    return (
        "\n## Chamadas dinâmicas não resolvidas\n\n"
        "Estas chamadas usam uma variável no lugar de um literal (`CALL WS-PROGRAMA`), "
        "então o programa de destino só é conhecido em tempo de execução e não pode ser "
        "incluído automaticamente no diagrama. Verifique manualmente o valor atribuído a "
        "essas variáveis se precisar mapear a relação real.\n\n"
        "| Módulo | Variável(is) usada(s) no CALL |\n|---|---|\n" + "\n".join(rows) + "\n"
    )


def render_copybook_usage_section(modules: Dict[str, Module], link_target: Optional[str] = None) -> str:
    rows = []
    for name, mod in sorted(modules.items()):
        if mod.copybooks:
            cps = ", ".join(f"`{c}`" for c in sorted(mod.copybooks))
            rows.append(f"| {name} | {cps} |")
    if not rows:
        return ""
    if link_target:
        intro = f"Cruze com a [referência de copybooks]({link_target}) para ver o layout de cada estrutura de dados.\n\n"
    else:
        intro = "Cruze com a referência de copybooks (gerada por `extract_copybook.py`) para ver o layout de cada estrutura de dados.\n\n"
    return (
        "\n## Uso de copybooks por módulo\n\n" + intro +
        "| Módulo | Copybooks (`COPY`) |\n|---|---|\n" + "\n".join(rows) + "\n"
    )


# ---------------------------------------------------------------------------
# Orquestração
# ---------------------------------------------------------------------------

def main():
    parser = argparse.ArgumentParser(description="Gera diagramas C4 (Mermaid) a partir de CALL/COPY em COBOL.")
    parser.add_argument("--src", required=True, help="Diretório raiz com os fontes COBOL (.cbl/.cob)")
    parser.add_argument("--out", required=True, help="Diretório de saída (ex: docs/explanation/diagramas)")
    parser.add_argument("--ext", nargs="*", default=[".cbl", ".cob"], help="Extensões de programa a processar")
    parser.add_argument("--max-nodes", type=int, default=40,
                         help="Nº máx. de módulos por diagrama de Componente antes de considerar o cluster 'grande demais'")
    parser.add_argument("--group-prefix-len", type=int, default=3,
                         help="Nº de caracteres do prefixo do nome usado para agrupar módulos na visão de Container")
    parser.add_argument(
        "--copybooks-ref", default=None,
        help="Caminho para o index.md da referência de copybooks (gerado por extract_copybook.py), "
             "usado para linkar a partir dos diagramas. Se omitido, tenta "
             "<out>/../../reference/copybooks/index.md; se não existir, o link é simplesmente omitido."
    )
    args = parser.parse_args()

    src_dir = Path(args.src)
    out_dir = Path(args.out)
    (out_dir / "componentes").mkdir(parents=True, exist_ok=True)

    copybooks_ref = Path(args.copybooks_ref) if args.copybooks_ref else (out_dir.parent.parent / "reference" / "copybooks" / "index.md")
    copybooks_ref = copybooks_ref if copybooks_ref.exists() else None

    def rel_link(from_dir: Path) -> Optional[str]:
        if copybooks_ref is None:
            return None
        return os.path.relpath(copybooks_ref, start=from_dir).replace(os.sep, "/")

    if not src_dir.exists():
        print(f"Diretório de origem não encontrado: {src_dir}", file=sys.stderr)
        sys.exit(1)

    modules = scan_source(src_dir, args.ext)
    if not modules:
        print(f"Nenhum PROGRAM-ID encontrado em {src_dir}", file=sys.stderr)
        sys.exit(0)

    # --- visão container (sempre gerada) ---
    container_md = [
        "# Visão de Container — Módulos do Sistema",
        "",
        "> Gerado automaticamente por `generate_c4_modules.py` a partir das cláusulas "
        "`CALL` dos fontes COBOL. Módulos são agrupados pelo prefixo do nome "
        f"(primeiros {args.group_prefix_len} caracteres) para manter o diagrama legível.",
        "",
        render_container_diagram(modules, args.group_prefix_len),
        "",
        render_dynamic_calls_section(modules),
        render_copybook_usage_section(modules, link_target=rel_link(out_dir)),
    ]
    (out_dir / "container-modulos.md").write_text("\n".join(container_md), encoding="utf-8")

    # --- visão component (por cluster) ---
    clusters = build_clusters(modules)
    index_lines = [
        "# Diagramas de Componente por Cluster",
        "",
        "Cada cluster é um grupo de módulos conectados entre si por `CALL` estático.",
        "",
    ]
    for cluster_name, members in sorted(clusters.items()):
        if len(members) == 1 and not modules[members[0]].calls_static:
            continue  # módulo isolado sem nenhuma chamada: não gera diagrama vazio
        if len(members) > args.max_nodes:
            note = (
                f"# Cluster {cluster_name}\n\n"
                f"⚠️ Este cluster tem {len(members)} módulos, acima do limite de "
                f"{args.max_nodes} para exibição em diagrama de Componente. "
                f"Consulte a [visão de Container](../container-modulos.md) para a visão "
                f"agregada, ou aumente `--max-nodes` se quiser forçar a geração.\n\n"
                f"Módulos do cluster: " + ", ".join(f"`{m}`" for m in members) + "\n"
            )
            (out_dir / "componentes" / f"{cluster_name.lower()}.md").write_text(note, encoding="utf-8")
            index_lines.append(f"- {cluster_name} — {len(members)} módulos (⚠️ grande demais, ver Container)")
            continue

        diagram = render_component_diagram(cluster_name, members, modules)
        page = f"# Cluster {cluster_name}\n\n{diagram}\n\n" + render_copybook_usage_section(
            {m: modules[m] for m in members}, link_target=rel_link(out_dir / "componentes")
        )
        (out_dir / "componentes" / f"{cluster_name.lower()}.md").write_text(page, encoding="utf-8")
        index_lines.append(f"- [{cluster_name}](componentes/{cluster_name.lower()}.md) — {len(members)} módulo(s)")

    (out_dir / "index.md").write_text("\n".join(index_lines) + "\n", encoding="utf-8")

    print(f"{len(modules)} módulo(s) analisado(s), {len(clusters)} cluster(s) identificado(s).")
    print(f"Saída em: {out_dir}")


if __name__ == "__main__":
    main()
