"""The Medvita rails: areas by subject, never by suite. Each role sees only what it uses (permission filters it)."""

START = (None, (("Início", "home"),))
MEDVITA_ORG = (
    START,
    (
        "Atendimento",
        (
            ("Agenda", "calendar"),
            ("Pacientes", "users"),
            ("Prontuário", "document"),
            ("Pré-consulta", "clipboard-check"),
            ("Nutrição", "book-open"),
            ("Mensagens", "envelope"),
            ("Assistente", "bolt"),
            ("Interoperabilidade", "share"),
        ),
    ),
    (
        "Financeiro",
        (
            ("Financeiro", "credit-card"),
            ("Notas e recibos", "document-search"),
            ("Pacotes", "rectangle-stack"),
            ("Repasse", "user-group"),
        ),
    ),
    (
        "Gestão",
        (("Indicadores", "chart-bar"), ("Estoque", "archive"), ("Equipamentos", "computer"), ("Convênios", "shield")),
    ),
)
PHYSICIAN = (
    START,
    ("Atendimento", (("Agenda", "calendar"), ("Pacientes", "users"), ("Prontuário", "document", 3))),
    ("Meu trabalho", (("Mensagens", "envelope", 1), ("Meu repasse", "user-group"))),
)
NUTRITIONIST = (
    START,
    (
        "Atendimento",
        (("Agenda", "calendar"), ("Pacientes", "users"), ("Prontuário", "document"), ("Nutrição", "book-open")),
    ),
    ("Meu trabalho", (("Mensagens", "envelope", 1), ("Meu repasse", "user-group"))),
)
RECEPTION = (
    START,
    (
        "Atendimento",
        (
            ("Agenda", "calendar"),
            ("Pacientes", "users"),
            ("Mensagens", "envelope", 2),
            ("Pré-consulta", "clipboard-check"),
        ),
    ),
    ("Balcão", (("Financeiro", "credit-card"), ("Pacotes", "rectangle-stack"), ("Estoque", "archive"))),
)
FINANCE = (
    START,
    (
        "Financeiro",
        (
            ("Financeiro", "credit-card", 3),
            ("Notas e recibos", "document-search", 1),
            ("Pacotes", "rectangle-stack"),
            ("Repasse", "user-group"),
        ),
    ),
    ("Gestão", (("Indicadores", "chart-bar"), ("Estoque", "archive"), ("Pacientes", "users"))),
)
MEDVITA_SETTINGS = (
    (None, (("Visão geral", "grid"), ("Você", "user"))),
    (
        "Medvita",
        (
            ("Dados da clínica", "clinic"),
            ("Agenda", "calendar"),
            ("Prontuário", "document"),
            ("Financeiro e notas", "credit-card"),
            ("Mensagens e portal", "envelope"),
            ("Nutrição", "book-open"),
            ("Equipamentos e estoque", "archive"),
        ),
    ),
    (
        "Pessoas e acesso",
        (("Pessoas", "users"), ("Grupos", "user-group"), ("Papéis e permissões", "key"), ("Segurança", "shield")),
    ),
    ("Organização", (("Geral", "settings"), ("Comunicação", "bell"), ("Plano e consumo", "ticket"))),
    (
        "Avançado",
        (("Aplicativos", "cube"), ("Fluxos", "share"), ("Dados e histórico", "table"), ("Integrações", "bolt")),
    ),
)
MEDVITA_RAILS = {
    "Organização": MEDVITA_ORG,
    "Organização · Médico": PHYSICIAN,
    "Organização · Nutricionista": NUTRITIONIST,
    "Organização · Recepção": RECEPTION,
    "Organização · Financeiro": FINANCE,
    "Configuração": MEDVITA_SETTINGS,
}
