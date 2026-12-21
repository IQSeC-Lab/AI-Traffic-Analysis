# 3-Temperature Change

Variant of the data collector that runs the same traffic capture experiment at a **fixed, configurable temperature**. This allows you to measure how sampling temperature affects LLM network traffic patterns (token timing, packet sizes, inter-token gaps).

## Project Files

| File                    | Purpose                                                                   |
| ----------------------- | ------------------------------------------------------------------------- |
| `main.py`               | Orchestrator — same as 2-Data-Collector                                  |
| `inference_server.py`   | FastAPI server with **hardcoded temperature** for streaming generation    |
| `client.py`             | SSE stream consumer with per-chunk timing (same as 2-Data-Collector)     |
| `Dockerfile.llmtool`    | Builds the `llm-toolbox-temperature` Docker image                                     |

## Where to Change the Temperature

The temperature is set in **`inference_server.py`** at the top of the file:

```python
# ── Sampling temperature (change this between runs) ──────────────────────────
TEMPERATURE = 0.9
# ─────────────────────────────────────────────────────────────────────────────
```

Both the streaming endpoint (`/generate`) and the sync endpoint (`/generate/sync`) reference this single `TEMPERATURE` variable.

## How to Change the Temperature

1. Edit `TEMPERATURE` at the top of `inference_server.py`
2. Run `python3 main.py` — the Docker image is rebuilt automatically on each run, so the new value takes effect immediately

### Common Temperature Values

| Temperature | Behavior                                    |
| ----------- | ------------------------------------------- |
| `0.0`       | Greedy — always picks the most likely token |
| `0.3`       | Low diversity, near-deterministic            |
| `0.7`       | Balanced (default in most APIs)             |
| `0.9`       | Higher diversity, more creative              |
| `1.0`       | Maximum diversity (default `do_sample` limit) |
| `>1.0`      | Very high randomness, may produce incoherent text |

## Configuration

Edit the top of `main.py`:

| Variable         | Default                     | Description                        |
| ---------------- | --------------------------- | ---------------------------------- |
| `MODEL`          | `MegaScience/Qwen3-14B-MegaScience` | HuggingFace model ID        |
| `DOCKER_NETWORK` | `llm-net-temp`              | Isolated Docker bridge network     |
| `GPU_DEVICE`     | `device=0`                  | GPU device for Docker. `None` runs on the CPU, for testing only (see the main README) |
| `MAX_TOKENS`     | `2048`                      | Max generated tokens               |

## Usage

```bash
# Download the default model into the shared models/ folder (once)
python3 ../1-Model_downloader/downloader.py --model MegaScience/Qwen3-14B-MegaScience \
  --revision c368889e34dc2238a37277d96802326221441b2b

# Run all 60 prompts at the configured temperature
python3 main.py

# Run a single prompt N times
python3 main.py --prompt 1 --repeat 100
```

## Typical Workflow for Temperature Comparison

The published dataset covers temperatures `0.3`, `0.5` and `0.7`. For each one:

1. Set `TEMPERATURE` in `inference_server.py`
2. Run `python3 main.py`
3. Move the results away. The temperature is not in the file names, so `main.py` refuses to run if it would overwrite existing captures:

```bash
mv captures captures-temp03
mv logs logs-temp03
```

Then compare the PCAPs and timing data across runs.

## Output

Same as 2-Data-Collector:

```
captures/    # PCAP files per prompt
logs/        # Prompt text, model response, server logs, and per-chunk timing
```

## Notes

- The temperature is **not** passed as a CLI argument or environment variable — it is baked into `inference_server.py` at the `generation_kwargs` dict. You must edit the source file directly.
- Each `main.py` invocation rebuilds the Docker image, so source edits take effect automatically.
- Network is `--internal` — no outbound internet. Model must be pre-downloaded.
