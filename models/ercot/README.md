ERCOT reduced model
===================

`ercot.glm` is a 500-bus PYPOWER model of the ERCOT (Texas)
Interconnection, built from public data by `build_ercot.py`. It uses
`module pypower` only (no clock, recorders, players or schedules), like the
other models in this package. The files, their layouts and the method are
those of the Eastern Interconnection model (`../eastern-interconnection`);
the auxiliary CSV files have the layout of the WECC 240 example of
eudoxys/ppedit (`examples/wecc240`).

| File | Content |
| ---- | ------- |
| `ercot.glm` | the model: 500 buses, 677 generators with cost curves, 993 branches, 138 storage units, bus geodata, area named by BA |
| `ercot_ba.csv` | `BUS_I,NAME,BA,NOTE`: EIA-930 balancing authority of each bus and why |
| `ercot_geodata.csv` | `BUS_I,LAT,LON,GEOHASH,NAME,GEN,LOAD,BA,COUNTY`: bus location, installed generation and average load (GW), BA, county FIPS code |
| `ercot_cost.csv` | `id,model,startup,shutdown,cost`: one polynomial cost (`c2,c1,c0`, $/h with P in MW) per generator; `id` is the bus name and generator type |
| `ercot_storage.csv` | `gen_i,bus_i,Es,Emin,Emax,Smax,eta_ch,eta_dis,self_discharge,aging,Eend,status`: one storage row per battery generator |
| `ercot_gentypes.csv` | `type,c2,c1,c0,basis`: cost of each generator type and its source |
| `build_ercot.py` | the script that writes all of the above |

Rebuild the model with

    python3 build_ercot.py --download --data DATA_FOLDER

(`--buses N` sets the maximum number of buses). The script needs `numpy`,
`pandas`, `openpyxl`, `scipy`, `scikit-learn` and Eudoxys `ppedit` (with
`pypower8`), which solves the case and writes the GLM file. It is
deterministic for a given set of input files.

## Sources

| Data | Source |
| ---- | ------ |
| Generators | EIA Form 860, 2025 data (`eia8602025.zip`): plant locations and balancing authorities, operable generators (status OP or SB), energy storage capacity |
| Loads | EIA Form 861, 2025 data (`Sales_Ult_Cust_2025.xlsx`): retail sales by utility, state and balancing authority; US Census Bureau 2020 county centers of population (`CenPop2020_Mean_CO.txt`) |
| Transmission | HIFLD Transmission Lines (ORNL/DHS, 2022 edition) served by NETL (`Energy_Transition_Atlas` feature service, layer 18): AC lines of 100 kV and above, in service or of unknown status |
| Costs | EIA Electric Power Annual 2025: Table 8.2 (tested heat rates), Table 7.4 (fossil fuel costs), Table 8.4 (O&M and nuclear fuel expenses), Table 4.08.B (capacity factors) |

## Method

The steps are those of the Eastern Interconnection model; what differs
for ERCOT is stated here.

1. **Interconnection.** A generator is in ERCOT when its plant's balancing
   authority (BA) is ERCO (plants with no BA take that of the nearest
   plant). Plants under 25 MW whose BA puts them in another interconnection
   than 8 of their 10 nearest plants are moved to their neighbors'
   interconnection. ERCOT is a single EIA-930 BA, so the 6 generators
   (34.8 MW) moved into ERCOT from a neighboring BA take ERCO. One plant
   outside Texas reports ERCO in EIA-860, the Kiamichi Energy Facility
   (1224 MW, Pittsburg County, Oklahoma), and is kept. A county is in the
   interconnection of most of its 7 nearest plants. 2163 generators
   (162.2 GW) are in ERCOT.
2. **Loads.** The 2025 retail sales of utilities in the ERCO BA (bundled,
   energy-only and other rows; delivery-only rows repeat energy-only
   sales) are divided by 8760 h and shared among each state's ERCOT
   counties by 2020 population. Texas has 53.68 GW; New Mexico has 1.1 MW
   of ERCO sales, placed in Lea County. The total is 53.7 GW average load
   in 213 counties, with a 0.98 power factor.
3. **Buses.** The 1142 ERCOT plants and load counties are grouped into 500
   clusters by k-means on their projected locations, weighted by the
   square root of their capacity plus load. Each bus is placed at the plant
   or county population center of its cluster that minimizes the
   MW-weighted distance to the others, and every plant and county is then
   attached to its nearest bus. Buses are named for that plant or county.
4. **Branches.** As in the Eastern model: each HIFLD line end is attached
   to its nearest bus (ends outside ERCOT are dropped), circuits between
   the same two buses at the same voltage class form one branch with
   typical line constants, a 1.15 route factor and a thermal or 30° (St.
   Clair) rating. 912 branches come from 1447 HIFLD lines. Many wind,
   solar and battery plants are newer than the 2022 HIFLD data or connect
   through lines below 100 kV, which leaves 81 islands. ERCOT has little
   230 kV, so each island is joined to the nearest bus of the main network
   by a double circuit of the lowest class, 138 kV (65 links) or 345 kV
   (16 links), whose rating covers 1.2 times the island's installed
   generation plus load. A bus's `baseKV` is the highest class of its
   branches (273 buses at 138 kV, 207 at 345 kV); branch impedances are in
   per unit on their own voltage class, so the case has no transformers.
5. **Generators.** One generator per bus and type (`ercot_gentypes.csv`
   lists the types). `Pmax` is the net summer capacity, except wind and
   solar (nameplate). Wind, solar and conventional hydro have their `Pmax`
   set to their 2025 US capacity factor (wind 33.8%, solar 24.0%, hydro
   34.4%); `mBase` keeps the installed capacity. Reactive limits are +0.5
   and -0.3 times installed capacity for synchronous machines and ±0.33
   for inverter-based ones. Installed capacity is 162.2 GW; total `Pmax`
   112.4 GW.
6. **Costs.** As in the Eastern model: `c1` is the 2025 variable cost of
   the type (tested heat rate times average fuel cost plus O&M), 0 for
   hydro, wind, solar and storage; `c2` = 0.2 `c1` / (2 `Pmax`); startup,
   shutdown and `c0` are 0.
7. **Storage.** Battery generators have `Pmin` = -`Pmax`, their EIA-860
   energy capacity (4 h where none is reported; 21.3 GWh in all), `eta_ch`
   and `eta_dis` 0.9, self-discharge 0.02 per month and aging 5 $/MWh, and
   start and end half full. ERCOT has no pumped storage.
8. **Areas.** All buses are in area 1 (ERCO). Bus numbers are 1000 plus the
   order of the bus from north to south. GLM has no area class, so the area
   is a `pp_area` object named `ERCO`, with its area number and price
   reference bus (the bus with the most installed non-storage capacity).
9. **Base case.** A DC OPF dispatches the generators with storage idle.
   With the typical ratings it has no solution: the reduced network has
   too few parallel 138 kV paths near Houston and the coast. The ratings
   of the 50 branches loaded above 80% by a DC OPF without ratings are
   raised so that they are loaded at 80% (the Eastern model does the same
   when its AC OPF fails). Shunt capacitors (18.9 GVAr) and reactors
   (0.7 GVAr) are added at generator buses whose generators cannot hold
   their voltages within their reactive limits in the power flow of that
   dispatch. An AC OPF (PIPS, bus voltages 0.94 to 1.06 pu) then sets the
   dispatch (55.6 GW, 1.17 M$/h) and the generator voltages; the case holds
   the power flow solution of that dispatch (losses 1.9 GW, angle spread
   102°, voltages 0.97 to 1.06 pu, highest branch loading 91% of rating).

| type | generators | installed GW | `Pmax` GW | dispatch GW |
|---|---:|---:|---:|---:|
| W wind | 145 | 40.23 | 13.60 | 13.60 |
| CC gas combined cycle | 46 | 38.74 | 38.74 | 26.14 |
| S solar | 151 | 30.06 | 7.21 | 7.21 |
| BA battery | 138 | 13.52 | 13.51 | 0.00 |
| C coal | 10 | 12.73 | 12.73 | 3.34 |
| ST gas steam | 21 | 10.14 | 10.14 | 0.00 |
| CT gas turbine | 42 | 9.13 | 9.13 | 0.00 |
| N nuclear | 2 | 4.98 | 4.98 | 4.98 |
| IC gas engine | 69 | 1.18 | 1.18 | 0.04 |
| O petroleum | 27 | 0.65 | 0.64 | 0.00 |
| H hydro | 12 | 0.54 | 0.18 | 0.18 |
| X other | 7 | 0.24 | 0.24 | 0.00 |
| B biomass and waste | 7 | 0.12 | 0.12 | 0.12 |
| total | 677 | 162.24 | 112.40 | 55.63 |

## Caveats

- The network is an equivalent: line routes, substations and lines below
  100 kV are not represented, impedances and ratings are typical values,
  and a bus stands for every plant and county nearest to it. 81 of the
  993 branches are synthetic links to plants and counties that the HIFLD
  data leaves unconnected, and 50 ratings are raised; flows are
  indicative only.
- Load is placed by population, so large industrial loads (the Houston
  Ship Channel, Permian Basin oil and gas) are spread over the ERCOT
  counties. Panhandle counties near ERCOT wind plants are taken to be in
  ERCOT although much of their load is served by SPP utilities, and get a
  share of the ERCOT load. Load is the 2025 annual average, well below
  peak load.
- The capacity factors are US averages; ERCOT wind and solar output
  differs. Hydro, wind and solar run at their `Pmax` in an OPF because
  they have no cost.
- The Kiamichi Energy Facility in Oklahoma is in the model because
  EIA-860 reports it in ERCO; it is joined to ERCOT by a synthetic 345 kV
  link.
- The DC ties to the Eastern Interconnection and Mexico (about 1.2 GW)
  are not modeled.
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
4. US Census Bureau, 2020 Centers of Population by County,
   https://www2.census.gov/geo/docs/reference/cenpop2020/county/
5. Oak Ridge National Laboratory and US Department of Homeland Security,
   HIFLD Transmission Lines, served by the National Energy Technology
   Laboratory, https://arcgis.netl.doe.gov/server/rest/services/Hosted/Energy_Transition_Atlas_493d6/FeatureServer/18
