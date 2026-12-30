"""
validate_science_products.py / compare.py
Scientific validation tool to compare FITS products across ARM64 vs x86_64 or test runs.
"""

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import numpy as np
import typer
from astropy.io import fits
from rich.console import Console
from rich.markup import escape
from rich.table import Table

console = Console()
compare_app = typer.Typer(help="INTEGRAL FITS Science Product Validator")


# Differences below this are ignored, so that a value of zero does not need an exact match.
ABSOLUTE_FLOOR = 1e-7

# FITS standard: DATE is when the file was written. OSA index tables copy it into a column, so it
# differs between any two runs.
CREATION_DATE_COLUMN = "DATE"


def _array_difference(ref: Any, test: Any, tolerance: float) -> str | None:
    """Describe how two arrays differ, or return None if every element agrees.

    Elements agree when |ref - test| <= tolerance * |ref| + ABSOLUTE_FLOOR. NaN agrees only with NaN
    and infinity only with the same infinity.
    """
    ref, test = np.asarray(ref), np.asarray(test)
    if ref.shape != test.shape:
        return f"shape {ref.shape} vs {test.shape}"
    if ref.size == 0:
        return None

    if ref.dtype == object or test.dtype == object:  # variable-length columns
        for row, (a, b) in enumerate(zip(ref.ravel(), test.ravel(), strict=True)):
            difference = _array_difference(a, b, tolerance)
            if difference:
                return f"row {row}: {difference}"
        return None

    numeric = all(np.issubdtype(a.dtype, np.number) for a in (ref, test))
    if not numeric:
        n_bad = int(np.sum(ref != test))
        return f"{n_bad} of {ref.size} values differ" if n_bad else None

    kind = np.complex128 if "c" in (ref.dtype.kind, test.dtype.kind) else np.float64
    a, b = ref.astype(kind), test.astype(kind)
    nan_mismatch = int(np.sum(np.isnan(a) != np.isnan(b)))
    if nan_mismatch:
        return f"NaN in only one file at {nan_mismatch} of {ref.size} values"

    with np.errstate(invalid="ignore", over="ignore"):
        delta = np.abs(a - b)
        same = (a == b) | np.isnan(a) | (delta <= tolerance * np.abs(a) + ABSOLUTE_FLOOR)
        # An infinite reference makes the tolerance infinite, so infinities must match exactly.
        same &= (a == b) | np.isnan(a) | (np.isfinite(a) & np.isfinite(b))
        n_bad = int(np.sum(~same))
        if not n_bad:
            return None
        worst = np.max((delta / (np.abs(a) + ABSOLUTE_FLOOR))[~same])
    return (
        f"{n_bad} of {ref.size} values differ, max rel diff {worst:.2e}, "
        f"max abs diff {np.max(delta[~same]):.2e}"
    )


def _is_table(hdu: Any) -> bool:
    return isinstance(hdu, (fits.BinTableHDU, fits.TableHDU)) and not isinstance(
        hdu, fits.CompImageHDU
    )


def _table_differences(ref: Any, test: Any, tolerance: float) -> list[str]:
    """Compare two table HDUs column by column."""
    names_ref, names_test = list(ref.columns.names), list(test.columns.names)
    found = [f"column {c} missing in test" for c in names_ref if c not in names_test]
    found += [f"column {c} only in test" for c in names_test if c not in names_ref]

    n_ref = 0 if ref.data is None else len(ref.data)
    n_test = 0 if test.data is None else len(test.data)
    if n_ref != n_test:
        return [*found, f"{n_ref} rows vs {n_test} rows"]
    if ref.data is None or test.data is None or n_ref == 0:
        return found

    for name in names_ref:
        if name in names_test and name != CREATION_DATE_COLUMN:
            difference = _array_difference(ref.data[name], test.data[name], tolerance)
            if difference:
                found.append(f"column {name}: {difference}")
    return found


def _image_differences(ref: Any, test: Any, tolerance: float) -> list[str]:
    if ref.data is None and test.data is None:
        return []
    if ref.data is None or test.data is None:
        return [f"no data in {'reference' if ref.data is None else 'test'}"]
    difference = _array_difference(ref.data, test.data, tolerance)
    return [difference] if difference else []


def compare_fits(
    fits_ref: Path,
    fits_test: Path,
    tolerance: float = 1e-3,
    *,
    images: bool = True,
    tables: bool = True,
) -> list[str]:
    """Compare every HDU of two FITS files and return the differences; an empty list means equal."""
    found: list[str] = []
    with fits.open(fits_ref) as hdus_ref, fits.open(fits_test) as hdus_test:
        if len(hdus_ref) != len(hdus_test):
            found.append(f"{len(hdus_ref)} HDUs vs {len(hdus_test)} HDUs")
        for idx, (ref, test) in enumerate(zip(list(hdus_ref), list(hdus_test))):
            where = f"HDU {idx} ({ref.name or 'unnamed'})"
            if _is_table(ref) != _is_table(test) or ref.name != test.name:
                found.append(f"{where}: test has {type(test).__name__} {test.name or 'unnamed'}")
            elif _is_table(ref):
                if tables:
                    found += [f"{where} {d}" for d in _table_differences(ref, test, tolerance)]
            elif images:
                found += [f"{where} {d}" for d in _image_differences(ref, test, tolerance)]
    return found


def _report(differences: list[str]) -> bool:
    for difference in differences:
        console.print(f"[yellow]{difference}[/yellow]", highlight=False)
    return not differences


def compare_images(fits_ref: Path, fits_test: Path, tolerance: float = 1e-3) -> bool:
    """Compare the image HDUs in two FITS files."""
    return _report(compare_fits(fits_ref, fits_test, tolerance, tables=False))


def compare_tables(fits_ref: Path, fits_test: Path, tolerance: float = 1e-3) -> bool:
    """Compare the table HDUs in two FITS files."""
    return _report(compare_fits(fits_ref, fits_test, tolerance, images=False))


@dataclass
class TreeComparison:
    """Result of comparing all FITS products of two run directories."""

    passed: list[str] = field(default_factory=list)
    different: dict[str, list[str]] = field(default_factory=dict)
    missing: list[str] = field(default_factory=list)
    extra: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        """True only if products were compared and none is missing or different."""
        return bool(self.passed) and not self.different and not self.missing

    def rows(self) -> list[tuple[str, str, str]]:
        """Table rows (file, status, details), problems first."""
        out = [(f, "[red]MISSING[/red]", "Not produced in the test run") for f in self.missing]
        for f, found in self.different.items():
            more = f" (+{len(found) - 3} more)" if len(found) > 3 else ""
            out.append((f, "[red]DIFF[/red]", escape("; ".join(found[:3]) + more)))
        out += [(f, "[dim]EXTRA[/dim]", "Only in the test run") for f in self.extra]
        out += [(f, "[green]PASS[/green]", "Within tolerance") for f in self.passed]
        return out


def _fits_products(directory: Path) -> dict[str, Path]:
    """Map product names without .gz to files; the plain file wins if both exist."""
    files = sorted(
        [*directory.rglob("*.fits.gz"), *directory.rglob("*.fits")], key=str, reverse=True
    )
    return {str(f.relative_to(directory)).removesuffix(".gz"): f for f in files if f.is_file()}


def compare_trees(ref_dir: Path, test_dir: Path, tolerance: float = 1e-3) -> TreeComparison:
    """Compare all .fits and .fits.gz products of two run directories."""
    ref_files, test_files = _fits_products(ref_dir), _fits_products(test_dir)
    result = TreeComparison(extra=sorted(test_files.keys() - ref_files.keys()))
    for name in sorted(ref_files):
        if name not in test_files:
            result.missing.append(name)
            continue
        try:
            differences = compare_fits(ref_files[name], test_files[name], tolerance)
        except Exception as e:
            differences = [f"cannot be compared: {e}"]
        if differences:
            result.different[name] = differences
        else:
            result.passed.append(name)
    return result


@compare_app.command("compare")
def compare(
    ref_dir: Path = typer.Argument(..., help="Path to reference run directory (e.g. x86_64 run)"),
    test_dir: Path = typer.Argument(..., help="Path to test run directory (e.g. ARM64 run)"),
    tolerance: float = typer.Option(
        1e-3, "--tol", "-t", help="Relative difference tolerance for each value"
    ),
):
    """Numerically compare all science products between two run directories."""
    for label, directory in (("Reference", ref_dir), ("Test", test_dir)):
        if not directory.is_dir():
            console.print(f"[red]{label} directory {directory} does not exist.[/red]")
            raise typer.Exit(code=1)

    result = compare_trees(ref_dir, test_dir, tolerance)

    table = Table(title=f"FITS Science Product Comparison\nRef: {ref_dir} vs Test: {test_dir}")
    table.add_column("File", style="cyan")
    table.add_column("Status", style="bold")
    table.add_column("Details", style="dim")
    for row in result.rows():
        table.add_row(*row)
    console.print(table)

    counts = (
        f"{len(result.passed)} passed, {len(result.different)} different, "
        f"{len(result.missing)} missing, {len(result.extra)} only in test"
    )
    if result.ok:
        console.print(
            f"[bold green]✓ All products agree within {tolerance:g}: {counts}[/bold green]"
        )
    elif not (result.passed or result.different or result.missing):
        console.print(f"[bold red]✗ No FITS files found in {ref_dir}.[/bold red]")
        raise typer.Exit(code=1)
    else:
        console.print(f"[bold red]✗ The runs do not agree: {counts}[/bold red]")
        raise typer.Exit(code=1)


def main():
    compare_app()


if __name__ == "__main__":
    main()
