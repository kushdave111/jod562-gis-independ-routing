package routing

import (
	"math"
	"testing"

	"jod-router/internal/graph"
)

func TestBidirectionalAStar(t *testing.T) {
	// Create a simple synthetic graph:
	// Node 0 (0, 0) ---> Edge 0 ---> Node 1 (0, 0.01) ---> Edge 1 ---> Node 2 (0, 0.02)
	//                  \                                              /
	//                   \----------------> Edge 2 -------------------/ (Highway shortcut)
	g := graph.NewGraph()

	g.Nodes = []graph.Node{
		{ID: 0, Point: graph.Point{Lat: 23.00, Lng: 72.50}, Level: 0},
		{ID: 1, Point: graph.Point{Lat: 23.01, Lng: 72.50}, Level: 0},
		{ID: 2, Point: graph.Point{Lat: 23.02, Lng: 72.50}, Level: 0},
	}

	dist01 := g.Nodes[0].Point.DistanceTo(g.Nodes[1].Point)
	dist12 := g.Nodes[1].Point.DistanceTo(g.Nodes[2].Point)
	dist02 := g.Nodes[0].Point.DistanceTo(g.Nodes[2].Point)

	g.Edges = []graph.Edge{
		{
			ID: 0, RoadID: "road_0_1", FromNode: 0, ToNode: 1, DistanceM: dist01,
			RoadClass: "primary", RoadName: "Main Street", OneWay: 1,
			SpeedCar: 50, SpeedMotorcycle: 50, SpeedHGV: 40, SpeedBicycle: 15, SpeedWalk: 5,
			Geometry: []graph.Point{g.Nodes[0].Point, g.Nodes[1].Point},
		},
		{
			ID: 1, RoadID: "road_1_2", FromNode: 1, ToNode: 2, DistanceM: dist12,
			RoadClass: "primary", RoadName: "Main Street Cont", OneWay: 1,
			SpeedCar: 50, SpeedMotorcycle: 50, SpeedHGV: 40, SpeedBicycle: 15, SpeedWalk: 5,
			Geometry: []graph.Point{g.Nodes[1].Point, g.Nodes[2].Point},
		},
		{
			ID: 2, RoadID: "road_highway", FromNode: 0, ToNode: 2, DistanceM: dist02,
			RoadClass: "expressway", RoadName: "Express Bypass", OneWay: 1,
			SpeedCar: 100, SpeedMotorcycle: 80, SpeedHGV: 60, SpeedBicycle: 0, SpeedWalk: 0,
			Geometry: []graph.Point{g.Nodes[0].Point, g.Nodes[2].Point},
		},
	}

	g.AdjForward = [][]uint32{
		{0, 2}, // Node 0 has edges 0 and 2
		{1},    // Node 1 has edge 1
		{},     // Node 2 has no outgoing edges
	}
	g.AdjBackward = [][]uint32{
		{},     // Node 0
		{0},    // Node 1 came from 0
		{1, 2}, // Node 2 came from 1 and 2
	}

	// 1. Test Car Routing (Should take fast Highway shortcut)
	routeCar, foundCar := FindRoute(g, 0, 2, ProfileCar, false, false)
	if !foundCar {
		t.Fatalf("Expected route for car, but none found")
	}
	if routeCar.TotalDistanceMeters <= 0 || routeCar.TotalDurationSeconds <= 0 {
		t.Errorf("Invalid distance/duration: %+v", routeCar)
	}
	if len(routeCar.RoadIDs) != 1 || routeCar.RoadIDs[0] != "road_highway" {
		t.Errorf("Car should have chosen highway shortcut, got: %v", routeCar.RoadIDs)
	}

	// 2. Test Walk Routing (Highway not allowed for pedestrians SpeedWalk=0)
	routeWalk, foundWalk := FindRoute(g, 0, 2, ProfileWalk, false, false)
	if !foundWalk {
		t.Fatalf("Expected route for walk, but none found")
	}
	// Walk should take primary street (edges 0 and 1)
	if len(routeWalk.RoadIDs) != 2 {
		t.Errorf("Walk should have taken primary streets via Node 1, got: %v", routeWalk.RoadIDs)
	}

	// 3. Test One-way Restriction (Node 2 to Node 0 should fail because all edges are forward only)
	_, foundReverse := FindRoute(g, 2, 0, ProfileCar, false, false)
	if foundReverse {
		t.Errorf("Reverse route should not be found due to oneway restrictions")
	}

	// 4. Test Alternative Routes generation (Up to 3 routes)
	routes := FindAlternativeRoutes(g, 0, 2, ProfileCar, false, false, 3)
	if len(routes) < 2 {
		t.Fatalf("Expected at least 2 distinct routes (direct highway + via node 1), got %d", len(routes))
	}
	if routes[0].Summary == "" {
		t.Errorf("Expected route 0 to have a non-empty summary, got empty")
	}
	if len(routes[0].EdgeIndices) == 0 {
		t.Errorf("Expected route 0 to have EdgeIndices recorded")
	}

	// 5. Test Dijkstra Algorithms explicitly
	// 5a. Bidirectional Dijkstra
	routeBiDijk, foundBi := FindRouteWithObjectiveAndAlgorithm(g, 0, 2, ProfileCar, false, false, ObjectiveFastest, nil, AlgorithmBidirectionalDijkstra)
	if !foundBi || routeBiDijk.TotalDistanceMeters <= 0 {
		t.Errorf("Bidirectional Dijkstra failed to find path")
	}

	// 5b. Unidirectional Dijkstra
	routeUniDijk, foundUni := FindRouteWithObjectiveAndAlgorithm(g, 0, 2, ProfileCar, false, false, ObjectiveFastest, nil, AlgorithmDijkstra)
	if !foundUni || routeUniDijk.TotalDistanceMeters <= 0 {
		t.Errorf("Unidirectional Dijkstra failed to find path")
	}

	// 5c. Bidirectional A*
	routeAStar, foundAStar := FindRouteWithObjectiveAndAlgorithm(g, 0, 2, ProfileCar, false, false, ObjectiveFastest, nil, AlgorithmAStar)
	if !foundAStar || routeAStar.TotalDistanceMeters <= 0 {
		t.Errorf("Bidirectional A* failed to find path")
	}

	// Verify all algorithms agree on the optimal shortest route
	if math.Abs(routeBiDijk.TotalDistanceMeters-routeUniDijk.TotalDistanceMeters) > 0.001 {
		t.Errorf("Bi-Dijkstra and Uni-Dijkstra distance mismatch: %f vs %f", routeBiDijk.TotalDistanceMeters, routeUniDijk.TotalDistanceMeters)
	}
	if math.Abs(routeBiDijk.TotalDistanceMeters-routeAStar.TotalDistanceMeters) > 0.001 {
		t.Errorf("Bi-Dijkstra and A* distance mismatch: %f vs %f", routeBiDijk.TotalDistanceMeters, routeAStar.TotalDistanceMeters)
	}
}

