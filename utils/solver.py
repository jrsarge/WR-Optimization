"""
TSPTW (Traveling Salesman Problem with Time Windows) solver using Google OR-Tools.
"""

import numpy as np
from ortools.constraint_solver import routing_enums_pb2
from ortools.constraint_solver import pywrapcp
from typing import List, Dict, Tuple, Optional
import sys
import os

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import config


def solve_tsptw(
    distance_matrix: np.ndarray,
    duration_matrix: np.ndarray,
    time_windows: List[Tuple[int, int]],
    depot: int = 0,
    service_time: int = None,
    time_limit: int = None
) -> Optional[Dict]:
    """
    Solve the Traveling Salesman Problem with Time Windows (open TSP - no return to start).

    Args:
        distance_matrix: Matrix of distances between locations (in meters)
        duration_matrix: Matrix of travel times between locations (in seconds)
        time_windows: List of (open, close) tuples in seconds for each location
        depot: Index of the starting location
        service_time: Time spent at each location (seconds)
        time_limit: Solver time limit in seconds

    Returns:
        Dictionary with 'route', 'arrival_times', 'distances', 'total_distance',
        'total_time', or None if no solution found
    """
    if service_time is None:
        service_time = config.SERVICE_TIME_SECONDS
    if time_limit is None:
        time_limit = config.SOLVER_TIME_LIMIT_SECONDS

    n_locations = len(distance_matrix)

    # Ensure depot is a native Python int
    depot = int(depot)

    # For open TSP (don't return to depot), we add a dummy end node
    # that has zero distance from all other nodes
    n_with_dummy = n_locations + 1
    dummy_node = n_locations

    # Extend matrices with dummy node
    dist_extended = np.zeros((n_with_dummy, n_with_dummy))
    dist_extended[:n_locations, :n_locations] = distance_matrix
    # Dummy node has zero distance to/from everywhere

    dur_extended = np.zeros((n_with_dummy, n_with_dummy))
    dur_extended[:n_locations, :n_locations] = duration_matrix
    # Dummy node has zero duration to/from everywhere

    # Create routing model with dummy end node
    manager = pywrapcp.RoutingIndexManager(n_with_dummy, 1, [depot], [dummy_node])
    routing = pywrapcp.RoutingModel(manager)

    # Distance callback
    def distance_callback(from_index, to_index):
        from_node = manager.IndexToNode(from_index)
        to_node = manager.IndexToNode(to_index)
        return int(dist_extended[from_node][to_node])

    transit_callback_index = routing.RegisterTransitCallback(distance_callback)
    routing.SetArcCostEvaluatorOfAllVehicles(transit_callback_index)

    # Time dimension
    def time_callback(from_index, to_index):
        from_node = manager.IndexToNode(from_index)
        to_node = manager.IndexToNode(to_index)
        travel_time = int(dur_extended[from_node][to_node])
        # Don't add service time when going to dummy node
        if to_node == dummy_node:
            return travel_time
        return travel_time + service_time

    time_callback_index = routing.RegisterTransitCallback(time_callback)

    # Max time: 24 hours in seconds
    max_time = config.MAX_ROUTE_DURATION_HOURS * 3600

    routing.AddDimension(
        time_callback_index,
        max_time,  # allow waiting
        max_time,  # max time per vehicle
        True,  # force start cumul to zero (start at time 0)
        'Time'
    )

    time_dimension = routing.GetDimensionOrDie('Time')

    # Add time windows for real locations
    for location_idx, (open_time, close_time) in enumerate(time_windows):
        index = manager.NodeToIndex(location_idx)
        # Ensure values are native Python ints
        time_dimension.CumulVar(index).SetRange(int(open_time), int(close_time))

    # Set time windows for depot (start) and dummy (end)
    start_index = routing.Start(0)
    time_dimension.CumulVar(start_index).SetRange(0, max_time)

    end_index = routing.End(0)
    time_dimension.CumulVar(end_index).SetRange(0, max_time)

    # Minimize completion time
    routing.AddVariableMinimizedByFinalizer(time_dimension.CumulVar(end_index))

    # Search parameters
    search_parameters = pywrapcp.DefaultRoutingSearchParameters()
    search_parameters.first_solution_strategy = (
        routing_enums_pb2.FirstSolutionStrategy.PARALLEL_CHEAPEST_INSERTION
    )
    search_parameters.local_search_metaheuristic = (
        routing_enums_pb2.LocalSearchMetaheuristic.AUTOMATIC
    )
    search_parameters.time_limit.seconds = time_limit
    # Allow more time for initial solution
    search_parameters.solution_limit = 10000

    # Solve
    solution = routing.SolveWithParameters(search_parameters)

    if solution:
        return _extract_solution(manager, routing, solution, distance_matrix, duration_matrix, service_time, n_locations)
    else:
        return None


def _extract_solution(
    manager: pywrapcp.RoutingIndexManager,
    routing: pywrapcp.RoutingModel,
    solution: pywrapcp.Assignment,
    distance_matrix: np.ndarray,
    duration_matrix: np.ndarray,
    service_time: int,
    n_real_locations: int
) -> Dict:
    """
    Extract route details from OR-Tools solution.

    Args:
        n_real_locations: Number of real locations (excluding dummy end node)
    """
    time_dimension = routing.GetDimensionOrDie('Time')

    route = []
    arrival_times = []
    distances = []

    index = routing.Start(0)
    total_distance = 0
    prev_node = None

    while not routing.IsEnd(index):
        node = manager.IndexToNode(index)

        # Skip dummy node
        if node >= n_real_locations:
            index = solution.Value(routing.NextVar(index))
            continue

        time_var = time_dimension.CumulVar(index)

        route.append(node)
        arrival_times.append(solution.Min(time_var))

        # Calculate distance from previous real node
        if prev_node is not None and prev_node < n_real_locations:
            dist = distance_matrix[prev_node][node]
            distances.append(dist)
            total_distance += dist

        prev_node = node
        index = solution.Value(routing.NextVar(index))

    # Add final distance as 0 (or from last node if needed)
    if route:
        distances.append(0)

    # Total time
    if arrival_times:
        total_time = arrival_times[-1] - arrival_times[0]
    else:
        total_time = 0

    return {
        'route': route,
        'arrival_times': arrival_times,
        'distances': distances,
        'total_distance': total_distance,
        'total_time': total_time
    }


def solve_full_route(
    distance_matrix: np.ndarray,
    duration_matrix: np.ndarray,
    time_windows: List[Tuple[int, int]],
    start_location: int = 0,
    time_limit: int = None
) -> Optional[Dict]:
    """
    Solve the full route optimization for all restaurants.

    For large problems (>100 locations), uses a clustering approach
    to make the problem tractable.

    Args:
        distance_matrix: Full distance matrix
        duration_matrix: Full duration matrix
        time_windows: Time windows for all locations
        start_location: Starting restaurant index
        time_limit: Time limit in seconds (default from config)

    Returns:
        Solution dict or None if infeasible
    """
    if time_limit is None:
        time_limit = config.SOLVER_TIME_LIMIT_SECONDS

    n_locations = len(distance_matrix)

    # For small problems, solve directly
    if n_locations <= 60:
        print(f"Solving TSPTW for {n_locations} locations (limit: {time_limit}s)...")
        solution = solve_tsptw(
            distance_matrix,
            duration_matrix,
            time_windows,
            depot=start_location,
            time_limit=time_limit
        )

        if solution:
            print(f"  Found solution: {solution['total_distance']/1609.34:.2f} miles, "
                  f"{solution['total_time']/3600:.1f} hours")
        else:
            print("  No feasible solution found")

        return solution

    # For larger problems, use sequential insertion with time-based ordering
    print(f"Large problem ({n_locations} locations). Using greedy construction...")

    return _solve_greedy_with_time_windows(
        distance_matrix,
        duration_matrix,
        time_windows,
        start_location,
        time_limit
    )


def _solve_greedy_with_time_windows(
    distance_matrix: np.ndarray,
    duration_matrix: np.ndarray,
    time_windows: List[Tuple[int, int]],
    start_location: int,
    time_limit: int
) -> Optional[Dict]:
    """
    Look-ahead greedy algorithm for TSPTW.

    Strategy:
    At each step, for each candidate destination, count how many
    locations would remain reachable after visiting it.
    Choose the candidate that maximizes remaining reachability,
    breaking ties by distance.

    This prevents accidentally stranding restaurants.
    """
    n = len(distance_matrix)
    service_time = config.SERVICE_TIME_SECONDS

    def count_reachable(loc, time, visited_set):
        """Count how many unvisited locations can still be reached."""
        count = 0
        for i in range(n):
            if i in visited_set:
                continue
            _, close_time = time_windows[i]
            travel = duration_matrix[loc][i]
            arrival = time + travel + service_time
            if arrival <= close_time:
                count += 1
        return count

    # Build route
    route = [start_location]
    visited = {start_location}
    current_time = 0
    arrival_times = [current_time]
    distances = []
    total_distance = 0

    while len(visited) < n:
        current_loc = route[-1]
        candidates = []

        for i in range(n):
            if i in visited:
                continue

            open_time, close_time = time_windows[i]
            travel_time = duration_matrix[current_loc][i]
            arrival = current_time + travel_time + service_time

            # Can't make it - skip
            if arrival > close_time:
                continue

            actual_arrival = max(arrival, open_time)

            # Count remaining reachable after visiting i
            test_visited = visited | {i}
            remaining = count_reachable(i, actual_arrival, test_visited)

            dist = distance_matrix[current_loc][i]
            candidates.append((i, remaining, dist, actual_arrival))

        if not candidates:
            remaining_count = n - len(visited)
            print(f"  Look-ahead: Stuck at {len(route)} stops, {remaining_count} remaining")
            print(f"    Current time: {current_time/3600:.1f}h")
            break

        # Sort by: (1) maximize remaining reachable, (2) minimize distance
        candidates.sort(key=lambda x: (-x[1], x[2]))
        best_next, _, dist, actual_arrival = candidates[0]

        route.append(best_next)
        visited.add(best_next)
        current_time = actual_arrival
        arrival_times.append(actual_arrival)
        distances.append(dist)
        total_distance += dist

    distances.append(0)

    # Report results
    if len(route) < n:
        missing = n - len(route)
        print(f"  Look-ahead: {len(route)} of {n} stops ({missing} unreachable)")

    print(f"  Solution: {total_distance/1609.34:.2f} miles, "
          f"{(arrival_times[-1] - arrival_times[0])/3600:.1f} hours")

    return {
        'route': route,
        'arrival_times': arrival_times,
        'distances': distances,
        'total_distance': total_distance,
        'total_time': arrival_times[-1] - arrival_times[0],
        'complete': len(route) == n,
        'visited_count': len(route),
        'total_locations': n
    }


def stitch_routes(
    cluster_solutions: List[Dict],
    cluster_order: List[int],
    cluster_members: Dict[int, List[int]],
    distance_matrix: np.ndarray,
    duration_matrix: np.ndarray
) -> Dict:
    """
    Stitch together solutions from multiple clusters into a single route.

    Args:
        cluster_solutions: List of solution dicts from each cluster
        cluster_order: Order in which to visit clusters
        cluster_members: Mapping of cluster_id to restaurant indices
        distance_matrix: Full distance matrix
        duration_matrix: Full duration matrix

    Returns:
        Combined solution dict
    """
    full_route = []
    full_arrival_times = []
    full_distances = []
    total_distance = 0
    current_time = 0

    prev_location = None

    for cluster_id in cluster_order:
        solution = cluster_solutions[cluster_id]
        if solution is None:
            continue

        cluster_route = solution['route']

        for i, location in enumerate(cluster_route):
            # Add transition distance from previous cluster
            if prev_location is not None and i == 0:
                trans_dist = distance_matrix[prev_location][location]
                trans_time = duration_matrix[prev_location][location]
                total_distance += trans_dist
                full_distances.append(trans_dist)
                current_time += trans_time + config.SERVICE_TIME_SECONDS

            full_route.append(location)
            full_arrival_times.append(current_time)

            if i < len(cluster_route) - 1:
                next_loc = cluster_route[i + 1]
                dist = distance_matrix[location][next_loc]
                time_to_next = duration_matrix[location][next_loc]
                total_distance += dist
                full_distances.append(dist)
                current_time += time_to_next + config.SERVICE_TIME_SECONDS

            prev_location = location

    # Fill in last distance as 0
    if full_route:
        full_distances.append(0)

    return {
        'route': full_route,
        'arrival_times': full_arrival_times,
        'distances': full_distances,
        'total_distance': total_distance,
        'total_time': current_time
    }


def find_optimal_cluster_order(
    cluster_members: Dict[int, List[int]],
    distance_matrix: np.ndarray,
    start_cluster: int
) -> List[int]:
    """
    Find the optimal order to visit clusters using nearest neighbor heuristic.

    Args:
        cluster_members: Mapping of cluster_id to restaurant indices
        distance_matrix: Full distance matrix
        start_cluster: The cluster to start from

    Returns:
        List of cluster IDs in visiting order
    """
    n_clusters = len(cluster_members)

    # Calculate cluster centroids (average position)
    cluster_centroids = {}
    for cid, members in cluster_members.items():
        # Use first member as representative for now
        cluster_centroids[cid] = members[0]

    # Calculate inter-cluster distances
    cluster_distances = np.zeros((n_clusters, n_clusters))
    for i in range(n_clusters):
        for j in range(n_clusters):
            if i != j:
                # Use min distance between any pair of restaurants
                min_dist = float('inf')
                for mi in cluster_members[i]:
                    for mj in cluster_members[j]:
                        if distance_matrix[mi][mj] < min_dist:
                            min_dist = distance_matrix[mi][mj]
                cluster_distances[i][j] = min_dist

    # Nearest neighbor ordering
    visited = [start_cluster]
    current = start_cluster

    while len(visited) < n_clusters:
        best_next = None
        best_dist = float('inf')

        for cid in range(n_clusters):
            if cid not in visited:
                if cluster_distances[current][cid] < best_dist:
                    best_dist = cluster_distances[current][cid]
                    best_next = cid

        visited.append(best_next)
        current = best_next

    return visited


def validate_solution(
    solution: Dict,
    time_windows: List[Tuple[int, int]],
    df=None
) -> Tuple[bool, List[str]]:
    """
    Validate that a solution respects all time windows.

    Args:
        solution: Solution dictionary
        time_windows: List of time windows
        df: Optional DataFrame for restaurant names

    Returns:
        Tuple of (is_valid, list_of_violations)
    """
    violations = []

    for i, (location, arrival_time) in enumerate(
        zip(solution['route'], solution['arrival_times'])
    ):
        open_time, close_time = time_windows[location]

        if arrival_time < open_time:
            name = df.iloc[location]['name'] if df is not None else f"Location {location}"
            violations.append(
                f"{name}: Arrives at {arrival_time}s but opens at {open_time}s "
                f"({(open_time - arrival_time)/60:.0f} min early)"
            )

        if arrival_time > close_time:
            name = df.iloc[location]['name'] if df is not None else f"Location {location}"
            violations.append(
                f"{name}: Arrives at {arrival_time}s but closes at {close_time}s "
                f"({(arrival_time - close_time)/60:.0f} min late)"
            )

    return len(violations) == 0, violations
