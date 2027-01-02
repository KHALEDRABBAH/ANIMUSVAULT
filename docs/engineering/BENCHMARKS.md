# Controlled Local HTTP Engine Benchmarks

> **Environment:** Windows (`win32`), Python `3.14.2`, isolated loopback `ThreadingHTTPServer`, `8 MB` synthetic deterministic payload with SHA-256 verification.
> **Note:** Loopback measurements characterize local engine/serialization overhead — they are **not** comparisons against competing products over the public internet.

## Command
```powershell
python scripts/benchmark_engine.py --size-mb 8 --json
```

## Measured Results (`2027-01-02`)

| Segments | Payload | Elapsed | Throughput | TTFB | RSS Δ | CPU Time | Final State | SHA-256 Verified |
|---:|---:|---:|---:|---:|---:|---:|---|---|
| `1` | `8 MB` | `0.0878 s` | `91.13 MB/s` | `24.82 ms` | `+4.09 MB` | `93.75 ms` | `COMPLETE` | `true` |
| `4` | `8 MB` | `0.0735 s` | `108.85 MB/s` | `24.82 ms` | `+0.23 MB` | `31.25 ms` | `COMPLETE` | `true` |
