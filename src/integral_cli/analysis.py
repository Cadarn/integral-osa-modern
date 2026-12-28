"""
Backwards-compatibility alias: `integral_cli.analysis` *is* `integral.instruments.analysis`.

The module is aliased, not copied, so there is only one implementation to fix and
`monkeypatch.setattr(integral_cli.analysis, ...)` still patches the code that runs.
"""

import sys

from integral.instruments import analysis as _impl

sys.modules[__name__] = _impl
