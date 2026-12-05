import importlib.util
import os


def run(context):
    script_path = os.path.join(
        os.path.dirname(__file__), "..", "Stage0Setup", "Stage0Setup.py"
    )
    spec = importlib.util.spec_from_file_location("stage0_setup", script_path)
    if spec is None or spec.loader is None:
        raise ImportError("Could not load the Stage 0 setup script")
    setup = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(setup)
    setup._run(simulate_failure=True)
