"""
Time conversion and handling utilities.
"""

from datetime import time, datetime, timedelta
from typing import Tuple, List
import pandas as pd

# Constants
SECONDS_PER_DAY = 86400
SECONDS_PER_HOUR = 3600
SECONDS_PER_MINUTE = 60


def time_to_seconds(t: time) -> int:
    """
    Convert a time object to seconds from midnight.

    Args:
        t: datetime.time object

    Returns:
        Seconds from midnight (0-86399)
    """
    return t.hour * SECONDS_PER_HOUR + t.minute * SECONDS_PER_MINUTE + t.second


def seconds_to_time_str(seconds: int) -> str:
    """
    Convert seconds from midnight to a readable time string.

    Args:
        seconds: Seconds from midnight (can exceed 86400 for next day)

    Returns:
        Time string in HH:MM format (with +1 day notation if needed)
    """
    if seconds >= SECONDS_PER_DAY:
        seconds = seconds % SECONDS_PER_DAY
        day_suffix = " (+1 day)"
    else:
        day_suffix = ""

    hours = seconds // SECONDS_PER_HOUR
    minutes = (seconds % SECONDS_PER_HOUR) // SECONDS_PER_MINUTE

    return f"{hours:02d}:{minutes:02d}{day_suffix}"


def seconds_to_time_12hr(seconds) -> str:
    """
    Convert seconds from midnight to 12-hour format.

    Args:
        seconds: Seconds from midnight (int or float)

    Returns:
        Time string in HH:MM AM/PM format
    """
    seconds = int(seconds)  # Ensure integer

    if seconds >= SECONDS_PER_DAY:
        seconds = seconds % SECONDS_PER_DAY

    hours = seconds // SECONDS_PER_HOUR
    minutes = (seconds % SECONDS_PER_HOUR) // SECONDS_PER_MINUTE

    if hours == 0:
        return f"12:{minutes:02d} AM"
    elif hours < 12:
        return f"{hours}:{minutes:02d} AM"
    elif hours == 12:
        return f"12:{minutes:02d} PM"
    else:
        return f"{hours - 12}:{minutes:02d} PM"


def get_time_windows(df: pd.DataFrame, route_start_time_seconds: int = 0) -> List[Tuple[int, int]]:
    """
    Calculate time windows for each restaurant, handling overnight hours.

    For restaurants that close after midnight (e.g., close at 2 AM when open at 11 AM),
    we extend the close time beyond 86400 seconds.

    Args:
        df: DataFrame with open_time and close_time columns
        route_start_time_seconds: The second from midnight when the route starts

    Returns:
        List of (open_seconds, close_seconds) tuples for each restaurant
    """
    time_windows = []

    for _, row in df.iterrows():
        open_seconds = time_to_seconds(row['open_time'])
        close_seconds = time_to_seconds(row['close_time'])

        # Handle overnight hours (close time is before open time)
        # e.g., open at 11 AM (39600), close at 2 AM (7200)
        # We treat close as 2 AM next day = 7200 + 86400 = 93600
        if close_seconds <= open_seconds:
            # Check if it's a 24-hour restaurant (open 00:00, close 00:00)
            if open_seconds == 0 and close_seconds == 0:
                # 24-hour restaurant
                close_seconds = SECONDS_PER_DAY - 1  # 23:59:59
            else:
                # Overnight hours - extend close time to next day
                close_seconds += SECONDS_PER_DAY

        time_windows.append((open_seconds, close_seconds))

    return time_windows


def adjust_time_windows_for_start(
    time_windows: List[Tuple[int, int]],
    start_time_seconds: int
) -> List[Tuple[int, int]]:
    """
    Adjust time windows relative to a start time for a 24-hour route.

    This finds the intersection of each restaurant's operating hours with
    the 24-hour route window [start_time, start_time + 86400].

    For restaurants that operate during multiple periods within our window
    (e.g., overnight restaurants), we merge the windows to give the widest
    possible visiting window.

    Args:
        time_windows: List of (open, close) tuples in absolute seconds
                     (close can exceed 86400 for overnight restaurants)
        start_time_seconds: Start time in seconds from midnight

    Returns:
        Adjusted time windows relative to start time (0 to 86400 range)
    """
    adjusted = []
    route_end = start_time_seconds + SECONDS_PER_DAY

    for open_sec, close_sec in time_windows:
        # Find all valid visiting windows within our 24-hour route
        valid_windows = []

        # Check today's operating hours
        if close_sec > start_time_seconds and open_sec < route_end:
            # There's overlap with today's hours
            window_start = max(open_sec, start_time_seconds) - start_time_seconds
            window_end = min(close_sec, route_end) - start_time_seconds
            if window_end > window_start:
                valid_windows.append((window_start, window_end))

        # Check if the restaurant reopens tomorrow (within our route window)
        # This handles overnight restaurants and early morning openings
        tomorrow_open = open_sec + SECONDS_PER_DAY
        tomorrow_close = close_sec + SECONDS_PER_DAY

        if tomorrow_close > start_time_seconds and tomorrow_open < route_end:
            window_start = max(tomorrow_open, start_time_seconds) - start_time_seconds
            window_end = min(tomorrow_close, route_end) - start_time_seconds
            if window_end > window_start:
                valid_windows.append((window_start, window_end))

        # Merge overlapping windows
        if valid_windows:
            valid_windows.sort()
            merged = [valid_windows[0]]
            for start, end in valid_windows[1:]:
                if start <= merged[-1][1]:
                    # Overlapping or adjacent, merge
                    merged[-1] = (merged[-1][0], max(merged[-1][1], end))
                else:
                    merged.append((start, end))

            # Use the widest merged window
            if len(merged) == 1:
                adjusted.append(merged[0])
            else:
                # Multiple non-overlapping windows - use the one with the earliest start
                # but give the solver the full range
                earliest_start = min(w[0] for w in merged)
                latest_end = max(w[1] for w in merged)
                adjusted.append((earliest_start, latest_end))
        else:
            # No valid window - restaurant cannot be visited
            # Set an impossible window (solver will detect infeasibility)
            adjusted.append((SECONDS_PER_DAY + 1, SECONDS_PER_DAY + 2))

    return adjusted


def is_time_in_window(
    arrival_seconds: int,
    open_seconds: int,
    close_seconds: int
) -> bool:
    """
    Check if an arrival time falls within an open/close window.

    Args:
        arrival_seconds: Arrival time in seconds from midnight
        open_seconds: Opening time in seconds
        close_seconds: Closing time in seconds (can exceed 86400 for overnight)

    Returns:
        True if arrival is within the window
    """
    # Normalize arrival time if we've crossed midnight
    if arrival_seconds >= SECONDS_PER_DAY:
        # Check both the current day and previous day interpretation
        normalized = arrival_seconds % SECONDS_PER_DAY
        return (open_seconds <= arrival_seconds <= close_seconds or
                open_seconds <= normalized <= close_seconds)

    return open_seconds <= arrival_seconds <= close_seconds


def format_duration(seconds: int) -> str:
    """
    Format a duration in seconds to hours:minutes:seconds.

    Args:
        seconds: Duration in seconds

    Returns:
        Formatted string like "5h 23m" or "2h 15m 30s"
    """
    hours = seconds // SECONDS_PER_HOUR
    remaining = seconds % SECONDS_PER_HOUR
    minutes = remaining // SECONDS_PER_MINUTE
    secs = remaining % SECONDS_PER_MINUTE

    if hours > 0:
        if secs > 0:
            return f"{hours}h {minutes}m {secs}s"
        return f"{hours}h {minutes}m"
    elif minutes > 0:
        if secs > 0:
            return f"{minutes}m {secs}s"
        return f"{minutes}m"
    else:
        return f"{secs}s"


def get_candidate_start_times(interval_minutes: int = 30) -> List[int]:
    """
    Generate candidate start times for optimization.

    Args:
        interval_minutes: Interval between candidate times

    Returns:
        List of start times in seconds from midnight
    """
    interval_seconds = interval_minutes * SECONDS_PER_MINUTE
    candidates = []

    current = 0
    while current < SECONDS_PER_DAY:
        candidates.append(current)
        current += interval_seconds

    return candidates
