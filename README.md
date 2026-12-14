# LNG arbitrage globe

Live page: https://baron-ling.github.io/lng-arbitrage-globe/

A 3D globe of the seaborne LNG trade built only from free data. For nine export terminals and ten import terminals it works out the FOB netback of a cargo on every sea route, which destination wins, the Asia-versus-Europe arb and the spread at which it flips. A knockout panel closes Panama, Suez/Bab el-Mandeb, Hormuz or Malacca, and shows cargoes rerouting, voyage days and shipping costs rising, and Gulf supply being stranded when Hormuz shuts.

The framing comes from systems biology. The shipping network is treated like a gene regulatory network: chokepoints are hub nodes, their betweenness centrality says how much flow depends on them, and a knockout removes a node to see how the system reroutes and which outputs change sign.

![Globe with Suez and Bab el-Mandeb closed: Europe-bound cargoes from the Gulf, Asia and Australia go round the Cape](docs/screenshot.png)

## Reproduce

```
git clone https://github.com/Baron-Ling/lng-arbitrage-globe.git
cd lng-arbitrage-globe
make install
make all
```

`make all` downloads the raw data, processes it, computes the sea routes, runs the model and scenarios, runs the tests and writes the site data. No API keys. Then `make serve` and open http://localhost:8000 (`make serve PORT=8765` if 8000 is taken). The page fetches JSON, so it needs HTTP, not `file://`.

Without Make: `python -m lngglobe build`. Offline, or if a download fails: `make all OFFLINE=1` builds from `data/snapshot/`, and the log says which source each series came from.

Python 3.11 or later. Every dependency is pinned in `requirements.txt` and the CDN script is pinned with a Subresource Integrity hash.

## How it works

**Netback.** All figures are USD per MMBtu loaded at the export terminal, so they compare directly with an FOB cost.

```
L = loaded MMBtu = 174,000 m3 x 0.98 x 0.45 t/m3 x 52 MMBtu/t = 3.99 million
D = L x (1 - boiloff_per_day x laden_days)
F = charter_rate x round_trip_days + canal_fees + port_costs        (round voyage)
shipping_cost = F / L + P x (1 - D / L)       boil-off valued at destination price P
regas_cost    = regas x D / L
netback       = P - shipping_cost - regas_cost
```

The ballast leg retraces the laden route, so canal fees apply both ways. For each origin and destination the model takes the cheapest open path (direct, Panama, Suez or Cape) and records which.

- **Arb signal**: best Asia netback minus best Europe netback per origin. Positive means the cargo goes east.
- **Breakeven spread**: the Asia-minus-Europe price spread at which those two netbacks are equal. Netback is linear in price with slope D/L, so it is exact: current spread minus arb / (D/L). It depends on shipping only, plus a small boil-off term that scales with price.
- **US arb**: best netback minus 1.15 x Henry Hub plus a tolling fee. Negative means the cargo would be cancelled.

A note on the brief: it divided fixed costs by delivered volume and also charged boil-off at the destination price. That mixes two bases and differs from the exact form above by about 0.03 USD/MMBtu, so the per-loaded form is used.

**Routes.** `searoute` 1.6.2 finds the shortest path on its maritime network for every origin-destination pair, once for each subset of the four knockout controls blocked (16 per pair). A scenario's candidates are the paths for every blocked set that contains its closures. Python precomputes all geometries and distances; the browser does only the cost arithmetic.

**Knockouts.**
- Closed: the passage is blocked; cargoes take the cheapest remaining path.
- Restricted (Panama in 2023): each transit adds `delay_days`, and a cargo gets through with `transit_probability`; otherwise it takes the best route avoiding the chokepoint. Costs and days are the probability-weighted mix.
- Hormuz: Ras Laffan and Das Island have no route that avoids the strait, so closing it removes their supply ("supply knocked out") rather than lengthening a voyage. Oman loads outside the strait and keeps shipping.

Each scenario reports per-route changes in voyage days and shipping cost, which arbs flip sign (in the chosen month and counted over all months), supply knocked out, and a tonne-mile index: capacity-weighted laden distance against the all-open baseline, with flows from each origin split across destinations by import capacity.

**Centrality.** Betweenness is computed on searoute's own graph (about 9,700 nodes and 16,000 edges) in networkx, restricted to terminal-to-terminal shortest paths, both unweighted and weighted by those capacity flows. It is cross-checked against `networkx.edge_betweenness_centrality_subset`. A knockout removes the closed passages' edges and recomputes. These are shortest-distance paths, so they describe topology; the cost model can still prefer a longer route when canal fees make it cheaper.

**Two implementations.** The model is written in Python (`lngglobe/model.py`, the reference) and ported to JS (`site/js/model.js`) so the sliders work live. `tests/test_parity.py` runs the JS in V8 through the pinned `mini-racer` package and requires agreement to 1e-6 on every fixture case, so no Node install is needed.

## Example output

October 2026, the latest month with all three price series. Asia proxy 28.98, Europe proxy 28.63, Henry Hub 2.99 USD/MMBtu, charter 60,000 USD/day.

| Origin | Asia: dest, route, netback | Europe: dest, route, netback | Arb | Breakeven spread | US arb |
|---|---|---|---|---|---|
| Sabine Pass | Tokyo Bay, Panama, 26.89 | Dunkirk, direct, 27.51 | -0.62 | +0.99 | +21.07 |
| Ras Laffan | Dahej, direct, 27.99 | Dunkirk, Suez, 26.87 | +1.11 | -0.76 | |
| Gorgon | Pyeongtaek, direct, 27.96 | Dunkirk, Cape, 26.63 | +1.33 | -0.99 | |
| Bonny | Dahej, Cape, 27.16 | Dunkirk, direct, 27.58 | -0.42 | +0.78 | |

| Scenario | Tonne-mile index | Supply knocked out | US Gulf to Japan | Qatar to NW Europe |
|---|---|---|---|---|
| Panama closed | 110.6 | 0 | +15.5 days (Cape) | |
| Suez / Bab el-Mandeb closed | 110.5 | 0 | | +11.4 days (Cape) |
| Hormuz closed | 69.4 | 82.8 mtpa | | stranded |
| Malacca closed | 104.1 | 0 | | |
| Panama restricted (2023 drought severity) | 110.6 | 0 | +15.5 days (Cape) | |

Gorgon's European cargo goes round the Cape even with Suez open: at 60,000 USD/day the extra days cost less than the 2026 Suez tolls. With the drought severity (12 extra days at each transit) a restricted Panama also loses to the Cape, so it behaves like a closure.

Over the 130 months since 2016, closing Panama flips the US arb from east to west in 10 months; closing Suez flips the Gulf arb in 2.

## Data

| Input | Source | Licence and attribution |
|---|---|---|
| Henry Hub spot, daily | EIA, series DHHNGSP via FRED keyless CSV | Public domain, citation requested. U.S. Energy Information Administration, retrieved from FRED, Federal Reserve Bank of St. Louis |
| Asia LNG price, monthly (JKM proxy) | IMF Primary Commodity Prices, PNGASJPUSDM via FRED | Copyright IMF, citation required (imf.org/external/terms.htm). International Monetary Fund, retrieved from FRED |
| Europe gas price, monthly (TTF proxy) | IMF Primary Commodity Prices, PNGASEUUSDM via FRED | As above |
| Sea routes | `searoute` 1.6.2, built on the Eurostat SeaRoute maritime network | searoute: Apache-2.0. Eurostat SeaRoute: EUPL-1.2 |
| Land polygons | Natural Earth 1:110m land, v5.1.2 | Public domain |
| Terminals | `data/static/terminals.csv`, capacities from the GIIGNL Annual Report 2026 Edition (2025 data), source per row | Figures cited, report free to download |
| Freight | `data/static/freight_weekly.csv`, hand-logged | Ships with example rows only, which are ignored by default |
| JOGMEC spot survey | `data/static/jogmec_spot.csv`, manual | Optional overlay; empty by default |
| Global Gas Infrastructure Tracker (optional) | Global Energy Monitor, saved by the user to `data/manual/` | CC BY 4.0. Not used by the default build |
| Live AIS (optional) | aisstream.io, needs a free key | Off by default |

Every download is logged in `data/raw/manifest.json` with URL, retrieval time, sha256 and licence. Every hand-entered number is in a CSV with a `source` column or in `config/*.yaml` with a unit and source; where no published figure exists, the source says it is a modelling assumption.

## Limitations

- Asian and European prices are monthly IMF proxies, not daily JKM or TTF. The Asia series is a Japan import price, partly oil-indexed. All Asian destinations share it, so the nearest Asian terminal usually wins; set a regional basis in `config/assumptions.yaml` to change that.
- Freight is hand-logged or set with a slider, not a Spark assessment feed.
- Canal tolls are December 2026 tariffs applied to every month, so earlier years carry today's Suez surcharge and none of the past rebates. The Suez toll assumes 102,000 Suez Canal net tons, inferred from a rule of thumb, not a ship's certificate.
- Port costs are one figure per call for all loading ports and one for all discharge ports. No per-unit regas tariff is published for Japan or Korea, so that region uses an assumed 0.40 USD/MMBtu. China and India tariffs are converted at December 2026 exchange rates.
- Terminal capacities are end-2025 nameplate figures (GIIGNL); Corpus Christi trains started in 2026, NLNG Train 7 and the 2026 Dahej expansion are not included.
- Routes are shortest by distance per candidate; the ballast leg retraces the laden route; bunker fuel beyond boil-off and ballast heel are not modelled.
- Each replay applies one setting for its whole window. The Panama severity comes from the share of US LNG deliveries to Asia that still went via the canal, which mixes canal limits with traders' route choices. The suez_red_sea, hormuz and malacca 'restricted' defaults are illustrative, not calibrated to an event.
- The live AIS layer is terrestrial, crowd-sourced, cannot tell LNG carriers from other large tankers, and is optional. Its parser follows the aisstream.io documentation but has not been run against live data here.

With Platts JKM, ICE TTF and Spark freight plugged in, the same pipeline runs daily.

## Layout

```
config/          assumptions, chokepoints, scenarios and download sources (YAML)
data/static/     hand-curated CSVs
data/raw/        downloads (gitignored) and manifest.json
data/snapshot/   committed fallback: monthly prices and land polygons
data/processed/  build outputs (gitignored)
lngglobe/        fetch, process, terminals, routes, model, network, scenarios, export, ais
site/            static page: index.html, js/model.js, js/app.js
tests/           pytest, including the Python/JS parity test and fixtures
notebooks/       walkthrough.ipynb
```

Useful commands: `make fetch`, `make routes`, `make model` (prints the baseline table), `make scenarios` (prints scenario, flip, replay and centrality tables), `make test`, `make snapshot` (refresh the committed snapshot from a fully live build). The notebook needs `pip install -r requirements-notebook.txt`.

## Deploy

`.github/workflows/pages.yml` builds from the committed snapshot on every push to `main` and publishes `site/` to GitHub Pages. Run it by hand (workflow_dispatch) to download fresh data first. `ci.yml` runs the same offline build and tests on Python 3.11 and 3.14 for pull requests. In a fork, enable Pages with "GitHub Actions" as the source in the repository settings.

Scenario presets can be linked directly, for example `#hormuz_closed` or `#replay_panama_2023`.

## Checked before relying on

- FRED's keyless CSV: the date column is `observation_date` and missing days are blank. Its CDN rejects some custom User-Agents, so the fetcher keeps urllib's default and retries.
- searoute 1.6.2: restriction names are `panama, suez, babalmandab, ormuz, malacca, sunda, gibraltar` among others. It keeps the last restriction list on a cached graph, so every call passes one explicitly. With `append_orig_dest=True` a blocked route comes back as a straight line across land, so terminal end points are added separately. It has no tag for Dover or the Cape of Good Hope (its `south_africa` tag is a Southern Ocean edge), so those are detected with gate lines in `config/chokepoints.yaml`.
