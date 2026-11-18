package main

import (
	"context"
	"flag"
	"fmt"
	"log"
	"net/http"
	"os"
	"os/signal"
	"path/filepath"
	"syscall"
	"time"

	"jod-router/internal/api"
	"jod-router/internal/db"
	"jod-router/internal/graph"
	"jod-router/internal/index"
	"jod-router/internal/traffic"
)

func main() {
	port := flag.Int("port", 5000, "HTTP server listening port")
	dbURL := flag.String("db", "postgresql://postgres:postgres@192.168.0.127:5432/jod562_gis", "PostGIS database connection URL")
	tableName := flag.String("table", "road_networks_gj", "Database table name to ingest")
	redisURL := flag.String("redis", "redis://192.168.0.127:6379/0", "Redis live traffic connection URL")
	graphPath := flag.String("graph", "data/network.graph.bin", "Binary graph snapshot cache path")
	forceRebuild := flag.Bool("force-rebuild", false, "Force fresh database ingestion even if cache exists")
	flag.Parse()

	// Override with environment variables if set
	if envPort := os.Getenv("PORT"); envPort != "" {
		fmt.Sscanf(envPort, "%d", port)
	}
	if envDB := os.Getenv("DATABASE_URL"); envDB != "" {
		*dbURL = envDB
	}
	if envTable := os.Getenv("TABLE_NAME"); envTable != "" {
		*tableName = envTable
	}
	if envRedis := os.Getenv("REDIS_URL"); envRedis != "" {
		*redisURL = envRedis
	}

	log.Printf("==================================================================")
	log.Printf("  JOD-ROUTER: Enterprise Proprietary Routing Microservice")
	log.Printf("  Version: 1.0.0 | PostGIS Direct Schema Integration")
	log.Printf("==================================================================")

	ctx, cancel := context.WithCancel(context.Background())
	defer cancel()

	var g *graph.Graph
	var err error

	// Step 1: Load or Ingest Graph
	if !*forceRebuild && fileExists(*graphPath) {
		log.Printf("[Startup] Loading pre-compiled binary graph from %s...", *graphPath)
		startLoad := time.Now()
		g, err = graph.LoadBinary(*graphPath)
		if err != nil {
			log.Printf("[Startup] Warning: Binary load failed (%v). Falling back to fresh database ingestion.", err)
			g = nil
		} else {
			log.Printf("[Startup] Binary graph loaded successfully: %d nodes, %d edges in %s",
				len(g.Nodes), len(g.Edges), time.Since(startLoad))
		}
	}

	if g == nil {
		log.Printf("[Startup] Ingesting road network directly from PostGIS table '%s'...", *tableName)
		g, err = db.IngestRoadNetworks(ctx, db.IngestOptions{
			DatabaseURL: *dbURL,
			TableName:   *tableName,
		})
		if err != nil {
			log.Fatalf("[Startup] Fatal: Failed to ingest road network: %v", err)
		}

		// Ensure directory exists and cache to disk
		_ = os.MkdirAll(filepath.Dir(*graphPath), 0755)
		log.Printf("[Startup] Saving binary graph snapshot to %s...", *graphPath)
		if err := g.SaveBinary(*graphPath); err != nil {
			log.Printf("[Startup] Warning: Could not save binary graph cache: %v", err)
		} else {
			log.Printf("[Startup] Binary graph saved successfully!")
		}
	}

	// Step 1.5: Patch missing median crossovers at major intersections
	g.PatchJunctionTopology()

	// Step 2: Build Spatial Index
	log.Printf("[Startup] Building spatial R-Tree index for %d road segments...", len(g.Edges))
	startIndex := time.Now()
	spatial := index.BuildSpatialIndex(g)
	log.Printf("[Startup] Spatial R-Tree index built in %s!", time.Since(startIndex))

	// Step 3: Initialize Live Traffic Manager
	if *redisURL != "" {
		log.Printf("[Startup] Initializing Redis live traffic consumer...")
		tm, err := traffic.NewManager(*redisURL, g)
		if err != nil {
			log.Printf("[Startup] Warning: Could not connect to Redis: %v", err)
		} else {
			tm.StartSyncLoop(ctx, 15*time.Second)
			log.Printf("[Startup] Redis live traffic background sync active (15s interval)")
		}
	}

	// Step 4: Register API Handlers
	mux := http.NewServeMux()
	server := api.NewServer(g, spatial)
	server.RegisterRoutes(mux)

	addr := fmt.Sprintf(":%d", *port)
	httpServer := &http.Server{
		Addr:    addr,
		Handler: mux,
	}

	// Graceful shutdown handling
	stopChan := make(chan os.Signal, 1)
	signal.Notify(stopChan, os.Interrupt, syscall.SIGTERM)

	go func() {
		log.Printf("==================================================================")
		log.Printf("  JOD-ROUTER HTTP API READY ON http://0.0.0.0:%d", *port)
		log.Printf("  Endpoints:")
		log.Printf("    - GET  /health")
		log.Printf("    - GET  /route/v1/{profile}/{lon1,lat1;lon2,lat2}")
		log.Printf("    - POST /table/v1/{profile}")
		log.Printf("==================================================================")
		if err := httpServer.ListenAndServe(); err != nil && err != http.ErrServerClosed {
			log.Fatalf("[Server] Listen error: %v", err)
		}
	}()

	<-stopChan
	log.Printf("[Shutdown] Signal received. Shutting down gracefully...")

	shutdownCtx, shutdownCancel := context.WithTimeout(context.Background(), 5*time.Second)
	defer shutdownCancel()

	if err := httpServer.Shutdown(shutdownCtx); err != nil {
		log.Printf("[Shutdown] Error during shutdown: %v", err)
	}
	log.Printf("[Shutdown] Server stopped. Goodbye!")
}

func fileExists(filename string) bool {
	info, err := os.Stat(filename)
	if os.IsNotExist(err) {
		return false
	}
	return !info.IsDir()
}

