# Benchmark History

Лента сохранённых прогонов. `BASELINE.json` — неизменяемая точка отсчёта этапа 0.
Сравнить любой прогон с эталоном: `python scripts/bench/metrics.py --compare bench/results/BASELINE.json --with <report>`.

| Дата | Стадия | Label | Commit | Exact-match | CER | Country top-1 | Country top-3 | False-stable | Latency p50 | Latency p95 | Frames→stable p50 | Manifest SHA | Отчёт |
|---|---:|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---|---|
| 2026-12-16T15:52:01.583355+00:00 | 0 | baseline | `fb20021` | 0.7% | 98.8% | 0.7% | 0.7% | 0.0% | 374 ms | 392 ms | 2.0 кадр. | `d6cba51bcde5…` | [json](runs/2026-12-16T15-52-01Z__baseline__fb20021.json) |
| 2026-12-16T15:56:07.124198+00:00 | 0 | control | `fb20021` | 0.7% | 98.8% | 0.7% | 0.7% | 0.0% | 381 ms | 497 ms | 2.0 кадр. | `d6cba51bcde5…` | [json](runs/2026-12-16T15-56-07Z__control__fb20021.json) |
| 2026-12-16T18:50:35.309703+00:00 | 1 | stage-1 | `9b86612` | 1.4% | 98.1% | 1.4% | 1.4% | 0.0% | 337 ms | 363 ms | 2.0 кадр. | `d6cba51bcde5…` | [json](runs/2026-12-16T18-50-35Z__stage-1__9b86612.json) |
| 2026-12-16T19:17:07.385705+00:00 | 2 | stage-2 | `53e415d` | 2.5% | 92.3% | 6.4% | 6.4% | 0.0% | 343 ms | 428 ms | 2.0 кадр. | `d6cba51bcde5…` | [json](runs/2026-12-16T19-17-07Z__stage-2__53e415d.json) |
