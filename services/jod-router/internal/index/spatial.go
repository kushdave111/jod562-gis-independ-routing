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
	Score          float64
	FractionAlong  float64
}

// RoadClassWeight provides street hierarchy preference (major corridors preferred over service/alleys)
func RoadClassWeight(roadClass, roadName string) float64 {
	switch roadClass {
	case "motorway", "trunk", "expressway":
		return 0.80
	case "primary":
		return 0.85
	case "secondary":
		return 0.90
	case "tertiary":
		return 0.95
	case "residential", "unclassified":
		if roadName != "" && roadName != "Unnamed Road" {
			return 1.30
		}
		return 1.80
	case "service", "living_street", "alley":
		if roadName != "" && roadName != "Unnamed Road" {
			return 1.25
		}
		return 2.50
	case "track", "footway", "pedestrian", "path":
		return 4.00
	default:
		return 1.30
	}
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

// SnapCandidates returns the top N nearest candidate road segments within search radius,
// weighted by street hierarchy and directed according to travel orientation.
func (s *SpatialIndex) SnapCandidates(pt graph.Point, radiusMeters float64, maxCandidates int, isOrigin bool) []SnapResult {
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
				w := RoadClassWeight(edge.RoadClass, edge.RoadName)
				score := dist * w

				// For divided dual-carriageway roads within 40m of a destination/origin pin,
				// prioritize major arteries so both directional carriageways are always included as candidates
				if dist <= 40.0 && (edge.RoadClass == "tertiary" || edge.RoadClass == "secondary" || edge.RoadClass == "primary" || edge.RoadClass == "trunk" || edge.RoadClass == "motorway") {
					score *= 0.85
				}

				// Determine candidate routing nodes
				var primaryNode, secondaryNode uint32
				hasSecondary := false

				if isOrigin {
					// Departing from edge
					if edge.OneWay == 1 {
						primaryNode = edge.ToNode
					} else if edge.OneWay == 2 {
						primaryNode = edge.FromNode
					} else {
						if frac <= 0.5 {
							primaryNode = edge.FromNode
							secondaryNode = edge.ToNode
						} else {
							primaryNode = edge.ToNode
							secondaryNode = edge.FromNode
						}
						hasSecondary = true
					}
				} else {
					// Arriving at edge
					if edge.OneWay == 1 {
						primaryNode = edge.FromNode
					} else if edge.OneWay == 2 {
						primaryNode = edge.ToNode
					} else {
						if frac <= 0.5 {
							primaryNode = edge.FromNode
							secondaryNode = edge.ToNode
						} else {
							primaryNode = edge.ToNode
							secondaryNode = edge.FromNode
						}
						hasSecondary = true
					}
				}

				candidates = append(candidates, SnapResult{
					EdgeID:         edgeID,
					NearestNodeID:  primaryNode,
					SnappedPoint:   proj,
					DistanceMeters: dist,
					Score:          score,
					FractionAlong:  frac,
				})

				if hasSecondary {
					candidates = append(candidates, SnapResult{
						EdgeID:         edgeID,
						NearestNodeID:  secondaryNode,
						SnappedPoint:   proj,
						DistanceMeters: dist + 10.0,
						Score:          score + 10.0,
						FractionAlong:  frac,
					})
				}
			}
		}
		return true
	})

	// Sort candidates by ascending Score (prioritizing major roads)
	for i := 0; i < len(candidates)-1; i++ {
		for j := i + 1; j < len(candidates); j++ {
			if candidates[j].Score < candidates[i].Score {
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

