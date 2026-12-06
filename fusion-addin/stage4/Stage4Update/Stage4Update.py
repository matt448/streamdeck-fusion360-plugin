import datetime
import importlib.util
import os
import platform
import sys
import tempfile
import traceback


UPDATE_COMMAND = "UPDATE;"


def _load_script(stage, name):
    path = os.path.join(
        os.path.dirname(__file__), "..", "..", stage, name, name + ".py"
    )
    spec = importlib.util.spec_from_file_location("stage4_" + name, path)
    if spec is None or spec.loader is None:
        raise ImportError("Could not load the {} script".format(name))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def run(context):
    ui = None
    log_path = None
    report = {
        "stage": 4,
        "outcome": "starting",
        "batches": [],
        "library_change_effect": "not_verified",
        "capability_status": "unverified",
    }
    try:
        import adsk.core
        import adsk.electron
        import adsk.fusion

        app = adsk.core.Application.get()
        ui = app.userInterface
        commands = _load_script("stage3", "Stage3Commands")
        snapshot_module = _load_script("stage1", "Stage1Snapshot")
        directory = os.path.join(tempfile.gettempdir(), "FusionDeck", "logs")
        os.makedirs(directory, exist_ok=True)
        timestamp = datetime.datetime.now(datetime.timezone.utc)
        log_path = os.path.join(
            directory, "stage-4-{}.json".format(timestamp.strftime("%Y%m%dT%H%M%S%fZ"))
        )
        report.update({
            "timestamp_utc": timestamp.isoformat(),
            "fusion_version": app.version,
            "os": platform.platform(),
            "fixture": commands.DISPOSABLE_BOARD_NAME,
            "input_command": UPDATE_COMMAND,
            "status_values": {
                name: str(getattr(adsk.electron.EcadCommandStatuses, name)) for name in (
                    "SucceededEcadCommandStatus", "SucceededWithWarningEcadCommandStatus",
                    "FailedEcadCommandStatus", "NotExecutedEcadCommandStatus",
                )
            },
            "severity_values": {
                name: str(getattr(adsk.electron.EcadCommandMessageSeverities, name)) for name in (
                    "InfoEcadCommandMessageSeverity", "WarningEcadCommandMessageSeverity",
                    "ErrorEcadCommandMessageSeverity",
                )
            },
        })
        commands._current_board(app, adsk.electron)
        report["initial_snapshot"] = snapshot_module.collect_snapshot(
            app, adsk.electron, adsk.fusion
        )
        commands._write_report(log_path, report)
        confirmation, canceled = ui.inputBox(
            "UPDATE; may change components in BOTH the PCB and linked schematic.\n"
            "Confirm BOTH are disposable, not production designs.\n"
            "Type '{}' to confirm. No save is performed.".format(
                commands.DISPOSABLE_BOARD_NAME
            ),
            "Stage 4 - disposable pair confirmation", ""
        )
        if canceled:
            report["outcome"] = "canceled"
        else:
            if confirmation != commands.DISPOSABLE_BOARD_NAME:
                raise ValueError("Disposable pair confirmation did not match")
            report["disposable_pair_confirmed"] = True
            commands._current_board(app, adsk.electron)
            confirmation, canceled = ui.inputBox(
                "Proceed only if this exact command was tested manually in this fixture\n"
                "and finished without library-selection, mapping, or confirmation dialogs.\n"
                "Type UPDATE to authorize the fixed UPDATE; batch, or Cancel.\n"
                "Unexpected Electronics dialogs: cancel rather than guessing.\n"
                "Success may mean nothing needed updating; inspect both documents afterward.",
                "Stage 4 - UPDATE authorization", ""
            )
            if canceled:
                report["outcome"] = "canceled"
            else:
                if confirmation != "UPDATE":
                    raise ValueError("UPDATE authorization did not match")
                report["manual_noninteractive_confirmed"] = True
                board = commands._current_board(app, adsk.electron)
                batch = {
                    "input_commands": [UPDATE_COMMAND],
                    "status": "prepared",
                    "snapshot": snapshot_module.collect_snapshot(
                        app, adsk.electron, adsk.fusion
                    ),
                }
                report["batches"].append(batch)
                commands._execute_batch(
                    board, batch, lambda: commands._write_report(log_path, report)
                )
                report["outcome"] = "completed"
                report["post_snapshot"] = snapshot_module.collect_snapshot(
                    app, adsk.electron, adsk.fusion
                )
        commands._write_report(log_path, report)
        snapshot_module._notify(ui,
            "Stage 4 outcome: {}.\nLog: {}\n\n"
            "Inspect BOTH PCB and schematic; record dialogs and library changes.\n"
            "Success alone does not prove an update was applied. Run DRC/ERC if\n"
            "components changed. No save was performed.".format(report["outcome"], log_path)
        )
    except Exception:
        report["outcome"] = "failed"
        report["error"] = traceback.format_exc()
        if log_path is not None:
            try:
                commands._write_report(log_path, report)
            except OSError:
                report["log_error"] = traceback.format_exc()
        message = "Stage 4 failed.\n{}\nLog: {}".format(
            report["error"], log_path or "unavailable"
        )
        if "log_error" in report:
            message += "\nCould not write log:\n" + report["log_error"]
        if ui is not None:
            try:
                ui.messageBox(message)
            except Exception:
                sys.stderr.write(message + "\n" + traceback.format_exc())
        else:
            sys.stderr.write(message)
