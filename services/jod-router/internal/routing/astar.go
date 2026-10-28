package routing

import (
	"container/heap"
	"math"

	"jod-router/internal/graph"
)

// VehicleProfile defines transportation costing profiles
type VehicleProfile string

const (
	ProfileCar        VehicleProfile = "car"
	ProfileMotorcycle VehicleProfile = "motorcycle"
	ProfileTruck      VehicleProfile = "truck"
	ProfileBicycle    VehicleProfile = "bicycle"
	ProfileWalk       VehicleProfile = "walk"
)

// RouteRequest parameters for point-to-point route calculation
type RouteRequest struct {
	Origin      graph.Point
	Destination graph.Point
	Profile     VehicleProfile
	WithTraffic bool
	AvoidTolls  bool
}

// RouteLegStep represents an individual navigation maneuver
type RouteLegStep struct {
	Instruction     string        `json:"instruction"`
	RoadName        string        `json:"road_name"`
	DistanceMeters  float64       `json:"distance_meters"`
	DurationSeconds float64       `json:"duration_seconds"`
	Geometry        []graph.Point `json:"geometry"`
}

// RouteResult represents the complete calculated route
type RouteResult struct {
	TotalDistanceMeters  float64        `json:"total_distance_meters"`
	TotalDurationSeconds float64        `json:"total_duration_seconds"`
	Geometry             []graph.Point  `json:"geometry"`
	Steps                []RouteLegStep `json:"steps"`
	RoadIDs              []string       `json:"road_ids"`
}

type priorityItem struct {
	nodeID   uint32
	priority float64
	cost     float64
	index    int
}

type priorityQueue []*priorityItem

func (pq priorityQueue) Len() int           { return len(pq) }
func (pq priorityQueue) Less(i, j int) bool { return pq[i].priority < pq[j].priority }
func (pq priorityQueue) Swap(i, j int) {
	pq[i], pq[j] = pq[j], pq[i]
	pq[i].index = i
	pq[j].index = j
}
func (pq *priorityQueue) Push(x any) {
	n := len(*pq)
	item := x.(*priorityItem)
	item.index = n
	*pq = append(*pq, item)
}
func (pq *priorityQueue) Pop() any {
	old := *pq
	n := len(old)
	item := old[n-1]
	old[n-1] = nil
	item.index = -1
	*pq = old[0 : n-1]
	return item
}

// ComputeEdgeCost computes traversal time in seconds for an edge under a specific profile
func ComputeEdgeCost(edge *graph.Edge, profile VehicleProfile, withTraffic, avoidTolls bool) float64 {
	if avoidTolls && edge.Toll {
		return math.MaxFloat64 // Block or heavily penalize tolls
	}

	speedKMH := float64(edge.SpeedCar)
	switch profile {
	case ProfileMotorcycle:
		speedKMH = float64(edge.SpeedMotorcycle)
	case ProfileTruck:
		speedKMH = float64(edge.SpeedHGV)
		if edge.RoadWidthM > 0 && edge.RoadWidthM < 3.2 {
			return math.MaxFloat64 // Road too narrow for HGV trucks
		}
	case ProfileBicycle:
		speedKMH = float64(edge.SpeedBicycle)
		if edge.SpeedBicycle == 0 || edge.RoadClass == "motorway" || edge.RoadClass == "expressway" {
			return math.MaxFloat64 // Cyclists forbidden on expressways
		}
	case ProfileWalk:
		speedKMH = float64(edge.SpeedWalk)
		if edge.SpeedWalk == 0 || edge.RoadClass == "motorway" || edge.RoadClass == "expressway" {
			return math.MaxFloat64 // Pedestrians forbidden on expressways
		}
	}

	if speedKMH <= 0 {
		return math.MaxFloat64 // Inaccessible for this profile
	}

	// Live traffic overlay (overrides speed if present)
	if withTraffic && edge.LiveSpeedKMH > 0 && profile != ProfileWalk && profile != ProfileBicycle {
		speedKMH = float64(edge.LiveSpeedKMH)
	}

	speedMPS := speedKMH * (1000.0 / 3600.0)
	durationSec := edge.DistanceM / speedMPS

	// Priority adjustments based on road class
	switch edge.RoadClass {
	case "motorway", "trunk", "expressway":
		durationSec *= 0.95 // Prefer expressways
	case "residential", "living_street":
		durationSec *= 1.15 // Slight penalty for slow neighborhood streets
	}

	return durationSec
}

// FindRoute calculates the fastest route between two nodes using Bidirectional A*
func FindRoute(
	g *graph.Graph,
	startNodeID, endNodeID uint32,
	profile VehicleProfile,
	withTraffic, avoidTolls bool,
) (*RouteResult, bool) {
	if startNodeID == endNodeID {
		return &RouteResult{
			TotalDistanceMeters:  0,
			TotalDurationSeconds: 0,
			Geometry:             []graph.Point{g.Nodes[startNodeID].Point},
		}, true
	}

	const maxSpeedMPS = 130.0 * (1000.0 / 3600.0) // ~130 km/h upper bound for A* heuristic

	// Forward search state
	forwardDist := make(map[uint32]float64)
	forwardEdge := make(map[uint32]uint32) // node -> edge that reached it
	forwardParent := make(map[uint32]uint32)
	forwardPQ := make(priorityQueue, 0)
	heap.Init(&forwardPQ)

	// Backward search state
	backwardDist := make(map[uint32]float64)
	backwardEdge := make(map[uint32]uint32)
	backwardParent := make(map[uint32]uint32)
	backwardPQ := make(priorityQueue, 0)
	heap.Init(&backwardPQ)

	// Init forward
	forwardDist[startNodeID] = 0
	hStart := g.Nodes[startNodeID].Point.DistanceTo(g.Nodes[endNodeID].Point) / maxSpeedMPS
	heap.Push(&forwardPQ, &priorityItem{nodeID: startNodeID, cost: 0, priority: hStart})

	// Init backward
	backwardDist[endNodeID] = 0
	hEnd := g.Nodes[endNodeID].Point.DistanceTo(g.Nodes[startNodeID].Point) / maxSpeedMPS
	heap.Push(&backwardPQ, &priorityItem{nodeID: endNodeID, cost: 0, priority: hEnd})

	bestCost := math.MaxFloat64
	var meetingNode uint32
	foundMeeting := false

	for forwardPQ.Len() > 0 && backwardPQ.Len() > 0 {
		// Stop condition
		fTop := forwardPQ[0].priority
		bTop := backwardPQ[0].priority
		if fTop+bTop >= bestCost && foundMeeting {
			break
		}

		// 1. Expand Forward
		if forwardPQ.Len() > 0 {
			curr := heap.Pop(&forwardPQ).(*priorityItem)
			u := curr.nodeID

			if curr.cost <= forwardDist[u] {
				if int(u) < len(g.AdjForward) {
					for _, edgeIdx := range g.AdjForward[u] {
						edge := &g.Edges[edgeIdx]
						v := edge.ToNode
						if u == edge.ToNode { // If traversed backward on two-way
							v = edge.FromNode
						}

						cost := ComputeEdgeCost(edge, profile, withTraffic, avoidTolls)
						if cost >= math.MaxFloat64 {
							continue
						}

						newCost := forwardDist[u] + cost
						if d, exists := forwardDist[v]; !exists || newCost < d {
							forwardDist[v] = newCost
							forwardEdge[v] = edgeIdx
							forwardParent[v] = u

							h := g.Nodes[v].Point.DistanceTo(g.Nodes[endNodeID].Point) / maxSpeedMPS
							heap.Push(&forwardPQ, &priorityItem{
								nodeID:   v,
								cost:     newCost,
								priority: newCost + h,
							})

							if bCost, existsInB := backwardDist[v]; existsInB {
								totalCost := newCost + bCost
								if totalCost < bestCost {
									bestCost = totalCost
									meetingNode = v
									foundMeeting = true
								}
							}
						}
					}
				}
			}
		}

		// 2. Expand Backward
		if backwardPQ.Len() > 0 {
			curr := heap.Pop(&backwardPQ).(*priorityItem)
			u := curr.nodeID

			if curr.cost <= backwardDist[u] {
				if int(u) < len(g.AdjBackward) {
					for _, edgeIdx := range g.AdjBackward[u] {
						edge := &g.Edges[edgeIdx]
						v := edge.FromNode
						if u == edge.FromNode { // Reverse traversal on bidirectional edge
							v = edge.ToNode
						}

						cost := ComputeEdgeCost(edge, profile, withTraffic, avoidTolls)
						if cost >= math.MaxFloat64 {
							continue
						}

						newCost := backwardDist[u] + cost
						if d, exists := backwardDist[v]; !exists || newCost < d {
							backwardDist[v] = newCost
							backwardEdge[v] = edgeIdx
							backwardParent[v] = u

							h := g.Nodes[v].Point.DistanceTo(g.Nodes[startNodeID].Point) / maxSpeedMPS
							heap.Push(&backwardPQ, &priorityItem{
								nodeID:   v,
								cost:     newCost,
								priority: newCost + h,
							})

							if fCost, existsInF := forwardDist[v]; existsInF {
								totalCost := fCost + newCost
								if totalCost < bestCost {
									bestCost = totalCost
									meetingNode = v
									foundMeeting = true
								}
							}
						}
					}
				}
			}
		}
	}

	if !foundMeeting {
		return nil, false
	}

	// Reconstruct path
	forwardEdges := make([]uint32, 0)
	curr := meetingNode
	for curr != startNodeID {
		eIdx := forwardEdge[curr]
		forwardEdges = append([]uint32{eIdx}, forwardEdges...)
		curr = forwardParent[curr]
	}

	backwardEdges := make([]uint32, 0)
	curr = meetingNode
	for curr != endNodeID {
		eIdx := backwardEdge[curr]
		backwardEdges = append(backwardEdges, eIdx)
		curr = backwardParent[curr]
	}

	allEdges := append(forwardEdges, backwardEdges...)

	// Build final RouteResult
	result := &RouteResult{
		TotalDistanceMeters:  0,
		TotalDurationSeconds: 0,
		Geometry:             make([]graph.Point, 0),
		Steps:                make([]RouteLegStep, 0),
		RoadIDs:              make([]string, 0),
	}

	for _, eIdx := range allEdges {
		edge := &g.Edges[eIdx]
		cost := ComputeEdgeCost(edge, profile, withTraffic, avoidTolls)

		result.TotalDistanceMeters += edge.DistanceM
		result.TotalDurationSeconds += cost
		if edge.RoadID != "" {
			result.RoadIDs = append(result.RoadIDs, edge.RoadID)
		}

		result.Geometry = append(result.Geometry, edge.Geometry...)

		step := RouteLegStep{
			Instruction:     "Continue on " + edge.RoadName,
			RoadName:        edge.RoadName,
			DistanceMeters:  edge.DistanceM,
			DurationSeconds: cost,
			Geometry:        edge.Geometry,
		}
		result.Steps = append(result.Steps, step)
	}

	result.TotalDistanceMeters = math.Round(result.TotalDistanceMeters*10) / 10
	result.TotalDurationSeconds = math.Round(result.TotalDurationSeconds*10) / 10

	return result, true
}
