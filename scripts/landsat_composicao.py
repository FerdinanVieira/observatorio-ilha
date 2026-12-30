"""Composição Landsat (Coleção 2, nível 2) da estação seca para um período.

Gera, na grade de 30 m do município: NDVI, MNDWI e temperatura de superfície (°C),
todos como mediana dos pixels limpos (sem nuvem, sombra ou cirro) das cenas do período.

Uso:
    python scripts/landsat_composicao.py --anos 2023-2025 --meses 7-12 --saida dados/proc/landsat_2025
"""
import argparse
from pathlib import Path

import numpy as np
from rasterio.enums import Resampling

import sensoriamento as sr

# bandas por missão: (vermelho, nir, swir1, térmica)
BANDAS = {
    "landsat-4": ("red", "nir08", "swir16", "lwir"),
    "landsat-5": ("red", "nir08", "swir16", "lwir"),
    "landsat-7": ("red", "nir08", "swir16", "lwir"),
    "landsat-8": ("red", "nir08", "swir16", "lwir11"),
    "landsat-9": ("red", "nir08", "swir16", "lwir11"),
}
VERDE = "green"


def mascara_limpa(qa: np.ndarray) -> np.ndarray:
    qa = np.nan_to_num(qa, nan=1).astype("uint16")
    ruim = (qa & (1 << 0)) | (qa & (1 << 1)) | (qa & (1 << 2)) | (qa & (1 << 3)) | (qa & (1 << 4))
    return ruim == 0


def refl(a):  # reflectância de superfície
    return a * 0.0000275 - 0.2


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--setores", type=Path, default=Path("dados/brutos/MA_setores_CD2022.gpkg"))
    p.add_argument("--municipio", default=sr.ILHA, help="códigos IBGE separados por vírgula (padrão: a ilha)")
    p.add_argument("--anos", required=True, help="intervalo, ex.: 2023-2025")
    p.add_argument("--meses", default="7-12", help="meses da estação seca, ex.: 7-12")
    p.add_argument("--nuvem-max", type=float, default=60, help="nuvem máxima da cena (%%)")
    p.add_argument("--max-cenas", type=int, default=25)
    p.add_argument("--sem-termica", action="store_true")
    p.add_argument("--saida", type=Path, required=True)
    a = p.parse_args()

    a0, a1 = map(int, a.anos.split("-"))
    m0, m1 = map(int, a.meses.split("-"))
    grade = sr.grade_do_municipio(a.setores, a.municipio, 30)
    busca = sr.catalogo().search(
        collections=["landsat-c2-l2"], bbox=grade.bbox_wgs84(), datetime=f"{a0}-01-01/{a1}-12-31",
        query={"eo:cloud_cover": {"lt": a.nuvem_max}},
    )
    itens = [i for i in busca.items() if m0 <= i.datetime.month <= m1 and i.properties.get("platform") in BANDAS]
    # Landsat 7 depois de 2003 tem faixas sem dados: usa só se faltar cena de outra missão
    itens.sort(key=lambda i: (i.properties["platform"] == "landsat-7", i.properties["eo:cloud_cover"]))
    itens = itens[: a.max_cenas]
    print(f"{len(itens)} cenas: " + ", ".join(f"{i.properties['platform'][-1]}:{i.datetime:%Y-%m-%d}" for i in itens))
    if not itens:
        raise SystemExit("Nenhuma cena encontrada")

    ndvi, mndwi, lst = [], [], []
    for i in itens:
        r, n, s1, t = BANDAS[i.properties["platform"]]
        qa = sr.ler(i.assets["qa_pixel"].href, grade, Resampling.nearest)
        ok = mascara_limpa(qa) & ~np.isnan(qa)
        if ok.mean() < 0.02:
            continue
        red = refl(sr.ler(i.assets[r].href, grade))
        nir = refl(sr.ler(i.assets[n].href, grade))
        grn = refl(sr.ler(i.assets[VERDE].href, grade))
        sw1 = refl(sr.ler(i.assets[s1].href, grade))
        with np.errstate(divide="ignore", invalid="ignore"):
            v = (nir - red) / (nir + red)
            w = (grn - sw1) / (grn + sw1)
        v[~ok] = np.nan
        w[~ok] = np.nan
        ndvi.append(v.astype("float32"))
        mndwi.append(w.astype("float32"))
        if not a.sem_termica and t in i.assets:
            k = sr.ler(i.assets[t].href, grade) * 0.00341802 + 149.0
            c = k - 273.15
            c[~ok | (c < 5) | (c > 70)] = np.nan
            lst.append(c.astype("float32"))
        print(f"  {i.id}: {ok.mean():.0%} limpo")

    sr.gravar(a.saida / "ndvi.tif", sr.mediana(ndvi), grade)
    sr.gravar(a.saida / "mndwi.tif", sr.mediana(mndwi), grade)
    cont = np.sum(~np.isnan(np.stack(ndvi)), axis=0).astype("uint8")
    sr.gravar(a.saida / "n_obs.tif", cont, grade, dtype="uint8", nodata=0)
    if lst:
        sr.gravar(a.saida / "lst_c.tif", sr.mediana(lst), grade)
    print(f"Gravado em {a.saida} ({len(ndvi)} cenas úteis; pixels sem observação: {(cont == 0).mean():.1%})")


if __name__ == "__main__":
    main()
