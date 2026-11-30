# Dados de referência do prontuário

## `lab_catalog_v1.csv`: catálogo de exames de referência, versão `v1` (#186)

Marcadores laboratoriais mais pedidos no consultório, com unidade, casas decimais, categoria, código LOINC (quando a correspondência é inequívoca), faixas de referência e painéis pré-definidos. O operador carrega o arquivo na tabela global do prontuário:

```bash
python -m django load_lab_catalog med_records/refdata/lab_catalog_v1.csv --version v1            # só valida
python -m django load_lab_catalog med_records/refdata/lab_catalog_v1.csv --version v1 --confirm  # grava
```

### O que as faixas são, e o que não são

- São **valores de referência genéricos de adultos** (18 anos ou mais, `age_min_months=216`), tirados de diretrizes brasileiras e internacionais quando existem (diabetes, perfil lipídico, vitamina D, tireoide na gestação, anemia na gestação, proteína C reativa) e, nos demais marcadores, de intervalos de laboratório usuais para métodos automatizados. A coluna `source` de cada faixa diz de onde vem.
- **Não substituem a faixa do laboratório que fez o exame.** Intervalos de referência dependem do método, do equipamento e da população. A clínica cadastra as faixas do laboratório que usa no arquivo clínico (faixas do laboratório, `ArchiveLabRange`), e uma faixa ativa do laboratório vence a do catálogo para o mesmo marcador.
- Valores de meta terapêutica que dependem do risco do paciente (LDL, não HDL) aparecem com a faixa do menor risco e o rótulo diz que a meta depende do risco. Marcadores cuja faixa muda com a fase do ciclo (estradiol) trazem só a faixa indicada no rótulo.
- Não há faixas pediátricas nesta versão: para menores de 18 anos, o serviço devolve "sem faixa" (`None`) a menos que a clínica cadastre a faixa do laboratório.
- O LOINC fica vazio quando a correspondência com o código não é inequívoca (insulina, LDL, VLDL, não HDL, ureia, vitamina D, zinco, cortisol). Confira os códigos no LOINC antes de usá-los em integração.

**Revisão clínica:** as faixas desta versão precisam ser revisadas por um médico antes de ir para a `main`; a revisão é registrada no PR. Uma correção depois da carga é uma versão nova do arquivo (`lab_catalog_v2.csv`, `--version v2`): o comando nunca altera uma versão já carregada.

### Formato

CSV em UTF-8, separado por `;`, com a linha de cabeçalho abaixo (colunas em qualquer ordem). Linhas vazias e linhas cuja primeira célula começa com `#` são ignoradas. Cada linha é um marcador, uma faixa ou um painel (`kind`):

| Coluna | `marker` | `range` | `panel` |
|---|---|---|---|
| `code` | código do marcador (`a-z`, `0-9`, `_`, até 40) | código do marcador da faixa | código do painel |
| `name` | nome exibido (até 120) | — | nome exibido |
| `unit` | unidade (até 20) | — | — |
| `decimals` | casas decimais do resultado (0 a 4) | — | — |
| `category` | `glucose`, `lipids`, `liver`, `kidney`, `blood_count`, `iron`, `vitamins`, `minerals`, `thyroid`, `hormones`, `inflammation`, `proteins` ou `other` | — | — |
| `loinc` | código LOINC (`2093-3`) ou vazio | — | — |
| `sex` | — | `female`, `male` ou `any` | — |
| `age_min_months`, `age_max_months` | — | idade em meses no intervalo `[mínimo, máximo)`; vazio é aberto | — |
| `pregnancy` | — | `none` (fora da gestação), `t1`, `t2`, `t3` ou `any` (qualquer situação) | — |
| `low`, `high` | — | limites com ponto decimal (até 4 casas); vazio é aberto, ao menos um | — |
| `label` | — | rótulo da faixa (até 120) | — |
| `source` | — | fonte dos valores (obrigatória, até 200) | — |
| `markers` | — | — | códigos dos marcadores, em ordem, separados por `\|` |

O arquivo inteiro é validado antes de gravar. A carga é recusada, com o número da linha, para: marcador ou painel repetido; faixa de marcador que não está no arquivo; faixa repetida (mesmo marcador, sexo, idades e gestação); sexo, gestação ou categoria desconhecidos; gestação no sexo masculino; `low` maior que `high`; faixa sem limite; idade mínima não menor que a máxima; painel sem marcador, com marcador repetido ou fora do arquivo.
