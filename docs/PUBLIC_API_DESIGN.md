# Margadarshan Public API v1 — Technical Design & Specification

## Overview
The Margadarshan Public API (`v1`) enables external mapping, routing, and logistics platforms (e.g., Google Maps, Pathao, NAXA, Waze) to query real-time road closure intelligence across Nepal.

The API decouples external consumers from Margadarshan's internal OSM graph topology. Locations are transmitted using standard WGS84 coordinates (`lat`, `lon`, and `[[lat, lon], ...]` geometry vectors), avoiding proprietary segment ID resolution.

---

## 1. API Architecture & Conventions

* **Base URL**: `/api/v1/public`
* **Content Type**: `application/json; charset=utf-8`
* **Error Format**: RFC 7807 Problem Details (`application/problem+json`)
* **Authentication**: API Key via Request Header `X-API-Key` (Optional for open data feeds, enforced if rate-limited). Example: `X-API-Key: mda_live_partner_demo_2026`

---

## 2. Standardized Data Models

### Cause Enums (GTFS-Realtime Alignment)
* `SLIDE`: Landslide, mudslide, rockfall
* `FLOOD`: River inundation, flash flooding
* `WEATHER`: Heavy rainfall, storm, low visibility
* `ACCIDENT`: Vehicle collision, overturned freight
* `SECURITY`: Curfew, police blockade, administrative order
* `OTHER`: General roadwork, bridge damage, unclassified

### Effect Enums (GTFS-Realtime Alignment)
* `ROAD_CLOSED`: Complete blockage, no passage
* `PARTIAL_CLOSURE`: One lane operational, single-lane alternating
* `REDUCED_SPEED`: Hazardous conditions, speed limit restriction
* `WEIGHT_RESTRICTION`: Weight/axle limit enforcement
* `NIGHT_CLOSURE`: Restricted hours (e.g., night-only closure)

---

## 3. Endpoints Specification

### A. `GET /api/v1/public/events`
Query active road closures and incidents. Supports spatial bounding box filtering, corridor search (`source` + `destination`), or landmark search (`place`).

#### Query Parameters
| Parameter | Type | Required | Description | Example |
|---|---|---|---|---|
| `bbox` | `string` | No | Bounding box `min_lon,min_lat,max_lon,max_lat` | `83.4,27.4,85.5,28.0` |
| `source` | `string` | No | Route origin city/landmark | `Kathmandu` |
| `destination` | `string` | No | Route destination city/landmark | `Butwal` |
| `place` | `string` | No | Keyword or district search | `Muglin` |
| `cause` | `string` | No | Filter by cause enum | `SLIDE` |

#### Response Schema (`PublicEventsFeedResponse`)
```json
{
  "api_version": "1.0",
  "generated_at": "2026-07-31T12:00:00Z",
  "total_incidents": 1,
  "incidents": [
    {
      "id": "EVT-014",
      "title": "LANDSLIDE — Muglin–Narayanghat road near 15 Kilo",
      "cause": "SLIDE",
      "effect": "ROAD_CLOSED",
      "severity": "CRITICAL",
      "location": {
        "description": "Muglin–Narayanghat road near 15 Kilo",
        "road_name": "Tribhuvan Highway/Prithvi Highway",
        "latitude": 27.8100,
        "longitude": 84.5200,
        "geometry": [
          [27.7100, 85.1100],
          [27.8500, 84.6200],
          [27.7800, 84.4800],
          [27.7000, 84.4300]
        ]
      },
      "validity": {
        "start_time": "2026-07-31T05:02:00Z",
        "end_time": null,
        "expires_in": null,
        "status": "ACTIVE"
      },
      "provenance": {
        "source": "RONB Facebook",
        "confidence": 0.81
      },
      "action_required": {
        "action": "CONTACT",
        "target": "DoR Division Office, Butwal (+977-71-540123)",
        "reason": "no update in 8h, major debris blockage"
      }
    }
  ]
}
```

---

### B. `GET /api/v1/public/events/{event_id}`
Retrieve full detail for a single active event by ID.

#### Parameters
* `event_id` (Path, required): Unique event identifier e.g., `EVT-014` or `SEG-a39850662d`.

#### Response
Returns single `PublicEventResponse` object matching the incident schema above. If not found, returns RFC 7807 problem details with HTTP status 404.

---

## 4. RFC 7807 Error Handling

When an error occurs, the API returns `application/problem+json`:

```json
{
  "type": "https://margadarshan.gov.np/errors/not-found",
  "title": "Event Not Found",
  "status": 404,
  "detail": "No active disruption event found with ID 'EVT-999'.",
  "instance": "/api/v1/public/events/EVT-999"
}
```

---

## 5. Partner Integration Guide

> **Partner Integration Guide (Google Maps / NAXA / Pathao / Waze Engineers)**
> 
> To integrate Margadarshan real-time road closure intelligence into your routing engine, call `GET /api/v1/public/events` prior to route calculation or periodically poll the endpoint. If your routing engine operates within a specific geographical bounding box (e.g. Kathmandu-Pokhara corridor), pass `?bbox=min_lon,min_lat,max_lon,max_lat`. Alternatively, query `?source=Kathmandu&destination=Butwal` to receive all disruption incidents currently impacting that corridor. Each incident in the `incidents` array returns explicit WGS84 `geometry` coordinates (`[[lat, lon], ...]`), GTFS-RT compatible `cause` (`SLIDE`, `FLOOD`, `ACCIDENT`) and `effect` (`ROAD_CLOSED`, `PARTIAL_CLOSURE`) enums, and a temporal `validity` window. Use these polyline geometries to apply temporary edge weight penalties or segment blockages in your own routing graph without needing to resolve internal map graph IDs.
