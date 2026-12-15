# Dados de referência do prontuário

As tabelas desta pasta vêm com a instalação (#353, #377): depois de cada `migrate`, o `med_records` carrega a que ainda não está no banco, pelos mesmos comandos que um operador usaria (`load_icd10`, `load_tuss`, `load_loinc`, `load_lab_catalog`). Uma tabela já carregada fica como está. Para manter tabelas próprias, defina `MED_RECORDS_REFERENCE_DATA=off` no ambiente ([guia de implantação](../../docs/deployment-guide.md)).

## `cid10_datasus.csv`: CID-10 do DATASUS

- **Origem:** Ministério da Saúde, DATASUS, "CID-10 — Classificação Estatística Internacional de Doenças e Problemas Relacionados à Saúde", versão 2008, arquivo `CID10CSV.zip` (`http://www2.datasus.gov.br/cid10/V2008/downloads/CID10CSV.zip`), tabelas `CID-10-CATEGORIAS.CSV` e `CID-10-SUBCATEGORIAS.CSV`.
- **Conversão:** `py -3 -I tools/refdata_icd10.py <CID10CSV.zip>` guarda o código (subcategorias com ponto, `A00.0`) e a descrição completa, ordenados por código, em `code;description` (UTF-8).
- **Arquivo desta pasta:** gerado em 2026-12-14 do `CID10CSV.zip` baixado nesse dia (306.066 bytes, SHA-256 `84f23809275575f751255048064bbb244b0de33fd5987ab98df0f98e5f5d2c95`): 14.233 códigos, entre categorias e subcategorias.
- **Licença:** a tradução brasileira é distribuída pelo DATASUS para uso no SUS e na saúde suplementar, sem cobrança; a classificação é da Organização Mundial da Saúde.

## `tuss_22_laboratorio.csv`: exames laboratoriais da TUSS, versão `202611`

- **Origem:** Agência Nacional de Saúde Suplementar (ANS), Padrão TISS, componente "Representação de Conceitos em Saúde", versão 202611 (`Padrao_TISS_Representacao_de_Conceitos_em_Saude_202611.zip`), tabela 22 "Procedimentos e eventos em saúde", grupo 4.03 (Medicina laboratorial, códigos `403xxxxx`), só os termos sem data de fim de vigência.
- **Conversão:** `py -3 -I tools/refdata_tuss.py <pacote.zip> 202611` lê a planilha só com a biblioteca padrão e grava `code;term` (UTF-8). A versão fica em `reference_data.TUSS_VERSION`.
- **Licença:** terminologia pública da ANS, de uso obrigatório na troca de informações da saúde suplementar (Resolução Normativa do Padrão TISS).
- **Uso:** o pedido de exames oferece estes exames ao lado dos marcadores do catálogo; o item leva o código e o termo ("… (TUSS 40304361)"). O resultado continua lançado por marcador.


## `loinc_laboratorio.csv`: termos de laboratório do LOINC, versão `2.83` (#377)

This material contains content from LOINC (http://loinc.org). LOINC is copyright © Regenstrief Institute, Inc. and the Logical Observation Identifiers Names and Codes (LOINC) Committee and is available at no cost under the license at http://loinc.org/license. LOINC® is a registered United States trademark of Regenstrief Institute, Inc.

- **Origem:** Regenstrief Institute, pacote completo `Loinc_2.83.zip` (download com login em loinc.org), tabela `LoincTable/Loinc.csv` e variante linguística do português do Brasil `AccessoryFiles/LinguisticVariants/ptBR11LinguisticVariant.csv`, produzida pelo HL7 Brazil Institute. Arquivo recebido em 2026-12-15: 92.815.327 bytes, SHA-256 `077a0718e87d8309ffe3a673f75b836a8e783dc36a646413ef97c71c12eab27e`.
- **Conversão:** `py -3 -I tools/refdata_loinc.py <Loinc_2.83.zip>` guarda os termos de laboratório (`CLASSTYPE=1`) ativos (`STATUS=ACTIVE`) cujas cinco partes obrigatórias existem em pt-BR, mais todo código citado em `lab_catalog_v1.csv`: 38.898 termos. Para cada um, da tabela: código, `LONG_COMMON_NAME`, `SHORTNAME` e `CLASS`; da variante: as seis partes (`COMPONENT`, `PROPERTY`, `TIME_ASPCT`, `SYSTEM`, `SCALE_TYP`, `METHOD_TYP`). Os campos são copiados sem alteração (o CSV põe entre aspas o que tem `;` ou quebra de linha). Ficam de fora os termos com aviso de terceiros (`EXTERNAL_COPYRIGHT_NOTICE`, 10 na 2.83), para que só o aviso do LOINC valha.
- **Nome exibido:** o nome completamente especificado da variante pt-BR, as partes separadas por `:` (`Glicose:MCnc:Pt:Sor/Plas:Qn`), um dos nomes oficiais que a licença aceita "from the LOINC Table, LOINC Table Core, or the LOINC Linguistic Variants File". A variante 2.83 não traz nome longo em português, e nenhum nome é traduzido aqui: a seção 12 da licença exige aviso prévio à Regenstrief para traduzir. Sem as partes em pt-BR, o nome exibido é o `LONG_COMMON_NAME`. Um código LOINC só aparece na interface junto do nome.
- **Licença:** [LOINC License](https://loinc.org/license), versão 5.8 (`LoincLicense_5.8.txt` do pacote): uso, cópia e distribuição gratuitos, inclusive comerciais, com o aviso acima, que também está em [`LOINC_short_license.txt`](LOINC_short_license.txt) e na página **Configurações › Prontuário › Bases de referência**.
- **Carga:** `load_loinc` com `--version 2.83`; uma versão nova acrescenta os termos novos e atualiza os que mudaram, e nunca apaga um termo.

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
