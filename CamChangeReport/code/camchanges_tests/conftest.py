import os
import sys

_CODE = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
if _CODE not in sys.path:
    sys.path.insert(0, _CODE)

from camchanges_tests import fake_fusion  # noqa: E402

fake_fusion.install()

from camchanges_lib import pictures  # noqa: E402

pictures._SETTLE_S = 0.0   # the fake draws at once
