"""
Distance and duration matrix builder using OpenRouteService API.
"""

import os
import sys
import pickle
import numpy as np
import requests
import time as time_module
from typing import Tuple, List, Optional
import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import config


def build_distance_matrix(
    df: pd.DataFrame,
    api_key: str = None,
    use_cache: bool = True
) -> Tuple[np.ndarray, np.ndarray]:
    """
    Build complete distance and duration matrices for all restaurants.

    Uses ORS matrix API with batching to handle more than 50 locations.

    Args:
        df: DataFrame with latitude and longitude columns
        api_key: ORS API key (uses config if not provided)
        use_cache: Whether to try loading from cache first

    Returns:
        Tuple of (distance_matrix, duration_matrix) in meters and seconds
    """
    if api_key is None:
        api_key = config.ORS_API_KEY

    if api_key == "YOUR_API_KEY_HERE":
        raise ValueError(
            "Please set your ORS API key in config.py or as ORS_API_KEY environment variable. "
            "Get a free key at: https://openrouteservice.org/dev/#/signup"
        )

    # Try loading from cache
    if use_cache:
        cached = load_cached_matrices()
        if cached is not None:
            print("Loaded matrices from cache")
            return cached

    n_locations = len(df)
    print(f"Building distance matrix for {n_locations} locations...")

    # Extract coordinates as [longitude, latitude] (ORS format)
    coordinates = df[['longitude', 'latitude']].values.tolist()

    # Initialize matrices
    distance_matrix = np.zeros((n_locations, n_locations))
    duration_matrix = np.zeros((n_locations, n_locations))

    # ORS matrix API can handle up to 3500 elements per request
    # For safety, we'll batch in chunks that keep total elements under 2500
    # With sources and destinations, we need to be careful about batch size
    batch_size = config.MAX_LOCATIONS_PER_ORS_REQUEST

    # Build matrix in batches
    total_requests = 0
    for i in range(0, n_locations, batch_size):
        for j in range(0, n_locations, batch_size):
            i_end = min(i + batch_size, n_locations)
            j_end = min(j + batch_size, n_locations)

            # Get sub-coordinates for this batch
            sources = list(range(i, i_end))
            destinations = list(range(j, j_end))

            print(f"  Fetching matrix block [{i}:{i_end}] x [{j}:{j_end}]...")

            # Make API request
            dist_block, dur_block = _fetch_matrix_block(
                coordinates, sources, destinations, api_key
            )

            # Fill in the main matrices
            for si, src in enumerate(sources):
                for di, dst in enumerate(destinations):
                    distance_matrix[src, dst] = dist_block[si][di]
                    duration_matrix[src, dst] = dur_block[si][di]

            total_requests += 1

            # Rate limiting - be nice to the API
            if total_requests % 5 == 0:
                time_module.sleep(1)

    print(f"Matrix built with {total_requests} API requests")

    # Cache the results
    save_matrices(distance_matrix, duration_matrix)

    return distance_matrix, duration_matrix


def _fetch_matrix_block(
    all_coordinates: List[List[float]],
    sources: List[int],
    destinations: List[int],
    api_key: str
) -> Tuple[List[List[float]], List[List[float]]]:
    """
    Fetch a block of the distance/duration matrix from ORS.

    Args:
        all_coordinates: Full list of [lon, lat] coordinates
        sources: Indices of source locations
        destinations: Indices of destination locations
        api_key: ORS API key

    Returns:
        Tuple of (distances, durations) for the requested block
    """
    url = "https://api.openrouteservice.org/v2/matrix/foot-walking"

    headers = {
        "Authorization": api_key,
        "Content-Type": "application/json"
    }

    # Build request body
    body = {
        "locations": all_coordinates,
        "sources": sources,
        "destinations": destinations,
        "metrics": ["distance", "duration"]
    }

    # Make request with retries
    max_retries = 3
    for attempt in range(max_retries):
        try:
            response = requests.post(url, json=body, headers=headers, timeout=60)

            if response.status_code == 200:
                data = response.json()
                return data["distances"], data["durations"]

            elif response.status_code == 429:
                # Rate limited - wait and retry
                wait_time = 60 * (attempt + 1)
                print(f"    Rate limited. Waiting {wait_time}s before retry...")
                time_module.sleep(wait_time)

            else:
                error_msg = response.text[:500] if response.text else "Unknown error"
                raise Exception(f"ORS API error {response.status_code}: {error_msg}")

        except requests.exceptions.Timeout:
            print(f"    Timeout on attempt {attempt + 1}. Retrying...")
            time_module.sleep(5)

    raise Exception("Failed to fetch matrix block after max retries")


def load_cached_matrices() -> Optional[Tuple[np.ndarray, np.ndarray]]:
    """
    Load distance and duration matrices from cache if available.

    Returns:
        Tuple of (distance_matrix, duration_matrix) or None if not cached
    """
    dist_path = config.DISTANCE_MATRIX_CACHE
    dur_path = config.DURATION_MATRIX_CACHE

    if os.path.exists(dist_path) and os.path.exists(dur_path):
        try:
            with open(dist_path, 'rb') as f:
                distance_matrix = pickle.load(f)
            with open(dur_path, 'rb') as f:
                duration_matrix = pickle.load(f)
            return distance_matrix, duration_matrix
        except Exception as e:
            print(f"Warning: Could not load cached matrices: {e}")

    return None


def save_matrices(distance_matrix: np.ndarray, duration_matrix: np.ndarray):
    """
    Save distance and duration matrices to cache.

    Args:
        distance_matrix: Matrix of distances in meters
        duration_matrix: Matrix of durations in seconds
    """
    os.makedirs(config.OUTPUT_DIR, exist_ok=True)

    with open(config.DISTANCE_MATRIX_CACHE, 'wb') as f:
        pickle.dump(distance_matrix, f)

    with open(config.DURATION_MATRIX_CACHE, 'wb') as f:
        pickle.dump(duration_matrix, f)

    print(f"Matrices cached to {config.OUTPUT_DIR}/")


def estimate_straight_line_distance(
    lat1: float, lon1: float,
    lat2: float, lon2: float
) -> float:
    """
    Calculate straight-line (haversine) distance between two points.

    Args:
        lat1, lon1: First point coordinates
        lat2, lon2: Second point coordinates

    Returns:
        Distance in meters
    """
    from math import radians, cos, sin, asin, sqrt

    # Convert to radians
    lat1, lon1, lat2, lon2 = map(radians, [lat1, lon1, lat2, lon2])

    # Haversine formula
    dlat = lat2 - lat1
    dlon = lon2 - lon1
    a = sin(dlat/2)**2 + cos(lat1) * cos(lat2) * sin(dlon/2)**2
    c = 2 * asin(sqrt(a))

    # Earth's radius in meters
    r = 6371000

    return c * r


def build_straight_line_matrix(df: pd.DataFrame) -> np.ndarray:
    """
    Build a straight-line distance matrix for comparison/fallback.

    Args:
        df: DataFrame with latitude and longitude columns

    Returns:
        Distance matrix in meters
    """
    n = len(df)
    matrix = np.zeros((n, n))

    coords = df[['latitude', 'longitude']].values

    for i in range(n):
        for j in range(i + 1, n):
            dist = estimate_straight_line_distance(
                coords[i, 0], coords[i, 1],
                coords[j, 0], coords[j, 1]
            )
            matrix[i, j] = dist
            matrix[j, i] = dist

    return matrix
