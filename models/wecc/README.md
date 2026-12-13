Western Interconnection reduced model
=====================================

`wecc.glm` is a 749-bus PYPOWER model of the US part of the Western
Interconnection (WECC), built from public data by `build_wecc.py`. It is
not derived from the WECC 240-bus test case: it is built the same way as
`models/eastern-interconnection`, with the buses spread partly by land
area so that the states outside California get a larger share of them
than their load alone would give. It uses `module pypower` only (no
clock, recorders, players or schedules), like the other models in this
package. The auxiliary CSV files have the layout of the WECC 240 example of
eudoxys/ppedit (`examples/wecc240`).

| File | Content |
| ---- | ------- |
| `wecc.glm` | the model: 749 buses, 1410 generators with cost curves, 1768 branches, 3 HVDC lines, 171 storage units, bus geodata, areas named by BA |
| `wecc_ba.csv` | `BUS_I,NAME,BA,NOTE`: EIA-930 balancing authority of each bus and why |
| `wecc_geodata.csv` | `BUS_I,LAT,LON,GEOHASH,NAME,GEN,LOAD,BA,COUNTY`: bus location, installed generation and average load (GW), BA, county FIPS code |
| `wecc_cost.csv` | `id,model,startup,shutdown,cost`: one polynomial cost (`c2,c1,c0`, $/h with P in MW) per generator; `id` is the bus name and generator type |
| `wecc_storage.csv` | `gen_i,bus_i,Es,Emin,Emax,Smax,eta_ch,eta_dis,self_discharge,aging,Eend,status`: one storage row per battery or pumped storage generator |
| `wecc_gentypes.csv` | `type,c2,c1,c0,basis`: cost of each generator type and its source |
| `build_wecc.py` | the script that writes all of the above |

Rebuild the model with

    python3 build_wecc.py --download --data DATA_FOLDER

(`--buses N` sets the maximum number of buses, default 750). The script
needs `numpy`, `pandas`, `openpyxl`, `scipy`, `scikit-learn` and Eudoxys
`ppedit` (with `pypower8`), which solves the case and writes the GLM file.
It is deterministic for a given set of input files.

## Sources

| Data | Source |
| ---- | ------ |
| Generators | EIA Form 860, 2025 data (`eia8602025.zip`): plant locations and balancing authorities, operable generators (status OP or SB), energy storage capacity |
| Loads | EIA Form 861, 2025 data (`Sales_Ult_Cust_2025.xlsx`): retail sales by utility, state and balancing authority; US Census Bureau 2020 census tract centers of population (`CenPop2020_Mean_TR.txt`) |
| Bus allocation | US Census Bureau 2020 county centers of population (`CenPop2020_Mean_CO.txt`) and 2020 Gazetteer county land areas (`2020_Gaz_counties_national.txt`) |
| Transmission | HIFLD Transmission Lines (ORNL/DHS, 2022 edition) served by NETL (`Energy_Transition_Atlas` feature service, layer 18): AC lines of 100 kV and above, in service or of unknown status, and the ends of the HVDC lines |
| HVDC ratings | BPA (Pacific DC Intertie, 3,220 MW), LADWP (Intermountain DC, 2,400 MW), Trans Bay Cable (400 MW) |
| Costs | EIA Electric Power Annual 2025: Table 8.2 (tested heat rates), Table 7.4 (fossil fuel costs), Table 8.4 (O&M and nuclear fuel expenses), Table 4.08.B (capacity factors) |

## Method

Steps 5 to 8 are those of the Eastern Interconnection model; the others
differ as described.

1. **Interconnection.** A generator is in the Western Interconnection when
   its plant's balancing authority (BA) is one of the 36 US EIA-930 BAs of
   the Western Interconnection (`WECC_BA` in the script; plants with no BA
   take that of the nearest plant). Plants whose BA puts them in another
   interconnection than all 10 of their nearest plants, and plants under
   25 MW whose BA disagrees with 8 of them, are moved to their neighbors'
   interconnection (31 plants, e.g. a 500 MW solar plant in east Texas
   reported in a Washington BA). Western plants reported in an Eastern BA
   take the BA of the nearest Western plant. A census tract or county is
   in the interconnection of most of its 7 nearest plants, and its BA is
   that of most of its 5 nearest Western plants. The result has 6,091
   generators with 270.8 GW installed.
2. **Loads.** The 2025 retail sales of each state (bundled, energy-only
   and other rows; delivery-only rows repeat energy-only sales) are divided
   by 8760 h. In states that lie wholly in the Western Interconnection all
   sales count; in the others (Montana, New Mexico, Texas, South Dakota,
   Nebraska, ...) only the sales of utilities in Western BAs count. Each
   state's load is shared among its 18,269 Western census tracts by 2020
   population (the Eastern model uses counties; tracts keep large
   metropolitan counties such as Maricopa or Los Angeles from becoming a
   single bus with several GW of load). The total is 80.5 GW average load,
   with a 0.98 power factor; California has 27.7 GW of it.
3. **Buses.** Each state gets a number of buses in proportion to half its
   share of the Western land area (2020 Gazetteer area of its Western
   counties) plus half its share of the Western generation and load
   (`AREA_SHARE` in the script); a state with less than 50 MW of both
   (Kansas, with 0.2 MW) gets none and its plants and tracts attach to
   buses across the border. The plants and tracts of each state
   are then grouped into that many clusters by k-means on their projected
   locations, weighted by the square root of their capacity plus load. Each
   bus is placed at the plant or tract population center of its cluster
   that minimizes the MW-weighted distance to the others, buses at the same
   location are merged, and every plant and tract is then attached to its
   nearest bus. Buses are named for that plant, or for the tract's county.
   California has 187 buses (25% of them, for 34% of the load); the other
   states have 562:

   | AZ | CA | CO | ID | MT | NE | NM | NV | OR | SD | TX | UT | WA | WY |
   |---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
   | 87 | 187 | 63 | 36 | 51 | 6 | 44 | 59 | 56 | 6 | 4 | 42 | 63 | 46 |

4. **Branches.** Each HIFLD AC line end is attached to its nearest bus
   (ends outside the interconnection, by the 5 nearest plants and tracts,
   are dropped). A line whose ends are at two different buses is a circuit
   between them; circuits between the same two buses at the same voltage
   class (115, 138, 161, 230, 345, 500 kV; 287 kV lines are in the 230 kV
   class) form one branch. Lengths, line constants and ratings are as in
   the Eastern model (1.15 times the great-circle distance, at least 5 km;
   thermal rating, or the flow that gives a 30° angle on long branches).
   The 59 islands left by this, single plants whose generator tie lines
   are below 100 kV or newer than the 2022 HIFLD data (e.g. Blythe Solar,
   Clearwater Wind, Roundhouse Wind) and rural or suburban tract buses
   with no line end nearby, are joined to the main network by 230 kV
   circuits to their nearest bus: two, or more when the island's
   generation or load exceeds 80% of their rating. A bus's `baseKV` is the
   highest class of its branches; branch impedances are in per unit on
   their own voltage class, so the case has no transformers.
5. **HVDC.** The Pacific DC Intertie (Celilo to Sylmar), the Intermountain
   DC line (Intermountain to Adelanto; HIFLD types it as two AC lines,
   which are left out of the AC branches) and the Trans Bay Cable
   (Pittsburg to San Francisco) are PYPOWER `dcline` objects between the
   buses nearest their converter stations, with their ratings, flow in
   their usual direction only (0 to rating), losses of 3% of the flow and
   converter reactive limits of ±0.5 times the rating. The OPF sets their
   flows.
6. **Generators.** One generator per bus and type (`wecc_gentypes.csv`
   lists the types). `Pmax` is the net summer capacity, except wind and
   solar (nameplate). Wind, solar and conventional hydro have their `Pmax`
   set to their 2025 US capacity factor (wind 33.8%, solar 24.0%, hydro
   34.4%); `mBase` keeps the installed capacity. Reactive limits are +0.5
   and -0.3 times installed capacity for synchronous machines and ±0.33
   for inverter-based ones. Installed capacity is 270.8 GW; total `Pmax`
   181.4 GW.
7. **Costs.** `c1` is the 2025 variable cost of the type (heat rate times
   fuel cost plus O&M); `c2` = 0.2 `c1` / (2 `Pmax`); startup, shutdown
   and `c0` are 0.
8. **Storage.** Battery and pumped storage generators have `Pmin` =
   -`Pmax`, with the energy capacities, efficiencies, self-discharge and
   aging of the Eastern model. Every unit starts and ends half full.
9. **Areas.** Each bus takes the BA with the largest share of its
   generation and load. Areas are numbered in alphabetical order of their
   BA codes and bus numbers are the area number times 1000 plus the order
   of the bus from north to south. GLM has no area class, so each area is
   a `pp_area` object named by its BA code, with its area number and
   price reference bus. The price reference bus is the area's bus with
   the most installed non-storage capacity, or else its lowest-numbered
   bus.
   The BA of each bus is also in `wecc_ba.csv` and the geodata `BA` column.
10. **Base case.** A DC OPF dispatches the generators with storage idle.
    Shunt capacitors (7.75 GVAr) and reactors (15.43 GVAr) are added at
    generator buses whose generators cannot hold their voltages within
    their reactive limits in the power flow of that dispatch. An AC OPF
    (PIPS, bus voltages 0.94 to 1.06 pu) then sets the dispatch (81.6 GW,
    1.32 M$/h), the generator voltages and the HVDC terminal voltages; the
    case holds the power flow solution of that dispatch (losses 1.1 GW,
    angle spread 75°, voltages 0.98 to 1.06 pu, no branch above its
    rating; HVDC flows 0, 0 and 274 MW).

| area | BA | buses | installed GW | load GW |
|---:|---|---:|---:|---:|
| 1 | AVA | 18 | 2.03 | 1.56 |
| 2 | AVRN | 3 | 1.70 | 0.11 |
| 3 | AZPS | 32 | 8.60 | 4.83 |
| 4 | BANC | 13 | 6.20 | 1.97 |
| 5 | BPAT | 56 | 29.62 | 4.87 |
| 6 | CHPD | 1 | 1.67 | 0.14 |
| 7 | CISO | 162 | 93.00 | 22.87 |
| 8 | DOPD | 1 | 0.86 | 0.03 |
| 9 | EPE | 7 | 2.36 | 0.86 |
| 10 | GCPD | 1 | 1.58 | 0.02 |
| 11 | GRIF | 1 | 0.73 | 0.02 |
| 12 | GRIS | 1 | 0.54 | 0.00 |
| 13 | GWA | 2 | 0.21 | 0.04 |
| 14 | IID | 4 | 1.80 | 0.09 |
| 15 | IPCO | 24 | 4.99 | 2.06 |
| 16 | LDWP | 10 | 6.03 | 2.69 |
| 17 | NEVP | 51 | 12.81 | 4.51 |
| 18 | NWMT | 40 | 3.69 | 1.48 |
| 19 | PACE | 67 | 18.01 | 5.19 |
| 20 | PACW | 20 | 1.67 | 1.96 |
| 21 | PGE | 14 | 3.46 | 4.24 |
| 22 | PNM | 35 | 7.14 | 1.83 |
| 23 | PSCO | 43 | 16.57 | 5.02 |
| 24 | PSEI | 16 | 3.14 | 4.84 |
| 25 | SCL | 3 | 2.06 | 0.33 |
| 26 | SRP | 19 | 19.73 | 3.35 |
| 27 | TEPC | 14 | 3.15 | 1.87 |
| 28 | TIDC | 2 | 0.75 | 0.10 |
| 29 | TPWR | 3 | 0.82 | 0.11 |
| 30 | WACM | 56 | 8.88 | 2.90 |
| 31 | WALC | 15 | 5.78 | 0.38 |
| 32 | WAUW | 14 | 1.04 | 0.26 |
| 33 | WWA | 1 | 0.19 | 0.00 |

## Caveats

- The network is an equivalent: line routes, substations and lines below
  100 kV are not represented, impedances and ratings are typical values,
  and a bus stands for every plant and tract nearest to it. Power flows
  between areas are indicative only. 59 of the 1768 branches are
  synthetic island links.
- Load is placed by population, so large industrial loads (data centers,
  mines, irrigation pumping) are spread over their state. Load is the
  2025 annual average, well below peak load. A tract's BA is that of the
  nearest Western plants, so BA load totals differ from EIA-930: load in
  Seattle and Portland shows in PSEI and PGE rather than SCL and BPA
  customers, for example.
- Allocating buses partly by land area gives sparsely populated areas
  (Montana, Wyoming, Nevada, New Mexico) more buses than their load alone
  would, at the cost of fewer buses in the California load centers.
- The capacity factors are US averages; Western wind, solar and hydro
  output differs by region and season. Hydro, wind and solar run at their
  `Pmax` in an OPF because they have no cost.
- British Columbia, Alberta and northern Baja California are not
  modeled, nor are the AC ties to them or the back-to-back DC ties to the
  Eastern Interconnection. The HVDC lines carry what the OPF dispatches
  (little, since the base case has little congestion between their
  ends), not their scheduled flows.
- GridLAB-D loads the `pp_storage`, `pp_geodata` and `pp_area` objects but
  does not pass them to its solver. ppedit reads the `pp_storage` and
  `pp_geodata` objects back; it does not read `pp_area` objects, so it
  rebuilds the areas from the bus `area` numbers, without names.

## References

1. US Energy Information Administration, Form EIA-860 detailed data,
   https://www.eia.gov/electricity/data/eia860/
2. US Energy Information Administration, Form EIA-861 detailed data,
   https://www.eia.gov/electricity/data/eia861/
3. US Energy Information Administration, Electric Power Annual,
   https://www.eia.gov/electricity/annual/
4. US Census Bureau, 2020 Centers of Population by Census Tract and by
   County, https://www2.census.gov/geo/docs/reference/cenpop2020/
5. US Census Bureau, 2020 Gazetteer Files,
   https://www2.census.gov/geo/docs/maps-data/data/gazetteer/2020_Gazetteer/
6. Oak Ridge National Laboratory and US Department of Homeland Security,
   HIFLD Transmission Lines, served by the National Energy Technology
   Laboratory, https://arcgis.netl.doe.gov/server/rest/services/Hosted/Energy_Transition_Atlas_493d6/FeatureServer/18
7. Bonneville Power Administration, Celilo Converter Station fact sheet
   (2016), https://www.bpa.gov/-/media/Aep/about/publications/fact-sheets/fs-201604-Celilo-Converter-Station.pdf
8. Hitachi Energy, Intermountain Power Project,
   https://www.hitachienergy.com/us/en/news-and-events/customer-success-stories/intermountain-power-project
