# Waycast walkthrough for Loom

Aim for seven minutes. Open [Waycast](https://waycast.onrender.com/) and the repository in separate tabs. Set the browser to 100% zoom and keep the system clock and time zone visible in the form. Warm up the free service before recording. Test the public app and the final video in a signed-out window before sharing the links.

## 0:00–0:45 · The decision

Start with a practical question. Would you drive an extra 46 minutes to avoid 50 miles of No Travel weather? Show the Denver to Salt Lake City form with 42,000 lb, 25-mile spacing and rest stops enabled. Explain that the public routing profile follows car roads and that a driver must separately check truck restrictions.

## 0:45–1:45 · Compare real routes

Pick a departure on the half-hour and click **Compare routes**. Point out the time zone and the three interval choices. Show the actual result. If the forecast is mild, explain that the shortest trip wins when risk is tied. If the provider returns fewer routes, show the notice and explain the overlap and loop filters.

## 1:45–3:00 · Demonstrate the storm

Click **Storm demo · simulated**. Say explicitly that these are saved OSRM roads with simulated weather. Select Route A, then **Worst point**. Read the arrival time, wind and load override. At 45–54 mph, more than 30,000 lb raises the risk to No Travel. Return with **Fit routes**. Compare the faster northern route with the recommended route. Use the exact numbers shown for your departure.

Change the load to 30,000 lb and click the storm demo again. At exactly 30,000 lb the extra wind rule no longer applies. Other weather factors can still make a checkpoint hazardous.

## 3:00–4:15 · Show the map and forecast

Press play. Switch between wind, rain, snow and load-adjusted risk. Pause, hover over a cell and drag to +48 h. The moving truck follows elapsed time, including breaks. The corridor uses the nearest hourly forecast. The road colours preserve the conditions at each checkpoint’s ETA. Show a checkpoint from the table, then return to the overview.

## 4:15–5:15 · Explain the recommendation

Show **Compare later departures**. Each row rechecks the same checkpoints at shifted ETAs. Open the ranking module. Routes containing No Travel are excluded. Among eligible routes, compare Severe miles, High miles, mile-weighted average risk, then elapsed time. If every option is blocked the app advises delaying departure and recommends none.

## 5:15–6:20 · Trace one checkpoint

Show the React request and Django analysis service. Explain the road speed profile, 65 mph cap and optional rest model. In the forecast module, show how wind is interpolated while rainfall and snowfall use the containing hour. A missing required reading prevents a recommendation. Explain how the browser batches public weather requests and Django checks them. An API key stays on the server when configured.

## 6:20–7:00 · Verification and limits

Show the backend tests for boundary values, unavailable observations and all routes blocked. Show the frontend tests that evaluate the actual map expressions. End with the live URL, limitations of public provider quotas and the distinction between a planning aid and truck navigation.
