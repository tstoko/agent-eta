# Inner comparisons

Generated from the JSON files next to this one; the interpretation is in `../FINDINGS.md`, the scenarios and the rule in `../PROTOCOL.md`. Only sessions of the training period were used. Produced at commit `0bba48e`, which still has the rejected settings.

Changes are relative to `base`, predictor 0.1.0, in percent of its loss, with 95% intervals; negative is better. **harm** marks a loss that is more than 1% worse with an interval above zero. `ref_*` are plain baselines, not candidates.

## round1: `model_call` (up to 400 rows per block)

| target | scenario | variant | log loss, % | seconds loss, % | in P10-P90 | abstained | median abs. error, s | log loss by origin, % |
|---|---|---|---|---|---|---|---|---|
| model_call | corpus, running | base | 0.145 (value) | 9.574 s (value) | 0.784 | 0.000 | 6.780 | |
| model_call | corpus, running | never_nearest | -0.2 [-0.6, +0.3] | -0.1 [-0.4, +0.3] | 0.782 | 0.000 | 6.732 | -0.5 +0.0 -0.0 -0.0 |
| model_call | corpus, running | nearest_if_own_speed | +0.1 [-0.2, +0.5] | +0.0 [-0.3, +0.4] | 0.782 | 0.000 | 6.752 | +0.5 -0.0 -0.1 +0.0 |
| model_call | corpus, running | cap5k | +0.6 [+0.0, +1.2] | +1.1 [-0.1, +2.6] | 0.790 | 0.000 | 6.688 | +2.8 -0.2 -0.2 -0.4 |
| model_call | corpus, running | cap10k | +0.6 [-0.2, +1.2] | +0.9 [-0.4, +2.4] | 0.792 | 0.000 | 6.723 | +2.9 -0.4 -0.4 -0.2 |
| model_call | corpus, running | cap20k | +0.5 [-0.3, +1.2] | +0.9 [-0.4, +2.3] | 0.797 | 0.000 | 6.731 | +3.1 -0.7 -0.5 -0.3 |
| model_call | corpus, running | neff_rho0.1 | -1.1 [-1.9, -0.3] | -0.4 [-1.3, +0.5] | 0.807 | 0.000 | 6.663 | -3.1 -0.3 -0.8 +0.1 |
| model_call | corpus, running | neff_rho0.3 | -1.6 [-3.0, -0.3] | -0.5 [-2.2, +1.2] | 0.833 | 0.002 | 6.611 | -5.4 -0.4 -0.3 +0.4 |
| model_call | corpus, running | neff_rho1 | -1.7 [-3.3, -0.3] | -0.0 [-2.1, +2.1] | 0.861 | 0.273 | 6.699 | -7.8 +1.4 +1.1 +0.5 |
| model_call | corpus, running | balance0.5 | +3.3 [+1.7, +5.2] **harm** | +5.2 [+2.6, +8.3] **harm** | 0.789 | 0.003 | 6.974 | +11.8 +0.7 -0.3 -0.1 |
| model_call | corpus, running | balance1 | +14.3 [+9.9, +20.2] **harm** | +349.6 [+175.9, +606.2] **harm** | 0.778 | 0.026 | 7.333 | +47.1 +1.9 +7.3 +2.0 |
| model_call | corpus, running | no_kernel | +0.4 [-0.3, +0.9] | +0.6 [-0.5, +2.1] | 0.782 | 0.000 | 6.824 | -1.9 +0.4 +2.2 +1.2 |
| model_call | corpus, start | base | 0.245 (value) | 3.797 s (value) | 0.746 | 0.000 | 3.329 | |
| model_call | corpus, start | never_nearest | +1.5 [+0.6, +2.6] **harm** | +1.1 [+0.4, +1.9] **harm** | 0.744 | 0.000 | 3.450 | +4.3 -0.0 +1.3 -0.0 |
| model_call | corpus, start | nearest_if_own_speed | +1.4 [+0.5, +2.5] **harm** | +1.0 [+0.4, +1.8] **harm** | 0.744 | 0.000 | 3.452 | +4.3 -0.1 +0.9 +0.0 |
| model_call | corpus, start | cap5k | -0.0 [-0.9, +1.1] | -0.3 [-1.1, +0.6] | 0.756 | 0.000 | 3.212 | +0.8 -1.6 +0.2 +0.8 |
| model_call | corpus, start | cap10k | -0.1 [-0.9, +0.9] | +0.2 [-1.0, +1.4] | 0.756 | 0.000 | 3.232 | +1.3 -1.4 -1.1 +1.0 |
| model_call | corpus, start | cap20k | -0.2 [-1.1, +0.7] | +0.0 [-1.1, +1.1] | 0.759 | 0.000 | 3.185 | +1.1 -1.2 -1.4 +0.9 |
| model_call | corpus, start | neff_rho0.1 | -1.6 [-2.5, -0.4] | -0.7 [-1.2, -0.3] | 0.772 | 0.000 | 3.163 | -0.5 -0.7 -5.7 +1.1 |
| model_call | corpus, start | neff_rho0.3 | -2.2 [-3.6, -0.8] | -0.6 [-1.4, +0.1] | 0.800 | 0.000 | 3.076 | -0.5 -0.5 -9.5 +2.6 |
| model_call | corpus, start | neff_rho1 | -0.8 [-2.3, +0.6] | +2.6 [+1.2, +4.1] **harm** | 0.856 | 0.097 | 3.006 | +2.1 +0.6 -10.8 +4.7 |
| model_call | corpus, start | balance0.5 | +5.0 [+2.9, +7.0] **harm** | +3.6 [+0.1, +7.2] **harm** | 0.828 | 0.000 | 3.135 | +2.8 -0.5 +16.7 -0.0 |
| model_call | corpus, start | balance1 | +36.0 [+26.9, +44.9] **harm** | +28.0 [+11.8, +47.7] **harm** | 0.833 | 0.000 | 3.240 | +25.8 +0.2 +109.9 +1.2 |
| model_call | corpus, start | no_kernel | +4.1 [+3.2, +5.3] **harm** | +4.7 [+3.5, +6.0] **harm** | 0.735 | 0.000 | 3.671 | +3.1 +1.4 +7.3 +5.0 |
| model_call | small, running | base | 0.190 (value) | 5.628 s (value) | 0.801 | 0.428 | 3.588 | |
| model_call | small, running | never_nearest | +0.1 [-0.2, +0.5] | +0.6 [+0.2, +1.1] | 0.794 | 0.442 | 3.603 |  |
| model_call | small, running | nearest_if_own_speed | -0.0 [-0.2, +0.1] | +0.0 [-0.1, +0.2] | 0.801 | 0.435 | 3.588 |  |
| model_call | small, running | cap5k | +0.0 [+0.0, +0.0] | +0.0 [+0.0, +0.0] | 0.801 | 0.428 | 3.588 |  |
| model_call | small, running | cap10k | +0.0 [+0.0, +0.0] | +0.0 [+0.0, +0.0] | 0.801 | 0.428 | 3.588 |  |
| model_call | small, running | cap20k | +0.0 [+0.0, +0.0] | +0.0 [+0.0, +0.0] | 0.801 | 0.428 | 3.588 |  |
| model_call | small, running | neff_rho0.1 | +0.5 [-0.2, +1.4] | +2.9 [+0.6, +6.0] **harm** | 0.857 | 0.522 | 3.576 |  |
| model_call | small, running | neff_rho0.3 | +2.9 [+1.5, +5.0] **harm** | +12.3 [+6.9, +21.4] **harm** | 0.902 | 0.840 | 3.188 |  |
| model_call | small, running | neff_rho1 | -0.2 [-7.9, +8.1] | +7.4 [-6.5, +31.1] | 0.727 | 0.995 | 5.709 |  |
| model_call | small, running | balance0.5 | +0.2 [-0.6, +1.0] | -0.2 [-1.9, +1.4] | 0.801 | 0.435 | 3.656 |  |
| model_call | small, running | balance1 | +1.1 [+0.0, +2.4] **harm** | +1.2 [-0.5, +3.5] | 0.799 | 0.460 | 3.748 |  |
| model_call | small, running | no_kernel | +0.6 [-0.3, +1.7] | +0.1 [-2.0, +2.2] | 0.803 | 0.341 | 3.561 |  |
| model_call | small, start | base | 0.252 (value) | 4.463 s (value) | 0.754 | 0.215 | 2.641 | |
| model_call | small, start | never_nearest | -0.5 [-1.0, +0.1] | +0.5 [+0.0, +1.0] | 0.753 | 0.224 | 2.687 |  |
| model_call | small, start | nearest_if_own_speed | -0.2 [-0.4, -0.0] | +0.1 [-0.1, +0.3] | 0.755 | 0.223 | 2.634 |  |
| model_call | small, start | cap5k | +0.0 [+0.0, +0.0] | +0.0 [+0.0, +0.0] | 0.754 | 0.215 | 2.641 |  |
| model_call | small, start | cap10k | +0.0 [+0.0, +0.0] | +0.0 [+0.0, +0.0] | 0.754 | 0.215 | 2.641 |  |
| model_call | small, start | cap20k | +0.0 [+0.0, +0.0] | +0.0 [+0.0, +0.0] | 0.754 | 0.215 | 2.641 |  |
| model_call | small, start | neff_rho0.1 | +0.6 [+0.2, +1.1] | +5.0 [+2.9, +7.5] **harm** | 0.800 | 0.321 | 2.617 |  |
| model_call | small, start | neff_rho0.3 | +2.9 [+1.6, +4.2] **harm** | +26.5 [+7.9, +50.2] **harm** | 0.861 | 0.748 | 2.105 |  |
| model_call | small, start | neff_rho1 | +0.8 [-3.2, +11.2] | +230.9 [+5.8, +681.7] **harm** | 0.808 | 0.988 | 2.055 |  |
| model_call | small, start | balance0.5 | -0.1 [-0.4, +0.3] | +0.9 [-0.2, +2.0] | 0.760 | 0.221 | 2.624 |  |
| model_call | small, start | balance1 | +0.8 [+0.3, +1.3] | +3.9 [+1.6, +7.0] **harm** | 0.764 | 0.237 | 2.651 |  |
| model_call | small, start | no_kernel | +2.0 [+1.5, +2.5] **harm** | +0.4 [-1.8, +2.6] | 0.750 | 0.090 | 2.848 |  |
| model_call | synthetic, running | base | 0.176 (value) | 49.207 s (value) | 0.787 | 0.349 | 46.109 | |
| model_call | synthetic, running | never_nearest | +0.0 [+0.0, +0.0] | +0.0 [+0.0, +0.0] | 0.787 | 0.349 | 46.109 |  |
| model_call | synthetic, running | nearest_if_own_speed | +0.0 [+0.0, +0.0] | +0.0 [+0.0, +0.0] | 0.787 | 0.349 | 46.109 |  |
| model_call | synthetic, running | cap5k | +0.0 [+0.0, +0.0] | +0.0 [+0.0, +0.0] | 0.787 | 0.349 | 46.109 |  |
| model_call | synthetic, running | cap10k | +0.0 [+0.0, +0.0] | +0.0 [+0.0, +0.0] | 0.787 | 0.349 | 46.109 |  |
| model_call | synthetic, running | cap20k | +0.0 [+0.0, +0.0] | +0.0 [+0.0, +0.0] | 0.787 | 0.349 | 46.109 |  |
| model_call | synthetic, running | neff_rho0.1 | -0.2 [-0.4, -0.0] | +0.1 [-0.2, +0.4] | 0.795 | 0.377 | 46.683 |  |
| model_call | synthetic, running | neff_rho0.3 | -0.3 [-0.6, +0.0] | -0.0 [-0.6, +0.7] | 0.817 | 0.461 | 45.565 |  |
| model_call | synthetic, running | neff_rho1 | +0.3 [-0.1, +0.8] | +1.1 [+0.2, +2.1] **harm** | 0.847 | 0.578 | 44.283 |  |
| model_call | synthetic, running | balance0.5 | +0.0 [-0.0, +0.0] | -0.0 [-0.0, +0.0] | 0.787 | 0.349 | 46.109 |  |
| model_call | synthetic, running | balance1 | -0.0 [-0.0, +0.0] | +0.0 [-0.0, +0.0] | 0.787 | 0.349 | 46.109 |  |
| model_call | synthetic, running | no_kernel | +0.0 [+0.0, +0.0] | +0.0 [+0.0, +0.0] | 0.787 | 0.349 | 46.109 |  |
| model_call | synthetic, start | base | 0.286 (value) | 37.482 s (value) | 0.762 | 0.200 | 38.507 | |
| model_call | synthetic, start | never_nearest | +0.0 [+0.0, +0.0] | +0.0 [+0.0, +0.0] | 0.762 | 0.200 | 38.507 |  |
| model_call | synthetic, start | nearest_if_own_speed | +0.0 [+0.0, +0.0] | +0.0 [+0.0, +0.0] | 0.762 | 0.200 | 38.507 |  |
| model_call | synthetic, start | cap5k | +0.0 [+0.0, +0.0] | +0.0 [+0.0, +0.0] | 0.762 | 0.200 | 38.507 |  |
| model_call | synthetic, start | cap10k | +0.0 [+0.0, +0.0] | +0.0 [+0.0, +0.0] | 0.762 | 0.200 | 38.507 |  |
| model_call | synthetic, start | cap20k | +0.0 [+0.0, +0.0] | +0.0 [+0.0, +0.0] | 0.762 | 0.200 | 38.507 |  |
| model_call | synthetic, start | neff_rho0.1 | -0.1 [-0.2, -0.1] | +0.2 [-0.0, +0.4] | 0.778 | 0.200 | 38.507 |  |
| model_call | synthetic, start | neff_rho0.3 | -0.3 [-0.6, -0.1] | +0.6 [-0.0, +1.3] | 0.794 | 0.300 | 38.170 |  |
| model_call | synthetic, start | neff_rho1 | +0.2 [+0.0, +0.4] | +0.4 [-0.0, +0.9] | 0.810 | 0.500 | 36.465 |  |
| model_call | synthetic, start | balance0.5 | -0.0 [-0.0, +0.0] | +0.0 [-0.0, +0.0] | 0.762 | 0.200 | 38.507 |  |
| model_call | synthetic, start | balance1 | -0.0 [-0.0, +0.0] | +0.0 [-0.0, +0.0] | 0.762 | 0.200 | 38.507 |  |
| model_call | synthetic, start | no_kernel | +0.0 [+0.0, +0.0] | +0.0 [+0.0, +0.0] | 0.762 | 0.200 | 38.507 |  |
| model_call | unseen, start | base | 0.256 (value) | 21.747 s (value) | 0.711 | 0.000 | 2.835 | |
| model_call | unseen, start | never_nearest | -0.0 [-1.7, +1.8] | +11.1 [+4.6, +22.0] **harm** | 0.713 | 0.000 | 3.377 |  |
| model_call | unseen, start | nearest_if_own_speed | -1.3 [-2.3, -0.1] | -0.1 [-0.5, +0.0] | 0.721 | 0.000 | 3.193 |  |
| model_call | unseen, start | cap5k | -0.6 [-0.9, -0.3] | +0.0 [-0.2, +0.2] | 0.719 | 0.000 | 2.779 |  |
| model_call | unseen, start | cap10k | -0.8 [-1.1, -0.5] | +0.0 [-0.2, +0.2] | 0.719 | 0.000 | 2.768 |  |
| model_call | unseen, start | cap20k | -0.9 [-1.3, -0.5] | +11.5 [-0.1, +16.0] | 0.727 | 0.000 | 2.720 |  |
| model_call | unseen, start | neff_rho0.1 | -2.2 [-2.7, -1.6] | -67.6 [-81.9, -26.2] | 0.742 | 0.000 | 2.837 |  |
| model_call | unseen, start | neff_rho0.3 | -2.9 [-3.8, -2.1] | -73.8 [-85.2, -33.9] | 0.769 | 0.000 | 2.849 |  |
| model_call | unseen, start | neff_rho1 | -1.0 [-2.7, +0.8] | -78.3 [-87.4, -46.8] | 0.815 | 0.128 | 2.929 |  |
| model_call | unseen, start | balance0.5 | +0.3 [-0.4, +0.9] | -78.8 [-88.2, -40.0] | 0.728 | 0.000 | 2.861 |  |
| model_call | unseen, start | balance1 | +3.4 [+2.0, +4.9] **harm** | -77.3 [-87.4, -34.3] | 0.752 | 0.000 | 3.050 |  |
| model_call | unseen, start | no_kernel | +1.5 [+0.9, +2.1] **harm** | -78.9 [-88.3, -40.3] | 0.717 | 0.000 | 2.958 |  |
| model_call | workspace, running | base | 0.139 (value) | 10.317 s (value) | 0.803 | 0.014 | 6.406 | |
| model_call | workspace, running | never_nearest | +0.0 [+0.0, +0.1] | +0.4 [+0.0, +1.1] | 0.802 | 0.015 | 6.411 | +0.1 +0.0 +0.1 +0.0 |
| model_call | workspace, running | nearest_if_own_speed | +0.0 [+0.0, +0.0] | +0.0 [+0.0, +0.0] | 0.803 | 0.014 | 6.406 | +0.0 +0.0 +0.0 +0.0 |
| model_call | workspace, running | cap5k | -0.1 [-0.5, +0.3] | -0.2 [-0.7, +0.1] | 0.801 | 0.012 | 6.419 | +0.4 -0.4 -0.1 -0.2 |
| model_call | workspace, running | cap10k | -0.1 [-0.6, +0.3] | -0.3 [-0.8, +0.0] | 0.801 | 0.012 | 6.443 | +0.3 -0.6 -0.0 -0.2 |
| model_call | workspace, running | cap20k | -0.0 [-0.5, +0.4] | -0.2 [-0.8, +0.1] | 0.802 | 0.012 | 6.457 | +0.4 -0.5 -0.0 -0.0 |
| model_call | workspace, running | neff_rho0.1 | +0.5 [+0.0, +1.0] | +5.3 [+0.0, +14.9] **harm** | 0.826 | 0.010 | 6.521 | +1.0 +0.4 +0.3 +0.1 |
| model_call | workspace, running | neff_rho0.3 | +1.5 [+0.6, +2.9] **harm** | +15.8 [+1.3, +45.5] **harm** | 0.840 | 0.079 | 6.526 | +2.2 +1.3 +2.3 +0.4 |
| model_call | workspace, running | neff_rho1 | +3.0 [+2.0, +5.7] **harm** | +4.8 [+3.2, +9.6] **harm** | 0.871 | 0.434 | 6.509 | +1.9 +2.4 +5.6 +2.9 |
| model_call | workspace, running | balance0.5 | +1.3 [+0.4, +2.3] **harm** | +25.2 [+1.0, +90.6] **harm** | 0.801 | 0.013 | 6.604 | +3.2 +0.5 +1.9 -0.3 |
| model_call | workspace, running | balance1 | +4.8 [+1.9, +7.7] **harm** | +33.8 [+5.4, +101.2] **harm** | 0.800 | 0.022 | 6.842 | +10.2 +1.2 +5.0 +2.7 |
| model_call | workspace, running | no_kernel | +1.6 [+1.1, +2.6] **harm** | +22.7 [+1.2, +67.7] **harm** | 0.802 | 0.011 | 6.573 | +0.8 +2.0 +2.2 +1.6 |
| model_call | workspace, start | base | 0.213 (value) | 3.551 s (value) | 0.792 | 0.001 | 2.449 | |
| model_call | workspace, start | never_nearest | -0.1 [-0.4, +0.0] | -0.0 [-0.1, +0.1] | 0.792 | 0.001 | 2.446 | -0.1 -0.1 -0.0 -0.2 |
| model_call | workspace, start | nearest_if_own_speed | +0.0 [+0.0, +0.0] | +0.0 [+0.0, +0.0] | 0.792 | 0.001 | 2.449 | +0.0 +0.0 +0.0 +0.0 |
| model_call | workspace, start | cap5k | +0.5 [+0.1, +0.9] | +0.3 [-0.2, +0.7] | 0.792 | 0.001 | 2.478 | +0.5 +0.6 +0.1 +0.8 |
| model_call | workspace, start | cap10k | +0.3 [-0.1, +0.9] | +0.1 [-0.3, +0.8] | 0.792 | 0.001 | 2.441 | +0.7 -0.0 +0.0 +0.4 |
| model_call | workspace, start | cap20k | +0.3 [-0.1, +1.1] | +0.2 [-0.4, +1.0] | 0.790 | 0.001 | 2.454 | +0.8 -0.1 -0.1 +0.7 |
| model_call | workspace, start | neff_rho0.1 | +1.2 [+0.5, +2.0] **harm** | +0.8 [+0.3, +1.9] | 0.815 | 0.002 | 2.419 | +2.0 +1.0 +0.7 +1.0 |
| model_call | workspace, start | neff_rho0.3 | +4.1 [+2.8, +7.2] **harm** | +2.1 [+1.2, +4.6] **harm** | 0.848 | 0.035 | 2.371 | +4.7 +5.0 +3.0 +3.4 |
| model_call | workspace, start | neff_rho1 | +6.5 [+3.6, +9.7] **harm** | +6.2 [+2.5, +11.4] **harm** | 0.906 | 0.323 | 2.277 | +9.1 +3.4 +6.2 +7.1 |
| model_call | workspace, start | balance0.5 | -1.6 [-6.0, +0.4] | +1.0 [-0.8, +3.2] | 0.810 | 0.001 | 2.462 | +1.3 -6.0 -0.7 -0.1 |
| model_call | workspace, start | balance1 | +0.3 [-6.4, +4.8] | +7.9 [+0.4, +18.0] **harm** | 0.815 | 0.001 | 2.573 | +8.0 -7.6 +0.6 +1.5 |
| model_call | workspace, start | no_kernel | +4.0 [+3.5, +5.1] **harm** | +3.7 [+2.7, +5.4] **harm** | 0.786 | 0.000 | 2.734 | +3.4 +3.5 +3.9 +5.6 |

## round1: `tool_call` (up to 400 rows per block)

| target | scenario | variant | log loss, % | seconds loss, % | in P10-P90 | abstained | median abs. error, s | log loss by origin, % |
|---|---|---|---|---|---|---|---|---|
| tool_call | corpus, running | base | 0.322 (value) | 31.049 s (value) | 0.755 | 0.001 | 3.839 | |
| tool_call | corpus, running | never_nearest | +0.0 [+0.0, +0.0] | +0.0 [+0.0, +0.0] | 0.755 | 0.001 | 3.839 | +0.0 +0.0 +0.0 +0.0 |
| tool_call | corpus, running | nearest_if_own_speed | +0.0 [+0.0, +0.0] | +0.0 [+0.0, +0.0] | 0.755 | 0.001 | 3.839 | +0.0 +0.0 +0.0 +0.0 |
| tool_call | corpus, running | cap5k | -2.0 [-3.8, -0.4] | -3.7 [-7.5, -0.4] | 0.777 | 0.000 | 3.873 | -1.2 -3.4 -2.8 -1.0 |
| tool_call | corpus, running | cap10k | -3.2 [-5.1, -1.5] | -3.0 [-6.9, -0.1] | 0.781 | 0.000 | 4.321 | -0.6 -4.3 -6.7 -1.7 |
| tool_call | corpus, running | cap20k | -2.8 [-4.5, -1.3] | -2.4 [-5.7, +0.4] | 0.779 | 0.000 | 4.332 | +0.7 -4.5 -7.1 -1.4 |
| tool_call | corpus, running | neff_rho0.1 | -0.0 [-0.3, +0.2] | +0.5 [-0.0, +1.1] | 0.763 | 0.000 | 3.858 | -0.2 -0.6 -0.3 +0.9 |
| tool_call | corpus, running | neff_rho0.3 | +0.1 [-0.5, +0.7] | +1.8 [+0.3, +3.9] **harm** | 0.778 | 0.000 | 3.782 | -0.1 -1.2 -0.8 +2.1 |
| tool_call | corpus, running | neff_rho1 | +1.7 [-0.0, +3.5] | +18.3 [+9.9, +30.8] **harm** | 0.848 | 0.113 | 4.443 | +0.8 +1.3 -1.7 +6.7 |
| tool_call | corpus, running | balance0.5 | -0.6 [-1.3, +0.3] | +10.6 [+3.5, +19.9] **harm** | 0.764 | 0.002 | 4.171 | +0.6 -0.3 -1.5 -1.3 |
| tool_call | corpus, running | balance1 | -0.2 [-1.7, +1.3] | +22.6 [+11.1, +38.9] **harm** | 0.777 | 0.003 | 4.384 | +0.7 +0.7 -0.5 -1.9 |
| tool_call | corpus, running | no_kernel | +0.8 [+0.3, +1.4] | -1.7 [-4.1, -0.1] | 0.754 | 0.000 | 3.895 | +1.2 +0.1 +1.3 +0.6 |
| tool_call | corpus, start | base | 0.466 (value) | 5.843 s (value) | 0.739 | 0.000 | 0.174 | |
| tool_call | corpus, start | never_nearest | +0.0 [+0.0, +0.0] | +0.0 [+0.0, +0.0] | 0.739 | 0.000 | 0.174 | +0.0 +0.0 +0.0 +0.0 |
| tool_call | corpus, start | nearest_if_own_speed | +0.0 [+0.0, +0.0] | +0.0 [+0.0, +0.0] | 0.739 | 0.000 | 0.174 | +0.0 +0.0 +0.0 +0.0 |
| tool_call | corpus, start | cap5k | -0.6 [-1.7, +0.3] | -0.7 [-1.9, +0.2] | 0.748 | 0.000 | 0.151 | -0.8 +0.9 -2.1 -0.5 |
| tool_call | corpus, start | cap10k | -1.1 [-2.6, +0.3] | -1.1 [-3.4, +0.4] | 0.785 | 0.000 | 0.151 | -0.8 +1.1 -3.6 -1.0 |
| tool_call | corpus, start | cap20k | -1.2 [-2.7, +0.1] | -0.7 [-2.7, +0.9] | 0.788 | 0.000 | 0.163 | -0.8 -0.4 -3.5 +0.0 |
| tool_call | corpus, start | neff_rho0.1 | +0.6 [+0.0, +1.0] | -0.3 [-0.9, +0.1] | 0.756 | 0.000 | 0.174 | +1.1 +0.0 +0.1 +1.1 |
| tool_call | corpus, start | neff_rho0.3 | +1.3 [+0.4, +2.1] **harm** | -0.6 [-2.0, +0.2] | 0.771 | 0.000 | 0.176 | +1.7 +0.1 +0.3 +3.2 |
| tool_call | corpus, start | neff_rho1 | +3.3 [+1.6, +5.1] **harm** | -0.1 [-2.4, +2.2] | 0.803 | 0.000 | 0.174 | +4.9 -0.1 +0.6 +8.4 |
| tool_call | corpus, start | balance0.5 | -0.5 [-1.3, +0.3] | -0.3 [-1.3, +0.6] | 0.769 | 0.000 | 0.155 | +1.7 -1.6 -0.3 -1.7 |
| tool_call | corpus, start | balance1 | +0.2 [-1.4, +1.8] | +1.1 [-1.0, +3.7] | 0.782 | 0.000 | 0.144 | +4.5 -2.8 -0.6 +0.1 |
| tool_call | corpus, start | no_kernel | +0.7 [+0.4, +1.1] | +0.2 [-1.0, +1.6] | 0.734 | 0.000 | 0.176 | +0.0 +0.4 +0.9 +1.5 |
| tool_call | small, running | base | 0.412 (value) | 14.381 s (value) | 0.759 | 0.532 | 0.284 | |
| tool_call | small, running | never_nearest | +0.0 [+0.0, +0.0] | +0.0 [+0.0, +0.0] | 0.759 | 0.532 | 0.284 |  |
| tool_call | small, running | nearest_if_own_speed | +0.0 [+0.0, +0.0] | +0.0 [+0.0, +0.0] | 0.759 | 0.532 | 0.284 |  |
| tool_call | small, running | cap5k | +0.0 [+0.0, +0.0] | +0.0 [+0.0, +0.0] | 0.759 | 0.532 | 0.284 |  |
| tool_call | small, running | cap10k | +0.0 [+0.0, +0.0] | +0.0 [+0.0, +0.0] | 0.759 | 0.532 | 0.284 |  |
| tool_call | small, running | cap20k | +0.0 [+0.0, +0.0] | +0.0 [+0.0, +0.0] | 0.759 | 0.532 | 0.284 |  |
| tool_call | small, running | neff_rho0.1 | -0.5 [-1.4, +0.6] | +2.4 [-0.6, +9.7] | 0.831 | 0.650 | 0.235 |  |
| tool_call | small, running | neff_rho0.3 | +0.1 [-2.5, +3.1] | -0.6 [-15.0, +27.1] | 0.859 | 0.882 | 0.168 |  |
| tool_call | small, running | neff_rho1 | -7.0 [-9.4, +23.2] | +205.3 [+6.3, +2924.1] **harm** | 0.857 | 0.995 | 1.106 |  |
| tool_call | small, running | balance0.5 | -0.1 [-0.9, +0.9] | -2.8 [-7.1, +2.4] | 0.766 | 0.543 | 0.289 |  |
| tool_call | small, running | balance1 | +0.6 [-0.6, +2.2] | +1.4 [-1.4, +6.2] | 0.764 | 0.566 | 0.304 |  |
| tool_call | small, running | no_kernel | +3.8 [+1.0, +6.7] **harm** | +11.2 [-0.4, +21.2] | 0.794 | 0.401 | 0.446 |  |
| tool_call | small, start | base | 0.483 (value) | 8.502 s (value) | 0.736 | 0.341 | 0.095 | |
| tool_call | small, start | never_nearest | +0.0 [+0.0, +0.0] | +0.0 [+0.0, +0.0] | 0.736 | 0.341 | 0.095 |  |
| tool_call | small, start | nearest_if_own_speed | +0.0 [+0.0, +0.0] | +0.0 [+0.0, +0.0] | 0.736 | 0.341 | 0.095 |  |
| tool_call | small, start | cap5k | +0.0 [+0.0, +0.0] | +0.0 [+0.0, +0.0] | 0.736 | 0.341 | 0.095 |  |
| tool_call | small, start | cap10k | +0.0 [+0.0, +0.0] | +0.0 [+0.0, +0.0] | 0.736 | 0.341 | 0.095 |  |
| tool_call | small, start | cap20k | +0.0 [+0.0, +0.0] | +0.0 [+0.0, +0.0] | 0.736 | 0.341 | 0.095 |  |
| tool_call | small, start | neff_rho0.1 | +0.1 [-0.6, +0.8] | +4.9 [-1.9, +16.0] | 0.792 | 0.488 | 0.089 |  |
| tool_call | small, start | neff_rho0.3 | +1.4 [-0.3, +3.6] | +26.3 [+6.9, +59.9] **harm** | 0.844 | 0.822 | 0.091 |  |
| tool_call | small, start | neff_rho1 | +4.4 [-2.7, +23.5] | +400.1 [+59.2, +3694.9] **harm** | 0.895 | 0.994 | 0.144 |  |
| tool_call | small, start | balance0.5 | -0.2 [-0.7, +0.2] | -0.5 [-4.6, +5.0] | 0.739 | 0.348 | 0.092 |  |
| tool_call | small, start | balance1 | +0.1 [-0.7, +0.9] | +5.7 [-0.6, +17.6] | 0.741 | 0.369 | 0.090 |  |
| tool_call | small, start | no_kernel | +4.9 [+3.2, +6.8] **harm** | +3.9 [-6.7, +11.2] | 0.768 | 0.166 | 0.119 |  |
| tool_call | workspace, running | base | 0.270 (value) | 26.765 s (value) | 0.806 | 0.013 | 3.278 | |
| tool_call | workspace, running | never_nearest | +0.0 [+0.0, +0.0] | +0.0 [+0.0, +0.0] | 0.806 | 0.013 | 3.278 | +0.0 +0.0 +0.0 +0.0 |
| tool_call | workspace, running | nearest_if_own_speed | +0.0 [+0.0, +0.0] | +0.0 [+0.0, +0.0] | 0.806 | 0.013 | 3.278 | +0.0 +0.0 +0.0 +0.0 |
| tool_call | workspace, running | cap5k | +1.6 [+0.4, +2.7] **harm** | +3.1 [+1.0, +5.1] **harm** | 0.808 | 0.012 | 3.357 | +2.1 +0.5 +3.0 +0.8 |
| tool_call | workspace, running | cap10k | +2.0 [+0.9, +2.9] **harm** | +3.4 [+1.1, +6.0] **harm** | 0.813 | 0.012 | 3.280 | +1.5 +0.8 +4.0 +1.8 |
| tool_call | workspace, running | cap20k | +2.2 [+1.1, +3.1] **harm** | +3.5 [+1.1, +6.0] **harm** | 0.812 | 0.012 | 3.223 | +1.7 +0.9 +4.3 +2.0 |
| tool_call | workspace, running | neff_rho0.1 | -0.4 [-0.8, +0.0] | -0.1 [-1.7, +1.9] | 0.832 | 0.017 | 3.057 | -0.3 -0.4 -0.5 -0.2 |
| tool_call | workspace, running | neff_rho0.3 | +0.4 [-0.2, +1.7] | +1.9 [-0.5, +5.0] | 0.855 | 0.091 | 2.702 | +0.5 +1.0 -0.0 +0.2 |
| tool_call | workspace, running | neff_rho1 | +2.7 [+1.6, +4.0] **harm** | +7.7 [+0.4, +21.4] **harm** | 0.905 | 0.497 | 2.218 | +3.2 +2.6 +2.3 +2.3 |
| tool_call | workspace, running | balance0.5 | -0.0 [-1.0, +1.2] | +0.7 [-1.4, +3.7] | 0.811 | 0.016 | 3.088 | +0.9 +1.6 -1.2 -1.5 |
| tool_call | workspace, running | balance1 | +1.8 [-0.4, +4.8] | +4.6 [-0.4, +13.6] | 0.807 | 0.018 | 3.231 | +4.1 +4.4 +0.3 -1.7 |
| tool_call | workspace, running | no_kernel | +2.5 [+1.9, +3.4] **harm** | +1.0 [-1.8, +2.7] | 0.802 | 0.011 | 3.432 | +3.9 +1.7 +2.0 +2.0 |
| tool_call | workspace, start | base | 0.379 (value) | 5.270 s (value) | 0.804 | 0.001 | 0.104 | |
| tool_call | workspace, start | never_nearest | +0.0 [+0.0, +0.0] | +0.0 [+0.0, +0.0] | 0.804 | 0.001 | 0.104 | +0.0 +0.0 +0.0 +0.0 |
| tool_call | workspace, start | nearest_if_own_speed | +0.0 [+0.0, +0.0] | +0.0 [+0.0, +0.0] | 0.804 | 0.001 | 0.104 | +0.0 +0.0 +0.0 +0.0 |
| tool_call | workspace, start | cap5k | +1.7 [+0.5, +2.3] **harm** | +1.5 [-1.3, +6.2] | 0.805 | 0.001 | 0.112 | +0.9 +2.1 +2.2 +1.6 |
| tool_call | workspace, start | cap10k | +2.5 [+0.6, +3.5] **harm** | +2.0 [-1.3, +6.5] | 0.809 | 0.001 | 0.102 | +0.9 +3.7 +3.3 +1.9 |
| tool_call | workspace, start | cap20k | +3.0 [+0.7, +4.3] **harm** | +1.8 [-1.3, +6.4] | 0.811 | 0.001 | 0.101 | +0.9 +5.3 +3.4 +2.2 |
| tool_call | workspace, start | neff_rho0.1 | +0.4 [-0.1, +1.4] | -1.1 [-5.2, +2.6] | 0.834 | 0.001 | 0.103 | +1.2 -0.5 -0.3 +1.2 |
| tool_call | workspace, start | neff_rho0.3 | +1.6 [+0.1, +4.6] **harm** | +1.3 [-3.5, +9.5] | 0.864 | 0.062 | 0.103 | +1.9 +1.1 +0.1 +3.5 |
| tool_call | workspace, start | neff_rho1 | +3.1 [+1.0, +6.5] **harm** | +10.0 [-0.6, +35.1] | 0.916 | 0.381 | 0.101 | +1.8 +1.3 +1.9 +7.3 |
| tool_call | workspace, start | balance0.5 | -1.5 [-3.4, +0.1] | +0.7 [-1.3, +5.6] | 0.816 | 0.001 | 0.098 | -0.9 -2.9 +0.9 -3.5 |
| tool_call | workspace, start | balance1 | +0.1 [-2.7, +3.4] | +3.1 [-1.5, +13.5] | 0.816 | 0.001 | 0.102 | +1.9 -2.7 +3.7 -2.9 |
| tool_call | workspace, start | no_kernel | +2.8 [+1.7, +4.2] **harm** | +2.0 [-1.7, +6.5] | 0.801 | 0.001 | 0.119 | +3.2 +1.7 +2.7 +3.7 |

## round2: `model_call` (up to 400 rows per block)

| target | scenario | variant | log loss, % | seconds loss, % | in P10-P90 | abstained | median abs. error, s | log loss by origin, % |
|---|---|---|---|---|---|---|---|---|
| model_call | corpus, running | base | 0.145 (value) | 9.574 s (value) | 0.784 | 0.000 | 6.780 | |
| model_call | corpus, running | nearest_counts_models | +0.1 [-0.2, +0.3] | -0.0 [-0.3, +0.3] | 0.782 | 0.000 | 6.738 | +0.3 -0.0 -0.0 +0.0 |
| model_call | corpus, running | nearest_half | +0.0 [-0.1, +0.2] | -0.0 [-0.2, +0.1] | 0.783 | 0.000 | 6.771 | +0.2 -0.1 -0.0 +0.0 |
| model_call | corpus, running | cap20k_half_life_7 | -0.1 [-0.7, +0.3] | +0.3 [-0.8, +1.8] | 0.794 | 0.008 | 6.578 | +1.0 -0.2 -0.4 -1.0 |
| model_call | corpus, running | cap20k_half_life_14 | +0.3 [-0.3, +0.9] | +0.6 [-0.6, +2.0] | 0.795 | 0.001 | 6.732 | +2.6 -0.5 -0.5 -0.6 |
| model_call | corpus, running | session_rows_100 | +2.2 [+1.0, +3.3] **harm** | +3.4 [+1.4, +5.5] **harm** | 0.785 | 0.000 | 6.808 | +7.6 +0.1 -0.6 +0.5 |
| model_call | corpus, running | session_rows_200 | +1.5 [+0.5, +2.5] **harm** | +2.6 [+0.8, +4.4] **harm** | 0.787 | 0.000 | 6.789 | +6.6 -0.4 -0.4 -0.4 |
| model_call | corpus, running | same_session | +0.0 [+0.0, +0.0] | +0.0 [+0.0, +0.0] | 0.784 | 0.000 | 6.780 | +0.0 +0.0 +0.0 +0.0 |
| model_call | corpus, running | new_session_range_0.1 | -0.0 [-0.4, +0.2] | +0.1 [-0.3, +0.5] | 0.810 | 0.000 | 6.780 | +0.3 -0.7 +0.6 -0.3 |
| model_call | corpus, running | new_session_range_0.3 | +1.2 [+0.4, +2.0] **harm** | +2.3 [+0.8, +4.4] **harm** | 0.851 | 0.000 | 6.780 | +2.0 -0.1 +3.4 -0.2 |
| model_call | corpus, running | range_all_0.1 | -0.0 [-0.4, +0.2] | +0.1 [-0.3, +0.5] | 0.810 | 0.000 | 6.780 | +0.3 -0.7 +0.6 -0.3 |
| model_call | corpus, running | ref_all | -2.0 [-4.0, -0.1] | -1.1 [-3.7, +1.3] | 0.806 | 0.000 | 6.626 | -5.9 -1.2 -1.4 +1.0 |
| model_call | corpus, running | ref_key | -0.2 [-2.0, +1.5] | +0.4 [-1.9, +2.3] | 0.798 | 0.000 | 6.904 | -1.8 -1.1 +1.6 +0.9 |
| model_call | corpus, start | base | 0.245 (value) | 3.797 s (value) | 0.746 | 0.000 | 3.329 | |
| model_call | corpus, start | nearest_counts_models | +0.8 [+0.2, +1.6] | +0.8 [+0.2, +1.4] | 0.749 | 0.000 | 3.398 | +2.9 -0.4 +0.6 +0.0 |
| model_call | corpus, start | nearest_half | +0.4 [-0.0, +0.9] | +0.4 [+0.1, +0.9] | 0.749 | 0.000 | 3.355 | +1.7 -0.7 +0.3 +0.0 |
| model_call | corpus, start | cap20k_half_life_7 | -0.5 [-1.2, +0.6] | -0.3 [-1.4, +1.3] | 0.757 | 0.000 | 3.248 | +0.0 -0.9 -1.1 +0.2 |
| model_call | corpus, start | cap20k_half_life_14 | -0.5 [-1.3, +0.5] | -0.3 [-1.3, +0.9] | 0.758 | 0.000 | 3.195 | +0.3 -1.2 -1.3 +0.6 |
| model_call | corpus, start | session_rows_100 | -2.0 [-3.2, -0.8] | -0.4 [-2.1, +1.1] | 0.791 | 0.000 | 2.978 | +0.3 +0.3 -8.8 +0.7 |
| model_call | corpus, start | session_rows_200 | -1.3 [-2.2, -0.4] | -0.4 [-1.8, +0.9] | 0.759 | 0.000 | 3.113 | -0.0 -0.2 -4.7 -0.1 |
| model_call | corpus, start | same_session | +0.0 [+0.0, +0.0] | +0.0 [+0.0, +0.0] | 0.746 | 0.000 | 3.329 | +0.0 +0.0 +0.0 +0.0 |
| model_call | corpus, start | new_session_range_0.1 | -0.3 [-0.5, -0.1] | +0.2 [-0.3, +0.7] | 0.766 | 0.000 | 3.329 | -0.0 -0.3 -0.8 -0.1 |
| model_call | corpus, start | new_session_range_0.3 | +0.4 [-0.4, +1.1] | +3.5 [+1.5, +5.6] **harm** | 0.831 | 0.000 | 3.329 | +0.9 -0.1 +0.4 +0.2 |
| model_call | corpus, start | range_all_0.1 | -0.3 [-0.5, -0.1] | +0.2 [-0.3, +0.7] | 0.766 | 0.000 | 3.329 | -0.0 -0.3 -0.8 -0.1 |
| model_call | corpus, start | ref_all | +0.2 [-2.8, +3.3] | +0.2 [-2.4, +2.5] | 0.812 | 0.000 | 2.752 | +6.3 +3.0 -19.8 +14.3 |
| model_call | corpus, start | ref_key | +5.4 [+3.9, +7.2] **harm** | +5.8 [+4.2, +7.6] **harm** | 0.749 | 0.000 | 3.575 | +6.8 +2.1 +6.9 +5.7 |
| model_call | small, running | base | 0.190 (value) | 5.628 s (value) | 0.801 | 0.428 | 3.588 | |
| model_call | small, running | nearest_counts_models | +0.0 [-0.1, +0.1] | +0.1 [-0.0, +0.2] | 0.801 | 0.434 | 3.588 |  |
| model_call | small, running | nearest_half | -0.0 [-0.1, +0.0] | +0.0 [-0.0, +0.1] | 0.801 | 0.430 | 3.583 |  |
| model_call | small, running | session_rows_100 | +0.0 [+0.0, +0.0] | +0.0 [+0.0, +0.0] | 0.801 | 0.428 | 3.588 |  |
| model_call | small, running | session_rows_200 | +0.0 [+0.0, +0.0] | +0.0 [+0.0, +0.0] | 0.801 | 0.428 | 3.588 |  |
| model_call | small, running | same_session | +0.3 [-0.4, +0.9] | +0.9 [-0.6, +2.5] | 0.796 | 0.434 | 3.615 |  |
| model_call | small, running | new_session_range_0.1 | +0.3 [-0.1, +0.7] | +1.7 [+0.3, +3.6] **harm** | 0.821 | 0.428 | 3.588 |  |
| model_call | small, running | new_session_range_0.3 | +1.4 [+0.6, +2.2] **harm** | +5.7 [+2.7, +10.3] **harm** | 0.828 | 0.428 | 3.588 |  |
| model_call | small, running | range_all_0.1 | +0.5 [-0.2, +1.3] | +2.8 [+0.7, +5.7] **harm** | 0.855 | 0.428 | 3.588 |  |
| model_call | small, running | ref_all | +2.2 [+0.6, +3.7] **harm** | -1.6 [-5.6, +1.5] | 0.686 | 0.220 | 3.778 |  |
| model_call | small, running | ref_key | +2.2 [+0.6, +3.8] **harm** | -1.7 [-5.6, +1.5] | 0.684 | 0.220 | 3.731 |  |
| model_call | small, start | base | 0.252 (value) | 4.463 s (value) | 0.754 | 0.215 | 2.641 | |
| model_call | small, start | nearest_counts_models | -0.2 [-0.4, -0.1] | +0.0 [-0.1, +0.2] | 0.756 | 0.220 | 2.636 |  |
| model_call | small, start | nearest_half | -0.1 [-0.1, -0.0] | -0.1 [-0.2, -0.0] | 0.755 | 0.215 | 2.636 |  |
| model_call | small, start | session_rows_100 | +0.0 [+0.0, +0.0] | +0.0 [+0.0, +0.0] | 0.754 | 0.215 | 2.641 |  |
| model_call | small, start | session_rows_200 | +0.0 [+0.0, +0.0] | +0.0 [+0.0, +0.0] | 0.754 | 0.215 | 2.641 |  |
| model_call | small, start | same_session | -0.2 [-0.6, +0.2] | +0.8 [-0.1, +1.7] | 0.755 | 0.216 | 2.645 |  |
| model_call | small, start | new_session_range_0.1 | +0.2 [+0.0, +0.5] | +2.6 [+1.7, +3.9] **harm** | 0.779 | 0.215 | 2.641 |  |
| model_call | small, start | new_session_range_0.3 | +1.4 [+0.9, +2.0] **harm** | +20.4 [+6.8, +48.6] **harm** | 0.806 | 0.215 | 2.641 |  |
| model_call | small, start | range_all_0.1 | +0.6 [+0.2, +1.0] | +4.4 [+2.8, +6.3] **harm** | 0.799 | 0.215 | 2.641 |  |
| model_call | small, start | ref_all | +4.5 [+3.0, +6.1] **harm** | -8.9 [-19.1, -0.7] | 0.647 | 0.000 | 3.027 |  |
| model_call | small, start | ref_key | +4.3 [+3.0, +5.6] **harm** | -8.7 [-19.0, -0.6] | 0.640 | 0.000 | 3.040 |  |
| model_call | synthetic, running | base | 0.176 (value) | 49.207 s (value) | 0.787 | 0.349 | 46.109 | |
| model_call | synthetic, running | same_session | +0.0 [+0.0, +0.0] | +0.0 [+0.0, +0.0] | 0.787 | 0.349 | 46.109 |  |
| model_call | synthetic, running | new_session_range_0.1 | -0.2 [-0.4, -0.0] | +0.1 [-0.2, +0.4] | 0.795 | 0.349 | 46.109 |  |
| model_call | synthetic, running | new_session_range_0.3 | -0.2 [-0.6, +0.3] | +0.9 [+0.1, +1.9] | 0.817 | 0.349 | 46.109 |  |
| model_call | synthetic, running | range_all_0.1 | -0.2 [-0.4, -0.0] | +0.1 [-0.2, +0.4] | 0.795 | 0.349 | 46.109 |  |
| model_call | synthetic, running | ref_all | +1.2 [+0.6, +1.7] **harm** | -1.1 [-2.3, -0.0] | 0.685 | 0.277 | 46.068 |  |
| model_call | synthetic, running | ref_key | +1.2 [+0.6, +1.7] **harm** | -1.1 [-2.3, -0.0] | 0.685 | 0.277 | 46.068 |  |
| model_call | synthetic, start | base | 0.286 (value) | 37.482 s (value) | 0.762 | 0.200 | 38.507 | |
| model_call | synthetic, start | same_session | +0.0 [+0.0, +0.0] | +0.0 [+0.0, +0.0] | 0.762 | 0.200 | 38.507 |  |
| model_call | synthetic, start | new_session_range_0.1 | -0.1 [-0.2, -0.1] | +0.2 [-0.0, +0.4] | 0.778 | 0.200 | 38.507 |  |
| model_call | synthetic, start | new_session_range_0.3 | -0.2 [-0.5, -0.0] | +1.0 [+0.4, +1.7] **harm** | 0.794 | 0.200 | 38.507 |  |
| model_call | synthetic, start | range_all_0.1 | -0.1 [-0.2, -0.1] | +0.2 [-0.0, +0.4] | 0.778 | 0.200 | 38.507 |  |
| model_call | synthetic, start | ref_all | +0.7 [+0.4, +1.1] | -1.7 [-2.5, -1.0] | 0.666 | 0.000 | 39.339 |  |
| model_call | synthetic, start | ref_key | +0.7 [+0.4, +1.1] | -1.7 [-2.5, -1.0] | 0.666 | 0.000 | 39.339 |  |
| model_call | team, running | base | 0.139 (value) | 9.313 s (value) | 0.797 | 0.000 | 6.188 | |
| model_call | team, running | nearest_counts_models | +0.0 [+0.0, +0.0] | +0.0 [+0.0, +0.0] | 0.797 | 0.000 | 6.188 | +0.0 +0.0 +0.0 +0.0 |
| model_call | team, running | nearest_half | +0.0 [+0.0, +0.0] | +0.0 [+0.0, +0.0] | 0.797 | 0.000 | 6.188 | +0.0 +0.0 +0.0 +0.0 |
| model_call | team, running | session_rows_100 | +0.6 [-0.2, +1.4] | +1.0 [-0.3, +2.5] | 0.803 | 0.000 | 6.321 | +0.2 +0.2 +2.1 +0.1 |
| model_call | team, running | session_rows_200 | +0.3 [-0.4, +0.8] | +0.6 [-0.3, +1.5] | 0.799 | 0.000 | 6.324 | +0.6 -0.2 +0.6 +0.2 |
| model_call | team, running | same_session | +0.6 [-0.7, +2.1] | +15.8 [+1.9, +48.9] **harm** | 0.806 | 0.073 | 6.091 | +0.5 +0.3 +0.0 +1.4 |
| model_call | team, running | new_session_range_0.1 | -0.0 [-0.0, +0.0] | -0.0 [-0.0, +0.0] | 0.797 | 0.000 | 6.188 | -0.0 +0.0 -0.0 -0.0 |
| model_call | team, running | new_session_range_0.3 | -0.0 [-0.0, +0.0] | -0.0 [-0.1, +0.0] | 0.798 | 0.000 | 6.188 | +0.0 -0.0 +0.0 -0.0 |
| model_call | team, running | range_all_0.1 | +0.0 [-0.1, +0.2] | +0.2 [-0.1, +0.4] | 0.814 | 0.000 | 6.188 | +0.0 -0.1 +0.0 +0.1 |
| model_call | team, running | ref_all | +2.3 [+0.9, +3.6] **harm** | +1.3 [-0.6, +3.2] | 0.803 | 0.000 | 6.630 | +2.4 +1.0 +5.1 +1.3 |
| model_call | team, running | ref_key | +1.5 [+0.4, +2.7] **harm** | +0.8 [-0.7, +2.3] | 0.801 | 0.000 | 6.692 | +3.0 +0.7 +1.1 +1.2 |
| model_call | team, start | base | 0.218 (value) | 3.555 s (value) | 0.789 | 0.000 | 2.454 | |
| model_call | team, start | nearest_counts_models | +0.0 [+0.0, +0.0] | +0.0 [+0.0, +0.0] | 0.789 | 0.000 | 2.454 | +0.0 +0.0 +0.0 +0.0 |
| model_call | team, start | nearest_half | +0.0 [+0.0, +0.0] | +0.0 [+0.0, +0.0] | 0.789 | 0.000 | 2.454 | +0.0 +0.0 +0.0 +0.0 |
| model_call | team, start | session_rows_100 | -1.1 [-3.0, +0.9] | -0.6 [-1.5, +0.3] | 0.804 | 0.000 | 2.512 | +0.0 -3.0 +0.3 -1.1 |
| model_call | team, start | session_rows_200 | -1.5 [-2.9, -0.2] | -0.5 [-1.1, +0.0] | 0.804 | 0.000 | 2.490 | +0.0 -4.0 -0.2 -1.0 |
| model_call | team, start | same_session | -8.3 [-15.3, -3.9] | -2.5 [-4.9, -0.2] | 0.816 | 0.000 | 2.237 | -5.2 -16.3 -5.8 -3.6 |
| model_call | team, start | new_session_range_0.1 | -0.0 [-0.0, +0.0] | +0.0 [-0.0, +0.0] | 0.789 | 0.000 | 2.454 | +0.0 +0.0 -0.0 +0.0 |
| model_call | team, start | new_session_range_0.3 | -0.0 [-0.0, +0.0] | +0.0 [-0.0, +0.0] | 0.789 | 0.000 | 2.454 | +0.0 -0.0 -0.0 +0.0 |
| model_call | team, start | range_all_0.1 | -0.2 [-1.2, +0.4] | +0.0 [-0.2, +0.2] | 0.812 | 0.000 | 2.454 | -0.0 -0.8 +0.1 +0.1 |
| model_call | team, start | ref_all | +11.9 [+8.1, +17.2] **harm** | +6.8 [+4.9, +8.9] **harm** | 0.809 | 0.000 | 2.760 | +26.4 +3.1 +4.7 +14.5 |
| model_call | team, start | ref_key | +3.8 [+1.7, +5.8] **harm** | +4.1 [+2.8, +5.5] **harm** | 0.787 | 0.000 | 2.755 | +5.2 +1.0 +4.0 +5.6 |
| model_call | unseen, start | base | 0.256 (value) | 21.747 s (value) | 0.711 | 0.000 | 2.835 | |
| model_call | unseen, start | nearest_counts_models | -2.3 [-3.2, -1.5] | -0.2 [-0.6, -0.1] | 0.731 | 0.000 | 3.040 |  |
| model_call | unseen, start | nearest_half | -2.5 [-3.2, -1.9] | -0.2 [-0.7, -0.1] | 0.733 | 0.000 | 2.914 |  |
| model_call | unseen, start | ref_all | +1.2 [-1.3, +4.0] | -80.0 [-89.4, -42.4] | 0.749 | 0.000 | 2.950 |  |
| model_call | unseen, start | ref_key | +1.2 [-1.3, +4.0] | -80.0 [-89.4, -42.4] | 0.749 | 0.000 | 2.950 |  |
| model_call | workspace, running | base | 0.139 (value) | 10.317 s (value) | 0.803 | 0.014 | 6.406 | |
| model_call | workspace, running | nearest_counts_models | +0.0 [+0.0, +0.0] | +0.0 [+0.0, +0.0] | 0.803 | 0.014 | 6.406 | +0.0 +0.0 +0.0 +0.0 |
| model_call | workspace, running | nearest_half | +0.0 [+0.0, +0.0] | +0.0 [+0.0, +0.0] | 0.803 | 0.014 | 6.406 | +0.0 +0.0 +0.0 +0.0 |
| model_call | workspace, running | cap20k_half_life_7 | -0.1 [-0.3, +0.1] | -4.3 [-13.4, +0.6] | 0.804 | 0.015 | 6.313 | -0.2 -0.2 -0.0 -0.1 |
| model_call | workspace, running | cap20k_half_life_14 | -0.1 [-0.4, +0.3] | -2.2 [-6.4, +0.2] | 0.804 | 0.012 | 6.466 | +0.0 -0.4 +0.0 -0.1 |
| model_call | workspace, running | session_rows_100 | +0.4 [-0.7, +1.2] | +12.4 [-0.2, +37.0] | 0.798 | 0.017 | 6.426 | +0.0 +1.0 +2.1 -1.0 |
| model_call | workspace, running | session_rows_200 | -0.0 [-0.7, +0.4] | +9.6 [-0.4, +29.1] | 0.804 | 0.012 | 6.440 | +0.2 +0.1 +1.1 -1.3 |
| model_call | workspace, running | same_session | +0.7 [-0.7, +2.0] | +11.2 [+3.4, +21.1] **harm** | 0.805 | 0.084 | 6.106 | -0.3 +0.8 +0.6 +1.5 |
| model_call | workspace, running | new_session_range_0.1 | +0.0 [-0.0, +0.1] | +3.7 [-0.0, +11.5] | 0.803 | 0.014 | 6.406 | +0.0 +0.1 -0.0 -0.0 |
| model_call | workspace, running | new_session_range_0.3 | +0.1 [-0.1, +0.3] | +10.6 [-0.1, +33.3] | 0.803 | 0.014 | 6.406 | -0.0 +0.3 -0.0 -0.0 |
| model_call | workspace, running | range_all_0.1 | +0.2 [-0.0, +0.6] | +6.8 [+0.2, +20.4] **harm** | 0.827 | 0.014 | 6.406 | +0.2 +0.1 +0.3 +0.2 |
| model_call | workspace, running | ref_all | +2.4 [+1.3, +3.3] **harm** | +1.4 [-0.8, +2.9] | 0.797 | 0.004 | 6.654 | +1.7 +3.1 +2.9 +2.0 |
| model_call | workspace, running | ref_key | +2.1 [+1.3, +2.7] **harm** | +1.6 [-0.4, +3.2] | 0.790 | 0.004 | 6.620 | +2.5 +1.8 +2.5 +1.5 |
| model_call | workspace, start | base | 0.213 (value) | 3.551 s (value) | 0.792 | 0.001 | 2.449 | |
| model_call | workspace, start | nearest_counts_models | +0.0 [+0.0, +0.0] | +0.0 [+0.0, +0.0] | 0.792 | 0.001 | 2.449 | +0.0 +0.0 +0.0 +0.0 |
| model_call | workspace, start | nearest_half | +0.0 [+0.0, +0.0] | +0.0 [+0.0, +0.0] | 0.792 | 0.001 | 2.449 | +0.0 +0.0 +0.0 +0.0 |
| model_call | workspace, start | cap20k_half_life_7 | -0.4 [-1.3, +0.1] | -0.3 [-0.5, +0.1] | 0.794 | 0.001 | 2.425 | +0.1 -0.9 -0.2 -0.4 |
| model_call | workspace, start | cap20k_half_life_14 | +0.2 [-0.1, +0.7] | -0.0 [-0.4, +0.5] | 0.790 | 0.001 | 2.432 | +0.5 +0.3 -0.1 +0.1 |
| model_call | workspace, start | session_rows_100 | -2.1 [-7.0, +0.3] | -0.7 [-1.6, +0.3] | 0.805 | 0.001 | 2.505 | -0.5 -6.0 -0.1 -0.8 |
| model_call | workspace, start | session_rows_200 | -1.1 [-4.0, +0.2] | -0.5 [-1.1, -0.0] | 0.801 | 0.001 | 2.490 | -0.3 -3.5 -0.4 +0.3 |
| model_call | workspace, start | same_session | -7.0 [-14.6, -2.7] | -2.4 [-4.5, +0.9] | 0.819 | 0.001 | 2.251 | -4.9 -13.4 -3.9 -3.9 |
| model_call | workspace, start | new_session_range_0.1 | -0.0 [-0.1, +0.0] | -0.0 [-0.1, +0.0] | 0.792 | 0.001 | 2.449 | -0.0 -0.0 +0.0 +0.0 |
| model_call | workspace, start | new_session_range_0.3 | -0.1 [-0.2, +0.0] | -0.1 [-0.7, +0.0] | 0.793 | 0.001 | 2.449 | -0.1 -0.2 +0.0 +0.0 |
| model_call | workspace, start | range_all_0.1 | -0.3 [-1.4, +0.4] | +0.3 [-0.3, +1.1] | 0.825 | 0.001 | 2.449 | +0.0 -1.4 +0.3 +0.3 |
| model_call | workspace, start | ref_all | +14.0 [+10.2, +18.5] **harm** | +7.1 [+5.1, +11.0] **harm** | 0.806 | 0.000 | 2.637 | +22.4 +11.1 +9.2 +12.7 |
| model_call | workspace, start | ref_key | +4.5 [+3.6, +6.2] **harm** | +4.1 [+3.2, +5.8] **harm** | 0.776 | 0.000 | 2.788 | +4.4 +3.1 +4.0 +6.9 |

## round2: `tool_call` (up to 400 rows per block)

| target | scenario | variant | log loss, % | seconds loss, % | in P10-P90 | abstained | median abs. error, s | log loss by origin, % |
|---|---|---|---|---|---|---|---|---|
| tool_call | corpus, running | base | 0.322 (value) | 31.049 s (value) | 0.755 | 0.001 | 3.839 | |
| tool_call | corpus, running | cap20k_half_life_7 | -2.2 [-3.9, -0.3] | +39.3 [+15.6, +79.1] **harm** | 0.789 | 0.000 | 4.106 | +2.6 -4.8 -6.1 -1.7 |
| tool_call | corpus, running | cap20k_half_life_14 | -2.8 [-4.5, -1.0] | +15.5 [+4.7, +32.9] **harm** | 0.784 | 0.000 | 4.128 | +1.4 -5.1 -6.7 -1.8 |
| tool_call | corpus, running | session_rows_100 | -2.3 [-4.1, -0.7] | -3.8 [-7.7, +0.1] | 0.790 | 0.000 | 4.771 | -1.7 -1.7 -3.9 -2.0 |
| tool_call | corpus, running | session_rows_200 | -0.6 [-1.9, +0.4] | -0.7 [-3.1, +1.0] | 0.770 | 0.001 | 3.747 | +1.1 -0.1 -3.7 +0.1 |
| tool_call | corpus, running | same_session | +0.0 [+0.0, +0.0] | +0.0 [+0.0, +0.0] | 0.755 | 0.001 | 3.839 | +0.0 +0.0 +0.0 +0.0 |
| tool_call | corpus, running | new_session_range_0.1 | +0.1 [-0.1, +0.2] | +1.1 [+0.3, +2.2] **harm** | 0.761 | 0.001 | 3.839 | +0.0 -0.2 -0.1 +0.4 |
| tool_call | corpus, running | new_session_range_0.3 | +0.3 [-0.0, +0.7] | +4.0 [+1.4, +8.2] **harm** | 0.776 | 0.001 | 3.839 | +0.2 -0.0 -0.6 +1.6 |
| tool_call | corpus, running | range_all_0.1 | +0.1 [-0.1, +0.2] | +1.1 [+0.3, +2.2] **harm** | 0.761 | 0.001 | 3.839 | +0.0 -0.2 -0.1 +0.4 |
| tool_call | corpus, running | ref_all | +12.8 [+9.3, +17.1] **harm** | -4.8 [-11.1, +0.9] | 0.791 | 0.000 | 4.261 | +17.6 +14.6 +8.5 +9.7 |
| tool_call | corpus, running | ref_key | -2.2 [-4.3, -0.2] | -5.5 [-10.9, -1.7] | 0.771 | 0.000 | 4.052 | +2.9 -4.1 -7.2 -2.0 |
| tool_call | corpus, start | base | 0.466 (value) | 5.843 s (value) | 0.739 | 0.000 | 0.174 | |
| tool_call | corpus, start | cap20k_half_life_7 | -1.4 [-2.7, -0.4] | +55.7 [+15.6, +122.3] **harm** | 0.792 | 0.000 | 0.154 | -0.6 -0.8 -3.1 -1.0 |
| tool_call | corpus, start | cap20k_half_life_14 | -1.7 [-3.1, -0.6] | -0.8 [-2.7, +0.8] | 0.793 | 0.000 | 0.158 | -1.2 -1.1 -3.4 -1.0 |
| tool_call | corpus, start | session_rows_100 | -0.4 [-1.4, +0.5] | -0.7 [-2.6, +0.7] | 0.759 | 0.000 | 0.161 | -0.0 -1.1 -2.0 +1.6 |
| tool_call | corpus, start | session_rows_200 | -1.2 [-2.1, -0.3] | -0.2 [-1.0, +0.3] | 0.755 | 0.000 | 0.183 | -0.1 -5.2 -0.6 +1.5 |
| tool_call | corpus, start | same_session | +0.0 [+0.0, +0.0] | +0.0 [+0.0, +0.0] | 0.739 | 0.000 | 0.174 | +0.0 +0.0 +0.0 +0.0 |
| tool_call | corpus, start | new_session_range_0.1 | -0.0 [-0.1, +0.1] | +0.1 [-0.1, +0.3] | 0.748 | 0.000 | 0.174 | +0.0 -0.1 -0.1 +0.1 |
| tool_call | corpus, start | new_session_range_0.3 | +0.2 [-0.1, +0.5] | +0.3 [-0.2, +1.1] | 0.762 | 0.000 | 0.174 | +0.4 -0.2 -0.3 +1.1 |
| tool_call | corpus, start | range_all_0.1 | -0.0 [-0.1, +0.1] | +0.1 [-0.1, +0.3] | 0.748 | 0.000 | 0.174 | +0.0 -0.1 -0.1 +0.1 |
| tool_call | corpus, start | ref_all | +23.6 [+17.6, +29.5] **harm** | +6.4 [+1.5, +13.0] **harm** | 0.820 | 0.000 | 0.157 | +35.7 +18.7 +20.9 +20.2 |
| tool_call | corpus, start | ref_key | +1.9 [-0.2, +4.0] | -0.7 [-3.5, +1.8] | 0.796 | 0.000 | 0.190 | +1.1 -0.1 +2.9 +3.9 |
| tool_call | small, running | base | 0.412 (value) | 14.381 s (value) | 0.759 | 0.532 | 0.284 | |
| tool_call | small, running | session_rows_100 | +0.0 [+0.0, +0.0] | +0.0 [+0.0, +0.0] | 0.759 | 0.532 | 0.284 |  |
| tool_call | small, running | session_rows_200 | +0.0 [+0.0, +0.0] | +0.0 [+0.0, +0.0] | 0.759 | 0.532 | 0.284 |  |
| tool_call | small, running | same_session | -1.2 [-2.2, -0.4] | -0.0 [-1.5, +2.7] | 0.765 | 0.542 | 0.277 |  |
| tool_call | small, running | new_session_range_0.1 | -0.1 [-0.5, +0.4] | +2.3 [+0.4, +5.9] **harm** | 0.797 | 0.532 | 0.284 |  |
| tool_call | small, running | new_session_range_0.3 | +0.2 [-1.1, +1.7] | +5.8 [-0.2, +18.2] | 0.794 | 0.532 | 0.284 |  |
| tool_call | small, running | range_all_0.1 | -0.1 [-0.8, +0.7] | +5.8 [+1.1, +16.7] **harm** | 0.828 | 0.532 | 0.284 |  |
| tool_call | small, running | ref_all | +12.4 [+7.1, +18.8] **harm** | +3.4 [-9.5, +12.0] | 0.657 | 0.319 | 0.609 |  |
| tool_call | small, running | ref_key | +12.1 [+7.0, +18.6] **harm** | +2.9 [-10.5, +11.9] | 0.653 | 0.319 | 0.608 |  |
| tool_call | small, start | base | 0.483 (value) | 8.502 s (value) | 0.736 | 0.341 | 0.095 | |
| tool_call | small, start | session_rows_100 | +0.0 [+0.0, +0.0] | +0.0 [+0.0, +0.0] | 0.736 | 0.341 | 0.095 |  |
| tool_call | small, start | session_rows_200 | +0.0 [+0.0, +0.0] | +0.0 [+0.0, +0.0] | 0.736 | 0.341 | 0.095 |  |
| tool_call | small, start | same_session | -1.1 [-1.5, -0.6] | -0.8 [-2.5, +1.8] | 0.736 | 0.349 | 0.091 |  |
| tool_call | small, start | new_session_range_0.1 | -0.4 [-0.9, +0.0] | +4.5 [-0.0, +13.2] | 0.767 | 0.341 | 0.095 |  |
| tool_call | small, start | new_session_range_0.3 | +0.0 [-0.7, +0.8] | +9.3 [+2.4, +21.6] **harm** | 0.797 | 0.341 | 0.095 |  |
| tool_call | small, start | range_all_0.1 | +0.2 [-0.4, +0.7] | +7.2 [-0.3, +21.2] | 0.788 | 0.341 | 0.095 |  |
| tool_call | small, start | ref_all | +16.8 [+12.8, +21.4] **harm** | -1.4 [-16.5, +8.8] | 0.665 | 0.058 | 0.161 |  |
| tool_call | small, start | ref_key | +14.7 [+11.4, +18.8] **harm** | -1.8 [-16.8, +7.9] | 0.648 | 0.058 | 0.159 |  |
| tool_call | team, running | base | 0.291 (value) | 27.629 s (value) | 0.814 | 0.000 | 4.071 | |
| tool_call | team, running | cap10k | +2.5 [+0.9, +4.5] **harm** | +1.7 [-0.8, +4.6] | 0.799 | 0.000 | 3.935 | +0.8 -0.3 +6.1 +3.9 |
| tool_call | team, running | cap20k_half_life_7 | +2.3 [+0.7, +4.1] **harm** | +2.1 [-0.8, +5.5] | 0.811 | 0.000 | 3.599 | -0.1 -1.3 +6.8 +4.2 |
| tool_call | team, running | cap20k_half_life_14 | +2.7 [+0.9, +4.7] **harm** | +2.6 [-0.2, +6.3] | 0.805 | 0.000 | 3.478 | +0.1 -1.2 +7.3 +4.9 |
| tool_call | team, running | session_rows_100 | -0.0 [-1.0, +1.0] | +0.2 [-1.5, +2.1] | 0.804 | 0.000 | 3.900 | -1.1 -0.2 +0.7 +0.7 |
| tool_call | team, running | session_rows_200 | -0.3 [-1.0, +0.4] | -0.3 [-1.7, +1.2] | 0.814 | 0.001 | 4.041 | -1.2 +1.1 -0.2 -0.5 |
| tool_call | team, running | same_session | -15.2 [-18.1, -12.3] | -7.0 [-14.9, +0.7] | 0.815 | 0.035 | 2.188 | -14.1 -18.8 -16.5 -11.9 |
| tool_call | team, running | new_session_range_0.1 | +0.0 [-0.0, +0.0] | +0.0 [+0.0, +0.0] | 0.814 | 0.000 | 4.071 | +0.0 -0.0 -0.0 +0.0 |
| tool_call | team, running | new_session_range_0.3 | +0.0 [-0.0, +0.0] | +0.0 [+0.0, +0.0] | 0.815 | 0.000 | 4.071 | +0.0 +0.0 -0.0 +0.0 |
| tool_call | team, running | range_all_0.1 | -0.0 [-0.2, +0.2] | +0.3 [-0.1, +0.9] | 0.824 | 0.000 | 4.071 | -0.1 +0.1 -0.1 +0.2 |
| tool_call | team, running | ref_all | +23.8 [+19.8, +28.2] **harm** | +6.0 [+1.1, +12.4] **harm** | 0.805 | 0.000 | 4.250 | +26.2 +21.9 +26.3 +20.3 |
| tool_call | team, running | ref_key | +4.9 [+2.7, +7.0] **harm** | +3.3 [-0.5, +7.9] | 0.787 | 0.000 | 3.256 | +3.5 +0.9 +8.3 +6.8 |
| tool_call | team, start | base | 0.430 (value) | 5.622 s (value) | 0.791 | 0.000 | 0.150 | |
| tool_call | team, start | cap10k | +2.6 [+1.2, +4.2] **harm** | +0.7 [-0.9, +2.8] | 0.792 | 0.000 | 0.159 | -1.0 +1.1 +3.7 +6.8 |
| tool_call | team, start | cap20k_half_life_7 | +2.1 [+0.8, +3.7] **harm** | +0.3 [-1.4, +2.1] | 0.796 | 0.000 | 0.144 | -2.1 +0.7 +3.6 +6.4 |
| tool_call | team, start | cap20k_half_life_14 | +2.3 [+1.0, +4.0] **harm** | +0.4 [-1.2, +2.3] | 0.794 | 0.000 | 0.150 | -1.9 +1.0 +3.6 +6.8 |
| tool_call | team, start | session_rows_100 | +0.8 [-0.2, +1.9] | -0.1 [-1.4, +1.2] | 0.782 | 0.000 | 0.158 | -0.9 +0.5 +1.6 +2.0 |
| tool_call | team, start | session_rows_200 | -0.1 [-0.8, +0.7] | -0.2 [-1.2, +0.8] | 0.788 | 0.000 | 0.159 | -0.7 -0.4 +0.6 +0.2 |
| tool_call | team, start | same_session | -19.2 [-22.0, -16.4] | -10.4 [-20.7, -3.0] | 0.813 | 0.000 | 0.079 | -15.7 -24.4 -16.2 -20.5 |
| tool_call | team, start | new_session_range_0.1 | +0.0 [-0.0, +0.0] | +0.0 [+0.0, +0.0] | 0.791 | 0.000 | 0.150 | +0.0 +0.0 +0.0 +0.0 |
| tool_call | team, start | new_session_range_0.3 | +0.0 [-0.0, +0.0] | +0.0 [+0.0, +0.0] | 0.791 | 0.000 | 0.150 | +0.0 -0.0 +0.0 +0.0 |
| tool_call | team, start | range_all_0.1 | -0.1 [-0.2, +0.1] | -0.5 [-1.3, +0.4] | 0.801 | 0.000 | 0.150 | -0.2 -0.1 -0.1 +0.2 |
| tool_call | team, start | ref_all | +32.4 [+25.7, +39.1] **harm** | +10.4 [+4.5, +20.0] **harm** | 0.819 | 0.000 | 0.160 | +37.1 +28.2 +30.6 +34.0 |
| tool_call | team, start | ref_key | +7.2 [+5.1, +9.3] **harm** | +1.9 [-0.1, +4.4] | 0.808 | 0.000 | 0.168 | +0.1 +6.1 +9.1 +13.8 |
| tool_call | workspace, running | base | 0.270 (value) | 26.765 s (value) | 0.806 | 0.013 | 3.278 | |
| tool_call | workspace, running | cap20k_half_life_7 | -0.5 [-2.9, +0.7] | -1.2 [-4.3, +0.9] | 0.812 | 0.015 | 2.836 | -1.5 +0.6 +0.2 -0.8 |
| tool_call | workspace, running | cap20k_half_life_14 | +0.7 [-0.5, +1.4] | +1.0 [-1.4, +3.7] | 0.813 | 0.013 | 3.128 | +0.2 +0.4 +2.2 +0.4 |
| tool_call | workspace, running | session_rows_100 | -1.0 [-2.5, -0.1] | +0.1 [-1.7, +1.4] | 0.812 | 0.015 | 3.310 | -1.3 +0.1 -0.6 -2.0 |
| tool_call | workspace, running | session_rows_200 | -0.4 [-1.5, +0.7] | +0.8 [-0.6, +2.8] | 0.806 | 0.013 | 3.234 | +0.4 +0.2 -0.8 -1.6 |
| tool_call | workspace, running | same_session | -9.0 [-11.2, -5.6] | -2.7 [-9.5, +1.7] | 0.808 | 0.047 | 1.990 | -7.0 -11.4 -9.4 -8.9 |
| tool_call | workspace, running | new_session_range_0.1 | +0.0 [-0.0, +0.0] | +0.6 [+0.0, +1.9] | 0.806 | 0.013 | 3.278 | +0.0 -0.0 +0.0 +0.0 |
| tool_call | workspace, running | new_session_range_0.3 | +0.0 [+0.0, +0.1] | +0.8 [+0.0, +3.2] | 0.807 | 0.013 | 3.278 | +0.0 -0.0 +0.0 +0.1 |
| tool_call | workspace, running | range_all_0.1 | +0.3 [+0.0, +0.9] | +1.6 [+0.5, +3.9] **harm** | 0.826 | 0.013 | 3.278 | +0.3 +0.3 +0.4 +0.3 |
| tool_call | workspace, running | ref_all | +26.1 [+18.7, +32.6] **harm** | +5.0 [-3.5, +13.7] | 0.802 | 0.004 | 4.118 | +31.2 +23.3 +30.0 +19.2 |
| tool_call | workspace, running | ref_key | +7.2 [+5.3, +10.1] **harm** | +3.6 [-6.4, +9.8] | 0.793 | 0.004 | 3.388 | +8.9 +3.1 +9.4 +6.9 |
| tool_call | workspace, start | base | 0.379 (value) | 5.270 s (value) | 0.804 | 0.001 | 0.104 | |
| tool_call | workspace, start | cap20k_half_life_7 | -0.9 [-2.8, +0.4] | -2.8 [-11.5, +0.7] | 0.813 | 0.002 | 0.090 | -2.2 +1.1 +0.4 -3.1 |
| tool_call | workspace, start | cap20k_half_life_14 | +0.7 [-1.3, +2.0] | -1.3 [-6.5, +0.6] | 0.813 | 0.001 | 0.097 | -0.7 +3.0 +1.3 -0.7 |
| tool_call | workspace, start | session_rows_100 | -1.0 [-4.2, +1.5] | -1.5 [-6.9, +0.7] | 0.808 | 0.001 | 0.102 | -2.0 -0.6 +1.4 -3.0 |
| tool_call | workspace, start | session_rows_200 | -1.1 [-2.9, +0.7] | -1.6 [-6.6, +1.6] | 0.811 | 0.001 | 0.106 | -1.5 -1.0 +0.0 -2.1 |
| tool_call | workspace, start | same_session | -10.4 [-14.0, -8.1] | -4.8 [-13.5, -1.5] | 0.807 | 0.001 | 0.077 | -8.3 -15.6 -8.4 -9.3 |
| tool_call | workspace, start | new_session_range_0.1 | +0.0 [+0.0, +0.0] | +0.0 [+0.0, +0.0] | 0.804 | 0.001 | 0.104 | -0.0 +0.0 +0.0 +0.0 |
| tool_call | workspace, start | new_session_range_0.3 | +0.0 [+0.0, +0.1] | +0.0 [+0.0, +0.1] | 0.804 | 0.001 | 0.104 | -0.0 +0.0 +0.0 +0.1 |
| tool_call | workspace, start | range_all_0.1 | +0.2 [-0.1, +0.6] | -0.1 [-3.6, +4.9] | 0.826 | 0.001 | 0.104 | +0.9 -0.5 -0.1 +0.2 |
| tool_call | workspace, start | ref_all | +43.9 [+35.6, +49.9] **harm** | +16.8 [+6.1, +35.5] **harm** | 0.812 | 0.001 | 0.177 | +50.0 +35.2 +43.6 +46.9 |
| tool_call | workspace, start | ref_key | +11.6 [+8.3, +14.3] **harm** | +5.3 [+0.6, +13.2] **harm** | 0.795 | 0.001 | 0.102 | +6.5 +10.3 +13.2 +16.8 |

## round3: `model_call` (up to 400 rows per block)

| target | scenario | variant | log loss, % | seconds loss, % | in P10-P90 | abstained | median abs. error, s | log loss by origin, % |
|---|---|---|---|---|---|---|---|---|
| model_call | corpus, running | base | 0.145 (value) | 9.574 s (value) | 0.784 | 0.000 | 6.780 | |
| model_call | corpus, running | condition_first | -1.9 [-2.9, -1.0] | -1.7 [-2.7, -0.8] | 0.789 | 0.000 | 6.709 | -6.3 -0.2 -0.3 -0.0 |
| model_call | corpus, running | own | -1.9 [-2.9, -1.0] | -1.7 [-2.7, -0.8] | 0.789 | 0.000 | 6.709 | -6.3 -0.2 -0.3 -0.0 |
| model_call | corpus, running | own_session_rows_100 | +0.3 [-1.1, +1.5] | +1.9 [-0.1, +4.0] | 0.785 | 0.000 | 6.764 | +1.4 -0.1 -1.0 +0.4 |
| model_call | corpus, running | own_session_rows_200 | -0.4 [-1.7, +0.8] | +1.1 [-0.9, +2.8] | 0.792 | 0.000 | 6.805 | +0.0 -0.6 -0.7 -0.4 |
| model_call | corpus, running | own_cap10k | -1.3 [-2.4, -0.2] | -0.5 [-2.1, +1.2] | 0.797 | 0.000 | 6.766 | -3.5 -0.5 -0.6 -0.2 |
| model_call | corpus, running | own_cap20k | -1.4 [-2.5, -0.3] | -0.5 [-2.1, +1.1] | 0.801 | 0.000 | 6.742 | -3.4 -0.7 -0.8 -0.3 |
| model_call | corpus, running | ref_all | -2.0 [-4.0, -0.1] | -1.1 [-3.7, +1.3] | 0.806 | 0.000 | 6.626 | -5.9 -1.2 -1.4 +1.0 |
| model_call | corpus, running | ref_key | -0.2 [-2.0, +1.5] | +0.4 [-1.9, +2.3] | 0.798 | 0.000 | 6.904 | -1.8 -1.1 +1.6 +0.9 |
| model_call | corpus, start | base | 0.245 (value) | 3.797 s (value) | 0.746 | 0.000 | 3.329 | |
| model_call | corpus, start | condition_first | +0.0 [+0.0, +0.0] | +0.0 [+0.0, +0.0] | 0.746 | 0.000 | 3.329 | +0.0 +0.0 +0.0 +0.0 |
| model_call | corpus, start | own | +0.0 [+0.0, +0.0] | +0.0 [+0.0, +0.0] | 0.746 | 0.000 | 3.329 | +0.0 +0.0 +0.0 +0.0 |
| model_call | corpus, start | own_session_rows_100 | -2.0 [-3.2, -0.8] | -0.4 [-2.1, +1.1] | 0.791 | 0.000 | 2.978 | +0.3 +0.3 -8.8 +0.7 |
| model_call | corpus, start | own_session_rows_200 | -1.3 [-2.2, -0.4] | -0.4 [-1.8, +0.9] | 0.759 | 0.000 | 3.113 | -0.0 -0.2 -4.7 -0.1 |
| model_call | corpus, start | own_cap10k | -0.1 [-0.9, +0.9] | +0.2 [-1.0, +1.4] | 0.756 | 0.000 | 3.232 | +1.3 -1.4 -1.1 +1.0 |
| model_call | corpus, start | own_cap20k | -0.2 [-1.1, +0.7] | +0.0 [-1.1, +1.1] | 0.759 | 0.000 | 3.185 | +1.1 -1.2 -1.4 +0.9 |
| model_call | corpus, start | ref_all | +0.2 [-2.8, +3.3] | +0.2 [-2.4, +2.5] | 0.812 | 0.000 | 2.752 | +6.3 +3.0 -19.8 +14.3 |
| model_call | corpus, start | ref_key | +5.4 [+3.9, +7.2] **harm** | +5.8 [+4.2, +7.6] **harm** | 0.749 | 0.000 | 3.575 | +6.8 +2.1 +6.9 +5.7 |
| model_call | small, running | base | 0.190 (value) | 5.628 s (value) | 0.801 | 0.428 | 3.588 | |
| model_call | small, running | condition_first | +0.1 [-0.2, +0.4] | -0.0 [-0.3, +0.2] | 0.804 | 0.428 | 3.565 |  |
| model_call | small, running | own | +0.3 [-0.2, +0.7] | +0.5 [-0.6, +1.7] | 0.801 | 0.430 | 3.579 |  |
| model_call | small, running | own_session_rows_100 | +0.3 [-0.2, +0.7] | +0.5 [-0.6, +1.7] | 0.801 | 0.430 | 3.579 |  |
| model_call | small, running | own_session_rows_200 | +0.3 [-0.2, +0.7] | +0.5 [-0.6, +1.7] | 0.801 | 0.430 | 3.579 |  |
| model_call | small, running | own_cap10k | +0.3 [-0.2, +0.7] | +0.5 [-0.6, +1.7] | 0.801 | 0.430 | 3.579 |  |
| model_call | small, running | own_cap20k | +0.3 [-0.2, +0.7] | +0.5 [-0.6, +1.7] | 0.801 | 0.430 | 3.579 |  |
| model_call | small, running | ref_all | +2.2 [+0.6, +3.7] **harm** | -1.6 [-5.6, +1.5] | 0.686 | 0.220 | 3.778 |  |
| model_call | small, running | ref_key | +2.2 [+0.6, +3.8] **harm** | -1.7 [-5.6, +1.5] | 0.684 | 0.220 | 3.731 |  |
| model_call | small, start | base | 0.252 (value) | 4.463 s (value) | 0.754 | 0.215 | 2.641 | |
| model_call | small, start | condition_first | +0.0 [+0.0, +0.0] | +0.0 [+0.0, +0.0] | 0.754 | 0.215 | 2.641 |  |
| model_call | small, start | own | -0.2 [-0.6, +0.2] | +0.8 [-0.1, +1.7] | 0.755 | 0.216 | 2.645 |  |
| model_call | small, start | own_session_rows_100 | -0.2 [-0.6, +0.2] | +0.8 [-0.1, +1.7] | 0.755 | 0.216 | 2.645 |  |
| model_call | small, start | own_session_rows_200 | -0.2 [-0.6, +0.2] | +0.8 [-0.1, +1.7] | 0.755 | 0.216 | 2.645 |  |
| model_call | small, start | own_cap10k | -0.2 [-0.6, +0.2] | +0.8 [-0.1, +1.7] | 0.755 | 0.216 | 2.645 |  |
| model_call | small, start | own_cap20k | -0.2 [-0.6, +0.2] | +0.8 [-0.1, +1.7] | 0.755 | 0.216 | 2.645 |  |
| model_call | small, start | ref_all | +4.5 [+3.0, +6.1] **harm** | -8.9 [-19.1, -0.7] | 0.647 | 0.000 | 3.027 |  |
| model_call | small, start | ref_key | +4.3 [+3.0, +5.6] **harm** | -8.7 [-19.0, -0.6] | 0.640 | 0.000 | 3.040 |  |
| model_call | synthetic, running | base | 0.176 (value) | 49.207 s (value) | 0.787 | 0.349 | 46.109 | |
| model_call | synthetic, running | condition_first | +0.0 [-0.0, +0.0] | +0.0 [-0.0, +0.0] | 0.787 | 0.349 | 46.109 |  |
| model_call | synthetic, running | own | +0.0 [-0.0, +0.0] | +0.0 [-0.0, +0.0] | 0.787 | 0.349 | 46.109 |  |
| model_call | synthetic, running | ref_all | +1.2 [+0.6, +1.7] **harm** | -1.1 [-2.3, -0.0] | 0.685 | 0.277 | 46.068 |  |
| model_call | synthetic, running | ref_key | +1.2 [+0.6, +1.7] **harm** | -1.1 [-2.3, -0.0] | 0.685 | 0.277 | 46.068 |  |
| model_call | synthetic, start | base | 0.286 (value) | 37.482 s (value) | 0.762 | 0.200 | 38.507 | |
| model_call | synthetic, start | condition_first | +0.0 [+0.0, +0.0] | +0.0 [+0.0, +0.0] | 0.762 | 0.200 | 38.507 |  |
| model_call | synthetic, start | own | +0.0 [+0.0, +0.0] | +0.0 [+0.0, +0.0] | 0.762 | 0.200 | 38.507 |  |
| model_call | synthetic, start | ref_all | +0.7 [+0.4, +1.1] | -1.7 [-2.5, -1.0] | 0.666 | 0.000 | 39.339 |  |
| model_call | synthetic, start | ref_key | +0.7 [+0.4, +1.1] | -1.7 [-2.5, -1.0] | 0.666 | 0.000 | 39.339 |  |
| model_call | team, running | base | 0.139 (value) | 9.313 s (value) | 0.797 | 0.000 | 6.188 | |
| model_call | team, running | condition_first | -0.1 [-0.2, +0.1] | -0.3 [-0.9, +0.3] | 0.798 | 0.000 | 6.168 | +0.1 -0.3 +0.1 -0.1 |
| model_call | team, running | own | -1.0 [-2.0, -0.0] | +2.5 [-2.1, +9.1] | 0.805 | 0.000 | 6.263 | -0.8 -1.1 -1.5 -0.7 |
| model_call | team, running | own_session_rows_100 | -0.8 [-1.7, +0.3] | +0.1 [-1.9, +2.0] | 0.808 | 0.000 | 6.433 | -0.6 -1.0 -0.4 -1.0 |
| model_call | team, running | own_session_rows_200 | -0.9 [-2.0, +0.1] | -0.5 [-2.4, +1.4] | 0.804 | 0.000 | 6.394 | -0.7 -1.3 -1.0 -0.7 |
| model_call | team, running | own_cap10k | -1.1 [-2.1, +0.0] | -0.4 [-2.6, +1.6] | 0.808 | 0.000 | 6.317 | -0.3 -1.4 -1.3 -1.3 |
| model_call | team, running | own_cap20k | -1.1 [-2.2, -0.1] | -0.6 [-2.8, +1.5] | 0.808 | 0.000 | 6.346 | -0.1 -1.5 -1.7 -1.4 |
| model_call | team, running | ref_all | +2.3 [+0.9, +3.6] **harm** | +1.3 [-0.6, +3.2] | 0.803 | 0.000 | 6.630 | +2.4 +1.0 +5.1 +1.3 |
| model_call | team, running | ref_key | +1.5 [+0.4, +2.7] **harm** | +0.8 [-0.7, +2.3] | 0.801 | 0.000 | 6.692 | +3.0 +0.7 +1.1 +1.2 |
| model_call | team, start | base | 0.218 (value) | 3.555 s (value) | 0.789 | 0.000 | 2.454 | |
| model_call | team, start | condition_first | +0.0 [+0.0, +0.0] | +0.0 [+0.0, +0.0] | 0.789 | 0.000 | 2.454 | +0.0 +0.0 +0.0 +0.0 |
| model_call | team, start | own | -8.3 [-15.3, -3.9] | -2.5 [-4.9, -0.2] | 0.816 | 0.000 | 2.237 | -5.2 -16.3 -5.8 -3.6 |
| model_call | team, start | own_session_rows_100 | -8.6 [-15.6, -4.3] | -2.8 [-5.2, -0.5] | 0.815 | 0.000 | 2.223 | -5.5 -16.9 -5.9 -3.8 |
| model_call | team, start | own_session_rows_200 | -8.6 [-15.6, -4.3] | -2.8 [-5.3, -0.5] | 0.816 | 0.000 | 2.229 | -5.6 -17.0 -5.9 -3.7 |
| model_call | team, start | own_cap10k | -8.5 [-15.5, -4.2] | -2.6 [-4.9, -0.3] | 0.818 | 0.000 | 2.226 | -5.5 -16.7 -5.9 -3.6 |
| model_call | team, start | own_cap20k | -8.5 [-15.5, -4.2] | -2.6 [-5.0, -0.3] | 0.816 | 0.000 | 2.216 | -5.5 -16.7 -6.0 -3.6 |
| model_call | team, start | ref_all | +11.9 [+8.1, +17.2] **harm** | +6.8 [+4.9, +8.9] **harm** | 0.809 | 0.000 | 2.760 | +26.4 +3.1 +4.7 +14.5 |
| model_call | team, start | ref_key | +3.8 [+1.7, +5.8] **harm** | +4.1 [+2.8, +5.5] **harm** | 0.787 | 0.000 | 2.755 | +5.2 +1.0 +4.0 +5.6 |
| model_call | workspace, running | base | 0.139 (value) | 10.317 s (value) | 0.803 | 0.014 | 6.406 | |
| model_call | workspace, running | condition_first | -0.1 [-0.4, +0.2] | -0.1 [-0.9, +0.5] | 0.801 | 0.006 | 6.490 | +0.1 -0.1 -0.2 -0.1 |
| model_call | workspace, running | own | -0.5 [-1.5, +0.6] | +2.4 [-0.7, +7.4] | 0.802 | 0.006 | 6.473 | -0.5 -0.6 -0.7 -0.3 |
| model_call | workspace, running | own_session_rows_100 | -0.3 [-1.4, +1.0] | +6.9 [-0.4, +20.7] | 0.805 | 0.005 | 6.486 | -0.7 -0.1 +0.1 -0.3 |
| model_call | workspace, running | own_session_rows_200 | -0.4 [-1.5, +0.7] | +9.4 [-0.7, +29.4] | 0.805 | 0.005 | 6.531 | -0.6 -0.6 -0.3 -0.3 |
| model_call | workspace, running | own_cap10k | -0.6 [-1.6, +0.6] | +2.5 [-0.9, +7.3] | 0.803 | 0.005 | 6.476 | -0.5 -0.8 -0.7 -0.2 |
| model_call | workspace, running | own_cap20k | -0.6 [-1.7, +0.6] | +2.4 [-1.0, +7.3] | 0.804 | 0.005 | 6.473 | -0.6 -0.8 -0.7 -0.3 |
| model_call | workspace, running | ref_all | +2.4 [+1.3, +3.3] **harm** | +1.4 [-0.8, +2.9] | 0.797 | 0.004 | 6.654 | +1.7 +3.1 +2.9 +2.0 |
| model_call | workspace, running | ref_key | +2.1 [+1.3, +2.7] **harm** | +1.6 [-0.4, +3.2] | 0.790 | 0.004 | 6.620 | +2.5 +1.8 +2.5 +1.5 |
| model_call | workspace, start | base | 0.213 (value) | 3.551 s (value) | 0.792 | 0.001 | 2.449 | |
| model_call | workspace, start | condition_first | +0.0 [+0.0, +0.0] | +0.0 [+0.0, +0.0] | 0.792 | 0.001 | 2.449 | +0.0 +0.0 +0.0 +0.0 |
| model_call | workspace, start | own | -7.0 [-14.6, -2.7] | -2.4 [-4.5, +0.9] | 0.819 | 0.001 | 2.251 | -4.9 -13.4 -3.9 -3.9 |
| model_call | workspace, start | own_session_rows_100 | -7.1 [-15.0, -2.5] | -2.4 [-4.4, +0.8] | 0.815 | 0.001 | 2.244 | -5.2 -13.7 -3.8 -3.8 |
| model_call | workspace, start | own_session_rows_200 | -7.0 [-14.8, -2.5] | -2.4 [-4.4, +0.9] | 0.816 | 0.001 | 2.247 | -5.1 -13.7 -3.9 -3.7 |
| model_call | workspace, start | own_cap10k | -6.9 [-14.8, -2.6] | -2.3 [-4.3, +0.8] | 0.819 | 0.001 | 2.255 | -5.1 -13.4 -3.9 -3.7 |
| model_call | workspace, start | own_cap20k | -6.9 [-14.7, -2.5] | -2.3 [-4.3, +0.8] | 0.819 | 0.001 | 2.248 | -5.0 -13.5 -4.0 -3.7 |
| model_call | workspace, start | ref_all | +14.0 [+10.2, +18.5] **harm** | +7.1 [+5.1, +11.0] **harm** | 0.806 | 0.000 | 2.637 | +22.4 +11.1 +9.2 +12.7 |
| model_call | workspace, start | ref_key | +4.5 [+3.6, +6.2] **harm** | +4.1 [+3.2, +5.8] **harm** | 0.776 | 0.000 | 2.788 | +4.4 +3.1 +4.0 +6.9 |

## round3: `tool_call` (up to 400 rows per block)

| target | scenario | variant | log loss, % | seconds loss, % | in P10-P90 | abstained | median abs. error, s | log loss by origin, % |
|---|---|---|---|---|---|---|---|---|
| tool_call | corpus, running | base | 0.322 (value) | 31.049 s (value) | 0.755 | 0.001 | 3.839 | |
| tool_call | corpus, running | condition_first | -0.3 [-0.5, -0.1] | -3.1 [-6.0, -1.2] | 0.756 | 0.000 | 3.813 | -0.4 -0.7 -0.1 -0.2 |
| tool_call | corpus, running | own | -0.3 [-0.5, -0.1] | -3.1 [-6.0, -1.2] | 0.756 | 0.000 | 3.813 | -0.4 -0.7 -0.1 -0.2 |
| tool_call | corpus, running | own_session_rows_100 | -2.4 [-4.3, -0.8] | -4.6 [-8.9, -0.9] | 0.794 | 0.000 | 4.732 | -1.9 -1.9 -4.0 -2.1 |
| tool_call | corpus, running | own_session_rows_200 | -0.9 [-2.2, -0.0] | -4.0 [-7.4, -1.7] | 0.772 | 0.000 | 3.781 | +0.6 -0.6 -3.8 -0.1 |
| tool_call | corpus, running | own_cap10k | -3.3 [-5.2, -1.8] | -4.3 [-8.4, -1.2] | 0.783 | 0.000 | 4.204 | -0.7 -4.7 -6.8 -1.8 |
| tool_call | corpus, running | own_cap20k | -2.9 [-4.7, -1.4] | -3.5 [-7.0, -0.9] | 0.782 | 0.000 | 4.132 | +0.6 -4.7 -7.1 -1.5 |
| tool_call | corpus, running | ref_all | +12.8 [+9.3, +17.1] **harm** | -4.8 [-11.1, +0.9] | 0.791 | 0.000 | 4.261 | +17.6 +14.6 +8.5 +9.7 |
| tool_call | corpus, running | ref_key | -2.2 [-4.3, -0.2] | -5.5 [-10.9, -1.7] | 0.771 | 0.000 | 4.052 | +2.9 -4.1 -7.2 -2.0 |
| tool_call | corpus, start | base | 0.466 (value) | 5.843 s (value) | 0.739 | 0.000 | 0.174 | |
| tool_call | corpus, start | condition_first | +0.0 [+0.0, +0.0] | +0.0 [+0.0, +0.0] | 0.739 | 0.000 | 0.174 | +0.0 +0.0 +0.0 +0.0 |
| tool_call | corpus, start | own | +0.0 [+0.0, +0.0] | +0.0 [+0.0, +0.0] | 0.739 | 0.000 | 0.174 | +0.0 +0.0 +0.0 +0.0 |
| tool_call | corpus, start | own_session_rows_100 | -0.4 [-1.4, +0.5] | -0.7 [-2.6, +0.7] | 0.759 | 0.000 | 0.161 | -0.0 -1.1 -2.0 +1.6 |
| tool_call | corpus, start | own_session_rows_200 | -1.2 [-2.1, -0.3] | -0.2 [-1.0, +0.3] | 0.755 | 0.000 | 0.183 | -0.1 -5.2 -0.6 +1.5 |
| tool_call | corpus, start | own_cap10k | -1.1 [-2.6, +0.3] | -1.1 [-3.4, +0.4] | 0.785 | 0.000 | 0.151 | -0.8 +1.1 -3.6 -1.0 |
| tool_call | corpus, start | own_cap20k | -1.2 [-2.7, +0.1] | -0.7 [-2.7, +0.9] | 0.788 | 0.000 | 0.163 | -0.8 -0.4 -3.5 +0.0 |
| tool_call | corpus, start | ref_all | +23.6 [+17.6, +29.5] **harm** | +6.4 [+1.5, +13.0] **harm** | 0.820 | 0.000 | 0.157 | +35.7 +18.7 +20.9 +20.2 |
| tool_call | corpus, start | ref_key | +1.9 [-0.2, +4.0] | -0.7 [-3.5, +1.8] | 0.796 | 0.000 | 0.190 | +1.1 -0.1 +2.9 +3.9 |
| tool_call | small, running | base | 0.412 (value) | 14.381 s (value) | 0.759 | 0.532 | 0.284 | |
| tool_call | small, running | condition_first | -0.0 [-0.2, +0.1] | -0.6 [-1.6, -0.1] | 0.767 | 0.522 | 0.290 |  |
| tool_call | small, running | own | -1.3 [-2.1, -0.6] | -0.9 [-2.4, +0.5] | 0.769 | 0.528 | 0.275 |  |
| tool_call | small, running | own_session_rows_100 | -1.3 [-2.1, -0.6] | -0.9 [-2.4, +0.5] | 0.769 | 0.528 | 0.275 |  |
| tool_call | small, running | own_session_rows_200 | -1.3 [-2.1, -0.6] | -0.9 [-2.4, +0.5] | 0.769 | 0.528 | 0.275 |  |
| tool_call | small, running | own_cap10k | -1.3 [-2.1, -0.6] | -0.9 [-2.4, +0.5] | 0.769 | 0.528 | 0.275 |  |
| tool_call | small, running | own_cap20k | -1.3 [-2.1, -0.6] | -0.9 [-2.4, +0.5] | 0.769 | 0.528 | 0.275 |  |
| tool_call | small, running | ref_all | +12.4 [+7.1, +18.8] **harm** | +3.4 [-9.5, +12.0] | 0.657 | 0.319 | 0.609 |  |
| tool_call | small, running | ref_key | +12.1 [+7.0, +18.6] **harm** | +2.9 [-10.5, +11.9] | 0.653 | 0.319 | 0.608 |  |
| tool_call | small, start | base | 0.483 (value) | 8.502 s (value) | 0.736 | 0.341 | 0.095 | |
| tool_call | small, start | condition_first | +0.0 [+0.0, +0.0] | +0.0 [+0.0, +0.0] | 0.736 | 0.341 | 0.095 |  |
| tool_call | small, start | own | -1.1 [-1.5, -0.6] | -0.8 [-2.5, +1.8] | 0.736 | 0.349 | 0.091 |  |
| tool_call | small, start | own_session_rows_100 | -1.1 [-1.5, -0.6] | -0.8 [-2.5, +1.8] | 0.736 | 0.349 | 0.091 |  |
| tool_call | small, start | own_session_rows_200 | -1.1 [-1.5, -0.6] | -0.8 [-2.5, +1.8] | 0.736 | 0.349 | 0.091 |  |
| tool_call | small, start | own_cap10k | -1.1 [-1.5, -0.6] | -0.8 [-2.5, +1.8] | 0.736 | 0.349 | 0.091 |  |
| tool_call | small, start | own_cap20k | -1.1 [-1.5, -0.6] | -0.8 [-2.5, +1.8] | 0.736 | 0.349 | 0.091 |  |
| tool_call | small, start | ref_all | +16.8 [+12.8, +21.4] **harm** | -1.4 [-16.5, +8.8] | 0.665 | 0.058 | 0.161 |  |
| tool_call | small, start | ref_key | +14.7 [+11.4, +18.8] **harm** | -1.8 [-16.8, +7.9] | 0.648 | 0.058 | 0.159 |  |
| tool_call | team, running | base | 0.291 (value) | 27.629 s (value) | 0.814 | 0.000 | 4.071 | |
| tool_call | team, running | condition_first | -0.3 [-0.5, -0.2] | -1.2 [-2.2, -0.6] | 0.817 | 0.000 | 4.054 | -0.4 -0.2 -0.5 -0.3 |
| tool_call | team, running | own | -14.2 [-16.5, -11.5] | -10.5 [-17.1, -4.7] | 0.828 | 0.000 | 2.675 | -13.3 -17.2 -15.9 -11.0 |
| tool_call | team, running | own_session_rows_100 | -14.3 [-16.6, -11.6] | -10.6 [-16.9, -4.7] | 0.825 | 0.000 | 2.635 | -13.4 -17.1 -16.0 -11.3 |
| tool_call | team, running | own_session_rows_200 | -14.3 [-16.6, -11.6] | -10.4 [-16.9, -4.8] | 0.828 | 0.000 | 2.638 | -13.3 -17.0 -16.2 -11.4 |
| tool_call | team, running | own_cap10k | -13.8 [-16.1, -11.1] | -10.3 [-17.1, -4.4] | 0.831 | 0.000 | 2.590 | -12.8 -17.5 -15.2 -10.3 |
| tool_call | team, running | own_cap20k | -13.9 [-16.2, -11.2] | -10.1 [-16.8, -4.5] | 0.830 | 0.000 | 2.571 | -13.2 -17.9 -15.2 -10.0 |
| tool_call | team, running | ref_all | +23.8 [+19.8, +28.2] **harm** | +6.0 [+1.1, +12.4] **harm** | 0.805 | 0.000 | 4.250 | +26.2 +21.9 +26.3 +20.3 |
| tool_call | team, running | ref_key | +4.9 [+2.7, +7.0] **harm** | +3.3 [-0.5, +7.9] | 0.787 | 0.000 | 3.256 | +3.5 +0.9 +8.3 +6.8 |
| tool_call | team, start | base | 0.430 (value) | 5.622 s (value) | 0.791 | 0.000 | 0.150 | |
| tool_call | team, start | condition_first | +0.0 [+0.0, +0.0] | +0.0 [+0.0, +0.0] | 0.791 | 0.000 | 0.150 | +0.0 +0.0 +0.0 +0.0 |
| tool_call | team, start | own | -19.2 [-22.0, -16.4] | -10.4 [-20.7, -3.0] | 0.813 | 0.000 | 0.079 | -15.7 -24.4 -16.2 -20.5 |
| tool_call | team, start | own_session_rows_100 | -19.2 [-22.2, -16.4] | -10.4 [-20.5, -3.5] | 0.813 | 0.000 | 0.081 | -16.2 -24.3 -16.2 -20.2 |
| tool_call | team, start | own_session_rows_200 | -19.2 [-22.1, -16.4] | -10.3 [-20.5, -3.2] | 0.815 | 0.000 | 0.079 | -15.9 -24.2 -16.2 -20.6 |
| tool_call | team, start | own_cap10k | -18.9 [-21.9, -16.0] | -10.9 [-21.0, -3.8] | 0.819 | 0.000 | 0.077 | -15.6 -24.8 -16.1 -19.2 |
| tool_call | team, start | own_cap20k | -18.9 [-21.9, -16.0] | -10.9 [-21.0, -3.9] | 0.822 | 0.000 | 0.080 | -15.7 -24.7 -16.0 -19.2 |
| tool_call | team, start | ref_all | +32.4 [+25.7, +39.1] **harm** | +10.4 [+4.5, +20.0] **harm** | 0.819 | 0.000 | 0.160 | +37.1 +28.2 +30.6 +34.0 |
| tool_call | team, start | ref_key | +7.2 [+5.1, +9.3] **harm** | +1.9 [-0.1, +4.4] | 0.808 | 0.000 | 0.168 | +0.1 +6.1 +9.1 +13.8 |
| tool_call | workspace, running | base | 0.270 (value) | 26.765 s (value) | 0.806 | 0.013 | 3.278 | |
| tool_call | workspace, running | condition_first | -0.1 [-0.3, +0.3] | -1.3 [-3.7, -0.1] | 0.808 | 0.007 | 3.340 | +0.3 -0.2 -0.3 -0.1 |
| tool_call | workspace, running | own | -8.4 [-10.3, -5.2] | -5.1 [-10.5, -2.2] | 0.814 | 0.007 | 2.573 | -5.5 -10.8 -9.7 -8.5 |
| tool_call | workspace, running | own_session_rows_100 | -9.0 [-10.9, -6.2] | -5.2 [-10.7, -2.2] | 0.814 | 0.007 | 2.359 | -5.9 -11.4 -10.3 -9.3 |
| tool_call | workspace, running | own_session_rows_200 | -8.6 [-10.5, -5.7] | -5.1 [-10.2, -2.4] | 0.814 | 0.007 | 2.459 | -5.7 -11.0 -9.8 -8.9 |
| tool_call | workspace, running | own_cap10k | -8.2 [-9.9, -5.2] | -4.7 [-9.5, -2.0] | 0.819 | 0.006 | 2.467 | -5.3 -10.9 -9.6 -8.1 |
| tool_call | workspace, running | own_cap20k | -8.2 [-10.0, -5.3] | -4.7 [-9.5, -2.0] | 0.819 | 0.006 | 2.479 | -5.2 -11.0 -9.7 -8.1 |
| tool_call | workspace, running | ref_all | +26.1 [+18.7, +32.6] **harm** | +5.0 [-3.5, +13.7] | 0.802 | 0.004 | 4.118 | +31.2 +23.3 +30.0 +19.2 |
| tool_call | workspace, running | ref_key | +7.2 [+5.3, +10.1] **harm** | +3.6 [-6.4, +9.8] | 0.793 | 0.004 | 3.388 | +8.9 +3.1 +9.4 +6.9 |
| tool_call | workspace, start | base | 0.379 (value) | 5.270 s (value) | 0.804 | 0.001 | 0.104 | |
| tool_call | workspace, start | condition_first | +0.0 [+0.0, +0.0] | +0.0 [+0.0, +0.0] | 0.804 | 0.001 | 0.104 | +0.0 +0.0 +0.0 +0.0 |
| tool_call | workspace, start | own | -10.4 [-14.0, -8.1] | -4.8 [-13.5, -1.5] | 0.807 | 0.001 | 0.077 | -8.3 -15.6 -8.4 -9.3 |
| tool_call | workspace, start | own_session_rows_100 | -10.7 [-14.3, -8.5] | -5.3 [-14.5, -2.1] | 0.812 | 0.001 | 0.077 | -8.8 -15.7 -8.7 -9.7 |
| tool_call | workspace, start | own_session_rows_200 | -10.5 [-14.0, -8.3] | -5.3 [-14.3, -2.1] | 0.812 | 0.001 | 0.077 | -8.7 -15.4 -8.6 -9.4 |
| tool_call | workspace, start | own_cap10k | -10.1 [-13.7, -7.9] | -4.9 [-13.5, -1.5] | 0.813 | 0.001 | 0.074 | -8.0 -15.3 -8.5 -8.7 |
| tool_call | workspace, start | own_cap20k | -10.1 [-13.7, -7.8] | -4.9 [-13.5, -1.5] | 0.813 | 0.001 | 0.074 | -8.0 -15.1 -8.7 -8.6 |
| tool_call | workspace, start | ref_all | +43.9 [+35.6, +49.9] **harm** | +16.8 [+6.1, +35.5] **harm** | 0.812 | 0.001 | 0.177 | +50.0 +35.2 +43.6 +46.9 |
| tool_call | workspace, start | ref_key | +11.6 [+8.3, +14.3] **harm** | +5.3 [+0.6, +13.2] **harm** | 0.795 | 0.001 | 0.102 | +6.5 +10.3 +13.2 +16.8 |

## confirmation: `model_call` (up to 1000 rows per block)

| target | scenario | variant | log loss, % | seconds loss, % | in P10-P90 | abstained | median abs. error, s | log loss by origin, % |
|---|---|---|---|---|---|---|---|---|
| model_call | corpus, running | base | 0.145 (value) | 9.629 s (value) | 0.789 | 0.000 | 6.657 | |
| model_call | corpus, running | own | -1.7 [-2.5, -1.0] | -1.8 [-2.6, -1.0] | 0.793 | 0.000 | 6.630 | -5.9 -0.2 -0.2 -0.0 |
| model_call | corpus, running | own_nearest_half | -1.7 [-2.5, -0.9] | -1.8 [-2.6, -1.0] | 0.792 | 0.000 | 6.618 | -5.8 -0.3 -0.2 -0.0 |
| model_call | corpus, running | own_nearest_half_cap5k | -1.6 [-2.4, -0.7] | -1.3 [-2.2, -0.4] | 0.799 | 0.000 | 6.575 | -3.8 -0.8 -0.4 -0.7 |
| model_call | corpus, running | own_nearest_half_cap20k | -1.8 [-2.7, -0.9] | -1.6 [-2.6, -0.7] | 0.804 | 0.000 | 6.668 | -3.8 -1.2 -0.9 -1.1 |
| model_call | corpus, running | ref_all | -2.1 [-3.6, -0.7] | -1.9 [-3.3, -0.3] | 0.818 | 0.000 | 6.706 | -6.0 -1.1 -1.7 +0.8 |
| model_call | corpus, running | ref_key | -0.7 [-1.9, +0.5] | -0.8 [-2.2, +0.3] | 0.801 | 0.000 | 6.932 | -2.7 -1.1 +1.7 -0.1 |
| model_call | corpus, start | base | 0.241 (value) | 3.622 s (value) | 0.757 | 0.000 | 3.415 | |
| model_call | corpus, start | own | +0.0 [+0.0, +0.0] | +0.0 [+0.0, +0.0] | 0.757 | 0.000 | 3.415 | +0.0 +0.0 +0.0 +0.0 |
| model_call | corpus, start | own_nearest_half | +0.2 [-0.2, +0.7] | +0.3 [+0.0, +0.5] | 0.759 | 0.000 | 3.480 | +1.6 -1.1 +0.2 +0.0 |
| model_call | corpus, start | own_nearest_half_cap5k | +0.0 [-0.9, +1.0] | -0.0 [-0.8, +0.9] | 0.768 | 0.000 | 3.314 | +2.1 -2.2 -0.1 +0.5 |
| model_call | corpus, start | own_nearest_half_cap20k | -0.3 [-1.1, +0.8] | -0.0 [-1.0, +1.2] | 0.769 | 0.000 | 3.291 | +1.6 -1.9 -1.1 +0.4 |
| model_call | corpus, start | ref_all | +0.0 [-2.5, +2.0] | -0.6 [-2.8, +1.3] | 0.818 | 0.000 | 2.787 | +6.4 +3.6 -20.7 +13.0 |
| model_call | corpus, start | ref_key | +4.9 [+3.7, +6.3] **harm** | +5.3 [+4.0, +6.8] **harm** | 0.756 | 0.000 | 3.608 | +6.8 +2.1 +6.1 +4.8 |
| model_call | small, running | base | 0.190 (value) | 5.628 s (value) | 0.801 | 0.428 | 3.588 | |
| model_call | small, running | own | +0.3 [-0.2, +0.7] | +0.5 [-0.6, +1.7] | 0.801 | 0.430 | 3.579 |  |
| model_call | small, running | own_nearest_half | +0.2 [-0.2, +0.7] | +0.5 [-0.7, +1.6] | 0.801 | 0.430 | 3.579 |  |
| model_call | small, running | own_nearest_half_cap5k | +0.2 [-0.2, +0.7] | +0.5 [-0.7, +1.6] | 0.801 | 0.430 | 3.579 |  |
| model_call | small, running | ref_all | +2.2 [+0.6, +3.7] **harm** | -1.6 [-5.6, +1.5] | 0.686 | 0.220 | 3.778 |  |
| model_call | small, running | ref_key | +2.2 [+0.6, +3.8] **harm** | -1.7 [-5.6, +1.5] | 0.684 | 0.220 | 3.731 |  |
| model_call | small, start | base | 0.252 (value) | 4.463 s (value) | 0.754 | 0.215 | 2.641 | |
| model_call | small, start | own | -0.2 [-0.6, +0.2] | +0.8 [-0.1, +1.7] | 0.755 | 0.216 | 2.645 |  |
| model_call | small, start | own_nearest_half | -0.3 [-0.7, +0.1] | +0.7 [-0.1, +1.6] | 0.756 | 0.216 | 2.643 |  |
| model_call | small, start | own_nearest_half_cap5k | -0.3 [-0.7, +0.1] | +0.7 [-0.1, +1.6] | 0.756 | 0.216 | 2.643 |  |
| model_call | small, start | ref_all | +4.5 [+3.0, +6.1] **harm** | -8.9 [-19.1, -0.7] | 0.647 | 0.000 | 3.027 |  |
| model_call | small, start | ref_key | +4.3 [+3.0, +5.6] **harm** | -8.7 [-19.0, -0.6] | 0.640 | 0.000 | 3.040 |  |
| model_call | synthetic, running | base | 0.176 (value) | 49.207 s (value) | 0.787 | 0.349 | 46.109 | |
| model_call | synthetic, running | own | +0.0 [-0.0, +0.0] | +0.0 [-0.0, +0.0] | 0.787 | 0.349 | 46.109 |  |
| model_call | synthetic, running | own_nearest_half_cap5k | +0.0 [-0.0, +0.0] | +0.0 [-0.0, +0.0] | 0.787 | 0.349 | 46.109 |  |
| model_call | synthetic, running | ref_all | +1.2 [+0.6, +1.7] **harm** | -1.1 [-2.3, -0.0] | 0.685 | 0.277 | 46.068 |  |
| model_call | synthetic, running | ref_key | +1.2 [+0.6, +1.7] **harm** | -1.1 [-2.3, -0.0] | 0.685 | 0.277 | 46.068 |  |
| model_call | synthetic, start | base | 0.286 (value) | 37.482 s (value) | 0.762 | 0.200 | 38.507 | |
| model_call | synthetic, start | own | +0.0 [+0.0, +0.0] | +0.0 [+0.0, +0.0] | 0.762 | 0.200 | 38.507 |  |
| model_call | synthetic, start | own_nearest_half_cap5k | +0.0 [+0.0, +0.0] | +0.0 [+0.0, +0.0] | 0.762 | 0.200 | 38.507 |  |
| model_call | synthetic, start | ref_all | +0.7 [+0.4, +1.1] | -1.7 [-2.5, -1.0] | 0.666 | 0.000 | 39.339 |  |
| model_call | synthetic, start | ref_key | +0.7 [+0.4, +1.1] | -1.7 [-2.5, -1.0] | 0.666 | 0.000 | 39.339 |  |
| model_call | team, running | base | 0.138 (value) | 9.211 s (value) | 0.808 | 0.000 | 6.124 | |
| model_call | team, running | own | -1.3 [-2.0, -0.6] | +0.3 [-1.9, +3.6] | 0.815 | 0.000 | 6.338 | -1.4 -1.5 -1.3 -0.9 |
| model_call | team, running | own_nearest_half | -1.3 [-2.0, -0.6] | +0.3 [-1.9, +3.6] | 0.815 | 0.000 | 6.338 | -1.4 -1.5 -1.3 -0.9 |
| model_call | team, running | own_nearest_half_cap5k | -1.2 [-2.0, -0.6] | -0.7 [-2.0, +0.4] | 0.817 | 0.000 | 6.333 | -1.2 -1.5 -1.1 -1.1 |
| model_call | team, running | own_nearest_half_cap20k | -1.4 [-2.1, -0.7] | -0.9 [-2.1, +0.4] | 0.819 | 0.000 | 6.331 | -1.4 -1.7 -1.2 -1.2 |
| model_call | team, running | ref_all | +2.7 [+1.8, +3.7] **harm** | +2.1 [+0.8, +3.8] **harm** | 0.816 | 0.000 | 6.639 | +1.7 +1.6 +5.3 +2.8 |
| model_call | team, running | ref_key | +1.7 [+1.1, +2.4] **harm** | +1.4 [+0.4, +2.6] **harm** | 0.811 | 0.000 | 6.619 | +1.9 +1.0 +2.1 +1.9 |
| model_call | team, start | base | 0.213 (value) | 3.332 s (value) | 0.811 | 0.000 | 2.484 | |
| model_call | team, start | own | -8.3 [-14.6, -4.0] | -3.1 [-4.7, -1.7] | 0.823 | 0.000 | 2.314 | -5.0 -17.6 -4.5 -3.4 |
| model_call | team, start | own_nearest_half | -8.3 [-14.5, -4.0] | -3.1 [-4.7, -1.6] | 0.823 | 0.000 | 2.314 | -5.0 -17.6 -4.5 -3.4 |
| model_call | team, start | own_nearest_half_cap5k | -8.3 [-14.6, -4.0] | -3.2 [-4.7, -1.7] | 0.823 | 0.000 | 2.288 | -4.9 -17.8 -4.6 -3.4 |
| model_call | team, start | own_nearest_half_cap20k | -8.3 [-14.5, -4.0] | -3.0 [-4.5, -1.5] | 0.824 | 0.000 | 2.280 | -4.8 -17.7 -4.4 -3.4 |
| model_call | team, start | ref_all | +13.0 [+9.1, +17.4] **harm** | +7.8 [+5.9, +9.7] **harm** | 0.815 | 0.000 | 2.791 | +26.5 +6.0 +6.7 +13.3 |
| model_call | team, start | ref_key | +4.8 [+2.4, +7.1] **harm** | +4.6 [+3.4, +5.9] **harm** | 0.802 | 0.000 | 2.762 | +6.2 +3.0 +5.4 +4.9 |
| model_call | unseen, start | base | 0.255 (value) | 21.846 s (value) | 0.717 | 0.000 | 2.835 | |
| model_call | unseen, start | own_nearest_half | -3.0 [-3.5, -2.4] | -0.3 [-0.7, -0.2] | 0.740 | 0.000 | 2.937 |  |
| model_call | unseen, start | own_nearest_half_cap5k | -3.4 [-4.0, -2.8] | -1.3 [-1.7, -0.7] | 0.746 | 0.000 | 2.845 |  |
| model_call | unseen, start | own_nearest_half_cap20k | -3.8 [-4.4, -3.2] | +7.6 [-1.1, +11.4] | 0.752 | 0.000 | 2.733 |  |
| model_call | unseen, start | ref_all | +1.0 [-1.5, +3.4] | -80.9 [-89.5, -53.3] | 0.749 | 0.000 | 3.011 |  |
| model_call | unseen, start | ref_key | +1.0 [-1.5, +3.4] | -80.9 [-89.5, -53.3] | 0.749 | 0.000 | 3.011 |  |
| model_call | workspace, running | base | 0.137 (value) | 10.354 s (value) | 0.811 | 0.013 | 6.298 | |
| model_call | workspace, running | own | -0.7 [-1.2, +0.2] | -2.7 [-8.1, +1.2] | 0.813 | 0.007 | 6.423 | -0.8 -1.0 -0.7 -0.1 |
| model_call | workspace, running | own_nearest_half | -0.7 [-1.2, +0.2] | -2.7 [-8.1, +1.2] | 0.813 | 0.007 | 6.423 | -0.8 -1.0 -0.7 -0.1 |
| model_call | workspace, running | own_nearest_half_cap5k | -0.7 [-1.3, +0.1] | -3.0 [-8.7, +0.1] | 0.812 | 0.006 | 6.462 | -0.8 -1.0 -0.9 +0.0 |
| model_call | workspace, running | own_nearest_half_cap20k | -0.6 [-1.1, +0.1] | -3.0 [-8.7, +0.1] | 0.813 | 0.006 | 6.445 | -0.7 -0.9 -0.8 -0.0 |
| model_call | workspace, running | ref_all | +2.4 [+1.5, +3.1] **harm** | -3.2 [-14.5, +3.0] | 0.807 | 0.004 | 6.653 | +1.0 +2.5 +3.4 +3.2 |
| model_call | workspace, running | ref_key | +2.0 [+1.3, +2.4] **harm** | -3.4 [-14.9, +2.9] | 0.797 | 0.004 | 6.588 | +2.1 +1.7 +2.2 +1.8 |
| model_call | workspace, start | base | 0.208 (value) | 3.301 s (value) | 0.806 | 0.001 | 2.430 | |
| model_call | workspace, start | own | -6.5 [-15.3, -1.8] | -2.1 [-3.3, -0.2] | 0.823 | 0.001 | 2.300 | -3.9 -14.5 -2.6 -3.1 |
| model_call | workspace, start | own_nearest_half | -6.5 [-15.3, -1.8] | -2.1 [-3.3, -0.2] | 0.823 | 0.001 | 2.303 | -3.9 -14.5 -2.6 -3.1 |
| model_call | workspace, start | own_nearest_half_cap5k | -6.5 [-15.4, -1.7] | -2.1 [-3.3, -0.2] | 0.825 | 0.001 | 2.297 | -3.9 -14.5 -2.6 -3.0 |
| model_call | workspace, start | own_nearest_half_cap20k | -6.4 [-15.4, -1.6] | -2.0 [-3.2, -0.2] | 0.824 | 0.001 | 2.291 | -3.8 -14.3 -2.6 -3.0 |
| model_call | workspace, start | ref_all | +14.2 [+10.8, +17.2] **harm** | +7.2 [+6.0, +9.3] **harm** | 0.821 | 0.001 | 2.649 | +23.0 +12.2 +8.5 +12.1 |
| model_call | workspace, start | ref_key | +4.9 [+4.2, +6.5] **harm** | +4.4 [+3.7, +5.7] **harm** | 0.793 | 0.001 | 2.717 | +5.2 +4.2 +4.1 +6.2 |

## confirmation: `tool_call` (up to 1000 rows per block)

| target | scenario | variant | log loss, % | seconds loss, % | in P10-P90 | abstained | median abs. error, s | log loss by origin, % |
|---|---|---|---|---|---|---|---|---|
| tool_call | corpus, running | base | 0.324 (value) | 40.927 s (value) | 0.752 | 0.001 | 3.900 | |
| tool_call | corpus, running | own | -0.2 [-0.4, -0.1] | -2.3 [-4.1, -1.2] | 0.753 | 0.000 | 3.900 | -0.5 -0.6 +0.2 +0.0 |
| tool_call | corpus, running | own_cap5k | -2.3 [-3.7, -1.1] | -3.0 [-6.2, -1.0] | 0.780 | 0.000 | 3.906 | -1.9 -3.6 -2.9 -1.2 |
| tool_call | corpus, running | own_cap20k | -2.9 [-4.2, -1.8] | -2.8 [-5.2, -1.1] | 0.781 | 0.000 | 4.369 | +0.3 -4.2 -5.7 -2.8 |
| tool_call | corpus, running | ref_all | +13.2 [+10.0, +16.6] **harm** | -3.0 [-7.3, +1.2] | 0.787 | 0.000 | 4.477 | +15.8 +13.9 +10.0 +12.6 |
| tool_call | corpus, running | ref_key | -2.1 [-3.7, -0.6] | -4.8 [-8.5, -2.0] | 0.771 | 0.000 | 4.213 | +2.3 -3.6 -5.1 -2.9 |
| tool_call | corpus, start | base | 0.475 (value) | 6.313 s (value) | 0.744 | 0.000 | 0.182 | |
| tool_call | corpus, start | own | +0.0 [+0.0, +0.0] | +0.0 [+0.0, +0.0] | 0.744 | 0.000 | 0.182 | +0.0 +0.0 +0.0 +0.0 |
| tool_call | corpus, start | own_cap5k | -0.6 [-1.4, +0.2] | -0.5 [-1.5, +0.2] | 0.751 | 0.000 | 0.160 | -1.2 +0.7 -1.4 -0.6 |
| tool_call | corpus, start | own_cap20k | -1.5 [-2.5, -0.4] | -0.7 [-2.1, +0.3] | 0.791 | 0.000 | 0.170 | -1.4 -1.2 -2.0 -1.2 |
| tool_call | corpus, start | ref_all | +23.3 [+19.0, +27.8] **harm** | +8.1 [+4.1, +13.5] **harm** | 0.817 | 0.000 | 0.161 | +30.4 +21.8 +23.1 +18.6 |
| tool_call | corpus, start | ref_key | +1.5 [-0.1, +3.2] | -1.7 [-3.6, -0.1] | 0.799 | 0.000 | 0.221 | -0.1 -0.9 +3.4 +3.3 |
| tool_call | small, running | base | 0.412 (value) | 14.381 s (value) | 0.759 | 0.532 | 0.284 | |
| tool_call | small, running | own | -1.3 [-2.1, -0.6] | -0.9 [-2.4, +0.5] | 0.769 | 0.528 | 0.275 |  |
| tool_call | small, running | own_cap5k | -1.3 [-2.1, -0.6] | -0.9 [-2.4, +0.5] | 0.769 | 0.528 | 0.275 |  |
| tool_call | small, running | ref_all | +12.4 [+7.1, +18.8] **harm** | +3.4 [-9.5, +12.0] | 0.657 | 0.319 | 0.609 |  |
| tool_call | small, running | ref_key | +12.1 [+7.0, +18.6] **harm** | +2.9 [-10.5, +11.9] | 0.653 | 0.319 | 0.608 |  |
| tool_call | small, start | base | 0.483 (value) | 8.502 s (value) | 0.736 | 0.341 | 0.095 | |
| tool_call | small, start | own | -1.1 [-1.5, -0.6] | -0.8 [-2.5, +1.8] | 0.736 | 0.349 | 0.091 |  |
| tool_call | small, start | own_cap5k | -1.1 [-1.5, -0.6] | -0.8 [-2.5, +1.8] | 0.736 | 0.349 | 0.091 |  |
| tool_call | small, start | ref_all | +16.8 [+12.8, +21.4] **harm** | -1.4 [-16.5, +8.8] | 0.665 | 0.058 | 0.161 |  |
| tool_call | small, start | ref_key | +14.7 [+11.4, +18.8] **harm** | -1.8 [-16.8, +7.9] | 0.648 | 0.058 | 0.159 |  |
| tool_call | team, running | base | 0.293 (value) | 37.408 s (value) | 0.807 | 0.001 | 4.070 | |
| tool_call | team, running | own | -14.1 [-15.8, -12.1] | -9.3 [-15.1, -4.8] | 0.818 | 0.000 | 2.882 | -12.0 -18.0 -15.1 -12.2 |
| tool_call | team, running | own_cap5k | -13.8 [-15.6, -11.9] | -9.2 [-14.9, -4.7] | 0.821 | 0.000 | 2.839 | -11.8 -18.2 -14.8 -11.4 |
| tool_call | team, running | own_cap20k | -13.8 [-15.6, -11.7] | -9.3 [-15.0, -5.0] | 0.823 | 0.000 | 2.853 | -11.9 -18.7 -14.3 -11.2 |
| tool_call | team, running | ref_all | +24.2 [+21.3, +27.7] **harm** | +5.5 [+1.8, +11.1] **harm** | 0.797 | 0.000 | 4.448 | +25.5 +21.7 +26.2 +23.1 |
| tool_call | team, running | ref_key | +5.2 [+3.7, +6.6] **harm** | +2.3 [-0.2, +6.1] | 0.787 | 0.000 | 3.542 | +5.0 +1.5 +8.4 +5.7 |
| tool_call | team, start | base | 0.437 (value) | 6.005 s (value) | 0.797 | 0.000 | 0.167 | |
| tool_call | team, start | own | -19.1 [-21.2, -17.2] | -11.5 [-17.6, -5.3] | 0.816 | 0.000 | 0.090 | -15.1 -24.9 -16.0 -20.3 |
| tool_call | team, start | own_cap5k | -18.8 [-20.9, -16.7] | -11.4 [-17.6, -5.4] | 0.822 | 0.000 | 0.092 | -14.9 -25.0 -15.8 -19.4 |
| tool_call | team, start | own_cap20k | -18.7 [-20.7, -16.6] | -11.5 [-17.5, -5.4] | 0.827 | 0.000 | 0.093 | -15.0 -25.0 -15.7 -19.1 |
| tool_call | team, start | ref_all | +32.1 [+28.0, +36.7] **harm** | +13.5 [+8.1, +20.8] **harm** | 0.818 | 0.000 | 0.163 | +34.9 +32.8 +31.3 +29.5 |
| tool_call | team, start | ref_key | +6.9 [+4.9, +8.9] **harm** | +2.2 [+0.4, +4.2] **harm** | 0.808 | 0.000 | 0.191 | +1.4 +6.5 +8.7 +10.8 |
| tool_call | workspace, running | base | 0.275 (value) | 36.127 s (value) | 0.797 | 0.014 | 3.595 | |
| tool_call | workspace, running | own | -8.9 [-10.6, -5.8] | -4.0 [-11.4, +1.6] | 0.807 | 0.009 | 2.770 | -6.5 -12.6 -9.3 -8.3 |
| tool_call | workspace, running | own_cap5k | -8.9 [-10.5, -5.8] | -3.6 [-10.3, +1.6] | 0.810 | 0.008 | 2.799 | -6.5 -12.6 -9.1 -8.2 |
| tool_call | workspace, running | own_cap20k | -8.8 [-10.5, -5.7] | -3.5 [-10.0, +1.7] | 0.811 | 0.008 | 2.774 | -6.6 -12.7 -9.2 -7.9 |
| tool_call | workspace, running | ref_all | +24.6 [+19.2, +30.3] **harm** | +3.8 [-2.7, +14.2] | 0.794 | 0.004 | 4.315 | +27.7 +24.3 +27.0 +19.1 |
| tool_call | workspace, running | ref_key | +6.7 [+4.9, +9.9] **harm** | +2.2 [-4.6, +9.5] | 0.778 | 0.004 | 3.601 | +5.9 +4.2 +8.9 +7.7 |
| tool_call | workspace, start | base | 0.390 (value) | 5.730 s (value) | 0.795 | 0.001 | 0.120 | |
| tool_call | workspace, start | own | -11.2 [-13.0, -9.9] | -5.9 [-10.5, -0.2] | 0.809 | 0.001 | 0.092 | -9.2 -15.5 -8.1 -12.2 |
| tool_call | workspace, start | own_cap5k | -10.9 [-12.9, -9.7] | -6.0 [-10.7, -0.2] | 0.815 | 0.001 | 0.092 | -8.9 -15.3 -8.0 -11.8 |
| tool_call | workspace, start | own_cap20k | -10.7 [-12.7, -9.4] | -5.9 [-10.5, -0.1] | 0.816 | 0.001 | 0.089 | -8.8 -14.9 -7.9 -11.6 |
| tool_call | workspace, start | ref_all | +43.1 [+38.8, +47.9] **harm** | +18.1 [+8.3, +33.5] **harm** | 0.809 | 0.000 | 0.187 | +44.5 +44.0 +44.1 +39.8 |
| tool_call | workspace, start | ref_key | +12.5 [+9.9, +15.1] **harm** | +6.9 [+0.6, +15.3] **harm** | 0.786 | 0.000 | 0.126 | +8.9 +12.8 +13.3 +15.0 |
