#!/usr/bin/env python3

import subprocess
import sys

REPEATS = 100

# for prompt_id in range(1,31):  # 33..50 inclusive
for prompt_id in range(31, 61):  

    print("=" * 40)
    print(f"Running Prompt {prompt_id}")
    print(f"Repeats: {REPEATS}")
    print("=" * 40)

    subprocess.run(
        [
            "python3",
            "main.py",
            "-p", str(prompt_id),
            "-r", str(REPEATS),
            *sys.argv[1:],   # passes on --model, --gpu, --cpu
        ],
        check=True
    )

    print(f"Finished Prompt {prompt_id}")

print("All experiments completed.")