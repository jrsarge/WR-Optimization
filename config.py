"""
Configuration settings for the World Record Route Optimizer.
"""

import os

# OpenRouteService API Key
# Get your free API key at: https://openrouteservice.org/dev/#/signup
ORS_API_KEY = os.environ.get("ORS_API_KEY", "eyJvcmciOiI1YjNjZTM1OTc4NTExMTAwMDFjZjYyNDgiLCJpZCI6IjRlMjJmMmY4N2ZiNDQyZDY4MzZkNjVhNTMxNjZjODY5IiwiaCI6Im11cm11cjY0In0=")

# Walking parameters
WALKING_SPEED_MPH = 3.0  # Average walking speed in miles per hour
WALKING_SPEED_MS = WALKING_SPEED_MPH * 1609.34 / 3600  # Convert to meters per second (~1.34 m/s)

# Visit parameters
SERVICE_TIME_SECONDS = 30  # Time spent at each restaurant (in seconds)

# Optimization parameters
NUM_CLUSTERS = 4  # Number of geographic clusters to divide restaurants into
MAX_LOCATIONS_PER_ORS_REQUEST = 50  # ORS matrix API limit

# Time search parameters
START_TIME_INTERVAL_MINUTES = 30  # Test start times every N minutes
MAX_ROUTE_DURATION_HOURS = 24  # Maximum allowed route duration

# File paths
INPUT_FILE = "RestauarantList copy.xlsx"
OUTPUT_DIR = "output"
DISTANCE_MATRIX_CACHE = "output/distance_matrix.pkl"
DURATION_MATRIX_CACHE = "output/duration_matrix.pkl"

# Solver parameters
SOLVER_TIME_LIMIT_SECONDS = 30  # Time limit per cluster optimization
