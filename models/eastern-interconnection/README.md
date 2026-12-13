Eastern Interconnection reduced model
=====================================

`eastern.glm` is a 1000-bus PYPOWER model of the US part of the Eastern
Interconnection, built from public data by `build_eastern.py`. It uses
`module pypower` only (no clock, recorders, players or schedules), like the
other models in this package. The auxiliary CSV files have the layout of the
WECC 240 example of eudoxys/ppedit (`examples/wecc240`).

| File | Content |
| ---- | ------- |
| `eastern.glm` | the model: 1000 buses, 3268 generators with cost curves, 3205 branches, 188 storage units, bus geodata, areas named by BA |
| `eastern_ba.csv` | `BUS_I,NAME,BA,NOTE`: EIA-930 balancing authority of each bus and why |
| `eastern_geodata.csv` | `BUS_I,LAT,LON,GEOHASH,NAME,GEN,LOAD,BA,COUNTY`: bus location, installed generation and average load (GW), BA, county FIPS code |
| `eastern_cost.csv` | `id,model,startup,shutdown,cost`: one polynomial cost (`c2,c1,c0`, $/h with P in MW) per generator; `id` is the bus name and generator type |
| `eastern_storage.csv` | `gen_i,bus_i,Es,Emin,Emax,Smax,eta_ch,eta_dis,self_discharge,aging,Eend,status`: one storage row per battery or pumped storage generator |
| `eastern_gentypes.csv` | `type,c2,c1,c0,basis`: cost of each generator type and its source |
| `build_eastern.py` | the script that writes all of the above |

Rebuild the model with

    python3 build_eastern.py --download --data DATA_FOLDER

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

1. **Interconnection.** A generator is in the Eastern Interconnection when
   its plant's balancing authority (BA) is one of the 29 EIA-930 BAs of the
   Eastern Interconnection (`EI_BA` in the script; plants with no BA take
   that of the nearest plant). Plants under 25 MW whose BA puts them in
   another interconnection than 8 of their 10 nearest plants are moved to
   their neighbors' interconnection (22 plants, e.g. a 1.8 MW solar plant
   in Austin, Texas, reported in MISO). A county is in the interconnection
   of most of its 7 nearest plants, and its BA is that of most of its 5
   nearest Eastern plants.
2. **Loads.** The 2025 retail sales of each state (bundled, energy-only
   and other rows; delivery-only rows repeat energy-only sales) are divided
   by 8760 h. In states that lie wholly in the Eastern Interconnection all
   sales count; in the others (Texas, New Mexico, Montana, Nebraska, South
   Dakota, ...) only the sales of utilities in Eastern BAs count. Each
   state's load is shared among its Eastern counties by 2020 population.
   The total is 329.8 GW average load, with a 0.98 power factor. BA totals
   are close to EIA-930 averages (PJM 93.7 GW, MISO 69.6 GW, SPP 32.5 GW,
   Southern 26.2 GW).
3. **Buses.** The 12,001 Eastern plants and load counties are grouped into
   1000 clusters by k-means on their projected locations, weighted by the
   square root of their capacity plus load (so that large plants and cities
   get their own buses without leaving rural areas without one). Each bus
   is placed at the plant or county population center of its cluster that
   minimizes the MW-weighted distance to the others, and every plant and
   county is then attached to its nearest bus. Buses are named for that
   plant or county.
4. **Branches.** Each HIFLD line end is attached to its nearest bus (ends
   outside the interconnection, by the 5 nearest plants and counties, are
   dropped). A line whose ends are at two different buses is a circuit
   between them; circuits between the same two buses at the same voltage
   class (115, 138, 161, 230, 345, 500, 765 kV) form one branch. A branch's
   length is 1.15 times the great-circle distance between its buses (at
   least 5 km), with typical overhead line constants per km for its class
   (`LINE` in the script) and its circuits in parallel. Its rating is the
   thermal rating of its circuits, or for long branches the flow that gives
   a 30° angle across it (a St. Clair curve limit). HVDC lines are not
   modeled. The 12 islands left by this are joined to the main network by
   230 kV double circuits to their nearest bus: northern and eastern Maine
   and the US buses of NBSO (in reality joined through New Brunswick), the
   Upper Peninsula of Michigan (the Straits of Mackinac cables), the
   Virginia Eastern Shore, South Fork Wind, and several wind and solar
   plants of the Plains. A bus's `baseKV` is the highest class of its
   branches; branch impedances are in per unit on their own voltage class,
   so the case has no transformers.
5. **Generators.** One generator per bus and type (`eastern_gentypes.csv`
   lists the types). `Pmax` is the net summer capacity, except wind and
   solar (nameplate). For a single snapshot of average conditions, wind,
   solar and conventional hydro, which have no fuel cost, have their `Pmax`
   set to their 2025 US capacity factor (wind 33.8%, solar 24.0%, hydro
   34.4%); `mBase` keeps the installed capacity. Reactive limits are +0.5
   and -0.3 times installed capacity for synchronous machines and ±0.33
   for inverter-based ones. Installed capacity is 838 GW; total `Pmax`
   706 GW.
6. **Costs.** `c1` is the 2025 variable cost of the type: tested heat rate
   times average fuel cost plus the O&M expense of the plant category
   (nuclear: fuel and O&M expenses). Hydro, wind, solar and storage have no
   fuel cost (`c1` 0). `c2` = 0.2 `c1` / (2 `Pmax`) so that the marginal
   cost rises by 20% from no load to `Pmax`. Startup, shutdown and `c0` are
   0.
7. **Storage.** Battery and pumped storage generators have `Pmin` =
   -`Pmax`. Batteries have their EIA-860 energy capacity (4 h where none is
   reported), `eta_ch` and `eta_dis` 0.9, self-discharge 0.02 per month,
   aging 5 $/MWh; pumped storage has 24 h, 0.8 and 0.9, no self-discharge,
   aging 0.01 $/MWh, as in the WECC 240 example. Every unit starts and ends
   half full.
8. **Areas.** Each bus takes the BA with the largest share of its
   generation and load. Areas are numbered in alphabetical order of their
   BA codes and bus numbers are the area number times 1000 plus the order
   of the bus from north to south. GLM has no area class, so each area is
   a `pp_area` object named by its BA code, with its area number and
   price reference bus. The price reference bus is the area's bus with
   the most installed non-storage capacity, or else its lowest-numbered
   bus.
   The BA of each bus is also in `eastern_ba.csv` and the geodata `BA` column.
9. **Base case.** A DC OPF dispatches the generators with storage idle.
   Shunt capacitors (24.8 GVAr) and reactors (8.0 GVAr) are added at
   generator buses whose generators cannot hold their voltages within their
   reactive limits in the power flow of that dispatch. An AC OPF (PIPS,
   bus voltages 0.94 to 1.06 pu) then sets the dispatch (332.6 GW, 8.80
   M$/h) and the generator voltages; the case holds the power flow
   solution of that dispatch (losses 2.8 GW, angle spread 79°, voltages
   1.00 to 1.06 pu, no branch above its rating).

| area | BA | buses | installed GW | load GW |
|---:|---|---:|---:|---:|
| 1 | AECI | 9 | 4.95 | 0.60 |
| 2 | CPLE | 27 | 17.89 | 8.16 |
| 3 | DUK | 23 | 26.64 | 11.26 |
| 4 | FMPP | 1 | 0.11 | 0.11 |
| 5 | FPC | 11 | 13.47 | 5.22 |
| 6 | FPL | 28 | 41.87 | 16.47 |
| 7 | GVL | 1 | 1.61 | 0.51 |
| 8 | ISNE | 49 | 34.30 | 13.01 |
| 9 | JEA | 3 | 3.53 | 1.94 |
| 10 | LGEE | 6 | 9.22 | 3.94 |
| 11 | MISO | 292 | 197.00 | 69.64 |
| 12 | NBSO | 2 | 0.13 | 0.03 |
| 13 | NYIS | 47 | 41.11 | 16.85 |
| 14 | PJM | 197 | 210.72 | 93.70 |
| 15 | SC | 4 | 5.76 | 1.02 |
| 16 | SCEG | 8 | 6.06 | 3.94 |
| 17 | SEC | 1 | 1.95 | 0.63 |
| 18 | SEPA | 2 | 0.94 | 0.30 |
| 19 | SOCO | 67 | 68.82 | 26.24 |
| 20 | SPA | 4 | 0.84 | 0.63 |
| 21 | SWPP | 166 | 99.52 | 32.54 |
| 22 | TAL | 2 | 0.79 | 0.48 |
| 23 | TEC | 3 | 10.54 | 4.35 |
| 24 | TVA | 47 | 40.35 | 18.24 |

## Caveats

- The network is an equivalent: line routes, substations and lines below
  100 kV are not represented, impedances and ratings are typical values,
  and a bus stands for every plant and county nearest to it. Power flows
  between areas are indicative only.
- Load is placed by population, so large industrial loads are spread over
  their state. Load is the 2025 annual average, well below peak load.
- The capacity factors are US averages; regional wind and solar output
  differs. Hydro, wind and solar run at their `Pmax` in an OPF because they
  have no cost.
- Canada (Ontario, Québec, the Maritimes, Manitoba, Saskatchewan) and the
  HVDC ties to ERCOT, WECC and Québec are not modeled.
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
