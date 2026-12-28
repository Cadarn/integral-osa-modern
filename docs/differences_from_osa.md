# Differences from standard OSA

This page lists every change we make to OSA 11.2. We start from the source package on HEASARC,
`osa11.2-CentOS_7.8.2003_x86_64-src.tar.gz`, and check it against a fixed SHA-256 checksum. All changes are made by
[`docker/Dockerfile.native-arm64`](https://github.com/Cadarn/integral-osa-modern/blob/main/docker/Dockerfile.native-arm64).

We checked each reason below against the original source. In some cases that contradicts comments in the
Dockerfile or earlier project documents. This page is the correct one.

## Summary

| Change | Can it change science output? | Tested? |
| --- | --- | --- |
| [Build detection, C and C++ syntax](#changes-that-only-make-it-compile) | No | Compiled |
| [`-finit-local-zero`](#finit-local-zero) | **Yes**: one case found, in an optional fit method | No with/without comparison |
| [`-fmax-stack-var-size=32768`](#fmax-stack-var-size) | **Possibly, for the same reason** | No with/without comparison |
| [Other compiler settings](#other-compiler-settings) | Small rounding differences possible | Comparison pending |
| [Unset pointers, IBIS imaging](#patch-8-unset-pointers-in-ibis-imaging) | Prevents crashes. Not expected to change good results | Yes |
| [Unset pointers and arrays, other tools](#more-unset-pointers) | As above | Imaging run passed. **Spectra and light curves still being tested** |
| [`FilterImage` limits](#filterimage-limits) | No, with the default settings | By reading the source |
| [`ActiveScwArray`](#activescwarray) | **Yes, but only in a private mode that is off by default** | No |
| [`Status` reset](#status-reset) | No: the original already does this | By reading the source |
| [JEM-X calibration version](#calibration-index-edits) | **Yes, for JEM-X** | Documented, not measured |

"Comparison pending" means that it depends on the [matched OSA 11.2 runs](reproducing_the_paper.md), which are not
finished.

**To undo a change**, delete its `sed` command from the Dockerfile and rebuild. The sections below say where
undoing it stops the build or brings back a crash. To avoid all of them, use ISDC's own image, `integralsw/osa`.

## Compiler settings

The build uses Ubuntu 22.04 and GCC 11. ARM64 and x86_64 get the same settings:

| Language | Settings |
| --- | --- |
| Fortran | `-g -fdefault-integer-8 -Wcharacter-truncation -fallow-argument-mismatch -finit-local-zero -fmax-stack-var-size=32768` |
| C | `-g -O2 -fcommon` |
| C++ | `-g` |

`isdcmath` also uses `-O3` for Fortran. The IBIS Fortran and all C++ are not optimised, so any
speed difference in them does not come from vector instructions such as NEON, SVE or AVX-512. We do not know which
settings ISDC used for its own binaries.

### `-finit-local-zero` { #finit-local-zero }

**What it does.** Local numbers that the code never sets start as zero, instead of whatever was in memory. It does not
cover pointers or allocatable arrays, which is why the pointer fixes below are also needed.

**Why.** It guards against OSA code that uses local variables without setting them.

**Effect on science.** This changes behaviour, not just portability. Where OSA reads a variable it never set,
our build uses zero, and ISDC's build uses whatever is there. Zero is not always the right value, and the setting can
hide bugs. We have not compared builds with and without it, so we do not know whether any other product changes.

We found one case. The maximum-likelihood fit in `ii_lc_extract` and `ii_spectra_extract` tests a local variable,
`bkgres`, that it never sets. Zero there means "the background fit worked". So our build never reports a failed
background fit from this test, and standard OSA's answer is unpredictable. This fit is used only with `MethodFit=1`. The
default is 6.

**Undo.** Remove it from the Patch 2 `sed` command. The code still compiles.

### `-fmax-stack-var-size=32768` { #fmax-stack-var-size }

**What it does.** Local arrays with a fixed size above 32768 bytes go in static memory. **It does not move them to
the heap**, as earlier project documents said. It does not affect arrays whose size is set at run time. The compiler's
own limit is 65536 bytes, so in practice this moves only arrays between those two sizes.

**Why.** To use less stack. We have no test showing that it is needed.

**Effect on science.** A static array keeps its values from one call to the next. It is zeroed once, when the program
starts, not at every call. Code that forgets to clear such an array would see old values. We have not found
such a case, but we have not tested for one either.

**Undo.** Remove it from the same `sed` command.

### Other compiler settings

| Setting | What and why | Effect on science | Undo |
| --- | --- | --- | --- |
| `-fdefault-integer-8` on ARM64 | OSA's `configure` uses 64-bit Fortran integers only when it recognises x86_64. We add `aarch64` to that test in `configure`, so both processors use the same integer size. The Dockerfile makes the same edits to `configure.in`, but they match nothing there | None compared with x86_64. Without it, ARM64 would use a different integer size | Do not undo |
| `-fallow-argument-mismatch` | GCC 10 and later reject calls whose arguments differ in type or shape. This turns the errors into warnings. The ARM64 build gives 5 such warnings | None: the generated code is not changed | The build should fail without it |
| `-fcommon` | GCC 10 and later reject global variables defined in more than one C file. This restores the older rule | None | The link may fail |

## Changes that only make it compile

None of these changes a calculation. Undoing one either stops the build or, where stated, has no effect.

| Patch | Change | Reason |
| --- | --- | --- |
| 1 | Replace `config.guess` and `config.sub` | The originals do not recognise ARM64 |
| 3 | In `zpan_minimizing.f90`, replace `error_0` with `13` | See below |
| 4 | Add the types `uchar`, `uint`, `ulong` and `ushort` to `ISDCLimits.h` | Not otherwise defined in this build |
| 5 | Remove `inline` from the `dal3ibis_calib` functions | Since C99, `inline` alone does not create a function other files can link to |
| 6 | Remove `throw(...)` from a function in `ISDCmain.cxx` | Not allowed in C++17 |
| 7 | Add ARM64 to the list of little-endian processors in the bundled CFITSIO 3.02 | Otherwise CFITSIO's start-up check fails and FITS files cannot be read |
| 9 | Convert a value to `double` before `isnan()` in `j_cor_gain_get_osm.c` | `isnan()` expects a floating-point value. This one is an integer (`long`), so the test is never true and the change has no effect |
| 9 | Define `detid` once, in `spigti.c`, and declare it in the header | Avoids a duplicate definition. `-fcommon` alone would also do this |

**Patch 3** is not what we first said. `error_0` is not a label or a reserved word. It is the severity passed to a log
message in `E04UCF`, a placeholder for a commercial library routine. That routine only logs "Cannot call E04UCF" and
returns an error, so no result changes. The value 13 is OSA's `LOG_0`, so the error is
logged as an ordinary message. A better fix would use the value of OSA's `ERROR_0`, 1.

## Patch 8: unset pointers in IBIS imaging

**What changes.** We set pointers to "null" at the start of routines in `ii_pif`, `ii_map_rebin` and `ii_skyimage`.

**Why.** When these routines finish, they ask whether each pointer is in use and, if so, free its memory. In
Fortran, that question has no valid answer for a pointer that was never set. The program may then try to free a random
address and crash. This is undefined behaviour in the original source. A newer compiler
exposed it on both ARM64 and x86_64. It is not an effect of the ARM64 processor.

**Effect on science.** Not expected to change a run that finishes correctly.

**Undo.** Remove the `nullify` commands under Patch 8. The crashes may return.

### The 13 pointers we missed

Our first version missed 13 pointers in `ii_skyimage`: `groupShd`, `groupShdVar`, `groupShdEffi`, `Shd`, `ShdVar`,
`ShdEffi`, `Maskp`, `Rmask`, `Rmask1`, `Wei`, `SourceQualityFlag`, `xyMapList` and `xyScwList`. One of them,
`SourceQualityFlag`, crashed our x86_64 build every time. We repeated the imaging step on four Crab windows:

| Build | Before the fix | After the fix |
| --- | --- | --- |
| x86_64 | 24 of 24 crashed | 4 of 4 passed |
| ARM64 | 12 of 12 passed | 4 of 4 passed |

The ARM64 build had the same fault but did not crash. Its output was bitwise identical before and after the fix.

This shows two things. A run that passes does not prove the memory use is correct. And images built before the
fix, including `cadarn/osa:11-native-arm64` from September 2026, still contain the fault.

### Changes to `ii_skyimage` behaviour

#### `ActiveScwArray = 1` commented out { #activescwarray }

**What it does.** `ii_skyimage` has a private option, `OneScwMode`, that processes only some of the science windows. At
the mosaic step, the original then marks *every* window as good, so that all are added. Its own comment warns that
"some problems in Scw may not be detected". With our edit, only windows that were opened and checked are added.

**Effect on science.** None in a normal run: `OneScwMode` is 0 by default, so the line is never reached. If you
turn the option on through the program's hidden parameter file, our mosaic contains only the selected windows,
and standard OSA's contains all of them.

**Why.** It was added while investigating a mosaic crash. Because normal runs never reach the line, it cannot have
fixed that crash.

**Evidence.** Source reading only. We have not run the private mode.

**Undo.** Remove `s/ActiveScwArray = 1/!ActiveScwArray = 1/g`. We recommend doing so in a future version, to match
standard OSA.

#### `Status` reset after a bad window { #status-reset }

**What it does.** If a window's image cannot be read, `ii_skyimage` logs "Will not be treated" and leaves the window
out of the mosaic. Our edit then sets `Status` to `ISDC_OK`, so that the run continues.

**Effect on science.** None. The logging routine already sets `Status` to the value it is given, here 0, which is
`ISDC_OK`. Our line repeats it. The skipping itself is standard OSA behaviour.

**Take care with both versions.** A run can finish normally with fewer windows than you asked for. Search the log
for "Uncorrect Scw". The mosaic's exposure leaves out the skipped window, but some header totals, such as `TELAPSE`,
still include it.

**Evidence.** Source reading of `MESSAGE` in `ii_skyimage_use.f90`.

**Undo.** Remove the `sed` command that adds `Status = ISDC_OK`. Nothing should change.

#### `FilterImage` limits { #filterimage-limits }

**What it does.** Six tests in `ii_skyimage_atti.f90` read the array `FilterImage` at a calculated position. We
first check that the position is inside the array. If not, the pixel is skipped.

**Why.** The mosaic of revolution 0060 crashed on ARM64 at the first of these tests (line 2515). Each test has the form
"direction 0 and `FilterImage(i,j)`, or direction 1 and `FilterImage(in,jn)`". OSA uses direction 1 (`ImaCarte = 1`).
There, `(in,jn)` has already been checked, but `(i,j)` is a position in the mosaic, which is larger than the array. Fortran
may read both values even though it needs only one, and reading `FilterImage(i,j)` then goes outside the array.

**Effect on science.** None with the default direction: the value read from outside the array is not used, so the fault
could only cause a crash. With direction 0, which OSA does not use, pixels outside the array are now skipped.

**Evidence.** Source reading and the crash location. The build checks that all six places were changed.

**Undo.** Remove the `python3 -c` command in Patch 8. The crash may return.

#### `filltab` changed from an array to a single number

**What it does.** Removes a large work array from `ii_skyimage_atti.f90`.

**Effect on science.** None. The array was set to zero and never used: the only line that read it is commented out in
the original.

**Why.** We first said that it overflowed the stack and caused the mosaic crash. The evidence does not support that. The
recorded crashes were at line 2515, the `FilterImage` fault above, and this compiler puts arrays of this kind on the
heap by default. The change only saves memory.

**Undo.** Remove the `filltab` `sed` command.

## Patch 10: more unset pointers and arrays { #more-unset-pointers }

!!! warning "Spectra and light curves are still being tested"
    A full IBIS imaging run on the four Crab windows now finishes without a crash on both ARM64 and x86_64. It uses
    `ii_pif` and `gti_attitude`. The ARM64 mosaics and source lists are bitwise identical to those made before these fixes.
    That run does not use `ii_lc_extract` or `ii_spectra_extract`. Treat IBIS spectra and light curves with extra care.

| Program | What we now set at the start |
| --- | --- |
| `ii_lc_extract` | `Maskp`, `Shd`, `ShdEffi`, `ShdVar` |
| `ii_spectra_extract` | `BkgBins`, `RaX`, `DecX`, `RaZ`, `DecZ`, `Maskp`, `Shd`, `ShdEffi`, `ShdVar`, `groupShd`, `groupShdEffi`, `groupShdVar` |
| `ii_pif` | `RaX_p`, `DecX_p`, `RaZ_p`, `DecZ_p`, `time_p`, `tstart_p`, `tstop_p`, `num_gti_p`, `swg_pointer_p` |
| `gti_attitude` | The arrays `firstGti` and `afterLastGti` |

**Why.** The three `ii_` programs have the same fault as Patch 8. In `gti_attitude`, a pointing with no good time intervals
leaves its entries in both arrays unset. The program then uses their difference as the number of intervals to
write.

**Effect on science.** The pointer fixes should not change a run that finishes correctly. In `gti_attitude`, the
number written for such a pointing is now 0. Before, it was unpredictable.

**Undo.** Remove the Patch 10 block.

### An unexplained crash

`gti_attitude` crashed once on ARM64. We repeated the same call 200 times and it did not crash again. **The cause
is unknown.** The unset arrays above are one possible explanation, but we have not shown that they caused it.
If you see this crash, please
[report it](https://github.com/Cadarn/integral-osa-modern/issues) with the log and the science window list.

## Calibration index edits

Building the image does not change any calibration file. Two things outside the build do:

- **JEM-X instrument model.** Some copies of `ic_master_file.fits` used in this project have `JMX1_IMOD_GRP` and
  `JMX2_IMOD_GRP` set to 25 for every alias. The original has 27 for the default alias, `OSA`, and for three others. The file
  was edited in place. This can change JEM-X results. We have not measured by how much.
- **Removed index entries.** `integral data download` deletes entries for files you do not have, or whose index
  names a file you do not have, also in place and without a backup. This does not change which version is used for the files that remain.

[Calibration](calibration.md) explains how to check for these and how to undo them.

## Programs that are missing

We build without CERN ROOT, and use Ubuntu's `readline` and FFTW libraries instead of the bundled ones. Our image has 170
programs, and ISDC's 11.2 image has 213. Missing are the programs that need ROOT, and:

`gensky`, `ii_light`, `ii_phase`, `ir_sge_qsub.sh`, `ir_task_mngr`, `isdc_config`, `isdc_init_env.csh`,
`isdc_init_env.sh`, `isdc_setup_env.sh`, `isdcroot`, `memprobe`, `mimosa`, `minitoy`, `param_gui`, `spiaddobs`,
`spimodfit`

The image does not contain HEASoft. The FFTW version may cause small rounding differences in SPI results.

## OSA 11.3

ISDC has published an OSA 11.3 image. We found no source code for it, so this project stays at 11.2. Only
`ibis_isgr_deadtime` has a new version number. The old and new versions gave identical values for the 104 science
windows we tried, but may differ for windows where the anti-coincidence counters roll over. Reference catalogue
44 can also change IBIS results, so always state the catalogue version.
