"""
Backwards-compatibility alias: `integral_cli.scw_utils` *is* `integral.core.scw`.

The module is aliased, not copied, so there is only one implementation to fix and
`monkeypatch.setattr(integral_cli.scw_utils, ...)` still patches the code that runs.
"""

import sys

from integral.core import scw as _impl

sys.modules[__name__] = _impl
