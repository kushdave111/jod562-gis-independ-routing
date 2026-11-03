package api

import (
	"encoding/json"
	"fmt"
	"math"
	"net/http"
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
	startCandidates := s.spatial.SnapCandidates(coords[0], 2000.0, 5, true)
	endCandidates := s.spatial.SnapCandidates(coords[1], 2000.0, 5, false)

	if len(startCandidates) == 0 || len(endCandidates) == 0 {
		http.Error(w, `{"code":"NoSegment","message":"Could not snap coordinates to road network within search radius"}`, http.StatusNotFound)
		return
	}

	var calculatedRoutes []*routing.RouteResult
	var startSnap, endSnap index.SnapResult
	found := false

	for _, sc := range startCandidates {
		for _, ec := range endCandidates {
			if sc.NearestNodeID == ec.NearestNodeID {
				continue
			}
			routes := routing.FindAlternativeRoutes(
				s.graph,
				sc.NearestNodeID,
				ec.NearestNodeID,
				profile,
				withTraffic,
				avoidTolls,
				maxRoutes,
			)
			if len(routes) > 0 {
				calculatedRoutes = routes
				startSnap = sc
				endSnap = ec
				found = true
				break
			}
		}
		if found {
			break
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

	routesOutput := make([]map[string]any, 0, len(calculatedRoutes))
	for idx, rRes := range calculatedRoutes {
		// Stitch geometry from Origin pin, through the road network, up to Destination pin
		stitchCompleteRouteGeometry(coords[0], coords[1], startSnap, endSnap, s.graph, rRes)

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
		"code":   "Ok",
		"routes": routesOutput,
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

	completeGeom := make([]graph.Point, 0, len(rRes.Geometry)+8)

	// 1. Origin Pin -> Snapped Start Point
	completeGeom = append(completeGeom, origPt)
	if origPt.DistanceTo(startSnap.SnappedPoint) > 1.0 {
		completeGeom = append(completeGeom, startSnap.SnappedPoint)
	}

	// 2. Road Network Core Geometry
	completeGeom = append(completeGeom, rRes.Geometry...)

	// 3. Destination Snapped Point Connection
	lastPt := completeGeom[len(completeGeom)-1]
	if lastPt.DistanceTo(endSnap.SnappedPoint) > 2.0 {
		endEdge := &g.Edges[endSnap.EdgeID]
		if len(endEdge.Geometry) >= 2 {
			if lastPt.DistanceTo(endEdge.Geometry[0]) < 35.0 {
				for _, pt := range endEdge.Geometry {
					if pt.DistanceTo(endSnap.SnappedPoint) < 5.0 {
						break
					}
					completeGeom = append(completeGeom, pt)
				}
			} else if lastPt.DistanceTo(endEdge.Geometry[len(endEdge.Geometry)-1]) < 35.0 {
				for j := len(endEdge.Geometry) - 1; j >= 0; j-- {
					pt := endEdge.Geometry[j]
					if pt.DistanceTo(endSnap.SnappedPoint) < 5.0 {
						break
					}
					completeGeom = append(completeGeom, pt)
				}
			}
		}
		completeGeom = append(completeGeom, endSnap.SnappedPoint)
	}

	// 4. Snapped End Point -> Exact Destination Pin (Pink Marker)
	if endSnap.SnappedPoint.DistanceTo(destPt) > 1.0 {
		completeGeom = append(completeGeom, destPt)
	}

	// Recalculate full distance including access to pins
	pinDistStart := origPt.DistanceTo(startSnap.SnappedPoint)
	pinDistEnd := endSnap.SnappedPoint.DistanceTo(destPt)
	rRes.TotalDistanceMeters = math.Round((rRes.TotalDistanceMeters+pinDistStart+pinDistEnd)*10) / 10

	// Add access time (assuming ~15 km/h for the last meters to doorstep)
	accessSec := (pinDistStart + pinDistEnd) / 4.16
	rRes.TotalDurationSeconds = math.Round((rRes.TotalDurationSeconds+accessSec)*10) / 10

	rRes.Geometry = completeGeom

	// Update the final arrival step location so it points directly to the destination pin
	if len(rRes.Steps) > 0 {
		rRes.Steps[len(rRes.Steps)-1].Maneuver.Location = [2]float64{destPt.Lng, destPt.Lat}
	}
}
