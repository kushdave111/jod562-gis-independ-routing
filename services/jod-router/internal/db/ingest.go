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

const SnapToleranceMeters = 25.0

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

// IngestRoadNetworks streams road network records from PostGIS and builds the topological graph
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

	log.Printf("[DB Ingest] Executing streaming query on %s...", tableName)
	rows, err := pool.Query(ctx, query)
	if err != nil {
		return nil, fmt.Errorf("query execution failed: %w", err)
	}
	defer rows.Close()

	g := graph.NewGraph()
	nodeCache := make(map[uint64][]nodeEntry)
	var nodeCounter uint32 = 0
	var edgeCounter uint32 = 0

	totalRows := 0

	for rows.Next() {
		totalRows++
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
			log.Printf("[DB Ingest] Row scan warning: %v", err)
			continue
		}

		coords := parseWKTLineString(wkt)
		if len(coords) < 2 {
			continue
		}

		isLink := strings.HasSuffix(roadClass, "_link") || strings.Contains(strings.ToLower(roadName), "ramp")
		vLevelF32 := float32(vLevel)

		// 1. Resolve start node
		startPt := coords[0]
		startNodeID := resolveOrCreateNode(g, nodeCache, &nodeCounter, startPt, vLevelF32, isLink)

		// 2. Resolve end node
		endPt := coords[len(coords)-1]
		endNodeID := resolveOrCreateNode(g, nodeCache, &nodeCounter, endPt, vLevelF32, isLink)

		// Calculate road distance if not supplied
		if lengthM <= 0 {
			for i := 0; i < len(coords)-1; i++ {
				lengthM += coords[i].DistanceTo(coords[i+1])
			}
		}

		oneway := parseOneWay(onewayStr)
		isToll := strings.EqualFold(tollStr, "yes") || strings.EqualFold(tollStr, "true") || strings.EqualFold(tollStr, "1")

		widthVal, _ := strconv.ParseFloat(strings.TrimSpace(roadWidthStr), 32)
		if widthVal <= 0 {
			widthVal = 7.0
		}

		// Ensure positive speeds with defaults
		if speedCar <= 0 {
			speedCar = int32(maxSpeedKMH)
		}
		if speedMotorcycle <= 0 {
			speedMotorcycle = int32(maxSpeedKMH)
		}
		if speedHGV <= 0 {
			speedHGV = int32(float64(speedCar) * 0.8)
		}
		if speedWalk <= 0 {
			speedWalk = 5
		}
		if speedBicycle <= 0 {
			speedBicycle = 15
		}

		ensureAdjCapacity(g, startNodeID, endNodeID)

		if oneway >= 0 {
			edgeForward := graph.Edge{
				ID:              edgeCounter,
				RoadID:          roadID,
				FID:             fid,
				FromNode:        startNodeID,
				ToNode:          endNodeID,
				DistanceM:       lengthM,
				RoadClass:       roadClass,
				RoadName:        roadName,
				Ref:             ref,
				OneWay:          1,
				Toll:            isToll,
				Surface:         surface,
				LaneCount:       int16(laneCount),
				RoadWidthM:      float32(widthVal),
				Access:          access,
				SpeedCar:        float32(speedCar),
				SpeedMotorcycle: float32(speedMotorcycle),
				SpeedHGV:        float32(speedHGV),
				SpeedBicycle:    float32(speedBicycle),
				SpeedWalk:       float32(speedWalk),
				LiveSpeedKMH:    0,
				Geometry:        coords,
			}
			g.Edges = append(g.Edges, edgeForward)
			if roadID != "" {
				g.RoadIDToEdge[roadID] = edgeCounter
			}
			g.AdjForward[startNodeID] = append(g.AdjForward[startNodeID], edgeCounter)
			g.AdjBackward[endNodeID] = append(g.AdjBackward[endNodeID], edgeCounter)
			edgeCounter++
		}

		if oneway <= 0 {
			revCoords := make([]graph.Point, len(coords))
			for i, pt := range coords {
				revCoords[len(coords)-1-i] = pt
			}
			edgeReverse := graph.Edge{
				ID:              edgeCounter,
				RoadID:          roadID,
				FID:             fid,
				FromNode:        endNodeID,
				ToNode:          startNodeID,
				DistanceM:       lengthM,
				RoadClass:       roadClass,
				RoadName:        roadName,
				Ref:             ref,
				OneWay:          1,
				Toll:            isToll,
				Surface:         surface,
				LaneCount:       int16(laneCount),
				RoadWidthM:      float32(widthVal),
				Access:          access,
				SpeedCar:        float32(speedCar),
				SpeedMotorcycle: float32(speedMotorcycle),
				SpeedHGV:        float32(speedHGV),
				SpeedBicycle:    float32(speedBicycle),
				SpeedWalk:       float32(speedWalk),
				LiveSpeedKMH:    0,
				Geometry:        revCoords,
			}
			g.Edges = append(g.Edges, edgeReverse)
			g.AdjForward[endNodeID] = append(g.AdjForward[endNodeID], edgeCounter)
			g.AdjBackward[startNodeID] = append(g.AdjBackward[startNodeID], edgeCounter)
			edgeCounter++
		}

		if totalRows%100000 == 0 {
			log.Printf("[DB Ingest] Processed %d roads (%d nodes, %d edges) in %s",
				totalRows, len(g.Nodes), len(g.Edges), time.Since(startTime).Round(time.Second))
		}
	}

	log.Printf("[DB Ingest] Ingestion complete: %d road segments -> %d graph nodes, %d directed edges in %s",
		totalRows, len(g.Nodes), len(g.Edges), time.Since(startTime).Round(time.Millisecond))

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
				// Grade separation check: nodes only connect if on identical vertical level or connector ramp
				if math.Abs(float64(entry.level-level)) < 0.1 || entry.isLink || isLink {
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
	content = strings.Trim(content, "()")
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
