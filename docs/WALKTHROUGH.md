# Loom walkthrough script (about 8 minutes)

Record at 1440×900 with the hosted app in one tab and the repo in another. Before recording, run each sample trip once so its results are cached and load instantly.

---

**0:00–0:40 — What it is**
"This is Waycast. A driver enters origin, destination, departure time and load weight. It compares three routes by the forecast weather the truck will actually meet at each point, at the time it gets there, and recommends the safest one."

**0:40–2:00 — Run a trip** (Denver to Salt Lake City, 42,000 lb, 25 mi)
- Fill in the form and point out the 10/25/50-mile interval and the rest-stop option.
- The green guide sign is the recommendation, with one sentence per alternative saying why it lost, including the time trade-off.
- Route cards: distance, trip time, arrival, worst tier, No Travel/Severe/High miles, average risk, and the risk ribbon by mile.

**2:00–3:30 — The map**
- The three routes; the selected one is coloured by risk. Click another route or its shield to switch.
- Click a checkpoint: ETA, time since departure, wind and gusts, rain, snow, and why it's rated that way. Show an "escalated by load" example if the forecast has one, or switch the load to 45,000 lb to trigger one.
- Click a table row and the map flies to that checkpoint.

**3:30–5:00 — Heatmap and slider**
- Press play: the field moves smoothly. Frames are blended between hours, and the scrubber never calls the server.
- The truck marker moves along the selected route. The strip under the slider is that route on the same time axis; hatched blocks are rest stops.
- Switch Risk, Wind, Rain and Snow. Every colour stop is a threshold from the brief, and the Risk layer includes the load. Hover a cell for its values.

**5:00–6:30 — Logic (in the code)**
- `domain/risk.py`: the table as data. Mention the boundary interpretation (a value on a boundary takes the higher tier; strict ">" only where the brief says ">") and that load rules only ever raise risk.
- `domain/timeline.py` + `hos.py`: per-segment speeds, the 65 mph cap and HOS rest, so ETAs read the right forecast hour. Mention the time-aware simplification bug the tests caught.
- `domain/forecast.py`: wind is instantaneous and interpolated; rain and snow are preceding-hour totals, so we read the slot containing the ETA. Mention the snowfall unit trap.
- `domain/ranking.py`: lexicographic by No Travel, Severe, High, average, then time, with quantisation so sampling noise doesn't outrank hours of driving.

**6:30–7:30 — Engineering**
- `providers/routing.py`: three distinct routes using detour waypoints, with overlap and spike filters.
- One batched, cached weather fetch; Django serves the built SPA from one container; CI runs tests and the build.
- Run `pytest` to show the 104 passing tests.

**7:30–8:00 — Wrap-up**
"Next steps would be suggesting the departure time with the least exposure, which the hourly data already supports, and adding state 511 road-closure feeds."
