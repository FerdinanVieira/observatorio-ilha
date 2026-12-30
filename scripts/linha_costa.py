"""Linha de costa por época e taxa de avanço ou recuo da orla, por transectos.

Entrada: frequência de água de cada época (agua_mares.py). A linha de costa é a curva de 50%
(maré média), traçada com precisão de subpixel, só na água ligada ao mar. A linha da última época,
suavizada, é a base: dela saem transectos a cada --passo metros, perpendiculares à costa. Em cada
transecto mede-se onde cada época cruza; a taxa (m/ano) é a inclinação da reta posição x ano.
Positivo = a costa avançou sobre o mar; negativo = recuou (erosão).

Transectos com manguezal logo atrás da linha são marcados à parte: margem de canal e mangue
mudam por outros motivos que a orla de praia e urbana.

Uso:
    python scripts/linha_costa.py --epocas 1986:1986.5 1996:1996 2006:2006 2016:2015.5 2025:2024
"""
import argparse
import json
from pathlib import Path

import geopandas as gpd
import numpy as np
import rasterio
from scipy import ndimage
from shapely.geometry import LineString, MultiLineString, Point
from shapely.ops import unary_union
from skimage import measure

import sensoriamento as sr
from processar_tematico import CRS


def ler(c):
    with rasterio.open(c) as s:
        return s.read(1).astype("float32"), s.profile


def mar(freq):
    """Frequência com água interior zerada: só conta a água ligada à borda da grade (o mar)."""
    f = np.nan_to_num(freq, nan=0.0)
    w = f >= 0.5
    rot, _ = ndimage.label(w)
    borda = np.unique(np.concatenate([rot[0], rot[-1], rot[:, 0], rot[:, -1]]))
    ligado = np.isin(rot, borda[borda > 0])
    # dilata um pouco para não cortar a transição da curva
    zona = ndimage.binary_dilation(ligado, iterations=2)
    f = np.where(zona, f, 0.0)
    return ndimage.gaussian_filter(f, sigma=0.8)


def contornos(f, perfil, min_m):
    t = perfil["transform"]
    linhas = []
    for c in measure.find_contours(f, 0.5):
        xy = np.column_stack([t.c + (c[:, 1] + 0.5) * t.a, t.f + (c[:, 0] + 0.5) * t.e])
        ln = LineString(xy)
        if ln.length >= min_m:
            linhas.append(ln)
    return MultiLineString(linhas)


def transectos(base: MultiLineString, passo, meio, f, perfil):
    t = perfil["transform"]
    def amostra(p):
        col = int((p.x - t.c) / t.a); lin = int((p.y - t.f) / t.e)
        return f[lin, col] if 0 <= lin < f.shape[0] and 0 <= col < f.shape[1] else np.nan
    out = []
    for ln in base.geoms:
        lisa = ln.simplify(40)
        for d in np.arange(passo / 2, lisa.length, passo):
            p = lisa.interpolate(d)
            a, b = lisa.interpolate(max(d - 60, 0)), lisa.interpolate(min(d + 60, lisa.length))
            dx, dy = b.x - a.x, b.y - a.y
            n = np.hypot(dx, dy)
            if n == 0:
                continue
            nx, ny = -dy / n, dx / n
            # orienta a normal para o mar (lado com mais água)
            if amostra(Point(p.x + 60 * nx, p.y + 60 * ny)) < amostra(Point(p.x - 60 * nx, p.y - 60 * ny)):
                nx, ny = -nx, -ny
            out.append((p, nx, ny))
    return out


def posicao(p, nx, ny, linha: MultiLineString, meio):
    tr = LineString([(p.x - meio * nx, p.y - meio * ny), (p.x + meio * nx, p.y + meio * ny)])
    inter = tr.intersection(linha)
    if inter.is_empty:
        return None
    pts = [inter] if inter.geom_type == "Point" else [g for g in getattr(inter, "geoms", []) if g.geom_type == "Point"]
    if not pts:
        return None
    ds = [((q.x - p.x) * nx + (q.y - p.y) * ny) for q in pts]
    return float(min(ds, key=abs))


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--epocas", nargs="+", required=True, help="pasta:ano_central, ex.: 1986:1986.5")
    p.add_argument("--proc", type=Path, default=Path("dados/proc"))
    p.add_argument("--setores", type=Path, default=Path("dados/brutos/MA_setores_CD2022.gpkg"))
    p.add_argument("--municipio", default=sr.ILHA)
    p.add_argument("--web", type=Path, default=Path("web"))
    p.add_argument("--passo", type=float, default=100)
    p.add_argument("--meio", type=float, default=500, help="meio comprimento do transecto (m)")
    p.add_argument("--min-linha", type=float, default=1500, help="descarta contornos menores (m)")
    p.add_argument("--estavel", type=float, default=0.5, help="|taxa| abaixo disso = estável (m/ano)")
    p.add_argument("--ano-mangue", type=int, default=2025)
    a = p.parse_args()

    epocas = [(e.split(":")[0], float(e.split(":")[1])) for e in a.epocas]
    linhas, f_ult, perfil = {}, None, None
    for pasta, _ in epocas:
        freq, perfil = ler(a.proc / f"mares_{pasta}/freq_agua.tif")
        f = mar(freq)
        linhas[pasta] = contornos(f, perfil, a.min_linha)
        f_ult = f
        print(f"{pasta}: {len(linhas[pasta].geoms)} trechos, {linhas[pasta].length / 1000:.0f} km")

    setores = gpd.read_file(a.setores, where=sr.filtro_mun(a.municipio)).to_crs(CRS)
    ilha = unary_union(setores.geometry).buffer(1500)
    ult = epocas[-1][0]
    base = MultiLineString([g for g in linhas[ult].geoms])
    trs = [t for t in transectos(base, a.passo, a.meio, f_ult, perfil) if ilha.contains(t[0])]
    print(f"{len(trs)} transectos na ilha")

    mangue, _ = ler(a.proc / f"mangue_{a.ano_mangue}.tif")
    tf = perfil["transform"]
    anos = np.array([y for _, y in epocas])
    feats = []
    for p0, nx, ny in trs:
        pos = [posicao(p0, nx, ny, linhas[k], a.meio) for k, _ in epocas]
        ok = [i for i, v in enumerate(pos) if v is not None]
        if len(ok) < 3 or pos[0] is None or pos[-1] is None:
            continue
        x, y = anos[ok], np.array([pos[i] for i in ok])
        taxa, b = np.polyfit(x, y, 1)
        resid = float(np.std(y - (taxa * x + b)))
        # manguezal atrás da linha (100 a 200 m para terra)
        q = Point(p0.x - 150 * nx, p0.y - 150 * ny)
        col, lin = int((q.x - tf.c) / tf.a), int((q.y - tf.f) / tf.e)
        jan = mangue[max(lin - 2, 0):lin + 3, max(col - 2, 0):col + 3]
        em_mangue = bool((jan == 1).mean() >= 0.4) if jan.size else False
        feats.append({"geometry": LineString([(p0.x - 150 * nx, p0.y - 150 * ny), (p0.x + 150 * nx, p0.y + 150 * ny)]),
                      "taxa": round(float(taxa), 2), "nsm": round(float(pos[-1] - pos[0]), 1), "resid": round(resid, 1),
                      "n": len(ok), "mangue": em_mangue, "ponto": p0})
    gdf = gpd.GeoDataFrame(feats, geometry="geometry", crs=CRS)

    # bairro e município do transecto (bairro aproximado mais próximo)
    bairros = gpd.read_file(a.web / "dados/bairros.geojson").to_crs(CRS)
    pts = gpd.GeoDataFrame(gdf[["taxa"]].copy(), geometry=gdf["ponto"], crs=CRS)
    j = gpd.sjoin_nearest(pts, bairros[["bairro", "NM_MUN", "geometry"]], how="left")
    j = j[~j.index.duplicated()]
    gdf["bairro"], gdf["municipio"] = j["bairro"], j["NM_MUN"]
    gdf = gdf.drop(columns="ponto")

    def classe(t):
        if t <= -2: return "erosao_forte"
        if t <= -a.estavel: return "erosao"
        if t < a.estavel: return "estavel"
        if t < 2: return "acrescimo"
        return "acrescimo_forte"
    gdf["classe"] = gdf["taxa"].map(classe)

    km = a.passo / 1000
    def resumo(g):
        return {"km": round(len(g) * km, 1), "taxa_mediana": round(float(g["taxa"].median()), 2) if len(g) else None,
                "km_erosao": round(float((g["taxa"] <= -a.estavel).sum() * km), 1),
                "km_erosao_forte": round(float((g["taxa"] <= -2).sum() * km), 1),
                "km_acrescimo": round(float((g["taxa"] >= a.estavel).sum() * km), 1)}
    aberta = gdf[~gdf["mangue"]]
    res = {"aberta": resumo(aberta), "mangue": resumo(gdf[gdf["mangue"]]),
           "por_municipio": {m: resumo(g) for m, g in aberta.groupby("municipio")}}
    # trechos em recuo: soma de transectos com taxa <= -estavel, por bairro; taxa mediana só desses
    rec = aberta[(aberta["taxa"] <= -a.estavel) & (aberta["n"] >= 4)]
    piores = (rec.groupby("bairro").agg(n=("taxa", "size"), taxa=("taxa", "median"), municipio=("municipio", "first"))
              .query("n >= 3").sort_values("n", ascending=False).head(10))
    res["bairros_erosao"] = [{"bairro": b, "municipio": r.municipio, "km": round(r.n * km, 1), "taxa": round(float(r.taxa), 2)}
                             for b, r in piores.iterrows()]
    print(json.dumps({k: v for k, v in res.items() if k != "bairros_erosao"}, ensure_ascii=False))
    for r in res["bairros_erosao"]:
        print(f"  {r['bairro']:40s} {r['km']:5.1f} km  {r['taxa']:+.2f} m/ano")

    # saída para o site: transectos e as linhas da primeira e da última época
    out = gdf.to_crs(4326)
    dados = json.loads(out[["taxa", "nsm", "classe", "mangue", "bairro", "municipio", "n", "geometry"]].to_json(drop_id=True))
    for ft in dados["features"]:
        ft["geometry"]["coordinates"] = [[round(x, 5), round(y, 5)] for x, y in ft["geometry"]["coordinates"]]
    (a.web / "dados/orla_transectos.geojson").write_text(json.dumps(dados, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    linhas_out = []
    for pasta, ano in (epocas[0], epocas[-1]):
        g = gpd.GeoSeries([linhas[pasta].intersection(ilha).simplify(8)], crs=CRS).to_crs(4326)
        linhas_out.append({"type": "Feature", "properties": {"ano": int(round(ano))}, "geometry": json.loads(g.to_json())["features"][0]["geometry"]})
    def arred(c):
        return [arred(x) for x in c] if isinstance(c[0], list) else [round(v, 6) for v in c]
    for ft in linhas_out:
        ft["geometry"]["coordinates"] = arred(ft["geometry"]["coordinates"])
    (a.web / "dados/orla_linhas.geojson").write_text(json.dumps({"type": "FeatureCollection", "features": linhas_out}, separators=(",", ":")), encoding="utf-8")

    ind_b = json.loads((a.web / "dados/indicadores_bairros.json").read_text(encoding="utf-8"))
    for b, g in aberta.groupby("bairro"):
        r = ind_b.setdefault(b, {})
        r["orla_km"] = round(len(g) * km, 1)
        r["orla_taxa"] = round(float(g["taxa"].median()), 2)
    (a.web / "dados/indicadores_bairros.json").write_text(json.dumps(ind_b, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")

    tem = json.loads((a.web / "dados/tematico.json").read_text(encoding="utf-8"))
    cenas = {pasta: len(json.loads((a.proc / f"mares_{pasta}/cenas.json").read_text(encoding="utf-8"))) for pasta, _ in epocas}
    tem["orla"] = {**res, "epocas": [{"pasta": k, "ano": y, "cenas": cenas[k]} for k, y in epocas],
                   "passo_m": a.passo, "estavel": a.estavel}
    (a.web / "dados/tematico.json").write_text(json.dumps(tem, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"{len(gdf)} transectos válidos ({len(aberta)} fora do manguezal)")


if __name__ == "__main__":
    main()
