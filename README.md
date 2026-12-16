# CacheScope · local prefix-cache accounting

A small, CPU-only simulation over explicit **integer token IDs**. Use it to
see what is reused, computed for the first time, recomputed after eviction,
or left as an uncached partial tail. No model, tokenizer, GPU, package
installation, Internet access, actual speed measurement, or pricing.

## Run the example and tests

Requires Python 3.10+ (standard library only).

```sh
python -B -m unittest discover -s tests -v && python -I -B cachescope.py demo
```

Use `demo --json` for machine-readable evidence. The demo replays the same
four requests with 2 and 6 full-block slots (2 token IDs per block).
The last request reuses 0 vs 4 full-block tokens. The partial tail of one
token still needs compute in both. These are **only simulated token counts**.

## Try your own small trace

```sh
python -I -B cachescope.py trace trace.json --block-size 2 --capacity 2 --json
```

The file is a JSON array of arrays, e.g. `[[1,2,7,8,90],[3,4,7,8,91]]`.
Use `-` in place of the path to read JSON on stdin. Integer IDs are from
0 through 2³¹−1 (no booleans or floating-point IDs). Empty requests and
empty traces are valid. A trace permits up to 256 requests, 512 token IDs
per request, 16,384 total IDs, and 512 KiB of JSON. Block size is 1–512
tokens; capacity is 0–2048 retained full blocks. Invalid inputs exit 2.

## Model and policy

- **Exact prefix identity.** A full block's key contains every token from
  the beginning of this request through that block. Two blocks ending in
  `[7,8]` after different earlier tokens are distinct. The JSON catalog
  lists a stable B-ID, that block's tokens and its parent B-ID. IDs are
  assigned by first occurrence and independent of capacity.
- **Admissions and eviction.** Process requests and blocks serially, left
  to right. A hit moves its block to most recently used. A full miss is
  admitted immediately when capacity is positive, evicting the least
  recently used resident if necessary. A miss earlier in the request can
  therefore evict a block before its later lookup. Cache membership is
  tested at each lookup, not by measuring a longest-prefix upfront and not
  by reserving space for the request. `kept_lru` runs from oldest to newest.
- **Compute buckets.** `fresh_full_tokens` is a first-ever full-prefix miss.
  `repeated_full_tokens` is a previously seen full prefix that misses now:
  it was evicted at positive capacity, or never admitted at zero capacity.
  A short final block is never stored and always counts under
  `uncached_tail_tokens`, even after an identical earlier partial tail.
- **Conservation.** Reused + computed = input token count; computed = fresh
  full + repeated full + uncached tail. Retained blocks never exceed capacity.

This is a pedagogical policy, not the implementation of a specific serving
engine or a model of latency, memory bytes, throughput, speedup or cost.
The tool reports the local raw token IDs you give it; do not share evidence
from private traces accidentally. The built-in demo uses synthetic IDs only.
