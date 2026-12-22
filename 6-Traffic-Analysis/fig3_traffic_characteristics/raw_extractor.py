#!/usr/bin/env python3
import os
import re
import argparse
from multiprocessing import Pool
from pathlib import Path

import pandas as pd
from scapy.all import rdpcap, IP, TCP, UDP, ARP, IPv6, ICMP, ICMPv6Unknown

INPUT_DIR = "captures-100r-1/"
OUTPUT_DIR = "raw_data_100r_1/"

MODEL_ID_TO_KEY = {
    1: "haolunli-llama-3.2-3b-srl",
    2: "xtra-computing-xtragpt-3b",
    3: "unsloth-phi-4-mini-reasoning",
    4: "patronusai-glider",
    5: "nvidia-acereason-nemotron-1.1-7b",
    6: "qwen-qwen2.5-7b-instruct",
    7: "typhoon-ai-llama3.1-typhoon2-8b-instruct",
    8: "rfrancu-llmtwin-llama-3.1-8b",
    9: "qwen-qwen3-14b-base",
    10: "megascience-qwen3-14b-megascience",
}


def parse_filename(filename):
    m = re.match(r"^M(\d+)-C(\d+)-P(\d+)-S(\d+)\.pcap$", filename)
    if not m:
        return None
    return int(m.group(1)), int(m.group(2)), int(m.group(3)), int(m.group(4))


def proto_name(p):
    if TCP in p:
        return "TCP"
    if UDP in p:
        return "UDP"
    if ICMP in p or ICMPv6Unknown in p:
        return "ICMP"
    if IP in p:
        return {6: "TCP", 17: "UDP", 1: "ICMP"}.get(p[IP].proto, f"IP-{p[IP].proto}")
    if ARP in p:
        return "ARP"
    if IPv6 in p:
        nxt = p[IPv6].nh
        return {6: "TCP", 17: "UDP", 58: "ICMPv6"}.get(nxt, f"IPv6-{nxt}")
    return p.__class__.__name__


def extract_raw(pcap_file):
    packets = rdpcap(pcap_file)
    if len(packets) < 3:
        return None

    records = []
    for p in packets:
        rec = {
            "time": float(p.time),
            "src_ip": p[IP].src if IP in p else "N/A",
            "dst_ip": p[IP].dst if IP in p else "N/A",
            "size": len(p),
            "proto": proto_name(p),
        }
        records.append(rec)

    for i in range(1, len(records)):
        records[i]["iat"] = records[i]["time"] - records[i - 1]["time"]
    records[0]["iat"] = 0.0

    return records


def write_raw_txt(out_path, filename, model_key, model_id, category, prompt_id,
                   sample_id, records, extra_metadata=None):
    with open(out_path, "w") as f:
        f.write(f"# filename: {filename}\n")
        f.write(f"# model_id: {model_id}\n")
        f.write(f"# model: {model_key}\n")
        f.write(f"# category: {category}\n")
        f.write(f"# prompt_id: {prompt_id}\n")
        f.write(f"# sample_id: {sample_id}\n")
        for key, value in (extra_metadata or {}).items():
            f.write(f"# {key}: {value}\n")
        f.write(f"# num_packets: {len(records)}\n")
        f.write("# index\ttimestamp\t\tsrc_ip\t\tdst_ip\t\tsize\tproto\tiat\n")
        for i, r in enumerate(records):
            f.write(f"{i}\t{r['time']:.6f}\t{r['src_ip']}\t{r['dst_ip']}\t"
                    f"{r['size']}\t{r['proto']}\t{r['iat']:.10f}\n")


def process_marble_capture(arguments):
    record, output_dir = arguments
    source = Path(record["llm_pcap"])
    try:
        records = extract_raw(str(source))
        if records is None:
            return "skip", source.name, "< 3 packets total"
        category = str(record["category"])
        topology = str(record["topology"])
        task_id = int(record["task_id"])
        repetition_id = int(record["repetition_id"])
        base = f"{category}-{topology}-T{task_id:03d}-R{repetition_id:03d}"
        destination = Path(output_dir) / f"{base}.txt"
        write_raw_txt(
            destination,
            source.name,
            str(record["model"]),
            1,
            category,
            task_id,
            repetition_id,
            records,
            extra_metadata={
                "topology": topology,
                "task_id": task_id,
                "repetition_id": repetition_id,
            },
        )
        return "ok", source.name, len(records)
    except Exception as error:
        return "error", source.name, str(error)


def extract_marble(index_path, output_dir, topology, workers):
    index = pd.read_csv(index_path)
    index = index[index.llm_pcap.notna() & (index.llm_packets > 0)].copy()
    if topology != "all":
        index = index[index.topology == topology].copy()
    output = Path(output_dir)
    output.mkdir(parents=True, exist_ok=True)
    jobs = [(record, str(output)) for record in index.to_dict("records")]
    counts = {"ok": 0, "skip": 0, "error": 0}
    with Pool(processes=max(1, workers)) as pool:
        for number, (status, filename, detail) in enumerate(
                pool.imap_unordered(process_marble_capture, jobs, chunksize=10), start=1):
            counts[status] += 1
            if status != "ok":
                print(f"[{status.upper()}] {filename}: {detail}")
            if number % 200 == 0 or number == len(jobs):
                print(f"Processed {number}/{len(jobs)} MARBLE PCAPs")
    print(
        f"MARBLE raw extraction complete: written={counts['ok']}, "
        f"skipped={counts['skip']}, errors={counts['error']}"
    )


def main():
    parser = argparse.ArgumentParser(description="Convert PCAPs to raw packet text traces")
    parser.add_argument("--input-dir", default=INPUT_DIR)
    parser.add_argument("--output-dir", default=OUTPUT_DIR)
    parser.add_argument("--marble-index")
    parser.add_argument("--topology", choices=("graph", "star", "all"), default="all")
    parser.add_argument("--workers", type=int, default=min(os.cpu_count() or 1, 8))
    args = parser.parse_args()

    if args.marble_index:
        extract_marble(
            args.marble_index, args.output_dir, args.topology, args.workers
        )
        return

    os.makedirs(args.output_dir, exist_ok=True)

    for file in sorted(os.listdir(args.input_dir)):
        if not file.endswith(".pcap"):
            continue

        parsed = parse_filename(file)
        if parsed is None:
            print(f"[SKIP] {file} -> unrecognized filename format")
            continue

        model_id, category, prompt_id, sample_id = parsed

        # Scalability captures extend the original ten-model set.  Preserve
        # known model names, but use an anonymized stable label for additional
        # models instead of discarding otherwise valid traces.
        model_key = MODEL_ID_TO_KEY.get(model_id, f"M{model_id}")
        pcap_path = os.path.join(args.input_dir, file)

        try:
            records = extract_raw(pcap_path)
            if records is None:
                print(f"[SKIP] {file} -> < 3 packets total")
                continue

            base = os.path.splitext(file)[0]
            out_file = os.path.join(args.output_dir, f"{base}.txt")
            write_raw_txt(out_file, file, model_key, model_id, category,
                          prompt_id, sample_id, records)
            print(f"[OK] {out_file} -> {len(records)} packets")

        except Exception as e:
            print(f"[ERROR] {file}: {e}")


if __name__ == "__main__":
    main()
