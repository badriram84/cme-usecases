"""Service layer of the Manifest Studio app. Pages import only this package; services call src/uc5_venue_studio and src/core."""
from services import paths as _paths  # noqa: F401  (puts src/ on sys.path first)
