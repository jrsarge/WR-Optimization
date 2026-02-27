# World Record Route Optimizer - Implementation Notes

## Project Overview
Python script to find the optimal walking route to visit 214 Salt Lake City restaurants within 24 hours, minimizing total walking distance while respecting each restaurant's open/close hours.

## Current Status: WORKING
- **213 of 214 restaurants** can be visited in a single route
- **30.07 miles** total distance (using straight-line fallback)
- **11h 47m** total time
- Optimal start: **12:00 PM** from Big Dipper Sandwiches

---

## Key Technical Learnings

### 1. Time Window Handling
The restaurant data uses `datetime.time` objects (not AM/PM strings as originally expected).

**Critical insight**: Some restaurants have overnight hours (e.g., open 11 AM, close 2 AM). These require extending the close time beyond 86400 seconds:
```python
if close_seconds <= open_seconds:
    close_seconds += 86400  # Next day
```

**Time window adjustment**: When adjusting for a route start time, we must find the intersection of the restaurant's operating hours with our 24-hour route window. Early-morning restaurants (before start time) should NOT be pushed to "next day" if they're still open at route start.

### 2. Solver Strategy
**OR-Tools TSPTW** works for small problems (<60 locations) but struggles with 214 locations due to:
- Time complexity of finding initial feasible solution
- Strict time window constraints

**Solution**: Implemented a **look-ahead greedy algorithm**:
```python
# At each step, for each candidate:
# 1. Calculate arrival time
# 2. Count how many locations remain reachable AFTER visiting this candidate
# 3. Choose the candidate that maximizes remaining reachability
# 4. Break ties by distance
```

This prevents "stranding" restaurants by always considering future feasibility.

### 3. Start Time Matters Significantly
Testing revealed huge variation based on start time:

| Start Time | Restaurants Visited |
|------------|---------------------|
| 12:00 AM   | 197                 |
| 8:00 AM    | 202                 |
| 10:00 AM   | 207                 |
| **12:00 PM** | **213**           |
| 2:00 PM    | 206                 |
| 6:00 PM    | 176                 |

**Best start time: 12:00 PM (noon)** - This balances early-closing restaurants (can visit in afternoon) with late-opening ones (still reachable in evening).

### 4. Starting Location Also Matters
Must start from a restaurant that's open at time 0 (relative to route start). The optimizer tests multiple candidate starting locations:
- Overall geographic centroid
- Per-cluster centroids
- High-density areas

### 5. Problem Feasibility
- **Without time windows**: All 214 restaurants can be visited in ~10.5 hours
- **With time windows**: Only 213 can be visited due to conflicting constraints
- **Unreachable restaurant**: MOZZ Artisan Pizza (closes at 9 PM, but route can't reach it in time given other constraints)

---

## Data Characteristics

### Restaurant Data (RestauarantList copy.xlsx)
- **214 restaurants** total
- Columns: `Name`, `Address`, `Latitude`, `Longitude`, `Open Time`, `Close Time`
- **4 duplicate coordinates** (different restaurants, same location)
- **17 overnight restaurants** (close after midnight)
- Latitude range: 40.728 - 40.781
- Longitude range: -111.907 - -111.850

### Time Window Distribution (from 8 AM start)
- Close by hour 5-6 (1-2 PM): 9 restaurants
- Close by hour 12-13 (8-9 PM): 72 restaurants
- Open 24 hours: 47 restaurants
- Narrow windows (<3h): 5 restaurants

---

## Project Structure

```
/WR-Optimization/
├── config.py                 # API key, walking speed, parameters
├── optimizer.py              # Main orchestration script
├── utils/
│   ├── __init__.py
│   ├── data_loader.py        # Excel loading, validation
│   ├── time_utils.py         # Time conversions, window adjustments
│   ├── matrix_builder.py     # ORS API + straight-line fallback
│   ├── clustering.py         # K-means geographic clustering
│   └── solver.py             # Look-ahead TSPTW solver
├── output/
│   ├── optimal_route.csv     # Route with arrival times
│   ├── summary.txt           # Statistics
│   ├── distance_matrix.pkl   # Cached (when using ORS)
│   └── duration_matrix.pkl   # Cached (when using ORS)
├── RestauarantList copy.xlsx # Input data
├── context.md                # Original project context
└── IMPLEMENTATION_NOTES.md   # This file
```

---

## Usage

```bash
# Full run with ORS API (real walking distances):
export ORS_API_KEY=your_key_here
python optimizer.py

# Fallback mode (straight-line distances):
python optimizer.py --fallback

# Quick mode (tests 12 start times instead of 48):
python optimizer.py --fallback --quick

# Fixed start time:
python optimizer.py --fallback --start-time 12:00

# Fixed start location (by index):
python optimizer.py --fallback --start-location 5
```

---

## Known Issues & Future Improvements

### Current Limitations
1. **1 unreachable restaurant**: MOZZ Artisan Pizza has a time window conflict that makes it impossible to visit along with all others
2. **Fallback distances**: Straight-line distances underestimate actual walking paths
3. **No local search**: After greedy construction, no optimization/improvement phase

### Potential Improvements
1. **2-opt or 3-opt local search** after greedy construction to reduce distance
2. **Constraint relaxation** to identify which restaurant(s) to skip for optimal coverage
3. **Real ORS distances** will likely change optimal route (urban grid vs straight lines)
4. **Parallel processing** for testing multiple start time/location combinations

---

## Algorithm Details

### Look-Ahead Greedy (solver.py: `_solve_greedy_with_time_windows`)
```
1. Start at depot at time 0
2. While unvisited locations remain:
   a. For each unvisited location i:
      - Calculate arrival time if we go to i
      - If arrival > close_time[i]: skip (can't make it)
      - Count how many OTHER locations remain reachable after visiting i
   b. Select location with MAXIMUM remaining reachability
   c. Break ties by minimum distance
   d. Add to route, update current time
3. Return route (may be partial if some locations unreachable)
```

### Time Window Adjustment (time_utils.py: `adjust_time_windows_for_start`)
```
For each restaurant:
1. Find intersection of [open, close] with [start, start+86400]
2. Handle tomorrow's window if restaurant reopens within route period
3. Merge overlapping windows
4. Convert to relative time (0 = route start)
```

---

## Dependencies
```bash
pip install openrouteservice ortools pandas numpy scikit-learn requests openpyxl
```

---

## Test Results (Fallback Mode, Quick)

```
Best configuration found:
- Start time: 12:00 PM
- Start location: Big Dipper Sandwiches
- Restaurants visited: 213 / 214
- Total distance: 30.07 miles
- Total time: 11h 47m
- End location: Slackwater Pizzeria
- End time: 11:47 PM
```

---

*Last updated: 2026-02-26*
