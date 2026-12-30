"""
Analysis execution and benchmarking helpers for INTEGRAL instruments (IBIS, JEM-X, SPI).
"""

import re
import shutil
import sys
import time
from pathlib import Path
from typing import NoReturn

import typer
from rich.console import Console
from rich.panel import Panel
from rich.prompt import Confirm, Prompt

from integral.core.config import config
from integral.core.docker import ContainerCalibration, container_calibration, run_container
from integral.core.scw import validate_scws_have_data
from integral.instruments.common import (
    IBIS_DEFAULT_TIME_STEP,
    IBIS_TIME_STEP_LIMITS,
    JEMX_TIME_STEP_LIMITS,
    parse_energy_bands,
    parse_jemx_energy_channels,
    validate_time_step,
)
from integral.instruments.common import resolve_scw_ids as _resolve_scw_ids
from integral.instruments.jemx_channels import NOMINAL_KEV, channels_to_kev, describe_channels

# Levels accepted by each OSA script, from its .par file.
IBIS_LEVELS = (
    "COR",
    "GTI",
    "DEAD",
    "BIN_I",
    "BKG_I",
    "CAT_I",
    "IMA",
    "IMA2",
    "BIN_S",
    "CAT_S",
    "SPE",
    "LCR",
    "COMP",
    "CLEAN",
)
JEMX_LEVELS = (
    "COR",
    "GTI",
    "DEAD",
    "CAT_I",
    "BIN_I",
    "IMA",
    "SPE",
    "LCR",
    "BIN_S",
    "BIN_T",
    "IMA2",
)
OMC_LEVELS = ("COR", "GTI", "IMA", "IMA2")
SPI_LEVELS = ("POINT", "BKG", "SPIROS")

console = Console()
analysis_app = typer.Typer(help="Run INTEGRAL scientific reduction pipelines and benchmarks")


def _fail(message: str) -> NoReturn:
    """Print an error and stop the command with exit code 1."""
    console.print(f"[bold red]Error: {message}[/bold red]")
    raise typer.Exit(code=1)


def _warn_if_correction_skipped(start_level: str, obs_dir: Path, clean: bool) -> None:
    """Warn when a run on raw data starts after COR, because OSA then skips it silently."""
    if start_level != "COR" and (clean or not obs_dir.exists()):
        console.print(
            f"[bold yellow]Warning: startLevel={start_level} on a new observation group skips the "
            "energy correction (COR) and every other level before it. Fluxes will be wrong. "
            "Use --start-level COR for raw data.[/bold yellow]"
        )


def _check_level(option: str, value: str, allowed: tuple[str, ...]) -> str:
    """Return an analysis level in upper case, or stop if the OSA script does not have it."""
    level = value.upper()
    if level not in allowed:
        _fail(
            f"{option} {value} is not a level of this pipeline. Choose from {', '.join(allowed)}."
        )
    return level


def _observation_dir(workdir: Path, og_name: str) -> Path:
    """Return the observation group directory; the name must be one plain path component."""
    if not re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9._-]*", og_name):
        _fail(f"Invalid observation group name '{og_name}'. Use letters, digits, '_', '-' and '.'.")
    return workdir / "obs" / og_name


def _select_scws(scw_input: str, instrument: str) -> list[str]:
    """Resolve the ScW input to windows that have data for the instrument, or stop."""
    try:
        requested = _resolve_scw_ids(scw_input, instrument)
    except ValueError as err:
        _fail(f"Cannot read Science Window input '{scw_input}': {err}")

    # Windows without event data make the OSA tools fail, e.g. ii_skyimage segfaults on them.
    scws, dropped = validate_scws_have_data(requested, config.rep_base_prod, instrument=instrument)
    if dropped:
        console.print(
            Panel(
                f"[yellow]Notice: Filtered out {len(dropped)} missing or empty Science Window(s) without {instrument} data:[/yellow]\n"
                f"[dim]{', '.join(dropped[:8])}{'...' if len(dropped) > 8 else ''}[/dim]",
                title="Data Integrity Guard",
            )
        )
    if not scws:
        _fail(f"No Science Windows with {instrument} data found for '{scw_input}'.")
    return scws


def _confirm_and_prepare(
    workdir: Path,
    obs_dir: Path,
    scws: list[str],
    *,
    clean: bool,
    interactive: bool,
    always_ask: bool,
) -> None:
    """Ask for confirmation, then clear old results and write scw.list.

    Call this only after every input has been validated: it is the first step that changes files.
    """
    replaces_results = clean and obs_dir.exists()
    if replaces_results:
        console.print(f"[yellow]Existing results in {obs_dir} will be deleted.[/yellow]")
    ask = interactive and (always_ask or replaces_results)
    if ask and not Confirm.ask("Proceed with pipeline execution?", default=True):
        console.print("[yellow]Analysis cancelled by user. Nothing was changed.[/yellow]")
        raise typer.Exit(code=0)

    if replaces_results:
        shutil.rmtree(obs_dir)
    workdir.mkdir(parents=True, exist_ok=True)
    # og_create looks windows up by their archive directory name, which ends in .001
    names = [f"{s}.001" if len(s) == 12 else s for s in scws]
    (workdir / "scw.list").write_text("\n".join(names) + "\n")


def _container_calibration(image: str) -> ContainerCalibration:
    """Find the calibration a run will use, or stop if there is none."""
    try:
        calibration = container_calibration(image)
    except RuntimeError as err:
        _fail(str(err))
    master = config.current_ic / "idx" / "ic" / "ic_master_file.fits"
    if not calibration.label and not master.is_file():
        _fail(f"{master} not found. Download the calibration with `integral data download`.")
    console.print(f"[dim]Calibration: {calibration.description}[/dim]")
    return calibration


def _shell_setup(calibration: ContainerCalibration) -> str:
    """Shell lines that set up OSA in the container, common to all instruments.

    COMMONSCRIPT=1 is what makes the OSA scripts non-interactive. Without it they ask for
    parameters or try to open a window.
    """
    return f"""
    [ -f /init.sh ] && source /init.sh 2>/dev/null || true
    [ -f /opt/osa/bin/isdc_init_env.sh ] && source /opt/osa/bin/isdc_init_env.sh 2>/dev/null || true

    export ISDC_ENV=/opt/osa
    export REP_BASE_PROD=/data
    export CURRENT_IC={calibration.root}
    export CFITSIO_INCLUDE_FILES=/opt/osa/templates
    export ISDC_REF_CAT="{calibration.path(config.ref_catalog)}"
    export ISDC_OMC_CAT="{calibration.path(config.omc_catalog)}"
    export HOME=/home/integral
    export PFILES="/home/integral/pfiles;/opt/osa/pfiles"
    mkdir -pv /home/integral/pfiles

    export COMMONSCRIPT=1
    export COMMONLOGFILE=+/home/integral/commonlog.txt
    export DISPLAY=""

    cd /home/integral
"""


def _prompt_for_scws() -> str:
    """Interactively prompt user for Science Window selection if missing."""
    scw_dir = config.rep_base_prod / "scw"
    avail_revs: list[str] = []
    if scw_dir.exists():
        avail_revs = sorted(
            [
                d.name
                for d in scw_dir.iterdir()
                if d.is_dir() and len(d.name) == 4 and d.name.isdigit()
            ]
        )

    console.print("\n[bold cyan]─── Science Window Selection ───[/bold cyan]")
    if avail_revs:
        console.print(
            f"Available local revolutions: [green]{', '.join(avail_revs[:10])}{'...' if len(avail_revs) > 10 else ''}[/green]"
        )

    default_choice = f"rev:{avail_revs[0]}:5" if avail_revs else "rev:0060:5"
    return Prompt.ask(
        "Enter ScW ID, comma-separated list, or revolution spec (e.g. 'rev:0060:5')",
        default=default_choice,
    )


def _prompt_for_energy_bands(default_preset: str = "18-60") -> str:
    """Interactively prompt for energy bands with validation."""
    console.print("\n[bold cyan]─── Energy Band Selection ───[/bold cyan]")
    console.print("Presets:")
    console.print("  [cyan]1[/cyan]: Standard 18-60 keV (Single band)")
    console.print("  [cyan]2[/cyan]: Hard X-ray 20-40, 40-100 keV (Two contiguous bands)")
    console.print("  [cyan]3[/cyan]: Broadband 20-100 keV (Single band)")
    console.print("  [cyan]4[/cyan]: Custom band definition")

    preset = Prompt.ask(
        "Choose preset or enter custom band", default="1", choices=["1", "2", "3", "4"]
    )
    if preset == "1":
        return "18-60"
    elif preset == "2":
        return "20-40, 40-100"
    elif preset == "3":
        return "20-100"
    else:
        while True:
            custom = Prompt.ask("Enter energy bands (e.g. '20-40, 40-100')", default=default_preset)
            try:
                parse_energy_bands(custom)
                return custom
            except ValueError as e:
                console.print(f"[bold red]Invalid energy bands: {e}[/bold red]")


def _prompt_for_products() -> tuple[str, bool]:
    """Interactively ask which processing products/levels are desired."""
    console.print("\n[bold cyan]─── Processing Products ───[/bold cyan]")
    console.print("  [cyan]1[/cyan]: Single Pointing Sky Images + Mosaic (IMA2) [Recommended]")
    console.print("  [cyan]2[/cyan]: Single Pointing Sky Images only (IMA)")
    console.print("  [cyan]3[/cyan]: Full Pipeline up to Spectra extraction (SPE)")
    console.print("  [cyan]4[/cyan]: Full Pipeline up to Lightcurves (LCR)")

    choice = Prompt.ask("Select pipeline level", default="1", choices=["1", "2", "3", "4"])
    if choice == "1":
        return "IMA2", True
    elif choice == "2":
        return "IMA", False
    elif choice == "3":
        return "SPE", True
    else:
        return "LCR", True


@analysis_app.command("ibis")
def run_ibis(
    scw_input: str = typer.Argument(
        None,
        help="Science Window ID (e.g. 006000010010), comma-separated list, revolution (e.g. 'rev:0060' or 'rev:0060:5'), or path to scw.list. If omitted in interactive mode, prompts for input.",
    ),
    energy_bands: str = typer.Option(
        None,
        "--bands",
        "-b",
        help="Energy band specification in keV: e.g. '18-60' or '20-40, 40-100' (multiple non-overlapping contiguous bands supported). Overrides --e-min/--e-max.",
    ),
    e_min: str = typer.Option(
        "18", "--e-min", help="Minimum energy in keV (used if --bands is not set, default: 18)"
    ),
    e_max: str = typer.Option(
        "60", "--e-max", help="Maximum energy in keV (used if --bands is not set, default: 60)"
    ),
    start_level: str = typer.Option(
        "COR",
        "--start-level",
        help="Pipeline start level (COR, GTI, DEAD, BIN_I, CAT_I, IMA). Only start after COR to "
        "continue an observation group that already has corrected events.",
    ),
    end_level_opt: str | None = typer.Option(
        None, "--end-level", help="Pipeline end level override (IMA, IMA2, SPE, LCR)"
    ),
    image: str | None = typer.Option(
        None, "--image", "-i", help="Docker image to run (default: config.docker_image)"
    ),
    workdir: Path = typer.Option(
        Path.cwd() / "work", "--workdir", "-w", help="Working directory for analysis"
    ),
    og_name: str = typer.Option(
        "obs_ibis",
        "--og",
        "-o",
        help="Observation group name (outputs written to work/obs/<og_name>)",
    ),
    isgri: bool = typer.Option(
        True, "--isgri/--no-isgri", help="Enable ISGRI detector analysis (default: enabled)"
    ),
    picsit: bool = typer.Option(
        False, "--picsit/--no-picsit", help="Enable PiCSIT detector analysis (default: disabled)"
    ),
    compton: bool = typer.Option(
        False,
        "--compton/--no-compton",
        help="Enable Compton coincidence analysis (default: disabled)",
    ),
    clean_mode: int = typer.Option(
        1,
        "--clean-mode",
        help="Ghost cleaning mode for deconvolution (OBS1_CleanMode: 0=None, 1=Standard/Ghost cleaning)",
    ),
    bright_threshold: float = typer.Option(
        0.0001,
        "--bright-threshold",
        help="Bright PIF threshold for background calculation (brPifThreshold)",
    ),
    time_step: float = typer.Option(
        IBIS_DEFAULT_TIME_STEP,
        "--time-step",
        help="Light-curve time bin in seconds (ILCR_delta_t, 0.1 to 10000, OSA default: 100)",
    ),
    timing_mode: str = typer.Option(
        "standard",
        "--timing-mode",
        hidden=True,
        help="Only 'standard' is supported. The former 'pif' mode never worked.",
    ),
    mosaic: bool = typer.Option(
        True, "--mosaic/--no-mosaic", help="Run multi-ScW mosaicing stage (IMA2)"
    ),
    clean: bool = typer.Option(
        True, "--clean/--no-clean", help="Clean prior observation group directory before run"
    ),
    ic_alias: str = typer.Option(
        "OSA",
        "--ic-alias",
        help="Instrument calibration alias name in ic_master_file (default: OSA)",
    ),
    yes: bool = typer.Option(
        False, "--yes", "-y", help="Non-interactive mode: accept all defaults and skip confirmation"
    ),
):
    """Run IBIS/ISGRI science analysis pipeline (imaging & mosaicing) with interactive wizard or direct CLI flags."""
    is_interactive = sys.stdin.isatty() and not yes

    # 1. Resolve ScW input (interactive prompt if omitted)
    if not scw_input:
        if is_interactive:
            scw_input = _prompt_for_scws()
        else:
            _fail("Missing required argument 'SCW_INPUT'.")

    # 2. Resolve Energy Bands
    if not energy_bands:
        if is_interactive and e_min == "18" and e_max == "60":
            energy_bands = _prompt_for_energy_bands()
        else:
            energy_bands = f"{e_min}-{e_max}"
    try:
        min_bands, max_bands, num_bands = parse_energy_bands(energy_bands)
    except ValueError as err:
        _fail(str(err))

    # 3. Resolve analysis levels
    start_level = _check_level("--start-level", start_level, IBIS_LEVELS)
    if end_level_opt:
        end_level = _check_level("--end-level", end_level_opt, IBIS_LEVELS)
    elif is_interactive and not mosaic:
        chosen_level, is_mosaic = _prompt_for_products()
        end_level = chosen_level
        mosaic = is_mosaic
    else:
        end_level = "IMA2" if mosaic else "IMA"

    if is_interactive and end_level == "LCR":
        time_step = float(
            Prompt.ask("Light-curve time bin in seconds (0.1 to 10000)", default=str(time_step))
        )

    if timing_mode != "standard":
        _fail(
            f"--timing-mode {timing_mode} is not supported. OSA light curves have a minimum bin of "
            "0.1 s, so sub-0.1 s pulsar timing needs event-level tools outside this command."
        )
    try:
        validate_time_step(time_step, IBIS_TIME_STEP_LIMITS)
    except ValueError as err:
        _fail(str(err))

    obs_dir = _observation_dir(workdir, og_name)
    scws = _select_scws(scw_input, "IBIS")

    if end_level == "IMA2" and len(scws) <= 1:
        end_level = "IMA"

    target_image = image or config.docker_image
    calibration = _container_calibration(target_image)

    band_desc = f"{num_bands} band(s): " + ", ".join(
        f"{lo}-{hi} keV" for lo, hi in zip(min_bands.split(), max_bands.split())
    )
    detectors = []

    if isgri:
        detectors.append("ISGRI")
    if picsit:
        detectors.append("PiCSIT")
    if compton:
        detectors.append("Compton")
    det_desc = ", ".join(detectors) if detectors else "None"

    timing_info = (
        f"\n• Timing (LCR):    [cyan]{time_step:g} s bins[/cyan]" if end_level == "LCR" else ""
    )

    setup_panel = Panel(
        f"[bold green]IBIS Science Reduction Setup[/bold green]\n\n"
        f"• ScW Count:       [cyan]{len(scws)} Science Windows[/cyan] ({scws[0]} ... {scws[-1]})\n"
        f"• Detectors:       [cyan]{det_desc}[/cyan]\n"
        f"• Energy Bands:    [cyan]{band_desc}[/cyan]\n"
        f"• Analysis Level:  [cyan]startLevel={start_level} -> endLevel={end_level}[/cyan]{timing_info}\n"
        f"• Mosaicing (IMA2):[cyan]{'Enabled' if end_level == 'IMA2' else 'Single Pointing (IMA)'}[/cyan]\n"
        f"• Output Directory:[cyan]{obs_dir}[/cyan]\n"
        f"• Workdir:         [cyan]{workdir}[/cyan]\n"
        f"• Data Archive:    [cyan]{config.rep_base_prod}[/cyan]\n"
        f"• Docker Image:    [cyan]{target_image}[/cyan]",
        title="Analysis Plan",
    )
    console.print(setup_panel)

    _warn_if_correction_skipped(start_level, obs_dir, clean)
    _confirm_and_prepare(
        workdir, obs_dir, scws, clean=clean, interactive=is_interactive, always_ask=True
    )

    disable_isgri_str = "no" if isgri else "yes"
    disable_picsit_str = "no" if picsit else "yes"
    disable_compton_str = "no" if compton else "yes"

    bash_pipeline = f"""
    set -e
    ulimit -s unlimited || true
    {_shell_setup(calibration)}

    echo "=== 1. Initialising Observation Group ({og_name}) ==="
    og_create idxSwg="scw.list" \
              instrument="IBIS" \
              ogid="{og_name}" \
              baseDir="./" \
              obsDir="obs"

    echo "=== 2. Running ibis_science_analysis ({det_desc}, {band_desc}, endLevel={end_level}) ==="
    cd obs/{og_name}

    ibis_science_analysis \
        startLevel="{start_level}" \
        endLevel="{end_level}" \
        IBIS_II_ChanNum={num_bands} \
        IBIS_II_E_band_min="{min_bands}" \
        IBIS_II_E_band_max="{max_bands}" \
        ILCR_delta_t={time_step} \
        SWITCH_disableIsgri="{disable_isgri_str}" \
        SWITCH_disablePICsIT="{disable_picsit_str}" \
        SWITCH_disableCompton="{disable_compton_str}" \
        OBS1_CleanMode={clean_mode} \
        brPifThreshold={bright_threshold} \
        CAT_refCat="{calibration.path(config.ref_catalog)}[ISGRI_FLAG>0]" \
        brSrcDOL="{calibration.path(config.ref_catalog)}[ISGRI_FLAG2==5&&ISGR_FLUX_1>100]" \
        IC_Group="{calibration.master}[1]" \
        IC_Alias="{ic_alias}"


    # Copy commonlog to observation group directory for archiving
    cp -v /home/integral/commonlog.txt /home/integral/obs/{og_name}/{og_name}_run.log 2>/dev/null || true
    """

    start_time = time.perf_counter()
    try:
        run_container(command=bash_pipeline, workdir=workdir, image=target_image)
        elapsed_sec = time.perf_counter() - start_time

        console.print(
            f"[bold green]✓ Pipeline completed in {elapsed_sec:.2f}s ({elapsed_sec / len(scws):.2f}s per ScW)[/bold green]"
        )

        fits_files = list(obs_dir.glob("**/*.fits"))
        console.print(
            f"[cyan]Generated {len(fits_files)} FITS science products in {obs_dir}[/cyan]"
        )
    except Exception as e:
        elapsed_sec = time.perf_counter() - start_time
        console.print(f"[bold red]Pipeline stopped after {elapsed_sec:.2f}s: {e}[/bold red]")
        raise typer.Exit(code=1)


@analysis_app.command("jemx")
def run_jemx(
    scw_input: str = typer.Argument(
        ...,
        help="Science Window ID (e.g. 006000010010), comma-separated list, or revolution (e.g. 'rev:0060:5')",
    ),
    jemx_unit: int = typer.Option(1, "--unit", "-u", help="JEM-X unit number (1 or 2, default: 1)"),
    energy_bands: str | None = typer.Option(
        None,
        "--bands",
        "-b",
        help="Energy band specification in keV: e.g. '3-10', '10-25', or '3-10, 10-25'. Converted to the nearest JEM-X channels; the exact range is shown before the run.",
    ),
    time_step: float = typer.Option(
        4.0,
        "--time-step",
        help="Lightcurve time bin size in seconds (LCR_timeStep, default: 4.0s)",
    ),
    start_level: str = typer.Option(
        "COR", "--start-level", help="Start level (COR, DEAD, BIN_I, IMA, IMA2)"
    ),
    end_level: str = typer.Option("IMA2", "--end-level", help="End level (IMA, IMA2, SPE, LCR)"),
    image: str | None = typer.Option(None, "--image", "-i", help="Docker image to run"),
    workdir: Path = typer.Option(
        Path.cwd() / "work", "--workdir", "-w", help="Working directory for analysis"
    ),
    og_name: str = typer.Option("obs_jemx", "--og", "-o", help="Observation group name"),
    clean: bool = typer.Option(
        True, "--clean/--no-clean", help="Clean prior observation group directory before run"
    ),
    ic_alias: str = typer.Option(
        "OSA",
        "--ic-alias",
        help="Instrument calibration alias name in ic_master_file (default: OSA)",
    ),
    yes: bool = typer.Option(
        False, "--yes", "-y", help="Do not ask before replacing existing results"
    ),
):
    """Run JEM-X science analysis pipeline (j_science_analysis) with native ARM64 container."""
    try:
        validate_time_step(time_step, JEMX_TIME_STEP_LIMITS)
    except ValueError as err:
        _fail(str(err))

    if jemx_unit not in (1, 2):
        _fail(f"--unit must be 1 or 2, not {jemx_unit}.")
    start_level = _check_level("--start-level", start_level, JEMX_LEVELS)
    end_level = _check_level("--end-level", end_level, JEMX_LEVELS)

    # Resolve JEM-X energy channels
    if energy_bands:
        try:
            chan_low, chan_high, num_chan_bins = parse_jemx_energy_channels(energy_bands)
        except ValueError as err:
            _fail(str(err))
    else:
        # Standard default 4-channel binning across 3-35 keV
        chan_low = "46 83 129 160"
        chan_high = "82 128 159 223"
        num_chan_bins = 4

    energy_desc = describe_channels(chan_low, chan_high)
    e_lowest = channels_to_kev(int(chan_low.split()[0]), int(chan_high.split()[0]))[0]
    e_highest = channels_to_kev(int(chan_low.split()[-1]), int(chan_high.split()[-1]))[1]
    if e_lowest < NOMINAL_KEV[0] - 0.05 or e_highest > NOMINAL_KEV[1]:
        console.print(
            f"[yellow]Warning: {e_lowest:.2f}-{e_highest:.2f} keV goes beyond the nominal JEM-X "
            f"range of {NOMINAL_KEV[0]:g}-{NOMINAL_KEV[1]:g} keV.[/yellow]"
        )

    obs_dir = _observation_dir(workdir, og_name)
    scws = _select_scws(scw_input, f"JEMX{jemx_unit}")

    target_image = image or config.docker_image
    calibration = _container_calibration(target_image)

    console.print(
        Panel(
            f"[bold green]Starting JEM-X {jemx_unit} Science Reduction[/bold green]\n\n"
            f"• ScW Count:       [cyan]{len(scws)} Science Windows[/cyan]\n"
            f"• Instrument:      [cyan]JEM-X {jemx_unit}[/cyan]\n"
            f"• Energy Range:    [cyan]{energy_desc}[/cyan]\n"
            f"• Time Step (LCR): [cyan]{time_step}s[/cyan]\n"
            f"• Analysis Level:  [cyan]startLevel={start_level} -> endLevel={end_level}[/cyan]\n"
            f"• Workdir:         [cyan]{workdir}[/cyan]\n"
            f"• Docker Image:    [cyan]{target_image}[/cyan]",
            title="Analysis Setup",
        )
    )

    _warn_if_correction_skipped(start_level, obs_dir, clean)
    _confirm_and_prepare(
        workdir,
        obs_dir,
        scws,
        clean=clean,
        interactive=sys.stdin.isatty() and not yes,
        always_ask=False,
    )

    inst_name = f"JMX{jemx_unit}"
    bash_pipeline = f"""
    set -e
    ulimit -s unlimited || true
    {_shell_setup(calibration)}

    echo "=== 1. Initialising Observation Group ({og_name}) ==="
    og_create idxSwg="scw.list" \
              instrument="{inst_name}" \
              ogid="{og_name}" \
              baseDir="./" \
              obsDir="obs"

    echo "=== 2. Running jemx_science_analysis ({inst_name}) ==="
    cd obs/{og_name}
    jemx_science_analysis \
        ogDOL="og_jmx{jemx_unit}.fits[1]" \
        jemxNum="{jemx_unit}" \
        startLevel="{start_level}" \
        endLevel="{end_level}" \
        nChanBins={num_chan_bins} \
        chanLow="{chan_low}" \
        chanHigh="{chan_high}" \
        CAT_I_usrCat="" \
        LCR_timeStep={time_step} \
        IC_Group="{calibration.master}[1]" \
        IC_Alias="{ic_alias}"

    # Copy commonlog to observation group directory for archiving
    cp -v /home/integral/commonlog.txt /home/integral/obs/{og_name}/{og_name}_run.log 2>/dev/null || true
    """

    start_time = time.perf_counter()
    try:
        run_container(command=bash_pipeline, workdir=workdir, image=target_image)
        elapsed_sec = time.perf_counter() - start_time
        console.print(
            f"[bold green]✓ JEM-X pipeline completed in {elapsed_sec:.2f}s ({elapsed_sec / len(scws):.2f}s per ScW)[/bold green]"
        )
    except Exception as e:
        elapsed_sec = time.perf_counter() - start_time
        console.print(f"[bold red]JEM-X pipeline stopped after {elapsed_sec:.2f}s: {e}[/bold red]")
        raise typer.Exit(code=1)


@analysis_app.command("omc")
def run_omc(
    scw_input: str = typer.Argument(
        ...,
        help="Science Window ID (e.g. 006000010010), comma-separated list, or revolution (e.g. 'rev:0060:5')",
    ),
    start_level: str = typer.Option(
        "COR", "--start-level", help="Start level (COR, GTI, IMA, IMA2)"
    ),
    end_level: str = typer.Option("IMA", "--end-level", help="End level (COR, GTI, IMA, IMA2)"),
    image: str | None = typer.Option(None, "--image", "-i", help="Docker image to run"),
    workdir: Path = typer.Option(
        Path.cwd() / "work", "--workdir", "-w", help="Working directory for analysis"
    ),
    og_name: str = typer.Option("obs_omc", "--og", "-o", help="Observation group name"),
    clean: bool = typer.Option(
        True, "--clean/--no-clean", help="Clean prior observation group directory before run"
    ),
    ic_alias: str = typer.Option(
        "OSA",
        "--ic-alias",
        help="Instrument calibration alias name in ic_master_file (default: OSA)",
    ),
    yes: bool = typer.Option(
        False, "--yes", "-y", help="Do not ask before replacing existing results"
    ),
):
    """Run OMC science analysis pipeline (omc_science_analysis) with native ARM64 container."""
    start_level = _check_level("--start-level", start_level, OMC_LEVELS)
    end_level = _check_level("--end-level", end_level, OMC_LEVELS)
    obs_dir = _observation_dir(workdir, og_name)
    scws = _select_scws(scw_input, "OMC")

    target_image = image or config.docker_image
    calibration = _container_calibration(target_image)
    _confirm_and_prepare(
        workdir,
        obs_dir,
        scws,
        clean=clean,
        interactive=sys.stdin.isatty() and not yes,
        always_ask=False,
    )

    bash_pipeline = f"""
    set -e
    {_shell_setup(calibration)}

    echo "=== 1. Initialising Observation Group ({og_name}) ==="
    og_create idxSwg="scw.list" \
              instrument="OMC" \
              ogid="{og_name}" \
              baseDir="./" \
              obsDir="obs"

    echo "=== 2. Running omc_science_analysis ==="
    cd obs/{og_name}
    omc_science_analysis \
        startLevel="{start_level}" \
        endLevel="{end_level}" \
        IC_Group="{calibration.master}[1]" \
        IC_Alias="{ic_alias}"

    # Copy commonlog to observation group directory for archiving
    cp -v /home/integral/commonlog.txt /home/integral/obs/{og_name}/{og_name}_run.log 2>/dev/null || true
    """

    start_time = time.perf_counter()
    try:
        run_container(command=bash_pipeline, workdir=workdir, image=target_image)
        elapsed_sec = time.perf_counter() - start_time
        console.print(
            f"[bold green]✓ OMC pipeline completed in {elapsed_sec:.2f}s ({elapsed_sec / len(scws):.2f}s per ScW)[/bold green]"
        )
    except Exception as e:
        elapsed_sec = time.perf_counter() - start_time
        console.print(f"[bold red]OMC pipeline stopped after {elapsed_sec:.2f}s: {e}[/bold red]")
        raise typer.Exit(code=1)


@analysis_app.command("spi")
def run_spi(
    scw_input: str = typer.Argument(
        ...,
        help="Science Window ID (e.g. 006000010010), comma-separated list, or revolution (e.g. 'rev:0060:5')",
    ),
    end_level: str = typer.Option(
        "SPIROS",
        "--end-level",
        help="Last step to run: POINT (pointing definition), BKG (plus energy binning and "
        "background) or SPIROS (plus source catalogue and image deconvolution)",
    ),
    image: str | None = typer.Option(None, "--image", "-i", help="Docker image to run"),
    workdir: Path = typer.Option(
        Path.cwd() / "work", "--workdir", "-w", help="Working directory for analysis"
    ),
    og_name: str = typer.Option("obs_spi", "--og", "-o", help="Observation group name"),
    clean: bool = typer.Option(
        True, "--clean/--no-clean", help="Clean prior observation group directory before run"
    ),
    ic_alias: str = typer.Option(
        "OSA",
        "--ic-alias",
        help="Instrument calibration alias name in ic_master_file (default: OSA)",
    ),
    yes: bool = typer.Option(
        False, "--yes", "-y", help="Do not ask before replacing existing results"
    ),
):
    """Run SPI science analysis pipeline (spi_science_analysis) with native ARM64 container."""
    if end_level.upper() == "SPIMODFIT":
        _fail("SPIMODFIT is not built in the OSA images. Use --end-level SPIROS.")
    end_level = _check_level("--end-level", end_level, SPI_LEVELS)
    # spi_science_analysis has no levels; its steps are switched on one by one, without gaps.
    run_to_bkg = "yes" if end_level in ("BKG", "SPIROS") else "no"
    run_to_spiros = "yes" if end_level == "SPIROS" else "no"
    obs_dir = _observation_dir(workdir, og_name)
    scws = _select_scws(scw_input, "SPI")

    target_image = image or config.docker_image
    calibration = _container_calibration(target_image)
    _confirm_and_prepare(
        workdir,
        obs_dir,
        scws,
        clean=clean,
        interactive=sys.stdin.isatty() and not yes,
        always_ask=False,
    )

    bash_pipeline = f"""
    set -e
    {_shell_setup(calibration)}

    echo "=== 1. Initialising Observation Group ({og_name}) ==="
    og_create idxSwg="scw.list" \
              instrument="SPI" \
              ogid="{og_name}" \
              baseDir="./" \
              obsDir="obs"

    echo "=== 2. Running spi_science_analysis ==="
    cd obs/{og_name}
    export ISDC_REF_CAT="{calibration.path(config.ref_catalog)}[1]"
    spi_science_analysis \
        obs_group="og_spi.fits[GROUPING]" \
        coeff_DOL="" \
        run_pointing="yes" \
        run_binning="{run_to_bkg}" \
        run_background="{run_to_bkg}" \
        run_simulation="no" \
        run_cat_extract="{run_to_spiros}" \
        run_spiros="{run_to_spiros}" \
        IC_Group="{calibration.master}[1]" \
        IC_Alias="{ic_alias}"

    # Copy commonlog to observation group directory for archiving
    cp -v /home/integral/commonlog.txt /home/integral/obs/{og_name}/{og_name}_run.log 2>/dev/null || true
    """

    start_time = time.perf_counter()
    try:
        run_container(command=bash_pipeline, workdir=workdir, image=target_image)
        elapsed_sec = time.perf_counter() - start_time
        console.print(
            f"[bold green]✓ SPI pipeline completed in {elapsed_sec:.2f}s ({elapsed_sec / len(scws):.2f}s per ScW)[/bold green]"
        )
    except Exception as e:
        elapsed_sec = time.perf_counter() - start_time
        console.print(f"[bold red]SPI pipeline stopped after {elapsed_sec:.2f}s: {e}[/bold red]")
        raise typer.Exit(code=1)
