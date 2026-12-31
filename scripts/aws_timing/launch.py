"""Start the EC2 timing machines, one OSA build per machine.

Each machine is a spot instance that deletes itself when it finishes, fails or reaches its time limit.
Launching a job again after an interruption keeps the runs that had already finished.
"""

import gzip
import shlex
import sys
from pathlib import Path

import boto3
import typer
from botocore.config import Config
from botocore.exceptions import ClientError

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
from run_phase_b_benchmark import (
    VARIANT_IMAGES,  # pyright: ignore[reportMissingImports]
)

REGION = "us-east-1"
MACHINES = {
    "graviton4": ("c8g.2xlarge", "arm64", ["arm64"]),
    "intel": ("c8i.2xlarge", "x86_64", ["x86", "x86-isdc"]),
    "amd": ("c7a.2xlarge", "x86_64", ["x86", "x86-isdc"]),
}
AMI = "/aws/service/ami-amazon-linux-latest/al2023-ami-kernel-default-"


def main(
    bucket: str = typer.Option(
        ..., envvar="INTEGRAL_S3_BUCKET", help="S3 bucket with the input files"
    ),
    group: str = typer.Option(..., help="Name for this set of runs, such as 'small'"),
    sizes: str = typer.Option(..., help="Science window counts, such as '10,25'"),
    repeats: int = typer.Option(..., min=1),
    max_minutes: int = typer.Option(300, help="Shut down after this time, whatever happens"),
    only: str = typer.Option("", help="Comma-separated job names to start; all by default"),
    profile: str = typer.Option(..., envvar="INTEGRAL_IAM_PROFILE", help="IAM instance profile"),
    dry_run: bool = typer.Option(False, help="Print the jobs without starting them"),
) -> None:
    ec2 = boto3.client("ec2", REGION, config=Config(retries={"total_max_attempts": 1}))
    ssm = boto3.client("ssm", REGION)
    zones = [s["AvailabilityZone"] for s in ec2.describe_subnets()["Subnets"] if s["DefaultForAz"]]
    for machine, (instance_type, arch, variants) in MACHINES.items():
        image = ssm.get_parameter(Name=AMI + arch)["Parameter"]["Value"]
        for variant in variants:
            job = f"{machine}-{variant}-{group}"
            if only and job not in only.split(","):
                continue
            settings = {
                "BUCKET": bucket,
                "JOB": job,
                "VARIANT": variant,
                "SIZES": sizes,
                "REPEATS": repeats,
                "MAX_MINUTES": max_minutes,
                "ISDC_IMAGE": VARIANT_IMAGES["x86-isdc"],
            }
            header = "".join(f"{k}={shlex.quote(str(v))}\n" for k, v in settings.items())
            script = "#!/bin/bash\n" + header + (Path(__file__).parent / "worker.sh").read_text()
            if dry_run:
                typer.echo(f"{job} {instance_type} {image} {len(script)} bytes")
                continue
            # Spot capacity varies by zone, so try each one.
            for zone in sorted(zones, key=lambda z: (hash((job, z)), z)):
                try:
                    reply = ec2.run_instances(
                        ImageId=image,
                        InstanceType=instance_type,
                        MinCount=1,
                        MaxCount=1,
                        UserData=gzip.compress(script.encode()),
                        IamInstanceProfile={"Name": profile},
                        Placement={"AvailabilityZone": zone},
                        InstanceMarketOptions={"MarketType": "spot"},
                        InstanceInitiatedShutdownBehavior="terminate",
                        MetadataOptions={"HttpTokens": "required"},
                        BlockDeviceMappings=[
                            {
                                "DeviceName": "/dev/xvda",
                                "Ebs": {
                                    "VolumeSize": 80,
                                    "VolumeType": "gp3",
                                    "Throughput": 250,
                                    "DeleteOnTermination": True,
                                },
                            }
                        ],
                        TagSpecifications=[
                            {
                                "ResourceType": "instance",
                                "Tags": [
                                    {"Key": "Name", "Value": f"osa-timing-{job}"},
                                    {"Key": "project", "Value": "osa-timing"},
                                ],
                            }
                        ],
                    )
                except ClientError as error:
                    typer.echo(f"{job} {zone}: {error.response['Error']['Code']}")
                    continue
                typer.echo(f"{job} {instance_type} {zone} {reply['Instances'][0]['InstanceId']}")
                break
            else:
                typer.echo(f"{job}: NOT STARTED, no zone accepted it")


if __name__ == "__main__":
    typer.run(main)
