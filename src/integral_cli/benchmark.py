"""
Backwards-compatibility alias: `integral_cli.benchmark` *is* `integral.validation.benchmark`.

The module is aliased, not copied, so there is only one implementation to fix and
`monkeypatch.setattr(integral_cli.benchmark, ...)` still patches the code that runs.
"""

import sys

from integral.validation import benchmark as _impl

sys.modules[__name__] = _impl
