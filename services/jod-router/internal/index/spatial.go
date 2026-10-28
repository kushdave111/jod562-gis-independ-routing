package index

import (
	"math"

	"github.com/tidwall/rtree"

	"jod-router/internal/graph"
)

// SnapResult represents the result of snapping a GPS coordinate to the road network
type SnapResult struct {
	EdgeID         uint32
	NearestNodeID  uint32
	SnappedPoint   graph.Point
	DistanceMeters float64
	FractionAlong  float64
}

// SpatialIndex provides ultra-fast sub-millisecond road snapping via R-Tree
type SpatialIndex struct {
	tree  rtree.RTreeG[uint32]
	graph *graph.Graph
}

// BuildSpatialIndex populates an R-Tree index from the in-memory graph
func BuildSpatialIndex(g *graph.Graph) *SpatialIndex {
	idx := &SpatialIndex{
		graph: g,
	}

	for i := range g.Edges {
		edge := &g.Edges[i]
		if len(edge.Geometry) == 0 {
			continue
		}

		minLng, minLat := edge.Geometry[0].Lng, edge.Geometry[0].Lat
		maxLng, maxLat := minLng, minLat

		for _, pt := range edge.Geometry {
			if pt.Lng < minLng {
				minLng = pt.Lng
			}
			if pt.Lng > maxLng {
				maxLng = pt.Lng
			}
			if pt.Lat < minLat {
				minLat = pt.Lat
			}
			if pt.Lat > maxLat {
				maxLat = pt.Lat
			}
		}

		idx.tree.Insert([2]float64{minLng, minLat}, [2]float64{maxLng, maxLat}, edge.ID)
	}

	return idx
}

// SnapToNearestEdge finds the closest road segment to a query coordinate
func (s *SpatialIndex) SnapToNearestEdge(pt graph.Point, radiusMeters float64) (*SnapResult, bool) {
	if radiusMeters <= 0 {
		radiusMeters = 500.0 // Default 500m search window
	}

	// Approximate degrees for bounding box search
	latDelta := radiusMeters / 111320.0
	lngDelta := radiusMeters / (111320.0 * math.Cos(pt.Lat*math.Pi/180.0))

	minLng, minLat := pt.Lng-lngDelta, pt.Lat-latDelta
	maxLng, maxLat := pt.Lng+lngDelta, pt.Lat+latDelta

	bestDist := math.MaxFloat64
	var bestResult SnapResult
	found := false

	s.tree.Search([2]float64{minLng, minLat}, [2]float64{maxLng, maxLat}, func(min, max [2]float64, edgeID uint32) bool {
		edge := &s.graph.Edges[edgeID]
		if len(edge.Geometry) < 2 {
			return true
		}

		// Check distance to each segment of the edge's LineString
		for j := 0; j < len(edge.Geometry)-1; j++ {
			p1 := edge.Geometry[j]
			p2 := edge.Geometry[j+1]

			proj, frac := projectPointOnSegment(pt, p1, p2)
			dist := pt.DistanceTo(proj)

			if dist < bestDist {
				bestDist = dist
				bestResult.EdgeID = edgeID
				bestResult.SnappedPoint = proj
				bestResult.DistanceMeters = dist
				bestResult.FractionAlong = frac

				// Choose closer node
				if frac <= 0.5 {
					bestResult.NearestNodeID = edge.FromNode
				} else {
					bestResult.NearestNodeID = edge.ToNode
				}
				found = true
			}
		}
		return true
	})

	if !found {
		return nil, false
	}
	return &bestResult, true
}

// SnapCandidates returns the top N nearest candidate road segments within search radius
func (s *SpatialIndex) SnapCandidates(pt graph.Point, radiusMeters float64, maxCandidates int) []SnapResult {
	if radiusMeters <= 0 {
		radiusMeters = 1000.0
	}
	if maxCandidates <= 0 {
		maxCandidates = 5
	}

	latDelta := radiusMeters / 111320.0
	lngDelta := radiusMeters / (111320.0 * math.Cos(pt.Lat*math.Pi/180.0))

	minLng, minLat := pt.Lng-lngDelta, pt.Lat-latDelta
	maxLng, maxLat := pt.Lng+lngDelta, pt.Lat+latDelta

	var candidates []SnapResult

	s.tree.Search([2]float64{minLng, minLat}, [2]float64{maxLng, maxLat}, func(min, max [2]float64, edgeID uint32) bool {
		edge := &s.graph.Edges[edgeID]
		if len(edge.Geometry) < 2 {
			return true
		}

		for j := 0; j < len(edge.Geometry)-1; j++ {
			p1 := edge.Geometry[j]
			p2 := edge.Geometry[j+1]

			proj, frac := projectPointOnSegment(pt, p1, p2)
			dist := pt.DistanceTo(proj)

			if dist <= radiusMeters {
				var nearestNode uint32
				if frac <= 0.5 {
					nearestNode = edge.FromNode
				} else {
					nearestNode = edge.ToNode
				}

				candidates = append(candidates, SnapResult{
					EdgeID:         edgeID,
					NearestNodeID:  nearestNode,
					SnappedPoint:   proj,
					DistanceMeters: dist,
					FractionAlong:  frac,
				})
			}
		}
		return true
	})

	// Sort candidates by ascending distance
	for i := 0; i < len(candidates)-1; i++ {
		for j := i + 1; j < len(candidates); j++ {
			if candidates[j].DistanceMeters < candidates[i].DistanceMeters {
				candidates[i], candidates[j] = candidates[j], candidates[i]
			}
		}
	}

	// Deduplicate by NearestNodeID
	unique := make([]SnapResult, 0, maxCandidates)
	seenNodes := make(map[uint32]bool)
	for _, c := range candidates {
		if !seenNodes[c.NearestNodeID] {
			seenNodes[c.NearestNodeID] = true
			unique = append(unique, c)
			if len(unique) >= maxCandidates {
				break
			}
		}
	}

	return unique
}

// projectPointOnSegment finds the closest point on line segment (p1 -> p2) to p
func projectPointOnSegment(p, p1, p2 graph.Point) (graph.Point, float64) {
	dx := p2.Lng - p1.Lng
	dy := p2.Lat - p1.Lat

	lengthSq := dx*dx + dy*dy
	if lengthSq == 0 {
		return p1, 0.0
	}

	t := ((p.Lng-p1.Lng)*dx + (p.Lat-p1.Lat)*dy) / lengthSq
	if t < 0.0 {
		return p1, 0.0
	}
	if t > 1.0 {
		return p2, 1.0
	}

	return graph.Point{
		Lng: p1.Lng + t*dx,
		Lat: p1.Lat + t*dy,
	}, t
}

