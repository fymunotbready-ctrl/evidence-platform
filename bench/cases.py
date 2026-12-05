# Benchmark cases. DEV_CASES are used for retrieval improvements; HELDOUT_CASES are
# frozen for evaluation and must not be used for tuning.
from .dev_cases import DEV_CASES
from .heldout_cases import HELDOUT_CASES

CASES = list(DEV_CASES) + list(HELDOUT_CASES)
DEV_CASES = list(DEV_CASES)
HELDOUT_CASES = list(HELDOUT_CASES)

# Freeze marker for the held-out split. Do not edit HELDOUT_CASES for tuning.
HELDOUT_FROZEN = True