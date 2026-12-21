# 5-Multi-Agent

Captures the encrypted traffic of **multi-agent LLM systems**. Several agents work together on a task from [MARBLE (MultiAgentBench)](https://github.com/ulab-uiuc/MARBLE), and every call they make to the LLM is recorded as TLS traffic. The result is one PCAP per task run, plus a file that says which agent made each call and when.

This folder holds everything needed: MARBLE, with fixes that let all task categories and the star coordination mode run, and our capture scripts in `scripts/`. All commands below run from inside this folder.

<br />

## I. How it works

```text
MARBLE agents  --HTTPS-->  TLS proxy :11443  --HTTP-->  Ollama :11434 (llama3.2:3b)
             ^
             tcpdump on the loopback interface, TCP port 11443 only
```

- **The agents** run in one Python process, coordinated as a **graph** or a **star**. These are MARBLE's coordination modes, not network layouts.
- **The model** is `llama3.2:3b`, served by [Ollama](https://ollama.com) on your machine. All agents use it. No cloud API keys or VMs are needed.
- **The TLS proxy** sits between the agents and Ollama, so the agent-to-model traffic is encrypted, as it is with a cloud LLM service. It uses a self-signed certificate made on your machine and listens on loopback only.
- **`tcpdump`** records the encrypted leg only. The plain HTTP leg from the proxy to Ollama, and the agents' coordination inside the process, are not captured.
- **The collector** runs one `tcpdump` per batch and cuts it into one PCAP per task run, using the start and end time of each run. Packets and timestamps are kept as recorded.

<br />

## II. What you need

| | |
| --- | --- |
| **OS** | macOS or Linux |
| **Python** | 3.11: the command `python3.11` must work. Install it from [python.org](https://www.python.org/downloads/), with Homebrew (`brew install python@3.11`), or with uv (`uv python install 3.11`) |
| **Ollama** | Installed and running at `127.0.0.1:11434` ([macOS setup](https://docs.ollama.com/macos)), with `llama3.2:3b` (about 2 GB) |
| **OpenSSL** | OpenSSL or LibreSSL that supports `openssl req -addext` (macOS and current Linux have it) |
| **tcpdump** | Installed, and you can run it with `sudo`. The collector calls `sudo -n tcpdump`, so run it in a terminal where `sudo` was used recently |
| **Docker** | Only for the `database` category, which runs PostgreSQL. All other categories run without Docker |
| **Internet** | To install the packages and download the model; the runs themselves stay on your machine |

No GPU is needed: Ollama uses the GPU if there is one, and the CPU otherwise (on Apple Silicon it uses the built-in GPU).

<br />

## III. Install

Start the Ollama app first, or run `ollama serve` in another terminal.

**1.** Go to this folder, from the repo root:

```bash
cd 5-Multi-Agent
```

**2.** Create its own virtual environment, separate from the repo root's `.venv` (this part needs Python 3.11), and install MARBLE and its packages into it:

```bash
python3.11 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt -e .
```

**3.** Create the proxy's self-signed certificate (stored in `certs/`):

```bash
bash scripts/generate_certs.sh
```

**4.** Download the model and check that Ollama lists it:

```bash
ollama pull llama3.2:3b
ollama list
```

<br />

## IV. Test run: one graph run and one star run

From inside `5-Multi-Agent`. This runs task 6 of the `bargaining` category once in each coordination mode. It needs no Docker and takes about 2–3 minutes.

**1.** Let `sudo` remember your password, and check that `tcpdump` can see the interfaces:

```bash
sudo -v
sudo -n tcpdump -D
```

**2.** Run the collector. The test uses port 11444, so it cannot mix with a collection running on the default port 11443:

```bash
LITELLM_LOCAL_MODEL_COST_MAP=True .venv/bin/python scripts/capture_marble_incremental.py \
  --out-root captures_marble_smoke --proxy-port 11444 \
  --categories bargaining --task-ids 6 --topologies graph star --reps 1
```

**3.** Check the result. The index should have two rows, one `graph` and one `star`, each with a positive `llm_packets`:

```bash
cut -d, -f1-5,7 captures_marble_smoke/dataset_index.csv
```

Example:

```
category,task_id,repetition_id,model,topology,llm_packets
bargaining,6,0,llama3.2:3b,graph,125
bargaining,6,0,llama3.2:3b,star,152
```

The packet counts change from run to run. Then look at the first packets of each PCAP; they should be TLS traffic on port 11444:

```bash
for pcap in captures_marble_smoke/captures_llm/*.pcap; do tcpdump -nn -r "$pcap" -c 5 'tcp port 11444'; done
```

This test was run on an Apple Silicon Mac with Python 3.11.15 and Ollama 0.40.23 (model ID `a80c4f17acd5`).

<br />

## V. Output

Written to the folder given with `--out-root`:

| Path | Contents |
| ---- | -------- |
| `dataset_index.csv` | One row per run: `category`, `task_id`, `repetition_id`, `model`, `topology`, `llm_pcap`, `llm_packets`, `agent_calls_json` |
| `captures_llm/<category>_<topology>_ollama-llama3.2-3b_<task>_rep<N>.pcap` | The encrypted agent-to-model traffic of one run |
| `captures_llm/<same name>.agent_calls.json` | Each LLM call of that run: `agent_id`, `call_start`, `call_end` (Unix time) |
| `progress.jsonl` | Every attempt, including failed ones |
| `continuous_raw.pcap` | The whole batch capture, which the per-run PCAPs are cut from |

To share results, keep the per-run PCAPs, their `.agent_calls.json` files and `dataset_index.csv`. The paths in the index are absolute; make them relative to its folder before sharing.

<br />

## VI. Collect more runs

The same command, with other options. `.venv/bin/python scripts/capture_marble_incremental.py --help` lists them all.

| Option | Description |
| ------ | ----------- |
| `--categories ...` | Task categories (default: all 10): `bargaining`, `research`, `coding`, `database`, `bugfix`, `swe_bench`, `deep_research`, `medical_diagnosis`, `legal_review`, `debate` |
| `--task-ids ...` | Tasks within each category (default: `1` to `15`) |
| `--topologies ...` | Coordination modes (default: `graph star`) |
| `--reps N` | Repetitions to add in this run (default: 3) |
| `--rep-offset N` | First repetition number of this run (default: 0). Use it to add more repetitions to the same output folder |
| `--out-root DIR` | Output folder (default: `captures_marble_incremental`) |
| `--proxy-port N` | Port of the TLS proxy (default: 11443) |

For example, all categories, tasks and modes, repetitions 0–5:

```bash
LITELLM_LOCAL_MODEL_COST_MAP=True .venv/bin/python scripts/capture_marble_incremental.py \
  --out-root captures_marble_incremental --rep-offset 0 --reps 6
```

Then repetitions 6–8 into the same folder:

```bash
LITELLM_LOCAL_MODEL_COST_MAP=True .venv/bin/python scripts/capture_marble_incremental.py \
  --out-root captures_marble_incremental --rep-offset 6 --reps 3
```

- The collector saves after every run. If it stops, run the same command again: runs already in the index with a positive packet count are skipped.
- Do not run two collections into the same output folder at the same time.
- On a laptop, keep the machine awake during long collections: a sleeping machine pauses the run. On macOS, run `caffeinate -di` in another terminal.
- The paper's collection covers 10 categories, 15 tasks each, graph and star, and up to 15 repetitions: **3,970 valid captures**. It takes many hours.
- Packet counts and timing depend on the hardware, the Ollama version, the model ID, and what else the machine is doing. Write these down with your captures, together with the collector commit and the options you used.

<br />

## VII. Troubleshooting

| Error | Cause and fix |
| ----- | ------------- |
| `python3.11: command not found` | Install Python 3.11: from [python.org](https://www.python.org/downloads/), with `brew install python@3.11`, or with `uv python install 3.11`. A Python installed by uv is not on the `PATH` as `python3.11`; use `uv venv --seed --python 3.11 .venv` instead of `python3.11 -m venv .venv` in step 2, then continue with the `pip install` line |
| `sudo: a password is required` | The collector calls `sudo -n tcpdump`, which cannot ask for a password. Run `sudo -v` in the same terminal right before the collector |
| No rows, or rows with `llm_packets` 0, in `dataset_index.csv` | Look at `progress.jsonl` for the error. Check that Ollama is running (`ollama list`), that `llama3.2:3b` is listed, and that `sudo -n tcpdump -D` works |
| `tcpdump pid (clean up manually if still running): <PID>` at the end | The collector stops its `tcpdump` with `sudo -n kill`, which fails if `sudo` no longer remembers your password. Check whether it still runs with `ps -p <PID> -o pid,command`, and if so stop it with `sudo kill <PID>`. A leftover `tcpdump` keeps writing to `continuous_raw.pcap` and spoils the next run into the same folder |
| `TLS proxy exited immediately ... port 11443 is likely already in use` | Another collector, or a proxy left over from one, is using the port. Find it with `lsof -i :11443` (or the port you passed), stop it, or use another `--proxy-port` |
| `database` runs fail | This category runs PostgreSQL in Docker. Start Docker and check it with `docker info` |
| `-addext` error from `generate_certs.sh` | Your OpenSSL is too old. Install a current OpenSSL or LibreSSL |

<br />

## VIII. Files

| Path | Purpose |
| ---- | ------- |
| `scripts/capture_marble_incremental.py` | The collector: starts the TLS proxy and `tcpdump`, runs the tasks, cuts one PCAP per run, and writes the index. Resumes where it stopped |
| `scripts/capture_marble_dataset.py` | Runs one MARBLE task with the agent-call log; used by the collector |
| `scripts/tls_ollama_proxy.py` | The TLS proxy in front of Ollama |
| `scripts/generate_certs.sh` | Makes the proxy's self-signed certificate in `certs/` |
| `run_full_dataset.sh` | Runs all categories, tasks and modes, repetitions 0–5, into `captures_marble_incremental/` |
| `scripts/repetition_chain.sh` | Keeps adding batches of repetitions, one after another |
| `setup.sh` | Installs everything on a Linux machine with `sudo` (apt, Docker, Ollama, Python environment). On macOS, follow [Install](#iii-install) instead |
| `marble/` | MARBLE: agents, coordination, environments and evaluator |
| `multiagentbench/` | The task definitions. `output_yaml_<category>_local/` are the graph-mode tasks, `output_yaml_<category>_star/` the star-mode tasks |
| `LICENSE` | MARBLE's MIT license |

## IX. Credit

`marble/` and `multiagentbench/` come from [MARBLE (MultiAgentBench)](https://github.com/ulab-uiuc/MARBLE) by Zhu et al., [MultiAgentBench: Evaluating the Collaboration and Competition of LLM agents](https://arxiv.org/abs/2503.01935), under the MIT license in `LICENSE`. We fixed bugs that kept the star mode and the `database` category from running (evaluator prompt templates, a missing `AgentGraph` method, hard-coded Windows paths and `sudo` in the Docker environment, plan parsing), added task categories built from other public benchmarks (`bugfix`, `swe_bench`, `deep_research`, `medical_diagnosis`, `legal_review`, `debate`), and added the capture scripts.
