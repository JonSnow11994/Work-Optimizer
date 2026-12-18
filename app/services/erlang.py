import math
from datetime import datetime, timedelta
from app.config import AHT_SECONDS, INTERVAL_SEC, TARGET_SL, TARGET_TIME

def erlang_c(agents: int, intensity: float) -> float:
    if agents <= intensity:
        return 1.0
    inv_b = 1.0
    for k in range(1, agents + 1):
        inv_b = 1.0 + (k / intensity) * inv_b
    erlang_b = 1.0 / inv_b
    return (agents * erlang_b) / (agents - intensity * (1.0 - erlang_b))

def calculate_agents(
    calls: float,
    aht: int = AHT_SECONDS,
    target_sl: float = TARGET_SL,
    target_time: int = TARGET_TIME,
) -> int:
    if not calls or calls <= 0:
        return 1
    intensity = (calls * aht) / INTERVAL_SEC
    agents = max(1, math.ceil(intensity))
    while True:
        ec = erlang_c(agents, intensity)
        sl = 1.0 - ec * math.exp(-(agents - intensity) * (target_time / aht))
        if sl >= target_sl:
            return agents
        agents += 1

def get_source_date(dt: datetime) -> datetime:
    wd = dt.weekday()
    if wd == 0:
        return dt - timedelta(days=3)
    if wd in (5, 6):
        return dt - timedelta(days=7)
    return dt - timedelta(days=1)