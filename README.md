# Observatório da Ilha de Upaon-Açu

A Ilha de Upaon-Açu (MA) — São Luís, São José de Ribamar, Paço do Lumiar e Raposa — vista por satélite, só com dados abertos: perda de manguezal desde 1986, calor urbano e verde por bairro, cruzados com o Censo 2022, e crescimento da área construída desde 1986. Linha de costa e erosão da orla desde 1986, e turbidez das baías de São Marcos e São José (Sentinel-2, 2020–2025).

## Temas prontos

- **Manguezais.** Composições Landsat da estação seca (jul.–dez.) em nove épocas (1986–2025). Regra de classificação (NDVI, MNDWI, distância à água das marés, altura de superfície) calibrada contra a classe de manguezal do ESA WorldCover 2021. Série de área, mapa de perda e ganho, perda por bairro.
- **Calor e verde.** Temperatura de superfície (banda térmica do Landsat 8/9) e NDVI de 2023–2025, médias por setor censitário e por bairro (ponderadas pela população), com renda e arborização das ruas do Censo 2022.

- **Crescimento urbano.** Área construída por época (NDVI e MNDWI calibrados contra a classe "construído" do WorldCover 2021, F1 0,79), época de urbanização de cada pixel, sobre que cobertura a cidade cresceu, e indicadores por município e bairro.

- **Orla.** Linha de maré média por época (frequência de água em dezenas de passagens Landsat, curva de 50%), transectos a cada 100 m e taxa de avanço ou recuo em m/ano; margens de manguezal separadas da orla aberta.
- **Baías.** Turbidez (FNU) pelo algoritmo de Dogliotti et al. (2015) sobre Sentinel-2 L2A, 368 datas de 2020 a 2025: mapas da estação seca e da chuvosa, frequência de água acima de 100 FNU e série mensal em quatro zonas.

## Como reproduzir

```powershell
python -m venv .venv
.\.venv\Scripts\python -m pip install -r requirements.txt
```

Dados de entrada em `dados/brutos/` (ver fontes abaixo): `MA_setores_CD2022.gpkg`, `osm_ilha_pontos.json` e, em `censo/`, os agregados por setor (básico, renda do responsável, entorno — moradores) e dicionários.

```powershell
cd scripts
..\.venv\Scripts\python preparar_malhas.py --setores ..\dados\brutos\MA_setores_CD2022.gpkg --pontos-osm ..\dados\brutos\osm_ilha_pontos.json --saida ..\web\dados
cd ..
.\.venv\Scripts\python scripts\base_fisica.py
.\.venv\Scripts\python scripts\censo_setores.py
# uma composição por época (janela de 3 anos); exemplo:
.\.venv\Scripts\python scripts\landsat_composicao.py --anos 2023-2025 --max-cenas 12 --saida dados\proc\landsat_2025
.\.venv\Scripts\python scripts\manguezal.py calibrar --composicao dados\proc\landsat_2021 --referencia dados\proc\base\worldcover_2021.tif
.\.venv\Scripts\python scripts\processar_tematico.py --anos 1986 1991 1996 2001 2006 2011 2016 2021 2025
.\.venv\Scripts\python scripts\crescimento_urbano.py calibrar
.\.venv\Scripts\python scripts\crescimento_urbano.py processar --anos 1986 1991 1996 2001 2006 2011 2016 2021 2025
# orla: frequência de água por época (todas as marés) e transectos
.\.venv\Scripts\python scripts\agua_mares.py --anos 2023-2025 --saida dados\proc\mares_2025   # idem 1985-1988, 1994-1998, 2004-2008, 2014-2017
.\.venv\Scripts\python scripts\linha_costa.py --epocas 1986:1986.5 1996:1996 2006:2006 2016:2015.5 2025:2024
# baías: um ano por vez (pode rodar em paralelo; --retomar continua de onde parou)
.\.venv\Scripts\python scripts\turbidez.py coletar --anos 2024-2024 --saida dados\proc\turbidez\2024
.\.venv\Scripts\python scripts\turbidez.py processar
python -m http.server 8765 --directory web
```

A ordem importa: processar_tematico.py reescreve os indicadores, então crescimento_urbano.py e linha_costa.py vêm depois dele.

Todos os scripts usam por padrão os quatro municípios da ilha (`--municipio 2111300,2111201,2107506,2109452`).

## Fontes e licenças

- Landsat Coleção 2 nível 2 (USGS/NASA), lido pelo [Microsoft Planetary Computer](https://planetarycomputer.microsoft.com/) — domínio público.
- ESA WorldCover 2020/2021 — CC BY 4.0. Copernicus DEM GLO-30 — licença Copernicus.
- IBGE: malha de setores e agregados do Censo 2022.
- OpenStreetMap — ODbL (nomes de bairro e mapa de fundo).

## Limitações

- Bairros com limites aproximados (o IBGE não tem malha de bairros para os municípios da ilha; fora da capital o nome do bairro leva o município entre parênteses).
- Épocas antigas (Landsat 5/7) não têm referência de manguezal para conferir: a série é estimativa.
- Temperatura de superfície não é temperatura do ar; a passagem do satélite é por volta das 10h.
- A orla usa pixels de 30 m: taxas abaixo de 0,5 m/ano contam como estáveis. O bairro de cada transecto é o mais próximo, o que é grosseiro em ilhas e pontais.
- Turbidez é estimativa de satélite (sem calibração local em campo); a maré e o vento mudam o valor de um dia para o outro.
- Perda de manguezal é indício a apurar, não prova de ilegalidade.

## Publicação

O site está no GitHub Pages, servido do ramo `gh-pages`, que contém só a pasta `web/`. Depois de regerar os dados e fazer commit em `main`:

```powershell
git push origin main
git push origin (git subtree split --prefix web main):refs/heads/gh-pages --force
```

