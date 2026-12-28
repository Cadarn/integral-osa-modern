"""
Backwards-compatibility alias: `integral_cli.cal_cli` *is* `integral.cli.cal_cli`.

The module is aliased, not copied, so there is only one implementation to fix and
`monkeypatch.setattr(integral_cli.cal_cli, ...)` still patches the code that runs.
"""

import sys

from integral.cli import cal_cli as _impl

sys.modules[__name__] = _impl
