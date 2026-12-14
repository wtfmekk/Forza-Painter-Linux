# Sharp Decals performance

[Project overview](../README.md) · [Contributing](../CONTRIBUTING.md) · [Agent instructions](../AGENTS.md)

The goal is faster generation at the same settings and image quality. For an exact-output change, the acceptance test is identical files from the baseline and candidate on the same system. A visually similar preview can hide a changed checkpoint or different geometry.

## What has worked

The reference system was CachyOS x86-64, Ryzen 5 5600X, NVIDIA RTX 3060 12 GB, driver 620.85.02, native OpenCL and Go 1.24.12. The primary input was a 965 × 965 transparent white emblem, seed 3060, SHA-256 `8b3f7e85fa34dba95a99e91a1aa93942d75a9a5ddb5c764721b8783b46db0ce0`. The artwork is private. Use a fixed local substitute when you do not have that exact file and report its hash.

The [Sharp Decals preset](../forza-painter-fh6/config/settings/g.%20Sharp%20Decals.ini) uses 120,000 random samples, 5,000 mutations, a 1,400 maximum resolution, a 64-cell grid setting and detail search. The GUI defaults to 1,800 layers. Transparent line art benefits particularly from screening candidates before GPU evaluation.

| Earlier development stage | 1,000 layers, no PNG | 1,800 layers, PNG every 50 |
| --- | ---: | ---: |
| Original reference | ~157.24 s | 300.26 s |
| Intermediate build | 38.95 s | 71.61 s |
| Ordered pipeline and screening | 8.10 s | 15.49 s |

The earlier comparison matched 49 files. The roughly 19.4× result applies to that emblem and those builds. It is not a general estimate for opaque photographs.

- Summed-area transparency checks and conservative spill tests reject impossible ellipses before scoring. Parallel preparation feeds ordered GPU batches while preserving the sequence of proposals.
- Cached edge orientations, faster inverse-CDF sampling and a deterministic random source reduced CPU overhead. Conditional draws and the original seeded sequence still matter.
- Reusing the logarithm of the maximum radius reduced sequential preparation from 9.193 to 6.336 ms per 120,000 draws. The paired generator medians moved from 7.669 to 7.410 s and 15.197 to 15.029 s. The implementation mirrors the Go 1.24 amd64 power calculation around exponent 0.5. Rerun the radius regression on toolchain or architecture changes.
- Specialised quantisation avoids a repeated radius snap within a proven range and skips colour work on initially black candidates. It preserves tie handling and the large-radius fallback. Sequential preparation fell from 6.307 to 4.450 ms. Generation overlaps CPU and GPU work, so this 29.45% reduction translated into smaller total gains.

## Quantisation results

These are paired production measurements for the [initial Linux source release](https://github.com/wtfmekk/Forza-Painter-Linux/commit/2a8ed6446e197213ee84fcdf0268ac5ec339f56f). Each row compares the radius-optimised baseline with the quantisation build. Compare within a measurement series because machine load and driver state vary between sessions.

| Case | Pairs | Baseline median | Candidate median | Time saved | Candidate wins | Files per run |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Emblem, 1,000 | 10 | 7.864 s | 7.769 s | 1.21% | 7 | 5 |
| Emblem, 1,800 | 8 | 15.285 s | 15.152 s | 0.87% | 6 | 44 |
| Resume 900 to 1,000 | 8 | 1.163 s | 1.155 s | 0.70% | 4 | 5 |
| Opaque photo | 8 | 1.072 s | 1.060 s | 1.16% | 5 | 2 |
| Star | 4 | 4.850 s | 4.838 s | 0.24% | 2 | 2 |
| Dark logo | 8 | 0.866 s | 0.840 s | 2.95% | 6 | 2 |

All 60 corresponding files matched across 92 runs. Small gains with split wins, particularly the star and resumed cases, are inconclusive in isolation. The first four default pairs were slower at the median. All four additional pairs favoured the candidate. Retain both batches in the summary.

## Paired comparison

1. Build both revisions in separate checkouts with the same Go toolchain, compiler flags and dependencies. Use `./forza-painter-geometrize-gpu/build-linux.sh` in each. Record both commit IDs, binary hashes, preset and input hashes, driver, backend, device, CPU and Go version. Keep the working installation untouched.
2. Use the same local artwork for both binaries. Keep other GPU work and profiling out of timed runs. Verify device selection in the logs. If `clinfo -l` cannot see a GPU, report the limitation. Software Vulkan checks can test compatibility but cannot establish NVIDIA throughput.
3. Alternate execution order by pair. Start with four pairs per primary workload and repeat noisy or very short cases. Keep every valid sample. Measure process startup through final output, including file writes. Report individual times, medians and paired wins. Time saved is `100 × (1 − candidate median / baseline median)`.
4. Require the expected outputs, identical relative filenames and byte-for-byte equality against the first baseline run. Compare every intermediate JSON, final JSON, preview snapshot and final PNG. Stop on a difference and locate the earliest divergent checkpoint. Keep logs and timing data outside compared directories.
5. Check the secondary cases below before recommending installation. Require repeatable end-to-end gains with no meaningful regression. Treat changed sample counts, proposal distributions, scoring or quality as separate opt-in experiments requiring visual review.

### Run the primary workloads

From the candidate checkout, set `BASE` to the baseline executable and `IMAGE` to your emblem. Use absolute paths. The following Bash example uses the Bash timer and GNU diff. The direct generator allows PNG output to be omitted at 1,000 layers. The offline Python launcher creates a preview by default.

```bash
export BASE="$HOME/baseline/forza-painter-fh6/bin/forza-painter-geometrize-go"
export IMAGE="$HOME/Pictures/emblem.png"
```

```bash
(
set -euo pipefail
: "${BASE:?Set BASE}" "${IMAGE:?Set IMAGE}"
candidate="$PWD/forza-painter-fh6/bin/forza-painter-geometrize-go"
preset="$PWD/forza-painter-fh6/config/settings/g. Sharp Decals.ini"
test -x "$BASE" && test -x "$candidate" || exit 1
TIMEFORMAT='%3R'
results=$(mktemp -d)
echo "Results in $results"
sed -e 's/^stopAt = .*/stopAt = 1000/' \
    -e 's/^saveAt = .*/saveAt = 300,600,900,1000/' "$preset" > "$results/short.ini"
sha256sum "$BASE" "$candidate" "$IMAGE" "$preset" "$results/short.ini"
for layers in 1000 1800; do
  for pair in 1 2 3 4; do
    order=(base new)
    if (( pair % 2 == 0 )); then order=(new base); fi
    for build in "${order[@]}"; do
      bin="$BASE"
      if [[ $build == new ]]; then bin="$candidate"; fi
      run="$results/$layers-$pair-$build"
      mkdir "$run"
      settings="$results/short.ini"
      options=()
      expected=5
      if [[ $layers == 1800 ]]; then
        settings="$preset"
        options=(--preview "$run/progress.png")
        expected=44
      fi
      { time "$bin" --backend opencl \
        --seed 3060 --settings "$settings" --output "$run/result" \
        "${options[@]}" "$IMAGE" > "$run.log" 2>&1
      } 2> "$run.seconds"
      grep 'OpenCL: Selected device' "$run.log"
      grep -q FINISHED "$run.log"
      test -s "$run/result.json"
      test -s "$run/result.$layers.json"
      if [[ $layers == 1800 ]]; then test -s "$run/progress.png"; fi
      test "$(find "$run" -type f | wc -l)" -eq "$expected"
      if [[ $run != "$results/$layers-1-base" ]]; then
        diff -qr "$results/$layers-1-base" "$run"
      fi
      echo "$layers $pair $build $(cat "$run.seconds")"
    done
  done
done
)
```

### Secondary workloads

Use copies of the same preset. For the two short profiles, set both `stopAt` and `saveAt` to the listed layer count. Omit PNG output for those profiles.

| Case | Seed | Settings or input |
| --- | ---: | --- |
| Resume | 66 | Both builds use the same baseline 900-layer checkpoint from the seed-3060 short run. Use the 1,000-layer settings, `--resume PATH --preserve-resume` and `--preview`. Compare the 950 and 1,000 snapshots, final preview and both JSON files. |
| Opaque photo | 2026 | 25 layers, 32,003 random samples, 5,000 mutations. Use a dense opaque image. |
| Transparent star | 14142 | 75 layers, `forceOpaqueShapes = true`. |
| Transparent dark logo | 3060 | Same 75-layer profile as the star. |

The preserved resume test intentionally changes the seed for the continuation. It checks compatibility between builds for the same continuation, not equivalence to an uninterrupted job.

## Profiling and next experiments

Run these separately from timed generation inside `forza-painter-geometrize-gpu/`.

```bash
go test ./internal/engine -run 'TestDetail|TestTransparency|TestSmallEllipse' -count=1
go test ./internal/engine -run '^$' -bench '^BenchmarkSharpPrepare$' -benchmem -count=5
```

The synthetic benchmark prepares 120,000 draws sequentially without transparency filtering. It excludes GPU scoring, mutation, rendering and disk I/O. Use a CPU profile to explain changes in that measurement. For end-to-end investigation, measure OpenCL kernel times, queue waits, host transfers, mutation and error-grid updates separately. Compare dense photographs with sparse line art before choosing a target.

Earlier experiments found buffered random draws slower than the deterministic ring, negligible gains from OpenCL stride arithmetic and little benefit from pre-scaling geometry. Lowering sample counts changes the output. Revisit these approaches only with a specific hypothesis and a comparable baseline.
