"""Crescimento da área construída na ilha, 1986–2025, a partir das composições Landsat.

Regra por pixel de 30 m: vegetação rala (NDVI médio 3x3 <= t_ndvi), seco (MNDWI <= t_mndwi) e
quente em relação ao resto da terra na mesma época (temperatura de superfície - mediana >= t_lst).
Os limiares são calibrados contra a classe "construído" do ESA WorldCover 2021. As épocas antigas
têm NDVI e MNDWI normalizados à de referência (pixels pseudo-invariantes) e a temperatura entra como
anomalia da época, o que tira a diferença entre sensores.

Cidade não "desconstrói": a época de urbanização de um pixel é a primeira a partir da qual ele fica
construído em pelo menos --persistencia das épocas seguintes e em uma das duas últimas.

Uso (depois de processar_tematico.py, que reescreve os indicadores):
    python scripts/crescimento_urbano.py calibrar
    python scripts/crescimento_urbano.py processar --anos 1986 1991 1996 2001 2006 2011 2016 2021 2025
"""
import argparse
import itertools
import json
from pathlib import Path

import geopandas as gpd
import numpy as np
import pandas as pd
import rasterio
from rasterio import features
from scipy.ndimage import uniform_filter

import manguezal as mg
import sensoriamento as sr
from processar_tematico import CRS, para_png


def ler(c):
    with rasterio.open(c) as s:
        return s.read(1).astype("float32"), s.profile


def indices(proc: Path, ano: int, ref: int | None):
    ndvi, perfil = ler(proc / f"landsat_{ano}/ndvi.tif")
    mndwi, _ = ler(proc / f"landsat_{ano}/mndwi.tif")
    lst, _ = ler(proc / f"landsat_{ano}/lst_c.tif")
    if ref is not None and ref != ano:
        ndvi, _ = mg.normalizar(ndvi, ler(proc / f"landsat_{ref}/ndvi.tif")[0])
        mndwi, _ = mg.normalizar(mndwi, ler(proc / f"landsat_{ref}/mndwi.tif")[0])
    terra = mndwi < 0
    anom = lst - np.nanmedian(lst[terra])
    nd3 = uniform_filter(np.nan_to_num(ndvi, nan=1.0), size=3)
    nd3[np.isnan(ndvi)] = np.nan
    return nd3, mndwi, anom, perfil


def classificar(nd3, mndwi, anom, t_ndvi, t_mndwi, t_lst):
    return (nd3 <= t_ndvi) & (mndwi <= t_mndwi) & (anom >= t_lst)


def mascara_ilha(setores_gpkg, municipio, perfil):
    s = gpd.read_file(setores_gpkg, where=sr.filtro_mun(municipio)).to_crs(CRS).reset_index(drop=True)
    idx = features.rasterize(((g, i + 1) for i, g in enumerate(s.geometry)), out_shape=(perfil["height"], perfil["width"]),
                             transform=perfil["transform"], fill=0, dtype="int32")
    return s, idx


def cmd_calibrar(a):
    nd3, mndwi, anom, perfil = indices(a.proc, a.referencia, None)
    wc, _ = ler(a.proc / "base/worldcover_2021.tif")
    _, idx = mascara_ilha(a.setores, a.municipio, perfil)
    valido = (idx > 0) & ~np.isnan(nd3) & ~np.isnan(anom) & (wc > 0)
    ref = wc == 50
    melhor = None
    for t_n, t_m, t_l in itertools.product(np.arange(0.25, 0.56, 0.025), np.arange(-0.50, -0.24, 0.02), np.arange(-2.0, 4.1, 0.5)):
        p = classificar(nd3, mndwi, anom, t_n, t_m, t_l) & valido
        vp = (p & ref).sum(); fp = (p & ~ref & valido).sum(); fn = (~p & ref & valido).sum()
        prec = vp / max(vp + fp, 1); rev = vp / max(vp + fn, 1); f1 = 2 * prec * rev / max(prec + rev, 1e-9)
        if melhor is None or f1 > melhor["f1"]:
            melhor = {"t_ndvi": round(float(t_n), 3), "t_mndwi": round(float(t_m), 2), "t_lst": round(float(t_l), 1),
                      "precisao": round(float(prec), 3), "revocacao": round(float(rev), 3), "f1": round(float(f1), 3)}
    melhor["referencia"] = f"ESA WorldCover 2021, classe 50; composição Landsat {a.referencia}"
    (a.proc / "limiares_urbano.json").write_text(json.dumps(melhor, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps(melhor, ensure_ascii=False))


def cmd_processar(a):
    lim = json.loads((a.proc / "limiares_urbano.json").read_text(encoding="utf-8"))
    anos = a.anos
    pilha, perfil = [], None
    for ano in anos:
        nd3, mndwi, anom, perfil = indices(a.proc, ano, a.referencia)
        pilha.append(classificar(nd3, mndwi, anom, lim["t_ndvi"], lim["t_mndwi"], lim["t_lst"]))
    pilha = np.stack(pilha)
    setores, idx = mascara_ilha(a.setores, a.municipio, perfil)
    ilha = idx > 0
    ha = perfil["transform"].a ** 2 / 1e4

    n = len(anos)
    epoca = np.zeros(pilha.shape[1:], dtype="uint8")  # 0 = não urbano; k = urbano desde anos[k-1]
    fim = pilha[-2:].any(0)
    for k in range(n - 1, -1, -1):
        persiste = pilha[k] & (pilha[k:].mean(0) >= a.persistencia) & fim
        epoca[persiste] = k + 1
    epoca[~ilha] = 0

    serie = [{"ano": y, "ha": round(float(((epoca > 0) & (epoca <= k + 1)).sum() * ha))} for k, y in enumerate(anos)]
    print("Área construída (ha):", [(s["ano"], s["ha"]) for s in serie])

    # sobre o que a cidade cresceu: cobertura na primeira época dos pixels urbanizados depois dela
    novo = epoca > 1
    mangue0, _ = ler(a.proc / f"mangue_{anos[0]}.tif")
    ndvi0, _ = ler(a.proc / f"landsat_{anos[0]}/ndvi.tif")
    sobre = {"manguezal": round(float((novo & (mangue0 == 1)).sum() * ha)),
             "vegetacao": round(float((novo & (mangue0 != 1) & (ndvi0 >= 0.5)).sum() * ha)),
             "outros": round(float((novo & (mangue0 != 1) & ~(ndvi0 >= 0.5)).sum() * ha))}
    print("Cresceu sobre:", sobre)

    por_mun = {}
    for mun, g in setores.groupby("NM_MUN"):
        mm = np.isin(idx, g.index.to_numpy() + 1)
        por_mun[mun] = {"ha_inicio": round(float(((epoca == 1) & mm).sum() * ha)),
                        "ha_fim": round(float(((epoca > 0) & mm).sum() * ha)),
                        "sobre_manguezal_ha": round(float((novo & (mangue0 == 1) & mm).sum() * ha))}
    print("Por município:", por_mun)

    # camada: cinza = já urbano na 1ª época; amarelo -> vermelho escuro = épocas seguintes
    paleta = [(120, 120, 120, 200), (255, 237, 160, 225), (254, 217, 118, 225), (254, 178, 76, 230), (253, 141, 60, 230),
              (252, 78, 42, 235), (227, 26, 28, 235), (189, 0, 38, 240), (128, 0, 38, 245)]
    paleta = paleta[:n] if n <= len(paleta) else paleta + [paleta[-1]] * (n - len(paleta))
    cores = {k + 1: paleta[k] for k in range(n)}
    hexa = ["#%02x%02x%02x" % c[:3] for c in paleta]
    rotulos = [f"Até {anos[0]}"] + [f"{anos[k - 1] + 1}–{anos[k]}" for k in range(1, n)]
    camada = {"bounds": para_png(epoca, perfil, cores, a.web / "camadas/urbano.png", ~ilha),
              "legenda": [[hexa[k], rotulos[k]] for k in range(n)]}

    # por setor e bairro: fração construída no início e no fim
    nset = len(setores)
    flat = idx.ravel()
    area = np.bincount(flat, minlength=nset + 1)[1:] * ha
    u0 = np.bincount(flat, weights=(epoca == 1).ravel().astype("float64"), minlength=nset + 1)[1:] * ha
    u1 = np.bincount(flat, weights=(epoca > 0).ravel().astype("float64"), minlength=nset + 1)[1:] * ha
    ind_s = json.loads((a.web / "dados/indicadores_setores.json").read_text(encoding="utf-8"))
    for i, cd in enumerate(setores["CD_SETOR"]):
        r = ind_s.setdefault(cd, {})
        r["urb_ini_ha"], r["urb_fim_ha"], r["area_ha"] = round(float(u0[i]), 1), round(float(u1[i]), 1), round(float(area[i]), 1)
    (a.web / "dados/indicadores_setores.json").write_text(json.dumps(ind_s, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")

    mapa_b = {f["properties"]["CD_SETOR"]: f["properties"]["bairro"]
              for f in json.loads((a.web / "dados/setores.geojson").read_text(encoding="utf-8"))["features"]}
    df = pd.DataFrame([{"CD_SETOR": k, **v} for k, v in ind_s.items()])
    df["bairro"] = df["CD_SETOR"].map(mapa_b)
    ind_b = json.loads((a.web / "dados/indicadores_bairros.json").read_text(encoding="utf-8"))
    for b, g in df.groupby("bairro"):
        r = ind_b.setdefault(b, {})
        ar = float(g["area_ha"].sum())
        r["urb_ini_ha"] = round(float(g["urb_ini_ha"].sum()), 1)
        r["urb_fim_ha"] = round(float(g["urb_fim_ha"].sum()), 1)
        r["urb_ini_pct"] = round(100 * r["urb_ini_ha"] / ar, 1) if ar else None
        r["urb_fim_pct"] = round(100 * r["urb_fim_ha"] / ar, 1) if ar else None
    (a.web / "dados/indicadores_bairros.json").write_text(json.dumps(ind_b, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")

    tem = json.loads((a.web / "dados/tematico.json").read_text(encoding="utf-8"))
    tem["camadas"]["urbano"] = camada
    tem["urbano"] = {"anos": anos, "serie": serie, "sobre": sobre, "por_municipio": por_mun, "calibracao": lim,
                     "persistencia": a.persistencia}
    (a.web / "dados/tematico.json").write_text(json.dumps(tem, ensure_ascii=False, indent=1), encoding="utf-8")
    top = sorted(ind_b.items(), key=lambda kv: -((kv[1].get("urb_fim_ha") or 0) - (kv[1].get("urb_ini_ha") or 0)))[:10]
    for b, v in top:
        print(f"  {b:40s} +{v['urb_fim_ha'] - v['urb_ini_ha']:7.1f} ha  ({v['urb_ini_pct']}% -> {v['urb_fim_pct']}%)")


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--proc", type=Path, default=Path("dados/proc"))
    p.add_argument("--setores", type=Path, default=Path("dados/brutos/MA_setores_CD2022.gpkg"))
    p.add_argument("--municipio", default=sr.ILHA)
    p.add_argument("--web", type=Path, default=Path("web"))
    p.add_argument("--referencia", type=int, default=2021)
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("calibrar")
    pp = sub.add_parser("processar")
    pp.add_argument("--anos", nargs="+", type=int, required=True)
    pp.add_argument("--persistencia", type=float, default=0.75)
    a = p.parse_args()
    cmd_calibrar(a) if a.cmd == "calibrar" else cmd_processar(a)


if __name__ == "__main__":
    main()
