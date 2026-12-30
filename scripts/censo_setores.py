"""Extrai do Censo 2022 (agregados por setor) as variáveis usadas no mapa, para um município.

Saída (CSV por setor): população, domicílios, renda média e mediana do responsável,
e percentual de moradores em quadras sem árvores (entorno dos domicílios).

Uso:
    python scripts/censo_setores.py --pasta dados/brutos/censo --saida dados/proc/censo_setores.csv
"""
import argparse
import zipfile
from pathlib import Path

import pandas as pd


def ler_zip(caminho: Path, colunas: list[str], chave: str, municipio: str) -> pd.DataFrame:
    with zipfile.ZipFile(caminho) as z:
        with z.open(z.namelist()[0]) as f:
            df = pd.read_csv(f, sep=";", dtype=str, encoding="latin-1", usecols=[chave] + colunas)
    df = df.rename(columns={chave: "CD_SETOR"})
    df = df[df["CD_SETOR"].str.startswith(tuple(c.strip() for c in municipio.split(",")))]
    for c in colunas:
        df[c] = pd.to_numeric(df[c].str.replace(",", ".", regex=False).replace({"X": None, ".": None}), errors="coerce")
    return df


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--pasta", type=Path, default=Path("dados/brutos/censo"))
    p.add_argument("--municipio", default="2111300,2111201,2107506,2109452", help="códigos IBGE separados por vírgula (padrão: a ilha)")
    p.add_argument("--saida", type=Path, default=Path("dados/proc/censo_setores.csv"))
    a = p.parse_args()

    bas = ler_zip(next(a.pasta.glob("Agregados_por_setores_basico_BR*.zip")), ["v0001", "v0002", "v0007"], "CD_SETOR", a.municipio)
    ren = ler_zip(next(a.pasta.glob("Agregados_por_setores_renda_responsavel_BR*csv.zip")), ["V06004", "V06006"], "CD_SETOR", a.municipio)
    ent = ler_zip(next(a.pasta.glob("Agregados_por_setores_entorno_moradores_BR*.zip")), ["V05200", "V05230", "V05233"], "CD_setor", a.municipio)

    df = bas.merge(ren, on="CD_SETOR", how="left").merge(ent, on="CD_SETOR", how="left")
    df = df.rename(columns={"v0001": "pop", "v0002": "domicilios", "v0007": "dom_ocupados",
                            "V06004": "renda_media", "V06006": "renda_mediana"})
    df["pct_sem_arvore"] = (100 * df["V05230"] / df["V05200"]).round(1)
    df["pct_5mais_arvores"] = (100 * df["V05233"] / df["V05200"]).round(1)
    df = df.drop(columns=["V05200", "V05230", "V05233"])
    a.saida.parent.mkdir(parents=True, exist_ok=True)
    df.to_csv(a.saida, index=False)
    print(f"{a.saida}: {len(df)} setores; população {df['pop'].sum():,.0f}; "
          f"com renda {df['renda_media'].notna().sum()}; com entorno {df['pct_sem_arvore'].notna().sum()}")


if __name__ == "__main__":
    main()
