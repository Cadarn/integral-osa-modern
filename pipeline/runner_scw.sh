#!/usr/bin/env bash
# ==============================================================================
# runner_scw.sh
# Entry point of the Kubernetes batch job. NOT SUPPORTED YET.
#
# The batch image (docker/Dockerfile.batch) does not contain OSA, and the job
# template gives every worker the same Science Window. This script stops at once
# so that a job can never look as if it had processed data.
# ==============================================================================

cat >&2 <<'MESSAGE'
ERROR: Kubernetes batch processing is not supported yet.
The batch image does not contain OSA, and jobs are not assigned Science Windows.
No data was processed. Use `integral analyse` to run a reduction.
MESSAGE
exit 1
