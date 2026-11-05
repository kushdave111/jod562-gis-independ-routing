package db

import (
	"context"
	"fmt"
	"log"
	"math"
	"strconv"
	"strings"
	"time"

	"github.com/jackc/pgx/v5/pgxpool"

	"jod-router/internal/graph"
)

// IngestOptions defines filtering and database query parameters
type IngestOptions struct {
	DatabaseURL string
	TableName   string
	StateCode   string
	Limit       int
}

// SnapToleranceMeters defines intersection clustering threshold (0.5m exact coordinate match to keep divided lanes strictly separated)
const SnapToleranceMeters = 0.5

func cellCoords(lng, lat float64) (int32, int32) {
	metersPerDegLat := 111320.0
	metersPerDegLng := 111320.0 * math.Cos(lat*math.Pi/180.0)
	gx := int32(math.Floor(lng * metersPerDegLng / SnapToleranceMeters))
	gy := int32(math.Floor(lat * metersPerDegLat / SnapToleranceMeters))
	return gx, gy
}

func cellHash(gx, gy int32) uint64 {
	return (uint64(uint32(gx)) << 32) | uint64(uint32(gy))
}

type nodeEntry struct {
	id     uint32
	point  graph.Point
	level  float32
	isLink bool
}

type rawRoadRecord struct {
	fid             int64
	roadID          string
	roadClass       string
	roadName        string
	oneway          int8
	maxSpeedKMH     int64
	vLevel          float32
	surface         string
	bridge          string
	tunnel          string
	toll            bool
	roadWidthM      float32
	laneCount       int16
	access          string
	ref             string
	speedCar        float32
	speedMotorcycle float32
	speedHGV        float32
	speedBicycle    float32
	speedWalk       float32
	coords          []graph.Point
	isLink          bool
}

type roadSplit struct {
	indices []int
	nodeIDs []uint32
}

// IngestRoadNetworks streams road network records from PostGIS and builds the topological graph via Two-Pass Intersection Noding
func IngestRoadNetworks(ctx context.Context, opts IngestOptions) (*graph.Graph, error) {
	startTime := time.Now()
	log.Printf("[DB Ingest] Connecting to database: %s", opts.DatabaseURL)

	config, err := pgxpool.ParseConfig(opts.DatabaseURL)
	if err != nil {
		return nil, fmt.Errorf("invalid database URL: %w", err)
	}
	config.MaxConns = 10

	pool, err := pgxpool.NewWithConfig(ctx, config)
	if err != nil {
		return nil, fmt.Errorf("failed to create database connection pool: %w", err)
	}
	defer pool.Close()

	if err := pool.Ping(ctx); err != nil {
		return nil, fmt.Errorf("database ping failed: %w", err)
	}

	tableName := opts.TableName
	if tableName == "" {
		tableName = "road_networks_gj"
	}

	query := fmt.Sprintf(`
		SELECT 
			COALESCE(id, 0),
			COALESCE(road_id, ''),
			COALESCE(road_class, 'unclassified'),
			COALESCE(road_name, ''),
			COALESCE(oneway, '0'),
			COALESCE(max_speed_kmh, 40),
			COALESCE(vertical_level, 0.0),
			COALESCE(surface, 'paved'),
			COALESCE(bridge, 'F'),
			COALESCE(tunnel, 'F'),
			COALESCE(toll, 'no'),
			COALESCE(road_width_m, '7.0'),
			COALESCE(lane_count, 2),
			COALESCE(access, 'yes'),
			COALESCE(ref, ''),
			COALESCE(max_speed_walk_kmh, 5),
			COALESCE(max_speed_bicycle_kmh, 15),
			COALESCE(max_speed_motorcycle_kmh, 50),
			COALESCE(max_speed_car_kmh, 50),
			COALESCE(max_speed_hgv_kmh, 40),
			COALESCE(ST_Length(geom::geography), 0.0),
			ST_AsText(geom)
		FROM %s
		WHERE (status IS NULL OR status = 'live' OR status = 'active')
	`, tableName)

	if opts.StateCode != "" {
		query += fmt.Sprintf(" AND state_code = '%s'", opts.StateCode)
	}
	if opts.Limit > 0 {
		query += fmt.Sprintf(" LIMIT %d", opts.Limit)
	}

	log.Printf("[DB Ingest] Streaming road segments from %s...", tableName)
	rows, err := pool.Query(ctx, query)
	if err != nil {
		return nil, fmt.Errorf("query execution failed: %w", err)
	}
	defer rows.Close()

	rawRoads := make([]rawRoadRecord, 0, 650000)

	for rows.Next() {
		var (
			fid             int64
			roadID          string
			roadClass       string
			roadName        string
			onewayStr       string
			maxSpeedKMH     int64
			vLevel          float64
			surface         string
			bridge          string
			tunnel          string
			tollStr         string
			roadWidthStr    string
			laneCount       int64
			access          string
			ref             string
			speedWalk       int32
			speedBicycle    int32
			speedMotorcycle int32
			speedCar        int32
			speedHGV        int32
			lengthM         float64
			wkt             string
		)

		err := rows.Scan(
			&fid, &roadID, &roadClass, &roadName, &onewayStr, &maxSpeedKMH,
			&vLevel, &surface, &bridge, &tunnel, &tollStr, &roadWidthStr,
			&laneCount, &access, &ref, &speedWalk, &speedBicycle,
			&speedMotorcycle, &speedCar, &speedHGV, &lengthM, &wkt,
		)
		if err != nil {
			continue
		}

		coords := parseWKTLineString(wkt)
		if len(coords) < 2 {
			continue
		}

		isLink := strings.HasSuffix(roadClass, "_link") || strings.Contains(strings.ToLower(roadName), "ramp")
		vLevelF32 := float32(vLevel)

		oneway := parseOneWay(onewayStr)
		isToll := strings.EqualFold(tollStr, "yes") || strings.EqualFold(tollStr, "true") || strings.EqualFold(tollStr, "1")

		widthVal, _ := strconv.ParseFloat(strings.TrimSpace(roadWidthStr), 32)
		if widthVal <= 0 {
			widthVal = 7.0
		}

		if speedCar <= 0 {
			speedCar = int32(maxSpeedKMH)
			if speedCar <= 0 {
				speedCar = 40
			}
		}
		if speedMotorcycle <= 0 {
			speedMotorcycle = speedCar
		}
		if speedHGV <= 0 {
			speedHGV = int32(float64(speedCar) * 0.8)
			if speedHGV <= 0 {
				speedHGV = 30
			}
		}
		if speedWalk <= 0 {
			speedWalk = 5
		}
		if speedBicycle <= 0 {
			speedBicycle = 15
		}

		rawRoads = append(rawRoads, rawRoadRecord{
			fid:             fid,
			roadID:          roadID,
			roadClass:       roadClass,
			roadName:        roadName,
			oneway:          oneway,
			maxSpeedKMH:     maxSpeedKMH,
			vLevel:          vLevelF32,
			surface:         surface,
			bridge:          bridge,
			tunnel:          tunnel,
			toll:            isToll,
			roadWidthM:      float32(widthVal),
			laneCount:       int16(laneCount),
			access:          access,
			ref:             ref,
			speedCar:        float32(speedCar),
			speedMotorcycle: float32(speedMotorcycle),
			speedHGV:        float32(speedHGV),
			speedBicycle:    float32(speedBicycle),
			speedWalk:       float32(speedWalk),
			coords:          coords,
			isLink:          isLink,
		})

		if len(rawRoads)%100000 == 0 {
			log.Printf("[DB Ingest] Streamed %d raw road geometries...", len(rawRoads))
		}
	}

	log.Printf("[DB Ingest] Streamed total %d road records in %s. Starting Two-Pass Intersection Noding...",
		len(rawRoads), time.Since(startTime).Round(time.Second))

	g := graph.NewGraph()
	nodeGrid := make(map[uint64][]nodeEntry, 1000000)
	var nodeCounter uint32 = 0

	// PASS 1.1: Register all road endpoints
	log.Printf("[DB Ingest] Pass 1.1: Registering road endpoints...")
	for i := range rawRoads {
		r := &rawRoads[i]
		resolveOrCreateNode(g, nodeGrid, &nodeCounter, r.coords[0], r.vLevel, r.isLink)
		resolveOrCreateNode(g, nodeGrid, &nodeCounter, r.coords[len(r.coords)-1], r.vLevel, r.isLink)
	}
	log.Printf("[DB Ingest] Pass 1.1 Complete: %d endpoint nodes established", nodeCounter)

	// PASS 1.2: Match interior vertices against intersection nodes
	log.Printf("[DB Ingest] Pass 1.2: Matching intermediate intersection vertices...")
	splits := make([]roadSplit, len(rawRoads))

	for i := range rawRoads {
		r := &rawRoads[i]
		firstNodeID := resolveOrCreateNode(g, nodeGrid, &nodeCounter, r.coords[0], r.vLevel, r.isLink)
		lastNodeID := resolveOrCreateNode(g, nodeGrid, &nodeCounter, r.coords[len(r.coords)-1], r.vLevel, r.isLink)

		sp := roadSplit{
			indices: []int{0},
			nodeIDs: []uint32{firstNodeID},
		}

		for k := 1; k < len(r.coords)-1; k++ {
			if nid, ok := findExistingNode(nodeGrid, r.coords[k], r.vLevel, r.isLink); ok {
				sp.indices = append(sp.indices, k)
				sp.nodeIDs = append(sp.nodeIDs, nid)
			}
		}

		sp.indices = append(sp.indices, len(r.coords)-1)
		sp.nodeIDs = append(sp.nodeIDs, lastNodeID)
		splits[i] = sp
	}
	log.Printf("[DB Ingest] Pass 1.2 Complete: Total topological nodes: %d", nodeCounter)

	// PASS 2: Slicing into topological edges
	log.Printf("[DB Ingest] Pass 2: Slicing %d roads into topological graph edges...", len(rawRoads))
	var edgeCounter uint32 = 0

	for i := range rawRoads {
		r := &rawRoads[i]
		sp := &splits[i]

		for s := 0; s < len(sp.indices)-1; s++ {
			idxStart := sp.indices[s]
			idxEnd := sp.indices[s+1]
			fromNode := sp.nodeIDs[s]
			toNode := sp.nodeIDs[s+1]

			if fromNode == toNode {
				continue
			}

			subCoords := r.coords[idxStart : idxEnd+1]
			var distM float64
			for p := 0; p < len(subCoords)-1; p++ {
				distM += subCoords[p].DistanceTo(subCoords[p+1])
			}
			if distM <= 0 {
				distM = 1.0
			}

			ensureAdjCapacity(g, fromNode, toNode)

			if r.oneway >= 0 {
				edgeForward := graph.Edge{
					ID:              edgeCounter,
					RoadID:          r.roadID,
					FID:             r.fid,
					FromNode:        fromNode,
					ToNode:          toNode,
					DistanceM:       distM,
					RoadClass:       r.roadClass,
					RoadName:        r.roadName,
					Ref:             r.ref,
					OneWay:          1,
					Toll:            r.toll,
					Surface:         r.surface,
					LaneCount:       r.laneCount,
					RoadWidthM:      r.roadWidthM,
					Access:          r.access,
					SpeedCar:        r.speedCar,
					SpeedMotorcycle: r.speedMotorcycle,
					SpeedHGV:        r.speedHGV,
					SpeedBicycle:    r.speedBicycle,
					SpeedWalk:       r.speedWalk,
					LiveSpeedKMH:    0,
					Geometry:        subCoords,
				}
				g.Edges = append(g.Edges, edgeForward)
				if r.roadID != "" {
					g.RoadIDToEdge[r.roadID] = edgeCounter
				}
				g.AdjForward[fromNode] = append(g.AdjForward[fromNode], edgeCounter)
				g.AdjBackward[toNode] = append(g.AdjBackward[toNode], edgeCounter)
				edgeCounter++
			}

			if r.oneway <= 0 {
				revCoords := make([]graph.Point, len(subCoords))
				for p, pt := range subCoords {
					revCoords[len(subCoords)-1-p] = pt
				}
				edgeReverse := graph.Edge{
					ID:              edgeCounter,
					RoadID:          r.roadID,
					FID:             r.fid,
					FromNode:        toNode,
					ToNode:          fromNode,
					DistanceM:       distM,
					RoadClass:       r.roadClass,
					RoadName:        r.roadName,
					Ref:             r.ref,
					OneWay:          1,
					Toll:            r.toll,
					Surface:         r.surface,
					LaneCount:       r.laneCount,
					RoadWidthM:      r.roadWidthM,
					Access:          r.access,
					SpeedCar:        r.speedCar,
					SpeedMotorcycle: r.speedMotorcycle,
					SpeedHGV:        r.speedHGV,
					SpeedBicycle:    r.speedBicycle,
					SpeedWalk:       r.speedWalk,
					LiveSpeedKMH:    0,
					Geometry:        revCoords,
				}
				g.Edges = append(g.Edges, edgeReverse)
				g.AdjForward[toNode] = append(g.AdjForward[toNode], edgeCounter)
				g.AdjBackward[fromNode] = append(g.AdjBackward[fromNode], edgeCounter)
				edgeCounter++
			}
		}

		if (i+1)%100000 == 0 {
			log.Printf("[DB Ingest] Sliced %d roads -> %d edges...", i+1, len(g.Edges))
		}
	}

	log.Printf("[DB Ingest] Complete: %d roads -> %d topological nodes, %d directed edges in %s",
		len(rawRoads), len(g.Nodes), len(g.Edges), time.Since(startTime).Round(time.Millisecond))

	return g, nil
}

func resolveOrCreateNode(
	g *graph.Graph,
	grid map[uint64][]nodeEntry,
	counter *uint32,
	pt graph.Point,
	level float32,
	isLink bool,
) uint32 {
	gx, gy := cellCoords(pt.Lng, pt.Lat)

	// Check 3x3 neighboring cells for any existing node within SnapToleranceMeters
	for dx := int32(-1); dx <= 1; dx++ {
		for dy := int32(-1); dy <= 1; dy++ {
			k := cellHash(gx+dx, gy+dy)
			for _, entry := range grid[k] {
				// Road endpoints (abutments) connect between level 0 and level 1 (or -1 and 0 for underpasses),
				// allowing flyovers, bridges and ramps to touch ground road networks seamlessly.
				levelDiff := math.Abs(float64(entry.level - level))
				if levelDiff <= 1.05 || entry.isLink || isLink {
					if pt.DistanceTo(entry.point) <= SnapToleranceMeters {
						return entry.id
					}
				}
			}
		}
	}

	nodeID := *counter
	*counter++

	newNode := graph.Node{
		ID:    nodeID,
		Point: pt,
		Level: level,
	}
	g.Nodes = append(g.Nodes, newNode)

	centerKey := cellHash(gx, gy)
	grid[centerKey] = append(grid[centerKey], nodeEntry{
		id:     nodeID,
		point:  pt,
		level:  level,
		isLink: isLink,
	})

	return nodeID
}

func findExistingNode(
	grid map[uint64][]nodeEntry,
	pt graph.Point,
	level float32,
	isLink bool,
) (uint32, bool) {
	gx, gy := cellCoords(pt.Lng, pt.Lat)

	for dx := int32(-1); dx <= 1; dx++ {
		for dy := int32(-1); dy <= 1; dy++ {
			k := cellHash(gx+dx, gy+dy)
			for _, entry := range grid[k] {
				levelDiff := math.Abs(float64(entry.level - level))
				if levelDiff <= 1.05 || entry.isLink || isLink {
					if pt.DistanceTo(entry.point) <= SnapToleranceMeters {
						return entry.id, true
					}
				}
			}
		}
	}
	return 0, false
}

func ensureAdjCapacity(g *graph.Graph, n1, n2 uint32) {
	maxID := n1
	if n2 > maxID {
		maxID = n2
	}
	for uint32(len(g.AdjForward)) <= maxID {
		g.AdjForward = append(g.AdjForward, make([]uint32, 0, 4))
		g.AdjBackward = append(g.AdjBackward, make([]uint32, 0, 4))
	}
}

func parseOneWay(s string) int8 {
	lower := strings.ToLower(strings.TrimSpace(s))
	switch lower {
	case "yes", "1", "true", "forward", "f":
		return 1
	case "-1", "reverse", "backward", "against":
		return -1
	default:
		return 0 // Bidirectional
	}
}

func parseWKTLineString(wkt string) []graph.Point {
	wkt = strings.TrimSpace(wkt)
	start := strings.Index(wkt, "(")
	end := strings.LastIndex(wkt, ")")
	if start == -1 || end == -1 || start >= end {
		return nil
	}

	content := wkt[start+1 : end]
	content = strings.ReplaceAll(content, "(", "")
	content = strings.ReplaceAll(content, ")", "")
	coordPairs := strings.Split(content, ",")

	points := make([]graph.Point, 0, len(coordPairs))
	for _, pair := range coordPairs {
		parts := strings.Fields(strings.TrimSpace(pair))
		if len(parts) >= 2 {
			lng, err1 := strconv.ParseFloat(parts[0], 64)
			lat, err2 := strconv.ParseFloat(parts[1], 64)
			if err1 == nil && err2 == nil {
				points = append(points, graph.Point{Lat: lat, Lng: lng})
			}
		}
	}
	return points
}
