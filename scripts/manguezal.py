"""Classifica manguezal numa composição Landsat por regra calibrada contra o ESA WorldCover.

Regra: vegetação densa (NDVI >= t_ndvi), úmida (MNDWI >= t_mndwi, água e lama sob a copa),
baixa (superfície do Copernicus DEM <= t_alt m; o DEM mede o topo da copa) e perto da água
das marés (até t_dist m de pixel com MNDWI > 0 em terreno baixo). Os limiares são
escolhidos na calibração para maximizar o F1 contra a classe 95 (manguezal) do WorldCover.

Uso:
    python scripts/manguezal.py calibrar --composicao dados/proc/landsat_2021 --referencia dados/proc/base/worldcover_2021.tif
    python scripts/manguezal.py classificar --composicao dados/proc/landsat_1986 --limiares dados/proc/limiares.json --saida dados/proc/mangue_1986.tif
"""
import argparse
import itertools
import json
from pathlib import Path

import numpy as np
import rasterio
from scipy.ndimage import distance_transform_edt

BASE = Path("dados/proc/base")


def ler(caminho):
    with rasterio.open(caminho) as s:
        return s.read(1).astype("float32"), s.profile, s.res[0]


def preparar(comp: Path):
    ndvi, perfil, res = ler(comp / "ndvi.tif")
    mndwi, _, _ = ler(comp / "mndwi.tif")
    dem, _, _ = ler(BASE / "dem.tif")
    return ndvi, mndwi, dem, perfil, res


def distancia_agua(mndwi, dem, res, alt_agua=3.0):
    agua = (mndwi > 0) & (dem <= alt_agua)
    return distance_transform_edt(~agua) * res


def normalizar(x, ref, frac_pif=0.3):
    """Normalização radiométrica relativa: ajusta x à época de referência por regressão linear
    em pixels pseudo-invariantes (os que menos mudam após um casamento de quantis)."""
    ok = ~np.isnan(x) & ~np.isnan(ref)
    q = np.linspace(0.5, 99.5, 199)
    xq = np.interp(x, np.percentile(x[ok], q), np.percentile(ref[ok], q))
    resid = np.abs(xq - ref)
    pif = ok & (resid <= np.nanpercentile(resid[ok], frac_pif * 100))
    a, b = np.polyfit(x[pif], ref[pif], 1)
    out = (a * x + b).astype("float32")
    out[np.isnan(x)] = np.nan
    return out, dict(ganho=round(float(a), 4), desvio=round(float(b), 4), n_pif=int(pif.sum()))


def classificar(ndvi, mndwi, dem, dist, t_ndvi, t_mndwi, t_alt, t_dist):
    valido = ~np.isnan(ndvi) & ~np.isnan(dem)
    return valido & (ndvi >= t_ndvi) & (mndwi >= t_mndwi) & (dem <= t_alt) & (dist <= t_dist)


def metricas(pred, ref, valido):
    p, r = pred[valido], ref[valido]
    tp = np.sum(p & r)
    fp = np.sum(p & ~r)
    fn = np.sum(~p & r)
    prec = tp / max(tp + fp, 1)
    rev = tp / max(tp + fn, 1)
    f1 = 2 * prec * rev / max(prec + rev, 1e-9)
    return dict(precisao=round(float(prec), 3), revocacao=round(float(rev), 3), f1=round(float(f1), 3))


def cmd_calibrar(a):
    ndvi, mndwi, dem, _, res = preparar(a.composicao)
    ref_raw, _, _ = ler(a.referencia)
    ref = ref_raw == 95
    valido = ~np.isnan(ndvi) & ~np.isnan(dem) & ~np.isnan(ref_raw)
    dist = distancia_agua(mndwi, dem, res)
    melhor = None
    grade = itertools.product(np.arange(0.50, 0.86, 0.05), np.arange(-0.52, -0.30, 0.02),
                              [15, 20, 25, 30, 40], [600, 1000, 1500, 2500])
    for t_ndvi, t_mndwi, t_alt, t_dist in grade:
        m = metricas(classificar(ndvi, mndwi, dem, dist, t_ndvi, t_mndwi, t_alt, t_dist), ref, valido)
        if melhor is None or m["f1"] > melhor["f1"]:
            melhor = dict(t_ndvi=round(float(t_ndvi), 2), t_mndwi=round(float(t_mndwi), 2), t_alt=t_alt, t_dist=t_dist, **m)
    melhor["referencia"] = str(a.referencia)
    melhor["composicao"] = str(a.composicao)
    a.limiares.write_text(json.dumps(melhor, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(melhor, ensure_ascii=False))


def cmd_classificar(a):
    lim = json.loads(a.limiares.read_text(encoding="utf-8"))
    ndvi, mndwi, dem, perfil, res = preparar(a.composicao)
    dist = distancia_agua(mndwi, dem, res)
    m = classificar(ndvi, mndwi, dem, dist, lim["t_ndvi"], lim["t_mndwi"], lim["t_alt"], lim["t_dist"]).astype("uint8")
    m[np.isnan(ndvi)] = 255
    perfil.update(dtype="uint8", nodata=255)
    a.saida.parent.mkdir(parents=True, exist_ok=True)
    with rasterio.open(a.saida, "w", **perfil) as dst:
        dst.write(m, 1)
    print(f"{a.saida}: {np.sum(m == 1) * res * res / 1e4:.0f} ha de manguezal; sem dado {np.mean(m == 255):.1%}")


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("calibrar")
    c.add_argument("--composicao", type=Path, required=True)
    c.add_argument("--referencia", type=Path, required=True)
    c.add_argument("--limiares", type=Path, default=Path("dados/proc/limiares_manguezal.json"))
    k = sub.add_parser("classificar")
    k.add_argument("--composicao", type=Path, required=True)
    k.add_argument("--limiares", type=Path, default=Path("dados/proc/limiares_manguezal.json"))
    k.add_argument("--saida", type=Path, required=True)
    a = p.parse_args()
    {"calibrar": cmd_calibrar, "classificar": cmd_classificar}[a.cmd](a)


if __name__ == "__main__":
    main()
