"""The attention service package. domain holds the pure rules; services the builders,
writers, engine, measure, dispatch, and tick passes; infra the store seam and HTTP
clients. settings is the environment seam: ATTENTION_DATA names the store; its
absence refuses startup. capacity the collector; cli/client the connector CLI."""
