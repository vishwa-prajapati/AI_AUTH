import traceback
from orchestrator.orchestrator import Orchestrator
from services.test_cases import TestCaseLoader
import sys

try:
    brief = TestCaseLoader.to_brief("test_a")
    Orchestrator().generate_book(brief)
except BaseException as e:
    with open("error_log_base.txt", "w") as f:
        traceback.print_exc(file=f)
    sys.exit(1)
