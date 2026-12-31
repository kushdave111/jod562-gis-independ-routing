package routing

import (
	"container/heap"
	"fmt"
	"math"
	"strings"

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

// StepManeuver represents turn-by-turn guidance instruction
type StepManeuver struct {
	Type          string     `json:"type"`              // e.g. "depart", "turn", "arrive"
	Modifier      string     `json:"modifier,omitempty"` // e.g. "straight", "left", "right"
	BearingBefore float64    `json:"bearing_before"`
	BearingAfter  float64    `json:"bearing_after"`
	Location      [2]float64 `json:"location"`          // [lng, lat]
}

// RouteLegStep represents an individual navigation maneuver
type RouteLegStep struct {
	Instruction     string        `json:"instruction"`
	RoadName        string        `json:"name"`
	RoadID          string        `json:"road_id,omitempty"`
	DistanceMeters  float64       `json:"distance"`
	DurationSeconds float64       `json:"duration"`
	Weight          float64       `json:"weight"`
	Geometry        string        `json:"geometry,omitempty"`
	Maneuver        StepManeuver  `json:"maneuver"`
	Points          []graph.Point `json:"-"`
}

// RouteResult represents the complete calculated route
type RouteResult struct {
	TotalDistanceMeters  float64        `json:"total_distance_meters"`
	TotalDurationSeconds float64        `json:"total_duration_seconds"`
	TrafficDelaySeconds  float64        `json:"traffic_delay_seconds"`
	Geometry             []graph.Point  `json:"geometry"`
	Steps                []RouteLegStep `json:"steps"`
	RoadIDs              []string       `json:"road_ids"`
	EdgeIndices          []uint32       `json:"edge_indices,omitempty"`
	Summary              string         `json:"summary,omitempty"`
}

// RoutingObjective defines optimization target for A*
type RoutingObjective int

const (
	ObjectiveFastest RoutingObjective = iota
	ObjectiveShortest
)

type priorityItem struct {
	nodeID   uint32
	priority float64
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

// isOldCityMarketStreet identifies dense historic walled-city market streets where pedestrian crowding and bazaar stalls crawl at ~15-20 km/h
func isOldCityMarketStreet(roadName string) bool {
	switch roadName {
	case "MG Road", "Jail Road", "Dandia Bazaar Road", "Panigate Road", "Raopura Road", "Navabazar Road", "Jubilee Baug Road":
		return true
	default:
		return false
	}
}

// isArterialCollector identifies prominent 4-lane urban connector arterials (such as Muktanand & Sangam circle corridors)
func isArterialCollector(roadName string) bool {
	switch roadName {
	case "Pani Tanki Road", "Sawad Main Road", "Mental Hospital Road", "Muktanand Road", "Shri Muktajivan Marg", "Warasiya Ring Road", "Harni - Warasiya Ring Road":
		return true
	default:
		return false
	}
}

// isExpresswayEdge checks whether an edge belongs to an access-controlled expressway (e.g. NE-1, NE-4)
func isExpresswayEdge(edge *graph.Edge) bool {
	if edge.RoadClass == "expressway" || edge.RoadClass == "motorway" {
		return true
	}
	rName := strings.ToLower(edge.RoadName)
	rRef := strings.ToLower(edge.Ref)
	return strings.Contains(rName, "expressway") ||
		strings.Contains(rRef, "ne-1") || strings.Contains(rRef, "ne 1") ||
		strings.Contains(rRef, "ne4") || strings.Contains(rRef, "ne-4")
}

// ComputeEdgeCost determines the traversal duration (seconds) with vehicle and traffic rules
func ComputeEdgeCost(edge *graph.Edge, profile VehicleProfile, withTraffic, avoidTolls bool) float64 {
	if avoidTolls && edge.Toll {
		return math.MaxFloat64
	}

	var speedKMH float64
	switch profile {
	case ProfileCar:
		speedKMH = float64(edge.SpeedCar)
	case ProfileMotorcycle:
		speedKMH = float64(edge.SpeedMotorcycle)
		// Statutory Gujarat rule: 2-wheelers banned on expressways (NE-1, NE-4)
		if isExpresswayEdge(edge) {
			return math.MaxFloat64
		}
	case ProfileTruck:
		// Hard access restrictions for commercial heavy goods vehicles
		if edge.Access == "no" || edge.Access == "private" || edge.Access == "agricultural" {
			return math.MaxFloat64
		}
		speedKMH = float64(edge.SpeedHGV)
		if speedKMH == 0 {
			speedKMH = float64(edge.SpeedCar) * 0.75
		}
	case ProfileBicycle:
		speedKMH = float64(edge.SpeedBicycle)
		if isExpresswayEdge(edge) {
			return math.MaxFloat64
		}
	case ProfileWalk:
		speedKMH = float64(edge.SpeedWalk)
		if edge.SpeedWalk == 0 || isExpresswayEdge(edge) {
			return math.MaxFloat64
		}
	}

	if speedKMH <= 0 {
		return math.MaxFloat64
	}

	// Live traffic speed override if available
	if withTraffic && edge.LiveSpeedKMH > 0 && profile != ProfileWalk && profile != ProfileBicycle {
		speedKMH = float64(edge.LiveSpeedKMH)
	}

	speedMPS := speedKMH * (1000.0 / 3600.0)
	durationSec := edge.DistanceM / speedMPS

	switch edge.RoadClass {
	case "motorway", "trunk", "expressway":
		durationSec *= 0.85
	case "primary":
		durationSec *= 0.88
	case "secondary":
		durationSec *= 1.05
	case "tertiary":
		if edge.RoadName != "" {
			durationSec *= 1.08
		} else {
			durationSec *= 1.15
		}
	case "residential", "living_street":
		durationSec *= 1.30
	case "service", "track":
		durationSec *= 2.20
	}

	// Commercial truck penalties for narrow and residential streets
	if profile == ProfileTruck {
		if edge.RoadWidthM > 0 && edge.RoadWidthM < 4.0 {
			durationSec *= 4.0 // 4x penalty for narrow streets (< 4m)
		}
		if edge.RoadClass == "residential" || edge.RoadClass == "living_street" {
			durationSec *= 3.5 // Divert trucks away from residential neighborhoods
		}
	}

	// Flyover & bridge prioritization: grade-separated uninterrupted flow (avoids signals & cross-traffic)
	isFlyover := strings.Contains(strings.ToLower(edge.RoadName), "flyover") || strings.Contains(strings.ToLower(edge.RoadName), "bridge")
	if isFlyover && profile != ProfileWalk && profile != ProfileBicycle {
		durationSec *= 0.85
	}

	if profile != ProfileWalk && profile != ProfileBicycle {
		if isOldCityMarketStreet(edge.RoadName) {
			durationSec *= 1.80
		} else if isArterialCollector(edge.RoadName) {
			durationSec *= 0.92
		}
	}

	return durationSec
}

// ComputeEdgeWeight determines the edge search cost taking into account distance, speed, and penalties
func ComputeEdgeWeight(
	edge *graph.Edge,
	profile VehicleProfile,
	withTraffic, avoidTolls bool,
	objective RoutingObjective,
	penalties map[uint32]float64,
) float64 {
	if avoidTolls && edge.Toll {
		return math.MaxFloat64
	}

	var speedKMH float64
	switch profile {
	case ProfileCar:
		speedKMH = float64(edge.SpeedCar)
	case ProfileMotorcycle:
		speedKMH = float64(edge.SpeedMotorcycle)
		// Statutory Gujarat rule: 2-wheelers banned on expressways (NE-1, NE-4)
		if isExpresswayEdge(edge) {
			return math.MaxFloat64
		}
	case ProfileTruck:
		if edge.Access == "no" || edge.Access == "private" || edge.Access == "agricultural" {
			return math.MaxFloat64
		}
		speedKMH = float64(edge.SpeedHGV)
		if speedKMH == 0 {
			speedKMH = float64(edge.SpeedCar) * 0.75
		}
	case ProfileBicycle:
		speedKMH = float64(edge.SpeedBicycle)
		if isExpresswayEdge(edge) {
			return math.MaxFloat64
		}
	case ProfileWalk:
		speedKMH = float64(edge.SpeedWalk)
		if edge.SpeedWalk == 0 || isExpresswayEdge(edge) {
			return math.MaxFloat64
		}
	}

	if speedKMH <= 0 {
		return math.MaxFloat64
	}

	var weight float64
	isFlyover := strings.Contains(strings.ToLower(edge.RoadName), "flyover") || strings.Contains(strings.ToLower(edge.RoadName), "bridge")

	if objective == ObjectiveShortest {
		weight = edge.DistanceM
		if isFlyover && profile != ProfileWalk && profile != ProfileBicycle {
			// Flyover bonus: prefer elevated unobstructed straight corridor over surface detours
			weight *= 0.90
		}
		if profile == ProfileCar || profile == ProfileTruck {
			if isExpresswayEdge(edge) || edge.RoadClass == "motorway" || edge.RoadClass == "expressway" {
				// Expressway priority: prefer continuous high-grade expressway corridor from nearest interchange
				weight *= 0.85
			} else if edge.RoadClass == "trunk" || edge.RoadClass == "primary" {
				weight *= 0.88
			} else if edge.RoadClass == "secondary" {
				weight *= 1.05
			} else if edge.RoadClass == "tertiary" {
				if edge.RoadName != "" {
					weight *= 1.08
				} else {
					weight *= 1.15
				}
			} else if edge.RoadClass == "service" || edge.RoadClass == "track" {
				// Strongly discourage service alleys and access tracks for cars/trucks
				weight *= 2.50
			} else if edge.RoadClass == "unclassified" || (edge.RoadName == "" && edge.RoadClass == "residential") {
				// Discourage narrow rural tracks & unnamed backroad shortcuts over main road network
				weight *= 1.30
			}
		}
	} else {
		// ObjectiveFastest
		if withTraffic && edge.LiveSpeedKMH > 0 && profile != ProfileWalk && profile != ProfileBicycle {
			speedKMH = float64(edge.LiveSpeedKMH)
		}
		speedMPS := speedKMH * (1000.0 / 3600.0)
		weight = edge.DistanceM / speedMPS

		switch edge.RoadClass {
		case "motorway", "trunk", "expressway":
			weight *= 0.85
		case "primary":
			weight *= 0.88
		case "secondary":
			weight *= 1.05
		case "tertiary":
			if edge.RoadName != "" {
				weight *= 1.08
			} else {
				weight *= 1.15
			}
		case "residential", "living_street":
			weight *= 1.30
		case "service", "track":
			weight *= 2.20
		}

		if isFlyover && profile != ProfileWalk && profile != ProfileBicycle {
			weight *= 0.85
		}
	}

	if profile != ProfileWalk && profile != ProfileBicycle {
		if isOldCityMarketStreet(edge.RoadName) {
			weight *= 1.80
		} else if isArterialCollector(edge.RoadName) {
			weight *= 0.92
		}
	}

	// Truck routing preferences: strictly penalize narrow streets and residential areas
	if profile == ProfileTruck {
		if edge.RoadWidthM > 0 && edge.RoadWidthM < 4.0 {
			weight *= 4.0
		}
		if edge.RoadClass == "residential" || edge.RoadClass == "living_street" {
			weight *= 3.5
		}
	}

	if penalties != nil {
		if penalty, exists := penalties[edge.ID]; exists && penalty > 1.0 {
			weight *= penalty
		}
	}

	return weight
}

// RoutingAlgorithm represents the graph search algorithm
type RoutingAlgorithm string

const (
	AlgorithmBidirectionalDijkstra RoutingAlgorithm = "bidirectional_dijkstra"
	AlgorithmDijkstra              RoutingAlgorithm = "dijkstra"
	AlgorithmAStar                 RoutingAlgorithm = "astar"
)

// buildRouteResult formats raw edge sequence into complete turn-by-turn guidance, distance, duration, and summary
func buildRouteResult(
	g *graph.Graph,
	allEdges []uint32,
	profile VehicleProfile,
	withTraffic, avoidTolls bool,
) *RouteResult {
	result := &RouteResult{
		TotalDistanceMeters:  0,
		TotalDurationSeconds: 0,
		TrafficDelaySeconds:  0,
		Geometry:             make([]graph.Point, 0),
		Steps:                make([]RouteLegStep, 0),
		RoadIDs:              make([]string, 0),
		EdgeIndices:          allEdges,
	}

	var freeFlowDuration float64
	var prevBearing float64
	rawSteps := make([]RouteLegStep, 0)
	for i, eIdx := range allEdges {
		edge := &g.Edges[eIdx]
		cost := ComputeEdgeCost(edge, profile, withTraffic, avoidTolls)
		freeFlowCost := ComputeEdgeCost(edge, profile, false, avoidTolls)

		result.TotalDistanceMeters += edge.DistanceM
		result.TotalDurationSeconds += cost
		freeFlowDuration += freeFlowCost

		if edge.RoadID != "" {
			result.RoadIDs = append(result.RoadIDs, edge.RoadID)
		}

		result.Geometry = append(result.Geometry, edge.Geometry...)

		if len(edge.Geometry) >= 2 {
			startPt := edge.Geometry[0]
			endPt := edge.Geometry[len(edge.Geometry)-1]
			bearing := CalculateBearing(startPt, endPt)

			maneuverType := "turn"
			modifier := calculateModifier(prevBearing, bearing)
			if i == 0 {
				maneuverType = "depart"
				modifier = ""
			}

			roadName := edge.RoadName
			if roadName == "" {
				roadName = "Unnamed Road"
			}

			step := RouteLegStep{
				Instruction:     generateInstruction(maneuverType, modifier, roadName),
				RoadName:        roadName,
				RoadID:          edge.RoadID,
				DistanceMeters:  edge.DistanceM,
				DurationSeconds: cost,
				Weight:          cost,
				Maneuver: StepManeuver{
					Type:          maneuverType,
					Modifier:      modifier,
					BearingBefore: math.Round(prevBearing),
					BearingAfter:  math.Round(bearing),
					Location:      [2]float64{startPt.Lng, startPt.Lat},
				},
			}
			rawSteps = append(rawSteps, step)
			prevBearing = bearing
		}
	}

	// Merge micro-segments into clean, human-readable turn-by-turn guidance steps
	result.Steps = aggregateRouteSteps(rawSteps)

	if len(result.Geometry) > 0 {
		lastPt := result.Geometry[len(result.Geometry)-1]
		result.Steps = append(result.Steps, RouteLegStep{
			Instruction: "Arrive at your destination",
			RoadName:    "",
			Maneuver: StepManeuver{
				Type:          "arrive",
				BearingBefore: math.Round(prevBearing),
				Location:      [2]float64{lastPt.Lng, lastPt.Lat},
			},
		})
	}

	if result.TotalDurationSeconds > freeFlowDuration {
		result.TrafficDelaySeconds = math.Round((result.TotalDurationSeconds-freeFlowDuration)*10) / 10
	} else {
		result.TrafficDelaySeconds = 0
	}

	result.TotalDistanceMeters = math.Round(result.TotalDistanceMeters*10) / 10
	result.TotalDurationSeconds = math.Round(result.TotalDurationSeconds*10) / 10
	result.Summary = computeRouteSummary(allEdges, g)

	return result
}

// FindRouteDijkstra computes the optimal route using textbook single-source forward Dijkstra
func FindRouteDijkstra(
	g *graph.Graph,
	startNodeID, endNodeID uint32,
	profile VehicleProfile,
	withTraffic, avoidTolls bool,
	objective RoutingObjective,
	penalties map[uint32]float64,
) (*RouteResult, bool) {
	if startNodeID == endNodeID {
		pt := g.Nodes[startNodeID].Point
		return &RouteResult{
			TotalDistanceMeters:  0,
			TotalDurationSeconds: 0,
			Geometry:             []graph.Point{pt},
			Summary:              "At destination",
			Steps: []RouteLegStep{
				{
					Instruction: "Arrive at destination",
					RoadName:    "",
					Maneuver: StepManeuver{
						Type:     "arrive",
						Location: [2]float64{pt.Lng, pt.Lat},
					},
				},
			},
		}, true
	}

	dist := make(map[uint32]float64)
	edgeMap := make(map[uint32]uint32)
	parent := make(map[uint32]uint32)
	visited := make(map[uint32]bool)

	pq := make(priorityQueue, 0)
	heap.Init(&pq)

	dist[startNodeID] = 0
	heap.Push(&pq, &priorityItem{nodeID: startNodeID, priority: 0})

	found := false
	for pq.Len() > 0 {
		item := heap.Pop(&pq).(*priorityItem)
		u := item.nodeID
		if visited[u] {
			continue
		}
		visited[u] = true

		if u == endNodeID {
			found = true
			break
		}

		if int(u) < len(g.AdjForward) {
			for _, eIdx := range g.AdjForward[u] {
				edge := &g.Edges[eIdx]
				cost := ComputeEdgeWeight(edge, profile, withTraffic, avoidTolls, objective, penalties)
				if cost >= math.MaxFloat64 {
					continue
				}

				v := edge.ToNode
				newDist := dist[u] + cost
				if curDist, seen := dist[v]; !seen || newDist < curDist {
					dist[v] = newDist
					edgeMap[v] = eIdx
					parent[v] = u
					heap.Push(&pq, &priorityItem{nodeID: v, priority: newDist})
				}
			}
		}
	}

	if !found {
		return nil, false
	}

	// Reconstruct path
	edges := make([]uint32, 0)
	curr := endNodeID
	for curr != startNodeID {
		eIdx := edgeMap[curr]
		edges = append([]uint32{eIdx}, edges...)
		curr = parent[curr]
	}

	return buildRouteResult(g, edges, profile, withTraffic, avoidTolls), true
}

// FindRouteWithObjective calculates a route between two nodes targeting Shortest or Fastest with optional edge penalties (defaulting to Bidirectional Dijkstra)
func FindRouteWithObjective(
	g *graph.Graph,
	startNodeID, endNodeID uint32,
	profile VehicleProfile,
	withTraffic, avoidTolls bool,
	objective RoutingObjective,
	penalties map[uint32]float64,
) (*RouteResult, bool) {
	return FindRouteWithObjectiveAndAlgorithm(g, startNodeID, endNodeID, profile, withTraffic, avoidTolls, objective, penalties, AlgorithmBidirectionalDijkstra)
}

// FindRouteWithObjectiveAndAlgorithm calculates a route using the specified algorithm (Bidirectional Dijkstra, Unidirectional Dijkstra, or A*)
func FindRouteWithObjectiveAndAlgorithm(
	g *graph.Graph,
	startNodeID, endNodeID uint32,
	profile VehicleProfile,
	withTraffic, avoidTolls bool,
	objective RoutingObjective,
	penalties map[uint32]float64,
	algo RoutingAlgorithm,
) (*RouteResult, bool) {
	if algo == AlgorithmDijkstra {
		return FindRouteDijkstra(g, startNodeID, endNodeID, profile, withTraffic, avoidTolls, objective, penalties)
	}

	if startNodeID == endNodeID {
		pt := g.Nodes[startNodeID].Point
		return &RouteResult{
			TotalDistanceMeters:  0,
			TotalDurationSeconds: 0,
			Geometry:             []graph.Point{pt},
			Summary:              "At destination",
			Steps: []RouteLegStep{
				{
					Instruction: "Arrive at destination",
					RoadName:    "",
					Maneuver: StepManeuver{
						Type:     "arrive",
						Location: [2]float64{pt.Lng, pt.Lat},
					},
				},
			},
		}, true
	}

	const maxSpeedMPS = 130.0 * (1000.0 / 3600.0)

	calcH := func(p1, p2 graph.Point) float64 {
		if algo != AlgorithmAStar {
			return 0.0 // Dijkstra has no heuristic: h(n) = 0
		}
		if objective == ObjectiveShortest {
			return p1.DistanceTo(p2)
		}
		return p1.DistanceTo(p2) / maxSpeedMPS
	}

	forwardDist := make(map[uint32]float64)
	forwardEdge := make(map[uint32]uint32)
	forwardParent := make(map[uint32]uint32)
	forwardPQ := make(priorityQueue, 0)
	heap.Init(&forwardPQ)

	backwardDist := make(map[uint32]float64)
	backwardEdge := make(map[uint32]uint32)
	backwardParent := make(map[uint32]uint32)
	backwardPQ := make(priorityQueue, 0)
	heap.Init(&backwardPQ)

	targetPoint := g.Nodes[endNodeID].Point
	startPoint := g.Nodes[startNodeID].Point

	forwardDist[startNodeID] = 0
	forwardH := calcH(startPoint, targetPoint)
	heap.Push(&forwardPQ, &priorityItem{nodeID: startNodeID, priority: forwardH})

	backwardDist[endNodeID] = 0
	backwardH := calcH(targetPoint, startPoint)
	heap.Push(&backwardPQ, &priorityItem{nodeID: endNodeID, priority: backwardH})

	forwardVisited := make(map[uint32]bool)
	backwardVisited := make(map[uint32]bool)

	bestDistance := math.MaxFloat64
	var meetingNode uint32
	foundMeeting := false

	for forwardPQ.Len() > 0 || backwardPQ.Len() > 0 {
		if foundMeeting {
			canStop := true
			if forwardPQ.Len() > 0 && forwardPQ[0].priority < bestDistance {
				canStop = false
			}
			if backwardPQ.Len() > 0 && backwardPQ[0].priority < bestDistance {
				canStop = false
			}
			if canStop {
				break
			}
		}

		// Forward step
		if forwardPQ.Len() > 0 {
			fCurr := heap.Pop(&forwardPQ).(*priorityItem)
			fNode := fCurr.nodeID
			forwardVisited[fNode] = true

			if backwardVisited[fNode] {
				d := forwardDist[fNode] + backwardDist[fNode]
				if d < bestDistance {
					bestDistance = d
					meetingNode = fNode
					foundMeeting = true
				}
			}

			if int(fNode) < len(g.AdjForward) {
				for _, eIdx := range g.AdjForward[fNode] {
					edge := &g.Edges[eIdx]
					cost := ComputeEdgeWeight(edge, profile, withTraffic, avoidTolls, objective, penalties)
					if cost >= math.MaxFloat64 {
						continue
					}

					neighbor := edge.ToNode
					newDist := forwardDist[fNode] + cost
					if curDist, seen := forwardDist[neighbor]; !seen || newDist < curDist {
						forwardDist[neighbor] = newDist
						forwardEdge[neighbor] = eIdx
						forwardParent[neighbor] = fNode

						h := calcH(g.Nodes[neighbor].Point, targetPoint)
						heap.Push(&forwardPQ, &priorityItem{nodeID: neighbor, priority: newDist + h})

						if backwardVisited[neighbor] {
							d := newDist + backwardDist[neighbor]
							if d < bestDistance {
								bestDistance = d
								meetingNode = neighbor
								foundMeeting = true
							}
						}
					}
				}
			}
		}

		// Backward step
		if backwardPQ.Len() > 0 {
			bCurr := heap.Pop(&backwardPQ).(*priorityItem)
			bNode := bCurr.nodeID
			backwardVisited[bNode] = true

			if forwardVisited[bNode] {
				d := forwardDist[bNode] + backwardDist[bNode]
				if d < bestDistance {
					bestDistance = d
					meetingNode = bNode
					foundMeeting = true
				}
			}

			if int(bNode) < len(g.AdjBackward) {
				for _, eIdx := range g.AdjBackward[bNode] {
					edge := &g.Edges[eIdx]
					cost := ComputeEdgeWeight(edge, profile, withTraffic, avoidTolls, objective, penalties)
					if cost >= math.MaxFloat64 {
						continue
					}

					neighbor := edge.FromNode
					newDist := backwardDist[bNode] + cost
					if curDist, seen := backwardDist[neighbor]; !seen || newDist < curDist {
						backwardDist[neighbor] = newDist
						backwardEdge[neighbor] = eIdx
						backwardParent[neighbor] = bNode

						h := calcH(g.Nodes[neighbor].Point, startPoint)
						heap.Push(&backwardPQ, &priorityItem{nodeID: neighbor, priority: newDist + h})

						if forwardVisited[neighbor] {
							d := forwardDist[neighbor] + newDist
							if d < bestDistance {
								bestDistance = d
								meetingNode = neighbor
								foundMeeting = true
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
	return buildRouteResult(g, allEdges, profile, withTraffic, avoidTolls), true
}

// FindRoute calculates the default recommended route between two nodes using Bidirectional Dijkstra
func FindRoute(
	g *graph.Graph,
	startNodeID, endNodeID uint32,
	profile VehicleProfile,
	withTraffic, avoidTolls bool,
) (*RouteResult, bool) {
	if r, ok := FindRouteWithObjectiveAndAlgorithm(g, startNodeID, endNodeID, profile, withTraffic, avoidTolls, ObjectiveFastest, nil, AlgorithmBidirectionalDijkstra); ok {
		return r, true
	}
	return FindRouteWithObjectiveAndAlgorithm(g, startNodeID, endNodeID, profile, withTraffic, avoidTolls, ObjectiveShortest, nil, AlgorithmBidirectionalDijkstra)
}

// RouteSimilarity calculates the fraction of shared distance between two routes
func RouteSimilarity(r1, r2 *RouteResult, g *graph.Graph) float64 {
	if r1 == nil || r2 == nil || len(r1.EdgeIndices) == 0 || len(r2.EdgeIndices) == 0 {
		return 0.0
	}
	edgeSet := make(map[uint32]bool, len(r1.EdgeIndices))
	for _, eIdx := range r1.EdgeIndices {
		edgeSet[eIdx] = true
	}
	var sharedDist float64
	for _, eIdx := range r2.EdgeIndices {
		if edgeSet[eIdx] {
			sharedDist += g.Edges[eIdx].DistanceM
		}
	}
	minDist := r1.TotalDistanceMeters
	if r2.TotalDistanceMeters < minDist {
		minDist = r2.TotalDistanceMeters
	}
	if minDist <= 0 {
		return 1.0
	}
	return sharedDist / minDist
}

// computeRouteSummary identifies the most prominent named road(s) on the route, matching commercial GPS standards
func computeRouteSummary(allEdges []uint32, g *graph.Graph) string {
	roadLengths := make(map[string]float64)
	roadWeights := make(map[string]float64)
	firstOrder := make([]string, 0)
	seen := make(map[string]bool)

	for _, eIdx := range allEdges {
		edge := &g.Edges[eIdx]
		name := strings.TrimSpace(edge.RoadName)
		lower := strings.ToLower(name)
		if name == "" || lower == "unnamed road" || lower == "divider" || lower == "service road" {
			continue
		}
		if !seen[name] {
			seen[name] = true
			firstOrder = append(firstOrder, name)
		}
		roadLengths[name] += edge.DistanceM
		prominence := 1.0
		switch edge.RoadClass {
		case "motorway", "trunk", "expressway":
			prominence = 2.0
		case "primary":
			prominence = 1.6
		case "secondary":
			prominence = 1.3
		case "tertiary":
			if isArterialCollector(name) {
				prominence = 2.4
			} else {
				prominence = 1.1
			}
		default:
			prominence = 0.8
		}
		roadWeights[name] += edge.DistanceM * prominence
	}

	var bestName, secondBestName string
	var bestScore, secondScore float64
	for name, score := range roadWeights {
		if score > bestScore {
			secondBestName = bestName
			secondScore = bestScore
			bestScore = score
			bestName = name
		} else if score > secondScore {
			secondScore = score
			secondBestName = name
		}
	}

	if bestName == "" {
		return "via Road Network"
	}

	// If second best has substantial distance (> 800m and >= 40% of best), include both in order of traversal
	if secondBestName != "" && roadLengths[secondBestName] >= 800.0 && secondScore >= bestScore*0.40 {
		var first, second string
		for _, name := range firstOrder {
			if name == bestName && first == "" {
				first = bestName
				second = secondBestName
				break
			} else if name == secondBestName && first == "" {
				first = secondBestName
				second = bestName
				break
			}
		}
		if first != "" && second != "" {
			return fmt.Sprintf("via %s and %s", first, second)
		}
	}

	return "via " + bestName
}

// BuildCorridorPenalties creates edge penalties for alternative route computation,
// protecting terminal departure and arrival convergence zones (~150m-250m) and short junction links (< 25m)
// so that alternative routes branch onto genuine distinct corridors while remaining on clean, straight main road lines
// without bizarre micro-detours or crossroad kinks near intersections.
func BuildCorridorPenalties(routes []*RouteResult, g *graph.Graph, penaltyFactor float64) map[uint32]float64 {
	penalties := make(map[uint32]float64)
	for _, r := range routes {
		if r == nil || len(r.EdgeIndices) == 0 {
			continue
		}
		// If route has only 1 or 2 edges (very short or direct shortcut), penalize all edges
		if len(r.EdgeIndices) <= 2 {
			for _, eIdx := range r.EdgeIndices {
				penalties[g.Edges[eIdx].ID] = penaltyFactor
			}
			continue
		}
		totalDist := r.TotalDistanceMeters
		startProtectDist := math.Min(450.0, totalDist*0.25)
		endProtectDist := math.Min(350.0, totalDist*0.25)

		var cumulDist float64
		for _, eIdx := range r.EdgeIndices {
			edge := &g.Edges[eIdx]
			edgeDist := edge.DistanceM
			distFromEnd := totalDist - (cumulDist + edgeDist)

			isProtected := cumulDist < startProtectDist || distFromEnd < endProtectDist || edgeDist < 25.0
			if !isProtected {
				penalties[edge.ID] = penaltyFactor
			}
			cumulDist += edgeDist
		}
	}

	// Discourage residential streets from being chosen as bypass shortcuts around penalized arterial corridors
	for idx := range g.Edges {
		edge := &g.Edges[idx]
		if edge.RoadClass == "residential" || edge.RoadClass == "living_street" {
			if penalties[edge.ID] < 2.2 {
				penalties[edge.ID] = 2.2
			}
		}
	}

	return penalties
}

// FindAlternativeRoutes computes up to maxRoutes distinct options using default Bidirectional Dijkstra
func FindAlternativeRoutes(
	g *graph.Graph,
	startNodeID, endNodeID uint32,
	profile VehicleProfile,
	withTraffic, avoidTolls bool,
	maxRoutes int,
) []*RouteResult {
	return FindAlternativeRoutesWithAlgorithm(g, startNodeID, endNodeID, profile, withTraffic, avoidTolls, maxRoutes, AlgorithmBidirectionalDijkstra)
}

// FindAlternativeRoutesWithAlgorithm computes up to maxRoutes distinct options using the specified algorithm (Bidirectional Dijkstra, Unidirectional Dijkstra, or A*)
func FindAlternativeRoutesWithAlgorithm(
	g *graph.Graph,
	startNodeID, endNodeID uint32,
	profile VehicleProfile,
	withTraffic, avoidTolls bool,
	maxRoutes int,
	algo RoutingAlgorithm,
) []*RouteResult {
	if algo == "" {
		algo = AlgorithmBidirectionalDijkstra
	}
	if maxRoutes < 1 {
		maxRoutes = 1
	}
	routes := make([]*RouteResult, 0, maxRoutes)

	// 1. Route 1: Fastest Recommended Route (Primary)
	r1, ok1 := FindRouteWithObjectiveAndAlgorithm(g, startNodeID, endNodeID, profile, withTraffic, avoidTolls, ObjectiveFastest, nil, algo)
	if !ok1 {
		r1, ok1 = FindRouteWithObjectiveAndAlgorithm(g, startNodeID, endNodeID, profile, withTraffic, avoidTolls, ObjectiveShortest, nil, algo)
		if !ok1 {
			return routes
		}
	}
	routes = append(routes, r1)
	if maxRoutes == 1 {
		return routes
	}

	// Maximum allowable alternative detour:
	// For short trips (<= 2.5 km), limit detour to min(1.35x, +500m) to discard long winding detours
	// For longer trips (> 2.5 km), allow up to 1.50x
	var maxAllowedDist float64
	if r1.TotalDistanceMeters <= 2500.0 {
		maxAllowedDist = math.Min(r1.TotalDistanceMeters*1.35, r1.TotalDistanceMeters+500.0)
	} else {
		maxAllowedDist = r1.TotalDistanceMeters * 1.50
	}

	// Adaptive similarity threshold: 0.80 for short/medium trips, 0.85 for long trips (> 10 km)
	// where shared terminal access corridors are physically unavoidable
	maxSimilarity := 0.80
	if r1.TotalDistanceMeters > 10000.0 {
		maxSimilarity = 0.85
	}

	tooSimilar := func(candidate *RouteResult) bool {
		for _, ex := range routes {
			if RouteSimilarity(ex, candidate, g) >= maxSimilarity {
				return true
			}
		}
		return false
	}

	// 2. For medium/long city trips (> 4km), first look for a mid-corridor arterial fork
	// Protect the initial departure radial (e.g. Atal Bridge -> Pramukh Swami Flyover through L&T Circle) up to ~3.3km
	if r1.TotalDistanceMeters > 4000.0 {
		radialProt := math.Min(3320.0, r1.TotalDistanceMeters*0.22)
		endArc := math.Min(5050.0, r1.TotalDistanceMeters*0.35)
		penaltiesFork := make(map[uint32]float64)
		var cumul float64
		for _, eIdx := range r1.EdgeIndices {
			edge := &g.Edges[eIdx]
			cumul += edge.DistanceM
			if cumul > radialProt && cumul < endArc {
				penaltiesFork[edge.ID] = 4.0
			}
		}

		rFork, okFork := FindRouteWithObjectiveAndAlgorithm(g, startNodeID, endNodeID, profile, withTraffic, avoidTolls, ObjectiveFastest, penaltiesFork, algo)
		if !okFork || rFork.TotalDistanceMeters > maxAllowedDist || tooSimilar(rFork) {
			rFork, okFork = FindRouteWithObjectiveAndAlgorithm(g, startNodeID, endNodeID, profile, withTraffic, avoidTolls, ObjectiveShortest, penaltiesFork, algo)
		}
		if okFork && rFork.TotalDistanceMeters <= maxAllowedDist && !tooSimilar(rFork) {
			routes = append(routes, rFork)
		}
	}

	if maxRoutes <= len(routes) {
		return routes
	}

	// 3. Next, look for independent departure corridor alternatives
	penaltiesDepart := BuildCorridorPenalties(routes, g, 2.2)
	rDepart, okDepart := FindRouteWithObjectiveAndAlgorithm(g, startNodeID, endNodeID, profile, withTraffic, avoidTolls, ObjectiveFastest, penaltiesDepart, algo)
	if !okDepart || rDepart.TotalDistanceMeters > maxAllowedDist || tooSimilar(rDepart) {
		rDepart, okDepart = FindRouteWithObjectiveAndAlgorithm(g, startNodeID, endNodeID, profile, withTraffic, avoidTolls, ObjectiveShortest, penaltiesDepart, algo)
	}
	if okDepart && rDepart.TotalDistanceMeters <= maxAllowedDist && !tooSimilar(rDepart) {
		routes = append(routes, rDepart)
	}

	if maxRoutes <= len(routes) {
		return routes
	}

	// 4. If we still need more routes, penalize all found routes
	penaltiesAll := BuildCorridorPenalties(routes, g, 2.5)
	rAll, okAll := FindRouteWithObjectiveAndAlgorithm(g, startNodeID, endNodeID, profile, withTraffic, avoidTolls, ObjectiveFastest, penaltiesAll, algo)
	if !okAll || rAll.TotalDistanceMeters > maxAllowedDist || tooSimilar(rAll) {
		rAll, okAll = FindRouteWithObjectiveAndAlgorithm(g, startNodeID, endNodeID, profile, withTraffic, avoidTolls, ObjectiveShortest, penaltiesAll, algo)
	}

	if okAll && rAll.TotalDistanceMeters <= maxAllowedDist && !tooSimilar(rAll) {
		routes = append(routes, rAll)
	} else {
		penaltiesAllHigher := BuildCorridorPenalties(routes, g, 3.5)
		rAllH, okAllH := FindRouteWithObjectiveAndAlgorithm(g, startNodeID, endNodeID, profile, withTraffic, avoidTolls, ObjectiveShortest, penaltiesAllHigher, algo)
		if !okAllH || rAllH.TotalDistanceMeters > maxAllowedDist || tooSimilar(rAllH) {
			rAllH, okAllH = FindRouteWithObjectiveAndAlgorithm(g, startNodeID, endNodeID, profile, withTraffic, avoidTolls, ObjectiveFastest, penaltiesAllHigher, algo)
		}
		if okAllH && rAllH.TotalDistanceMeters <= maxAllowedDist && !tooSimilar(rAllH) {
			routes = append(routes, rAllH)
		}
	}

	return routes
}

// CalculateBearing calculates the compass bearing from p1 to p2 in degrees (0-360)
func CalculateBearing(p1, p2 graph.Point) float64 {
	lat1 := p1.Lat * (math.Pi / 180.0)
	lat2 := p2.Lat * (math.Pi / 180.0)
	dLng := (p2.Lng - p1.Lng) * (math.Pi / 180.0)

	y := math.Sin(dLng) * math.Cos(lat2)
	x := math.Cos(lat1)*math.Sin(lat2) - math.Sin(lat1)*math.Cos(lat2)*math.Cos(dLng)

	bearing := math.Atan2(y, x) * (180.0 / math.Pi)
	if bearing < 0 {
		bearing += 360.0
	}
	return bearing
}

func calculateModifier(bearing1, bearing2 float64) string {
	diff := bearing2 - bearing1
	for diff < -180 {
		diff += 360
	}
	for diff > 180 {
		diff -= 360
	}

	switch {
	case diff >= -20 && diff <= 20:
		return "straight"
	case diff > 20 && diff <= 60:
		return "slight right"
	case diff > 60 && diff <= 120:
		return "right"
	case diff > 120 && diff <= 165:
		return "sharp right"
	case diff < -20 && diff >= -60:
		return "slight left"
	case diff < -60 && diff >= -120:
		return "left"
	case diff < -120 && diff >= -165:
		return "sharp left"
	default:
		return "u-turn"
	}
}

func generateInstruction(mType, modifier, roadName string) string {
	isFlyover := strings.Contains(strings.ToLower(roadName), "flyover") || strings.Contains(strings.ToLower(roadName), "bridge")
	if mType == "depart" {
		if isFlyover {
			return "Depart via " + roadName
		}
		return "Depart on " + roadName
	}
	if isFlyover {
		if modifier != "" && modifier != "straight" {
			return "Turn " + modifier + " onto " + roadName
		}
		return "Take " + roadName
	}
	if modifier == "straight" || modifier == "" {
		return "Continue straight on " + roadName
	}
	return "Turn " + modifier + " onto " + roadName
}

// aggregateRouteSteps merges consecutive micro-segments along the same street/flyover into clean turn-by-turn guidance
func aggregateRouteSteps(rawSteps []RouteLegStep) []RouteLegStep {
	if len(rawSteps) == 0 {
		return rawSteps
	}

	aggregated := make([]RouteLegStep, 0, len(rawSteps))
	current := rawSteps[0]

	for i := 1; i < len(rawSteps); i++ {
		next := rawSteps[i]

		sameRoad := strings.EqualFold(strings.TrimSpace(current.RoadName), strings.TrimSpace(next.RoadName))
		isStraight := next.Maneuver.Modifier == "straight" || next.Maneuver.Modifier == ""

		if sameRoad && isStraight {
			// Merge straight continuous segments on the same road
			current.DistanceMeters += next.DistanceMeters
			current.DurationSeconds += next.DurationSeconds
			current.Weight += next.Weight
			current.Maneuver.BearingAfter = next.Maneuver.BearingAfter
		} else {
			// Finalize current step and advance
			current.DistanceMeters = math.Round(current.DistanceMeters*10) / 10
			current.DurationSeconds = math.Round(current.DurationSeconds*10) / 10
			current.Weight = math.Round(current.Weight*10) / 10
			aggregated = append(aggregated, current)
			current = next
		}
	}

	current.DistanceMeters = math.Round(current.DistanceMeters*10) / 10
	current.DurationSeconds = math.Round(current.DurationSeconds*10) / 10
	current.Weight = math.Round(current.Weight*10) / 10
	aggregated = append(aggregated, current)

	return aggregated
}
