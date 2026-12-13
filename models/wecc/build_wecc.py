"""Build a reduced PYPOWER model of the US part of the Western Interconnection

Syntax: python3 build_wecc.py [--data DIR] [--buses N] [--output DIR] [--download]

Builds a case of no more than N buses (default 750) from public data and
writes `wecc.glm`, `wecc_ba.csv`, `wecc_geodata.csv`, `wecc_cost.csv`,
`wecc_storage.csv` and `wecc_gentypes.csv` in the
output folder (default: the folder of this script). `--download` fetches the
source data into the data folder (default `./data`) first; see README.md for
the sources and the method.

Requires `numpy`, `pandas`, `openpyxl`, `scipy`, `scikit-learn` and Eudoxys
`ppedit` (with `pypower8`), which writes the GLM file and solves the case.
"""

import argparse
import csv
import json
import math
import os
import sys
import time
import urllib.parse
import urllib.request
import zipfile

import numpy as np
import pandas as pd
from scipy.spatial import cKDTree
from sklearn.cluster import KMeans

# ---------------------------------------------------------------------------
# sources
# ---------------------------------------------------------------------------

EIA860_URL = "https://www.eia.gov/electricity/data/eia860/xls/eia8602025.zip"
EIA861_URL = "https://www.eia.gov/electricity/data/eia861/zip/f8612025.zip"
CENSUS_URL = "https://www2.census.gov/geo/docs/reference/cenpop2020/county/CenPop2020_Mean_CO.txt"
TRACT_URL = "https://www2.census.gov/geo/docs/reference/cenpop2020/tract/CenPop2020_Mean_TR.txt"
GAZETTEER_URL = ("https://www2.census.gov/geo/docs/maps-data/data/gazetteer/2020_Gazetteer/"
    "2020_Gaz_counties_national.zip")
HIFLD_URL = ("https://arcgis.netl.doe.gov/server/rest/services/Hosted/"
    "Energy_Transition_Atlas_493d6/FeatureServer/18/query")
YEAR = 2025
HOURS = 8760

# EIA-930 balancing authorities in the Western Interconnection (US side;
# the Canadian and Mexican BAs, BCHA, AESO and CFE, report no EIA-860 plants)
WECC_BA = {
    "AVA": "Avista",
    "AVRN": "Avangrid Renewables",
    "AZPS": "Arizona Public Service",
    "BANC": "Balancing Authority of Northern California",
    "BPAT": "Bonneville Power Administration",
    "CHPD": "PUD No. 1 of Chelan County",
    "CISO": "California ISO",
    "DEAA": "Arlington Valley",
    "DOPD": "PUD No. 1 of Douglas County",
    "EPE": "El Paso Electric",
    "GCPD": "PUD No. 2 of Grant County",
    "GRID": "Gridforce Energy Management",
    "GRIF": "Griffith Energy",
    "GRIS": "Gridforce South",
    "GWA": "NaturEner Power Watch",
    "HGMA": "New Harquahala Generating",
    "IID": "Imperial Irrigation District",
    "IPCO": "Idaho Power",
    "LDWP": "Los Angeles Department of Water and Power",
    "NEVP": "Nevada Power",
    "NWMT": "NorthWestern Energy",
    "PACE": "PacifiCorp East",
    "PACW": "PacifiCorp West",
    "PGE": "Portland General Electric",
    "PNM": "Public Service Company of New Mexico",
    "PSCO": "Public Service Company of Colorado",
    "PSEI": "Puget Sound Energy",
    "SCL": "Seattle City Light",
    "SRP": "Salt River Project",
    "TEPC": "Tucson Electric Power",
    "TIDC": "Turlock Irrigation District",
    "TPWR": "City of Tacoma",
    "WACM": "WAPA Rocky Mountain",
    "WALC": "WAPA Desert Southwest",
    "WAUW": "WAPA Upper Great Plains West",
    "WWA": "NaturEner Wind Watch",
}
ERCOT_BA = {"ERCO"}

# HVDC lines inside the Western Interconnection: name, from terminal (lat,
# lon), to terminal (lat, lon), rating (MW). The terminals are the ends of
# the HIFLD lines. Ratings: BPA (Pacific DC Intertie after its 2016
# upgrade), LADWP (Intermountain DC) and Trans Bay Cable LLC.
HVDC = [
    ("Pacific DC Intertie", "Celilo", (45.59461, -121.11308), "Sylmar", (34.31253, -118.48113), 3220),
    ("Intermountain DC", "Intermountain", (39.50131, -112.58069), "Adelanto", (34.55140, -117.43779), 2400),
    ("Trans Bay Cable", "Pittsburg", (38.03697, -121.89680), "Potrero", (37.75483, -122.38602), 400),
]
HVDC_AC_IDS = {"211843", "211844"}  # HIFLD ids of the Intermountain DC poles, typed AC
HVDC_LOSS = 0.03  # loss1 of the HVDC lines (MW/MW); assumption
HVDC_Q = 0.5  # converter reactive limits, times the rating (OPF only); assumption
NON_CONUS = {"AK", "HI", "PR", "VI", "GU", "AS", "MP"}

# EIA-860 technology -> generator type
GENTYPE = {
    "Nuclear": "N",
    "Conventional Steam Coal": "C",
    "Coal Integrated Gasification Combined Cycle": "C",
    "Petroleum Coke": "C",
    "Natural Gas Fired Combined Cycle": "CC",
    "Natural Gas Fired Combustion Turbine": "CT",
    "Other Natural Gas": "CT",
    "Other Gases": "CT",
    "Natural Gas with Compressed Air Storage": "CT",
    "Natural Gas Internal Combustion Engine": "IC",
    "Natural Gas Steam Turbine": "ST",
    "Petroleum Liquids": "O",
    "Conventional Hydroelectric": "H",
    "Hydroelectric Pumped Storage": "PS",
    "Onshore Wind Turbine": "W",
    "Offshore Wind Turbine": "W",
    "Solar Photovoltaic": "S",
    "Solar Thermal without Energy Storage": "S",
    "Solar Thermal with Energy Storage": "S",
    "Batteries": "BA",
    "Flywheels": "BA",
    "Wood/Wood Waste Biomass": "B",
    "Other Waste Biomass": "B",
    "Landfill Gas": "B",
    "Municipal Solid Waste": "B",
    "Geothermal": "GE",
    "All Other": "X",
}
NAMEPLATE_TYPES = {"W", "S"}  # Pmax is nameplate; others use net summer capacity
STORAGE_TYPES = {"BA", "PS"}
INVERTER_TYPES = {"W", "S", "BA"}

# Variable cost c1 ($/MWh) of each type for 2025, from the EIA Electric Power
# Annual: tested heat rate (Table 8.2, MMBtu/MWh) x average fuel cost
# (Table 7.4, $/MMBtu) + operation and maintenance expense (Table 8.4,
# $/MWh) of the plant category; nuclear uses the Table 8.4 fuel expense.
FUEL = {"coal": 2.42, "gas": 3.85, "oil": 14.12}
OM = {"steam": 6.08 + 5.42, "gt": 1.77 + 1.83, "nuclear": 10.14 + 7.10}
COST = {
    "C": (10.040 * FUEL["coal"] + OM["steam"], "coal steam: 10,040 Btu/kWh x $2.42/MMBtu + fossil steam O&M 11.50 $/MWh"),
    "CC": (7.535 * FUEL["gas"] + OM["gt"], "gas combined cycle: 7,535 Btu/kWh x $3.85/MMBtu + gas turbine O&M 3.60 $/MWh"),
    "CT": (10.975 * FUEL["gas"] + OM["gt"], "gas turbine: 10,975 Btu/kWh x $3.85/MMBtu + gas turbine O&M 3.60 $/MWh"),
    "IC": (8.853 * FUEL["gas"] + OM["gt"], "gas internal combustion: 8,853 Btu/kWh x $3.85/MMBtu + gas turbine O&M 3.60 $/MWh"),
    "ST": (10.293 * FUEL["gas"] + OM["steam"], "gas steam: 10,293 Btu/kWh x $3.85/MMBtu + fossil steam O&M 11.50 $/MWh"),
    "O": (13.145 * FUEL["oil"] + OM["gt"], "petroleum: 13,145 Btu/kWh x $14.12/MMBtu + gas turbine O&M 3.60 $/MWh"),
    "N": (6.64 + OM["nuclear"], "nuclear: fuel 6.64 $/MWh + O&M 17.24 $/MWh"),
    "B": (OM["steam"], "biomass and waste: fossil steam O&M 11.50 $/MWh, no fuel cost"),
    "X": (10.975 * FUEL["gas"] + OM["gt"], "other: priced as gas turbine"),
    "H": (0.0, "hydro: no fuel cost"),
    "PS": (0.0, "pumped storage: no fuel cost (storage table)"),
    "W": (0.0, "wind: no fuel cost"),
    "S": (0.0, "solar: no fuel cost"),
    "BA": (0.0, "battery: no fuel cost (storage table)"),
    "GE": (0.0, "geothermal: no fuel cost"),
}
C2_RISE = 0.2
# 2025 US capacity factors (EIA Electric Power Annual Table 4.08.B): the
# Pmax of zero-cost energy-limited generators is their average output
CAPACITY_FACTOR = {"W": 0.338, "S": 0.240, "H": 0.344}  # marginal cost at Pmax is (1 + C2_RISE) x c1

# Typical overhead line constants at 60 Hz by voltage class: r, x (ohm/km),
# b (uS/km), and the rating of one circuit (MVA)
LINE = {
    115: (0.110, 0.48, 3.4, 180),
    138: (0.090, 0.48, 3.4, 240),
    161: (0.080, 0.48, 3.5, 300),
    230: (0.060, 0.48, 3.5, 500),
    345: (0.030, 0.38, 4.4, 1200),
    500: (0.020, 0.34, 4.9, 2200),
    765: (0.010, 0.33, 5.2, 4000),
}
STABILITY_ANGLE = 30  # deg: a branch rating is at most the flow at this angle
ROUTE_FACTOR = 1.15  # line length / great-circle distance between buses
MIN_LENGTH = 5.0  # km
LOAD_PF = 0.98
VMAX, VMIN = 1.06, 0.94  # bus voltage limits (pu)
BASE_MVA = 100.0
R_EARTH = 6371.0
LAT0 = 40.0
MIN_STATE_MW = 50.0  # states with less Western generation and load have no bus of their own
AREA_SHARE = 0.5  # weight of land area (vs. generation and load) in the buses of a state

STATE_FIPS = {"01":"AL","02":"AK","04":"AZ","05":"AR","06":"CA","08":"CO","09":"CT","10":"DE",
    "11":"DC","12":"FL","13":"GA","15":"HI","16":"ID","17":"IL","18":"IN","19":"IA","20":"KS",
    "21":"KY","22":"LA","23":"ME","24":"MD","25":"MA","26":"MI","27":"MN","28":"MS","29":"MO",
    "30":"MT","31":"NE","32":"NV","33":"NH","34":"NJ","35":"NM","36":"NY","37":"NC","38":"ND",
    "39":"OH","40":"OK","41":"OR","42":"PA","44":"RI","45":"SC","46":"SD","47":"TN","48":"TX",
    "49":"UT","50":"VT","51":"VA","53":"WA","54":"WV","55":"WI","56":"WY","72":"PR"}

# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------

def log(*args):
    print(*args, file=sys.stderr, flush=True)

def xy(lat, lon):
    """Equirectangular projection (km)"""
    lat = np.asarray(lat, float); lon = np.asarray(lon, float)
    return np.column_stack([R_EARTH * np.radians(lon) * math.cos(math.radians(LAT0)),
        R_EARTH * np.radians(lat)])

def haversine(lat1, lon1, lat2, lon2):
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * R_EARTH * math.asin(math.sqrt(a))

def vclass(kv):
    for limit, cls in ((125, 115), (150, 138), (200, 161), (300, 230), (420, 345), (600, 500)):
        if kv < limit:
            return cls
    return 765

def fetch(url, path):
    log(f"downloading {url}")
    with urllib.request.urlopen(url, timeout=600) as r, open(path, "wb") as f:
        f.write(r.read())

def download(data):
    os.makedirs(data, exist_ok=True)
    for url, name, members in ((EIA860_URL, "eia860.zip", None),
            (EIA861_URL, "eia861.zip", ["Sales_Ult_Cust_2025.xlsx"])):
        path = os.path.join(data, name)
        if not os.path.exists(path):
            fetch(url, path)
        with zipfile.ZipFile(path) as z:
            z.extractall(data, members=members)
    path = os.path.join(data, "CenPop2020_Mean_CO.txt")
    if not os.path.exists(path):
        fetch(CENSUS_URL, path)
    path = os.path.join(data, "CenPop2020_Mean_TR.txt")
    if not os.path.exists(path):
        fetch(TRACT_URL, path)
    path = os.path.join(data, "2020_Gaz_counties_national.zip")
    if not os.path.exists(path):
        fetch(GAZETTEER_URL, path)
    with zipfile.ZipFile(path) as z:
        z.extractall(data)
    path = os.path.join(data, "hifld_lines.geojson")
    if not os.path.exists(path):
        feats, offset = [], 0
        while True:
            q = dict(where="voltage>=100",
                outFields="id,voltage,volt_class,type,status,sub_1,sub_2,owner",
                f="geojson", outSR="4326", resultOffset=offset, resultRecordCount=2000,
                maxAllowableOffset="0.01", geometryPrecision="5", orderByFields="objectid")
            for attempt in range(4):
                try:
                    with urllib.request.urlopen(HIFLD_URL + "?" + urllib.parse.urlencode(q),
                            timeout=120) as r:
                        page = json.load(r)
                    break
                except Exception as err:
                    log("retry", offset, err); time.sleep(5)
            else:
                raise RuntimeError("HIFLD download failed")
            got = page.get("features", [])
            feats += got
            log(f"HIFLD lines {offset + len(got)}")
            if not got or (len(got) < 2000
                    and not page.get("properties", {}).get("exceededTransferLimit")):
                break
            offset += len(got)
        with open(path, "w") as f:
            json.dump({"type": "FeatureCollection", "features": feats}, f)

# ---------------------------------------------------------------------------
# inputs
# ---------------------------------------------------------------------------

def read_generators(data):
    plants = pd.read_excel(os.path.join(data, f"2___Plant_Y{YEAR}.xlsx"), header=1,
        usecols=["Plant Code", "Plant Name", "State", "County", "Latitude", "Longitude",
            "NERC Region", "Balancing Authority Code"])
    gens = pd.read_excel(os.path.join(data, f"3_1_Generator_Y{YEAR}.xlsx"), header=1,
        sheet_name="Operable", usecols=["Plant Code", "Generator ID", "Technology",
            "Prime Mover", "Nameplate Capacity (MW)", "Summer Capacity (MW)", "Status"])
    store = pd.read_excel(os.path.join(data, f"3_4_Energy_Storage_Y{YEAR}.xlsx"), header=1,
        sheet_name="Operable", usecols=["Plant Code", "Generator ID",
            "Nameplate Energy Capacity (MWh)"])
    gens = gens[gens["Status"].isin(["OP", "SB"])].copy()
    for col in ["Nameplate Capacity (MW)", "Summer Capacity (MW)"]:
        gens[col] = pd.to_numeric(gens[col], errors="coerce").fillna(0.0)
    gens["type"] = gens["Technology"].map(GENTYPE).fillna("X")
    summer = gens["Summer Capacity (MW)"]
    gens["Pmax"] = np.where(gens["type"].isin(NAMEPLATE_TYPES) | (summer <= 0),
        gens["Nameplate Capacity (MW)"], summer)
    store["MWh"] = pd.to_numeric(store["Nameplate Energy Capacity (MWh)"], errors="coerce")
    gens = gens.merge(store[["Plant Code", "Generator ID", "MWh"]],
        on=["Plant Code", "Generator ID"], how="left")
    gens = gens.merge(plants, on="Plant Code", how="left")
    gens = gens[~gens["State"].isin(NON_CONUS)]
    gens["Latitude"] = pd.to_numeric(gens["Latitude"], errors="coerce")
    gens["Longitude"] = pd.to_numeric(gens["Longitude"], errors="coerce")
    gens = gens.dropna(subset=["Latitude", "Longitude"])
    gens = gens[gens["Pmax"] > 0]
    # plants with no BA take the BA of the nearest plant that has one
    plants = gens.groupby("Plant Code").first()
    known = plants["Balancing Authority Code"].notna()
    tree = cKDTree(xy(plants.loc[known, "Latitude"], plants.loc[known, "Longitude"]))
    _, idx = tree.query(xy(plants.loc[~known, "Latitude"], plants.loc[~known, "Longitude"]))
    fill = dict(zip(plants.index[~known], plants.loc[known, "Balancing Authority Code"].values[idx]))
    gens["BA"] = gens["Balancing Authority Code"].fillna(gens["Plant Code"].map(fill))
    gens["ic"] = np.where(gens["BA"].isin(WECC_BA), "WECC",
        np.where(gens["BA"].isin(ERCOT_BA), "ERCOT", "EI"))
    # plants whose BA puts them in another interconnection than all 10 of
    # their nearest plants, or small plants (< 25 MW) than 8 of them, are
    # taken to be in their neighbors' one (e.g. a 500 MW solar plant in east
    # Texas reported in a Washington BA)
    plants = gens.groupby("Plant Code").agg(lat=("Latitude", "first"),
        lon=("Longitude", "first"), ic=("ic", "first"), mw=("Pmax", "sum"))
    _, idx = cKDTree(xy(plants.lat, plants.lon)).query(xy(plants.lat, plants.lon), k=11)
    near = plants.ic.to_numpy(dtype=object)[idx[:, 1:]]
    fix = {}
    for code, own, row, mw in zip(plants.index, plants.ic, near, plants.mw):
        top = pd.Series(row).value_counts()
        if top.index[0] != own and (top.iloc[0] == 10 or (mw < 25 and top.iloc[0] >= 8)):
            fix[code] = top.index[0]
    gens["ic"] = gens["Plant Code"].map(fix).fillna(gens["ic"])
    log(f"plants moved to their neighbors' interconnection: {len(fix)}")
    # Western plants reported in a BA of another interconnection take the BA
    # of the nearest plant in a Western BA
    w = gens[gens.ic == "WECC"].groupby("Plant Code").agg(lat=("Latitude", "first"),
        lon=("Longitude", "first"), BA=("BA", "first"))
    own = w.BA.isin(WECC_BA)
    if (~own).any():
        _, idx = cKDTree(xy(w.lat[own], w.lon[own])).query(xy(w.lat[~own], w.lon[~own]))
        fill = dict(zip(w.index[~own], w.BA[own].values[idx]))
        sel = gens["Plant Code"].isin(fill)
        gens.loc[sel, "BA"] = gens.loc[sel, "Plant Code"].map(fill)
    log(f"generators: {len(gens)} operating, {(gens.ic == 'WECC').sum()} in WECC "
        f"({gens.loc[gens.ic == 'WECC', 'Pmax'].sum() / 1e3:.1f} GW)")
    return gens

def mode(rows):
    """Most frequent value of each row (ties: the value nearest in the row)"""
    out = []
    for row in rows:
        count = {}
        for v in row:
            count[v] = count.get(v, 0) + 1
        out.append(max(count, key=lambda v: (count[v], -list(row).index(v))))
    return out

def locate(pts, gens):
    """Interconnection and BA of population points: the interconnection of
    most of their 7 nearest plants and the BA of most of their 5 nearest
    Western plants"""
    plants = gens.groupby("Plant Code").agg(lat=("Latitude", "first"),
        lon=("Longitude", "first"), ic=("ic", "first"), BA=("BA", "first"))
    _, idx = cKDTree(xy(plants.lat, plants.lon)).query(xy(pts.lat, pts.lon), k=7)
    pts["ic"] = mode(plants.ic.to_numpy(dtype=object)[idx])
    wp = plants[plants.ic == "WECC"]
    dist, idx = cKDTree(xy(wp.lat, wp.lon)).query(xy(pts.lat, pts.lon), k=5)
    pts["BA"] = mode(wp.BA.to_numpy(dtype=object)[idx])
    pts["w_dist"] = dist[:, 0]
    return pts

def read_counties(data, gens):
    cty = pd.read_csv(os.path.join(data, "CenPop2020_Mean_CO.txt"), dtype=str,
        encoding="utf-8-sig")
    cty["fips"] = cty["STATEFP"] + cty["COUNTYFP"]
    cty["state"] = cty["STATEFP"].map(STATE_FIPS)
    cty = cty[cty["state"].notna() & ~cty["state"].isin(NON_CONUS)].copy()
    cty["pop"] = cty["POPULATION"].astype(float)
    cty["lat"] = cty["LATITUDE"].astype(float)
    cty["lon"] = cty["LONGITUDE"].astype(float)
    cty = locate(cty, gens)
    gaz = pd.read_csv(os.path.join(data, "2020_Gaz_counties_national.txt"), sep="\t",
        dtype={"GEOID": str})
    gaz.columns = [c.strip() for c in gaz.columns]
    cty["area"] = cty.fips.map(gaz.set_index("GEOID").ALAND / 1e6).fillna(0.0)  # km2
    return cty

def read_tracts(data, gens, cty):
    """Census tract population centers in the states of the Western plants"""
    tr = pd.read_csv(os.path.join(data, "CenPop2020_Mean_TR.txt"), dtype=str,
        encoding="utf-8-sig")
    tr["state"] = tr["STATEFP"].map(STATE_FIPS)
    states = set(gens.loc[gens.ic == "WECC", "State"]) | set(cty.loc[cty.ic == "WECC", "state"])
    tr = tr[tr.state.isin(states)].copy()
    tr["fips"] = tr["STATEFP"] + tr["COUNTYFP"]
    tr["tract"] = tr["fips"] + tr["TRACTCE"]
    tr["COUNAME"] = tr.fips.map(cty.set_index("fips").COUNAME)
    tr["pop"] = tr["POPULATION"].astype(float)
    tr["lat"] = tr["LATITUDE"].astype(float)
    tr["lon"] = tr["LONGITUDE"].astype(float)
    tr = tr[tr["pop"] > 0]
    return locate(tr, gens).reset_index(drop=True)

def read_loads(data, cty):
    """Average load (MW) of each Western Interconnection census tract"""
    sales = pd.read_excel(os.path.join(data, f"Sales_Ult_Cust_{YEAR}.xlsx"),
        sheet_name="States", header=2)
    total = [c for c in sales.columns if str(c).startswith("Megawatthours")][-1]
    sales = sales[sales["Part"] != "C"]  # delivery-only rows repeat energy-only sales
    sales["MWh"] = pd.to_numeric(sales[total], errors="coerce").fillna(0.0)
    sales["w"] = sales["BA Code"].isin(WECC_BA)
    sales["coded"] = sales["BA Code"].notna()
    cty = cty.copy()
    cty["load"] = 0.0
    for state, rows in sales.groupby("State"):
        if state in NON_CONUS or state not in set(cty.state):
            continue
        sc = cty[cty.state == state]
        all_w = (sc.ic == "WECC").all()
        mwh = rows["MWh"].sum() if all_w else rows.loc[rows.w, "MWh"].sum()
        if mwh <= 0:
            continue
        sel = sc[sc.ic == "WECC"]
        if sel.empty:  # Western sales but no Western county: the county closest to a Western plant
            sel = sc.loc[[sc.w_dist.idxmin()]]
        cty.loc[sel.index, "load"] = mwh / HOURS * sel["pop"] / sel["pop"].sum()
    cty = cty[cty["load"] > 0]
    log(f"census tracts: {len(cty)} with WECC load, {cty['load'].sum() / 1e3:.1f} GW average")
    return cty

def read_lines(data):
    with open(os.path.join(data, "hifld_lines.geojson")) as f:
        feats = json.load(f)["features"]
    rows = []
    for feat in feats:
        p, g = feat["properties"], feat["geometry"]
        # HVDC lines (volt_class DC) are modeled as DC lines (HVDC); a few
        # short lines have an AC voltage class and type DC, and are kept as AC
        if not g or p.get("volt_class") == "DC" or str(p.get("id")) in HVDC_AC_IDS:
            continue
        if p.get("status") not in ("IN SERVICE", "NOT AVAILABLE"):
            continue
        coords = g["coordinates"]
        if g["type"] == "MultiLineString":
            a, b = coords[0][0], coords[-1][-1]
        else:
            a, b = coords[0], coords[-1]
        rows.append((a[1], a[0], b[1], b[0], float(p["voltage"]), p.get("id")))
    lines = pd.DataFrame(rows, columns=["lat1", "lon1", "lat2", "lon2", "kV", "id"])
    log(f"HIFLD AC lines >= 100 kV in service: {len(lines)}")
    return lines

# ---------------------------------------------------------------------------
# network
# ---------------------------------------------------------------------------

def quotas(pts, area, nbus):
    """Number of buses of each state: nbus x (AREA_SHARE x its share of the
    Western land area + (1 - AREA_SHARE) x its share of the generation and
    load), by largest remainder, with at least one bus and no more buses
    than points per state; states with less than MIN_STATE_MW of Western
    generation and load get no bus of their own"""
    mw = pts.groupby("state").mw.sum()
    count = pts.groupby("state").size()
    states = sorted(count.index)
    a = pd.Series({st: area.get(st, 0.0) for st in states})
    share = AREA_SHARE * a / a.sum() + (1 - AREA_SHARE) * mw.reindex(states) / mw.sum()
    raw = share * nbus
    small = mw.reindex(states) < MIN_STATE_MW
    q = np.maximum(np.floor(raw), 1).astype(int).clip(upper=count.reindex(states))
    q[small] = 0
    rem = (raw - np.floor(raw))[~small].sort_values(ascending=False)
    for st in rem.index:
        if q.sum() >= nbus:
            break
        if q[st] < count[st]:
            q[st] += 1
    return q[q > 0]

def make_buses(gens, cty, area, nbus):
    """Cluster generators and loads state by state; each bus is at the
    medoid of its cluster"""
    eg = gens[gens.ic == "WECC"]
    plants = eg.groupby("Plant Code").agg(lat=("Latitude", "first"), lon=("Longitude", "first"),
        name=("Plant Name", "first"), state=("State", "first"), county=("County", "first"),
        BA=("BA", "first"), mw=("Pmax", "sum")).reset_index()
    pts = pd.concat([
        pd.DataFrame({"kind": "plant", "key": plants["Plant Code"].astype(str),
            "name": plants["name"], "state": plants["state"], "county": plants["county"],
            "lat": plants.lat, "lon": plants.lon, "BA": plants.BA, "gen": plants.mw,
            "load": 0.0}),
        pd.DataFrame({"kind": "tract", "key": cty.tract.values,
            "name": cty.COUNAME.values, "state": cty.state.values, "county": cty.COUNAME.values,
            "lat": cty.lat.values, "lon": cty.lon.values, "BA": cty.BA.values, "gen": 0.0,
            "load": cty["load"].values}),
    ], ignore_index=True)
    pts["mw"] = pts.gen + pts.load
    P = xy(pts.lat, pts.lon)
    q = quotas(pts, area, nbus)
    log("buses by state: " + ", ".join(f"{st} {n}" for st, n in q.items()))
    medoids = []
    for st, n in q.items():
        idx = np.where(pts.state.values == st)[0]
        if n >= len(idx):
            medoids += list(idx)
            continue
        km = KMeans(n_clusters=int(n), n_init=4, random_state=0)
        label = km.fit_predict(P[idx], sample_weight=np.sqrt(pts.mw.values[idx]) + 1e-3)
        for k in range(int(n)):
            m = idx[label == k]
            if len(m) == 0:
                continue
            d = np.linalg.norm(P[m][:, None, :] - P[m][None, :, :], axis=2)
            medoids.append(m[np.argmin(d @ pts.mw.values[m])])
    # one bus per location (plants and tracts can share coordinates)
    seen, unique = set(), []
    for m in sorted(set(medoids)):
        loc = (round(pts.lat.values[m], 4), round(pts.lon.values[m], 4))
        if loc not in seen:
            seen.add(loc); unique.append(m)
    medoids = np.array(unique)
    tree = cKDTree(P[medoids])
    _, near = tree.query(P)
    near[medoids] = np.arange(len(medoids))
    pts["bus"] = near
    log(f"buses: {len(medoids)} from {len(pts)} generator and load points")
    return pts, medoids

def county_fips(cty_all, state, county, lat, lon):
    """County FIPS code by state and county name, else the nearest centroid"""
    if isinstance(county, str):
        sel = cty_all[(cty_all.state == state)
            & (cty_all.COUNAME.str.lower() == county.lower())]
        if len(sel) == 1:
            return sel.fips.iloc[0]
    d = (cty_all.lat - lat) ** 2 + ((cty_all.lon - lon) * math.cos(math.radians(lat))) ** 2
    return cty_all.fips.loc[d.idxmin()]

def make_branches(lines, gens, cty, pts, medoids):
    """Branches between buses from HIFLD lines whose ends are at different buses"""
    ref = pd.concat([
        gens.groupby("Plant Code").agg(lat=("Latitude", "first"), lon=("Longitude", "first"),
            ic=("ic", "first")),
        cty[["lat", "lon", "ic"]]], ignore_index=True)
    rtree = cKDTree(xy(ref.lat, ref.lon))
    btree = cKDTree(xy(pts.lat.values[medoids], pts.lon.values[medoids]))
    ends = {}
    for side in "12":
        E = xy(lines["lat" + side], lines["lon" + side])
        _, idx = rtree.query(E, k=5)
        ends["w" + side] = (ref.ic.to_numpy(dtype=object)[idx] == "WECC").sum(axis=1) >= 3
        _, ends["bus" + side] = btree.query(E)
    keep = ends["w1"] & ends["w2"] & (ends["bus1"] != ends["bus2"])
    sel = pd.DataFrame({"a": np.minimum(ends["bus1"], ends["bus2"])[keep],
        "b": np.maximum(ends["bus1"], ends["bus2"])[keep],
        "kV": [vclass(v) for v in lines.kV.values[keep]]})
    groups = sel.groupby(["a", "b", "kV"]).size().reset_index(name="n")
    log(f"branches: {len(groups)} from {keep.sum()} HIFLD lines between buses")
    return groups

def connect(groups, pts, medoids):
    """Join islands to the main network with 230 kV circuits: two, or more
    when the generation or load of the island exceeds 80% of their rating"""
    busmw = pts.groupby("bus")[["gen", "load"]].sum().max(axis=1).reindex(
        range(len(medoids)), fill_value=0.0)
    n = len(medoids)
    parent = list(range(n))
    def find(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]; i = parent[i]
        return i
    for a, b in zip(groups.a, groups.b):
        parent[find(a)] = find(b)
    comps = {}
    for i in range(n):
        comps.setdefault(find(i), []).append(i)
    P = xy(pts.lat.values[medoids], pts.lon.values[medoids])
    added = []
    while len(comps) > 1:
        main = max(comps.values(), key=len)
        others = [c for c in comps.values() if c is not main]
        isl = min(others, key=len)
        tree = cKDTree(P[main])
        d, j = tree.query(P[isl])
        k = int(np.argmin(d))
        a, b = isl[k], main[j[k]]
        mw = busmw[isl].sum()
        added.append((min(a, b), max(a, b), 230, max(2, math.ceil(mw / (0.8 * LINE[230][3])))))
        parent[find(a)] = find(b)
        comps = {}
        for i in range(n):
            comps.setdefault(find(i), []).append(i)
    if added:
        groups = pd.concat([groups, pd.DataFrame(added, columns=["a", "b", "kV", "n"])],
            ignore_index=True)
    log(f"islands joined: {len(added)}")
    return groups, added

# ---------------------------------------------------------------------------
# case
# ---------------------------------------------------------------------------

def build_case(gens, cty, cty_all, lines, nbus):
    from ppedit.case import geohash
    w = cty_all[cty_all.ic == "WECC"]
    area = w.groupby("state").area.sum().to_dict()
    pts, medoids = make_buses(gens, cty, area, nbus)
    groups = make_branches(lines, gens, cty, pts, medoids)
    groups, islands = connect(groups, pts, medoids)
    nb = len(medoids)
    btree = cKDTree(xy(pts.lat.values[medoids], pts.lon.values[medoids]))
    hvdc = []
    for name, fname, fpos, tname, tpos, mw in HVDC:
        _, fi = btree.query(xy([fpos[0]], [fpos[1]])[0])
        _, ti = btree.query(xy([tpos[0]], [tpos[1]])[0])
        hvdc.append((name, int(fi), int(ti), mw))

    # bus attributes
    med = pts.iloc[medoids].reset_index(drop=True)
    gen_mw = pts.groupby("bus").gen.sum().reindex(range(nb), fill_value=0.0)
    load_mw = pts.groupby("bus").load.sum().reindex(range(nb), fill_value=0.0)
    ba_mw = pts.groupby(["bus", "BA"]).mw.sum().reset_index()
    ba_top = ba_mw.sort_values("mw", ascending=False).drop_duplicates("bus").set_index("bus")
    ba_tot = ba_mw.groupby("bus").mw.sum()
    bus_ba = ba_top.BA.reindex(range(nb))
    bas = sorted(set(bus_ba))
    area = {ba: n + 1 for n, ba in enumerate(bas)}

    # bus numbers: area x 1000 + order from north to south
    order = sorted(range(nb), key=lambda i: (area[bus_ba[i]], -med.lat[i], med.lon[i]))
    bus_i, seq = {}, {}
    for i in order:
        a = area[bus_ba[i]]
        seq[a] = seq.get(a, 0) + 1
        bus_i[i] = a * 1000 + seq[a]

    # bus names (unique)
    names, used = {}, {}
    for i in order:
        r = med.loc[i]
        base = (str(r["name"]).upper() if r.kind == "plant"
            else f"{str(r['name']).upper()} {r.state}")
        base = " ".join(base.replace('"', "").replace(",", " ").split())[:32]
        used[base] = used.get(base, 0) + 1
        names[i] = base if used[base] == 1 else f"{base} {used[base]}"

    # base voltage: highest class of the branches at the bus
    kv = {i: 0 for i in range(nb)}
    for a, b, v in zip(groups.a, groups.b, groups.kV):
        kv[a] = max(kv[a], v); kv[b] = max(kv[b], v)

    # generators: one row per bus and type
    eg = gens[gens.ic == "WECC"].copy()
    eg["bus"] = eg["Plant Code"].astype(str).map(
        pts[pts.kind == "plant"].set_index("key").bus)
    eg["MWh"] = np.where(eg["type"] == "PS", 24 * eg.Pmax,
        eg["MWh"].fillna(4 * eg.Pmax))
    gg = eg.groupby(["bus", "type"]).agg(Pmax=("Pmax", "sum"), MWh=("MWh", "sum"),
        units=("Pmax", "size")).reset_index()
    gg["bus_i"] = gg.bus.map(bus_i)
    gg = gg.sort_values(["bus_i", "type"]).reset_index(drop=True)
    gen_buses = set(gg.bus)

    slack = int(gg[~gg.type.isin(STORAGE_TYPES)].groupby("bus").Pmax.sum().idxmax())
    bus_rows, geo_rows, ba_rows = [], [], []
    tanphi = math.tan(math.acos(LOAD_PF))
    for i in order:
        btype = 3 if i == slack else (2 if i in gen_buses else 1)
        pd_ = round(float(load_mw[i]), 3)
        bus_rows.append([bus_i[i], btype, pd_, round(pd_ * tanphi, 3), 0, 0, area[bus_ba[i]],
            1.0, 0.0, kv[i] or 230, 1, VMAX, VMIN])
        r = med.loc[i]
        fips = (r.key[:5] if r.kind == "tract"
            else county_fips(cty_all, r.state, r.county, r.lat, r.lon))
        geo_rows.append([bus_i[i], round(float(r.lat), 6), round(float(r.lon), 6),
            geohash(float(r.lat), float(r.lon), 6), names[i],
            round(float(gen_mw[i]) / 1e3, 5) if gen_mw[i] > 0 else "",
            round(float(load_mw[i]) / 1e3, 5), bus_ba[i], fips])
        members = pts[pts.bus == i]
        npl, nct = (members.kind == "plant").sum(), (members.kind == "tract").sum()
        share = ba_top.mw[i] / ba_tot[i] if ba_tot[i] > 0 else 1.0
        where = (f"plant {str(r['name']).title()}" if r.kind == "plant"
            else f"population center of census tract {r.key} in {r['name']} County {r.state}")
        ba_rows.append([bus_i[i], names[i], bus_ba[i],
            f"at {where}; {npl} plant{'s' if npl != 1 else ''} ({gen_mw[i]:.0f} MW) "
            f"and {nct} tract{'s' if nct != 1 else ''} ({load_mw[i]:.0f} MW load); "
            f"{bus_ba[i]} has {100 * share:.0f}% of that"])

    gen_rows, cost_rows, cost_csv, store_rows = [], [], [], []
    for n, g in gg.iterrows():
        t, installed = g.type, round(float(g.Pmax), 3)
        sync = t not in INVERTER_TYPES
        qmax = round(installed * (0.5 if sync else 0.33), 3)
        qmin = round(-installed * (0.3 if sync else 0.33), 3)
        pmax = round(installed * CAPACITY_FACTOR.get(t, 1.0), 3)
        pmin = -pmax if t in STORAGE_TYPES else 0.0
        gen_rows.append([int(g.bus_i), 0.0, 0.0, qmax, qmin, 1.0, max(round(installed), 1), 1,
            pmax, pmin] + [0.0] * 11)
        c1 = round(COST[t][0], 3)
        c2 = round(C2_RISE * c1 / (2 * pmax), 6) if c1 > 0 else 0.0
        cost_rows.append([2, 0, 0, 3, c2, c1, 0.0])
        cost_csv.append([f"{names[g.bus]}_{t}", 2, 0, 0, f"{c2:g},{c1:g},0"])
        if t in STORAGE_TYPES:
            emax = round(float(g.MWh), 1)
            if t == "PS":
                eta = (0.8, 0.9, 0.0, 0.01)
            else:
                eta = (0.9, 0.9, 0.02, 5.0)
            store_rows.append([n + 1, -1, round(emax / 2, 1), 0.0, emax, pmax,
                eta[0], eta[1], eta[2], eta[3], round(emax / 2, 1), 1])

    branch_rows = []
    bi = {i: bus_i[i] for i in range(nb)}
    for a, b, v, n in zip(groups.a, groups.b, groups.kV, groups.n):
        L = max(MIN_LENGTH, ROUTE_FACTOR * haversine(med.lat[a], med.lon[a], med.lat[b], med.lon[b]))
        r, x, bc, rate = LINE[v]
        zb = v * v / BASE_MVA
        fb, tb = sorted((bi[a], bi[b]))
        xpu = round(x * L / zb / n, 6)
        # thermal rating of the circuits, or less for long lines: the flow
        # that gives STABILITY_ANGLE across the branch (St. Clair curve)
        rating = min(rate * n, math.floor(BASE_MVA * math.sin(math.radians(STABILITY_ANGLE)) / xpu))
        branch_rows.append([fb, tb, round(r * L / zb / n, 6), xpu,
            round(bc * 1e-6 * L * zb * n, 6), rating, rating, rating,
            0, 0, 1, -360, 360])
    branch_rows.sort(key=lambda row: (row[0], row[1]))

    areas = []
    for ba in bas:
        a = area[ba]
        inarea = gg[gg.bus.map(lambda i: bus_ba[i] == ba) & ~gg.type.isin(STORAGE_TYPES)]
        if len(inarea):
            ref = int(inarea.groupby("bus_i").Pmax.sum().idxmax())
        else:
            ref = min(bus_i[i] for i in range(nb) if bus_ba[i] == ba)
        areas.append([a, ref])

    dc_rows = []
    for name, fi, ti, mw in hvdc:
        q = HVDC_Q * mw
        dc_rows.append([bus_i[fi], bus_i[ti], 1, 0.0, 0.0, 0.0, 0.0, 1.0, 1.0,
            0.0, mw, -q, q, -q, q, 0.0, HVDC_LOSS])

    ppc = {"version": "2", "baseMVA": BASE_MVA,
        "bus": sorted(bus_rows), "gen": gen_rows, "branch": branch_rows, "dcline": dc_rows,
        "gencost": cost_rows, "storage": store_rows, "areas": areas,
        "areanames": bas,
        "geodata": sorted(geo_rows), "geotags": ["GEOHASH", "NAME", "GEN", "LOAD", "BA", "COUNTY"]}
    aux = {"ba": sorted(ba_rows), "cost": cost_csv, "islands": islands, "hvdc": hvdc,
        "gentypes": gg, "names": names, "bus_i": bus_i}
    return ppc, aux

# ---------------------------------------------------------------------------
# solution
# ---------------------------------------------------------------------------

def compensate(case, passes=6):
    """Add shunt capacitors (Bs > 0) or reactors (Bs < 0) at generator buses
    whose generators exceed their reactive limits in a power flow, until the
    limits hold (to 100 MVAr in all); returns the shunt MVAr added"""
    index = {row[0]: n for n, row in enumerate(case.tables["bus"])}
    added = 0.0
    for _ in range(passes):
        pf = case.solve("pf")
        if not pf["success"]:
            raise RuntimeError("power flow failed while placing shunts")
        case.apply_result(pf)
        need = {}
        for row, res in zip(case.tables["gen"], pf["gen"]):
            if row[7] != 1:
                continue
            if res["Qg"] > row[3]:
                need[row[0]] = need.get(row[0], 0.0) + res["Qg"] - row[3]
            elif res["Qg"] < row[4]:
                need[row[0]] = need.get(row[0], 0.0) - (row[4] - res["Qg"])
        if sum(abs(v) for v in need.values()) < 100:
            break
        for bus, mvar in need.items():
            row = case.tables["bus"][index[bus]]
            step = math.copysign(math.ceil(abs(mvar) * 1.1 / row[7] ** 2 / 10) * 10, mvar)
            row[5] += step
            added += abs(step)
    return added

def solve(ppc):
    """Dispatch the case by AC OPF with storage idle and keep the solution

    The DC OPF dispatch starts a power flow that places shunts where the
    generators cannot hold the voltages (`compensate`); the AC OPF then
    starts from that power flow. If the AC OPF fails, the ratings of
    branches loaded above 80% by a DC OPF without ratings are raised so
    that they are loaded at 80%, and the AC OPF is run again.
    """
    from ppedit import Case
    case = Case(ppc, name="wecc")
    store = {row[0] - 1 for row in ppc["storage"]}
    saved = {}
    for g in store:  # storage idle for the base dispatch
        saved[g] = (case.tables["gen"][g][8], case.tables["gen"][g][9])
        case.tables["gen"][g][8] = case.tables["gen"][g][9] = 0.0
    dc = case.solve("opf", algorithm="DC-PIPS")
    if not dc["success"]:
        raise RuntimeError("DC OPF failed")
    case.apply_result(dc)
    shunts = compensate(case)
    log(f"shunts placed: {shunts:.0f} MVAr")
    raised = 0
    for attempt in range(4):
        res = case.solve("opf")
        log(f"AC OPF attempt {attempt + 1}: success {res['success']}")
        if res["success"]:
            break
        trial = Case(case.to_ppc(), name="trial")
        for row in trial.tables["branch"]:
            row[5:8] = [0, 0, 0]
        free = trial.solve("opf", algorithm="DC-PIPS")
        if not free["success"]:
            raise RuntimeError("DC OPF without ratings failed")
        for row, flow in zip(case.tables["branch"], free["branch"]):
            s = abs(flow["PF"])
            if row[5] > 0 and s > 0.8 * row[5]:
                row[5] = row[6] = row[7] = math.ceil(s / 0.8)
                raised += 1
    if not res["success"]:
        raise RuntimeError("AC OPF failed")
    case.apply_result(res)
    vm = {row[0]: row[7] for row in case.tables["bus"]}
    for row in case.tables["gen"]:
        row[5] = round(vm[row[0]], 5)  # Vg holds the OPF voltage
    for row in case.tables["dcline"]:  # so do the DC line terminal voltages
        row[7], row[8] = round(vm[row[0]], 5), round(vm[row[1]], 5)
    for g, (pmax, pmin) in saved.items():
        case.tables["gen"][g][8], case.tables["gen"][g][9] = pmax, pmin
        case.tables["gen"][g][1] = case.tables["gen"][g][2] = 0.0
    pf = case.solve("pf")
    log(f"AC PF of the OPF dispatch: success {pf['success']}")
    if not pf["success"]:
        raise RuntimeError("AC PF of the OPF dispatch failed")
    case.apply_result(pf)
    return case, res, raised, shunts

# ---------------------------------------------------------------------------
# output
# ---------------------------------------------------------------------------

def write_areas(path, areas, names):
    """Append the areas to the GLM file at `path` as `pp_area` objects

    GridLAB-D `module pypower` has no area class, so ppedit leaves the areas
    out of the GLM file and ends it with a comment saying so. This replaces
    that comment with a `pp_area` runtime class and one object per area,
    named by its balancing authority code, with its area number and price
    reference bus (`areas` rows are `[area, price_ref_bus]`, `names` one
    code per row).
    """
    with open(path) as f:
        lines = f.read().rstrip("\n").split("\n")
    if "areas row(s) not written" in lines[-1]:
        lines.pop()
    while not lines[-1].strip():
        lines.pop()
    lines += ["", "//", "// areas (module pypower has no area class; each object is named by its balancing authority)",
        "//", "class pp_area", "{", "    int32 area;", "    int32 price_ref_bus;", "}"]
    for (area, ref), name in zip(areas, names):
        lines += ["object pp_area", "{", f'    name "{name}";', f"    area {area};",
            f"    price_ref_bus {ref};", "}"]
    with open(path, "w") as f:
        f.write("\n".join(lines) + "\n")

def write_csv(path, header, rows):
    with open(path, "w", newline="") as f:
        w = csv.writer(f, lineterminator="\n")
        w.writerow(header)
        w.writerows(rows)

def main(argv=None):
    here = os.path.dirname(os.path.abspath(__file__))
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--data", default="data", help="source data folder")
    ap.add_argument("--buses", type=int, default=750, help="maximum number of buses")
    ap.add_argument("--output", default=here, help="output folder")
    ap.add_argument("--download", action="store_true", help="download the source data")
    args = ap.parse_args(argv)
    if args.download:
        download(args.data)
    gens = read_generators(args.data)
    cty_all = read_counties(args.data, gens)
    cty = read_loads(args.data, read_tracts(args.data, gens, cty_all))
    lines = read_lines(args.data)
    ppc, aux = build_case(gens, cty, cty_all, lines, args.buses)
    case, opf, raised, shunts = solve(ppc)
    out = args.output
    os.makedirs(out, exist_ok=True)
    case.save(os.path.join(out, "wecc.glm"))
    write_areas(os.path.join(out, "wecc.glm"), ppc["areas"], ppc["areanames"])
    write_csv(os.path.join(out, "wecc_ba.csv"), ["BUS_I", "NAME", "BA", "NOTE"], aux["ba"])
    write_csv(os.path.join(out, "wecc_geodata.csv"),
        ["BUS_I", "LAT", "LON", "GEOHASH", "NAME", "GEN", "LOAD", "BA", "COUNTY"],
        ppc["geodata"])
    write_csv(os.path.join(out, "wecc_cost.csv"),
        ["id", "model", "startup", "shutdown", "cost"], aux["cost"])
    write_csv(os.path.join(out, "wecc_storage.csv"),
        ["gen_i", "bus_i", "Es", "Emin", "Emax", "Smax", "eta_ch", "eta_dis",
            "self_discharge", "aging", "Eend", "status"], ppc["storage"])
    write_csv(os.path.join(out, "wecc_gentypes.csv"), ["type", "c2", "c1", "c0", "basis"],
        [[t, f"{C2_RISE:g}*c1/(2*Pmax)" if COST[t][0] > 0 else 0, round(COST[t][0], 3), 0,
            COST[t][1]] for t in sorted(COST)])
    size = case.size()
    pg = sum(row[1] for row in case.tables["gen"])
    pdem = sum(row[2] for row in case.tables["bus"])
    summary = {"buses": size["bus"], "generators": size["gen"], "branches": size["branch"],
        "storage": size["storage"], "areas": size["areas"], "islands_joined": len(aux["islands"]),
        "ratings_raised": raised, "shunts_MVAr": round(shunts), "load_MW": round(pdem, 1), "generation_MW": round(pg, 1),
        "capacity_MW": round(sum(row[8] for row in case.tables["gen"]), 1),
        "opf_cost": round(opf["objective"], 1),
        "island_links": [f"{aux['bus_i'][a]} {aux['names'][a]} - {aux['bus_i'][b]} {aux['names'][b]}"
            for a, b, _, _ in aux["islands"]],
        "hvdc": [f"{name}: {aux['bus_i'][a]} {aux['names'][a]} - {aux['bus_i'][b]} {aux['names'][b]}"
            f" {mw} MW" for name, a, b, mw in aux["hvdc"]],
        "dcline_MW": [round(row[3], 1) for row in case.tables["dcline"]]}
    log(json.dumps(summary, indent=2))

if __name__ == "__main__":
    main()
