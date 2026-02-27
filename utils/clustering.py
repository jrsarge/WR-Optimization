"""
Geographic clustering utilities for batching restaurants.
"""

import numpy as np
import pandas as pd
from sklearn.cluster import KMeans
from typing import List, Dict, Tuple
import sys
import os

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import config


def cluster_restaurants(
    df: pd.DataFrame,
    n_clusters: int = None
) -> Tuple[pd.DataFrame, Dict[int, List[int]]]:
    """
    Cluster restaurants geographically using K-means.

    Args:
        df: DataFrame with latitude and longitude columns
        n_clusters: Number of clusters (uses config if not provided)

    Returns:
        Tuple of (df with cluster column, dict mapping cluster_id to restaurant_ids)
    """
    if n_clusters is None:
        n_clusters = config.NUM_CLUSTERS

    # Extract coordinates
    coords = df[['latitude', 'longitude']].values

    # Run K-means clustering
    kmeans = KMeans(n_clusters=n_clusters, random_state=42, n_init=10)
    df = df.copy()
    df['cluster'] = kmeans.fit_predict(coords)

    # Build cluster membership dictionary
    cluster_members = {}
    for cluster_id in range(n_clusters):
        members = df[df['cluster'] == cluster_id]['restaurant_id'].tolist()
        cluster_members[cluster_id] = members

    # Store cluster centroids
    centroids = kmeans.cluster_centers_
    print(f"Created {n_clusters} clusters:")
    for i, members in cluster_members.items():
        print(f"  Cluster {i}: {len(members)} restaurants "
              f"(centroid: {centroids[i][0]:.4f}, {centroids[i][1]:.4f})")

    return df, cluster_members


def get_cluster_anchors(
    df: pd.DataFrame,
    cluster_members: Dict[int, List[int]],
    n_anchors: int = 2
) -> Dict[Tuple[int, int], List[int]]:
    """
    Identify anchor points between adjacent clusters for route stitching.

    Anchors are restaurants near cluster boundaries that can serve as
    transition points between clusters.

    Args:
        df: DataFrame with cluster assignments and coordinates
        cluster_members: Dict mapping cluster_id to list of restaurant_ids
        n_anchors: Number of anchors to find between each pair of clusters

    Returns:
        Dict mapping (cluster_a, cluster_b) to list of anchor restaurant_ids
    """
    n_clusters = len(cluster_members)
    anchors = {}

    # For each pair of clusters
    for i in range(n_clusters):
        for j in range(i + 1, n_clusters):
            # Get restaurants in each cluster
            cluster_i = df[df['cluster'] == i]
            cluster_j = df[df['cluster'] == j]

            # Find centroid of each cluster
            centroid_i = cluster_i[['latitude', 'longitude']].mean().values
            centroid_j = cluster_j[['latitude', 'longitude']].mean().values

            # Find restaurants closest to the other cluster's centroid
            # These are good candidates for anchors

            # From cluster i, find points closest to cluster j
            i_coords = cluster_i[['latitude', 'longitude']].values
            i_distances = np.sqrt(
                (i_coords[:, 0] - centroid_j[0])**2 +
                (i_coords[:, 1] - centroid_j[1])**2
            )
            closest_i = cluster_i.iloc[np.argsort(i_distances)[:n_anchors]]['restaurant_id'].tolist()

            # From cluster j, find points closest to cluster i
            j_coords = cluster_j[['latitude', 'longitude']].values
            j_distances = np.sqrt(
                (j_coords[:, 0] - centroid_i[0])**2 +
                (j_coords[:, 1] - centroid_i[1])**2
            )
            closest_j = cluster_j.iloc[np.argsort(j_distances)[:n_anchors]]['restaurant_id'].tolist()

            anchors[(i, j)] = closest_i + closest_j

    return anchors


def get_cluster_centroid(df: pd.DataFrame, cluster_id: int) -> Tuple[float, float]:
    """
    Get the geographic centroid of a cluster.

    Args:
        df: DataFrame with cluster assignments
        cluster_id: The cluster ID

    Returns:
        Tuple of (latitude, longitude) for the centroid
    """
    cluster_df = df[df['cluster'] == cluster_id]
    lat = cluster_df['latitude'].mean()
    lon = cluster_df['longitude'].mean()
    return lat, lon


def get_all_centroids(df: pd.DataFrame) -> List[Tuple[float, float]]:
    """
    Get centroids for all clusters plus the overall centroid.

    Args:
        df: DataFrame with cluster assignments

    Returns:
        List of (latitude, longitude) tuples
    """
    centroids = []

    # Overall centroid
    overall_lat = df['latitude'].mean()
    overall_lon = df['longitude'].mean()
    centroids.append((overall_lat, overall_lon))

    # Per-cluster centroids
    if 'cluster' in df.columns:
        for cluster_id in sorted(df['cluster'].unique()):
            lat, lon = get_cluster_centroid(df, cluster_id)
            centroids.append((lat, lon))

    return centroids


def find_nearest_restaurant(
    df: pd.DataFrame,
    lat: float,
    lon: float
) -> int:
    """
    Find the restaurant nearest to a given point.

    Args:
        df: DataFrame with coordinates
        lat, lon: Target point coordinates

    Returns:
        restaurant_id of the nearest restaurant
    """
    distances = np.sqrt(
        (df['latitude'] - lat)**2 +
        (df['longitude'] - lon)**2
    )
    return df.iloc[distances.argmin()]['restaurant_id']


def get_candidate_start_locations(df: pd.DataFrame) -> List[Dict]:
    """
    Generate candidate starting locations for the route.

    Returns restaurants near centroids and in high-density areas.

    Args:
        df: DataFrame with restaurant data and cluster assignments

    Returns:
        List of dicts with 'restaurant_id', 'name', 'latitude', 'longitude', 'reason'
    """
    candidates = []

    # Get centroids
    centroids = get_all_centroids(df)

    # Overall centroid
    overall_centroid = centroids[0]
    nearest_id = find_nearest_restaurant(df, *overall_centroid)
    row = df[df['restaurant_id'] == nearest_id].iloc[0]
    candidates.append({
        'restaurant_id': nearest_id,
        'name': row['name'],
        'latitude': row['latitude'],
        'longitude': row['longitude'],
        'reason': 'Near overall centroid'
    })

    # Cluster centroids
    for i, centroid in enumerate(centroids[1:]):
        nearest_id = find_nearest_restaurant(df, *centroid)
        if nearest_id not in [c['restaurant_id'] for c in candidates]:
            row = df[df['restaurant_id'] == nearest_id].iloc[0]
            candidates.append({
                'restaurant_id': nearest_id,
                'name': row['name'],
                'latitude': row['latitude'],
                'longitude': row['longitude'],
                'reason': f'Near cluster {i} centroid'
            })

    # Find high-density areas (restaurants with many nearby neighbors)
    n_neighbors = 10
    for _, row in df.iterrows():
        distances = np.sqrt(
            (df['latitude'] - row['latitude'])**2 +
            (df['longitude'] - row['longitude'])**2
        )
        # Count neighbors within ~200m (roughly 0.002 degrees)
        nearby = (distances < 0.002).sum() - 1  # exclude self

        if nearby >= n_neighbors:
            rid = row['restaurant_id']
            if rid not in [c['restaurant_id'] for c in candidates]:
                candidates.append({
                    'restaurant_id': rid,
                    'name': row['name'],
                    'latitude': row['latitude'],
                    'longitude': row['longitude'],
                    'reason': f'High-density area ({nearby} neighbors)'
                })

    # Limit to reasonable number
    return candidates[:10]
