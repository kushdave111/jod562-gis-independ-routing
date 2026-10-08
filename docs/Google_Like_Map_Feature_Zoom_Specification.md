**MAP — Google-Like Map Feature & Zoom-Level Specification**

_GIS / Navigation Platform | India-Wide Map Architecture_

Purpose: Define practical feature visibility and label rules for a Google-like navigation map. These are implementation recommendations for MAP, not a claim that Google publishes an exact universal zoom threshold for every individual feature.

# 1\. Zoom-Level Overview

| **Zoom** | **Approx. View**       | **Primary Features**                                              |
| -------- | ---------------------- | ----------------------------------------------------------------- |
| Z0–1     | World                  | Countries, oceans                                                 |
| Z2–3     | World / large region   | Countries, major seas/oceans                                      |
| Z4–5     | Country / large region | Country names, major cities, major boundaries                     |
| Z6       | State / large region   | State boundaries, major cities, major highways                    |
| Z7–8     | State / region         | Districts, major cities, highways, major rivers                   |
| Z9       | District / large city  | Cities, towns, highways, major roads, water bodies                |
| Z10      | City                   | City boundaries, major roads, arterial roads, major POIs          |
| Z11      | City                   | Arterials, important streets, locality names, major POIs          |
| Z12      | Large city             | Streets, localities, transit, hospitals, schools, businesses      |
| Z13      | City / locality        | More streets, road names, POIs, parks, commercial areas           |
| Z14      | Neighborhood           | Local roads, road names, POIs, building footprints in dense areas |
| Z15      | Neighborhood           | Detailed road network, POIs, addresses/localities                 |
| Z16      | Local area             | Important roads, detailed POIs, building footprints               |
| Z17      | Street                 | Buildings, detailed roads, lanes/markings where available         |
| Z18      | Street / block         | Building footprints, businesses, entrances, detailed roads        |
| Z19      | Block                  | Individual buildings, businesses, addresses, parking              |
| Z20      | Building               | Building entrances, detailed road/building information            |
| Z21      | Building / parcel      | Maximum road, building and address detail                         |
| Z22      | Very close             | Highest-detail map data                                           |

# 2\. Administrative Boundaries

| **Feature**                      | **Recommended Start Zoom** |
| -------------------------------- | -------------------------- |
| Country boundary / name          | Z0                         |
| State / province boundary / name | Z5                         |
| District boundary / name         | Z8                         |
| Taluka / Tehsil                  | Z10                        |
| City boundary / name             | Z8–10                      |
| Ward boundary / name             | Z12                        |
| Locality                         | Z11                        |
| Neighborhood                     | Z12                        |

# 3\. Road Network

| **Road Feature**   | **Start Zoom** |
| ------------------ | -------------- |
| National Highway   | Z4             |
| Expressway         | Z4             |
| State Highway      | Z6             |
| Major arterial     | Z7             |
| District road      | Z8             |
| Primary road       | Z9             |
| Secondary road     | Z10            |
| Collector road     | Z11            |
| Local road         | Z12            |
| Residential street | Z13            |
| Service road       | Z14            |
| Alley / lane       | Z16            |
| Private road       | Z16            |
| Parking road       | Z17            |

# 4\. Road Labels

| **Label**                      | **Start Zoom** |
| ------------------------------ | -------------- |
| National Highway / road shield | Z6             |
| State Highway                  | Z7             |
| Major arterial                 | Z9             |
| Primary road                   | Z10            |
| Secondary road                 | Z11            |
| Local road                     | Z13            |
| Small lane                     | Z15–16         |

Implementation note: Use label priority and collision detection. Do not render every road name at low zoom levels.

# 5\. Navigation & Road Infrastructure

| **Feature**            | **Start Zoom** |
| ---------------------- | -------------- |
| Road centerline        | Z10+           |
| Road classification    | Z10+           |
| One-way arrows         | Z13+           |
| Turn restrictions      | Z14+           |
| U-turn restrictions    | Z14+           |
| Speed limit            | Z14+           |
| Toll road indicator    | Z12+           |
| Road shields           | Z10+           |
| Lane geometry          | Z16+           |
| Lane markings          | Z17+           |
| Divider / median       | Z16+           |
| Road islands           | Z16+           |
| Slip roads             | Z15+           |
| Service roads          | Z15+           |
| Pedestrian crossing    | Z16+           |
| Traffic signal         | Z15+           |
| Speed breaker          | Z16+           |
| Stop sign              | Z16+           |
| Roundabout detail      | Z14+           |
| Road barriers          | Z17+           |
| Access gates           | Z17+           |
| Bridge / tunnel detail | Z14–16         |

# 6\. Buildings & Addresses

| **Feature**               | **Start Zoom** |
| ------------------------- | -------------- |
| Major landmark building   | Z12            |
| Large commercial building | Z14            |
| Building footprint        | Z16–17         |
| Individual building       | Z17            |
| Building name             | Z17            |
| Building number           | Z18–19         |
| Building entrance         | Z19            |
| Door / entrance POI       | Z19–20         |
| Exact delivery point      | Z19–20         |

# 7\. Points of Interest (POIs)

| **POI**                | **Start Zoom** |
| ---------------------- | -------------- |
| Airport                | Z6             |
| Railway station        | Z8             |
| Major hospital         | Z9             |
| University             | Z9             |
| Stadium                | Z9             |
| Major mall             | Z10            |
| Tourist attraction     | Z9             |
| Major place of worship | Z9–10          |
| Government office      | Z10            |
| Hospital               | Z11            |
| School / college       | Z11            |
| Hotel                  | Z11            |
| Petrol pump            | Z11            |
| Restaurant             | Z12            |
| Pharmacy               | Z12            |
| Bank                   | Z12            |
| Supermarket            | Z12            |
| ATM                    | Z13            |
| Cafe                   | Z13            |
| Grocery                | Z14            |
| Salon / gym            | Z14            |
| Local business         | Z14–15         |

# 8\. Food-Delivery Specific Layers

| **Feature**                 | **Start Zoom** |
| --------------------------- | -------------- |
| Restaurant cluster          | Z11            |
| Restaurant category cluster | Z12            |
| Individual restaurant       | Z13            |
| Restaurant name             | Z14            |
| Restaurant logo / icon      | Z14            |
| Open / closed status        | Z14+           |
| Delivery zone               | Z14+           |
| Delivery fee indicator      | Z15+           |
| Pickup point                | Z16+           |
| Restaurant entrance         | Z17+           |
| Kitchen / cloud kitchen     | Z15+           |

Recommended clustering behavior: At lower zooms, aggregate restaurants into clusters; as the user zooms in, transition from clusters to categories and then individual businesses.

# 9\. Public Transport

| **Feature**                   | **Start Zoom** |
| ----------------------------- | -------------- |
| International / major airport | Z6             |
| Airport terminal              | Z14            |
| Railway station               | Z8             |
| Station building              | Z14            |
| Railway platform              | Z18            |
| Metro line                    | Z8             |
| Metro station                 | Z10            |
| Bus terminal                  | Z10            |
| Bus stop                      | Z14            |
| Bus stop name                 | Z15            |
| Parking                       | Z15            |
| EV charging                   | Z14            |
| Taxi stand                    | Z15            |

# 10\. Water & Natural Features

| **Feature**   | **Start Zoom** |
| ------------- | -------------- |
| Ocean / sea   | Z0             |
| Large lake    | Z3             |
| Major river   | Z5             |
| River name    | Z7             |
| Reservoir     | Z8             |
| Canal         | Z11            |
| Small river   | Z12            |
| Stream / pond | Z14            |
| Park          | Z10            |
| Forest        | Z7             |
| Wetland       | Z8             |
| Beach         | Z9             |

# 11\. Traffic & Dynamic Navigation Overlay

| **Feature**         | **Start Zoom** |
| ------------------- | -------------- |
| Traffic congestion  | Z10+           |
| Accident            | Z12+           |
| Road closure        | Z11+           |
| Construction        | Z11+           |
| Traffic signal      | Z14+           |
| Speed camera        | Z14+           |
| Police / checkpoint | Z14+           |
| Speed breaker       | Z15+           |
| Road hazard         | Z14+           |
| Flooded road        | Z12+           |
| Temporary closure   | Z11+           |

Architecture recommendation: Keep traffic, incidents, closures and other frequently changing information as dynamic overlay tiles/services rather than embedding them permanently into the base map.

# 12\. Address Visibility

| **Address Component**   | **Start Zoom** |
| ----------------------- | -------------- |
| City                    | Z8             |
| Locality                | Z11            |
| Neighborhood            | Z12            |
| Street                  | Z13            |
| Road name               | Z13            |
| Building                | Z17            |
| House / building number | Z18            |
| Entrance                | Z19            |
| Exact delivery point    | Z19–20         |

For delivery routing, avoid relying only on the building centroid. Recommended chain: Customer coordinate → nearest routable road → building → entrance → delivery point.

# 13\. MAP Cartographic Levels

| **Level**         | **Zoom Range** | **Map Purpose**                            |
| ----------------- | -------------- | ------------------------------------------ |
| L0 — World        | Z0–3           | Country/world context                      |
| L1 — National     | Z4–6           | States and major highways                  |
| L2 — Regional     | Z7–9           | Districts, cities and regional roads       |
| L3 — City         | Z10–12         | City, major roads and major POIs           |
| L4 — Urban        | Z13–14         | Localities, streets and POIs               |
| L5 — Neighborhood | Z15–16         | Detailed streets and businesses            |
| L6 — Street       | Z17–18         | Buildings and detailed road infrastructure |
| L7 — Property     | Z19–22         | Addresses, entrances and highest detail    |

# 14\. Priority Layer Inventory for MAP

1. Country, State, District, Taluka, City, Ward, Locality
2. Water bodies, rivers, parks, forests and land cover
3. Expressways, NH, SH, MDR, primary, secondary and local roads
4. Service roads, alleys, private roads and parking roads
5. One-way direction, road names and road shields
6. Speed limits, lane information and lane markings
7. Dividers, medians, bridges, tunnels and slip roads
8. Turn restrictions and U-turn restrictions
9. Traffic signals, speed breakers, crossings and stop signs
10. Traffic, incidents, road closures, construction and hazards
11. Building footprints, building types and building names
12. Building numbers, address points and entrances
13. Restaurants, hotels, hospitals, schools, banks, ATMs and petrol pumps
14. Grocery, retail, cafes, salons, gyms and local businesses
15. Airports, railways, metro, bus stops, parking and EV charging
16. Restaurant clusters, delivery zones and pickup points

# 15\. Technical Implementation Recommendation

The zoom specification should be implemented as a formal Layer Visibility Matrix rather than hard-coded independently in every client. The matrix should contain:

- Layer name
- Database / PostGIS table
- Geometry type
- Minimum zoom
- Maximum zoom
- Label minimum zoom
- Label maximum zoom
- Feature priority
- Label priority
- Clustering rule
- Tile layer / vector source
- General-map vs navigation-overlay classification

Recommended pipeline: PostGIS → Tegola / vector tile service → TileJSON / MVT → MapLibre / Flutter. Use generalized geometries at lower zooms and progressively detailed geometries at higher zooms.

# 16\. Important Note on Google Comparison

This document is a Google-like cartographic specification for MAP. Google Maps does not provide a single public, universal table that guarantees every feature appears at exactly one zoom level. Actual visibility can vary by geography, data density, screen size, styling and map updates. Therefore, the values above should be treated as engineering defaults and tuned during rendering and UX testing.
