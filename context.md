# World Record Route Optimizer — Claude Code Context

## Project Goal

Build a Python script that finds the most efficient **walking route** to visit 200 restaurants in Salt Lake City within a 24-hour window, optimizing for minimum total walking distance. This is for a world record attempt to visit the most fast food restaurants in 24 hours.

---

## Key Constraints

- **Mode of travel:** Walking only (no driving, no one-way street restrictions)
- **Locations:** ~200 restaurants in Salt Lake City, UT
- **Time window:** Exactly 24 hours from start to finish
- **Start time:** Flexible — test multiple start times to find the optimal one
- **Start location:** Flexible — determine the best starting point algorithmically
- **Goal:** Minimize total miles walked while visiting all 200 locations within their open/close hours

---

## Input Data

A CSV file with the following columns (confirm exact column names before building):
- Restaurant name
- Latitude
- Longitude
- Open time
- Close time

---

## Technical Approach

### Routing API
Use **OpenRouteService (ORS)** for pedestrian routing:
- API endpoint: `https://api.openrouteservice.org/optimization`
- Profile: `foot-walking`
- This respects pedestrian paths and ignores one-way street restrictions
- The user will provide their ORS API key (free tier from openrouteservice.org)

### Algorithm: TSPTW (Traveling Salesman Problem with Time Windows)
Each restaurant has a time window (open/close hours). The solver must visit each location within its window. Use **Google OR-Tools** for the TSPTW solver.

### Batching
ORS free tier supports up to 50 jobs per optimization request. With 200 locations, batch into ~4 geographically coherent clusters:
1. Use k-means or geographic clustering (not random splitting) to keep batches spatially coherent
2. Include a few "anchor" overlap locations at cluster boundaries to stitch routes together cleanly
3. After solving each batch, connect them at the seams

### Start Time Optimization
- Test multiple start times (e.g., every 30 minutes across a 24-hour cycle)
- For each candidate start time, run the full route optimization
- Select the start time that results in the lowest total walking distance while successfully visiting all 200 locations within their time windows

### Start Location Optimization
- Do not hardcode a start location
- Try starting from multiple candidate points (e.g., geographic centroid, cluster centroids, high-density areas)
- Select the combination of start time + start location that minimizes total distance

---

## Output

1. **Ordered list of restaurants** with:
   - Sequence number
   - Restaurant name
   - Estimated arrival time
   - Distance from previous stop (miles)
2. **Summary stats:**
   - Total walking distance (miles)
   - Total time used (hours)
   - Optimal start time and start location
3. Optionally export to CSV for easy reference during the attempt

---

## Libraries to Install

```bash
pip install openrouteservice ortools pandas numpy scikit-learn requests
```

---

## Notes & Gotchas

- ORS optimization uses **Vroom** under the hood — familiarize with its job/shipment format
- Time windows in ORS are specified in **seconds from midnight** (e.g., 9:00 AM = 32400)
- Walking speed assumption: ~3 mph (adjust as needed, or make it a configurable parameter)
- The CSV times may be in HH:MM format — convert to seconds from midnight for ORS
- Rate limit awareness: ORS free tier = 500 requests/day, so be efficient with test runs
- After solving, validate that no restaurant is visited outside its open/close window
- If a restaurant cannot be visited within any valid time window given the route, flag it rather than silently skipping it

---

## Project Structure Suggestion

```
/world_record_optimizer/
  restaurants.csv         # Input data
  optimizer.py            # Main script
  config.py               # API key, walking speed, other params
  output/
    optimal_route.csv     # Final ordered route
    summary.txt           # Stats and start time/location
```

---

## Starting Point for the Conversation

Tell Claude Code:
> "I have a CSV of 200 restaurants in Salt Lake City with coordinates and open/close hours. I need to build a walking route optimizer that finds the most efficient order to visit all of them within a 24-hour window. Read this context doc first, then ask me for the CSV column names and API key before writing any code."