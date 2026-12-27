"""``python3 -m artifact_gate`` 실행 진입점."""
import sys

from .cli import main

if __name__ == "__main__":
    sys.exit(main())
