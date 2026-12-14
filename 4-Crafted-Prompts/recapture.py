#!/usr/bin/env python3
"""Recapture crafted prompts 1-8 for models M7-M10, plus M10-C5-P9-S001 (321 captures).

Models run in parallel, one per GPU. Each has its own folder and Docker network, so
parallel runs cannot mix traffic. Every capture still gets a fresh container, like the
existing ones: their PCAPs include the server start-up, so reusing a server would differ.

Run it in this folder. If it stops, run it again: finished prompts are skipped.
    python3 recapture.py --gpus 0,1

Result: crafted-recapture/captures-crafted/M7-C5-P1-S001.pcap, ...
"""
import argparse
import re
import shutil
import subprocess
import sys
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from queue import Queue

HERE = Path(__file__).resolve().parent
WORK = HERE / "crafted-recapture"
FIRST_8 = [(prompt, 10) for prompt in range(1, 9)]  # (prompt, repeats)
# Slowest first, so the GPUs finish at about the same time.
JOBS = {
    10: ("MegaScience/Qwen3-14B-MegaScience", FIRST_8 + [(9, 1)]),
    9: ("Qwen/Qwen3-14B-Base", FIRST_8),
    7: ("typhoon-ai/llama3.1-typhoon2-8b-instruct", FIRST_8),
    8: ("rfrancu/LLMTwin-Llama-3.1-8B", FIRST_8),
}
stop = threading.Event()


def safe(model):
    return model.replace("/", "-")


def is_good(folder, model, prompt, sample):
    """The PCAP exists and the log shows a model response."""
    name = f"{safe(model)}-p{prompt * 1000 + sample}"
    pcap, log = folder / "captures" / f"{name}.pcap", folder / "logs" / f"{name}.log"
    return (pcap.is_file() and pcap.stat().st_size > 0 and log.is_file()
            and "\nOUTPUT:\nN/A\n" not in log.read_text(errors="replace"))


def prepare(model_id, model, gpu):
    """Folder with a copy of main.py set to this model, GPU and network."""
    folder = WORK / f"M{model_id}"
    folder.mkdir(parents=True, exist_ok=True)
    for name in ("client.py", "inference_server.py"):
        shutil.copy(HERE / name, folder)
    if not (folder / "models").exists():
        (folder / "models").symlink_to(HERE / "models")
    code = (HERE / "main.py").read_text()
    for variable, value in (("MODEL", model), ("GPU_DEVICE", f"device={gpu}"),
                            ("DOCKER_NETWORK", f"llm-net-cfpp-m{model_id}")):
        code, count = re.subn(rf"(?m)^{variable}\s*=.*$", f'{variable} = "{value}"', code)
        if count != 1:
            raise RuntimeError(f"main.py: expected one {variable} line, found {count}")
    (folder / "main.py").write_text(code)
    return folder


def run_model(model_id, gpus):
    model, prompts = JOBS[model_id]
    gpu = gpus.get()
    try:
        folder = prepare(model_id, model, gpu)
        for prompt, repeats in prompts:
            for attempt in (1, 2):
                if stop.is_set() or all(is_good(folder, model, prompt, s) for s in range(1, repeats + 1)):
                    break
                print(f"M{model_id} P{prompt}: {repeats} captures on GPU {gpu} (attempt {attempt})", flush=True)
                with open(folder / "run.log", "a") as log:
                    code = subprocess.run([sys.executable, "main.py", "-p", str(prompt), "-r", str(repeats)],
                                          cwd=folder, stdout=log, stderr=subprocess.STDOUT).returncode
                if code in (-2, 130):  # Ctrl-C
                    stop.set()
                elif code:
                    raise RuntimeError(f"M{model_id} stopped, see {folder / 'run.log'}")
    finally:
        gpus.put(gpu)


def collect():
    """Copy the good captures with their dataset names; return the missing ones."""
    out, missing = WORK / "captures-crafted", []
    out.mkdir(parents=True, exist_ok=True)
    for model_id, (model, prompts) in sorted(JOBS.items()):
        folder = WORK / f"M{model_id}"
        for prompt, repeats in prompts:
            for sample in range(1, repeats + 1):
                name = f"M{model_id}-C5-P{prompt}-S{sample:03d}.pcap"
                if is_good(folder, model, prompt, sample):
                    shutil.copy(folder / "captures" / f"{safe(model)}-p{prompt * 1000 + sample}.pcap", out / name)
                else:
                    missing.append(name)
    return out, missing


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--gpus", default="0", help="GPU numbers to use, e.g. 0,1 (default: 0)")
    gpu_ids = parser.parse_args().gpus.split(",")

    absent = [model for model, _ in JOBS.values() if not (HERE / "models" / safe(model)).is_dir()]
    if absent:
        sys.exit("Error: not found in ./models: " + ", ".join(absent))

    gpus = Queue()
    for gpu in gpu_ids:
        gpus.put(gpu.strip())
    with ThreadPoolExecutor(len(gpu_ids)) as pool:
        runs = [pool.submit(run_model, model_id, gpus) for model_id in JOBS]
    for run in runs:
        if run.exception():
            print(f"Error: {run.exception()}")

    out, missing = collect()
    total = sum(repeats for _, prompts in JOBS.values() for _, repeats in prompts)
    print(f"{total - len(missing)} of {total} captures ready in {out}")
    if missing:
        sys.exit(f"Missing {len(missing)}: {', '.join(missing[:5])}... Run this script again.")


if __name__ == "__main__":
    main()
