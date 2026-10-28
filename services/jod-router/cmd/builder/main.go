package main

import (
	"context"
	"flag"
	"log"
	"os"
	"path/filepath"
	"time"

	"jod-router/internal/db"
)

func main() {
	dbURL := flag.String("db", "postgresql://postgres:postgres@192.168.0.127:5432/jod562_gis", "PostGIS database connection URL")
	tableName := flag.String("table", "road_networks_gj", "Database table name to ingest")
	stateCode := flag.String("state", "", "Optional state code filter (e.g. GJ, RJ, DL)")
	limit := flag.Int("limit", 0, "Optional limit on records for test builds")
	outPath := flag.String("out", "data/network.graph.bin", "Output binary graph file path")
	flag.Parse()

	log.Printf("==================================================================")
	log.Printf("  JOD-ROUTER GRAPH BUILDER: Direct Database Compiler")
	log.Printf("==================================================================")

	ctx := context.Background()
	start := time.Now()

	g, err := db.IngestRoadNetworks(ctx, db.IngestOptions{
		DatabaseURL: *dbURL,
		TableName:   *tableName,
		StateCode:   *stateCode,
		Limit:       *limit,
	})
	if err != nil {
		log.Fatalf("[Builder] Ingestion failed: %v", err)
	}

	_ = os.MkdirAll(filepath.Dir(*outPath), 0755)
	log.Printf("[Builder] Writing binary graph snapshot to %s...", *outPath)
	if err := g.SaveBinary(*outPath); err != nil {
		log.Fatalf("[Builder] Failed to save binary graph: %v", err)
	}

	info, _ := os.Stat(*outPath)
	sizeMB := float64(info.Size()) / (1024 * 1024)

	log.Printf("==================================================================")
	log.Printf("  SUCCESS: Routing graph built and serialized!")
	log.Printf("  - Total Nodes: %d", len(g.Nodes))
	log.Printf("  - Total Edges: %d", len(g.Edges))
	log.Printf("  - Binary Size: %.2f MB", sizeMB)
	log.Printf("  - Time Taken:  %s", time.Since(start).Round(time.Millisecond))
	log.Printf("==================================================================")
}

