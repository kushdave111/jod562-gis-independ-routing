package traffic

import (
	"context"
	"encoding/json"
	"log"
	"strings"
	"sync"
	"time"

	"github.com/redis/go-redis/v9"

	"jod-router/internal/graph"
)

// TrafficData represents live speed and congestion payload stored in Redis
type TrafficData struct {
	LiveSpeedKMH    float64 `json:"live_speed_kmh"`
	CongestionLevel string  `json:"congestion_level"`
}

// Manager orchestrates real-time Redis traffic fusion into the in-memory graph
type Manager struct {
	client *redis.Client
	graph  *graph.Graph
	mu     sync.RWMutex
}

// NewManager initializes the Redis connection
func NewManager(redisURL string, g *graph.Graph) (*Manager, error) {
	opts, err := redis.ParseURL(redisURL)
	if err != nil {
		return nil, err
	}
	client := redis.NewClient(opts)

	return &Manager{
		client: client,
		graph:  g,
	}, nil
}

// StartSyncLoop periodically polls or scans active traffic:live:* keys and updates graph edge speeds
func (m *Manager) StartSyncLoop(ctx context.Context, interval time.Duration) {
	if interval < 5*time.Second {
		interval = 15 * time.Second
	}

	ticker := time.NewTicker(interval)
	go func() {
		defer ticker.Stop()
		for {
			select {
			case <-ctx.Done():
				return
			case <-ticker.C:
				m.syncTraffic(ctx)
			}
		}
	}()
}

func (m *Manager) syncTraffic(ctx context.Context) {
	iter := m.client.Scan(ctx, 0, "traffic:live:*", 250).Iterator()
	updatedCount := 0

	for iter.Next(ctx) {
		key := iter.Val()
		roadID := strings.TrimPrefix(key, "traffic:live:")

		edgeIdx, found := m.graph.RoadIDToEdge[roadID]
		if !found {
			continue
		}

		raw, err := m.client.Get(ctx, key).Bytes()
		if err != nil {
			continue
		}

		var td TrafficData
		if err := json.Unmarshal(raw, &td); err == nil && td.LiveSpeedKMH > 0 {
			m.mu.Lock()
			m.graph.Edges[edgeIdx].LiveSpeedKMH = float32(td.LiveSpeedKMH)
			m.mu.Unlock()
			updatedCount++
		}
	}

	if updatedCount > 0 {
		log.Printf("[Traffic Sync] Updated live speeds for %d road edges from Redis", updatedCount)
	}
}

