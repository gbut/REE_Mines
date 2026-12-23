#!/usr/bin/env python3
"""Build src/data/places.json, the place-name index for the map's "Find" box.

    python3 scripts/build_places.py --geonames MM.txt [--osm OSM_DIR] [--mimu FILE.xlsm ...]

Sources (none of the raw files are kept in this repository; download them again to rebuild):
  --geonames  GeoNames' Myanmar extract, MM.txt from https://download.geonames.org/export/dump/MM.zip
              (CC BY 4.0, credit "GeoNames"). Used for all of Burma.
  --osm       A folder holding the Geofabrik "free" shapefiles for Myanmar
              (https://download.geofabrik.de/asia/myanmar.html; only the gis_osm_{places,places_a,natural,natural_a,
              waterways,water_a,transport,transport_a}_free_1 layers are read). OpenStreetMap data, ODbL 1.0,
              credit "© OpenStreetMap contributors".
  --mimu      MIMU Place Code workbooks (e.g. "Myanmar PCodes Release_9.7_Jan2026_Kachin.xlsm" from
              https://themimu.info/gis-resources). Free to use with attribution to MIMU, not for commercial use.
OSM and MIMU are added only for Kachin and Shan states plus a strip about 35 km wide across the border (the
dashboard's area); the rest of Burma is GeoNames only.

Records for the same place from different sources are merged when they share a name (Latin spelling, a looser
romanisation key, or the Burmese/Chinese spelling) and lie close together (populated places 4.5 km, water 15 km,
others 2 km). MIMU villages without coordinates are placed only when exactly one OSM place with the same Burmese name
lies within 25 km of the middle of their township. Places with only a Chinese name (OSM, on the Yunnan side) are given a pinyin name made with
pypinyin (pip install pypinyin); the Chinese is kept as another name. Extra names from src/data/place_aliases.json are added to
GeoNames features (by geonameid) or OSM features (by their exact OSM name, osm_name) before merging.

Output (compact; see CLAUDE.md "Place-name search"):
  {"v":2, "source":..., "built":"YYYY-MM-DD", "S":[source names], "T":[type labels], "A":[states/areas],
   "W":[townships/districts], "p":[[name, lat, lon, T-index, A-index|-1, W-index|-1, "alt|alt|...", rank, sources]]}
rank 0-3 is added to the match score in the page; sources is a bit mask over S (1 GeoNames, 2 OSM, 4 MIMU).
"""
import argparse, collections, csv, datetime, json, math, pathlib, re, sys, unicodedata

ROOT = pathlib.Path(__file__).resolve().parent.parent
OUT = ROOT / "src/data/places.json"
ALIASES = ROOT / "src/data/place_aliases.json"
G, O, M = 1, 2, 4
SOURCES = ["GeoNames", "OpenStreetMap", "MIMU"]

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
# OSM fclass -> (label, merge class); fclasses not listed are skipped (bus stops, named trees, drains, docks, ...)
OSM_TYPE = {
    "national_capital": ("National capital", "P"), "city": ("City", "P"), "town": ("Town", "P"),
    "village": ("Village", "P"), "hamlet": ("Hamlet", "P"), "suburb": ("Part of a town", "P"),
    "locality": ("Locality", "P"), "island": ("Island", "T"),
    "peak": ("Peak", "T"), "volcano": ("Volcano", "T"), "cave_entrance": ("Cave", "T"), "spring": ("Spring", "H"),
    "beach": ("Beach", "T"),
    "river": ("River", "H"), "stream": ("Stream", "H"), "canal": ("Canal", "H"),
    "water": ("Lake or pond", "H"), "reservoir": ("Reservoir", "H"), "wetland": ("Wetland", "H"),
    "wetland_swamp": ("Wetland", "H"), "wetland_marsh": ("Wetland", "H"),
    "railway_station": ("Railway station", "S"), "airport": ("Airport", "S"), "airfield": ("Airfield", "S"),
    "helipad": ("Helipad", "S"), "ferry_terminal": ("Ferry terminal", "S"), "bus_station": ("Bus station", "S"),
}
MERGE_KM = {"P": 4.5, "H": 15.0, "T": 2.0, "S": 2.0, "A": 0.0}
MINING_STATES = {"Kachin State", "Shan State"}
BURMESE = re.compile(r"[\u1000-\u109f\uaa60-\uaa7f\ua9e0-\ua9ff]")
HAN = re.compile(r"[\u3400-\u9fff]")
NONLATIN = re.compile(r"[\u1000-\u109f\uaa60-\uaa7f\ua9e0-\ua9ff\u3400-\u9fff\u0e00-\u0e7f]")


# ---------- names and keys ----------
def asciikey(s):
    return re.sub(r"[^a-z0-9]", "", unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode().lower())


def loosekey(k):  # same folding as the page's lkey()
    k = k.replace("ng", "n")
    k = re.sub(r"hp|ph|bh|b", "p", k); k = re.sub(r"hk|kh|gh|g", "k", k)
    k = re.sub(r"ht|th|dh|d", "t", k); k = re.sub(r"hs|sh", "s", k)
    k = re.sub(r"([aeiou])r(?![aeiou])", r"\1", k)
    k = re.sub(r"oe$", "o", k)
    return re.sub(r"(.)\1+", r"\1", k)


GENERIC_EN = re.compile(r"\b(village|town|township|district|city|hamlet)\b", re.I)
GENERIC_MY = re.compile(r"(ကျေးရွာ|ရွာ|မြို့နယ်|မြို့|ခရိုင်|镇|乡)$")  # Burmese village/town/township/district; Chinese town/township


def skeleton(loose):
    """Consonant outline of a loose key (Kadutkon and Ka Dut Kone both give 'kttkn'); vowels, y, w and h dropped."""
    return re.sub(r"(.)\1+", r"\1", re.sub(r"[aeiouywh]", "", loose))


def keys(name):
    """Matching keys for one name. Exact: ('a', ascii spelling) for Latin names, ('m', original script) otherwise.
    Fuzzy, used only at short range: ('l', loose romanisation key), ('s', consonant skeleton, 3+ letters), and the
    same keys with any bracketed part removed (so "Aung Thar (2 Miles)" meets "Aung Thar", but "Pang War (Upper)"
    and "Pang War (Lower)" stay apart)."""
    out = set()
    for n, exact in ((name, True), (re.sub(r"\(.*?\)", " ", name).strip(), False)):
        if not n:
            continue
        if NONLATIN.search(n):
            k = re.sub(r"[\s\u200b\u200c\u200d\u00a0]", "", n)
            k = GENERIC_MY.sub("", k) or k
            if k:
                out.add(("m" if exact else "l", k))
            continue
        a = asciikey(GENERIC_EN.sub(" ", n)) or asciikey(n)
        if not a:
            continue
        lk = loosekey(a)
        out |= {("a" if exact else "l", a), ("l", lk)}
        sk = skeleton(lk)
        if len(sk) >= 3:
            out.add(("s", a[0] + sk))
    return out


def allkeys(names):
    return set().union(*[keys(n) for n in names]) if names else set()


def split_scripts(n):
    """OSM names in the Wa and Kokang areas often hold a Burmese and a Chinese name in one field
    ("ပန်ခမ်း 邦康"); split them so each can match its own script."""
    if BURMESE.search(n) and HAN.search(n):
        my = " ".join(re.findall(r"[\u1000-\u109f\uaa60-\uaa7f\ua9e0-\ua9ff][\u1000-\u109f\uaa60-\uaa7f\ua9e0-\ua9ff\u200b\u200c\s()]*", n)).strip()
        zh = "".join(re.findall(r"[\u3400-\u9fff]+", n))
        return [x for x in (my, zh) if x]
    return [n]


def split_names(*vals):
    out = []
    for v in vals:
        if v is None:
            continue
        for part in re.split(r"\s*/\s*", str(v).replace("\u200b", "").strip()):
            for part in split_scripts(part.strip()):
                part = part.strip()
                if part and part.lower() not in ("none", "n/a", "na", "-") and part not in out:
                    out.append(part)
    return out


def keep_alt(a, name):
    a = a.strip()
    if not a or len(a) > 60 or a.startswith("http"):
        return False
    if NONLATIN.search(a):
        return True
    if re.search(r"[^\x00-\u024f\u1e00-\u1eff ]", a):  # other scripts (Arabic, Cyrillic, ...): not useful here
        return False
    return asciikey(a) != asciikey(name)


# Generic words that Chinese place-name pinyin writes as a separate word (GB/T 16159 style: 片马镇 -> Pianma Zhen)
HAN_GENERIC = set("镇乡村寨街山岭峰坡梁河江溪沟湖塘桥站口坪洞湾")


def pinyin_name(han):
    """Pinyin for a Chinese place name: syllables joined, apostrophe before a vowel-initial syllable (Xi'an),
    a trailing generic word (town, village, mountain, river...) split off and capitalised."""
    from pypinyin import lazy_pinyin, Style
    def word(chars):
        out = ""
        for syl in lazy_pinyin(chars, style=Style.NORMAL, v_to_u=True, errors="default"):
            if out and syl[:1] in "aeo" and out[-1:].isalpha():
                out += "'"
            out += syl
        return out[:1].upper() + out[1:]
    han = han.strip()
    if len(han) >= 3 and han[-1] in HAN_GENERIC and HAN.match(han[-2]):
        return f"{word(han[:-1])} {word(han[-1])}"
    return word(han)


def km(a, b, c, d):
    return math.hypot((c - a) * 111.0, (d - b) * 111.0 * math.cos(math.radians(a)))


# ---------- the area where OSM and MIMU are used ----------
class Region:
    def __init__(self):
        from shapely.geometry import shape, Point
        from shapely.ops import unary_union
        from shapely.prepared import prep
        self.Point = Point
        adm = {f["properties"]["name"]: shape(f["geometry"])
               for f in json.loads((ROOT / "src/data/admin1.json").read_text())["features"]}
        ks = unary_union([adm["Kachin State"], adm["Shan State"]])
        mm = shape(json.loads((ROOT / "src/data/sites_snapshot.json").read_text())["mm"])
        self.area = prep(ks.buffer(0.32).difference(mm.difference(ks.buffer(0.01))))
        self.mm, self.ks, self.mmb = prep(mm), ks, mm.boundary
        self.kachin, self.shan, self.yunnan = prep(adm["Kachin State"]), prep(adm["Shan State"]), prep(adm["Yunnan Province"])
        self.kachin_s, self.shan_s = adm["Kachin State"], adm["Shan State"]

    def inside(self, lat, lon):
        return self.area.contains(self.Point(lon, lat))

    def state(self, lat, lon, script=""):
        p = self.Point(lon, lat)
        if self.kachin.contains(p):
            return "Kachin State"
        if self.shan.contains(p):
            return "Shan State"
        if self.mm.contains(p):
            return None
        if self.mmb.distance(p) < 0.05:  # ~5 km: the 1:10m border line is too coarse to say which side,
            if script == "my":  # so go by the script of the name: Burmese names belong to the Burmese side
                return "Kachin State" if self.kachin_s.distance(p) <= self.shan_s.distance(p) else "Shan State"
            if script == "han" and self.yunnan.contains(p):
                return "Yunnan, China"
            return "Burma–China border area" if self.yunnan.contains(p) else "Border area"
        return "Yunnan, China" if self.yunnan.contains(p) else "Outside Burma"


# ---------- readers ----------
def read_geonames(path):
    rows = list(csv.reader(open(path, encoding="utf-8"), delimiter="\t", quoting=csv.QUOTE_NONE))
    adm1 = {r[10]: r[1] for r in rows if r[7] == "ADM1"}
    adm2 = {r[11]: re.sub(r"\s+District$", "", r[1]) + " District" for r in rows if r[7] == "ADM2" and r[11]}
    adm3 = {r[12]: re.sub(r"\s+Township$", "", r[1]) + " Township" for r in rows if r[7] == "ADM3" and r[12]}
    aliases = json.loads(ALIASES.read_text(encoding="utf-8"))["aliases"] if ALIASES.exists() else []
    over = {str(a.get("geonameid")): a for a in aliases if a.get("geonameid")}
    over = {k: v for k, v in over.items() if k != "None"}
    missing = sorted(set(over) - {r[0] for r in rows})
    if missing:
        sys.exit(f"place_aliases.json names GeoNames ids not in the file: {missing}")
    out = []
    for r in rows:
        gid, name, code, cls = r[0], r[1], r[7], r[6]
        o = over.get(gid, {})
        state = adm1.get(r[10]) or o.get("state")
        place = None if code in ("ADM1", "ADM2", "ADM3") else (adm3.get(r[12]) or adm2.get(r[11]))
        pop = int(r[14] or 0)
        rank = 3 if code in ("PPLA", "PPLC", "ADM1") else 2 if code in ("PPLA2", "PPLA3", "ADM2", "ADM3") else \
            1 if (pop > 0 or state in MINING_STATES) and cls == "P" else 0
        mclass = "A" if cls == "A" else "P" if cls == "P" else "H" if cls == "H" else "S" if cls in "SR" else "T"
        names = [name] + [x for x in r[3].split(",") if x.strip()] + o.get("names", [])
        out.append(dict(names=names, lat=float(r[4]), lon=float(r[5]), label=LABEL.get(code, CLASS_LABEL.get(cls, "Place")),
                        cls=mclass, state=state, place=place, rank=max(rank, o.get("rank", 0)), src=G))
    return out, len(aliases)


def read_osm(folder, region):
    import shapefile
    folder = pathlib.Path(folder)
    pts, lines = [], collections.defaultdict(list)
    for layer in ("places", "places_a", "natural", "natural_a", "transport", "transport_a", "water_a", "waterways"):
        path = folder / f"gis_osm_{layer}_free_1"
        if not path.with_suffix(".shp").exists():
            print(f"  (no {path.name}, skipped)")
            continue
        rd = shapefile.Reader(str(path), encoding="utf-8")
        for i, rec in enumerate(rd.iterRecords()):
            name, fc = (rec["name"] or "").strip(), rec["fclass"]
            if not name or fc not in OSM_TYPE:
                continue
            try:
                shp = rd.shape(i)
            except shapefile.ShapefileException:  # a few features have empty geometry
                continue
            if not shp.points:
                continue
            label, cls = OSM_TYPE[fc]
            if layer == "waterways":  # rivers come in many pieces; joined below by shared ends
                lines[(name, label)].append([(y, x) for x, y in shp.points])
                continue
            if layer.endswith("_a"):
                xs = [p[0] for p in shp.points]; ys = [p[1] for p in shp.points]
                lon, lat = sum(xs) / len(xs), sum(ys) / len(ys)
            else:
                lon, lat = shp.points[0]
            pts.append((name, label, cls, lat, lon, fc, None))
    # waterways: join same-named pieces whose ends meet (within ~1 km) into one river; one point per river, at its
    # vertex nearest the middle, keeping a sample of its vertices so a GeoNames point anywhere along it can match.
    for (name, label), pieces in lines.items():
        parent = list(range(len(pieces)))
        def find(i):
            while parent[i] != i:
                parent[i] = parent[parent[i]]; i = parent[i]
            return i
        ends = collections.defaultdict(list)
        for i, pc in enumerate(pieces):
            for y, x in (pc[0], pc[-1]):
                ends[(round(y / 0.01), round(x / 0.01))].append(i)
        for (cy, cx), ids in list(ends.items()):
            for dy in (-1, 0, 1):
                for dx in (-1, 0, 1):
                    for j in ends.get((cy + dy, cx + dx), ()):
                        parent[find(j)] = find(ids[0])
        groups = collections.defaultdict(list)
        for i, pc in enumerate(pieces):
            groups[find(i)].extend(pc)
        for verts in groups.values():
            cy, cx = sum(p[0] for p in verts) / len(verts), sum(p[1] for p in verts) / len(verts)
            lat, lon = min(verts, key=lambda p: km(p[0], p[1], cy, cx))
            pts.append((name, label, "H", lat, lon, "river", verts[::max(1, len(verts) // 200)]))
    osm_alias = {a["osm_name"]: a for a in json.loads(ALIASES.read_text(encoding="utf-8"))["aliases"] if a.get("osm_name")} \
        if ALIASES.exists() else {}
    out = []
    for name, label, cls, lat, lon, fc, verts in pts:
        if not region.inside(lat, lon):
            continue
        al = osm_alias.get(name, {})
        st = region.state(lat, lon, "my" if BURMESE.search(name) else "han" if HAN.search(name) else "")
        rank = 2 if fc in ("city", "town", "national_capital") else 1 if cls == "P" and st in MINING_STATES else 0
        out.append(dict(names=split_names(name) + al.get("names", []), lat=lat, lon=lon, label=label, cls=cls,
                        state=st, place=None, rank=max(rank, al.get("rank", 0)), src=O, verts=verts))
    return out


def read_mimu(paths):
    import openpyxl
    placed, unplaced = [], []
    for path in paths:
        wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
        for sheet, kind in (("04_Town", "town"), ("_07_Village", "village")):
            rows = list(wb[sheet].iter_rows(values_only=True))
            hi = next(i for i, r in enumerate(rows) if r and "Longitude" in r)
            ix = {k: i for i, k in enumerate(rows[hi]) if k}
            col = lambda r, k: r[ix[k]] if k in ix and ix[k] < len(r) else None
            for r in rows[hi + 1:]:
                if not r or not col(r, "Tsp_Pcode"):
                    continue
                if kind == "village":
                    if str(col(r, "MIMU_Village_Mapping_Status") or "").strip() != "Active":
                        continue
                    names = split_names(col(r, "Village_Name_Eng"), col(r, "Village_Name_MMR"),
                                        col(r, "Commonly_Used_Local_Vlg_Name_Eng"),
                                        col(r, "Commonly_Used_Local_Vlg_Name_Mya"), col(r, "Previous_Village_Name_Eng"))
                    label = "Village"
                else:
                    names = split_names(re.sub(r"\s+Town$", "", str(col(r, "Town_Name_Eng") or "")), col(r, "Town_Name_MMR"))
                    label = "Town"
                if not names:
                    continue
                sr = str(col(r, "SR_Name_Eng") or "")
                state = "Kachin State" if sr.startswith("Kachin") else "Shan State" if sr.startswith("Shan") else sr
                tsp = re.sub(r"\s*\(.*?\)", "", str(col(r, "Township_Name_Eng") or "")).strip()
                lon, lat = col(r, "Longitude"), col(r, "Latitude")
                d = dict(names=names, label=label, cls="P", state=state, place=f"{tsp} Township" if tsp else None,
                         rank=2 if kind == "town" else 1, src=M, tsp=col(r, "Tsp_Pcode"))
                if isinstance(lon, (int, float)) and isinstance(lat, (int, float)) and 90 < lon < 103 and 9 < lat < 29:
                    d.update(lat=float(lat), lon=float(lon)); placed.append(d)
                else:
                    unplaced.append(d)
    return placed, unplaced


# ---------- merging ----------
class Index:
    CELL = 0.05  # degrees, about 5 km

    def __init__(self):
        self.recs, self.grid = [], collections.defaultdict(list)

    def cell(self, lat, lon):
        return int(math.floor(lat / self.CELL)), int(math.floor(lon / self.CELL))

    def add(self, r):
        r.update(keys=allkeys(r["names"]), srcs=r["src"], coords={r["src"]: (r["lat"], r["lon"])},
                 labels={r["src"]: r["label"]}, primary={r["src"]: r["names"][0]})
        self.recs.append(r); self.grid[self.cell(r["lat"], r["lon"])].append(r)

    def near(self, lat, lon, radius_km):
        n = int(radius_km / 5) + 1
        cy, cx = self.cell(lat, lon)
        for dy in range(-n, n + 1):
            for dx in range(-n, n + 1):
                yield from self.grid.get((cy + dy, cx + dx), ())

    def match(self, r, same_source_ok=False):
        lim = MERGE_KM[r["cls"]]
        if not lim:
            return None
        rk = allkeys(r["names"]); exact = {k for k in rk if k[0] in "am"}
        best, bd = None, 1e9
        verts = r.get("verts") or [(r["lat"], r["lon"])]
        cands = {id(c): c for v in verts[::max(1, len(verts) // 40)] for c in self.near(v[0], v[1], lim)}.values() \
            if len(verts) > 1 else self.near(r["lat"], r["lon"], lim)
        for c in cands:
            if c["cls"] != r["cls"] or (c["srcs"] & r["src"] and not same_source_ok):
                continue
            d = min(km(v[0], v[1], c["lat"], c["lon"]) for v in verts) if len(verts) > 1 else km(r["lat"], r["lon"], c["lat"], c["lon"])
            if d > lim or d >= bd:
                continue
            common = {k[0] for k in rk & c["keys"]}
            if common & {"a", "m"} or (d <= 1.5 and "l" in common) or (d <= 1.0 and "s" in common):
                best, bd = c, d
        return best

    def merge(self, c, r):
        c["names"] += [n for n in r["names"] if n not in c["names"]]
        c["keys"] |= allkeys(r["names"])
        c["srcs"] |= r["src"]; c["rank"] = max(c["rank"], r["rank"])
        c["labels"].setdefault(r["src"], r["label"]); c["primary"].setdefault(r["src"], r["names"][0])
        if "lat" in r:
            c["coords"].setdefault(r["src"], (r["lat"], r["lon"]))
        if r.get("place") and (r["src"] == M or not c.get("place")):
            c["place"] = r["place"]
        if r.get("state") in MINING_STATES or not c.get("state"):
            c["state"] = r.get("state") or c.get("state")
        if r.get("tsp"):
            c["tsp"] = r["tsp"]


def finish(c):
    """Pick the coordinate, type and display name of a merged record (MIMU first for villages, then OSM, then GeoNames)."""
    order = (M, O, G) if c["cls"] == "P" else (O, G, M)
    c["lat"], c["lon"] = next(c["coords"][s] for s in order if s in c["coords"])
    c["label"] = next(c["labels"][s] for s in order if s in c["labels"])
    latin = [c["primary"][s] for s in (M, G, O) if s in c["primary"] and not NONLATIN.search(c["primary"][s])]
    latin += [n for n in c["names"] if not NONLATIN.search(n)]
    c["display"] = latin[0] if latin else c["names"][0]
    han = [n for n in c["names"] if HAN.search(n) and not BURMESE.search(n)]
    if not latin and han:
        # no Latin name but a Chinese one (Yunnan side, and Wa/Kokang places named in Burmese and Chinese):
        # show and search a pinyin name; the Chinese and Burmese stay among the other names
        c["display"] = pinyin_name(han[0])


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("geonames_pos", nargs="?", help=argparse.SUPPRESS)
    ap.add_argument("--geonames"); ap.add_argument("--osm"); ap.add_argument("--mimu", nargs="*", default=[])
    a = ap.parse_args()
    gpath = a.geonames or a.geonames_pos
    if not gpath:
        ap.error("--geonames MM.txt is required")
    gn, n_alias = read_geonames(gpath)
    idx = Index()
    for r in gn:
        idx.add(r)
    stats = collections.Counter(geonames=len(gn))
    region = Region() if (a.osm or a.mimu) else None
    unplaced = []
    if a.mimu:
        placed, unplaced = read_mimu(a.mimu)
        for r in placed:
            c = idx.match(r)
            if c: idx.merge(c, r); stats["mimu merged into existing"] += 1
            else: idx.add(r); stats["mimu new"] += 1
    if a.osm:
        for r in read_osm(a.osm, region):
            c = idx.match(r) or (idx.match(r, same_source_ok=True) if r["cls"] == "P" else None)
            if c: idx.merge(c, r); stats["osm merged into existing"] += 1
            else: idx.add(r); stats["osm new"] += 1
    if unplaced:  # MIMU villages without coordinates: place them on a lone OSM namesake near the middle of their township
        mid = collections.defaultdict(list)
        for c in idx.recs:
            if M in c["coords"] and c.get("tsp"):
                mid[c["tsp"]].append(c["coords"][M])
        mid = {t: (sorted(p[0] for p in ps)[len(ps) // 2], sorted(p[1] for p in ps)[len(ps) // 2]) for t, ps in mid.items()}
        for r in unplaced:
            my = {k for k in allkeys(r["names"]) if k[0] == "m"}
            if r["tsp"] not in mid or not my or not a.osm:
                stats["mimu without coordinates, left out"] += 1; continue
            ty, tx = mid[r["tsp"]]
            cands = [c for c in idx.near(ty, tx, 25) if c["cls"] == "P" and c["srcs"] & O and not c["srcs"] & M
                     and km(ty, tx, c["lat"], c["lon"]) <= 25 and my & c["keys"]]
            if len(cands) == 1:
                idx.merge(cands[0], r); stats["mimu without coordinates, placed on an OSM namesake"] += 1
            else:
                stats["mimu without coordinates, left out"] += 1

    T, A, W, ti, ai, wi, out = [], [], [], {}, {}, {}, []
    def ix(lst, d, v):
        if v not in d:
            d[v] = len(lst); lst.append(v)
        return d[v]
    for c in idx.recs:
        finish(c)
        name = c["display"]
        alts, seen = [], {asciikey(name) or re.sub(r"\s+", "", name)}
        for n in c["names"]:
            if keep_alt(n, name):
                k = asciikey(n) if not NONLATIN.search(n) else re.sub(r"\s+", "", n)
                if k and k not in seen:
                    seen.add(k); alts.append(n.strip())
        state = c.get("state")
        out.append([name, round(c["lat"], 4), round(c["lon"], 4), ix(T, ti, c["label"]),
                    ix(A, ai, state) if state else -1, ix(W, wi, c["place"]) if c.get("place") else -1,
                    "|".join(alts), c["rank"], c["srcs"]])
    desc = {G: "GeoNames (CC BY 4.0)", O: "© OpenStreetMap contributors (ODbL 1.0)", M: "MIMU Place Codes"}
    used = [s for s in (G, O, M) if any(r[8] & s for r in out)]
    doc = {"v": 2, "source": "; ".join(desc[s] for s in used), "built": datetime.date.today().isoformat(),
           "S": SOURCES, "T": T, "A": A, "W": W, "p": out}
    OUT.write_text(json.dumps(doc, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(f"wrote {OUT.relative_to(ROOT)}: {len(out)} places ({n_alias} alias entries), {OUT.stat().st_size:,} bytes")
    for k, v in stats.items():
        print(f"  {k}: {v}")
    combo = collections.Counter("+".join(SOURCES[i] for i in range(3) if r[8] & (1 << i)) for r in out)
    print("  records by source:", dict(combo))


if __name__ == "__main__":
    main()
