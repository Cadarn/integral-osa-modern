"""AWS account settings for the cloud scripts, read from environment variables.

Copy .env.example to .env, fill it in and load it with `set -a; source .env; set +a`. Git ignores .env.

INTEGRAL_S3_BUCKET     bucket holding staged data and benchmark results
INTEGRAL_SUBNET_ID     subnet for launched instances (unset: the default VPC subnet)
INTEGRAL_IAM_PROFILE   instance profile that can read and write the bucket
"""

import os
import sys


def require(name: str) -> str:
    """Return an environment variable, or stop with a message saying which one is missing."""
    value = os.environ.get(name)
    if not value:
        sys.exit(f"Set the {name} environment variable first (see scripts/aws_settings.py).")
    return value


def network_and_role() -> dict:
    """Optional run_instances() arguments for the subnet and instance profile."""
    params = {}
    if subnet := os.environ.get("INTEGRAL_SUBNET_ID"):
        params["SubnetId"] = subnet
    if profile := os.environ.get("INTEGRAL_IAM_PROFILE"):
        params["IamInstanceProfile"] = {"Name": profile}
    return params
