# Benchmark History

Лента сохранённых прогонов. `BASELINE.json` — неизменяемая точка отсчёта этапа 0.
Сравнить любой прогон с эталоном: `python scripts/bench/metrics.py --compare bench/results/BASELINE.json --with <report>`.

| Дата | Стадия | Label | Commit | Exact-match | CER | Country top-1 | Country top-3 | False-stable | Latency p50 | Latency p95 | Frames→stable p50 | Manifest SHA | Отчёт |
|---|---:|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---|---|
| 2026-12-17T19:27:13.789839+00:00 | 4 | baseline-v2 | `8874804` | 20.0% | 75.2% | 28.2% | 28.2% | 0.0% | 358 ms | 381 ms | 3.0 кадр. | `62724d2d212f…` | [json](runs/2026-12-17T19-27-13Z__baseline-v2__8874804.json) |
| 2026-12-17T20:19:46.106102+00:00 | 6 | accuracy-v2 | `8874804` | 18.6% | 80.4% | 32.9% | 32.9% | 0.0% | 407 ms | 428 ms | 3.0 кадр. | `62724d2d212f…` | [json](runs/2026-12-17T20-19-46Z__accuracy-v2__8874804.json) |
| 2026-12-17T20:30:43.786380+00:00 | 6 | accuracy-v2 | `8874804` | 20.0% | 78.3% | 32.9% | 32.9% | 0.0% | 415 ms | 434 ms | 3.0 кадр. | `62724d2d212f…` | [json](runs/2026-12-17T20-30-43Z__accuracy-v2__8874804.json) |
