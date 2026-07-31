# Public API Standards Research & Architecture Specification

## Executive Overview
External navigation and mapping systems (such as Google Maps, Waze, Pathao, and NAXA) require standardized, map-agnostic data exchange interfaces to ingest third-party road disruption data. Margadarshan's internal API relies on proprietary internal `segment_id` keys (e.g., `SEG-a39850662d`) tied to an internal OpenStreetMap graph. External partners cannot ingest internal graph identifiers without executing complex map-matching against local graphs.

This document evaluates industry standards for traffic disruption exchange and outlines a lightweight, standardized public API recommendation.

---

## 1. Industry Standards Analysis

### A. Waze CIFS (Closure and Incident Feed Specification)
* **Purpose**: JSON feed standard developed by Waze / Google for municipal DOTs, highway authorities, and emergency services to publish road closures, construction, and traffic incidents.
* **Key Strengths**: Extremely simple JSON schema, widely adopted by mapping companies, uses native WGS84 coordinates (`polyline` / `point`), native support for closure directionality (`BOTH_DIRECTIONS`, `ONE_WAY`) and schedule validity windows.
* **Borrowable Concepts**: Overall JSON envelope structure (`incidents` array), `location` geometry representation (WGS84 lat/lon array string or coordinate list), `schedule` (`start_time`, `end_time`), `description`, and `creation_time`.

### B. DATEX II (CEN/TS 16157)
* **Purpose**: European standard for technical data exchange between Traffic Management Centers (TMCs), road operators, and service providers.
* **Key Strengths**: Rigorous domain vocabulary for traffic disruptions, cause/effect modeling, validity status management (`active`, `suspended`, `cancelled`), and versioned situation updates.
* **Drawbacks for Hackathon Scope**: XML/SOAP origins, extremely verbose UML/JSON bindings, heavy overhead.
* **Borrowable Concepts**: Vocabulary for validity periods (`validity_status`, `overall_start_time`, `overall_end_time`), versioning timestamps, and structured severity classifications (`MAJOR`, `MODERATE`, `MINOR`).

### C. GTFS-Realtime Service Alerts (Google Open Standard)
* **Purpose**: Google's real-time transit and mobility alert specification.
* **Key Strengths**: Strong, typed enums for disruption causes (`SLIDE`, `FLOOD`, `WEATHER`, `ACCIDENT`, `POLICE_ACTIVITY`) and effects (`NO_SERVICE`, `DETOUR`, `MODIFIED_SERVICE`, `ADDITIONAL_SERVICE`). Structure for `active_period` and `informed_entity`.
* **Borrowable Concepts**: Harmonized `cause` and `effect` enum taxonomies mapped directly from Margadarshan's internal `event_type` classification (`LANDSLIDE` → Cause: `SLIDE`, Effect: `ROAD_CLOSED`).

### D. OpenLR (Open Location Referencing)
* **Purpose**: Open, map-agnostic location referencing method developed by TomTom to describe locations on digital maps without requiring both parties to share identical network graph topologies.
* **Key Strengths**: Solves map mismatch by transmitting line locations as ordered pairs of geocoordinates with bearing, functional road class, and distance to next point.
* **Drawbacks for Hackathon Scope**: Full binary encoding or XML OpenLR parsing requires heavy decoding libraries.
* **Borrowable Concepts**: Explicit WGS84 bounding box queries (`bbox=min_lon,min_lat,max_lon,max_lat`) and standard polyline/point geometry fallback so integrators map directly to their own spatial indices.

### E. Modern REST & OpenAPI Best Practices
* **Versioned Base Paths**: Separate public API (`/api/v1/public/...`) from internal frontend endpoints (`/api/...`).
* **RFC 7807 Problem Details**: Standardized JSON error response format (`type`, `title`, `status`, `detail`, `instance`).
* **Authentication**: Simple API key authorization header (`X-API-Key`) for rate limiting and partner attribution.

---

## 2. Recommendation & Architecture Decision

For Margadarshan's public API surface, we adopt a **CIFS-Inspired Incident Envelope with GTFS-RT Cause/Effect Taxonomy and WGS84 Geometries**:

1. **Map-Agnostic Spatial References**: Events return explicit `geometry` (LineString or Point coordinates in `[lat, lon]` pairs) and human-readable `road_name` / `location_description`. No partner is required to know Margadarshan's internal `segment_id`.
2. **Standardized Enums**: Internal `event_type` values (`LANDSLIDE`, `FLOOD`, `HEAVY_RAIN`, `ACCIDENT`, `CURFEW`) are mapped to standard `cause` and `effect` fields.
3. **Spatial & Route Filtering**: Public queries support bounding box filtering (`bbox=min_lon,min_lat,max_lon,max_lat`), origin-destination corridor queries (`source` + `destination`), and text search (`place`).
4. **RFC 7807 Errors & OpenAPI 3.x**: Fully typed Pydantic models generating structured OpenAPI documentation at `/docs`.
