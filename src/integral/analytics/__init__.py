"""Analysis of saved OSA validation and benchmark runs for the paper.

Every figure, table and quoted number is computed here from files written by
``validation/run_version_matched_matrix.py`` and ``scripts/run_phase_b_benchmark.py``.

- ``runs``      find runs, judge whether they are usable, check provenance
- ``stages``    exclusive time per pipeline stage, from OSA common logs
- ``residuals`` source, position, image and value comparisons between builds
- ``scaling``   run time against number of science windows
- ``figures``   MNRAS-sized matplotlib figures
- ``tables``    LaTeX tables and number macros
- ``paper``     load everything once and export it
"""
