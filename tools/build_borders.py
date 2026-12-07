#!/usr/bin/env python3
"""Construit assets/borders.npz : le contour de chaque pays de la visite (à relancer rarement).

Source : Natural Earth 1:10m, pays (admin 0), version « point de vue de la France »
pour les frontières disputées (domaine public). Tracés simplifiés à ~1 km près.

    python3 tools/build_borders.py                  # télécharge Natural Earth (13 Mo)
    python3 tools/build_borders.py --geojson f.json  # réutilise un fichier déjà téléchargé

Format : pts (N, 2) int16 = longitude, latitude × 32767/180 ; rings (R + 1) int32 =
début de chaque anneau dans pts ; codes (C) = codes pays ; first (C + 1) int32 =
premier anneau de chaque pays.
"""
import argparse
import json
import urllib.request
from pathlib import Path

import numpy as np
from shapely.geometry import shape

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "assets" / "borders.npz"
CAPITALS = ROOT / "assets" / "capitals.json"
SRC = ("https://raw.githubusercontent.com/nvkelso/natural-earth-vector/master/geojson/"
       "ne_10m_admin_0_countries_fra.geojson")
UA = {"User-Agent": "earth-wallpaper/1.0 (https://github.com/frederic34/earth-wallpaper)"}
TOLERANCE = 0.01            # degrés (~1 km)
SCALE = 32767 / 180
# Territoires rattachés à un pays mais hors de son contour (Clipperton pour la France…)
SKIP_TYPES = {"Dependency", "Lease"}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--geojson", help="fichier Natural Earth déjà téléchargé")
    args = ap.parse_args()
    if args.geojson:
        raw = Path(args.geojson).read_bytes()
    else:
        with urllib.request.urlopen(urllib.request.Request(SRC, headers=UA), timeout=120) as r:
            raw = r.read()
    wanted = {c["cc"].upper() for c in json.loads(CAPITALS.read_text())}
    by_cc = {}
    for f in json.loads(raw)["features"]:
        p = f["properties"]
        cc = p.get("ISO_A2_EH")
        if cc in wanted:
            by_cc.setdefault(cc, []).append(f)

    pts, rings, codes, first = [], [0], [], [0]
    for cc in sorted(by_cc):
        feats = [f for f in by_cc[cc] if f["properties"].get("TYPE") not in SKIP_TYPES] or by_cc[cc]
        for f in feats:
            g = shape(f["geometry"]).simplify(TOLERANCE, preserve_topology=False)
            polys = [g] if g.geom_type == "Polygon" else list(getattr(g, "geoms", []))
            for poly in polys:
                for ring in [poly.exterior, *poly.interiors]:
                    xy = np.asarray(ring.coords)[:, :2]
                    if len(xy) < 4:
                        continue
                    pts.append(np.round(xy * SCALE).astype("i2"))
                    rings.append(rings[-1] + len(xy))
        codes.append(cc.lower())
        first.append(len(rings) - 1)
    np.savez_compressed(OUT, pts=np.concatenate(pts), rings=np.array(rings, "i4"),
                        codes=np.array(codes), first=np.array(first, "i4"))
    missing = sorted(wanted - set(by_cc))
    print(f"{len(codes)} pays, {len(rings) - 1} anneaux, {rings[-1]} points -> {OUT} "
          f"({OUT.stat().st_size // 1024} Ko)" + (f", absents : {missing}" if missing else ""))


if __name__ == "__main__":
    main()
