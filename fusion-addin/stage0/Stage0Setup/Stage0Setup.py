import datetime
import os
import platform
import sys
import tempfile
import traceback


class _ExpectedTestFailure(Exception):
    pass


def _new_log_path():
    log_directory = os.path.join(tempfile.gettempdir(), "FusionDeck", "logs")
    os.makedirs(log_directory, exist_ok=True)
    timestamp = datetime.datetime.utcnow().strftime("%Y%m%dT%H%M%S%fZ")
    return os.path.join(log_directory, "stage-0-{}.log".format(timestamp))


def _collect_report(app):
    version = getattr(app, "version", None)
    if not version:
        version = "Unavailable from the Fusion API; record it from Help > About"

    try:
        import adsk.electron
    except ImportError as error:
        electronics_status = "Not available ({})".format(error)
    else:
        required_types = ("Board", "Schematic", "Library", "EcadDesign")
        missing_types = [
            name for name in required_types if not hasattr(adsk.electron, name)
        ]
        if missing_types:
            electronics_status = "Partially available; missing types: {}".format(
                ", ".join(missing_types)
            )
        else:
            electronics_status = "Available; all expected types are present"

    return "\n".join(
        (
            "Stage 0 - repeatable test setup",
            "Timestamp (UTC): {}".format(
                datetime.datetime.utcnow().strftime("%Y-%m-%dT%H:%M:%SZ")
            ),
            "Execution: Fusion Scripts and Add-Ins",
            "Fusion version/build: {}".format(version),
            "OS: {} {}".format(platform.system(), platform.release()),
            "Python: {}".format(sys.version.replace("\n", " ")),
            "Electronics preview API: {}".format(electronics_status),
            "Design changes: none (metadata and module availability only)",
            "",
        )
    )


def _write_log(log_path, contents):
    with open(log_path, "w", encoding="utf-8") as log_file:
        log_file.write(contents)


def _run(simulate_failure=False):
    log_path = None
    ui = None
    report = None
    try:
        log_path = _new_log_path()

        import adsk.core

        app = adsk.core.Application.get()
        ui = app.userInterface
        report = _collect_report(app)
        if simulate_failure:
            raise _ExpectedTestFailure("Intentional Stage 0 failure test")
        _write_log(log_path, report)
        try:
            ui.messageBox(
                "Stage 0 completed. Results saved to:\n{}".format(log_path)
            )
        except Exception:
            report += "\nCould not display the completion message:\n{}".format(
                traceback.format_exc()
            )
            try:
                _write_log(log_path, report)
            except OSError as error:
                report += "\nCould not update the log file: {}".format(error)
            sys.stderr.write(report)
    except Exception as error:
        if isinstance(error, _ExpectedTestFailure):
            heading = "Expected Stage 0 failure test."
        else:
            heading = "Stage 0 failed."
        failure = "{}\n\n{}{}".format(
            heading, report or "", traceback.format_exc()
        )
        if log_path:
            try:
                _write_log(log_path, failure)
            except OSError as error:
                failure += "\nCould not write the log file: {}".format(error)

        if ui is None:
            try:
                import adsk.core

                ui = adsk.core.Application.get().userInterface
            except Exception as error:
                failure += "\nCould not access Fusion's message box: {}".format(error)

        if ui is not None:
            try:
                ui.messageBox(
                    "{}\n\nLog: {}".format(failure, log_path or "unavailable")
                )
            except Exception as error:
                failure += "\nCould not display the error message: {}".format(error)
                sys.stderr.write(failure)
        else:
            sys.stderr.write(failure)


def run(context):
    _run()


def stop(context):
    pass
