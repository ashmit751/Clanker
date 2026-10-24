import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from app.services.shell_service import shell_service, ExecutionStep, ShellType

ps_shell = shell_service.get_shell(ShellType.POWERSHELL.value)
step = ExecutionStep(
    id="test_quotes",
    command='python -c "print(\'hello world\')"',
    cwd=str(PROJECT_ROOT),
    timeout=10,
)
res = shell_service.execute_step(step, ps_shell, str(PROJECT_ROOT))
print("Exit code:", res.exit_code)
print("Stdout:", res.stdout.strip())
print("Stderr:", res.stderr.strip())
assert res.exit_code == 0
assert res.stdout.strip() == "hello world"
print("PASSED!")
