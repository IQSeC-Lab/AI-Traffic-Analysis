#!/usr/bin/env python3
"""Runs a range of prompts, each repeated, by calling main.py once per prompt.

    python3 r1.py                                   all 60 prompts, 100 times each
    python3 r1.py --prompts 11-20 --repeat 10       code-generation prompts, 10 times each
    python3 r1.py --prompts 11-20 --repeat 10 --model Qwen/Qwen2.5-7B-Instruct

Any other option (--model, --gpu, --cpu) is passed on to main.py.
"""
import argparse
import subprocess
import sys


def prompt_range(text):
    first, _, last = text.partition("-")
    first, last = int(first), int(last or first)
    if not 1 <= first <= last <= 60:
        raise argparse.ArgumentTypeError("use a range within 1-60, e.g. 11-20, or one prompt, e.g. 5")
    return range(first, last + 1)


ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
ap.add_argument("--prompts", type=prompt_range, default=range(1, 61), metavar="FIRST-LAST",
                help="prompts to run, e.g. 11-20 (default: 1-60)")
ap.add_argument("--repeat", type=int, default=100, help="times to run each prompt (default: 100)")
args, passthrough = ap.parse_known_args()

for prompt_id in args.prompts:
    print("=" * 40)
    print(f"Running Prompt {prompt_id}")
    print(f"Repeats: {args.repeat}")
    print("=" * 40)

    subprocess.run(
        ["python3", "main.py", "-p", str(prompt_id), "-r", str(args.repeat), *passthrough],
        check=True,
    )

    print(f"Finished Prompt {prompt_id}")

print("All experiments completed.")
