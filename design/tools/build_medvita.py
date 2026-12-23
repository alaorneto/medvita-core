"""Build the Medvita design files: medvita.figcraft, medvita-business.figcraft and medvita-nutri.figcraft.

Usage (from the repository root, with figcraft-cli on PATH and a checkout of the
Skeleton repository next to this one):

    py -3 design/tools/build_medvita.py [--skeleton ../skeleton]     # the three files; about 2 minutes
    py -3 design/tools/build_medvita.py --screens                    # reuse the last library; seconds

The Medvita library is not drawn here. This script runs the Skeleton generator
(design/tools/build_screens.py of the Skeleton checkout) with the Medvita theme:
the 12 theme colour tokens, the logo mark from icon.svg and the product name.
Base, states, categories, type, spacing, every component and the screen patterns
come from Skeleton unchanged. What this script adds is only the "Domínio" page:
the few components that serve no product but Medvita, and Medvita's vocabulary
on Skeleton components, the screen blocks of medvita_pieces.py and the rail of
medvita_rails.py. The screens are data, one line per template, in design/telas/core,
business and nutri. Business and Nutri use medvita.figcraft as their library, by a
relative path: keep the three files in the same folder. A component that could serve another product goes to the
Skeleton generator instead (DESIGN.md, "Arquivos de design").

Never edit the .figcraft files by hand: the next build replaces them.
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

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
    ("Sala Azul", "Dra. Fictícia"),
    ("Sala Verde", "Dr. Exemplo"),
    ("Sala Externa", "Nutri. Modelo"),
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


def logo_paths(name: str = "icon.svg") -> list[str]:
    return re.findall(r'<path d="([^"]+)"', (ROOT / name).read_text(encoding="utf-8"))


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
    skeleton = argparse.ArgumentParser(add_help=False)
    skeleton.add_argument(
        "--skeleton",
        type=Path,
        default=ROOT.parent / "skeleton",
        help="checkout of the Skeleton repository (default: next to this one)",
    )
    skeleton.add_argument("--screens", action="store_true", help="reuse the library of the last build")
    args = argparse.ArgumentParser(description=__doc__.splitlines()[0], parents=[skeleton]).parse_args()
    tools = args.skeleton.resolve() / "design/tools"
    if not (tools / "build_screens.py").is_file():
        raise SystemExit(f"Skeleton design generator not found in {tools}: pass --skeleton")
    sys.path.insert(0, str(tools))
    import build_screens  # noqa: E402  (from the Skeleton checkout)
    import components  # noqa: E402
    from medvita_pieces import medvita_pieces  # noqa: E402
    from medvita_rails import MEDVITA_RAILS  # noqa: E402
    from theme import Theme  # noqa: E402

    theme = Theme(
        name="Medvita",
        colors=MEDVITA_COLORS,
        logo_icon="medvita",
        extra_icons={"medvita": logo_paths(), "clinic": logo_paths("med_patients/icons/clinic.svg")},
        description="Sistema de design do Medvita: a base do Skeleton no tema Medvita",
        generator="design/tools/build_medvita.py (Medvita) sobre design/tools/build_screens.py (Skeleton)",
    )

    def product(name: str, folder: str, **extra) -> build_screens.Product:
        return build_screens.Product(
            name=name,
            out=ROOT / f"design/{name}.figcraft",
            screens=ROOT / "design/telas" / folder,
            work=ROOT / "design/tools/.build",
            organization="Clínica Exemplo",
            **{"rails": MEDVITA_RAILS, **extra},
        )

    core = product(
        "medvita",
        "core",
        theme=theme,
        rails=MEDVITA_RAILS,
        extra=lambda s, lib, icons, pages: domain_page(s, lib, icons, pages, components),
        blocks=medvita_pieces,
    )
    # The component gallery needs the same room as a page with a long rail. The default
    # 900 px clips the last entries of Organização and Configuração before publication.
    library = core.work / "medvita-library.figcraft"
    core.work.mkdir(parents=True, exist_ok=True)
    if not args.screens or not library.exists():
        build_screens.build_library.apply_theme(theme)
        build_screens.build_blocks(core, library, core.work / "medvita-keys.json")
    _, nodes = build_screens.read_nodes(library)
    rail = next(node for node in nodes.values() if node.get("name") == "Casco/Trilho da área")
    steps = []
    for context, groups in core.rails.items():
        height = build_screens.rail_height(groups)
        ids = [
            ref
            for ref in rail["children"]
            if nodes[str(ref)]["name"].startswith(f"Contexto={context}, ") and nodes[str(ref)]["height"] < height
        ]
        if ids:
            steps.append({"command": "node.set", "params": {"ids": ids, "props": {"minHeight": height}}})
    if steps:
        build_screens.execute(core, "rails", steps, library, source=library)
    build_screens.build(core, screens_only=True)
    for name in ("business", "nutri"):
        build_screens.build_linked(product(f"medvita-{name}", name), core)


if __name__ == "__main__":
    main()
