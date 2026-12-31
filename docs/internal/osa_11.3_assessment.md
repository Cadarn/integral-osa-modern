# OSA 11.3: does it affect this work?

Assessed 28 December 2026.

**Decision:** the paper stays on OSA 11.2 with reference catalogue 43. The 11.3 software gives identical
dead-time results on the IBIS data used here. Catalogue 44 has a small, understood effect on revolution 0060,
so the catalogue version must be fixed and stated.

## Images compared

- 11.2: `integralsw/osa@sha256:faf5afd020d401fd258b2dcc9ed08ba1e67588ba43c589758dd8454ef8eab79b`
- 11.3: `integralsw/osa@sha256:4df9c4edddfd772ee0b80b1606046edb3225e7d82f2e4309ba3308d108bfa033`

No 11.3 release notes or source code were found. HEASARC still listed 11.2 as the newest release, and the ISDC
website could not be reached. The findings below come from the images themselves.

## Software

- `/opt/osa/VERSION` lists 170 components in both images. One differs: `ibis_isgr_deadtime`, 5.3 to 5.4.
- The substantive code change is in `IbisIsgrDeadTimeVETO`, which corrects anti-coincidence (VETO) counters
  that roll over at 65536.
- Forty other tools differ at byte level. In five of the six inspected, the differences are essentially embedded build
  paths. The sixth, `ii_phase`, has further differences that were not explained; this work does not use it.
- Both versions of the dead-time tool were run on 104 science windows: 100 from revolution 0060 and 4 Crab windows
  from revolution 1667. All 218,448 output values are identical. No counter rollover occurs in these windows.
- No JEM-X, OMC or SPI component changed version.

## Reference catalogue 43 to 44

- Five sources added, none removed, no existing position or flux changed: AT2019wey, SRGA J144459.2-604207,
  Swift J1713.4-4219, Swift J1727.8-1613 and MAXI J1810-222.
- `ghost_busters` blanks detector pixels shadowed by mask screws for catalogue sources with `ISGRI_FLAG2 = 5`.
  Three of the new sources carry that flag, so its list grows from 37 to 40. SRGA J144459.2-604207 lies in the
  revolution 0060 field.
- Effect on 10 revolution 0060 windows (18-60 keV, ARM64 build): total mosaic exposure falls by 2.0%.
  XTE J1550-564 goes from 72.262 to 72.322 counts/s and from 269.5 to 267.1 sigma.
- The same nine sources are detected. The largest flux change is 0.36 of its statistical error.
- Control: repeating the catalogue 43 run gave identical mosaic images, source fluxes and significances, and
  identical values in the per-window products compared. The differences above therefore come from the catalogue,
  not from run-to-run variation.
- The first catalogue 44 run stopped with a segmentation fault in `gti_attitude` (ARM64 build). The figures above
  are from a rerun. The cause is not known, and 200 repeats of the same call did not reproduce it.
- No new source lies within 25 degrees of the Crab.

## Limits

- This does not show that 11.3 is equivalent for the whole mission. Windows with VETO rollovers may differ, so
  a full-archive reprocessing should use 11.3.
- A native ARM64 build of 11.3 needs its source code, which should be requested from ISDC.

## Suggested text for the paper

> All results use OSA 11.2 and reference catalogue 43. OSA 11.3 was released during the preparation of this paper.
> Its only component version change is to the ISGRI dead-time tool, which gives identical output for all 104
> IBIS science windows tested here. The accompanying catalogue 44 changes the mosaic significance of
> XTE J1550-564 by 0.9 per cent, through additional masking of detector pixels for newly listed sources.
