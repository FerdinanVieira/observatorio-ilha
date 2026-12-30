"""Gera as camadas base do mapa a partir dos setores censitários do IBGE (Censo 2022).

O IBGE não publica malha de bairros para os municípios da ilha, e o OpenStreetMap só tem os bairros
como pontos. Por isso cada setor recebe o nome do ponto de bairro do OSM mais próximo
do seu interior, e os setores com o mesmo nome são unidos num "bairro aproximado".

Uso:
    python scripts/preparar_malhas.py \
        --setores dados/brutos/MA_setores_CD2022.gpkg \
        --pontos-osm dados/brutos/osm_ilha_pontos.json \
        --saida web/dados
"""
import argparse
import json
from pathlib import Path

import geopandas as gpd
import pandas as pd
from shapely.geometry import Point

from sensoriamento import ILHA, filtro_mun

UTM = 31983  # SIRGAS 2000 / UTM 23S, para distâncias em metros


def ler_setores(caminho: Path, municipio: str) -> gpd.GeoDataFrame:
    gdf = gpd.read_file(caminho, where=filtro_mun(municipio))
    if gdf.empty:
        raise SystemExit(f"Nenhum setor dos municípios {municipio} em {caminho}")
    return gdf[["CD_SETOR", "CD_MUN", "NM_MUN", "SITUACAO", "AREA_KM2", "geometry"]].to_crs(UTM)


def ler_pontos(caminho: Path, niveis: set[str]) -> gpd.GeoDataFrame:
    els = json.loads(caminho.read_text(encoding="utf-8"))["elements"]
    linhas = [
        {"bairro": e["tags"]["name"], "nivel": e["tags"]["place"], "osm_id": e["id"],
         "geometry": Point(e["lon"], e["lat"])}
        for e in els if e["tags"].get("place") in niveis and e["tags"].get("name")
    ]
    return gpd.GeoDataFrame(linhas, crs=4326).to_crs(UTM)


def atribuir_bairros(setores, pontos, sede="São Luís"):
    """Município por município: cada setor recebe o ponto de bairro mais próximo DENTRO do seu município.
    Fora da capital, o nome leva o município entre parênteses (há "Centro" em mais de um)."""
    partes, usados = [], 0
    for mun, grupo in setores.groupby("NM_MUN"):
        contorno = grupo.geometry.union_all()
        pts = pontos[pontos.within(contorno)]
        usados += len(pts)
        grupo = grupo.copy()
        if pts.empty:
            grupo["bairro"], grupo["dist_m"] = mun, None
        else:
            interior = grupo.copy()
            interior["geometry"] = grupo.geometry.representative_point()
            junto = gpd.sjoin_nearest(interior, pts[["bairro", "geometry"]], how="left", distance_col="dist_m")
            junto = junto[~junto.index.duplicated(keep="first")]
            grupo["bairro"] = junto["bairro"]
            grupo["dist_m"] = junto["dist_m"].round(0)
        if mun != sede:
            grupo["bairro"] = grupo["bairro"].where(grupo["bairro"] == mun, grupo["bairro"] + f" ({mun})")
        partes.append(grupo)
    return gpd.GeoDataFrame(pd.concat(partes), crs=setores.crs), usados


def gravar(gdf: gpd.GeoDataFrame, destino: Path, tolerancia_m: float) -> None:
    gdf = gdf.copy()
    gdf["geometry"] = gdf.geometry.simplify(tolerancia_m, preserve_topology=True)
    dados = json.loads(gdf.to_crs(4326).to_json(drop_id=True))

    def arred(c):
        return [arred(x) for x in c] if isinstance(c[0], list) else [round(v, 6) for v in c]

    for f in dados["features"]:
        f["geometry"]["coordinates"] = arred(f["geometry"]["coordinates"])
    destino.write_text(json.dumps(dados, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(f"{destino}: {len(gdf)} feições, {destino.stat().st_size / 1024:.0f} KB")


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--municipio", default=ILHA, help="códigos IBGE separados por vírgula (padrão: a ilha)")
    p.add_argument("--setores", type=Path, required=True)
    p.add_argument("--pontos-osm", type=Path, required=True)
    p.add_argument("--niveis", default="suburb,quarter,village,town", help="valores de place= do OSM tratados como bairro")
    p.add_argument("--saida", type=Path, default=Path("web/dados"))
    p.add_argument("--tolerancia", type=float, default=2.0, help="simplificação em metros")
    a = p.parse_args()

    a.saida.mkdir(parents=True, exist_ok=True)
    setores = ler_setores(a.setores, a.municipio)
    pontos = ler_pontos(a.pontos_osm, set(a.niveis.split(",")))
    setores, usados = atribuir_bairros(setores, pontos)
    print(f"{len(setores)} setores, {usados} pontos de bairro do OSM dentro dos municípios")

    bairros = setores.dissolve(by="bairro", aggfunc={"CD_SETOR": "count", "AREA_KM2": "sum", "NM_MUN": "first"}).reset_index()
    bairros = bairros.rename(columns={"CD_SETOR": "n_setores"})
    bairros["AREA_KM2"] = bairros["AREA_KM2"].round(2)

    gravar(setores, a.saida / "setores.geojson", a.tolerancia)
    gravar(bairros, a.saida / "bairros.geojson", a.tolerancia)


if __name__ == "__main__":
    main()
