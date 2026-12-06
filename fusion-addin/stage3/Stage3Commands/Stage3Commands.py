import datetime
import importlib.util
import json
import os
import platform
import sys
import tempfile
import traceback


DISPOSABLE_BOARD_NAME = "test-pcb"


def _current_board(app, electronics):
    document = app.activeDocument
    product = app.activeProduct
    if document is None or document.name != DISPOSABLE_BOARD_NAME:
        raise RuntimeError("Only the disposable '{}' document is allowed".format(
            DISPOSABLE_BOARD_NAME
        ))
    board = electronics.Board.cast(product) if product is not None else None
    if board is None or not board.isValid:
        raise RuntimeError("The active product is not a valid Board; activate the PCB editor")
    return board


def _messages(collection):
    messages = []
    for i in range(collection.count):
        message = collection.item(i)
        messages.append({
            "commandIndex": message.commandIndex,
            "command": message.command,
            "severity": str(message.severity),
            "text": message.text,
        })
    return messages


def _execute_batch(board, batch, save):
    command_input = board.createCommandInput()
    command_input.stopOnError = True
    command_input.rollbackOnError = True
    for command in batch["input_commands"]:
        if not command_input.add(command):
            raise RuntimeError("EcadCommandInput.add failed for {!r}".format(command))
    actual_commands = [command_input.item(i) for i in range(command_input.count)]
    if actual_commands != batch["input_commands"]:
        raise RuntimeError("Command input readback differs from the requested batch")
    batch["stopOnError"] = command_input.stopOnError
    batch["rollbackOnError"] = command_input.rollbackOnError
    if not batch["stopOnError"] or not batch["rollbackOnError"]:
        raise RuntimeError("The requested stop/rollback policy was not applied")
    batch["status"] = "executing"
    save()
    result = board.executeCommands(command_input)
    batch["success"] = result.success
    batch["rolledBack"] = result.rolledBack
    batch["startedCommandCount"] = result.startedCommandCount
    batch["commandResults"] = []
    for i in range(result.commandResults.count):
        command_result = result.commandResults.item(i)
        batch["commandResults"].append({
            "commandIndex": command_result.commandIndex,
            "command": command_result.command,
            "status": str(command_result.status),
            "messages": _messages(command_result.messages),
        })
    batch["messages"] = _messages(result.messages)
    batch["status"] = "succeeded" if result.success else "failed"
    save()
    if len(batch["commandResults"]) != len(batch["input_commands"]):
        raise RuntimeError("Command result count differs from the input count")
    if not result.success:
        raise RuntimeError("Electronics command batch failed; see statuses and messages")


def _write_report(path, report):
    with open(path, "w", encoding="utf-8") as log_file:
        json.dump(report, log_file, indent=2, ensure_ascii=True)
        log_file.write("\n")


def run(context):
    ui = None
    log_path = None
    report = {"stage": 3, "outcome": "starting", "batches": []}
    try:
        import adsk.core
        import adsk.electron
        import adsk.fusion

        app = adsk.core.Application.get()
        ui = app.userInterface
        directory = os.path.join(tempfile.gettempdir(), "FusionDeck", "logs")
        os.makedirs(directory, exist_ok=True)
        timestamp = datetime.datetime.now(datetime.timezone.utc)
        log_path = os.path.join(
            directory, "stage-3-{}.json".format(timestamp.strftime("%Y%m%dT%H%M%S%fZ"))
        )
        report.update({
            "timestamp_utc": timestamp.isoformat(),
            "fusion_version": app.version,
            "os": platform.platform(),
            "fixture": DISPOSABLE_BOARD_NAME,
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
        script_path = os.path.join(
            os.path.dirname(__file__), "..", "..", "stage1",
            "Stage1Snapshot", "Stage1Snapshot.py"
        )
        spec = importlib.util.spec_from_file_location("stage1_snapshot", script_path)
        if spec is None or spec.loader is None:
            raise ImportError("Could not load the Stage 1 snapshot script")
        snapshot_module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(snapshot_module)
        _current_board(app, adsk.electron)
        report["initial_snapshot"] = snapshot_module.collect_snapshot(
            app, adsk.electron, adsk.fusion
        )
        _write_report(log_path, report)
        confirmation, canceled = ui.inputBox(
            "This experiment changes layer visibility and may recalculate airwires/polygons.\n"
            "Confirm the active board is disposable, not a production design.\n"
            "Type '{}' to authorize DISPLAY ALL; (no save is performed).".format(
                DISPOSABLE_BOARD_NAME
            ),
            "Stage 3 - disposable fixture confirmation", ""
        )
        if canceled:
            report["outcome"] = "canceled"
        else:
            if confirmation != DISPOSABLE_BOARD_NAME:
                raise ValueError("Disposable fixture confirmation did not match")
            report["fixture_confirmed"] = True
            for command in ("DISPLAY ALL;", "RATSNEST;"):
                if command == "RATSNEST;":
                    confirmation, canceled = ui.inputBox(
                        "DISPLAY ALL; succeeded. Inspect layer visibility and the baseline board.\n"
                        "RATSNEST; recalculates airwires and signal polygons.\n"
                        "Type RATSNEST to run it on the disposable board, or Cancel to stop.",
                        "Stage 3 - RATSNEST confirmation", ""
                    )
                    if canceled:
                        report["outcome"] = "display_only"
                        break
                    if confirmation != "RATSNEST":
                        raise ValueError("RATSNEST confirmation did not match")
                # A modal prompt can change active state; do not reuse earlier API objects.
                board = _current_board(app, adsk.electron)
                batch = {
                    "input_commands": [command],
                    "status": "prepared",
                    "snapshot": snapshot_module.collect_snapshot(
                        app, adsk.electron, adsk.fusion
                    ),
                }
                report["batches"].append(batch)
                _execute_batch(board, batch, lambda: _write_report(log_path, report))
                report["outcome"] = "completed"
        _write_report(log_path, report)
        snapshot_module._notify(ui,
            "Stage 3 outcome: {}.\nLog: {}\n\n"
            "Record visible airwire/polygon effects separately; API success alone "
            "does not verify them.".format(report["outcome"], log_path)
        )
    except Exception:
        report["outcome"] = "failed"
        report["error"] = traceback.format_exc()
        if log_path is not None:
            try:
                _write_report(log_path, report)
            except OSError:
                report["log_error"] = traceback.format_exc()
        message = "Stage 3 failed.\n{}\nLog: {}".format(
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
