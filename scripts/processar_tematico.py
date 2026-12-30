"""Gera os produtos de manguezal e calor para o mapa web, a partir das composições Landsat.

Entradas: dados/proc/landsat_<ano>/ (ndvi, mndwi, lst_c), limiares calibrados, setores do IBGE,
indicadores do Censo. Saídas em web/dados e web/camadas:
- tematico.json: área de manguezal na ilha por época, resumo por município e camadas
- camadas/*.png + camadas.json: imagens para sobrepor ao mapa (EPSG:4326)
- indicadores_setores.json e indicadores_bairros.json: calor, verde, manguezal e Censo

Uso:
    python scripts/processar_tematico.py --anos 1986 1991 1996 2001 2006 2011 2016 2021 2025
"""
import argparse
import json
from pathlib import Path

import geopandas as gpd
import numpy as np
import pandas as pd
import rasterio

import sensoriamento as sr
from PIL import Image
from rasterio import features
from rasterio.warp import Resampling, calculate_default_transform, reproject

import manguezal as mg

CRS = "EPSG:31983"


def ler(c):
    with rasterio.open(c) as s:
        return s.read(1).astype("float32"), s.profile


def para_png(arr, perfil, cores, destino: Path, nodata_mask):
    """arr: índices de classe (uint8, 0 = transparente) ou RGBA já pronto. Reprojeta para 4326."""
    t, w, h = calculate_default_transform(CRS, "EPSG:4326", perfil["width"], perfil["height"],
                                          *rasterio.transform.array_bounds(perfil["height"], perfil["width"], perfil["transform"]))
    out = np.zeros((h, w), dtype="uint8")
    src = arr.copy()
    src[nodata_mask] = 0
    reproject(src, out, src_transform=perfil["transform"], src_crs=CRS, dst_transform=t, dst_crs="EPSG:4326",
              resampling=Resampling.nearest)
    rgba = np.zeros((h, w, 4), dtype="uint8")
    for k, cor in cores.items():
        rgba[out == k] = cor
    destino.parent.mkdir(parents=True, exist_ok=True)
    Image.fromarray(rgba, "RGBA").save(destino, optimize=True)
    oeste, norte = t.c, t.f
    leste, sul = oeste + w * t.a, norte + h * t.e
    return [[round(sul, 6), round(oeste, 6)], [round(norte, 6), round(leste, 6)]]


def rampa(valores, vmin, vmax, paleta):
    """Classifica valores contínuos em len(paleta) faixas (1..n); 0 = sem dado."""
    n = len(paleta)
    v = np.nan_to_num(valores, nan=vmin)
    idx = np.clip(((v - vmin) / (vmax - vmin) * n).astype("int32") + 1, 1, n)
    idx[np.isnan(valores)] = 0
    return idx.astype("uint8"), {i + 1: c for i, c in enumerate(paleta)}


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--anos", nargs="+", type=int, required=True)
    p.add_argument("--proc", type=Path, default=Path("dados/proc"))
    p.add_argument("--setores", type=Path, default=Path("dados/brutos/MA_setores_CD2022.gpkg"))
    p.add_argument("--municipio", default=sr.ILHA, help="códigos IBGE separados por vírgula (padrão: a ilha)")
    p.add_argument("--web", type=Path, default=Path("web"))
    p.add_argument("--referencia", type=int, default=2021, help="época usada na calibração e na normalização")
    a = p.parse_args()

    lim = json.loads((a.proc / "limiares_manguezal.json").read_text(encoding="utf-8"))
    dem, perfil = ler(a.proc / "base/dem.tif")
    res = perfil["transform"].a
    ha = res * res / 1e4

    # máscara da ilha (municípios escolhidos) e índice de setor por pixel
    setores = gpd.read_file(a.setores, where=sr.filtro_mun(a.municipio)).to_crs(CRS).reset_index(drop=True)
    idx_setor = features.rasterize(((g, i + 1) for i, g in enumerate(setores.geometry)), out_shape=dem.shape,
                                   transform=perfil["transform"], fill=0, dtype="int32")
    municipio = idx_setor > 0

    # manguezal por época
    mapas, serie, normas = {}, [], {}
    ref_ndvi, _ = ler(a.proc / f"landsat_{a.referencia}/ndvi.tif")
    ref_mndwi, _ = ler(a.proc / f"landsat_{a.referencia}/mndwi.tif")
    for ano in a.anos:
        ndvi, _ = ler(a.proc / f"landsat_{ano}/ndvi.tif")
        mndwi, _ = ler(a.proc / f"landsat_{ano}/mndwi.tif")
        if ano != a.referencia:
            ndvi, n1 = mg.normalizar(ndvi, ref_ndvi)
            mndwi, n2 = mg.normalizar(mndwi, ref_mndwi)
            normas[ano] = {"ndvi": n1, "mndwi": n2}
        dist = mg.distancia_agua(mndwi, dem, res)
        m = mg.classificar(ndvi, mndwi, dem, dist, lim["t_ndvi"], lim["t_mndwi"], lim["t_alt"], lim["t_dist"])
        sem = np.isnan(ndvi)
        mapas[ano] = (m, sem)
        with rasterio.open(a.proc / f"mangue_{ano}.tif", "w", **{**perfil, "dtype": "uint8", "nodata": 255}) as dst:
            dst.write(np.where(sem, 255, m).astype("uint8"), 1)
        serie.append({"ano": ano, "ha": round(float((m & municipio).sum() * ha)),
                      "sem_dado_pct": round(float((sem & municipio).mean() / municipio.mean() * 100), 2)})
    print("Série de manguezal (ha):", [(s["ano"], s["ha"]) for s in serie])

    # mudança: presente no início (2 de 3 primeiras épocas) e ausente nas 2 últimas = perda
    pilha = np.stack([mapas[y][0] for y in a.anos])
    inicio = pilha[:3].sum(0) >= 2
    fim_aus = ~pilha[-2:].any(0)
    fim_pres = pilha[-2:].all(0)
    perda = inicio & fim_aus & municipio
    ganho = ~pilha[:3].any(0) & fim_pres & municipio
    estavel = inicio & fim_pres & municipio
    # época da perda: primeira época a partir da qual o pixel fica ausente até o fim
    epoca = np.zeros(dem.shape, dtype="uint8")
    for k in range(len(a.anos) - 1, 0, -1):
        ausente_daqui = ~pilha[k:].any(0)
        epoca[perda & ausente_daqui & pilha[k - 1]] = k
    perdas_por_epoca = [{"de": a.anos[k - 1], "ate": a.anos[k], "ha": round(float((epoca == k).sum() * ha))}
                        for k in range(1, len(a.anos))]
    print("Perda total (ha):", round(float(perda.sum() * ha)), "| ganho:", round(float(ganho.sum() * ha)))

    # resumo por município
    por_mun = {}
    for mun, grupo in setores.groupby("NM_MUN"):
        mm = np.isin(idx_setor, grupo.index.to_numpy() + 1)
        por_mun[mun] = {"mangue_inicio_ha": round(float((mapas[a.anos[0]][0] & mm).sum() * ha)),
                        "mangue_fim_ha": round(float((mapas[a.anos[-1]][0] & mm).sum() * ha)),
                        "perda_ha": round(float((perda & mm).sum() * ha)),
                        "ganho_ha": round(float((ganho & mm).sum() * ha))}
    print("Por município:", por_mun)

    camadas = {}
    classes = np.zeros(dem.shape, dtype="uint8")
    classes[estavel] = 1
    classes[ganho] = 2
    classes[perda] = 3
    camadas["manguezal_mudanca"] = {
        "bounds": para_png(classes, perfil, {1: (31, 122, 109, 200), 2: (120, 190, 80, 220), 3: (214, 69, 65, 235)},
                           a.web / "camadas/manguezal_mudanca.png", ~municipio),
        "legenda": [["#1f7a6d", "Manguezal mantido"], ["#78be50", "Ganho"], ["#d64541", f"Perda desde {a.anos[0]}"]],
    }
    for ano in (a.anos[0], a.anos[-1]):
        cl = (mapas[ano][0] & municipio).astype("uint8")
        camadas[f"manguezal_{ano}"] = {
            "bounds": para_png(cl, perfil, {1: (31, 122, 109, 210)}, a.web / f"camadas/manguezal_{ano}.png", ~municipio),
            "legenda": [["#1f7a6d", f"Manguezal em {ano}"]],
        }

    # calor e verde na época mais recente
    ultimo = a.anos[-1]
    lst, _ = ler(a.proc / f"landsat_{ultimo}/lst_c.tif")
    ndvi_u, _ = ler(a.proc / f"landsat_{ultimo}/ndvi.tif")
    mndwi_u, _ = ler(a.proc / f"landsat_{ultimo}/mndwi.tif")
    terra = municipio & ~(mndwi_u > 0)
    lst_t = np.where(terra, lst, np.nan)
    q2, q98 = np.nanpercentile(lst_t, [2, 98])
    calor_pal = [(49, 54, 149, 190), (69, 117, 180, 190), (116, 173, 209, 190), (171, 217, 233, 190), (254, 224, 144, 200),
                 (253, 174, 97, 210), (244, 109, 67, 220), (215, 48, 39, 230), (165, 0, 38, 240)]
    idx, cores = rampa(lst_t, q2, q98, calor_pal)
    camadas["calor"] = {"bounds": para_png(idx, perfil, cores, a.web / "camadas/calor.png", ~terra),
                        "legenda_continua": {"min": round(float(q2), 1), "max": round(float(q98), 1), "unidade": "°C",
                                             "cores": ["#%02x%02x%02x" % c[:3] for c in calor_pal]}}
    verde_pal = [(247, 244, 233, 170), (217, 240, 163, 190), (173, 221, 142, 200), (120, 198, 121, 210),
                 (49, 163, 84, 220), (0, 104, 55, 230)]
    nd_t = np.where(terra, ndvi_u, np.nan)
    idx, cores = rampa(nd_t, 0.1, 0.85, verde_pal)
    camadas["verde"] = {"bounds": para_png(idx, perfil, cores, a.web / "camadas/verde.png", ~terra),
                        "legenda_continua": {"min": 0.1, "max": 0.85, "unidade": "NDVI",
                                             "cores": ["#%02x%02x%02x" % c[:3] for c in verde_pal]}}

    # indicadores por setor
    n = len(setores)
    flat = idx_setor.ravel()
    def por_setor(v, func="mean", mask=None):
        v = v.ravel().astype("float64")
        ok = (flat > 0) & ~np.isnan(v) & (True if mask is None else mask.ravel())
        soma = np.bincount(flat[ok], weights=v[ok], minlength=n + 1)
        cont = np.bincount(flat[ok], minlength=n + 1)
        if func != "mean":
            return soma[1:]
        media = soma / np.maximum(cont, 1)
        media[cont < 3] = np.nan  # setor com menos de 3 pixels válidos fica sem valor
        return media[1:]
    ind = pd.DataFrame({"CD_SETOR": setores["CD_SETOR"]})
    ind["lst_c"] = np.round(por_setor(lst, mask=terra), 1)
    ind["ndvi"] = np.round(por_setor(ndvi_u, mask=terra), 2)
    ind[f"mangue_{a.anos[0]}_ha"] = np.round(por_setor(mapas[a.anos[0]][0].astype("float32"), "sum") * ha, 1)
    ind[f"mangue_{ultimo}_ha"] = np.round(por_setor(mapas[ultimo][0].astype("float32"), "sum") * ha, 1)
    ind["perda_mangue_ha"] = np.round(por_setor(perda.astype("float32"), "sum") * ha, 1)
    mediana_cidade = float(np.nanmedian(lst_t))
    ind["lst_anomalia"] = np.round(ind["lst_c"] - mediana_cidade, 1)

    censo = pd.read_csv(a.proc / "censo_setores.csv", dtype={"CD_SETOR": str})
    ind = ind.merge(censo, on="CD_SETOR", how="left")
    ind = ind.replace({np.nan: None})
    (a.web / "dados").mkdir(parents=True, exist_ok=True)
    (a.web / "dados/indicadores_setores.json").write_text(
        json.dumps({r["CD_SETOR"]: {k: v for k, v in r.items() if k != "CD_SETOR"} for r in ind.to_dict("records")},
                   ensure_ascii=False, separators=(",", ":")), encoding="utf-8")

    # por bairro aproximado (mesma atribuição do mapa base), ponderando pela população
    bairros_setor = json.loads((a.web / "dados/setores.geojson").read_text(encoding="utf-8"))
    mapa_b = {f["properties"]["CD_SETOR"]: f["properties"]["bairro"] for f in bairros_setor["features"]}
    mapa_m = {f["properties"]["bairro"]: f["properties"]["NM_MUN"] for f in bairros_setor["features"]}
    df = pd.DataFrame(ind)
    df["bairro"] = df["CD_SETOR"].map(mapa_b)
    df["w"] = pd.to_numeric(df["pop"], errors="coerce").fillna(0)
    out = {}
    for b, g in df.groupby("bairro"):
        def pond(col):
            v = pd.to_numeric(g[col], errors="coerce")
            w = g["w"].where(v.notna(), 0)
            return round(float((v.fillna(0) * w).sum() / w.sum()), 2) if w.sum() > 0 else None
        out[b] = {"municipio": mapa_m.get(b), "pop": int(g["w"].sum()), "lst_c": pond("lst_c"), "lst_anomalia": pond("lst_anomalia"), "ndvi": pond("ndvi"),
                  "renda_media": pond("renda_media"), "pct_sem_arvore": pond("pct_sem_arvore"),
                  "perda_mangue_ha": round(float(pd.to_numeric(g["perda_mangue_ha"]).sum()), 1),
                  f"mangue_{ultimo}_ha": round(float(pd.to_numeric(g[f"mangue_{ultimo}_ha"]).sum()), 1)}
    (a.web / "dados/indicadores_bairros.json").write_text(json.dumps(out, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")

    meta = {"anos": a.anos, "serie_manguezal": serie, "perdas_por_epoca": perdas_por_epoca,
            "perda_total_ha": round(float(perda.sum() * ha)), "ganho_total_ha": round(float(ganho.sum() * ha)),
            "lst_mediana_cidade": round(mediana_cidade, 1), "calibracao": lim, "por_municipio": por_mun,
            "normalizacao": {"referencia": a.referencia, "por_epoca": normas}, "camadas": camadas}
    (a.web / "dados/tematico.json").write_text(json.dumps(meta, ensure_ascii=False, indent=1), encoding="utf-8")
    print("Mediana de temperatura de superfície na ilha:", round(mediana_cidade, 1), "°C")


if __name__ == "__main__":
    main()
