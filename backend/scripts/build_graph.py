"""
Road-segment graph builder — Kathmandu <-> Butwal corridor.

INTENDED approach (per 01-IMPLEMENTATION-PLAN.md): pull the live OSM extract via
osmnx.graph_from_bbox() for bbox ~ (27.4-27.8N, 83.4-85.4E) and derive segment_id
per edge from a hash of its OSM way id.

ACTUAL approach used here: this sandbox has no outbound network access to
Overpass/Nominatim (proxy allowlist blocks *.openstreetmap.org and overpass-api.de —
confirmed via direct connection tests, requests hang until timeout). Rather than
block Lane A on this, the corridor graph below is hand-built from known waypoint
geography along the real Prithvi Highway (Kathmandu -> Naubise -> Mugling ->
Narayanghat) and Mahendra/East-West Highway (Narayanghat -> Butwal), with
interpolated intermediate nodes to give reasonable segment granularity (~2-3km
per edge) for the demo pipeline to snap geocoded points against.

TO SWAP IN THE REAL GRAPH the moment network access is available:
    import osmnx as ox
    G = ox.graph_from_bbox(bbox=(85.4, 27.4, 83.4, 27.8), network_type="drive")
    # then re-run export_graph() below against G instead of the synthetic graph.

This script produces the exact same two output files either way, so nothing
downstream (Lane A's find_segments_near, the frontend map) needs to change.
"""
import hashlib
import json
from pathlib import Path

import networkx as nx

OUT_DIR = Path("/sessions/tender-magical-keller/mnt/25-07-026 Gemma Hackathon/backend/data")

# Ordered waypoints along the real corridor, (name, lat, lon, road_name).
# Coordinates are approximate (best-available knowledge, not surveyed) — good
# enough for segment-level snapping in a demo, not for turn-by-turn navigation.
WAYPOINTS = [
    ("Kalanki, Kathmandu",   27.6935, 85.2810, "Tribhuvan Highway"),
    ("Thankot",              27.6805, 85.2287, "Prithvi Highway"),
    ("Naubise",               27.6391, 85.1634, "Prithvi Highway"),
    ("Galchhi",               27.7136, 85.0498, "Prithvi Highway"),
    ("Malekhu",               27.7211, 84.8951, "Prithvi Highway"),
    ("Benighat",              27.7889, 84.7967, "Prithvi Highway"),
    ("Charaudi",              27.8494, 84.6417, "Prithvi Highway"),
    ("Kurintar",              27.8464, 84.5978, "Prithvi Highway"),
    ("Mugling",               27.8386, 84.5544, "Prithvi Highway"),
    ("Narayanghat (Bharatpur)", 27.6870, 84.4335, "Prithvi Highway"),
    ("Gaidakot",              27.6270, 84.3540, "Mahendra Highway"),
    ("Amuwa",                 27.6742, 84.3167, "Mahendra Highway"),
    ("Dumkibas",              27.6803, 84.2308, "Mahendra Highway"),
    ("Kawasoti",              27.6503, 84.0964, "Mahendra Highway"),
    ("Danda",                 27.6410, 83.9800, "Mahendra Highway"),
    ("Ramnagar",              27.6236, 83.9670, "Mahendra Highway"),
    ("Palhi",                 27.6650, 83.7050, "Mahendra Highway"),
    ("Butwal",                27.7000, 83.4486, "Mahendra Highway"),
]

SEGMENTS_PER_LEG = 4  # interpolated sub-segments between each pair of named waypoints


def interpolate(p1, p2, n):
    """Yield n intermediate (lat, lon) points strictly between p1 and p2 (exclusive)."""
    lat1, lon1 = p1
    lat2, lon2 = p2
    for i in range(1, n):
        t = i / n
        yield (lat1 + (lat2 - lat1) * t, lon1 + (lon2 - lon1) * t)


def build_graph() -> nx.DiGraph:
    G = nx.DiGraph()
    node_id = 0
    node_ids = {}

    def add_node(lat, lon, label):
        nonlocal node_id
        nid = f"N{node_id}"
        node_id += 1
        G.add_node(nid, lat=lat, lon=lon, label=label)
        return nid

    prev_nid = None
    for i, (name, lat, lon, road) in enumerate(WAYPOINTS):
        this_nid = add_node(lat, lon, name)
        if prev_nid is not None:
            prev_lat, prev_lon = G.nodes[prev_nid]["lat"], G.nodes[prev_nid]["lon"]
            prev_road = WAYPOINTS[i - 1][3]
            road_name = road if road == prev_road else f"{prev_road}/{road}"

            chain = [prev_nid]
            for lat_i, lon_i in interpolate((prev_lat, prev_lon), (lat, lon), SEGMENTS_PER_LEG):
                mid_nid = add_node(lat_i, lon_i, f"{WAYPOINTS[i-1][0]}–{name} (interp)")
                chain.append(mid_nid)
            chain.append(this_nid)

            for a, b in zip(chain, chain[1:]):
                geom_key = f"{a}-{b}"
                seg_id = "SEG-" + hashlib.sha1(geom_key.encode()).hexdigest()[:10]
                lat_a, lon_a = G.nodes[a]["lat"], G.nodes[a]["lon"]
                lat_b, lon_b = G.nodes[b]["lat"], G.nodes[b]["lon"]
                G.add_edge(
                    a, b,
                    segment_id=seg_id,
                    road_name=road_name,
                    geometry=[[lat_a, lon_a], [lat_b, lon_b]],
                )
                # corridor traffic runs both directions
                seg_id_rev = "SEG-" + hashlib.sha1(f"{b}-{a}".encode()).hexdigest()[:10]
                G.add_edge(
                    b, a,
                    segment_id=seg_id_rev,
                    road_name=road_name,
                    geometry=[[lat_b, lon_b], [lat_a, lon_a]],
                )
        prev_nid = this_nid

    return G


def export_graph(G: nx.DiGraph):
    OUT_DIR.mkdir(parents=True, exist_ok=True)

    graph_json = {}
    features = []
    for a, b, data in G.edges(data=True):
        seg_id = data["segment_id"]
        graph_json[seg_id] = {
            "geometry": data["geometry"],
            "road_name": data["road_name"],
            "from_node": a,
            "to_node": b,
        }
        features.append({
            "type": "Feature",
            "properties": {
                "segment_id": seg_id,
                "road_name": data["road_name"],
                "from_node": a,
                "to_node": b,
            },
            "geometry": {
                "type": "LineString",
                # GeoJSON is [lon, lat]
                "coordinates": [[lon, lat] for lat, lon in data["geometry"]],
            },
        })

    with open(OUT_DIR / "graph.json", "w", encoding="utf-8") as f:
        json.dump(graph_json, f, ensure_ascii=False, indent=2)

    fc = {"type": "FeatureCollection", "features": features}
    with open(OUT_DIR / "segments.geojson", "w", encoding="utf-8") as f:
        json.dump(fc, f, ensure_ascii=False, indent=2)

    print(f"Wrote {len(graph_json)} segments -> {OUT_DIR/'graph.json'}")
    print(f"Wrote {len(features)} features -> {OUT_DIR/'segments.geojson'}")


if __name__ == "__main__":
    G = build_graph()
    export_graph(G)
