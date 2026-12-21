# 3-Temperature Change

Variant of the data collector that runs the same traffic capture experiment at a **fixed, configurable temperature**. This allows you to measure how sampling temperature affects LLM network traffic patterns (token timing, packet sizes, inter-token gaps).

## Project Files

| File                    | Purpose                                                                   |
| ----------------------- | ------------------------------------------------------------------------- |
| `main.py`               | Orchestrator — same as 2-Data-Collector                                  |
| `inference_server.py`   | FastAPI server; samples at the temperature given with `--temperature`     |
| `client.py`             | SSE stream consumer with per-chunk timing (same as 2-Data-Collector)     |
| `Dockerfile.llmtool`    | Builds the `llm-toolbox-temperature` Docker image                                     |

## Setting the Temperature

Pass it with `--temperature` (default `0.9`). `main.py` hands it to the inference server, so no file needs editing:

```bash
python3 main.py --temperature 0.3
```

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

Set with command-line options (`python3 main.py --help` lists them all):

| Option | Description |
| ------ | ----------- |
| `-p`, `--prompt N` | Run only prompt `N`. Without it, all prompts run once |
| `-r`, `--repeat N` | How many times to run that prompt (default: 100) |
| `--model ID` | HuggingFace model to run (default: `MegaScience/Qwen3-14B-MegaScience`) |
| `--gpu N` | GPU to use (default: `0`) |
| `--cpu` | Run without a GPU, for testing only |
| `--temperature T` | Sampling temperature, e.g. `0.3`, `0.5`, `0.7`; `0` = greedy (default: `0.9`) |

## Usage

```bash
# Download the default model into the shared models/ folder (once)
python3 ../1-Model_downloader/downloader.py --model MegaScience/Qwen3-14B-MegaScience \
  --revision c368889e34dc2238a37277d96802326221441b2b

# Run all 60 prompts at temperature 0.3
python3 main.py --temperature 0.3

# Run a single prompt N times
python3 main.py --temperature 0.3 --prompt 1 --repeat 100
```

## Typical Workflow for Temperature Comparison

The published dataset covers temperatures `0.3`, `0.5` and `0.7`. For each one:

1. Run `python3 main.py --temperature 0.3`
2. Move the results away. The temperature is not in the file names, so `main.py` refuses to run if it would overwrite existing captures:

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
