#!/usr/bin/env python3
"""Construit assets/capitals.json et assets/flags/ (à relancer à la main, rarement).

Pays : les 193 membres de l'ONU et les deux États observateurs (Vatican, Palestine).
Noms français et coordonnées des capitales : Wikidata. Drapeaux : flagcdn.com
(images Wikimedia Commons, domaine public pour l'essentiel).

    python3 tools/build_capitals.py              # interroge Wikidata
    python3 tools/build_capitals.py --cache f.json  # réutilise une réponse enregistrée
"""
import argparse
import json
import time
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "assets" / "capitals.json"
ICAO_OUT = ROOT / "assets" / "icao_ranges.json"
# Blocs d'adresses OACI par pays (Annexe 10, vol. III, chap. 9), tels que les reprend tar1090
ICAO_SRC = "https://raw.githubusercontent.com/wiedehopf/tar1090/master/html/flags.js"
FLAGS = ROOT / "assets" / "flags"
UA = {"User-Agent": "earth-wallpaper/1.0 (https://github.com/frederic34/earth-wallpaper)"}

QUERY = """
SELECT ?iso ?countryLabel ?capitalLabel ?coord ?rank WHERE {
  { ?country p:P463 ?m . ?m ps:P463 wd:Q1065 . FILTER NOT EXISTS { ?m pq:P582 ?e } }
  UNION { VALUES ?country { wd:Q237 wd:Q219060 } }
  ?country wdt:P297 ?iso .
  ?country p:P36 ?cs . ?cs ps:P36 ?capital . ?cs wikibase:rank ?rank .
  FILTER NOT EXISTS { ?cs pq:P582 ?e2 }
  FILTER (?rank != wikibase:DeprecatedRank)
  ?capital wdt:P625 ?coord .
  SERVICE wikibase:label { bd:serviceParam wikibase:language "fr,en". }
}
"""

# Pays à plusieurs capitales : celle qu'on affiche (siège du gouvernement ou usage courant)
CHOICE = {"BO": "Sucre", "LK": "Sri Jayawardenapura", "PS": "Ramallah", "SZ": "Mbabane",
          "YE": "Sanaa", "ZA": "Pretoria", "BJ": "Porto-Novo", "MY": "Kuala Lumpur"}
# Noms d'usage en français
COUNTRY_NAME = {"CN": "Chine", "NL": "Pays-Bas", "PS": "Palestine", "FM": "Micronésie",
                "CD": "RD Congo", "CG": "Congo"}
CAPITAL_NAME = {"NO": "Oslo", "UA": "Kyiv", "PY": "Asunción", "MD": "Chisinau", "TO": "Nuku'alofa",
                "LK": "Sri Jayawardenepura Kotte", "GQ": "Malabo"}
COORD = {"GQ": (3.7523, 8.7741)}
# Pays gardés pour nommer l'immatriculation des avions, mais exclus de la visite des capitales
NO_TOUR = {"RU"}
# Absents de la requête (déclaration de capitale atypique sur Wikidata)
EXTRA = [{"cc": "dk", "country": "Danemark", "capital": "Copenhague", "lat": 55.6761, "lon": 12.5683}]


def fetch(url, headers=UA):
    for attempt in range(4):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=60) as r:
                return r.read()
        except urllib.error.HTTPError as exc:
            if exc.code != 429 or attempt == 3:
                raise
            time.sleep(float(exc.headers.get("Retry-After") or 20) + 1)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--cache", help="réponse SPARQL JSON déjà téléchargée")
    args = ap.parse_args()
    if args.cache:
        raw = Path(args.cache).read_bytes()
    else:
        url = "https://query.wikidata.org/sparql?" + urllib.parse.urlencode({"query": QUERY})
        raw = fetch(url, {**UA, "Accept": "application/sparql-results+json"})
    rows = {}
    for b in json.loads(raw)["results"]["bindings"]:
        iso = b["iso"]["value"]
        cap = b["capitalLabel"]["value"]
        lon, lat = map(float, b["coord"]["value"][6:-1].split())
        cand = {"cc": iso.lower(), "country": COUNTRY_NAME.get(iso, b["countryLabel"]["value"]),
                "capital": CAPITAL_NAME.get(iso, cap), "lat": round(lat, 4), "lon": round(lon, 4)}
        preferred = b["rank"]["value"].endswith("PreferredRank")
        if iso in CHOICE:
            if cap.startswith(CHOICE[iso]):
                rows[iso] = cand
        elif iso not in rows or preferred:
            rows[iso] = cand
    for iso, (lat, lon) in COORD.items():
        rows[iso].update(lat=lat, lon=lon)
    for iso in NO_TOUR:
        rows[iso]["tour"] = False
    out = sorted(list(rows.values()) + EXTRA, key=lambda r: r["cc"])
    FLAGS.mkdir(parents=True, exist_ok=True)
    for r in out:
        path = FLAGS / f"{r['cc']}.png"
        if not path.exists():
            path.write_bytes(fetch(f"https://flagcdn.com/w160/{r['cc']}.png"))
            time.sleep(0.1)
    OUT.write_text(json.dumps(out, ensure_ascii=False, indent=0) + "\n", encoding="utf-8")
    print(f"{len(out)} capitales, drapeaux dans {FLAGS}")

    # pays d'immatriculation d'un avion d'après son adresse OACI (24 bits)
    import re
    known = {r["cc"] for r in out}
    src = fetch(ICAO_SRC).decode()
    ranges = [[int(a, 16), int(b, 16), cc] for a, b, cc in re.findall(
        r'start:\s*0x([0-9A-Fa-f]+),\s*end:\s*0x([0-9A-Fa-f]+),[^}]*country_code:\s*"([a-z]{2})"', src)
        if cc in known]
    ICAO_OUT.write_text(json.dumps(ranges, separators=(",", ":")) + "\n")
    print(f"{len(ranges)} blocs d'adresses OACI")


if __name__ == "__main__":
    main()
