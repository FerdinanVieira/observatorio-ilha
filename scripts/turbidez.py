"""Turbidez da água nas baías de São Marcos e São José com Sentinel-2 (L2A).

Turbidez estimada pelo algoritmo de Dogliotti et al. (2015): banda vermelha (665 nm) para água
pouco turbida e infravermelho próximo (865 nm) para água muito turbida, com transição suave
entre 0,05 e 0,07 de reflectância. Água = classe 6 da máscara de cena (SCL) do Sen2Cor.

Subcomandos:
    coletar   lê um intervalo de anos e grava acumuladores por estação e médias por zona e cena
    processar junta os acumuladores, gera as camadas e o resumo para o site

Uso:
    python scripts/turbidez.py coletar --anos 2024-2024 --saida dados/proc/turbidez/2024
    python scripts/turbidez.py processar --pasta dados/proc/turbidez
"""
import argparse
import json
from collections import defaultdict
from pathlib import Path

import numpy as np
import planetary_computer as pc
import rasterio
from rasterio.enums import Resampling
from rasterio.transform import from_origin

import sensoriamento as sr

BBOX = (-44.62, -2.95, -43.88, -2.25)  # lon/lat: as duas baías e a ilha
ESTACOES = {"chuvosa": range(1, 7), "seca": range(7, 13)}
LIMIARES = (50, 100, 200)  # FNU
# zonas para a série mensal (lon0, lat0, lon1, lat1)
ZONAS = {
    "porto": ("Baía de São Marcos — canal do Itaqui", (-44.43, -2.62, -44.37, -2.54)),
    "sao_marcos": ("Baía de São Marcos — entre a ilha e Alcântara", (-44.42, -2.48, -44.33, -2.42)),
    "orla_norte": ("Mar em frente à orla norte (Ponta d'Areia ao Araçagi)", (-44.28, -2.46, -44.14, -2.42)),
    "sao_jose": ("Baía de São José", (-44.07, -2.65, -43.97, -2.55)),
}


def grade_bbox(res):
    import geopandas as gpd
    b = gpd.GeoSeries.from_xy([BBOX[0], BBOX[2]], [BBOX[1], BBOX[3]], crs=4326).to_crs(sr.CRS)
    x0, x1 = np.floor(b.x.min() / res) * res, np.ceil(b.x.max() / res) * res
    y0, y1 = np.floor(b.y.min() / res) * res, np.ceil(b.y.max() / res) * res
    return sr.Grade(from_origin(x0, y1, res, res), int((x1 - x0) / res), int((y1 - y0) / res), res)


def janela_zona(grade, caixa):
    import geopandas as gpd
    b = gpd.GeoSeries.from_xy([caixa[0], caixa[2]], [caixa[1], caixa[3]], crs=4326).to_crs(sr.CRS)
    t = grade.transform
    c0, c1 = sorted(int((x - t.c) / t.a) for x in b.x)
    r0, r1 = sorted(int((y - t.f) / t.e) for y in b.y)
    return slice(max(r0, 0), r1), slice(max(c0, 0), c1)


def dogliotti(red, nir):
    with np.errstate(divide="ignore", invalid="ignore"):
        t_r = 228.1 * red / (1 - red / 0.1641)
        t_n = 3078.9 * nir / (1 - nir / 0.2112)
    w = np.clip((red - 0.05) / 0.02, 0, 1)
    t = (1 - w) * t_r + w * t_n
    t[(t < 0) | ~np.isfinite(t)] = np.nan
    return t.astype("float32")


def cmd_coletar(a):
    grade = grade_bbox(a.res)
    a0, a1 = map(int, a.anos.split("-"))
    itens = list(sr.catalogo().search(collections=["sentinel-2-l2a"], bbox=list(BBOX), datetime=f"{a0}-01-01/{a1}-12-31",
                                      query={"eo:cloud_cover": {"lt": a.nuvem_max}}).items())
    por_data = defaultdict(list)
    for i in itens:
        por_data[i.datetime.strftime("%Y-%m-%d")].append(i)
    print(f"{len(itens)} recortes em {len(por_data)} datas", flush=True)

    feitas = set()
    if a.retomar and (a.saida / "acumuladores.npz").exists():
        z = np.load(a.saida / "acumuladores.npz")
        acc = {e: {} for e in ESTACOES}
        for k in z.files:
            e, nome = k.split("__")
            acc[e][nome] = z[k].astype("float64" if nome == "soma_log" else "uint16")
        cenas = json.loads((a.saida / "cenas.json").read_text(encoding="utf-8"))
        feitas = {c["data"] for c in cenas}
        print(f"retomando: {len(feitas)} datas já feitas", flush=True)
    else:
        cenas = []
        acc = {e: {"soma_log": np.zeros(grade.shape, "float64"), "n": np.zeros(grade.shape, "uint16"),
               **{f"n_{t}": np.zeros(grade.shape, "uint16") for t in LIMIARES}} for e in ESTACOES}
    janelas = {k: janela_zona(grade, c) for k, (_, c) in ZONAS.items()}
    for data, grupo in sorted(por_data.items()):
        if data in feitas:
            continue
        mes = int(data[5:7])
        red = np.full(grade.shape, np.nan, "float32"); nir = red.copy(); scl = np.zeros(grade.shape, "float32")
        for i in grupo:
            try:
                off = -1000 if float(i.properties.get("s2:processing_baseline", "0")) >= 4 else 0
                s = sr.ler(sr.assinar(i.assets["SCL"].href), grade, Resampling.nearest)
                r = (sr.ler(sr.assinar(i.assets["B04"].href), grade, Resampling.average) + off) / 10000
                n = (sr.ler(sr.assinar(i.assets["B8A"].href), grade, Resampling.average) + off) / 10000
            except Exception as e:
                print(f"  {i.id}: falhou ({e})", flush=True)
                continue
            vazio = np.isnan(red) & ~np.isnan(r) & (np.nan_to_num(s) > 0)
            red[vazio], nir[vazio], scl[vazio] = r[vazio], n[vazio], s[vazio]
        agua = scl == 6
        if agua.sum() < 1000:
            continue
        t = np.where(agua, dogliotti(red, nir), np.nan)
        ok = np.isfinite(t)
        est = "chuvosa" if mes in ESTACOES["chuvosa"] else "seca"
        acc[est]["soma_log"][ok] += np.log10(np.maximum(t[ok], 0.1))
        acc[est]["n"][ok] += 1
        for lim in LIMIARES:
            acc[est][f"n_{lim}"][ok & (t > lim)] += 1
        zonas = {}
        for k, (rr, cc) in janelas.items():
            v = t[rr, cc]
            frac = float(np.isfinite(v).mean()) if v.size else 0
            zonas[k] = round(float(np.nanmedian(v)), 1) if frac >= 0.3 else None
        cenas.append({"data": data, "agua_px": int(ok.sum()), "zonas": zonas})
        print(f"  {data}: {ok.sum()} px de água; " + ", ".join(f"{k}={v}" for k, v in zonas.items()), flush=True)

    a.saida.mkdir(parents=True, exist_ok=True)
    np.savez_compressed(a.saida / "acumuladores.npz", **{f"{e}__{k}": v for e, d in acc.items() for k, v in d.items()})
    (a.saida / "cenas.json").write_text(json.dumps(cenas, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"Gravado em {a.saida}: {len(cenas)} datas usadas", flush=True)


def cmd_processar(a):
    from processar_tematico import para_png, rampa
    grade = grade_bbox(a.res)
    perfil = grade.perfil()
    acc, cenas = None, []
    for pasta in sorted(p for p in a.pasta.iterdir() if (p / "acumuladores.npz").exists()):
        z = np.load(pasta / "acumuladores.npz")
        if acc is None:
            acc = {k: z[k].astype("float64") for k in z.files}
        else:
            for k in z.files:
                acc[k] += z[k]
        cenas += json.loads((pasta / "cenas.json").read_text(encoding="utf-8"))
    cenas.sort(key=lambda c: c["data"])

    n_tot = acc["chuvosa__n"] + acc["seca__n"]
    agua_firme = n_tot >= a.min_obs  # pixels vistos como água em muitas datas (exclui terra e lama exposta)
    camadas, resumo = {}, {}
    # escala log de 5 a 1000 FNU
    pal = [(255, 255, 204, 210), (217, 240, 163, 215), (173, 221, 142, 220), (254, 224, 139, 225), (253, 174, 97, 230),
           (244, 109, 67, 235), (215, 48, 39, 240), (165, 0, 38, 245), (103, 0, 13, 250)]
    lo, hi = np.log10(5), np.log10(1000)
    for e in ESTACOES:
        n = acc[f"{e}__n"]
        ok = agua_firme & (n >= 2)
        g = np.where(ok, acc[f"{e}__soma_log"] / np.maximum(n, 1), np.nan)
        idx, cores = rampa(g, lo, hi, pal)
        camadas[f"turbidez_{e}"] = {"bounds": para_png(idx, perfil, cores, a.web / f"camadas/turbidez_{e}.png", ~ok),
                                    "legenda_continua": {"min": 5, "max": 1000, "unidade": "FNU", "log": True,
                                                         "cores": ["#%02x%02x%02x" % c[:3] for c in pal]}}
        fnu = 10 ** g[ok]
        resumo[e] = {"datas": int(sum(1 for c in cenas if (int(c["data"][5:7]) in ESTACOES[e]))),
                     "mediana_fnu": round(float(np.median(fnu)), 1),
                     "area_km2_acima_100": round(float((fnu > 100).sum() * grade.res ** 2 / 1e6), 1)}
    # frequência de pluma: fração das datas (todas) com turbidez > 100 FNU
    n100 = acc["chuvosa__n_100"] + acc["seca__n_100"]
    fr = np.where(agua_firme, n100 / np.maximum(n_tot, 1), np.nan)
    pal_f = [(239, 243, 255, 190), (198, 219, 239, 200), (158, 202, 225, 210), (107, 174, 214, 220), (66, 146, 198, 230),
             (33, 113, 181, 235), (8, 69, 148, 245)]
    idx, cores = rampa(fr, 0, 1, pal_f)
    camadas["pluma"] = {"bounds": para_png(idx, perfil, cores, a.web / "camadas/pluma.png", ~agua_firme),
                        "legenda_continua": {"min": 0, "max": 100, "unidade": "% das datas acima de 100 FNU",
                                             "cores": ["#%02x%02x%02x" % c[:3] for c in pal_f]}}

    # série mensal por zona (mediana das cenas de cada mês, todos os anos)
    mensal = {}
    for k in ZONAS:
        por_mes = defaultdict(list)
        for c in cenas:
            v = c["zonas"].get(k)
            if v is not None:
                por_mes[int(c["data"][5:7])].append(v)
        mensal[k] = [{"mes": m, "fnu": round(float(np.median(por_mes[m])), 1) if por_mes[m] else None, "n": len(por_mes[m])}
                     for m in range(1, 13)]
    print("Resumo:", json.dumps(resumo, ensure_ascii=False))
    for k, s in mensal.items():
        print(f"  {k:12s}", " ".join(f"{x['fnu'] if x['fnu'] is not None else '-':>6}" for x in s))

    tem = json.loads((a.web / "dados/tematico.json").read_text(encoding="utf-8"))
    tem["camadas"].update(camadas)
    tem["turbidez"] = {"periodo": [cenas[0]["data"], cenas[-1]["data"]], "datas": len(cenas), "estacoes": resumo,
                       "zonas": {k: {"nome": n, "caixa": c} for k, (n, c) in ZONAS.items()}, "mensal": mensal,
                       "min_obs": a.min_obs}
    (a.web / "dados/tematico.json").write_text(json.dumps(tem, ensure_ascii=False, indent=1), encoding="utf-8")


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--res", type=float, default=60)
    p.add_argument("--web", type=Path, default=Path("web"))
    sub = p.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("coletar")
    c.add_argument("--anos", required=True)
    c.add_argument("--nuvem-max", type=float, default=60)
    c.add_argument("--saida", type=Path, required=True)
    c.add_argument("--retomar", action="store_true", help="continua de acumuladores já gravados, pulando datas feitas")
    pr = sub.add_parser("processar")
    pr.add_argument("--pasta", type=Path, default=Path("dados/proc/turbidez"))
    pr.add_argument("--min-obs", type=int, default=20, help="mínimo de datas com água para o pixel entrar")
    a = p.parse_args()
    cmd_coletar(a) if a.cmd == "coletar" else cmd_processar(a)


if __name__ == "__main__":
    main()
