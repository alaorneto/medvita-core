# Tema Medvita

Tema da instância trazido pelo `med_patients` (`runtime.instance_themes` do manifesto), no formato do pacote de tema do Skeleton (`docs/appearance.md` e `docs/themes.md` do núcleo). Instalar a suíte não ativa o tema: o administrador da plataforma o ativa em `/platform/appearance/`, na tabela "Temas de apps".

| Arquivo | Origem |
|---|---|
| `images/logo.svg` | `medvita-design/assets/Logos/medvita-logo-horizontal.svg`, sem mudança |
| `images/logo-dark.svg` | O mesmo logo com as cores da versão negativa oficial (`medvita-simbolo-negativo.svg`): hastes `#D0D0D0` e `#9E9E9E`, sobreposição e nome `#FFFFFF` |
| `images/icon.png` | `medvita-design/assets/Favicon/icon-512.png` (512 × 512) |
| `theme.css` | Os tokens de identidade teal (5 tokens) e ajustes de transição alinhados ao `DESIGN.md` v6 (#128, #318, #329) |

No contrato **v6** (`DESIGN.md` e `docs/themes.md` do núcleo), o tema Medvita troca apenas **12 tokens de cor** (7 de marca + 5 de identidade teal), o logo, o ícone e o nome do produto:

- **Marca (7 tokens):** `tokens.brand_color` (`#1273c4`) gera no núcleo toda a escala `--color-cobalt-*` e as variantes de modo escuro com contraste AA, garantindo que uma clínica com cor própria continue vencendo pela ordem do CSS. Por isso o `theme.css` nunca fixa `--color-cobalt-*`, `--color-brand*`, `--color-fg-brand*` nem `--color-focus`.
- **Identidade teal (5 tokens):** `#035258`, `#E8F3F2`, `#C5DEDC`, `#2F8F88` e `#7FC4BE` (escuro `#6CC0B9` / `#0C2A2C`) para avatares, ladrilhos de ícone, blocos concluídos na Linha do dia e séries secundárias — nunca em elementos clicáveis (#318).
- **Fixos na base (Skeleton):** neutros (`#FAFBFD`…`#0F172A` / `#0A0C12`…`#F1F5F9`), os cinco tons de estado (inclusive `Em andamento`, que não acompanha a cor da marca), a paleta categórica de 8 matizes, IBM Plex Sans (`tokens.font = "default"`, sem arquivos de fonte), caixa de frase, raios e forma dos componentes (abas sublinhadas, marca de 3 px no trilho). Regras herdadas de versões anteriores em `theme.css` serão removidas à medida que o núcleo promover os padrões v6 para a base (`alaorneto/skeleton#1275` e `#318`).

Contraste (#124), conferido por `med_patients/tests/test_theme.py` nos dois modos: branco sobre o botão de perigo, texto de perigo no cartão, texto secundário no fundo e texto de atenção no fundo de atenção, todos AA (4,5:1).

A paleta categórica de 8 cores (`--mv-type-blue` … `--mv-type-pink`, convergindo para tokens fixos da base em `alaorneto/skeleton#1275`) pinta apenas o ponto de 8 px ao lado do tipo de atendimento na agenda, sempre acompanhado do nome por escrito.

Para conferir e para gerar o `.zip` (instâncias que preferem enviar o pacote):

```sh
python -m django appearance check-package med_patients/themes/medvita
python -m django appearance build-package med_patients/themes/medvita --output medvita-theme.zip
```

O `version` do `theme.json` acompanha o trem de versão da suíte, escrito pela automação de release como o dos manifestos.
