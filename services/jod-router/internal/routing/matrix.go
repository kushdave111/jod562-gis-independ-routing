package routing

import (
	"container/heap"
	"sync"

	"jod-router/internal/graph"
)

// MatrixResult contains duration and distance matrices
type MatrixResult struct {
	Durations [][]float64 `json:"durations"`
	Distances [][]float64 `json:"distances"`
}

// ComputeMatrix calculates all-pairs durations and distances from sources to destinations
// using parallel 1-to-many Dijkstra with early exit.
func ComputeMatrix(
	g *graph.Graph,
	sourceNodes []uint32,
	destNodes []uint32,
	profile VehicleProfile,
	withTraffic, avoidTolls bool,
) *MatrixResult {
	numSources := len(sourceNodes)
	numDests := len(destNodes)

	durations := make([][]float64, numSources)
	distances := make([][]float64, numSources)

	for i := range durations {
		durations[i] = make([]float64, numDests)
		distances[i] = make([]float64, numDests)
		for j := range durations[i] {
			durations[i][j] = -1.0
			distances[i][j] = -1.0
		}
	}

	destMap := make(map[uint32][]int, numDests)
	for dIdx, dNode := range destNodes {
		destMap[dNode] = append(destMap[dNode], dIdx)
	}

	var wg sync.WaitGroup
	for sIdx, sNode := range sourceNodes {
		wg.Add(1)
		go func(sIndex int, sourceNodeID uint32) {
			defer wg.Done()
			solveSingleSource(
				g,
				sourceNodeID,
				destMap,
				numDests,
				profile,
				withTraffic,
				avoidTolls,
				durations[sIndex],
				distances[sIndex],
			)
		}(sIdx, sNode)
	}
	wg.Wait()

	return &MatrixResult{
		Durations: durations,
		Distances: distances,
	}
}

func solveSingleSource(
	g *graph.Graph,
	startNodeID uint32,
	destMap map[uint32][]int,
	totalDests int,
	profile VehicleProfile,
	withTraffic, avoidTolls bool,
	outDurations []float64,
	outDistances []float64,
) {
	settledCount := 0
	if indices, ok := destMap[startNodeID]; ok {
		for _, idx := range indices {
			if outDurations[idx] < 0 {
				outDurations[idx] = 0
				outDistances[idx] = 0
				settledCount++
			}
		}
	}

	if settledCount >= totalDests {
		return
	}

	dist := make(map[uint32]float64)
	distM := make(map[uint32]float64)
	visited := make(map[uint32]bool)

	pq := make(priorityQueue, 0)
	heap.Init(&pq)

	dist[startNodeID] = 0
	distM[startNodeID] = 0
	heap.Push(&pq, &priorityItem{nodeID: startNodeID, priority: 0})

	for pq.Len() > 0 {
		curr := heap.Pop(&pq).(*priorityItem)
		currID := curr.nodeID

		if visited[currID] {
			continue
		}
		visited[currID] = true

		if destIndices, ok := destMap[currID]; ok {
			for _, dIdx := range destIndices {
				if outDurations[dIdx] < 0 {
					outDurations[dIdx] = dist[currID]
					outDistances[dIdx] = distM[currID]
					settledCount++
				}
			}
			if settledCount >= totalDests {
				return
			}
		}

		currDuration := dist[currID]
		currDistance := distM[currID]

		if int(currID) < len(g.AdjForward) {
			for _, edgeIdx := range g.AdjForward[currID] {
				edge := &g.Edges[edgeIdx]
				cost := ComputeEdgeCost(edge, profile, withTraffic, avoidTolls)
				if cost == 0 || cost >= 1e9 {
					continue
				}

				nextID := edge.ToNode
				newDuration := currDuration + cost
				newDistance := currDistance + edge.DistanceM

				if existing, seen := dist[nextID]; !seen || newDuration < existing {
					dist[nextID] = newDuration
					distM[nextID] = newDistance
					heap.Push(&pq, &priorityItem{
						nodeID:   nextID,
						priority: newDuration,
					})
				}
			}
		}
	}
}
