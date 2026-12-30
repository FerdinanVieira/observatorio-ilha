"""Frequência de água por pixel numa época, somando todas as passagens Landsat sem nuvem.

Na ilha a maré passa de 6 m, então uma cena isolada mostra a linha d'água de uma hora qualquer.
Com dezenas de passagens em dias diferentes, o satélite pega a maré em fases variadas; a fração
de vezes em que um pixel estava com água (MNDWI > 0) mede quanto tempo ele fica submerso. A curva
de 50% é a linha de maré média da época, comparável entre épocas.

Uso:
    python scripts/agua_mares.py --anos 2023-2025 --saida dados/proc/mares_2025
"""
import argparse
import json
from pathlib import Path

import numpy as np
import planetary_computer as pc
from rasterio.enums import Resampling

import sensoriamento as sr
from landsat_composicao import BANDAS, VERDE, mascara_limpa, refl


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--setores", type=Path, default=Path("dados/brutos/MA_setores_CD2022.gpkg"))
    p.add_argument("--municipio", default=sr.ILHA, help="códigos IBGE separados por vírgula (padrão: a ilha)")
    p.add_argument("--anos", required=True, help="intervalo, ex.: 2023-2025")
    p.add_argument("--nuvem-max", type=float, default=70)
    p.add_argument("--max-cenas", type=int, default=40)
    p.add_argument("--saida", type=Path, required=True)
    a = p.parse_args()

    a0, a1 = map(int, a.anos.split("-"))
    grade = sr.grade_do_municipio(a.setores, a.municipio, 30)
    busca = sr.catalogo().search(collections=["landsat-c2-l2"], bbox=grade.bbox_wgs84(),
                                 datetime=f"{a0}-01-01/{a1}-12-31", query={"eo:cloud_cover": {"lt": a.nuvem_max}})
    # Landsat 7 depois de maio de 2003 tem faixas sem dado, que enviesariam a frequência: fica de fora
    itens = [i for i in busca.items() if i.properties.get("platform") in BANDAS
             and not (i.properties["platform"] == "landsat-7" and i.datetime.year >= 2003)]
    itens.sort(key=lambda i: i.properties["eo:cloud_cover"])
    itens = sorted(itens[: a.max_cenas], key=lambda i: i.datetime)
    print(f"{len(itens)} cenas", flush=True)

    agua = np.zeros(grade.shape, dtype="uint16")
    obs = np.zeros(grade.shape, dtype="uint16")
    usadas = []
    for i in itens:
        s1 = BANDAS[i.properties["platform"]][2]
        try:
            qa = sr.ler(sr.assinar(i.assets["qa_pixel"].href), grade, Resampling.nearest)
            ok = mascara_limpa(qa) & ~np.isnan(qa)
            if ok.mean() < 0.1:
                continue
            g = refl(sr.ler(sr.assinar(i.assets[VERDE].href), grade))
            s = refl(sr.ler(sr.assinar(i.assets[s1].href), grade))
        except Exception as e:
            print(f"  {i.id}: falhou ({e})", flush=True)
            continue
        with np.errstate(divide="ignore", invalid="ignore"):
            w = (g - s) / (g + s)
        ok &= np.isfinite(w)
        agua += ok & (w > 0)
        obs += ok
        usadas.append({"id": i.id, "data": i.datetime.strftime("%Y-%m-%d %H:%M"), "limpo": round(float(ok.mean()), 2)})
        print(f"  {i.id}: {ok.mean():.0%} limpo", flush=True)

    freq = np.where(obs > 0, agua / np.maximum(obs, 1), np.nan).astype("float32")
    a.saida.mkdir(parents=True, exist_ok=True)
    sr.gravar(a.saida / "freq_agua.tif", freq, grade)
    sr.gravar(a.saida / "n_obs.tif", obs, grade, dtype="uint16", nodata=0)
    (a.saida / "cenas.json").write_text(json.dumps(usadas, indent=1), encoding="utf-8")
    print(f"Gravado em {a.saida}: {len(usadas)} cenas; observações por pixel (mediana) {int(np.median(obs))}", flush=True)


if __name__ == "__main__":
    main()
