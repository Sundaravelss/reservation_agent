"""Required evaluation reports must contain executed, successful cases."""
import sys
from xml.etree import ElementTree

cases = ElementTree.parse(sys.argv[1]).findall(".//testcase")
if not cases or any(
    case.find(status) is not None for case in cases for status in ("skipped", "failure", "error")
):
    raise SystemExit("Required checks were missing, skipped, or unsuccessful")
