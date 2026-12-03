"""Launch the isolated Falcor SDF/BDF step viewer. Coordinate GPU before running.
CPU build: python -I build/global-bdf-step-viewer-1203/prepare.py --build
Inspect command without GPU: python -I scripts/falcor-traversal/step_viewer.py --print-command
Interactive GPU: python -I scripts/falcor-traversal/step_viewer.py
Explicit GPU smoke/capture: add --smoke
"""
import runpy
from pathlib import Path
runpy.run_path(str(Path(__file__).resolve().parents[2]/'build/global-bdf-step-viewer-1203/launch.py'),run_name='__main__')
