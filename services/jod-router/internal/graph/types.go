package graph

import (
	"encoding/gob"
	"math"
	"os"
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
