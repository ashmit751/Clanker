import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent.parent))

from app.services.error_intelligence_service import error_intelligence_service

diag = error_intelligence_service.diagnose_error(
    command="cd portfolio && npm install react-dom && npm start",
    stdout="",
    stderr="At line:1 char:14\n+ cd portfolio && npm install ...\n+              ~~\nThe token '&&' is not a valid statement separator in this version.",
    exit_code=1,
    shell_type="powershell",
)
print("Category:", diag.category.value)
print("Signature:", diag.signature)
print("Confidence:", diag.confidence)
print("Likely cause:", diag.likely_cause)
print("Recommended action:", diag.recommended_action)
print("Auto recovery permitted:", diag.auto_recovery_permitted)
assert diag.signature == "POWERSHELL_51_AMPERSAND_SEPARATOR"
assert diag.confidence == 1.0
print("PHASE 0 OBSERVED FAILURE DIAGNOSIS VERIFIED!")
