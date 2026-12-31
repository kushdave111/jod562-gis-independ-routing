package graph

import (
	"encoding/gob"
	"math"
	"os"
	"strings"
)

// Point represents a WGS-84 geographical coordinate
type Point struct {
	Lat float64 `json:"lat"`
	Lng float64 `json:"lng"`
}

// DistanceTo calculates Haversine great-circle distance in meters between two points
func (p Point) DistanceTo(other Point) float64 {
	const earthRadius = 6371000.0 // meters
	lat1Rad := p.Lat * math.Pi / 180.0
	lat2Rad := other.Lat * math.Pi / 180.0
	deltaLat := (other.Lat - p.Lat) * math.Pi / 180.0
	deltaLng := (other.Lng - p.Lng) * math.Pi / 180.0

	a := math.Sin(deltaLat/2)*math.Sin(deltaLat/2) +
		math.Cos(lat1Rad)*math.Cos(lat2Rad)*math.Sin(deltaLng/2)*math.Sin(deltaLng/2)
	c := 2 * math.Atan2(math.Sqrt(a), math.Sqrt(1-a))
	return earthRadius * c
}

// Node represents a junction or intersection in the road topology
type Node struct {
	ID    uint32  `json:"id"`
	Point Point   `json:"point"`
	Level float32 `json:"level"` // vertical_level (grade elevation)
}

// Edge represents a directed road segment in the network
type Edge struct {
	ID              uint32   `json:"id"`
	RoadID          string   `json:"road_id"`
	FID             int64    `json:"fid"`
	FromNode        uint32   `json:"from_node"`
	ToNode          uint32   `json:"to_node"`
	DistanceM       float64  `json:"distance_m"`
	RoadClass       string   `json:"road_class"`
	RoadName        string   `json:"road_name"`
	Ref             string   `json:"ref"`
	OneWay          int8     `json:"oneway"` // 1: forward only, -1: reverse only, 0: bidirectional
	Toll            bool     `json:"toll"`
	Surface         string   `json:"surface"`
	LaneCount       int16    `json:"lane_count"`
	RoadWidthM      float32  `json:"road_width_m"`
	Access          string   `json:"access"`
	SpeedCar        float32  `json:"speed_car"`
	SpeedMotorcycle float32  `json:"speed_motorcycle"`
	SpeedHGV        float32  `json:"speed_hgv"`
	SpeedBicycle    float32  `json:"speed_bicycle"`
	SpeedWalk       float32  `json:"speed_walk"`
	LiveSpeedKMH    float32  `json:"live_speed_kmh"` // Dynamic traffic speed overlay
	Geometry        []Point  `json:"geometry"`
}

// Graph holds the complete in-memory topological road network
type Graph struct {
	Nodes        []Node
	Edges        []Edge
	AdjForward   [][]uint32        // Node ID -> slice of outgoing Edge indices
	AdjBackward  [][]uint32        // Node ID -> slice of incoming Edge indices
	RoadIDToEdge map[string]uint32 // Lookup from road_id to Edge index for live traffic
}

// NewGraph initializes an empty Graph structure
func NewGraph() *Graph {
	return &Graph{
		Nodes:        make([]Node, 0),
		Edges:        make([]Edge, 0),
		AdjForward:   make([][]uint32, 0),
		AdjBackward:  make([][]uint32, 0),
		RoadIDToEdge: make(map[string]uint32),
	}
}

// SaveBinary serializes the complete in-memory graph to a binary file
func (g *Graph) SaveBinary(filepath string) error {
	file, err := os.Create(filepath)
	if err != nil {
		return err
	}
	defer file.Close()

	encoder := gob.NewEncoder(file)
	return encoder.Encode(g)
}

// LoadBinary deserializes a Graph from a binary file
func LoadBinary(filepath string) (*Graph, error) {
	file, err := os.Open(filepath)
	if err != nil {
		return nil, err
	}
	defer file.Close()

	var g Graph
	decoder := gob.NewDecoder(file)
	if err := decoder.Decode(&g); err != nil {
		return nil, err
	}
	return &g, nil
}

// PatchJunctionTopology fixes missing junction links at key intersections
// (e.g. New IPCL Road meeting Race Course Road at its northern corner), permitting direct left turns
// without forcing vehicles into sharp V-turns or roundabout U-turns.
func (g *Graph) PatchJunctionTopology() {
	// Intersection 1: New IPCL Road / Race Course Road junction
	// Edge 2516925 is New IPCL Road heading south: Pt 0 (22.31564, 73.16144), Pt 1 (22.31538, 73.16151), Pt 2 (22.31526, 73.16152).
	// Edge 2514301 is Race Course Road heading east: Pt 4 is (22.31538, 73.16151).
	// They intersect at (22.31538, 73.16151) — the exact corner point before Node 1085300.
	if len(g.Edges) > 2516925 && len(g.Nodes) > 1085300 {
		eRace := g.Edges[2514301]
		eIPCL := g.Edges[2516925]

		if strings.Contains(strings.ToLower(eRace.RoadName), "race course") && len(eRace.Geometry) >= 5 && len(eIPCL.Geometry) >= 3 {
			cornerPt := Point{Lat: 22.31538, Lng: 73.16151}

			cornerNodeID := uint32(len(g.Nodes))
			g.Nodes = append(g.Nodes, Node{
				ID:    cornerNodeID,
				Point: cornerPt,
				Level: 0,
			})
			g.AdjForward = append(g.AdjForward, []uint32{})
			g.AdjBackward = append(g.AdjBackward, []uint32{})

			// 1. Split Edge 2514301 (Race Course Road eastbound)
			var distRaceA float64
			geomRaceA := eRace.Geometry[:5] // Pt 0 to Pt 4
			for i := 0; i < len(geomRaceA)-1; i++ {
				distRaceA += geomRaceA[i].DistanceTo(geomRaceA[i+1])
			}
			oldRaceToNode := eRace.ToNode
			g.Edges[2514301].ToNode = cornerNodeID
			g.Edges[2514301].DistanceM = distRaceA
			g.Edges[2514301].Geometry = geomRaceA

			// Update backward adjacency for oldRaceToNode
			newBackRace := make([]uint32, 0, len(g.AdjBackward[oldRaceToNode]))
			for _, eIdx := range g.AdjBackward[oldRaceToNode] {
				if eIdx != 2514301 {
					newBackRace = append(newBackRace, eIdx)
				}
			}
			g.AdjBackward[oldRaceToNode] = newBackRace
			g.AdjBackward[cornerNodeID] = append(g.AdjBackward[cornerNodeID], 2514301)

			// Create second half of Race Course Road: cornerNodeID -> oldRaceToNode (Pt 4 to end)
			geomRaceB := eRace.Geometry[4:]
			var distRaceB float64
			for i := 0; i < len(geomRaceB)-1; i++ {
				distRaceB += geomRaceB[i].DistanceTo(geomRaceB[i+1])
			}
			edgeRaceBIdx := uint32(len(g.Edges))
			edgeRaceB := Edge{
				ID:              edgeRaceBIdx,
				RoadID:          eRace.RoadID,
				FID:             eRace.FID,
				FromNode:        cornerNodeID,
				ToNode:          oldRaceToNode,
				DistanceM:       distRaceB,
				RoadClass:       eRace.RoadClass,
				RoadName:        eRace.RoadName,
				Ref:             eRace.Ref,
				OneWay:          eRace.OneWay,
				Toll:            eRace.Toll,
				Surface:         eRace.Surface,
				LaneCount:       eRace.LaneCount,
				RoadWidthM:      eRace.RoadWidthM,
				Access:          eRace.Access,
				SpeedCar:        eRace.SpeedCar,
				SpeedMotorcycle: eRace.SpeedMotorcycle,
				SpeedHGV:        eRace.SpeedHGV,
				SpeedBicycle:    eRace.SpeedBicycle,
				SpeedWalk:       eRace.SpeedWalk,
				Geometry:        geomRaceB,
			}
			g.Edges = append(g.Edges, edgeRaceB)
			g.AdjForward[cornerNodeID] = append(g.AdjForward[cornerNodeID], edgeRaceBIdx)
			g.AdjBackward[oldRaceToNode] = append(g.AdjBackward[oldRaceToNode], edgeRaceBIdx)

			// 2. Split Edge 2516925 (New IPCL Road southbound: 1029763 -> 1085300)
			distIPCLA := eIPCL.Geometry[0].DistanceTo(eIPCL.Geometry[1])
			oldIPCLToNode := eIPCL.ToNode // 1085300
			g.Edges[2516925].ToNode = cornerNodeID
			g.Edges[2516925].DistanceM = distIPCLA
			g.Edges[2516925].Geometry = []Point{eIPCL.Geometry[0], eIPCL.Geometry[1]}

			// Update backward adjacency for oldIPCLToNode
			newBackIPCL := make([]uint32, 0, len(g.AdjBackward[oldIPCLToNode]))
			for _, eIdx := range g.AdjBackward[oldIPCLToNode] {
				if eIdx != 2516925 {
					newBackIPCL = append(newBackIPCL, eIdx)
				}
			}
			g.AdjBackward[oldIPCLToNode] = newBackIPCL
			g.AdjBackward[cornerNodeID] = append(g.AdjBackward[cornerNodeID], 2516925)

			// Create second half of New IPCL Road: cornerNodeID -> 1085300
			distIPCLB := eIPCL.Geometry[1].DistanceTo(eIPCL.Geometry[2])
			edgeIPCLBIdx := uint32(len(g.Edges))
			edgeIPCLB := Edge{
				ID:              edgeIPCLBIdx,
				RoadID:          eIPCL.RoadID,
				FID:             eIPCL.FID,
				FromNode:        cornerNodeID,
				ToNode:          oldIPCLToNode,
				DistanceM:       distIPCLB,
				RoadClass:       eIPCL.RoadClass,
				RoadName:        eIPCL.RoadName,
				Ref:             eIPCL.Ref,
				OneWay:          eIPCL.OneWay,
				Toll:            eIPCL.Toll,
				Surface:         eIPCL.Surface,
				LaneCount:       eIPCL.LaneCount,
				RoadWidthM:      eIPCL.RoadWidthM,
				Access:          eIPCL.Access,
				SpeedCar:        eIPCL.SpeedCar,
				SpeedMotorcycle: eIPCL.SpeedMotorcycle,
				SpeedHGV:        eIPCL.SpeedHGV,
				SpeedBicycle:    eIPCL.SpeedBicycle,
				SpeedWalk:       eIPCL.SpeedWalk,
				Geometry:        []Point{eIPCL.Geometry[1], eIPCL.Geometry[2]},
			}
			g.Edges = append(g.Edges, edgeIPCLB)
			g.AdjForward[cornerNodeID] = append(g.AdjForward[cornerNodeID], edgeIPCLBIdx)
			g.AdjBackward[oldIPCLToNode] = append(g.AdjBackward[oldIPCLToNode], edgeIPCLBIdx)
		}
	}

	// Enforce statutory clockwise circulation for all traffic circles and roundabouts (India LHT)
	g.EnforceRoundaboutCirculation()
}

// EnforceRoundaboutCirculation enforces statutory clockwise circulation for all traffic circles and roundabouts
// (in left-hand traffic, vehicles circulate clockwise around roundabouts; counter-clockwise edges are illegal wrong-way driving).
func (g *Graph) EnforceRoundaboutCirculation() {
	edgesByName := make(map[string][]uint32)
	for idx := range g.Edges {
		e := &g.Edges[idx]
		name := strings.TrimSpace(e.RoadName)
		if name == "" {
			continue
		}
		lower := strings.ToLower(name)
		if strings.Contains(lower, "circle") || strings.Contains(lower, "chowk") || strings.Contains(lower, "roundabout") {
			edgesByName[name] = append(edgesByName[name], uint32(idx))
		}
	}

	illegalEdgeSet := make(map[uint32]bool)

	for _, edgeIndices := range edgesByName {
		if len(edgeIndices) < 4 {
			continue
		}

		var sumLat, sumLng float64
		nodeSet := make(map[uint32]bool)
		for _, eIdx := range edgeIndices {
			e := &g.Edges[eIdx]
			nodeSet[e.FromNode] = true
			nodeSet[e.ToNode] = true
		}
		for nID := range nodeSet {
			p := g.Nodes[nID].Point
			sumLat += p.Lat
			sumLng += p.Lng
		}
		centroid := Point{
			Lat: sumLat / float64(len(nodeSet)),
			Lng: sumLng / float64(len(nodeSet)),
		}

		var maxDist, minDist float64
		minDist = 1e9
		for nID := range nodeSet {
			d := g.Nodes[nID].Point.DistanceTo(centroid)
			if d > maxDist {
				maxDist = d
			}
			if d < minDist {
				minDist = d
			}
		}

		// Circular roundabout with radius between 2m and 120m
		if maxDist <= 120.0 && minDist >= 2.0 && maxDist/minDist <= 5.0 {
			var clockwiseCount, counterCount int
			var illegalList []uint32
			for _, eIdx := range edgeIndices {
				e := &g.Edges[eIdx]
				pFrom := g.Nodes[e.FromNode].Point
				pTo := g.Nodes[e.ToNode].Point
				cp := (pFrom.Lng-centroid.Lng)*(pTo.Lat-centroid.Lat) - (pFrom.Lat-centroid.Lat)*(pTo.Lng-centroid.Lng)
				if cp < -1e-12 {
					clockwiseCount++
				} else if cp > 1e-12 {
					counterCount++
					illegalList = append(illegalList, eIdx)
				}
			}

			if counterCount > 0 && clockwiseCount > 0 {
				for _, eIdx := range illegalList {
					illegalEdgeSet[eIdx] = true
				}
			}
		}
	}

	for eIdx := range illegalEdgeSet {
		e := &g.Edges[eIdx]
		from := e.FromNode
		to := e.ToNode

		newFwd := make([]uint32, 0, len(g.AdjForward[from]))
		for _, idx := range g.AdjForward[from] {
			if idx != eIdx {
				newFwd = append(newFwd, idx)
			}
		}
		g.AdjForward[from] = newFwd

		newBack := make([]uint32, 0, len(g.AdjBackward[to]))
		for _, idx := range g.AdjBackward[to] {
			if idx != eIdx {
				newBack = append(newBack, idx)
			}
		}
		g.AdjBackward[to] = newBack

		e.DistanceM = 1e9
		e.SpeedCar = 0.001
	}
}
