package api

import (
	"encoding/json"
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
	mux.HandleFunc("GET /route/v1/{profile}/{coords...}", s.handleRoute)
	mux.HandleFunc("POST /table/v1/{profile}", s.handleTable)
	mux.HandleFunc("POST /route/v1/matrix", s.handleTable)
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

	// Snap origin and destination
	startSnap, okStart := s.spatial.SnapToNearestEdge(coords[0], 1000.0)
	endSnap, okEnd := s.spatial.SnapToNearestEdge(coords[1], 1000.0)

	if !okStart || !okEnd {
		http.Error(w, `{"code":"NoSegment","message":"Could not snap coordinates to road network within search radius"}`, http.StatusNotFound)
		return
	}

	routeRes, found := routing.FindRoute(
		s.graph,
		startSnap.NearestNodeID,
		endSnap.NearestNodeID,
		profile,
		withTraffic,
		avoidTolls,
	)

	if !found {
		http.Error(w, `{"code":"NoRoute","message":"No routable path between coordinates"}`, http.StatusOK)
		return
	}

	polyline := EncodePolyline6(routeRes.Geometry)

	response := map[string]any{
		"code": "Ok",
		"routes": []map[string]any{
			{
				"distance": routeRes.TotalDistanceMeters,
				"duration": routeRes.TotalDurationSeconds,
				"geometry": polyline,
				"legs": []map[string]any{
					{
						"distance": routeRes.TotalDistanceMeters,
						"duration": routeRes.TotalDurationSeconds,
						"steps":    routeRes.Steps,
					},
				},
			},
		},
		"waypoints": []map[string]any{
			{
				"hint":     "",
				"distance": startSnap.DistanceMeters,
				"name":     "",
				"location": []float64{startSnap.SnappedPoint.Lng, startSnap.SnappedPoint.Lat},
			},
			{
				"hint":     "",
				"distance": endSnap.DistanceMeters,
				"name":     "",
				"location": []float64{endSnap.SnappedPoint.Lng, endSnap.SnappedPoint.Lat},
			},
		},
	}

	w.Header().Set("Content-Type", "application/json")
	json.NewEncoder(w).Encode(response)
}

// TableRequest defines matrix coordinate input
type TableRequest struct {
	Sources      []graph.Point `json:"sources"`
	Destinations []graph.Point `json:"destinations"`
	Coordinates  []graph.Point `json:"coordinates"` // OSRM alias
}

func (s *Server) handleTable(w http.ResponseWriter, r *http.Request) {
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

	durations := make([][]float64, len(sources))
	distances := make([][]float64, len(sources))

	for i, src := range sources {
		durations[i] = make([]float64, len(dests))
		distances[i] = make([]float64, len(dests))

		startSnap, okStart := s.spatial.SnapToNearestEdge(src, 1000.0)

		for j, dst := range dests {
			endSnap, okEnd := s.spatial.SnapToNearestEdge(dst, 1000.0)

			if !okStart || !okEnd {
				durations[i][j] = -1
				distances[i][j] = -1
				continue
			}

			res, found := routing.FindRoute(s.graph, startSnap.NearestNodeID, endSnap.NearestNodeID, profile, true, false)
			if !found {
				durations[i][j] = -1
				distances[i][j] = -1
			} else {
				durations[i][j] = res.TotalDurationSeconds
				distances[i][j] = res.TotalDistanceMeters
			}
		}
	}

	response := map[string]any{
		"code":      "Ok",
		"durations": durations,
		"distances": distances,
	}

	w.Header().Set("Content-Type", "application/json")
	json.NewEncoder(w).Encode(response)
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
