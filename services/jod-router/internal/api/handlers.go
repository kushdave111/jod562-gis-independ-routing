package api

import (
	"encoding/json"
	"fmt"
	"math"
	"net/http"
	"sort"
	"strconv"
	"strings"

	"jod-router/internal/graph"
	"jod-router/internal/index"
	"jod-router/internal/routing"
)

// Server encapsulates the HTTP routing API
type Server struct {
	graph   *graph.Graph
	spatial *index.SpatialIndex
}

// NewServer creates a new API Server instance
func NewServer(g *graph.Graph, s *index.SpatialIndex) *Server {
	return &Server{
		graph:   g,
		spatial: s,
	}
}

// RegisterRoutes registers endpoints on an http.ServeMux
func (s *Server) RegisterRoutes(mux *http.ServeMux) {
	mux.HandleFunc("GET /health", s.handleHealth)
	mux.HandleFunc("GET /status", s.handleHealth)

	// OSRM & VROOM Core Routing APIs
	mux.HandleFunc("GET /route/v1/{profile}/{coords...}", s.handleRoute)
	mux.HandleFunc("GET /table/v1/{profile}/{coords...}", s.handleTableGET)
	mux.HandleFunc("POST /table/v1/{profile}", s.handleTablePOST)
	mux.HandleFunc("POST /route/v1/matrix", s.handleTablePOST)
	mux.HandleFunc("GET /nearest/v1/{profile}/{coords...}", s.handleNearest)
}

func (s *Server) handleHealth(w http.ResponseWriter, r *http.Request) {
	w.Header().Set("Content-Type", "application/json")
	json.NewEncoder(w).Encode(map[string]any{
		"status":      "online",
		"engine":      "jod-router",
		"version":     "1.0.0",
		"total_nodes": len(s.graph.Nodes),
		"total_edges": len(s.graph.Edges),
	})
}

func (s *Server) handleNearest(w http.ResponseWriter, r *http.Request) {
	coordsStr := r.PathValue("coords")
	coords := parseCoords(coordsStr)

	if len(coords) == 0 {
		http.Error(w, `{"code":"InvalidInput","message":"Coordinate pair required"}`, http.StatusBadRequest)
		return
	}

	snap, ok := s.spatial.SnapToNearestEdge(coords[0], 2000.0)
	if !ok {
		http.Error(w, `{"code":"NoSegment","message":"Could not snap coordinate to road network"}`, http.StatusNotFound)
		return
	}

	edge := s.graph.Edges[snap.EdgeID]
	roadName := edge.RoadName
	if roadName == "" {
		roadName = "Unnamed Road"
	}

	response := map[string]any{
		"code": "Ok",
		"waypoints": []map[string]any{
			{
				"distance": snap.DistanceMeters,
				"name":     roadName,
				"location": []float64{snap.SnappedPoint.Lng, snap.SnappedPoint.Lat},
				"nodes":    []uint32{snap.NearestNodeID},
			},
		},
	}

	w.Header().Set("Content-Type", "application/json")
	json.NewEncoder(w).Encode(response)
}

func (s *Server) handleRoute(w http.ResponseWriter, r *http.Request) {
	profileStr := r.PathValue("profile")
	coordsStr := r.PathValue("coords")

	profile := parseProfile(profileStr)
	coords := parseCoords(coordsStr)

	if len(coords) < 2 {
		http.Error(w, `{"code":"InvalidInput","message":"At least 2 coordinate pairs are required"}`, http.StatusBadRequest)
		return
	}

	withTraffic := r.URL.Query().Get("traffic") != "false"
	avoidTolls := r.URL.Query().Get("avoid_tolls") == "true"
	alternativesParam := r.URL.Query().Get("alternatives")

	algoStr := strings.ToLower(r.URL.Query().Get("algorithm"))
	var algo routing.RoutingAlgorithm
	switch algoStr {
	case "dijkstra", "unidirectional_dijkstra":
		algo = routing.AlgorithmDijkstra
	case "astar", "a_star", "a*":
		algo = routing.AlgorithmAStar
	case "bidirectional_dijkstra", "bi_dijkstra", "":
		algo = routing.AlgorithmBidirectionalDijkstra
	default:
		algo = routing.AlgorithmBidirectionalDijkstra
	}

	// Determine how many route options to generate (default 3 like Google Maps)
	maxRoutes := 3
	if alternativesParam == "false" {
		maxRoutes = 1
	} else if alternativesParam != "" && alternativesParam != "true" {
		if n, err := strconv.Atoi(alternativesParam); err == nil && n > 0 {
			maxRoutes = n + 1
			if maxRoutes > 3 {
				maxRoutes = 3
			}
		}
	}

	// Snap origin and destination candidates with direction & road hierarchy awareness
	directDist := coords[0].DistanceTo(coords[1])
	maxCandidates := 3
	if directDist > 3000.0 {
		maxCandidates = 2 // Intercity trips: candidate 0 & 1 provide optimal road snapping without combinatorial timeouts
	}
	startCandidates := s.spatial.SnapCandidates(coords[0], 2000.0, maxCandidates, true)
	endCandidates := s.spatial.SnapCandidates(coords[1], 2000.0, maxCandidates, false)

	if len(startCandidates) == 0 || len(endCandidates) == 0 {
		http.Error(w, `{"code":"NoSegment","message":"Could not snap coordinates to road network within search radius"}`, http.StatusNotFound)
		return
	}

	var calculatedRoutes []*routing.RouteResult
	var startSnap, endSnap index.SnapResult
	found := false

	// Evaluate candidate pairs to find the optimal arrival & departure
	// Using fast Bidirectional A* (FindRoute) to test candidate viability and cost
	type candidatePair struct {
		startSnap index.SnapResult
		endSnap   index.SnapResult
		cost      float64
		route     *routing.RouteResult
		isIntra   bool
	}

	type pendingPair struct {
		startSnap  index.SnapResult
		endSnap    index.SnapResult
		accessCost float64
	}

	minStartDist := startCandidates[0].DistanceMeters
	startRoadName := strings.ToLower(strings.TrimSpace(s.graph.Edges[startCandidates[0].EdgeID].RoadName))

	minEndDist := endCandidates[0].DistanceMeters
	endRoadName := strings.ToLower(strings.TrimSpace(s.graph.Edges[endCandidates[0].EdgeID].RoadName))

	var validPairs []candidatePair

	var pairsToTest []pendingPair
	for _, sc := range startCandidates {
		scEdge := &s.graph.Edges[sc.EdgeID]
		scRoadName := strings.ToLower(strings.TrimSpace(scEdge.RoadName))

		effectiveStartDist := sc.DistanceMeters
		if scRoadName != "" && scRoadName == startRoadName && sc.DistanceMeters <= 35.0 {
			effectiveStartDist = minStartDist
		}
		startAccessCost := effectiveStartDist
		if effectiveStartDist > 35.0 {
			startAccessCost += (effectiveStartDist - 35.0) * 10.0
		}

		for _, ec := range endCandidates {
			// 1. Direct Intra-Edge Navigation: if origin and destination snap to the same road segment
			if intraRes, ok := tryIntraEdgeRoute(s.graph, sc, ec, profile); ok {
				accessCost := startAccessCost + ec.DistanceMeters
				cost := intraRes.TotalDistanceMeters + accessCost
				durationCostEquiv := intraRes.TotalDurationSeconds * 2.5
				// Prioritize direct on-street corridor travel over leaving the street for circuitous detours
				totalScore := (cost*0.70 + durationCostEquiv*0.30) * 0.40

				validPairs = append(validPairs, candidatePair{
					startSnap: sc,
					endSnap:   ec,
					cost:      totalScore,
					route:     intraRes,
					isIntra:   true,
				})
				continue
			}

			if sc.NearestNodeID == ec.NearestNodeID {
				continue
			}

			ecEdge := &s.graph.Edges[ec.EdgeID]
			ecRoadName := strings.ToLower(strings.TrimSpace(ecEdge.RoadName))

			effectiveEndDist := ec.DistanceMeters
			if ecRoadName != "" && ecRoadName == endRoadName && ec.DistanceMeters <= 35.0 {
				effectiveEndDist = minEndDist
			}
			endAccessCost := effectiveEndDist
			if effectiveEndDist > 35.0 {
				endAccessCost += (effectiveEndDist - 35.0) * 10.0
			} else if effectiveEndDist > minEndDist+2.0 {
				// Off-road access penalty: strongly prefer direct doorstep access via dedicated driveways/internal roads
				// rather than stopping prematurely on adjacent passing corridors
				endAccessCost += (effectiveEndDist - minEndDist) * 8.0
			}

			pairsToTest = append(pairsToTest, pendingPair{
				startSnap:  sc,
				endSnap:    ec,
				accessCost: startAccessCost + endAccessCost,
			})
		}
	}
	sort.Slice(pairsToTest, func(i, j int) bool {
		return pairsToTest[i].accessCost < pairsToTest[j].accessCost
	})

	for _, p := range pairsToTest {
		primary, ok := routing.FindRouteWithObjectiveAndAlgorithm(
			s.graph,
			p.startSnap.NearestNodeID,
			p.endSnap.NearestNodeID,
			profile,
			withTraffic,
			avoidTolls,
			routing.ObjectiveFastest,
			nil,
			algo,
		)
		if !ok || primary == nil {
			primary, ok = routing.FindRouteWithObjectiveAndAlgorithm(
				s.graph,
				p.startSnap.NearestNodeID,
				p.endSnap.NearestNodeID,
				profile,
				withTraffic,
				avoidTolls,
				routing.ObjectiveShortest,
				nil,
				algo,
			)
			if !ok || primary == nil {
				continue
			}
		}

		// Distance-based candidate scoring with travel efficiency to select the correct carriageway
		// without taking roundabout residential loops
		cost := primary.TotalDistanceMeters + p.accessCost
		durationCostEquiv := primary.TotalDurationSeconds * 2.5
		totalScore := cost*0.70 + durationCostEquiv*0.30

		validPairs = append(validPairs, candidatePair{
			startSnap: p.startSnap,
			endSnap:   p.endSnap,
			cost:      totalScore,
			route:     primary,
			isIntra:   false,
		})
		// For intercity routes (> 3km), once valid routes are found, avoid unnecessary combinatorial searches
		if directDist > 3000.0 && len(validPairs) >= 2 {
			break
		}
	}

	if len(validPairs) > 0 {
		sort.Slice(validPairs, func(i, j int) bool {
			return validPairs[i].cost < validPairs[j].cost
		})

		best := validPairs[0]
		startSnap = best.startSnap
		endSnap = best.endSnap

		if maxRoutes <= 1 || best.isIntra {
			calculatedRoutes = []*routing.RouteResult{best.route}
			found = true
		} else {
			routes := routing.FindAlternativeRoutesWithAlgorithm(
				s.graph,
				best.startSnap.NearestNodeID,
				best.endSnap.NearestNodeID,
				profile,
				withTraffic,
				avoidTolls,
				maxRoutes,
				algo,
			)
			if len(routes) > 0 {
				calculatedRoutes = routes
				found = true
			} else {
				calculatedRoutes = []*routing.RouteResult{best.route}
				found = true
			}
		}
	}

	if !found {
		if startCandidates[0].NearestNodeID == endCandidates[0].NearestNodeID {
			startSnap = startCandidates[0]
			endSnap = endCandidates[0]
			calculatedRoutes = []*routing.RouteResult{
				{
					TotalDistanceMeters:  0,
					TotalDurationSeconds: 0,
					Geometry:             []graph.Point{startSnap.SnappedPoint},
					Summary:              "At destination",
				},
			}
			found = true
		}
	}

	if !found || len(calculatedRoutes) == 0 {
		http.Error(w, `{"code":"NoRoute","message":"No routable path between coordinates"}`, http.StatusOK)
		return
	}

	// 1. Stitch geometry from Origin pin through the road network to Destination pin
	for _, rRes := range calculatedRoutes {
		stitchCompleteRouteGeometry(coords[0], coords[1], startSnap, endSnap, s.graph, rRes)
	}

	// 2. Filter out alternative routes that are excessively long
	// For short trips (<= 2.5 km), limit detour to min(1.35x, +500m) to discard long winding detours (e.g. Option 3)
	// For longer trips (> 2.5 km), allow up to 1.50x
	if len(calculatedRoutes) > 1 {
		filtered := make([]*routing.RouteResult, 0, len(calculatedRoutes))
		primaryDist := calculatedRoutes[0].TotalDistanceMeters
		filtered = append(filtered, calculatedRoutes[0])

		var maxAllowed float64
		if primaryDist <= 2500.0 {
			maxAllowed = math.Min(primaryDist*1.35, primaryDist+500.0)
		} else {
			maxAllowed = primaryDist * 1.50
		}

		for i := 1; i < len(calculatedRoutes); i++ {
			if calculatedRoutes[i].TotalDistanceMeters <= maxAllowed {
				filtered = append(filtered, calculatedRoutes[i])
			}
		}
		calculatedRoutes = filtered
	}

	routesOutput := make([]map[string]any, 0, len(calculatedRoutes))
	for idx, rRes := range calculatedRoutes {
		summary := rRes.Summary
		// If an alternative route saves time vs primary route due to traffic delays
		if idx > 0 && len(calculatedRoutes) > 0 {
			primaryDur := calculatedRoutes[0].TotalDurationSeconds
			if rRes.TotalDurationSeconds < primaryDur {
				savedSec := primaryDur - rRes.TotalDurationSeconds
				savedMin := int(math.Round(savedSec / 60.0))
				if savedMin >= 1 {
					summary = fmt.Sprintf("%s (%d min faster)", summary, savedMin)
				}
			}
		}

		polyline := EncodePolyline6(rRes.Geometry)
		routesOutput = append(routesOutput, map[string]any{
			"distance":              rRes.TotalDistanceMeters,
			"duration":              rRes.TotalDurationSeconds,
			"traffic_delay_seconds": rRes.TrafficDelaySeconds,
			"geometry":              polyline,
			"summary":               summary,
			"weight_name":           "routability",
			"weight":                rRes.TotalDurationSeconds,
			"legs": []map[string]any{
				{
					"distance":              rRes.TotalDistanceMeters,
					"duration":              rRes.TotalDurationSeconds,
					"traffic_delay_seconds": rRes.TrafficDelaySeconds,
					"summary":               summary,
					"steps":                 rRes.Steps,
				},
			},
		})
	}

	response := map[string]any{
		"code":      "Ok",
		"algorithm": string(algo),
		"routes":    routesOutput,
		"waypoints": []map[string]any{
			{
				"hint":     "",
				"distance": startSnap.DistanceMeters,
				"name":     s.graph.Edges[startSnap.EdgeID].RoadName,
				"location": []float64{startSnap.SnappedPoint.Lng, startSnap.SnappedPoint.Lat},
			},
			{
				"hint":     "",
				"distance": endSnap.DistanceMeters,
				"name":     s.graph.Edges[endSnap.EdgeID].RoadName,
				"location": []float64{endSnap.SnappedPoint.Lng, endSnap.SnappedPoint.Lat},
			},
		},
	}

	w.Header().Set("Content-Type", "application/json")
	json.NewEncoder(w).Encode(response)
}

// handleTableGET handles OSRM standard GET /table/v1/{profile}/{coords}?sources=...&destinations=...
func (s *Server) handleTableGET(w http.ResponseWriter, r *http.Request) {
	profileStr := r.PathValue("profile")
	coordsStr := r.PathValue("coords")

	profile := parseProfile(profileStr)
	allCoords := parseCoords(coordsStr)

	if len(allCoords) == 0 {
		http.Error(w, `{"code":"InvalidInput","message":"Coordinates parameter required"}`, http.StatusBadRequest)
		return
	}

	sourcesQuery := r.URL.Query().Get("sources")
	destQuery := r.URL.Query().Get("destinations")

	var sourceIndices []int
	var destIndices []int

	if sourcesQuery != "" && sourcesQuery != "all" {
		sourceIndices = parseIndices(sourcesQuery, len(allCoords))
	} else {
		for i := range allCoords {
			sourceIndices = append(sourceIndices, i)
		}
	}

	if destQuery != "" && destQuery != "all" {
		destIndices = parseIndices(destQuery, len(allCoords))
	} else {
		for i := range allCoords {
			destIndices = append(destIndices, i)
		}
	}

	sources := make([]graph.Point, len(sourceIndices))
	for i, idx := range sourceIndices {
		sources[i] = allCoords[idx]
	}

	dests := make([]graph.Point, len(destIndices))
	for i, idx := range destIndices {
		dests[i] = allCoords[idx]
	}

	s.executeMatrix(w, sources, dests, profile)
}

// TableRequest defines matrix coordinate input for POST
type TableRequest struct {
	Sources      []graph.Point `json:"sources"`
	Destinations []graph.Point `json:"destinations"`
	Coordinates  []graph.Point `json:"coordinates"` // OSRM alias
}

func (s *Server) handleTablePOST(w http.ResponseWriter, r *http.Request) {
	profileStr := r.PathValue("profile")
	profile := parseProfile(profileStr)

	var req TableRequest
	if err := json.NewDecoder(r.Body).Decode(&req); err != nil {
		http.Error(w, `{"code":"InvalidInput","message":"Malformed JSON request"}`, http.StatusBadRequest)
		return
	}

	sources := req.Sources
	dests := req.Destinations
	if len(sources) == 0 && len(req.Coordinates) > 0 {
		sources = req.Coordinates
	}
	if len(dests) == 0 && len(req.Coordinates) > 0 {
		dests = req.Coordinates
	}

	s.executeMatrix(w, sources, dests, profile)
}

func (s *Server) executeMatrix(
	w http.ResponseWriter,
	sources []graph.Point,
	dests []graph.Point,
	profile routing.VehicleProfile,
) {
	sourceNodeIDs := make([]uint32, len(sources))
	for i, src := range sources {
		if snap, ok := s.spatial.SnapToNearestEdge(src, 2000.0); ok {
			sourceNodeIDs[i] = snap.NearestNodeID
		}
	}

	destNodeIDs := make([]uint32, len(dests))
	for j, dst := range dests {
		if snap, ok := s.spatial.SnapToNearestEdge(dst, 2000.0); ok {
			destNodeIDs[j] = snap.NearestNodeID
		}
	}

	res := routing.ComputeMatrix(s.graph, sourceNodeIDs, destNodeIDs, profile, true, false)

	response := map[string]any{
		"code":      "Ok",
		"durations": res.Durations,
		"distances": res.Distances,
	}

	w.Header().Set("Content-Type", "application/json")
	json.NewEncoder(w).Encode(response)
}

func parseIndices(param string, maxLen int) []int {
	parts := strings.Split(param, ";")
	indices := make([]int, 0, len(parts))
	for _, p := range parts {
		if idx, err := strconv.Atoi(strings.TrimSpace(p)); err == nil && idx >= 0 && idx < maxLen {
			indices = append(indices, idx)
		}
	}
	return indices
}

func parseProfile(p string) routing.VehicleProfile {
	switch strings.ToLower(p) {
	case "motorcycle", "bike", "2w":
		return routing.ProfileMotorcycle
	case "truck", "hgv":
		return routing.ProfileTruck
	case "bicycle", "cycle":
		return routing.ProfileBicycle
	case "walk", "pedestrian":
		return routing.ProfileWalk
	default:
		return routing.ProfileCar
	}
}

func parseCoords(str string) []graph.Point {
	parts := strings.Split(str, ";")
	points := make([]graph.Point, 0, len(parts))

	for _, p := range parts {
		pair := strings.Split(strings.TrimSpace(p), ",")
		if len(pair) == 2 {
			lng, err1 := strconv.ParseFloat(pair[0], 64)
			lat, err2 := strconv.ParseFloat(pair[1], 64)
			if err1 == nil && err2 == nil {
				points = append(points, graph.Point{Lat: lat, Lng: lng})
			}
		}
	}
	return points
}

// EncodePolyline6 encodes a coordinate slice to Polyline6 format
func EncodePolyline6(points []graph.Point) string {
	var result strings.Builder
	var lastLat, lastLng int64

	for _, pt := range points {
		lat := int64(pt.Lat * 1e6)
		lng := int64(pt.Lng * 1e6)

		encodeInt(lat-lastLat, &result)
		encodeInt(lng-lastLng, &result)

		lastLat = lat
		lastLng = lng
	}

	return result.String()
}

func encodeInt(val int64, b *strings.Builder) {
	sVal := val << 1
	if val < 0 {
		sVal = ^sVal
	}

	for sVal >= 0x20 {
		b.WriteByte(byte((sVal & 0x1f) | 0x20 + 63))
		sVal >>= 5
	}
	b.WriteByte(byte(sVal + 63))
}

// findNearestSegmentIdx finds the index of the segment in geom closest to pt
func findNearestSegmentIdx(pt graph.Point, geom []graph.Point) int {
	bestIdx := 0
	bestDist := math.MaxFloat64
	for i := 0; i < len(geom)-1; i++ {
		p1 := geom[i]
		p2 := geom[i+1]
		dx := p2.Lng - p1.Lng
		dy := p2.Lat - p1.Lat
		lengthSq := dx*dx + dy*dy
		proj := p1
		if lengthSq > 0 {
			t := ((pt.Lng-p1.Lng)*dx + (pt.Lat-p1.Lat)*dy) / lengthSq
			if t > 1.0 {
				t = 1.0
			} else if t < 0.0 {
				t = 0.0
			}
			proj = graph.Point{Lng: p1.Lng + t*dx, Lat: p1.Lat + t*dy}
		}
		d := pt.DistanceTo(proj)
		if d < bestDist {
			bestDist = d
			bestIdx = i
		}
	}
	return bestIdx
}

// sliceEdgeGeometry extracts the points along an edge geometry between two snapped points
func sliceEdgeGeometry(edge *graph.Edge, pStart, pEnd graph.Point) ([]graph.Point, float64, bool) {
	if len(edge.Geometry) < 2 {
		return []graph.Point{pStart, pEnd}, pStart.DistanceTo(pEnd), true
	}

	var sIdx, eIdx int
	var sFrac, eFrac float64
	sBestDist := math.MaxFloat64
	eBestDist := math.MaxFloat64

	for i := 0; i < len(edge.Geometry)-1; i++ {
		p1 := edge.Geometry[i]
		p2 := edge.Geometry[i+1]

		dx := p2.Lng - p1.Lng
		dy := p2.Lat - p1.Lat
		lSq := dx*dx + dy*dy

		var tS float64
		if lSq > 0 {
			tS = ((pStart.Lng-p1.Lng)*dx + (pStart.Lat-p1.Lat)*dy) / lSq
			if tS < 0 {
				tS = 0
			} else if tS > 1 {
				tS = 1
			}
		}
		projS := graph.Point{Lng: p1.Lng + tS*dx, Lat: p1.Lat + tS*dy}
		if d := pStart.DistanceTo(projS); d < sBestDist {
			sBestDist = d
			sIdx = i
			sFrac = float64(i) + tS
		}

		var tE float64
		if lSq > 0 {
			tE = ((pEnd.Lng-p1.Lng)*dx + (pEnd.Lat-p1.Lat)*dy) / lSq
			if tE < 0 {
				tE = 0
			} else if tE > 1 {
				tE = 1
			}
		}
		projE := graph.Point{Lng: p1.Lng + tE*dx, Lat: p1.Lat + tE*dy}
		if d := pEnd.DistanceTo(projE); d < eBestDist {
			eBestDist = d
			eIdx = i
			eFrac = float64(i) + tE
		}
	}

	if sFrac <= eFrac {
		pts := []graph.Point{pStart}
		var dist float64
		prev := pStart
		if sIdx < eIdx {
			for i := sIdx + 1; i <= eIdx; i++ {
				pt := edge.Geometry[i]
				dist += prev.DistanceTo(pt)
				pts = append(pts, pt)
				prev = pt
			}
		}
		dist += prev.DistanceTo(pEnd)
		pts = append(pts, pEnd)
		return pts, dist, true
	}

	if edge.OneWay != 0 {
		return nil, 0, false
	}

	pts := []graph.Point{pStart}
	var dist float64
	prev := pStart
	if sIdx > eIdx {
		for i := sIdx; i > eIdx; i-- {
			pt := edge.Geometry[i]
			dist += prev.DistanceTo(pt)
			pts = append(pts, pt)
			prev = pt
		}
	}
	dist += prev.DistanceTo(pEnd)
	pts = append(pts, pEnd)
	return pts, dist, true
}

// tryIntraEdgeRoute checks if origin and destination snap to the same physical road segment
// and computes direct, sub-millisecond on-road routing along the road geometry.
func tryIntraEdgeRoute(g *graph.Graph, sc, ec index.SnapResult, profile routing.VehicleProfile) (*routing.RouteResult, bool) {
	scEdge := &g.Edges[sc.EdgeID]
	ecEdge := &g.Edges[ec.EdgeID]

	isSame := (sc.EdgeID == ec.EdgeID) ||
		(scEdge.FromNode == ecEdge.ToNode && scEdge.ToNode == ecEdge.FromNode) ||
		(scEdge.FromNode == ecEdge.FromNode && scEdge.ToNode == ecEdge.ToNode)

	if !isSame {
		return nil, false
	}

	pts, dist, ok := sliceEdgeGeometry(scEdge, sc.SnappedPoint, ec.SnappedPoint)
	chosenEdge := scEdge
	if !ok {
		pts, dist, ok = sliceEdgeGeometry(ecEdge, sc.SnappedPoint, ec.SnappedPoint)
		chosenEdge = ecEdge
	}
	if !ok && int(scEdge.ToNode) < len(g.AdjForward) {
		for _, edgeIdx := range g.AdjForward[scEdge.ToNode] {
			e := &g.Edges[edgeIdx]
			if e.ToNode == scEdge.FromNode {
				pts, dist, ok = sliceEdgeGeometry(e, sc.SnappedPoint, ec.SnappedPoint)
				if ok {
					chosenEdge = e
					break
				}
			}
		}
	}
	if !ok && int(scEdge.FromNode) < len(g.AdjForward) {
		for _, edgeIdx := range g.AdjForward[scEdge.FromNode] {
			e := &g.Edges[edgeIdx]
			if e.ToNode == scEdge.ToNode && e.ID != scEdge.ID {
				pts, dist, ok = sliceEdgeGeometry(e, sc.SnappedPoint, ec.SnappedPoint)
				if ok {
					chosenEdge = e
					break
				}
			}
		}
	}

	if !ok || len(pts) < 2 {
		return nil, false
	}

	var speedKmh float64
	switch profile {
	case routing.ProfileMotorcycle:
		speedKmh = float64(chosenEdge.SpeedMotorcycle)
	case routing.ProfileTruck:
		speedKmh = float64(chosenEdge.SpeedHGV)
	case routing.ProfileBicycle:
		speedKmh = float64(chosenEdge.SpeedBicycle)
	case routing.ProfileWalk:
		speedKmh = float64(chosenEdge.SpeedWalk)
	default:
		speedKmh = float64(chosenEdge.SpeedCar)
	}
	if speedKmh <= 0 {
		speedKmh = 30.0
	}
	speedMps := speedKmh * 1000.0 / 3600.0
	durSec := dist / speedMps

	bearing := routing.CalculateBearing(pts[0], pts[1])
	roadName := chosenEdge.RoadName
	if roadName == "" {
		roadName = "Unnamed Road"
	}

	steps := []routing.RouteLegStep{
		{
			Instruction:     "Depart on " + roadName,
			RoadName:        roadName,
			RoadID:          chosenEdge.RoadID,
			DistanceMeters:  math.Round(dist*10) / 10,
			DurationSeconds: math.Round(durSec*10) / 10,
			Weight:          math.Round(durSec*10) / 10,
			Maneuver: routing.StepManeuver{
				Type:          "depart",
				BearingBefore: 0,
				BearingAfter:  math.Round(bearing),
				Location:      [2]float64{pts[0].Lng, pts[0].Lat},
			},
		},
		{
			Instruction:     "Arrive at your destination",
			RoadName:        "",
			DistanceMeters:  0,
			DurationSeconds: 0,
			Weight:          0,
			Maneuver: routing.StepManeuver{
				Type:          "arrive",
				BearingBefore: math.Round(bearing),
				BearingAfter:  0,
				Location:      [2]float64{pts[len(pts)-1].Lng, pts[len(pts)-1].Lat},
			},
		},
	}

	return &routing.RouteResult{
		TotalDistanceMeters:  math.Round(dist*10) / 10,
		TotalDurationSeconds: math.Round(durSec*10) / 10,
		Geometry:             pts,
		Summary:              "via " + roadName,
		Steps:                steps,
	}, true
}

// stitchCompleteRouteGeometry connects the route seamlessly from the Origin pin,
// along the road network up to the snapped destination point, and straight into the Destination pin.
func stitchCompleteRouteGeometry(
	origPt, destPt graph.Point,
	startSnap, endSnap index.SnapResult,
	g *graph.Graph,
	rRes *routing.RouteResult,
) {
	if len(rRes.Geometry) == 0 {
		rRes.Geometry = []graph.Point{origPt, startSnap.SnappedPoint, endSnap.SnappedPoint, destPt}
		return
	}

	completeGeom := make([]graph.Point, 0, len(rRes.Geometry)+16)

	// 1. Origin Pin -> Snapped Start Point (Perpendicular to street)
	completeGeom = append(completeGeom, origPt)
	if origPt.DistanceTo(startSnap.SnappedPoint) > 1.0 {
		completeGeom = append(completeGeom, startSnap.SnappedPoint)
	}

	// 2. Trace Start Road Centerline Curve: from startSnap.SnappedPoint to rRes.Geometry[0]
	firstJunctionPt := rRes.Geometry[0]
	var startEdgeDist float64
	var startEdgeIntermediates []graph.Point

	if startSnap.SnappedPoint.DistanceTo(firstJunctionPt) > 2.0 {
		startEdge := &g.Edges[startSnap.EdgeID]
		if len(startEdge.Geometry) >= 2 {
			segIdx := findNearestSegmentIdx(startSnap.SnappedPoint, startEdge.Geometry)
			toNodePt := startEdge.Geometry[len(startEdge.Geometry)-1]
			fromNodePt := startEdge.Geometry[0]

			if firstJunctionPt.DistanceTo(toNodePt) <= firstJunctionPt.DistanceTo(fromNodePt) {
				// Moving forward along edge towards ToNode
				prevPt := startSnap.SnappedPoint
				for i := segIdx + 1; i < len(startEdge.Geometry); i++ {
					pt := startEdge.Geometry[i]
					startEdgeDist += prevPt.DistanceTo(pt)
					prevPt = pt
					startEdgeIntermediates = append(startEdgeIntermediates, pt)
				}
			} else {
				// Moving backward along edge towards FromNode
				prevPt := startSnap.SnappedPoint
				for i := segIdx; i >= 0; i-- {
					pt := startEdge.Geometry[i]
					startEdgeDist += prevPt.DistanceTo(pt)
					prevPt = pt
					startEdgeIntermediates = append(startEdgeIntermediates, pt)
				}
			}
		}
	}

	if len(startEdgeIntermediates) > 0 {
		completeGeom = append(completeGeom, startEdgeIntermediates...)
		// Skip first junction point from rRes.Geometry if already included
		if len(rRes.Geometry) > 1 {
			completeGeom = append(completeGeom, rRes.Geometry[1:]...)
		}
	} else {
		// Avoid duplicate start point if completeGeom already has startSnap
		if len(completeGeom) > 0 && len(rRes.Geometry) > 0 &&
			completeGeom[len(completeGeom)-1].DistanceTo(rRes.Geometry[0]) <= 1.5 {
			if len(rRes.Geometry) > 1 {
				completeGeom = append(completeGeom, rRes.Geometry[1:]...)
			}
		} else {
			completeGeom = append(completeGeom, rRes.Geometry...)
		}
	}

	// Prepend departure step for the start road if distance is meaningful
	startEdge := &g.Edges[startSnap.EdgeID]
	if startEdgeDist > 5.0 && startEdge.RoadName != "" && startEdge.RoadName != "Unnamed Road" {
		bearingPt := firstJunctionPt
		if len(startEdgeIntermediates) > 0 {
			bearingPt = startEdgeIntermediates[0]
		}
		bearing := routing.CalculateBearing(startSnap.SnappedPoint, bearingPt)

		// If existing first step was a depart on the next road, turn it into a turn maneuver
		if len(rRes.Steps) > 0 && rRes.Steps[0].Maneuver.Type == "depart" {
			rRes.Steps[0].Maneuver.Type = "turn"
			if rRes.Steps[0].Maneuver.Modifier == "" {
				rRes.Steps[0].Maneuver.Modifier = "right"
			}
			rRes.Steps[0].Instruction = fmt.Sprintf("Turn %s onto %s", rRes.Steps[0].Maneuver.Modifier, rRes.Steps[0].RoadName)
		}

		departStep := routing.RouteLegStep{
			Instruction:     "Depart on " + startEdge.RoadName,
			RoadName:        startEdge.RoadName,
			RoadID:          startEdge.RoadID,
			DistanceMeters:  math.Round(startEdgeDist*10) / 10,
			DurationSeconds: math.Round((startEdgeDist / 4.16)*10) / 10,
			Weight:          math.Round((startEdgeDist / 4.16)*10) / 10,
			Maneuver: routing.StepManeuver{
				Type:          "depart",
				BearingBefore: 0,
				BearingAfter:  math.Round(bearing),
				Location:      [2]float64{startSnap.SnappedPoint.Lng, startSnap.SnappedPoint.Lat},
			},
		}
		rRes.Steps = append([]routing.RouteLegStep{departStep}, rRes.Steps...)
	}

	// 3. Destination Snapped Point Connection
	lastPt := completeGeom[len(completeGeom)-1]
	var endEdgeDist float64
	if lastPt.DistanceTo(endSnap.SnappedPoint) > 2.0 {
		endEdge := &g.Edges[endSnap.EdgeID]
		if len(endEdge.Geometry) >= 2 {
			segIdx := findNearestSegmentIdx(endSnap.SnappedPoint, endEdge.Geometry)
			toNodePt := endEdge.Geometry[len(endEdge.Geometry)-1]
			fromNodePt := endEdge.Geometry[0]

			prev := lastPt
			if lastPt.DistanceTo(fromNodePt) <= lastPt.DistanceTo(toNodePt) {
				// Moving forward from FromNode towards SnappedPoint
				for i := 0; i <= segIdx; i++ {
					if lastPt.DistanceTo(endEdge.Geometry[i]) > 1.0 {
						endEdgeDist += prev.DistanceTo(endEdge.Geometry[i])
						prev = endEdge.Geometry[i]
						completeGeom = append(completeGeom, endEdge.Geometry[i])
					}
				}
			} else {
				// Moving backward from ToNode towards SnappedPoint
				for i := len(endEdge.Geometry) - 1; i > segIdx; i-- {
					if lastPt.DistanceTo(endEdge.Geometry[i]) > 1.0 {
						endEdgeDist += prev.DistanceTo(endEdge.Geometry[i])
						prev = endEdge.Geometry[i]
						completeGeom = append(completeGeom, endEdge.Geometry[i])
					}
				}
			}
			endEdgeDist += prev.DistanceTo(endSnap.SnappedPoint)
		}
		completeGeom = append(completeGeom, endSnap.SnappedPoint)
	}

	// 4. Snapped End Point -> Exact Destination Pin (Pink Marker)
	if endSnap.SnappedPoint.DistanceTo(destPt) > 1.0 {
		completeGeom = append(completeGeom, destPt)
	}

	// Update arrive step maneuver location to destination pin
	if len(rRes.Steps) > 0 {
		lastStep := &rRes.Steps[len(rRes.Steps)-1]
		if lastStep.Maneuver.Type == "arrive" {
			lastStep.Maneuver.Location = [2]float64{destPt.Lng, destPt.Lat}
		}
	}

	// Recalculate full distance including access to pins, start edge, and end edge partials
	pinDistStart := origPt.DistanceTo(startSnap.SnappedPoint)
	pinDistEnd := endSnap.SnappedPoint.DistanceTo(destPt)
	rRes.TotalDistanceMeters = math.Round((rRes.TotalDistanceMeters+pinDistStart+pinDistEnd+startEdgeDist+endEdgeDist)*10) / 10

	// Add access time (assuming ~15 km/h for the last meters to doorstep)
	accessSec := (pinDistStart + pinDistEnd + startEdgeDist + endEdgeDist) / 4.16
	rRes.TotalDurationSeconds = math.Round((rRes.TotalDurationSeconds+accessSec)*10) / 10

	rRes.Geometry = completeGeom

	// If entering a named destination access road from an arterial, add a turn step onto it
	endEdge := &g.Edges[endSnap.EdgeID]
	if endEdgeDist > 5.0 && endEdge.RoadName != "" && endEdge.RoadName != "Unnamed Road" && len(rRes.Steps) > 0 {
		lastStep := rRes.Steps[len(rRes.Steps)-1]
		prevRoad := ""
		if len(rRes.Steps) >= 2 {
			prevRoad = rRes.Steps[len(rRes.Steps)-2].RoadName
		}
		if !strings.EqualFold(prevRoad, endEdge.RoadName) {
			turnStep := routing.RouteLegStep{
				Instruction:     "Turn right onto " + endEdge.RoadName,
				RoadName:        endEdge.RoadName,
				RoadID:          endEdge.RoadID,
				DistanceMeters:  math.Round(endEdgeDist*10) / 10,
				DurationSeconds: math.Round((endEdgeDist / 4.16)*10) / 10,
				Weight:          math.Round((endEdgeDist / 4.16)*10) / 10,
				Maneuver: routing.StepManeuver{
					Type:     "turn",
					Modifier: "right",
					Location: [2]float64{endSnap.SnappedPoint.Lng, endSnap.SnappedPoint.Lat},
				},
			}
			rRes.Steps = append(rRes.Steps[:len(rRes.Steps)-1], turnStep, lastStep)
		}
	}

	// Update the final arrival step location so it points directly to the destination pin
	if len(rRes.Steps) > 0 {
		rRes.Steps[len(rRes.Steps)-1].Maneuver.Location = [2]float64{destPt.Lng, destPt.Lat}
	}
}
