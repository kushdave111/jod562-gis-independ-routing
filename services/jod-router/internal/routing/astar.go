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
	Geometry             []graph.Point  `json:"geometry"`
	Steps                []RouteLegStep `json:"steps"`
	RoadIDs              []string       `json:"road_ids"`
}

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
		// Statutory Gujarat rule: 2-wheelers banned on expressways
		if edge.RoadClass == "expressway" || edge.RoadClass == "motorway" {
			return math.MaxFloat64
		}
	case ProfileTruck:
		speedKMH = float64(edge.SpeedHGV)
		if speedKMH == 0 {
			speedKMH = float64(edge.SpeedCar) * 0.75
		}
	case ProfileBicycle:
		speedKMH = float64(edge.SpeedBicycle)
		if edge.RoadClass == "motorway" || edge.RoadClass == "expressway" {
			return math.MaxFloat64
		}
	case ProfileWalk:
		speedKMH = float64(edge.SpeedWalk)
		if edge.SpeedWalk == 0 || edge.RoadClass == "motorway" || edge.RoadClass == "expressway" {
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
		durationSec *= 0.95
	case "residential", "living_street":
		durationSec *= 1.15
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
		pt := g.Nodes[startNodeID].Point
		return &RouteResult{
			TotalDistanceMeters:  0,
			TotalDurationSeconds: 0,
			Geometry:             []graph.Point{pt},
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
	forwardH := startPoint.DistanceTo(targetPoint) / maxSpeedMPS
	heap.Push(&forwardPQ, &priorityItem{nodeID: startNodeID, priority: forwardH})

	backwardDist[endNodeID] = 0
	backwardH := targetPoint.DistanceTo(startPoint) / maxSpeedMPS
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
					cost := ComputeEdgeCost(edge, profile, withTraffic, avoidTolls)
					if cost >= math.MaxFloat64 {
						continue
					}

					neighbor := edge.ToNode
					newDist := forwardDist[fNode] + cost
					if curDist, seen := forwardDist[neighbor]; !seen || newDist < curDist {
						forwardDist[neighbor] = newDist
						forwardEdge[neighbor] = eIdx
						forwardParent[neighbor] = fNode

						h := g.Nodes[neighbor].Point.DistanceTo(targetPoint) / maxSpeedMPS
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
					cost := ComputeEdgeCost(edge, profile, withTraffic, avoidTolls)
					if cost >= math.MaxFloat64 {
						continue
					}

					neighbor := edge.FromNode
					newDist := backwardDist[bNode] + cost
					if curDist, seen := backwardDist[neighbor]; !seen || newDist < curDist {
						backwardDist[neighbor] = newDist
						backwardEdge[neighbor] = eIdx
						backwardParent[neighbor] = bNode

						h := g.Nodes[neighbor].Point.DistanceTo(startPoint) / maxSpeedMPS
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

	result := &RouteResult{
		TotalDistanceMeters:  0,
		TotalDurationSeconds: 0,
		Geometry:             make([]graph.Point, 0),
		Steps:                make([]RouteLegStep, 0),
		RoadIDs:              make([]string, 0),
	}

	var prevBearing float64
	for i, eIdx := range allEdges {
		edge := &g.Edges[eIdx]
		cost := ComputeEdgeCost(edge, profile, withTraffic, avoidTolls)

		result.TotalDistanceMeters += edge.DistanceM
		result.TotalDurationSeconds += cost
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
				DistanceMeters:  math.Round(edge.DistanceM*10) / 10,
				DurationSeconds: math.Round(cost*10) / 10,
				Weight:          math.Round(cost*10) / 10,
				Maneuver: StepManeuver{
					Type:          maneuverType,
					Modifier:      modifier,
					BearingBefore: math.Round(prevBearing),
					BearingAfter:  math.Round(bearing),
					Location:      [2]float64{startPt.Lng, startPt.Lat},
				},
			}
			result.Steps = append(result.Steps, step)
			prevBearing = bearing
		}
	}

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

	result.TotalDistanceMeters = math.Round(result.TotalDistanceMeters*10) / 10
	result.TotalDurationSeconds = math.Round(result.TotalDurationSeconds*10) / 10

	return result, true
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
	if mType == "depart" {
		return "Depart on " + roadName
	}
	if modifier == "straight" {
		return "Continue straight on " + roadName
	}
	return "Turn " + modifier + " onto " + roadName
}
