# Runs when a notebook kernel starts (PYTHONSTARTUP): sql() and table display are ready.
import pandas as pd  # noqa: F401
import pipecrate_notebook as _pipecrate
from pipecrate_notebook import sql  # noqa: F401

_pipecrate.setup()
del _pipecrate
