"""Offline exact-name resolution. No external geocoding or inferred coordinates."""

import re
from dataclasses import dataclass, field

from .geo_utils import haversine_km


def normalize(text):
    text = re.sub(r'\bcentre\b', 'center', text.casefold())
    return re.sub(r"[\s’'\-–—]+", " ", text).strip()


@dataclass
class ResolvedLocation:
    coordinates: tuple[float, float] | None = None
    zone_id: str | None = None
    poi_id: str | None = None
    warnings: list[str] = field(default_factory=list)


class LocationResolver:
    def __init__(self, repository):
        self.repo = repository
        self.names = {}
        for item in repository.get_raw_data()["pois"]:
            for name in [item["name"]["zh"], item["name"]["en"], *item["name"].get("aliases", [])]:
                self.names.setdefault(normalize(name), set()).add(item["id"])
        self.zone_names = {}
        for zone in repository.get_raw_data()["metadata"]["walk_zones"]:
            for name in (zone["id"], zone["name_zh"], zone["name_en"]):
                self.zone_names[normalize(name)] = zone["id"]
        self.zone_names.update({normalize("West Bund"): "west_bund", normalize("Hongkou"): "hongkou_literary"})

    def matching_ids(self, text):
        """Exact aliases first; shortened English names must resolve uniquely.

        All words must occur in order. No edit-distance guessing or popularity tie breaks.
        """
        key = normalize(text)
        exact = self.names.get(key, set())
        if exact:return set(exact)
        words = re.findall(r'[a-z0-9]+', key)
        if len(words)<2 or len(set(words))<2 or not re.fullmatch(r'[a-z0-9 .&()]+',key):
            return set()
        matches = set()
        for name, ids in self.names.items():
            tokens = iter(re.findall(r'[a-z0-9]+',name))
            if all(any(token==word for token in tokens) for word in words):
                matches.update(ids)
        return matches

    def resolve(self, text):
        key = normalize(text)
        ids = self.names.get(key, set())
        # A known neighbourhood is not an abbreviated POI name.
        if not ids and key not in self.zone_names:
            ids = self.matching_ids(text)
        if len(ids) > 1:
            return ResolvedLocation(warnings=["ambiguous_location: choose a specific catalog place or coordinates"])
        if ids:
            p = self.repo.get_poi_by_id(next(iter(ids)))
            return ResolvedLocation(p.coordinates, p.zone_id, p.id,
                                    ["catalog_location_is_approximate_map_anchor"])
        zone = self.zone_names.get(key)
        if zone:
            points = [p for p in self.repo.get_pois_by_zone(zone) if p.coordinates is not None]
            if points:
                anchor = min(points, key=lambda p: (sum(haversine_km(p.coordinates, q.coordinates) for q in points), p.id))
                return ResolvedLocation(anchor.coordinates, zone, warnings=[
                    "zone_start_is_representative_anchor_not_actual_user_position"])
        return ResolvedLocation(warnings=["unresolved_external_location: no geocoding in Phase 2"])

    def select_pois(self, values):
        result = []
        for value in values:
            if isinstance(value, int) and not isinstance(value, bool):
                ids = [p.id for p in self.repo.get_all_pois() if p.display_order == value]
            elif isinstance(value, str):
                ids = list(self.matching_ids(value))
                if self.repo.get_poi_by_id(value) is not None:
                    ids = [value]
            else:
                ids = []
            if len(ids) != 1:
                raise ValueError(f"Unknown or ambiguous selected place: {value}")
            if ids[0] not in result:
                result.append(ids[0])
        return result
