#!/usr/bin/env python3
"""
World Record Route Optimizer

Main orchestration script for finding the optimal walking route
to visit 200+ restaurants in Salt Lake City within 24 hours.
"""

import os
import sys
import argparse
from datetime import datetime

import numpy as np
import pandas as pd

import config
from utils.data_loader import load_restaurants, validate_data
from utils.time_utils import (
    time_to_seconds, seconds_to_time_str, seconds_to_time_12hr,
    get_time_windows, adjust_time_windows_for_start,
    format_duration, get_candidate_start_times
)
from utils.matrix_builder import (
    build_distance_matrix, load_cached_matrices,
    build_straight_line_matrix
)
from utils.clustering import (
    cluster_restaurants, get_cluster_anchors,
    get_candidate_start_locations, find_nearest_restaurant
)
from utils.solver import (
    solve_full_route, validate_solution
)


def main():
    """Main entry point for the optimizer."""
    parser = argparse.ArgumentParser(
        description='Optimize walking route for restaurant world record attempt'
    )
    parser.add_argument(
        '--input', '-i',
        default=config.INPUT_FILE,
        help='Path to restaurant Excel file'
    )
    parser.add_argument(
        '--api-key', '-k',
        help='OpenRouteService API key (or set ORS_API_KEY env var)'
    )
    parser.add_argument(
        '--use-cache',
        action='store_true',
        default=True,
        help='Use cached distance matrix if available'
    )
    parser.add_argument(
        '--no-cache',
        action='store_true',
        help='Force rebuild of distance matrix'
    )
    parser.add_argument(
        '--start-time',
        type=str,
        help='Fixed start time (HH:MM format, 24-hour). If not set, tests multiple times.'
    )
    parser.add_argument(
        '--start-location',
        type=int,
        help='Fixed starting restaurant index. If not set, tests multiple locations.'
    )
    parser.add_argument(
        '--quick',
        action='store_true',
        help='Quick mode: test fewer start times and use shorter solver time'
    )
    parser.add_argument(
        '--fallback',
        action='store_true',
        help='Use straight-line distances instead of ORS (for testing without API key)'
    )

    args = parser.parse_args()

    # Override API key if provided
    if args.api_key:
        config.ORS_API_KEY = args.api_key

    print("=" * 60)
    print("World Record Route Optimizer")
    print("=" * 60)
    print()

    # Phase 1: Load and validate data
    print("Phase 1: Loading restaurant data...")
    df = load_restaurants(args.input)
    print(f"  Loaded {len(df)} restaurants")

    is_valid, issues = validate_data(df)
    if not is_valid:
        print("  WARNING: Data validation issues:")
        for issue in issues:
            print(f"    - {issue}")
    else:
        print("  Data validation passed")

    # Phase 2: Get distance matrix
    print("\nPhase 2: Building distance matrix...")
    use_cache = args.use_cache and not args.no_cache

    if args.fallback:
        print("  Using straight-line distances (fallback mode)")
        distance_matrix = build_straight_line_matrix(df)
        # Estimate duration: distance / walking speed
        walking_speed_ms = config.WALKING_SPEED_MS
        duration_matrix = distance_matrix / walking_speed_ms
    else:
        try:
            distance_matrix, duration_matrix = build_distance_matrix(
                df, use_cache=use_cache
            )
        except ValueError as e:
            print(f"\n  ERROR: {e}")
            print("\n  To run in fallback mode (straight-line distances), use --fallback flag")
            print("  Example: python optimizer.py --fallback")
            sys.exit(1)

    print(f"  Matrix size: {distance_matrix.shape[0]}x{distance_matrix.shape[1]}")

    # Phase 3: Cluster restaurants
    print("\nPhase 3: Clustering restaurants...")
    df, cluster_members = cluster_restaurants(df)

    # Phase 4: Calculate time windows
    print("\nPhase 4: Calculating time windows...")
    base_time_windows = get_time_windows(df)

    # Count overnight restaurants
    overnight_count = sum(
        1 for open_sec, close_sec in base_time_windows
        if close_sec > 86400
    )
    print(f"  Found {overnight_count} restaurants with overnight hours")

    # Phase 5: Multi-start optimization
    print("\nPhase 5: Running optimization...")

    # Determine start times to test
    if args.start_time:
        # Parse fixed start time
        parts = args.start_time.split(':')
        start_seconds = int(parts[0]) * 3600 + int(parts[1]) * 60
        candidate_start_times = [start_seconds]
    elif args.quick:
        # Quick mode: test fewer times
        candidate_start_times = get_candidate_start_times(interval_minutes=120)
    else:
        candidate_start_times = get_candidate_start_times(
            interval_minutes=config.START_TIME_INTERVAL_MINUTES
        )

    # Determine start locations to test
    if args.start_location is not None:
        candidate_locations = [{
            'restaurant_id': args.start_location,
            'name': df.iloc[args.start_location]['name'],
            'reason': 'User specified'
        }]
    else:
        candidate_locations = get_candidate_start_locations(df)

    print(f"  Testing {len(candidate_start_times)} start times x {len(candidate_locations)} locations")

    # Run optimization for each combination
    # Prioritize: (1) most restaurants visited, (2) least distance
    best_solution = None
    best_visited = 0
    best_distance = float('inf')
    best_start_time = None
    best_start_location = None

    total_combinations = len(candidate_start_times) * len(candidate_locations)
    current = 0

    for start_time in candidate_start_times:
        # Adjust time windows for this start time
        adjusted_windows = adjust_time_windows_for_start(base_time_windows, start_time)

        for start_loc in candidate_locations:
            current += 1
            start_id = start_loc['restaurant_id']

            # Check if this start location is valid (open at time 0)
            if adjusted_windows[start_id][0] > 0:
                continue  # Skip - not open at start

            print(f"\n  [{current}/{total_combinations}] "
                  f"Start: {seconds_to_time_12hr(start_time)} at {start_loc['name'][:30]}...")

            # Set solver time limit
            time_limit = 15 if args.quick else config.SOLVER_TIME_LIMIT_SECONDS

            solution = solve_full_route(
                distance_matrix,
                duration_matrix,
                adjusted_windows,
                start_location=start_id,
                time_limit=time_limit
            )

            if solution:
                visited = solution.get('visited_count', len(solution['route']))
                dist = solution['total_distance']

                # Better if: more visits, or same visits with less distance
                is_better = (visited > best_visited or
                            (visited == best_visited and dist < best_distance))

                if is_better:
                    best_solution = solution
                    best_visited = visited
                    best_distance = dist
                    best_start_time = start_time
                    best_start_location = start_loc

                    print(f"    NEW BEST: {visited} restaurants, {dist/1609.34:.2f} miles")

    # Phase 6: Generate output
    print("\n" + "=" * 60)
    print("Phase 6: Generating output...")

    if best_solution is None:
        print("\nERROR: No solution found!")
        print("This might mean:")
        print("  - Some restaurants have time windows that can't be satisfied")
        print("  - The 24-hour constraint is too tight for all restaurants")
        print("\nTry:")
        print("  - Using a longer solver time limit")
        print("  - Checking restaurant hours for conflicts")
        sys.exit(1)

    # Check for partial solution
    total_restaurants = len(df)
    visited_count = len(best_solution['route'])
    is_complete = visited_count == total_restaurants

    if not is_complete:
        missing_count = total_restaurants - visited_count
        print(f"\nNOTE: Partial solution - {visited_count}/{total_restaurants} restaurants")
        print(f"      {missing_count} restaurants could not be reached due to time window conflicts")

    # Validate solution
    adjusted_windows = adjust_time_windows_for_start(base_time_windows, best_start_time)
    is_valid, violations = validate_solution(best_solution, adjusted_windows, df)

    # Identify missing restaurants
    visited_set = set(best_solution['route'])
    missing_restaurants = [i for i in range(len(df)) if i not in visited_set]

    if not is_valid:
        print(f"\nWARNING: Solution has {len(violations)} time window violations:")
        for v in violations[:10]:
            print(f"  - {v}")
        if len(violations) > 10:
            print(f"  ... and {len(violations) - 10} more")

    # Generate output files
    os.makedirs(config.OUTPUT_DIR, exist_ok=True)
    output_route(best_solution, df, best_start_time)
    output_summary(best_solution, df, best_start_time, best_start_location, violations, missing_restaurants, adjusted_windows)

    print("\nOptimization complete!")
    print(f"  Route saved to: {config.OUTPUT_DIR}/optimal_route.csv")
    print(f"  Summary saved to: {config.OUTPUT_DIR}/summary.txt")


def output_route(solution: dict, df: pd.DataFrame, start_time: int):
    """
    Export the optimized route to CSV.
    """
    rows = []
    cumulative_distance = 0

    for i, (location_id, arrival_time, distance) in enumerate(zip(
        solution['route'],
        solution['arrival_times'],
        solution['distances']
    )):
        row = df.iloc[location_id]

        # Convert arrival time to absolute time
        absolute_arrival = (start_time + arrival_time) % 86400
        arrival_str = seconds_to_time_12hr(absolute_arrival)

        # Distance in miles
        distance_miles = distance / 1609.34
        cumulative_distance += distance_miles

        rows.append({
            'Sequence': i + 1,
            'Restaurant': row['name'],
            'Address': row.get('address', ''),
            'Arrival Time': arrival_str,
            'Distance (mi)': round(distance_miles, 3),
            'Cumulative Distance (mi)': round(cumulative_distance, 3),
            'Opens': row['open_time'].strftime('%I:%M %p') if hasattr(row['open_time'], 'strftime') else str(row['open_time']),
            'Closes': row['close_time'].strftime('%I:%M %p') if hasattr(row['close_time'], 'strftime') else str(row['close_time'])
        })

    output_df = pd.DataFrame(rows)
    output_path = os.path.join(config.OUTPUT_DIR, 'optimal_route.csv')
    output_df.to_csv(output_path, index=False)

    print(f"  Exported route with {len(rows)} stops")


def output_summary(
    solution: dict,
    df: pd.DataFrame,
    start_time: int,
    start_location: dict,
    violations: list,
    missing_restaurants: list = None,
    adjusted_windows: list = None
):
    """
    Export the summary report.
    """
    total_miles = solution['total_distance'] / 1609.34
    total_hours = solution['total_time'] / 3600
    total_restaurants = len(df)
    visited_count = len(solution['route'])

    lines = [
        "=" * 60,
        "WORLD RECORD ROUTE OPTIMIZER - SUMMARY REPORT",
        "=" * 60,
        f"Generated: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}",
        "",
        "ROUTE STATISTICS",
        "-" * 40,
        f"Restaurants visited:    {visited_count} / {total_restaurants}",
        f"Total walking distance: {total_miles:.2f} miles ({total_miles * 1.60934:.2f} km)",
        f"Total time:            {format_duration(int(solution['total_time']))}",
        f"Average per stop:      {total_miles / visited_count:.3f} miles",
        "",
        "OPTIMAL START",
        "-" * 40,
        f"Start time:     {seconds_to_time_12hr(start_time)}",
        f"Start location: {start_location['name']}",
        f"Reason:         {start_location.get('reason', 'N/A')}",
        "",
        "END POINT",
        "-" * 40,
    ]

    # Get end location info
    end_id = solution['route'][-1]
    end_row = df.iloc[end_id]
    end_time = (start_time + solution['total_time']) % 86400
    lines.extend([
        f"End location:   {end_row['name']}",
        f"Finish time:    {seconds_to_time_12hr(int(end_time))}",
        "",
    ])

    # Missing restaurants section
    if missing_restaurants and len(missing_restaurants) > 0:
        lines.extend([
            "UNREACHABLE RESTAURANTS",
            "-" * 40,
            f"The following {len(missing_restaurants)} restaurants could not be visited",
            "due to time window conflicts:",
            "",
        ])
        for idx in missing_restaurants:
            row = df.iloc[idx]
            name = row['name']
            if adjusted_windows:
                open_sec, close_sec = adjusted_windows[idx]
                window_str = f" (window: {open_sec/3600:.1f}h - {close_sec/3600:.1f}h from start)"
            else:
                window_str = ""
            lines.append(f"  - {name}{window_str}")
        lines.append("")

    if violations:
        lines.extend([
            "TIME WINDOW ISSUES",
            "-" * 40,
            f"Found {len(violations)} potential timing issues:",
        ])
        for v in violations[:20]:
            lines.append(f"  - {v}")
        if len(violations) > 20:
            lines.append(f"  ... and {len(violations) - 20} more")
        lines.append("")

    lines.extend([
        "CONFIGURATION",
        "-" * 40,
        f"Walking speed:  {config.WALKING_SPEED_MPH} mph",
        f"Service time:   {config.SERVICE_TIME_SECONDS} seconds per stop",
        "",
        "=" * 60,
    ])

    output_path = os.path.join(config.OUTPUT_DIR, 'summary.txt')
    with open(output_path, 'w') as f:
        f.write('\n'.join(lines))

    # Also print to console
    print("\n" + "\n".join(lines))


if __name__ == '__main__':
    main()
