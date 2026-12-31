"""
Backwards-compatibility alias: `integral_cli.cal_profiles` *is* `integral.core.calibration`.

The module is aliased, not copied, so there is only one implementation to fix and
`monkeypatch.setattr(integral_cli.cal_profiles, ...)` still patches the code that runs.
"""

import sys

from integral.core import calibration as _impl

sys.modules[__name__] = _impl
