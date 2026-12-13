"""Build design/medvita.figcraft: the Skeleton design system in the Medvita theme.

Usage (from the repository root, with figcraft-cli on PATH and a checkout of the
Skeleton repository next to this one):

    py -3 design/tools/build_medvita.py [--skeleton ../skeleton]

The Medvita file is not drawn here. This script runs the Skeleton generator
(design/tools/build_library.py of the Skeleton checkout) with the Medvita theme:
the 12 theme colour tokens, the logo mark from icon.svg and the product name.
Base, states, categories, type, spacing, every component and the screen patterns
come from Skeleton unchanged. What this script adds is only the "Domínio" page:
the few components that serve no product but Medvita, and Medvita's vocabulary
on Skeleton components. A component that could serve another product goes to the
Skeleton generator instead (DESIGN.md, "Arquivos de design").

Never edit medvita.figcraft by hand: the next build replaces it.
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "design/medvita.figcraft"
SCRIPT = ROOT / "design/tools/.build/medvita.json"

# The 12 theme tokens of docs/themes.md (Skeleton), Medvita values: (light, dark).
MEDVITA_COLORS = {
    "tema/marca": ("#1273C4", "#1273C4"),
    "tema/marca-hover": ("#0F5EA1", "#0F5EA1"),
    "tema/link": ("#0F5EA1", "#418FD0"),
    "tema/marca-tinta": ("#0C4C81", "#7AB1DE"),
    "tema/marca-névoa": ("#F3F8FC", "#0E2237"),
    "tema/marca-névoa-linha": ("#C9DEF0", "#1B3A5C"),
    "tema/foco": ("#1273C4", "#5EA0D7"),
    "tema/identidade": ("#035258", "#6CC0B9"),
    "tema/identidade-névoa": ("#E8F3F2", "#0C2A2C"),
    "tema/identidade-linha": ("#C5DEDC", "#16494A"),
    "tema/identidade-média": ("#2F8F88", "#3D9C95"),
    "tema/identidade-suave": ("#7FC4BE", "#2A6F6B"),
}

# Medvita words for the generic Skeleton day schedule (Agenda/Linha do dia).
DAY_WORDS = (
    ("Sala Azul", "Dr. Exemplo"),
    ("Sala Verde", "Dra. Demonstração"),
    ("Sala Externa", "Dra. Fictícia"),
    ("· térreo", "· sala 1"),
    ("· 1º andar", "· sala 2"),
    ("· anexo", "· sala 3"),
    ("Concluído", "Concluída"),
    ("Em andamento", "Em atendimento"),
    ("Reservado", "Agendada"),
    ("Indisponível", "Sem expediente"),
)
SITUATIONS = (
    (
        "Agenda",
        (
            ("Neutro", "Agendada"),
            ("Feito", "Confirmada"),
            ("Atenção", "Aguardando"),
            ("Em andamento", "Em atendimento"),
            ("Feito", "Concluída"),
            ("Falha", "Faltou"),
            ("Neutro", "Cancelada"),
        ),
    ),
    ("Prontuário", (("Neutro", "Rascunho"), ("Em andamento", "Pronto para assinar"), ("Feito", "Assinado"))),
    (
        "Financeiro",
        (
            ("Atenção", "Em aberto"),
            ("Atenção", "Paga em parte"),
            ("Feito", "Paga"),
            ("Atenção", "Vence hoje"),
            ("Falha", "Vencida"),
        ),
    ),
)
APPOINTMENT_TYPES = (
    ("blue", "Consulta"),
    ("green", "Retorno"),
    ("amber", "Encaixe"),
    ("red", "Procedimento"),
    ("purple", "Avaliação"),
    ("teal", "Teleconsulta"),
    ("gray", "Sem tipo"),
    ("pink", "Pré-natal"),
)


def logo_paths() -> list[str]:
    return re.findall(r'<path d="([^"]+)"', (ROOT / "icon.svg").read_text(encoding="utf-8"))


def domain_page(s, lib, icons, pages, components) -> None:
    """The "Domínio" page: Medvita's own components and its words on Skeleton components."""
    box, comp_props, section = components.box, components.comp_props, components.section
    page = s.cmd("page.add", {"name": "Domínio"}, keep=True)
    s.cmd("page.select", {"id": page})
    root = s.frame(
        None,
        "Domínio",
        x=0,
        y=0,
        layout="vertical",
        gap=96,
        padding=80,
        crossAlign="min",
        sizingH="hug",
        sizingV="hug",
        fill=components.var("base/ground"),
    )
    head = box(s, root, "Cabeçalho", layout="vertical", gap=8, align="min")
    s.text(head, "Componentes de domínio", "Título/Página", "base/heading", name="Título")
    s.text(
        head,
        "O que só uma clínica precisa. Cada peça é feita de componentes do Skeleton; nenhuma traz cor, "
        "raio ou tipo novo.",
        "Texto/Descrição",
        "base/secondary",
        name="Descrição",
        width=900,
        textAutoResize="height",
    )

    strip_section = section(
        s,
        root,
        "Faixa do paciente",
        "No prontuário, idade e alertas nunca saem da tela: "
        "marcadores no tom atenção (alergias) e andamento (uso contínuo).",
    )

    def strip(main):
        age = s.text(main, "69 anos", "Texto/Corpo forte", "base/heading", name="Idade")
        for tone, label in (
            ("Atenção", "Alergia: Dipirona"),
            ("Atenção", "Alergia: Látex"),
            ("Em andamento", "Losartana 50 mg"),
        ):
            s.instance(lib["Marcador"], main, name="Alerta", props={"Tom": tone, "Rótulo": label})
        last = s.text(
            main,
            "Último atendimento: 18/11/2026 · PA 132/84",
            "Texto/Legenda",
            "base/secondary",
            name="Último atendimento",
        )
        s.frame(main, "Espaço", sizingH="fill", height=1)
        next_one = s.text(
            main, "Retorno · Dra. Demonstração · 09:31", "Texto/Legenda", "base/secondary", name="Atendimento atual"
        )
        return {"Idade": age, "Último atendimento": last, "Atendimento atual": next_one}

    s.single(
        strip_section,
        "Medvita/Faixa do paciente",
        strip,
        text_props=["Idade", "Último atendimento", "Atendimento atual"],
        description="Faixa fixa no topo do prontuário: idade, alergias e uso contínuo (Marcador do Skeleton) "
        "e o atendimento em curso. Sem nome nem documento: a faixa aparece em telas de atendimento.",
        **comp_props(
            fill="base/card",
            stroke="base/line",
            radius=12,
            gap=12,
            pad=[14, 20, 14, 20],
            sizing=("fixed", "hug"),
            width=1184,
        ),
    )

    day = section(
        s,
        root,
        "Linha do dia",
        "Agenda/Linha do dia do Skeleton com as palavras da recepção: um recurso "
        "por profissional, recolhida por padrão.",
    )
    s.instance(lib["Linha do dia"], day, props={"Estado": "Recolhida"})
    s.instance(lib["Linha do dia"], day, props={"Estado": "Aberta"})

    words = section(
        s,
        root,
        "Vocabulário de situações",
        "As palavras são do Medvita; o tom é sempre um dos cinco "
        "da base. Duas situações no mesmo tom pedem a mesma atitude de quem lê.",
    )
    table = box(
        s,
        words,
        "Situações",
        fill="base/card",
        stroke="base/line",
        radius=12,
        layout="vertical",
        align="min",
        sizing=("fixed", "hug"),
        width=1184,
    )
    for i, (area, items) in enumerate(SITUATIONS):
        row = box(
            s,
            table,
            area,
            gap=8,
            pad=[12, 20, 12, 20],
            sizing=("fill", "hug"),
            stroke="base/line" if i else None,
            **(
                {"strokeTopWeight": 1, "strokeBottomWeight": 0, "strokeLeftWeight": 0, "strokeRightWeight": 0}
                if i
                else {}
            ),
        )
        s.text(row, area, "Texto/Corpo forte", "base/heading", name="Área", width=160, textAutoResize="height")
        for tone, label in items:
            s.instance(lib["Pílula de estado"], row, name=label, props={"Tom": tone, "Rótulo": label})

    kinds = section(
        s,
        root,
        "Tipos de consulta e horários",
        "Tipos: a Categoria do Skeleton com significado clínico. "
        "Horários: o Horário do Skeleton, marca só no escolhido.",
    )
    grid = box(s, kinds, "Tipos", gap=24, crossGap=12, wrap=True, align="min", sizing=("fixed", "hug"), width=560)
    for color, label in APPOINTMENT_TYPES:
        s.instance(
            lib["Categoria"], grid, name=label, props={"Cor": color, "Rótulo": label}, sizingH="fixed", width=116
        )
    slots = box(s, kinds, "Horários", gap=8)
    for hour, state in (
        ("11:30", "Livre"),
        ("12:00", "Livre"),
        ("14:00", "Escolhido"),
        ("14:30", "Livre"),
        ("15:00", "Ocupado"),
    ):
        s.instance(lib["Horário"], slots, name=hour, props={"Estado": state, "Hora": hour})

    dark = section(s, root, "No modo escuro", "As mesmas peças com o modo Escuro da coleção Cores.")
    holder = box(s, dark, "Escuro", fill="base/ground", layout="vertical", gap=16, pad=24, align="min", radius=12)
    s.mode(holder, "Cores", "Escuro")
    s.instance(lib["Linha do dia"], holder, props={"Estado": "Aberta"})

    for old, new in DAY_WORDS:
        s.cmd("edit.findReplace", {"find": old, "replace": new, "select": False})


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--skeleton",
        type=Path,
        default=ROOT.parent / "skeleton",
        help="checkout of the Skeleton repository (default: next to this one)",
    )
    args = parser.parse_args()
    tools = args.skeleton.resolve() / "design/tools"
    if not (tools / "build_library.py").is_file():
        raise SystemExit(f"Skeleton design generator not found in {tools}: pass --skeleton")
    sys.path.insert(0, str(tools))
    import build_library  # noqa: E402  (from the Skeleton checkout)
    import components  # noqa: E402
    from theme import Theme  # noqa: E402

    theme = Theme(
        name="Medvita",
        colors=MEDVITA_COLORS,
        logo_icon="medvita",
        extra_icons={"medvita": logo_paths()},
        description="Sistema de design do Medvita: a base do Skeleton no tema Medvita",
        generator="design/tools/build_medvita.py (Medvita) sobre design/tools/build_library.py (Skeleton)",
    )
    build_library.build(
        theme, out=OUT, script=SCRIPT, extra=lambda s, lib, icons, pages: domain_page(s, lib, icons, pages, components)
    )


if __name__ == "__main__":
    main()
