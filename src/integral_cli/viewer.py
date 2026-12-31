"""
Backwards-compatibility alias: `integral_cli.viewer` *is* `integral.viewer.fits_view`.

The module is aliased, not copied, so there is only one implementation to fix and
`monkeypatch.setattr(integral_cli.viewer, ...)` still patches the code that runs.
"""

import sys

from integral.viewer import fits_view as _impl

sys.modules[__name__] = _impl
