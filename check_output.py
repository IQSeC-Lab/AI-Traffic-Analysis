#!/usr/bin/env python3
"""
Check the output of an experiment run: every PCAP in captures/ should hold the
streamed answer, and logs/ should hold the matching prompt, response and timing.
In a TLS capture the answer is encrypted, so the PCAP check is only that it is there.

Usage:
    python3 check_output.py 2-Data-Collector
    python3 check_output.py 2-Data-Collector --port 8000

Uses only the Python standard library.
"""

import argparse
import json
import struct
import sys
from pathlib import Path


def read_pcap(path: Path):
    """Yield (timestamp, ethernet_frame) for each packet of a classic pcap file."""
    data = path.read_bytes()
    if len(data) < 24:
        raise ValueError("file is shorter than a pcap header")
    magic = data[:4]
    if magic in (b"\xd4\xc3\xb2\xa1", b"\x4d\x3c\xb2\xa1"):
        endian = "<"
    elif magic in (b"\xa1\xb2\xc3\xd4", b"\xa1\xb2\x3c\x4d"):
        endian = ">"
    else:
        raise ValueError("not a pcap file (pcapng is not supported)")
    nano = magic in (b"\x4d\x3c\xb2\xa1", b"\xa1\xb2\x3c\x4d")
    linktype = struct.unpack(endian + "I", data[20:24])[0]
    if linktype != 1:
        raise ValueError(f"link type {linktype} is not Ethernet")
    off = 24
    while off + 16 <= len(data):
        sec, frac, incl, _ = struct.unpack(endian + "IIII", data[off:off + 16])
        off += 16
        yield sec + frac / (1e9 if nano else 1e6), data[off:off + incl]
        off += incl


def tcp_payloads(frame: bytes):
    """Return (src_port, dst_port, payload) for an IPv4 TCP frame, else None."""
    if len(frame) < 14 or frame[12:14] != b"\x08\x00":
        return None
    ip = frame[14:]
    if len(ip) < 20 or ip[9] != 6:
        return None
    ihl = (ip[0] & 0x0F) * 4
    total = struct.unpack("!H", ip[2:4])[0]
    tcp = ip[ihl:total]
    if len(tcp) < 20:
        return None
    sport, dport = struct.unpack("!HH", tcp[:4])
    doff = (tcp[12] >> 4) * 4
    return sport, dport, tcp[doff:]


def check_capture(pcap: Path, logs: Path, port: int):
    """Return a list of (ok, message) for one capture and its log files."""
    results = []
    stem = pcap.stem                                   # <model>-p<NN>
    index = stem.rsplit("-p", 1)[-1]

    # 1. PCAP: packets, server -> client stream, SSE events
    try:
        packets = list(read_pcap(pcap))
    except ValueError as e:
        return [(False, f"PCAP unreadable: {e}")]
    to_client = b""
    times = []
    for ts, frame in packets:
        seg = tcp_payloads(frame)
        if seg and seg[0] == port and seg[2]:
            to_client += seg[2]
            times.append(ts)
    results.append((len(packets) > 0, f"PCAP has {len(packets)} packets"))
    results.append((bool(to_client), f"server sent {len(to_client):,} bytes on port {port}"))
    events, done = 0, False
    if to_client[:1] == b"\x16":   # a TLS handshake record: the SSE events are encrypted, so only the logs show them
        encrypted = b"\x17\x03\x03" in to_client
        results.append((encrypted, "stream is TLS-encrypted" if encrypted else "TLS handshake but no encrypted data (no answer?)"))
    else:
        events = to_client.count(b"data: ")
        done = b"data: [DONE]" in to_client
        results.append((events > 1, f"{events} streamed SSE events in the PCAP"))
        results.append((done, "stream ended with [DONE]" if done else "stream did not end with [DONE] (cut off?)"))
    if len(times) > 1:
        results.append((True, f"stream lasted {times[-1] - times[0]:.1f} s"))

    # 2. Logs: prompt, response, timing
    prompt = logs / f"prompt_{index}.txt"
    results.append((prompt.exists() and prompt.stat().st_size > 0, f"prompt file {prompt.name}"))

    log = logs / f"{stem}.log"
    if log.exists():
        text = log.read_text(errors="replace")
        answer = text.split("OUTPUT:", 1)[-1].split("SERVER LOGS:", 1)[0].strip("=\n ")
        results.append((bool(answer), f"response in {log.name} ({len(answer.split())} words)"))
    else:
        results.append((False, f"{log.name} is missing"))

    timing = logs / f"{stem}-timing.json"
    if timing.exists():
        chunks = json.loads(timing.read_text())
        results.append((len(chunks) > 0, f"timing file has {len(chunks)} chunks"))
        # Each chunk is one SSE event, so the two counts should match
        if events:
            match = len(chunks) == events - (1 if done else 0)
            results.append((match, f"timing chunks match SSE events in the PCAP"
                            if match else f"timing chunks ({len(chunks)}) differ from SSE events ({events})"))
    else:
        results.append((False, f"{timing.name} is missing"))
    return results


def main():
    ap = argparse.ArgumentParser(description="Check the captures and logs of an experiment run")
    ap.add_argument("folder", help="Experiment folder, e.g. 2-Data-Collector")
    ap.add_argument("--port", type=int, default=8000, help="Inference server port (default: 8000)")
    args = ap.parse_args()

    folder = Path(args.folder)
    captures, logs = folder / "captures", folder / "logs"
    pcaps = sorted(captures.glob("*.pcap"))
    if not pcaps:
        sys.exit(f"No PCAP files in {captures}/. Run the experiment first.")

    failed = 0
    for pcap in pcaps:
        results = check_capture(pcap, logs, args.port)
        bad = [m for ok, m in results if not ok]
        failed += bool(bad)
        print(f"\n{'FAIL' if bad else 'OK  '}  {pcap.name}")
        for ok, msg in results:
            print(f"   {'✓' if ok else '✗'} {msg}")

    print(f"\n{len(pcaps) - failed} of {len(pcaps)} captures OK")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
