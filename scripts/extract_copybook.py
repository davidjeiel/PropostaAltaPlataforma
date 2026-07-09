#!/usr/bin/env python3
"""
extract_copybook.py

Varre copybooks COBOL (.cpy / .cbl) e gera páginas Markdown de referência
(padrão Diátaxis -> docs/reference/) com a estrutura hierárquica de campos,
PIC, tipo, tamanho, OCCURS e REDEFINES.

Uso:
    python extract_copybook.py --src ./copybooks --out ./docs/reference

Pensado para rodar dentro da pipeline (GitHub Actions) antes do `mkdocs build`.
"""

import argparse
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import List, Optional, Set, Tuple

# ---------------------------------------------------------------------------
# Regex para os elementos de uma linha COBOL de definição de dados
# ---------------------------------------------------------------------------
# Ignora colunas de sequência (1-6) e indicador (7) se presentes (formato fixo).
# Aceita também formato livre (free-format).

LEVEL_NAME_RE = re.compile(
    r"^\s*(?P<level>\d{1,2})\s+(?P<name>[A-Za-z0-9\-]+)", re.IGNORECASE
)
PIC_RE = re.compile(r"PIC(?:TURE)?\s+(?P<pic>[XA9SV\(\)0-9.,\+\-Z]+)", re.IGNORECASE)
OCCURS_RE = re.compile(r"OCCURS\s+(?P<min>\d+)(?:\s+TO\s+(?P<max>\d+))?\s+TIMES", re.IGNORECASE)
REDEFINES_RE = re.compile(r"REDEFINES\s+(?P<target>[A-Za-z0-9\-]+)", re.IGNORECASE)
VALUE_RE = re.compile(r"VALUE\s+(?P<value>[^.]+)", re.IGNORECASE)
COMP_RE = re.compile(r"\b(COMP-3|COMP-1|COMP-2|COMP|COMPUTATIONAL(?:-[123])?|BINARY|PACKED-DECIMAL)\b", re.IGNORECASE)
COMMENT_LINE_RE = re.compile(r"^\s{0,6}\*")  # asterisco na coluna 7 (formato fixo)

# --- COPY (pré-processamento) ---
COPY_STMT_RE = re.compile(
    r"^\s*COPY\s+(?P<name>[A-Za-z0-9\-]+)"
    r"(?:\s+(?:OF|IN)\s+[A-Za-z0-9\-]+)?"
    r"(?:\s+REPLACING\s+(?P<replacing>.+))?"
    r"\s*\.\s*$",
    re.IGNORECASE,
)
PSEUDO_TEXT_PAIR_RE = re.compile(r"==(?P<old>.*?)==\s+BY\s+==(?P<new>.*?)==", re.IGNORECASE | re.DOTALL)
WORD_PAIR_RE = re.compile(
    r"(?:LEADING\s+|TRAILING\s+)?(?P<old>[A-Za-z0-9\-]+)\s+BY\s+(?P<new>[A-Za-z0-9\-]+)", re.IGNORECASE
)


@dataclass
class Field:
    level: int
    name: str
    pic: Optional[str] = None
    usage: Optional[str] = None
    occurs: Optional[str] = None
    redefines: Optional[str] = None
    value: Optional[str] = None
    comment: Optional[str] = None
    children: List["Field"] = field(default_factory=list)
    # Preenchidos por compute_offsets() em uma segunda passada:
    offset: Optional[int] = None      # posição inicial (0-based) dentro do registro
    length: Optional[int] = None      # tamanho em bytes de UMA ocorrência
    redefine_warning: Optional[str] = None

    @property
    def occurs_count(self) -> int:
        """Quantidade de ocorrências a considerar para reserva de espaço (usa o máximo se for faixa)."""
        if not self.occurs:
            return 1
        parts = self.occurs.split(" a ")
        return int(parts[-1])

    @property
    def digit_count(self) -> int:
        """Conta apenas as posições numéricas (símbolo 9) do PIC, expandindo repetições em parênteses."""
        if not self.pic:
            return 0
        pic_u = self.pic.upper()
        total = 0
        for sym, rep in re.findall(r"([9])(?:\((\d+)\))?", pic_u):
            total += int(rep) if rep else 1
        return total

    @property
    def size_hint(self) -> Optional[str]:
        """Estimativa de tamanho em posições de caractere a partir do PIC (uso DISPLAY)."""
        if not self.pic:
            return None
        flat = re.sub(r"\(\d+\)", "", self.pic.upper())
        base = len(re.findall(r"[X9AZ]", flat))
        for rep in re.findall(r"\((\d+)\)", self.pic.upper()):
            base += int(rep) - 1
        return str(base) if base else None

    def elementary_byte_size(self) -> int:
        """Tamanho em bytes de UMA ocorrência de um item elementar, conforme a cláusula USAGE."""
        if not self.pic:
            return 0
        usage = (self.usage or "DISPLAY").upper()
        digits = self.digit_count

        if usage in ("COMP-3", "PACKED-DECIMAL"):
            # empacotado: 2 dígitos por byte + 1 nibble de sinal
            return digits // 2 + 1
        if usage in ("COMP", "COMP-4", "COMPUTATIONAL", "COMPUTATIONAL-4", "BINARY"):
            if digits <= 4:
                return 2
            if digits <= 9:
                return 4
            return 8
        if usage in ("COMP-1", "COMPUTATIONAL-1"):
            return 4
        if usage in ("COMP-2", "COMPUTATIONAL-2"):
            return 8
        # DISPLAY (default): 1 byte por posição de caractere/dígito
        return int(self.size_hint or 0)


def strip_comment(line: str) -> Optional[str]:
    """Remove colunas de sequência COBOL (1-6) e a coluna de indicador (7) se detectável."""
    if COMMENT_LINE_RE.match(line):
        return None  # linha inteira é comentário -> ignorar da definição, tratar separado
    return line


# ---------------------------------------------------------------------------
# Pré-processamento: expansão recursiva de COPY (com REPLACING)
# ---------------------------------------------------------------------------

def find_copybook_file(name: str, search_dirs: List[Path]) -> Optional[Path]:
    """Procura o arquivo do copybook `name` nos diretórios de busca, tentando extensões comuns."""
    exts = [".cpy", ".CPY", ".cbl", ".CBL", ".cob", ".COB", ""]
    for d in search_dirs:
        if not d.exists():
            continue
        for ext in exts:
            candidate = d / f"{name}{ext}"
            if candidate.exists() and candidate.is_file():
                return candidate
        # fallback: busca case-insensitive por nome de arquivo (stem)
        for f in d.iterdir():
            if f.is_file() and f.stem.upper() == name.upper():
                return f
    return None


def parse_replacing(clause: str) -> List[Tuple[str, str]]:
    """Extrai os pares (texto-antigo, texto-novo) de uma cláusula REPLACING."""
    pairs: List[Tuple[str, str]] = []
    remaining = clause
    for m in PSEUDO_TEXT_PAIR_RE.finditer(clause):
        old, new = m.group("old").strip(), m.group("new").strip()
        if old:
            pairs.append((old, new))
        remaining = remaining.replace(m.group(0), " ")
    for m in WORD_PAIR_RE.finditer(remaining):
        old, new = m.group("old").strip(), m.group("new").strip()
        if old:
            pairs.append((old, new))
    return pairs


def apply_replacing(text: str, pairs: List[Tuple[str, str]]) -> str:
    """Aplica as substituições REPLACING (case-insensitive, texto mais longo primeiro)."""
    for old, new in sorted(pairs, key=lambda p: -len(p[0])):
        text = re.compile(re.escape(old), re.IGNORECASE).sub(lambda m, n=new: n, text)
    return text


def preprocess_copy(
    text: str,
    search_dirs: List[Path],
    seen: Optional[Set[str]] = None,
    depth: int = 0,
    warnings: Optional[List[str]] = None,
) -> str:
    """Expande recursivamente todas as cláusulas COPY [REPLACING] no texto, retornando o
    copybook 'achatado' (sem nenhum COPY restante), pronto para o parser hierárquico."""
    if seen is None:
        seen = set()
    if warnings is None:
        warnings = []
    if depth > 20:
        warnings.append("Profundidade máxima de COPY aninhado excedida (possível ciclo) — expansão interrompida.")
        return text

    out_lines: List[str] = []
    stmt_lines: List[str] = []

    def flush_non_copy():
        out_lines.extend(stmt_lines)

    for raw in text.splitlines():
        if COMMENT_LINE_RE.match(raw):
            out_lines.append(raw)
            continue
        if not raw.strip():
            out_lines.append(raw)
            continue

        stmt_lines.append(raw)
        joined = " ".join(l.strip() for l in stmt_lines)

        if not joined.endswith("."):
            continue

        if re.match(r"^\s*COPY\s", joined, re.IGNORECASE):
            m = COPY_STMT_RE.match(joined)
            if not m:
                warnings.append(f"Não foi possível interpretar a cláusula: {joined}")
            else:
                name = m.group("name").upper()
                target = find_copybook_file(name, search_dirs)
                if target is None:
                    warnings.append(
                        f"COPY {name} não encontrado nos diretórios de busca "
                        f"({', '.join(str(d) for d in search_dirs)}); campos desse copybook "
                        f"(e possíveis REDEFINES para ele) não puderam ser resolvidos."
                    )
                else:
                    key = str(target.resolve())
                    if key in seen:
                        warnings.append(f"Ciclo de COPY detectado envolvendo {name} ({target}).")
                    else:
                        content = target.read_text(encoding="latin-1", errors="replace")
                        replacing_clause = m.group("replacing")
                        if replacing_clause:
                            pairs = parse_replacing(replacing_clause)
                            content = apply_replacing(content, pairs)
                        expanded = preprocess_copy(content, search_dirs, seen | {key}, depth + 1, warnings)
                        out_lines.append(expanded)
        else:
            flush_non_copy()

        stmt_lines = []

    if stmt_lines:  # sentença sem ponto final ao fim do arquivo — preserva como está
        out_lines.extend(stmt_lines)

    return "\n".join(out_lines)


def parse_copybook(text: str) -> List[Field]:
    """Faz o parse de um copybook e retorna a lista de campos raiz (nível 01)."""
    roots: List[Field] = []
    stack: List[Field] = []
    pending_comment: List[str] = []

    # Junta continuações de linha (definição termina em '.') em uma única "sentença"
    raw_lines = text.splitlines()
    buffer = ""
    statements = []
    for raw in raw_lines:
        if COMMENT_LINE_RE.match(raw):
            comment_text = raw.strip().lstrip("*").strip()
            if comment_text:
                pending_comment.append(comment_text)
            continue
        line = raw.rstrip()
        if not line.strip():
            continue
        buffer += " " + line.strip()
        if buffer.strip().endswith("."):
            statements.append((buffer.strip(), list(pending_comment)))
            buffer = ""
            pending_comment = []

    for stmt, comments in statements:
        m = LEVEL_NAME_RE.match(stmt)
        if not m:
            continue
        level = int(m.group("level"))
        name = m.group("name").upper()

        if level == 66 or level == 88 or level == 77:
            # RENAMES / condition-names / itens independentes: registra como filho informativo
            f = Field(level=level, name=name, comment="; ".join(comments) or None)
            val_m = VALUE_RE.search(stmt)
            if val_m:
                f.value = val_m.group("value").strip().rstrip(".")
            if stack:
                stack[-1].children.append(f)
            continue

        pic_m = PIC_RE.search(stmt)
        occ_m = OCCURS_RE.search(stmt)
        red_m = REDEFINES_RE.search(stmt)
        val_m = VALUE_RE.search(stmt)
        usage_m = COMP_RE.search(stmt)

        f = Field(
            level=level,
            name=name,
            pic=pic_m.group("pic").rstrip(".") if pic_m else None,
            usage=usage_m.group(1).upper() if usage_m else None,
            occurs=(f'{occ_m.group("min")}'
                    + (f' a {occ_m.group("max")}' if occ_m.group("max") else '')
                    ) if occ_m else None,
            redefines=red_m.group("target").upper() if red_m else None,
            value=val_m.group("value").strip().rstrip(".") if val_m else None,
            comment="; ".join(comments) or None,
        )

        # desempilha até achar o pai correto (nível menor)
        while stack and stack[-1].level >= level:
            stack.pop()

        if stack:
            stack[-1].children.append(f)
        else:
            roots.append(f)

        stack.append(f)

    return roots


def compute_field_size(f: Field) -> int:
    """Tamanho em bytes de UMA ocorrência de f (recursivo para grupos)."""
    if f.children:
        # item de grupo: tamanho = soma dos filhos, calculado via compute_offsets
        end = compute_offsets(f.children, f.offset or 0)
        size = end - (f.offset or 0)
    else:
        size = f.elementary_byte_size()
    f.length = size
    return size


def compute_offsets(siblings: List[Field], base_offset: int = 0) -> int:
    """
    Calcula offset/length de cada campo em `siblings`, respeitando cadeias de
    REDEFINES: um item que faz REDEFINES de outro assume o MESMO offset do
    item original e NÃO avança o cursor. O cursor só avança na quantidade do
    MAIOR item da cadeia (original + todos os REDEFINES), quando a cadeia
    termina (ou seja, quando aparece o próximo campo que não redefine nada
    daquela cadeia).

    Retorna o offset final (próxima posição livre) após processar `siblings`.
    """
    cursor = base_offset
    by_name = {}          # nome -> Field, para localizar o alvo de um REDEFINES
    chain_base: Optional[Field] = None
    chain_max_size = 0

    def close_chain():
        nonlocal cursor, chain_base, chain_max_size
        if chain_base is not None:
            cursor = chain_base.offset + chain_max_size
            chain_base = None
            chain_max_size = 0

    for f in siblings:
        # ignora 88 (condition-name) e 66 (RENAMES) no cálculo de offset —
        # eles não ocupam espaço próprio (88) ou são tratados à parte (66)
        if f.level in (88, 66):
            continue

        if f.redefines:
            target = by_name.get(f.redefines.upper())
            if target is None:
                # alvo não encontrado neste nível (ex: REDEFINES de campo em
                # outro grupo/copybook) — não é possível resolver com precisão
                f.redefine_warning = (
                    f"REDEFINES {f.redefines} não encontrado no mesmo nível; "
                    f"offset não pôde ser resolvido com precisão"
                )
                f.offset = cursor
                size = compute_field_size(f)
            else:
                f.offset = target.offset
                size = compute_field_size(f)
                total_size = size * f.occurs_count
                if chain_base is not None and target is chain_base:
                    chain_max_size = max(chain_max_size, total_size)
                else:
                    # redefine "fora de ordem" (não é o item aberto atualmente):
                    # não mexe no cursor principal, apenas registra o campo
                    pass
            by_name.setdefault(f.name, f)
            continue

        # campo normal (não é REDEFINES): fecha qualquer cadeia aberta antes
        close_chain()
        f.offset = cursor
        size = compute_field_size(f)
        chain_base = f
        chain_max_size = size * f.occurs_count
        by_name[f.name] = f

    close_chain()
    return cursor


def render_markdown(copybook_name: str, roots: List[Field], extra_warnings: Optional[List[str]] = None) -> str:
    lines = [f"# Copybook: `{copybook_name}`", ""]
    lines.append(
        "> Página gerada automaticamente pelo `extract_copybook.py` a partir do "
        "código-fonte COBOL. Não editar manualmente — alterações devem ser feitas "
        "no copybook de origem."
    )
    lines.append("")
    lines.append("| Nível | Campo | Offset | Bytes | PIC | Uso | OCCURS | REDEFINES | VALUE | Comentário |")
    lines.append("|---|---|---|---|---|---|---|---|---|---|")

    warnings: List[str] = list(extra_warnings or [])

    def walk(f: Field, depth: int):
        if f.level in (88, 66):
            offset_disp = ""
            bytes_disp = ""
        else:
            offset_disp = str(f.offset) if f.offset is not None else ""
            bytes_disp = str(f.length) if f.length is not None else ""
            if f.occurs and f.length is not None:
                bytes_disp += f" (×{f.occurs_count} = {f.length * f.occurs_count})"

        indent = "&nbsp;&nbsp;" * depth
        name_disp = f"{indent}{f.name}"
        redefines_disp = f.redefines or ""
        if f.redefine_warning:
            redefines_disp += " ⚠️"
            warnings.append(f"- **{f.name}**: {f.redefine_warning}")

        lines.append(
            f"| {f.level:02d} | {name_disp} | {offset_disp} | {bytes_disp} | "
            f"{f.pic or ''} | {f.usage or ''} | {f.occurs or ''} | {redefines_disp} | "
            f"{f.value or ''} | {f.comment or ''} |"
        )
        for c in f.children:
            walk(c, depth + 1)

    for r in roots:
        walk(r, 0)

    if warnings:
        lines.append("")
        lines.append("> ⚠️ **Avisos de geração:**")
        lines.extend(f"- {w}" if not w.startswith("- ") else w for w in warnings)

    lines.append("")
    return "\n".join(lines)


def process_file(src_file: Path, out_dir: Path, search_dirs: List[Path]) -> Tuple[Path, List[str]]:
    text = src_file.read_text(encoding="latin-1", errors="replace")
    warnings: List[str] = []
    expanded_text = preprocess_copy(text, [src_file.parent] + search_dirs, warnings=warnings)
    roots = parse_copybook(expanded_text)
    compute_offsets(roots, base_offset=0)
    md = render_markdown(src_file.stem.upper(), roots, extra_warnings=warnings)
    out_file = out_dir / f"{src_file.stem.lower()}.md"
    out_file.write_text(md, encoding="utf-8")
    return out_file, warnings


def build_index(out_dir: Path, generated: List[Path]) -> None:
    lines = ["# Referência de Copybooks", "", "Copybooks documentados automaticamente:", ""]
    for p in sorted(generated):
        title = p.stem.upper()
        lines.append(f"- [{title}]({p.name})")
    (out_dir / "index.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


def main():
    parser = argparse.ArgumentParser(description="Gera referência Markdown a partir de copybooks COBOL.")
    parser.add_argument("--src", required=True, help="Diretório raiz contendo os copybooks (.cpy/.cbl)")
    parser.add_argument("--out", required=True, help="Diretório de saída (ex: docs/reference/copybooks)")
    parser.add_argument("--ext", nargs="*", default=[".cpy", ".cbl", ".cob"], help="Extensões a processar")
    parser.add_argument(
        "--copy-dirs", nargs="*", default=[],
        help="Diretórios adicionais onde procurar copybooks referenciados via COPY "
             "(além do diretório do próprio arquivo). Ex: --copy-dirs ./copybooks ./copybooks/comuns"
    )
    args = parser.parse_args()

    src_dir = Path(args.src)
    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)
    search_dirs = [Path(d) for d in args.copy_dirs] + [src_dir]

    if not src_dir.exists():
        print(f"Diretório de origem não encontrado: {src_dir}", file=sys.stderr)
        sys.exit(1)

    files = [p for p in src_dir.rglob("*") if p.suffix.lower() in args.ext]
    if not files:
        print(f"Nenhum copybook encontrado em {src_dir} com extensões {args.ext}", file=sys.stderr)
        sys.exit(0)

    generated = []
    total_warnings = 0
    for f in files:
        try:
            out_file, warnings = process_file(f, out_dir, search_dirs)
            generated.append(out_file)
            status = "OK " if not warnings else f"OK ({len(warnings)} aviso(s))"
            total_warnings += len(warnings)
            print(f"{status} {f} -> {out_file}")
        except Exception as e:
            print(f"FALHOU {f}: {e}", file=sys.stderr)

    build_index(out_dir, generated)
    print(f"\n{len(generated)} copybook(s) documentado(s) em {out_dir}"
          + (f" ({total_warnings} aviso(s) no total — ver páginas geradas)" if total_warnings else ""))


if __name__ == "__main__":
    main()
