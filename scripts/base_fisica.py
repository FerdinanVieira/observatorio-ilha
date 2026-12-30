"""Baixa (por janela) as camadas fixas da área: relevo Copernicus DEM 30 m e ESA WorldCover 2020/2021.

Uso:
    python scripts/base_fisica.py --saida dados/proc/base
"""
import argparse
from pathlib import Path

from rasterio.enums import Resampling

import sensoriamento as sr


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--setores", type=Path, default=Path("dados/brutos/MA_setores_CD2022.gpkg"))
    p.add_argument("--municipio", default=sr.ILHA, help="códigos IBGE separados por vírgula (padrão: a ilha)")
    p.add_argument("--saida", type=Path, default=Path("dados/proc/base"))
    a = p.parse_args()

    g30 = sr.grade_do_municipio(a.setores, a.municipio, 30)
    dem = sr.ler_mosaico("cop-dem-glo-30", "data", g30, resampling=Resampling.bilinear)
    sr.gravar(a.saida / "dem.tif", dem, g30)
    print("relevo ok")
    for ano in (2020, 2021):
        wc = sr.ler_mosaico("esa-worldcover", "map", g30, datetime=str(ano), resampling=Resampling.mode)
        sr.gravar(a.saida / f"worldcover_{ano}.tif", wc, g30)
        print(f"worldcover {ano} ok; manguezal (classe 95): {(wc == 95).sum() * 0.09:.0f} ha na grade")


if __name__ == "__main__":
    main()
