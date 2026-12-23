#!/usr/bin/env python3
"""Build src/data/places.json, the place-name index for the map's "Find" box.

    python3 scripts/build_places.py PATH/TO/MM.txt

MM.txt comes from GeoNames' Myanmar extract (https://download.geonames.org/export/dump/MM.zip,
CC BY 4.0, credit "GeoNames"). The raw file is not kept in this repository; download it again to rebuild.
Extra names that GeoNames lacks (spellings used in reporting, Chinese or Burmese names) come from
src/data/place_aliases.json and are added to the matching GeoNames feature.

Output format (compact; see CLAUDE.md "Place-name search"):
  {"v":1, "source":..., "built":"YYYY-MM-DD", "T":[type labels], "A":[states/regions], "W":[townships/districts],
   "p":[[name, lat, lon, T-index, A-index|-1, W-index|-1, "alt|alt|...", rank], ...]}
rank: 0 ordinary, 1 populated place with population or a mining-area state, 2 township/district seat or
admin area, 3 state capital or state. The page adds it to the match score.
"""
import csv, datetime, json, pathlib, re, sys, unicodedata

ROOT = pathlib.Path(__file__).resolve().parent.parent
OUT = ROOT / "src/data/places.json"
ALIASES = ROOT / "src/data/place_aliases.json"

LABEL = {
    "PPL": "Village or town", "PPLA": "State or region capital", "PPLA2": "District seat", "PPLA3": "Township seat",
    "PPLC": "National capital", "PPLX": "Part of a town", "PPLQ": "Abandoned village", "PPLL": "Locality",
    "PPLW": "Destroyed village", "PPLF": "Farm village", "PPLR": "Religious settlement", "PPLS": "Villages",
    "LCTY": "Locality", "ADM1": "State or region", "ADM2": "District", "ADM2H": "Former district", "ADM3": "Township",
    "ADM4": "Admin area", "ADMD": "Admin area", "PCLI": "Country",
    "STM": "Stream or river", "STMD": "Distributary", "STMI": "Intermittent stream", "STMA": "Anabranch",
    "STMX": "Section of stream", "STMC": "Canalised stream", "STMM": "Stream mouth", "CRKT": "Tidal creek",
    "CNFL": "Confluence", "LK": "Lake", "LKS": "Lakes", "RSV": "Reservoir", "MRSH": "Marsh", "SWMP": "Swamp",
    "CNL": "Canal", "DTCH": "Ditch", "FLLS": "Waterfall", "SPNG": "Spring", "RPDS": "Rapids", "WTLD": "Wetland",
    "MT": "Mountain", "MTS": "Mountains", "HLL": "Hill", "HLLS": "Hills", "PK": "Peak", "RDGE": "Ridge",
    "PASS": "Pass", "SPUR": "Spur", "VAL": "Valley", "CLF": "Cliff", "SCRP": "Escarpment", "PLAT": "Plateau",
    "MESA": "Mesa", "RK": "Rock", "RKS": "Rocks", "ISL": "Island", "ISLS": "Islands", "PT": "Point",
    "HDLD": "Headland", "CAPE": "Cape", "BCH": "Beach", "RESF": "Reserved forest", "FRST": "Forest",
    "RESN": "Nature reserve", "AIRP": "Airport", "AIRF": "Airfield", "AIRB": "Air base", "AIRH": "Heliport",
    "AIRQ": "Abandoned airfield", "RSTN": "Railway station", "RRQ": "Railway siding", "BUSTN": "Bus station",
    "RD": "Road", "BDG": "Bridge", "DAM": "Dam", "MN": "Mine", "PGDA": "Pagoda", "TMPL": "Temple",
    "MSTY": "Monastery", "SHRN": "Shrine", "SCH": "School", "UNIV": "University", "HSP": "Hospital",
    "CMP": "Camp", "RHSE": "Rest house", "HTL": "Hotel", "MKT": "Market", "BLDG": "Building", "RUIN": "Ruin",
}
CLASS_LABEL = {"A": "Admin area", "H": "Water feature", "L": "Area", "P": "Populated place", "R": "Road or railway",
               "S": "Building or site", "T": "Terrain feature", "V": "Forest"}
MINING_STATES = {"Kachin State", "Shan State"}


def asciikey(s):
    return re.sub(r"[^a-z0-9]", "", unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode().lower())


def keep_alt(a, name):
    """Drop alternates that add nothing: blanks, links, very long strings and duplicates of the name."""
    a = a.strip()
    if not a or len(a) > 60 or a.startswith("http"):
        return False
    if re.search(r"[\u1000-\u109f\uaa60-\uaa7f\u4e00-\u9fff]", a):  # Burmese, Shan or Chinese script: always keep
        return True
    if re.search(r"[^\x00-\u024f\u1e00-\u1eff ]", a):  # other scripts (Arabic, Cyrillic, ...): not useful here
        return False
    return asciikey(a) != asciikey(name)


def main():
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    rows = list(csv.reader(open(sys.argv[1], encoding="utf-8"), delimiter="\t", quoting=csv.QUOTE_NONE))
    adm1 = {r[10]: r[1] for r in rows if r[7] == "ADM1"}
    adm2 = {r[11]: re.sub(r"\s+District$", "", r[1]) + " District" for r in rows if r[7] == "ADM2" and r[11]}
    adm3 = {r[12]: re.sub(r"\s+Township$", "", r[1]) + " Township" for r in rows if r[7] == "ADM3" and r[12]}
    aliases = json.loads(ALIASES.read_text(encoding="utf-8"))["aliases"] if ALIASES.exists() else []
    extra, over = {}, {}
    for a in aliases:
        extra.setdefault(str(a["geonameid"]), []).extend(a["names"])
        over[str(a["geonameid"])] = a

    T, A, W, ti, ai, wi, out = [], [], [], {}, {}, {}, []
    def idx(lst, d, v):
        if v not in d:
            d[v] = len(lst); lst.append(v)
        return d[v]

    seen_ids = set()
    for r in rows:
        gid, name, code, cls = r[0], r[1], r[7], r[6]
        seen_ids.add(gid)
        label = LABEL.get(code, CLASS_LABEL.get(cls, "Place"))
        state = adm1.get(r[10]) or over.get(gid, {}).get("state")
        place = adm3.get(r[12]) or adm2.get(r[11])
        if code in ("ADM1", "ADM2", "ADM3"):  # an admin area's own name is enough context
            place = None
        alts, seen = [], {asciikey(name)}
        for a in r[3].split(",") + extra.get(gid, []):
            if keep_alt(a, name):
                k = asciikey(a) or a.replace(" ", "")
                if k not in seen:
                    seen.add(k); alts.append(a.strip())
        pop = int(r[14] or 0)
        rank = 3 if code in ("PPLA", "PPLC", "ADM1") else 2 if code in ("PPLA2", "PPLA3", "ADM2", "ADM3") else \
            1 if (pop > 0 or state in MINING_STATES) and cls == "P" else 0
        rank = max(rank, over.get(gid, {}).get("rank", 0))
        out.append([name, round(float(r[4]), 4), round(float(r[5]), 4), idx(T, ti, label),
                    idx(A, ai, state) if state else -1, idx(W, wi, place) if place else -1, "|".join(alts), rank])
    missing = sorted(set(extra) - seen_ids)
    if missing:
        sys.exit(f"place_aliases.json names GeoNames ids not in the file: {missing}")
    doc = {"v": 1, "source": "GeoNames Myanmar extract (geonames.org, CC BY 4.0)",
           "built": datetime.date.today().isoformat(), "T": T, "A": A, "W": W, "p": out}
    OUT.write_text(json.dumps(doc, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(f"wrote {OUT.relative_to(ROOT)}: {len(out)} places, {sum(1 for p in out if p[6])} with other names, "
          f"{len(aliases)} alias entries, {OUT.stat().st_size:,} bytes")


if __name__ == "__main__":
    main()
