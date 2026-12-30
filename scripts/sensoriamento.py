"""Funções comuns: grade da área de estudo e leitura de dados do Microsoft Planetary Computer.

Tudo é lido por janela (só o recorte da ilha), reprojetado para uma grade fixa em
SIRGAS 2000 / UTM 23S (EPSG:31983). Nada exige conta: o Planetary Computer assina as URLs.
"""
from __future__ import annotations

import warnings
from dataclasses import dataclass
from pathlib import Path

import geopandas as gpd
import numpy as np
import planetary_computer as pc
import pystac_client
import rasterio
from rasterio.enums import Resampling
from rasterio.transform import from_origin
from rasterio.vrt import WarpedVRT

CRS = "EPSG:31983"
# Ilha de Upaon-Açu: São Luís, São José de Ribamar, Paço do Lumiar e Raposa (códigos IBGE)
ILHA = "2111300,2111201,2107506,2109452"


def filtro_mun(codigos: str) -> str:
    """Cláusula SQL para ler do GeoPackage só os setores dos municípios dados (lista separada por vírgula)."""
    cods = [c.strip() for c in codigos.split(",") if c.strip()]
    if not all(c.isdigit() for c in cods):
        raise SystemExit(f"Código de município inválido: {codigos}")
    return "CD_MUN IN (" + ",".join(f"'{c}'" for c in cods) + ")"
STAC = "https://planetarycomputer.microsoft.com/api/stac/v1"
ENV = dict(GDAL_DISABLE_READDIR_ON_OPEN="EMPTY_DIR", GDAL_HTTP_MAX_RETRY="4", GDAL_HTTP_RETRY_DELAY="2",
           GDAL_HTTP_TIMEOUT="60", GDAL_HTTP_CONNECTTIMEOUT="20",
           CPL_VSIL_CURL_ALLOWED_EXTENSIONS=".tif,.TIF,.tiff")


@dataclass
class Grade:
    transform: rasterio.Affine
    width: int
    height: int
    res: float

    @property
    def shape(self):
        return (self.height, self.width)

    @property
    def bounds(self):
        x0, y1 = self.transform.c, self.transform.f
        return (x0, y1 - self.height * self.res, x0 + self.width * self.res, y1)

    def bbox_wgs84(self):
        b = gpd.GeoSeries.from_xy([self.bounds[0], self.bounds[2]], [self.bounds[1], self.bounds[3]], crs=CRS).to_crs(4326)
        return [b.x.min(), b.y.min(), b.x.max(), b.y.max()]

    def perfil(self, dtype="float32", nodata=np.nan, count=1):
        return dict(driver="GTiff", crs=CRS, transform=self.transform, width=self.width, height=self.height,
                    count=count, dtype=dtype, nodata=nodata, compress="deflate", tiled=True)


def grade_do_municipio(setores_gpkg: Path, municipio: str, res: float, margem_m: float = 1500) -> Grade:
    s = gpd.read_file(setores_gpkg, where=filtro_mun(municipio)).to_crs(CRS)
    x0, y0, x1, y1 = s.total_bounds
    x0, y0 = np.floor((x0 - margem_m) / res) * res, np.floor((y0 - margem_m) / res) * res
    x1, y1 = np.ceil((x1 + margem_m) / res) * res, np.ceil((y1 + margem_m) / res) * res
    return Grade(from_origin(x0, y1, res, res), int((x1 - x0) / res), int((y1 - y0) / res), res)


def assinar(href: str) -> str:
    """Assina de novo a URL do Planetary Computer, descartando um token antigo (expira em ~45 min)."""
    return pc.sign(href.split("?")[0])


def catalogo():
    return pystac_client.Client.open(STAC, modifier=pc.sign_inplace)


def ler(href: str, grade: Grade, resampling=Resampling.bilinear, dtype="float32", src_nodata=None) -> np.ndarray:
    """Lê um COG remoto já reprojetado para a grade. Fora da cena vira NaN (float) ou 0."""
    with rasterio.Env(**ENV), rasterio.open(href) as src:
        nd = src_nodata if src_nodata is not None else src.nodata
        with WarpedVRT(src, crs=CRS, transform=grade.transform, width=grade.width, height=grade.height,
                       resampling=resampling, src_nodata=nd, nodata=nd) as vrt:
            a = vrt.read(1, masked=True)
    out = a.astype(dtype).filled(np.nan if np.issubdtype(np.dtype(dtype), np.floating) else 0)
    return out


def gravar(caminho: Path, arr: np.ndarray, grade: Grade, dtype=None, nodata=np.nan):
    caminho.parent.mkdir(parents=True, exist_ok=True)
    dtype = dtype or str(arr.dtype)
    with rasterio.open(caminho, "w", **grade.perfil(dtype=dtype, nodata=nodata)) as dst:
        dst.write(arr.astype(dtype), 1)


def mediana(pilha: list[np.ndarray]) -> np.ndarray:
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", category=RuntimeWarning)
        return np.nanmedian(np.stack(pilha), axis=0).astype("float32")


def ler_mosaico(colecao: str, ativo: str, grade: Grade, datetime: str | None = None,
                resampling=Resampling.nearest, dtype="float32") -> np.ndarray:
    """Lê e junta todas as peças de uma coleção que cobrem a grade (ex.: DEM, WorldCover)."""
    itens = list(catalogo().search(collections=[colecao], bbox=grade.bbox_wgs84(), datetime=datetime).items())
    if not itens:
        raise SystemExit(f"Nada em {colecao} para a área")
    out = np.full(grade.shape, np.nan, dtype="float32")
    for i in itens:
        a = ler(i.assets[ativo].href, grade, resampling)
        vazio = np.isnan(out) & ~np.isnan(a)
        out[vazio] = a[vazio]
    return out.astype(dtype) if dtype != "float32" else out
