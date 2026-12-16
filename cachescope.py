#!/usr/bin/env python3
"""Show prefix-cache token accounting without a model, tokenizer, or timer."""

from argparse import ArgumentParser
from collections import OrderedDict
import json
from pathlib import Path
import sys


VERSION = "cachescope/toy-prefix-v1"
MAX_REQUESTS = 256
MAX_REQUEST_TOKENS = 512
MAX_TOTAL_TOKENS = 16384
MAX_TOKEN_ID = 2**31-1
MAX_CAPACITY = 2048
MAX_TRACE_BYTES = 512 * 1024
METRICS = ("input_tokens","reused_tokens","computed_tokens","fresh_full_tokens",
           "repeated_full_tokens","uncached_tail_tokens")
DEMO_TRACE = ((1,2,7,8,90),(1,2,9,10,91),(3,4,7,8,92),(1,2,7,8,90))
DEMO_LABELS = ("Warm-up","Shared first block","Different prefix, same suffix","Original request again")
MODEL = {
    "unit":"Integer token IDs in a sequential toy simulation; no model or performance measurement",
    "key":"Exact full prefix from token 0 through the end of the current full block",
    "order":"Probe left to right; hit refreshes MRU; miss admits immediately and evicts oldest if full",
    "tail":"An incomplete final block is always uncached compute; it is not tracked as a full-block miss",
    "repeats":"Previously observed full prefixes that miss now: evicted if capacity is positive, "
              "never admitted if capacity is zero",
    "lru":"kept_lru lists retained blocks from oldest to newest",
}


def _bounded_integer(value: int, name: str, low: int, high: int) -> None:
    if type(value) is not int or not low <= value <= high:
        raise ValueError(f"{name} must be an integer from {low} to {high}")


def _clean_requests(requests) -> tuple[tuple[int,...],...]:
    if not isinstance(requests,(list,tuple)) or len(requests) > MAX_REQUESTS:
        raise ValueError(f"trace must be a list of at most {MAX_REQUESTS} request lists")
    total = 0
    normalized = []
    for i,request in enumerate(requests,1):
        if not isinstance(request,(list,tuple)) or len(request) > MAX_REQUEST_TOKENS:
            raise ValueError(f"request {i} must be a list of at most {MAX_REQUEST_TOKENS} token IDs")
        total += len(request)
        if total > MAX_TOTAL_TOKENS:
            raise ValueError(f"trace contains more than {MAX_TOTAL_TOKENS} token IDs")
        for j,token in enumerate(request,1):
            if type(token) is not int or not 0 <= token <= MAX_TOKEN_ID:
                raise ValueError(f"request {i}, token {j}: expected integer token ID from 0 to {MAX_TOKEN_ID}")
        normalized.append(tuple(request))
    return tuple(normalized)


def simulate(requests, *, block_size: int, capacity: int) -> dict:
    """Return the full deterministic evidence for one trace and one capacity."""
    _bounded_integer(block_size,"block size",1,MAX_REQUEST_TOKENS)
    _bounded_integer(capacity,"capacity",0,MAX_CAPACITY)
    trace = _clean_requests(requests)
    # Store exact tuples, not just the last block, digest, or previous block's tokens.
    # Stable first-seen labels are presentation and can be used in LRU because this
    # lookup assigns one distinct label for each exact full-prefix tuple.
    labels: dict[tuple[int,...],str] = {}
    lru: OrderedDict[str,None] = OrderedDict()
    blocks, rows = [], []
    totals = dict.fromkeys(METRICS,0)
    totals["evicted_block_count"] = 0
    for request_no,tokens in enumerate(trace,1):
        parent = None
        hits, fresh, repeated, evicted = [], [], [], []
        full_end = len(tokens) // block_size * block_size
        for end in range(block_size,full_end+1,block_size):
            prefix = tokens[:end]
            key = labels.get(prefix)
            previously_seen = key is not None
            if not previously_seen:
                key = f"B{len(labels)+1}"
                labels[prefix] = key
                blocks.append({"id":key,"parent":parent,"tokens":list(tokens[end-block_size:end]),
                               "prefix_length":end})
            parent = key

            if key in lru:
                hits.append(key)
                lru.move_to_end(key)
                continue
            (repeated if previously_seen else fresh).append(key)
            if capacity:
                if len(lru) == capacity:
                    least_recent,_ = lru.popitem(last=False)
                    evicted.append(least_recent)
                lru[key] = None

        row = {
            "request":request_no, "token_ids":list(tokens), "input_tokens":len(tokens),
            "reused_tokens":len(hits)*block_size,
            "computed_tokens":(len(fresh)+len(repeated))*block_size + len(tokens)-full_end,
            "fresh_full_tokens":len(fresh)*block_size, "repeated_full_tokens":len(repeated)*block_size,
            "uncached_tail_tokens":len(tokens)-full_end, "tail_ids":list(tokens[full_end:]),
            "hit_blocks":hits, "cold_blocks":fresh, "repeated_blocks":repeated,
            "evicted_blocks":evicted, "kept_lru":list(lru),
        }
        if row["reused_tokens"] + row["computed_tokens"] != row["input_tokens"] or len(lru) > capacity:
            raise AssertionError("Cache conservation invariant violated")
        for key in METRICS:
            totals[key] += row[key]
        totals["evicted_block_count"] += len(evicted)
        rows.append(row)
    return {"schema":VERSION,"model":dict(MODEL),"block_size":block_size,"capacity_blocks":capacity,
            "requests":rows,"totals":totals,"blocks":blocks}


def demo() -> dict:
    return {
        "schema":VERSION,"kind":"same-trace-capacity-comparison",
        "request_labels":list(DEMO_LABELS),
        "runs":[simulate(DEMO_TRACE,block_size=2,capacity=cap) for cap in (2,6)],
    }


def _table(report: dict) -> str:
    lines = [
        f"Capacity: {report['capacity_blocks']} full blocks  |  Block size: {report['block_size']} tokens",
        "req  input  reuse  cold  repeat  tail  compute  evicted     kept LRU (oldest first)",
    ]
    for r in report["requests"]:
        row = (r["request"],r["input_tokens"],r["reused_tokens"],r["fresh_full_tokens"],r["repeated_full_tokens"],
               r["uncached_tail_tokens"],r["computed_tokens"])
        evicted = ",".join(r["evicted_blocks"]) or "—"
        kept = ",".join(r["kept_lru"]) or "—"
        lines.append("{:>3}  {:>5}  {:>5}  {:>4}  {:>6}  {:>4}  {:>7}  {:<10}  {}".format(*row,evicted,kept))
    t = report["totals"]
    lines.append(f"Total tokens: {t['input_tokens']} input = {t['reused_tokens']} reused + "
                 f"{t['computed_tokens']} computed; {t['evicted_block_count']} full-block evictions.")
    if report["capacity_blocks"] == 0:
        lines.append("Repeat = seen before, never admitted (capacity zero).")
    else:
        lines.append("Repeat = seen before and now recomputed after eviction.")
    return "\n".join(lines)


def render(report: dict) -> str:
    heading = "CacheScope · toy token accounting (not a model or speed measurement)"
    if report.get("kind") == "same-trace-capacity-comparison":
        small,large = report["runs"]
        notes = [
            "One identical trace for both capacities:",
            *(f"  {i}. {name}: {list(tokens)}" for i,(name,tokens) in enumerate(zip(DEMO_LABELS,DEMO_TRACE),1)),
            "Request 3's [7, 8] ends a different prefix, so it is not a hit.",
            "Request 4 recomputes two evicted blocks at capacity 2; capacity 6 reuses them.",
            "The one-token tail is computed every time in both runs.",
        ]
        return "\n\n".join((heading,"\n".join(notes),_table(small),_table(large)))
    return "\n\n".join((heading,_table(report)))


def _read_trace(path: str):
    if path == "-":
        data = sys.stdin.buffer.read(MAX_TRACE_BYTES+1)
    else:
        with Path(path).open("rb") as file:
            data = file.read(MAX_TRACE_BYTES+1)
    if len(data) > MAX_TRACE_BYTES:
        raise ValueError(f"trace JSON exceeds {MAX_TRACE_BYTES} bytes")
    return json.loads(data.decode("utf-8"))


def main() -> int:
    cli = ArgumentParser(description=__doc__)
    commands = cli.add_subparsers(dest="command",required=True)
    demo_cli = commands.add_parser("demo",help="compare two capacities on the built-in trace")
    file_cli = commands.add_parser("trace",help="simulate a JSON array of request arrays")
    file_cli.add_argument("file",help="local JSON trace path or - for stdin")
    file_cli.add_argument("--block-size",type=int,required=True)
    file_cli.add_argument("--capacity",type=int,required=True)
    for sub in (demo_cli,file_cli):
        sub.add_argument("--json",action="store_true",help="emit deterministic JSON instead of the text table")
    args = cli.parse_args()
    try:
        report = demo() if args.command=="demo" else simulate(
            _read_trace(args.file),block_size=args.block_size,capacity=args.capacity,
        )
    except (ValueError,OSError,RecursionError) as exc:
        cli.exit(2,f"Invalid trace or configuration: {exc}\n")
    print(json.dumps(report,ensure_ascii=False,indent=2) if args.json else render(report))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
