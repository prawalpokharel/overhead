"""Display units. Everything is kilometres inside; this turns it into words."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

from overhead.geo import KM_PER_MILE, KM_PER_NM, M_PER_FT


@dataclass(frozen=True)
class Units:
    name: str
    dist_unit: str
    km_per_dist: float
    alt_unit: str
    m_per_alt: float
    speed_unit: str
    kmh_per_speed: float
    zoom_steps: tuple  # radar ranges, in dist_unit

    def dist(self, km: float) -> str:
        v = km / self.km_per_dist
        return f"{v:.1f} {self.dist_unit}" if v < 10 else f"{v:,.0f} {self.dist_unit}"

    def dist_short(self, km: float) -> str:
        v = km / self.km_per_dist
        return f"{v:.1f}" if v < 10 else f"{v:.0f}"

    def alt(self, km: Optional[float], on_ground: bool = False) -> str:
        if on_ground:
            return "ground"
        if km is None:
            return "?"
        if km > 80:  # satellites: feet make no sense up there
            return self.dist(km)
        return f"{km * 1000 / self.m_per_alt:,.0f} {self.alt_unit}"

    def speed(self, kmh: Optional[float]) -> str:
        return "?" if kmh is None else f"{kmh / self.kmh_per_speed:,.0f} {self.speed_unit}"

    def range_km(self, index: int) -> float:
        return self.zoom_steps[index] * self.km_per_dist

    def vrate(self, ms: Optional[float]) -> str:
        if ms is None or abs(ms) < 0.5:
            return "level"
        arrow = "▲" if ms > 0 else "▼"
        if self.alt_unit == "ft":
            return f"{arrow} {abs(ms) * 60 / M_PER_FT:,.0f} ft/min"
        return f"{arrow} {abs(ms):.0f} m/s"


UNITS = {
    "aviation": Units("aviation", "nm", KM_PER_NM, "ft", M_PER_FT, "kt", KM_PER_NM, (5, 10, 25, 50, 100, 150, 250)),
    "metric": Units("metric", "km", 1.0, "m", 1.0, "km/h", 1.0, (10, 25, 50, 100, 200, 300, 450)),
    "imperial": Units("imperial", "mi", KM_PER_MILE, "ft", M_PER_FT, "mph", KM_PER_MILE, (5, 10, 25, 50, 100, 200, 280)),
}
DEFAULT_ZOOM = 3
