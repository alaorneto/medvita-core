# Landing page do Medvita

A página que quem abre o endereço da instância vê antes de entrar, no formato de landing page do Skeleton (`docs/landing-pages.md` do núcleo) e trazida pelo `med_patients` (`runtime.landing_pages`). Instalar a suíte não a publica: veja "Landing page e contratação" em `docs/deployment-guide.md`. As decisões visuais estão no `DESIGN.md`.

| Arquivo | Origem |
|---|---|
| `index.html`, `css/medvita.css`, `js/medvita.js` | Escritos aqui, sem biblioteca de terceiros |
| `img/logo-dark.svg` | Cópia de `themes/medvita/images/logo-dark.svg` |
| `fonts/ibm-plex-sans.woff2` | IBM Plex Sans Variable, latim, do `@fontsource-variable/ibm-plex-sans` 5.3.1 que o núcleo distribui; licença em `LICENSES/ibm-plex-sans.txt` |

A página leva cópias do logo e da fonte porque o núcleo só entrega a ela os arquivos do próprio pacote.

- **Planos:** nome, preço e limites vêm do catálogo (campos `core`, `business` e `nutri`). Nunca escreva preço no HTML.
- **Funcionalidades:** cite só o que existe no Core, no Business e no Nutri.
- **Prato da seção Nutri:** valores por 100 g da TACO, 4ª edição, iguais aos de `med_foods/refdata/taco_4ed.csv` do Medvita Nutri. A soma escrita no HTML é a do prato inicial, para quem está sem script.

Para conferir e montar o `.zip`:

```sh
python -m django appearance landing-check med_patients/landings/medvita
python -m django appearance landing-build med_patients/landings/medvita --output medvita-landing.zip
```

O `version` do `landing.json` acompanha o trem de versão da suíte, escrito pela automação de release.
