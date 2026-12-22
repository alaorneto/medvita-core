"""The screen blocks only the Medvita family needs, built on the Skeleton ones (design/tools/pieces.py there)."""

from __future__ import annotations

from components import box, comp_props, icon, shadow
from compose import BLOCKED
from pieces import W, card, slot

# A document already sent to the patient does not offer the action again.
BLOCKED["enviar ao paciente"] = ("enviado*",)


def medvita_pieces(s, lib, icons, parent):
    """Only what the Medvita family needs; built from shared pieces."""

    def add(key, name, build, desc, text=(), flags=None, elevation=False, **props):
        lib[key] = s.single(parent, name, build, desc, text_props=text, bool_props=flags, **props)
        if elevation:
            shadow(s, lib[key], "Sombra/Cartão")

    def strip(main):
        n = s.text(main, "Ana Exemplo", "Texto/Corpo forte", "base/heading", name="Nome")
        a = s.text(main, "42 anos", "Texto/Corpo", "base/body", name="Idade")
        slot(s, main, "Alertas", gap=8, wrap=True, crossGap=6, sizing=("fill", "hug"))
        c = s.text(main, "Retorno hoje 14:00", "Texto/Legenda", "base/secondary", name="Contexto")
        return {"Nome": n, "Idade": a, "Contexto": c, "Mostrar contexto": c}

    add(
        "Faixa da pessoa",
        "Medvita/Faixa do paciente",
        strip,
        "Fixa no topo de toda tela em que se decide sobre um paciente, inclusive selar, emitir e imprimir: nome, idade, "
        "alergias (atenção), uso contínuo (andamento) e o atendimento em curso.",
        ("Nome", "Idade", "Contexto"),
        {"Mostrar contexto": True},
        **card(layout="horizontal", align="center", gap=12, pad=[12, 20, 12, 20], sizing=("fixed", "hug"), width=W),
    )

    def keypad(main):
        display = box(
            s,
            main,
            "Visor",
            fill="base/card",
            stroke="tema/foco",
            stroke_weight=2,
            radius=8,
            main="center",
            sizing=("fill", "fixed"),
            height=72,
        )
        v = s.text(display, "000.000.000-00", "Título/Página", "base/heading", name="Valor")
        grid = box(s, main, "Teclas", gap=12, crossGap=12, wrap=True, sizing=("fill", "hug"))
        for k in ("1", "2", "3", "4", "5", "6", "7", "8", "9", "Limpar", "0", "Apagar"):
            b = box(
                s,
                grid,
                k,
                fill="base/card",
                stroke="base/edge",
                radius=12,
                main="center",
                sizing=("fixed", "fixed"),
                width=128,
                height=72,
            )
            s.text(b, k, "Título/Bloco", "base/heading", name="Tecla")
        return {"Valor": v}

    add(
        "Teclado numérico",
        "Medvita/Teclado numérico",
        keypad,
        "Totem: teclas de 72 px, sem teclado do sistema.",
        ("Valor",),
        **comp_props(layout="vertical", gap=16, sizing=("fixed", "hug"), width=408),
    )

    def ticket(main):
        t = s.text(main, "A012", "Título/Página", "base/heading", name="Senha", fontSize=56, lineHeight=64)
        d = s.text(main, "Sala 2", "Título/Bloco", "tema/marca-tinta", name="Destino")
        return {"Senha": t, "Destino": d}

    add(
        "Chamada",
        "Medvita/Chamada",
        ticket,
        "Painel de chamada: senha e destino, legíveis a 5 m; nunca o nome.",
        ("Senha", "Destino"),
        elevation=True,
        **card(gap=8, pad=32, align="center", sizing=("fixed", "hug"), width=400),
    )

    def current(main):
        s.text(main, "Chamando agora", "Título/Bloco", "tema/marca-tinta", name="Rótulo")
        t = s.text(main, "A012", "Título/Página", "base/heading", name="Senha", fontSize=144, lineHeight=152)
        d = s.text(main, "Sala 2", "Título/Página", "tema/marca-tinta", name="Destino", fontSize=48, lineHeight=56)
        return {"Senha": t, "Destino": d}

    add(
        "Chamada atual",
        "Medvita/Chamada atual",
        current,
        "A chamada da vez no painel da recepção, legível a 5 m; as anteriores ficam menores abaixo.",
        ("Senha", "Destino"),
        elevation=True,
        **card(gap=12, pad=48, align="center", sizing=("fixed", "hug"), width=1248),
    )

    def call(main):
        icon(s, icons, main, "user", 24, "Secundário")
        s.text(main, "Ana Exemplo", "Texto/Corpo forte", "base/heading", name="Pessoa")
        bar = box(s, main, "Controles", gap=12, paddingTop=24)
        for label, kind in (("Microfone", "Secundário"), ("Câmera", "Secundário"), ("Encerrar chamada", "Perigo")):
            s.instance(lib["Botão"], bar, props={"Tipo": kind, "Rótulo": label})
        return {}

    add(
        "Videochamada",
        "Medvita/Videochamada",
        call,
        "Área da chamada de vídeo com os controles à vista.",
        **comp_props(
            fill="base/wash",
            stroke="base/line",
            radius=12,
            layout="vertical",
            gap=8,
            main="center",
            sizing=("fixed", "fixed"),
            width=W,
            height=420,
        ),
    )
