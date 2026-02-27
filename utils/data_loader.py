"""
Data loading and validation utilities for restaurant data.
"""

import pandas as pd
from datetime import time
from typing import Tuple, List
import sys
import os

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import config


def load_restaurants(filepath: str = None) -> pd.DataFrame:
    """
    Load restaurant data from Excel file.

    Args:
        filepath: Path to the Excel file. Uses config.INPUT_FILE if not provided.

    Returns:
        DataFrame with columns: name, latitude, longitude, open_time, close_time
    """
    if filepath is None:
        filepath = config.INPUT_FILE

    df = pd.read_excel(filepath)

    # Standardize column names
    df = df.rename(columns={
        'Name': 'name',
        'Address': 'address',
        'Latitude': 'latitude',
        'Longitude': 'longitude',
        'Open Time': 'open_time',
        'Close Time': 'close_time'
    })

    # Ensure time columns are time objects
    df['open_time'] = df['open_time'].apply(_parse_time)
    df['close_time'] = df['close_time'].apply(_parse_time)

    # Add unique index for each restaurant
    df['restaurant_id'] = range(len(df))

    return df


def _parse_time(t) -> time:
    """
    Parse a time value into a datetime.time object.

    Handles:
    - datetime.time objects (pass through)
    - strings in HH:MM:SS or HH:MM format
    - strings in HH:MM AM/PM format
    """
    if isinstance(t, time):
        return t

    if isinstance(t, str):
        t = t.strip()

        # Handle AM/PM format
        if 'AM' in t.upper() or 'PM' in t.upper():
            from datetime import datetime
            for fmt in ['%I:%M %p', '%I:%M:%S %p', '%I:%M%p', '%I:%M:%S%p']:
                try:
                    return datetime.strptime(t.upper(), fmt).time()
                except ValueError:
                    continue

        # Handle 24-hour format
        for fmt in ['%H:%M:%S', '%H:%M']:
            try:
                from datetime import datetime
                return datetime.strptime(t, fmt).time()
            except ValueError:
                continue

    raise ValueError(f"Cannot parse time value: {t}")


def validate_data(df: pd.DataFrame) -> Tuple[bool, List[str]]:
    """
    Validate the restaurant data for completeness and correctness.

    Args:
        df: DataFrame with restaurant data

    Returns:
        Tuple of (is_valid, list_of_issues)
    """
    issues = []

    # Check required columns
    required_cols = ['name', 'latitude', 'longitude', 'open_time', 'close_time']
    missing_cols = [col for col in required_cols if col not in df.columns]
    if missing_cols:
        issues.append(f"Missing required columns: {missing_cols}")

    # Check for null values
    for col in required_cols:
        if col in df.columns:
            null_count = df[col].isnull().sum()
            if null_count > 0:
                issues.append(f"Column '{col}' has {null_count} null values")

    # Validate coordinate ranges (Salt Lake City area)
    if 'latitude' in df.columns:
        lat_min, lat_max = df['latitude'].min(), df['latitude'].max()
        if lat_min < 40.0 or lat_max > 42.0:
            issues.append(f"Latitude values seem outside Salt Lake City area: {lat_min:.4f} to {lat_max:.4f}")

    if 'longitude' in df.columns:
        lon_min, lon_max = df['longitude'].min(), df['longitude'].max()
        if lon_min < -113.0 or lon_max > -110.0:
            issues.append(f"Longitude values seem outside Salt Lake City area: {lon_min:.4f} to {lon_max:.4f}")

    # Check for duplicate locations (same coordinates)
    if 'latitude' in df.columns and 'longitude' in df.columns:
        duplicates = df.duplicated(subset=['latitude', 'longitude'], keep=False)
        if duplicates.any():
            dup_count = duplicates.sum()
            issues.append(f"Found {dup_count} restaurants with duplicate coordinates")

    # Validate time values
    if 'open_time' in df.columns and 'close_time' in df.columns:
        for idx, row in df.iterrows():
            try:
                if not isinstance(row['open_time'], time):
                    issues.append(f"Row {idx}: Invalid open_time format")
                if not isinstance(row['close_time'], time):
                    issues.append(f"Row {idx}: Invalid close_time format")
            except Exception as e:
                issues.append(f"Row {idx}: Time validation error - {e}")

    is_valid = len(issues) == 0
    return is_valid, issues


def get_restaurant_info(df: pd.DataFrame, restaurant_id: int) -> dict:
    """
    Get information about a specific restaurant by ID.

    Args:
        df: DataFrame with restaurant data
        restaurant_id: The restaurant's unique ID

    Returns:
        Dictionary with restaurant information
    """
    row = df[df['restaurant_id'] == restaurant_id].iloc[0]
    return {
        'id': restaurant_id,
        'name': row['name'],
        'address': row.get('address', ''),
        'latitude': row['latitude'],
        'longitude': row['longitude'],
        'open_time': row['open_time'],
        'close_time': row['close_time']
    }
