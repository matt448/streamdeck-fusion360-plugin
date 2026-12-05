import datetime
import json
import os
import platform
import sys
import tempfile
import traceback


def collect_snapshot(app, electronics, fusion):
    workspace = app.userInterface.activeWorkspace
    product = app.activeProduct
    document = app.activeDocument
    snapshot = {
        "timestamp_utc": datetime.datetime.now(datetime.timezone.utc).isoformat(),
        "fusion_version": app.version,
        "os": platform.platform(),
        "document_name": document.name if document is not None else None,
        "workspace": {
            "id": workspace.id,
            "name": workspace.name,
            "productType": workspace.productType,
        } if workspace is not None else None,
        "active_product_type": product.objectType if product is not None else None,
        "casts": {},
        "classification": "unknown",
        "errors": [],
    }
    contexts = (
        ("Board", "pcb", electronics),
        ("Schematic", "schematic", electronics),
        ("Library", "library", electronics),
        ("EcadDesign", "ecad_design", electronics),
        ("Design", "mechanical_design", fusion),
    )
    for type_name, _, namespace in contexts:
        if product is None:
            snapshot["casts"][type_name] = {
                "status": "not_attempted",
                "reason": "No active product",
            }
            continue
        try:
            result = getattr(namespace, type_name).cast(product)
            snapshot["casts"][type_name] = {
                "status": "matched" if result is not None else "not_matched",
            }
        except Exception:
            snapshot["casts"][type_name] = {"status": "error"}
            snapshot["errors"].append({
                "operation": "{}.cast(activeProduct)".format(type_name),
                "traceback": traceback.format_exc(),
            })

    matches = [
        context for type_name, context, _ in contexts
        if snapshot["casts"][type_name]["status"] == "matched"
    ]
    if len(matches) > 1:
        snapshot["errors"].append({
            "operation": "classification",
            "message": "Multiple product casts matched: {}".format(matches),
        })
    elif len(matches) == 1 and not snapshot["errors"]:
        snapshot["classification"] = matches[0]
    return snapshot


def _write_log(path, snapshot):
    with open(path, "w", encoding="utf-8") as log_file:
        json.dump(snapshot, log_file, indent=2, ensure_ascii=True)
        log_file.write("\n")


def _notify(ui, message):
    try:
        ui.messageBox(message)
    except Exception:
        sys.stderr.write("{}\n{}".format(message, traceback.format_exc()))


def run(context):
    ui = None
    log_path = None
    snapshot = None
    try:
        import adsk.core

        app = adsk.core.Application.get()
        ui = app.userInterface
        directory = os.path.join(tempfile.gettempdir(), "FusionDeck", "logs")
        os.makedirs(directory, exist_ok=True)
        timestamp = datetime.datetime.now(datetime.timezone.utc)
        log_path = os.path.join(
            directory, "stage-1-{}.json".format(timestamp.strftime("%Y%m%dT%H%M%S%fZ"))
        )
        import adsk.electron
        import adsk.fusion

        snapshot = collect_snapshot(app, adsk.electron, adsk.fusion)
        _write_log(log_path, snapshot)
        if snapshot["errors"]:
            message = "Stage 1 snapshot contains errors; classification is unknown."
        else:
            message = "Stage 1 snapshot captured: {}".format(snapshot["classification"])
        _notify(ui, "{}\n\nLog: {}".format(message, log_path))
    except Exception:
        failure = {
            "stage": 1,
            "error": traceback.format_exc(),
            "snapshot": snapshot,
        }
        if log_path is not None:
            try:
                _write_log(log_path, failure)
            except OSError:
                failure["log_error"] = traceback.format_exc()
        message = "Stage 1 failed.\n{}\nLog: {}".format(
            json.dumps(failure, indent=2), log_path or "unavailable"
        )
        if ui is not None:
            _notify(ui, message)
        else:
            sys.stderr.write(message)
