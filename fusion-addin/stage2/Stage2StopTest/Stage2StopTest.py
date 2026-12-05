import importlib.util
import os


_observer = None


def run(context):
    global _observer
    if _observer is not None:
        _observer._notify("Stop Stage2StopTest before starting it again.")
        return
    script_path = os.path.join(
        os.path.dirname(__file__), "..", "Stage2Events", "Stage2Events.py"
    )
    spec = importlib.util.spec_from_file_location("stage2_stop_test_observer", script_path)
    if spec is None or spec.loader is None:
        raise ImportError("Could not load the Stage 2 observer")
    _observer = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(_observer)
    _observer._run(context, stop_test_mode=True)


def stop(context):
    global _observer
    if _observer is not None:
        _observer.stop(context)
        if not _observer.handlers and _observer._custom_event_id is None:
            _observer = None
