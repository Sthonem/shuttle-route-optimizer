# Shuttle Route Optimizer

[![ci](https://github.com/Sthonem/shuttle-route-optimizer/actions/workflows/ci.yml/badge.svg)](https://github.com/Sthonem/shuttle-route-optimizer/actions/workflows/ci.yml)

Decision support for the employee shuttle of a shift-based plant. It starts
from the pick-up points employees use today, merges them into shared stops,
routes the vehicles on the real road network with **OR-Tools**, and computes
the **exact minimum fleet** for the whole day. Every answer is shown next to
what it costs and what it assumes: who walks further, how many drivers a
smaller fleet needs, on how many days the plan holds, and which contract
clause moves the result. **All data is synthetic: the example plants, their
employees, fleets and costs are generated and belong to no real company.**

> Status: **323 tests pass offline** (committed road matrices, no network).
> CI runs lint, the tests on Python 3.12 and 3.13, a smoke run of every screen
> and of the CLI commands on all seven scenarios, and a Docker build.
>
> The application and its code are in **Turkish**: it was written for
> Turkish-speaking operations staff. This README, the English guide inside the
> app (`/en`) and the [glossary](#repository-map-and-glossary) cover it for
> everyone else.

![Landing page of the app (English guide): six findings from the example plant, each computed from a stored result](docs/img/giris-en.png)

## Problem

Take a plant that runs two 12-hour shifts. Every day about 500 people are
brought in and taken home in seven waves by a subcontractor's minibuses. In an
operation like this nobody designs the network: each employee agrees a pick-up
point with a driver, and the routes grow one favour at a time. The question
that gets asked is *how many vehicles do we need?*, and a route optimiser will
happily print a number. That number is not a decision yet:

- It depends on **what the contract says**. Vehicles that stay at the plant all
  day can chain trips; vehicles the subcontractor sends elsewhere after two
  idle hours cannot.
- It has **a price somebody else pays**. Fewer stops means some employees walk
  further than the arrangement they made with their driver.
- **Vehicles are not drivers.** A vehicle chain that spans the day does not fit
  one driver's working time.
- It assumes **everyone shows up and traffic behaves**.
- And the tool has to say **which of its numbers are exact, which are
  heuristic, and which it could not establish**.

The project is built around those five points. It is a decision-support tool
with an optimiser inside, not the other way round. The plant above is the
example scenario that ships with the repository; it is invented.

## Architecture

```mermaid
flowchart LR
    sen[Scenario JSON<br/>facility · trips · fleet<br/>contract · constraints] --> eng
    data[(Synthetic employees<br/>recorded road matrix)] --> eng
    osrm[(OSRM server)] -. optional, live .-> eng

    subgraph eng[Engine · servis/]
        stops[Stop selection<br/>set cover] --> route[Routing per trip<br/>OR-Tools · capacity · ride-time limit]
        route --> kpi[KPIs<br/>walking impact]
        route --> sched[Exact daily schedule<br/>minimum path cover]
        sched --> drv[Driver shifts]
        route --> mc[Monte Carlo<br/>service level]
        route --> plan[Plan · driver sheet · CSV]
    end

    subgraph web[Web · web/]
        api[FastAPI · Jinja2<br/>no build step] --> q[Job queue<br/>dedup · cancel · bounded]
        show[(Precomputed<br/>example results)] --> api
    end

    q --> eng
    cli[cli.py] --> eng
```

**Scenario.** One JSON file describes a facility: location, trips (arrival and
departure waves), fleet by vehicle type, contract model, ride-time and walking
limits, vehicle ownership, and the driver's local knowledge (no-go zones,
timed closures). Nothing facility-specific is hard-coded; seven scenarios ship
with the repository.

**Stop selection** ([`servis/stops.py`](servis/stops.py)). Candidate stops are
the pick-up points in use today, so every stop is a place a vehicle already
pulls over. A greedy set cover picks the fewest stops such that nobody walks
more than a maximum, and nobody walks more than a chosen *extra* distance
compared with today. A point inside a no-go zone cannot be a stop; the people
there are assigned to the nearest allowed stop and reported as exceptions.

**Routing** ([`servis/solver.py`](servis/solver.py)). Each trip is a capacitated
vehicle routing problem with a heterogeneous fleet and a maximum ride time,
solved with OR-Tools: a sweep-clustering start and a cheapest-insertion start
are raced, each followed by guided local search. A stop with more people than
the smallest vehicle is split so a second vehicle can serve it; a vehicle that
takes several pieces of one stop pays the fixed stopping loss once. The
objective weights come from the contract model: with a per-vehicle contract
the vehicle count dominates, travel time breaks ties and kilometres carry no
weight; with a per-trip contract each vehicle used costs the per-trip fee.

**What "no solution" means.** When the search returns nothing, the solver
reports one of two different things. *Proven infeasible*: a certificate that
can be checked by hand (one stop alone exceeds the ride-time limit, or the
total time needed exceeds vehicles × limit). *Not found within the budget*:
the ride-time limit is relaxed into a penalty and the search is repeated; if a
plan with zero overtime turns up it is feasible for the original problem,
otherwise the result says how far the best attempt was from feasible. The UI
never calls the second case infeasible.

**Exact fleet** ([`servis/cizelge.py`](servis/cizelge.py)). Every vehicle-trip
of the day is a task. Two tasks are linked if one vehicle can finish the first
and reach the second in time, with or without an empty leg, inside the
ownership window. The fewest chains that cover all tasks is a minimum path
cover, computed by bipartite matching (`tasks − maximum matching`): the exact
minimum fleet for these trips, each chain run by a vehicle large enough for
its fullest trip. With that count fixed, a small CP-SAT model then minimises
how many vehicles must be of the larger types (largest type first) and checks
the result against the larger vehicles the scenario's fleet has. If no
schedule of that size fits, the screen says how many vehicles the fleet's
large-vehicle count actually requires, or proves that it cannot be done. This
part is validated against brute force on random small instances. The routes
themselves are heuristic.

**Drivers, uncertainty, plan.** Vehicle chains are cut into driver shifts
under assumed working-time rules ([`servis/surucu.py`](servis/surucu.py));
empty repositioning legs count as driving, not as rest. A
Monte Carlo run draws absenteeism, unplanned riders and traffic deviation and
reports a service level instead of a single fleet number
([`servis/dayaniklilik.py`](servis/dayaniklilik.py)). A solved trip becomes a
saved plan: a printable driver sheet and CSV exports
([`servis/plan.py`](servis/plan.py)). The driver sheet carries stop, time and
head count only; the employee-to-stop assignment is a separate file.

**Travel times** ([`servis/geo.py`](servis/geo.py)). The repository ships a
precomputed road matrix per scenario (OSRM, OpenStreetMap data), so the app
answers on the real road network with no network access. Points outside the
recorded matrix go to a live OSRM server if one is allowed, and the result
states which travel model produced it. There is no silent fallback to the
synthetic model.

**Web** ([`web/`](web)). Server-rendered FastAPI and Jinja2, about 400 lines of
vanilla JavaScript, no build step. Requests never touch engine state; jobs run
in a bounded in-process queue with real cancellation (an OR-Tools search
limit), and identical requests share one job. Each screen is one record in a
registry ([`web/analizler.py`](web/analizler.py)); adding a screen does not
change the routes or the menu template.

## Demo

The landing page (`/`) opens on precomputed results for the example plant, so
a first visit needs no waiting. Each card is built from the stored result, not
typed by hand, and opens the full screen behind it. "Run it yourself" starts a
fresh solve with your own parameters.

| | |
|---|---|
| ![Exact schedule: minimum fleet for the day and its sensitivity to vehicle ownership](docs/img/kesin-cizelge.png) | ![Daily fleet: concurrency profile, vehicle chains, vehicles versus drivers](docs/img/gunluk-filo.png) |
| ![Decision table: extra walking against stops, vehicles and distance](docs/img/karar-tablosu.png) | ![Routes on the street map](docs/img/harita.png) |

The eleven screens:

| Screen | In English | What it answers |
|---|---|---|
| `Sefer çöz` | Solve a trip | Optimises one trip and compares it with today's arrangement. |
| `Günlük filo` | Daily fleet | Every trip of the day: concurrency profile, exact minimum fleet, vehicles versus drivers. |
| `Karar tablosu` | Decision table | Extra-walking threshold against stops, vehicles and distance, with the number of employees who pay for it. |
| `Harita` | Map | The routes of a solved trip on a street map. |
| `Kesin çizelge` | Exact schedule | Minimum path cover over the day's vehicle-trips and its sensitivity to vehicle ownership. |
| `Süre tablosu` | Ride-time table | How the vehicle count reacts to the ride-time limit: is the limit binding, or the capacity? |
| `Sürücü ihtiyacı` | Driver requirement | Vehicle chains cut into driver shifts under working-time rules you can change. |
| `Dayanıklılık` | Robustness | Service level under absenteeism and traffic deviation: "enough on X % of days". |
| `Saha kısıtları` | Field constraints | Effect of the driver's local knowledge: no-go, timed and hard-to-reach zones. |
| `Kademeli varış` | Staggered arrival | Bringing groups at different times so one vehicle does two rounds, checked by the exact schedule. |
| `Ortak seçim` | Joint selection | Several solutions per trip, then one system-wide choice: idle vehicles are spent on shorter rides. |

`Kayıtlı planlar` (saved plans) lists the plans written to disk with their
driver sheets and CSV files.

## Measured Results

The table below is generated from the precomputed results in
[`web/vitrin/`](web/vitrin): the example two-shift plant (500 employees, 20
vehicles, seven trips), a 40-second solver budget per trip, travel times from
the recorded road matrix. A test fails if this table and the stored results
disagree.

<!-- vitrin:basla -->
| Screen | Result | What it says |
|---|---|---|
| Exact schedule (`Kesin çizelge`) | **17 ↔ 30 vehicles** | If the vehicles are dedicated to the plant all day, 17 are enough; if the subcontractor will not let one wait more than two hours, it takes 30. One contract assumption moves the answer more than any optimisation found. |
| Daily fleet (`Günlük filo`) | **33 drivers for 17 vehicles** | With dedicated vehicles the day's 64 vehicle-trips chain into 17 vehicles, but that schedule needs 33 drivers: the longest vehicle chain spans 14 h 26 min. "How many vehicles" is not "how many drivers". |
| Decision table (`Karar tablosu`) | **87 stops** | Accepting up to 300 m of extra walking turns 293 pick-up points into 87 stops. Against today's arrangement the vehicle count stays at 17, distance goes from 319 to 242 km and the average ride from 27 to 18 min. The price: 165 of 293 employees walk further than today. |
| Robustness (`Dayanıklılık`) | **72.5% service level** | Under absenteeism and traffic deviation, 17 vehicles are enough on 72.5% of 2000 simulated days. On nearly all the other days the problem is time, not seats: the longest route (69 min against a 75-minute limit) runs over on 27.4% of days. Spare vehicles do not change that; shorter routes would. |
| Solve a trip (`Sefer çöz`) | **17 vehicles** | The busiest trip carries 293 people in 17 vehicles; the lower bound from capacity alone is 17 — a better algorithm cannot lower it. Picking everyone up at their own point takes 17 vehicles, 319 km and a longest ride of 75 min; with shared stops it is 17 vehicles, 242 km and 69 min. |
| Map (`Harita`) | **242 km** | 17 routes, 87 stops — following the road geometry. Longest ride 69 min. |
<!-- vitrin:bitis -->

How to read it:

- **The contract moves the answer more than the optimiser does.** The exact
  schedule is recomputed for each ownership assumption; the routes are the
  same in every row.
- **Fewer vehicles can mean more drivers.** Chaining trips shrinks the fleet
  and stretches each vehicle's day past what one driver can work.
- **Merging stops buys distance and ride time, not vehicles**, in this example:
  the vehicle count already sits on the capacity lower bound. The price is
  stated in the same sentence.
- **A fleet number is a service level.** With the vehicle count that is
  "optimal" on paper, the longest route runs past the ride-time limit on a
  share of simulated days. Spare vehicles do not help with that; the routes
  have to get shorter.

To reproduce:

```bash
python scripts/vitrin_uret.py            # about 10 minutes; rewrites web/vitrin and this table
python scripts/ekran_goruntuleri.py      # screenshots, from the running app
```

### Corrections made while preparing this release

Five statements the first version made did not hold for its own example.
They were found by regenerating every result and reading it against the code:

1. **"Today's arrangement is infeasible under the 75-minute limit; the solver
   proves it in seconds."** It did not prove anything: the first-solution
   heuristic returned nothing and the code called that infeasible. With the
   limit relaxed into a penalty the same trip has a feasible plan with the
   same number of vehicles. The solver now separates *proven infeasible* from
   *not found*, and the comparison with today's arrangement is back in the
   result.
2. **A decision-table row labelled "extra walking ≤ 150 m" showed a maximum
   extra walk of 414 m, without comment.** The employees behind that number
   have a pick-up point inside a no-go zone, so no threshold can apply to
   them: they walk to the nearest stop a vehicle can reach. The table now
   marks such rows and says how many people they are.
3. **"N vehicles ≠ N drivers" printed on a schedule where every chain fitted
   one driver.** The sentence was static. It is now derived from the result,
   and the dedicated-vehicle case, where it is true, is computed and shown
   beside it.
4. **"Adding vehicles does not solve the ride-time risk."** The robustness
   table keeps the routes fixed and adds vehicles as spare seats, so the
   constant risk column was a property of the table, not a finding. The
   screen now says that, and names shorter routes as the lever it does not
   measure.
5. **"Exact minimum fleet."** The capacity rule compared each trip with the
   vehicle type the single-trip plan had given the trip before it. On a mixed
   fleet it split chains that one larger vehicle could run: an example plant
   came out at 20 vehicles where 19 suffice. Vehicle size is now a property
   of the chain, and the number of larger vehicles needed is computed and
   checked against the fleet (above).

Two independent reviews of the engine and the web layer then found defects
that no screen showed directly. Each was reproduced, fixed and locked with a
regression test:

- cancelling six of the eleven screens did not stop the solver, because the
  job wrapper read the cancel flag from the wrong argument;
- under a per-trip contract the solver priced vehicles by their daily fee,
  which was zero in one example, so it never reduced the vehicle count;
- a vehicle serving several pieces of one large stop paid the fixed stopping
  loss once per piece;
- an empty repositioning leg between two trips was counted as a driver's
  break, hiding continuous-driving violations, and a shift that began with
  an empty leg was measured from after it;
- staggered arrival ignored the empty leg to the second wave's first stop and
  silently dropped a wave it could not solve;
- the ride-time table concluded "capacity is binding" from a single solved
  limit; night trips were missing from the concurrency profile;
- one visitor's repeated cancel could stop a job other visitors were waiting
  for.

The regression tests are named after the failure they lock
([`testler/test_saglamlik.py`](testler/test_saglamlik.py)).

## Failure Modes

| What goes wrong | What the system does |
|---|---|
| The solver finds no plan | Reports a checkable proof of infeasibility, or "not found within the budget" with the distance from feasible. Never presents the second as the first. |
| A trip of the day cannot be solved | The exact fleet is computed without it and the screen says so above the number, with the reason per trip. |
| The routing server is unreachable or rate-limited | Travel times come from the committed road matrix. If a point is not covered by it and no server is allowed, the job fails with a clear message. A scenario with no recorded matrix and no reachable server is computed with the synthetic model, and the result says so at the top of the screen. |
| Stored example results no longer match the data or the result format | Each result carries a content hash of scenario, employees and road matrix, and a format version. A stale file is not loaded, and a test fails in CI. |
| A visitor starts a long job and leaves | Jobs have a queue limit and a time ceiling, cancellation stops the OR-Tools search itself, and identical requests share one job. |
| A visitor cancels a job other visitors are also waiting for | The job keeps running for the others. Watchers are told apart by one functional cookie holding a random ID (no personal data), so each browser's cancel counts once. |
| A scenario file is malformed | It is rejected with the list of problems; the other scenarios keep working. |
| A request asks for a file outside a saved plan | Plan downloads accept known file names inside the plan directory only. In demo mode the employee-to-stop assignment cannot be downloaded. |
| An employee's pick-up point is where a vehicle cannot stop | They are assigned to the nearest allowed stop and counted as an exception to the walking threshold, on the screen that shows the threshold. |

Known limits:

- **The data is synthetic.** Numbers show what kind of output the method
  produces. None of them is a saving at a real company.
- **Traffic factors are not calibrated.** Free-flow road times are scaled by
  assumed time-of-day factors. [`servis/saha.py`](servis/saha.py) and
  [`servis/kalibrasyon.py`](servis/kalibrasyon.py) turn a GPS trace of a real
  trip into measured factors; no real trace is included.
- **Routing is heuristic.** A vehicle count is called optimal only when it
  equals the capacity lower bound. The infeasibility certificates are sound
  but weak: a tight instance usually ends as "not found", not as a proof. The
  exact fleet is exact for the routes it is given, not for all possible routes.
- **Driver rules are assumptions**, not legal advice.
- **One process.** Jobs and results live in memory; a restart loses unsaved
  results. Scaling out means moving the queue out, not adding workers.
- **No authentication.** The app binds to localhost by default. Run it behind
  a reverse proxy before giving it real data.
- **The interface is Turkish.** The landing page has an English guide; the
  result screens are not translated.

## How to Run

### Local (Python 3.12+)

```bash
python -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"
python web_calistir.py                   # http://127.0.0.1:8600
```

The server needs no network: employees and road matrices are in
[`data/`](data). The street map in the browser loads OpenStreetMap tiles.

### Docker

```bash
docker compose up --build                # http://localhost:8600
```

The image runs as a non-root user in demo mode and writes only under `/veri`.
The server makes no outbound requests.

### Command line

```bash
python cli.py senaryolar                                        # list scenarios
python cli.py coz --senaryo iki_vardiya_fabrika --vardiya GG    # solve one trip
python cli.py cizelge --senaryo iki_vardiya_fabrika             # exact daily fleet
python cli.py plan --senaryo iki_vardiya_fabrika --vardiya GG   # save a plan and a driver sheet
```

### Tests

```bash
ruff check . && ruff format --check .
pytest -q                                                # offline
python scripts/duman_testi.py --hizli --senaryo iki_vardiya_fabrika --gercek-yol --sure 2
python scripts/duman_testi.py --yalniz-cli --sure 2      # 14 CLI commands on every scenario
```

### Configuration

Everything is optional; defaults suit local use. See
[`.env.example`](.env.example) and [`servis/ayarlar.py`](servis/ayarlar.py).

| Variable | Default | Meaning |
|---|---|---|
| `SERVIS_OSRM` | `acik` | `kapali` forbids outbound routing requests: recorded matrices only, straight lines on new maps. |
| `OSRM_URL` | public demo server | Your own OSRM server. Required before using real employee locations. |
| `SERVIS_DEMO` | off | Public-demo mode: the employee-to-stop assignment cannot be downloaded. |
| `SERVIS_VARSAYILAN_SURE` / `SERVIS_AZAMI_SURE` | 40 / 60 | Default and maximum solver budget per solve, in seconds. |
| `SERVIS_IS_TAVANI_SN` | 600 | Estimated-duration ceiling above which a job is refused. |
| `SERVIS_KUYRUK_BOYU` | 8 | Jobs that may wait in the queue. |
| `SERVIS_CIKTI_DIZINI`, `SERVIS_PLAN_DIZINI` | `./cikti`, `./planlar` | Where caches and saved plans are written. |
| `HOST`, `PORT` | `127.0.0.1`, `8600` | Bind address of `web_calistir.py`. |

Further variables (data and scenario directories, worker count, request
spacing for the routing server, number of saved plans kept) are in
`servis/ayarlar.py`.

### Regenerating the sample data

```bash
python scripts/ornek_veri_uret.py --senaryo ofis_plaza   # employees + road matrix for one scenario
```

Employees are generated from a fixed seed. Building a road matrix queries an
OSRM server; against the public demo server the script waits one second
between requests, as its usage policy asks, and should only ever be given
synthetic points.

### Using real data

1. Run your own OSRM server and set `OSRM_URL`. Employee locations are
   personal data and do not belong on a public routing server.
2. Describe the facility in a scenario file ([`senaryolar/`](senaryolar)) and
   put the employee file next to the samples in `data/`.
3. Record a few real trips with a phone and calibrate the traffic factors
   (`python cli.py saha`).
4. Collect the driver's local knowledge into the scenario's constraint list.
5. Confirm the contract model and the vehicle-ownership rule first: they change
   the answer more than anything computed here.

## Repository Map and Glossary

```
servis/        engine: scenario, stops, solver, schedule, drivers, robustness, plan, travel times
web/           FastAPI app: registry of screens, job queue, templates, static files, example results
cli.py         every analysis from the command line
senaryolar/    seven scenario files
data/          synthetic employees and recorded road matrices per scenario
scripts/       sample data, example results, screenshots, smoke test
testler/       tests; each class documents the failure it locks
docs/img/      screenshots, generated from the running app
```

| Turkish | English | Turkish | English |
|---|---|---|---|
| senaryo | scenario | sefer | trip (one arrival or departure wave) |
| vardiya | shift | geliş / çıkış | arrival / departure |
| durak | stop | buluşma noktası | pick-up point agreed with the driver |
| araç / filo | vehicle / fleet | sürücü | driver |
| zincir | chain of trips done by one vehicle | çizelge | schedule |
| ek yürüme | extra walking compared with today | azami yolculuk | maximum ride time |
| çözücü bütçesi | solver time budget | çözümsüz / bulunamadı | proven infeasible / not found |
| sözleşme modeli | contract model | araç sahipliği | vehicle ownership (dedicated or shared) |
| vitrin | precomputed example results | föy | driver sheet |
| kanıt | proof | tanı | diagnosis |

## Credits

Routing by [Google OR-Tools](https://developers.google.com/optimization)
(Apache-2.0). Road network times and map data ©
[OpenStreetMap](https://www.openstreetmap.org/copyright) contributors (ODbL),
routed with [OSRM](https://project-osrm.org/). Maps drawn with
[Leaflet](https://leafletjs.com/) (BSD-2-Clause), vendored under
`web/statik/vendor/`. The stop-selection loop and multi-stop handling follow
Sciortino, Lewis and Thompson (2021); the scenario-generation and joint
selection idea follows Bertsimas, Delarue and Martin (2019).
