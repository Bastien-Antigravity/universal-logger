package config

// =============================================================================
// ESSENTIAL PROCESS: Configuration wrapper providing multiplexed live-update subscriptions and clean teardown around distributed-config.
//
// DATA FLOW:
//   1. Wraps distributed-config Config pointer to decouple logger consumers.
//   2. Multiplexes OnLiveConfUpdate callbacks across multiple subscribers without clobbering pre-existing hooks.
//   3. Removes subscriber entries cleanly on unsubscribe or Close().
//
// KEY PARAMETERS:
//   - DistConfig: Configuration engine wrapper struct.
//   - SubscribeConfigUpdate: Registers a live config listener and returns an idempotent unsubscribe handle.
// =============================================================================

import (
	"sync"
	"sync/atomic"

	distributed_config "github.com/Bastien-Antigravity/distributed-config"
)

// -----------------------------------------------------------------------------

type configUpdateHub struct {
	mu         sync.Mutex
	upstreamFn func(map[string]map[string]string)
	subs       map[uint64]func(map[string]map[string]string)
	nextID     atomic.Uint64
}

var (
	configHubsMu sync.Mutex
	configHubs   = make(map[*distributed_config.Config]*configUpdateHub)
)

// -----------------------------------------------------------------------------

func (h *configUpdateHub) dispatch(update map[string]map[string]string) {
	h.mu.Lock()
	upstream := h.upstreamFn
	snapshot := make([]func(map[string]map[string]string), 0, len(h.subs))
	for _, cb := range h.subs {
		snapshot = append(snapshot, cb)
	}
	h.mu.Unlock()

	if upstream != nil {
		upstream(update)
	}
	for _, cb := range snapshot {
		cb(update)
	}
}

// -----------------------------------------------------------------------------

// DistConfig wraps the distributed configuration library.
type DistConfig struct {
	*distributed_config.Config
}

// -----------------------------------------------------------------------------

// NewDistributedConfig initializes a new configuration service.
func NewDistributedConfig(profile string) *DistConfig {
	cfg := distributed_config.New(profile)
	return &DistConfig{
		Config: cfg,
	}
}

// -----------------------------------------------------------------------------

// SetConfig updates a configuration value for a given section and key.
// Note: This specifically updates the in-memory configuration (LiveConfig).
// Subsystems monitoring updates via OnConfigUpdate will be notified.
func (s *DistConfig) SetConfig(section, key, value string) error {
	return s.Config.SetSingle(section, key, value)
}

// -----------------------------------------------------------------------------

// Get returns a configuration value for a given section and key.
func (s *DistConfig) GetConfig(section, key string) string {
	return s.Config.Get(section, key)
}

// -----------------------------------------------------------------------------

// SubscribeConfigUpdate registers a callback for configuration updates without
// overwriting pre-existing or sibling listeners, returning an idempotent unsubscribe function.
func (s *DistConfig) SubscribeConfigUpdate(fn func(map[string]map[string]string)) func() {
	if s == nil || s.Config == nil || fn == nil {
		return func() {}
	}

	target := s.Config

	configHubsMu.Lock()
	hub, exists := configHubs[target]
	if !exists {
		hub = &configUpdateHub{
			upstreamFn: target.ParentOnLiveConfUpdate,
			subs:       make(map[uint64]func(map[string]map[string]string)),
		}
		configHubs[target] = hub
		target.OnLiveConfUpdate(hub.dispatch)
	}
	configHubsMu.Unlock()

	id := hub.nextID.Add(1)
	hub.mu.Lock()
	hub.subs[id] = fn
	hub.mu.Unlock()

	var once sync.Once
	return func() {
		once.Do(func() {
			configHubsMu.Lock()
			defer configHubsMu.Unlock()

			current, ok := configHubs[target]
			if !ok || current != hub {
				return
			}

			hub.mu.Lock()
			delete(hub.subs, id)
			empty := len(hub.subs) == 0 && hub.upstreamFn == nil
			hub.mu.Unlock()

			if empty {
				delete(configHubs, target)
				target.OnLiveConfUpdate(nil)
			}
		})
	}
}

// -----------------------------------------------------------------------------

// OnConfigUpdate registers a callback for configuration updates.
func (s *DistConfig) OnConfigUpdate(fn func(map[string]map[string]string)) {
	_ = s.SubscribeConfigUpdate(fn)
}

// -----------------------------------------------------------------------------

// Close detaches any multiplexed subscriber hub and closes the underlying configuration instance.
func (s *DistConfig) Close() error {
	if s == nil || s.Config == nil {
		return nil
	}
	target := s.Config
	configHubsMu.Lock()
	delete(configHubs, target)
	configHubsMu.Unlock()
	return target.Close()
}
