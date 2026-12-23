# __init__.py — package RaaLay backend Linux
# re-export main() biar `raalay = "raalay:main"` (pyproject) & `python -m raalay` jalan
from .main import main  # noqa: F401