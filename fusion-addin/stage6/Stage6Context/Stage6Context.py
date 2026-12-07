import importlib.util
import os
import sys
import traceback
import uuid

import adsk.core
import adsk.electron
import adsk.fusion


_engine = None


def _open_creation_ids(app):
    ids = []
    documents = app.documents
    for index in range(documents.count):
        document = documents.item(index)
        if document is None or not document.isValid:
            raise RuntimeError("An open document reference is missing or invalid")
        creation_id = document.creationId
        if not isinstance(creation_id, str) or not creation_id:
            raise RuntimeError("An open document has no usable creationId")
        ids.append(creation_id)
    return ids


def _document_identity(document, open_ids):
    if document is None:
        return {"status": "missing", "reason": "No document"}
    if not document.isValid:
        return {"status": "invalid", "reason": "Document reference is invalid"}
    creation_id = document.creationId
    identity = {"creation_id": creation_id, "name": document.name}
    if not isinstance(creation_id, str) or not creation_id:
        identity.update(status="unknown", reason="No usable creationId")
    elif open_ids.count(creation_id) != 1:
        identity.update(
            status="ambiguous",
            reason="creationId must match exactly one open document",
            open_matches=open_ids.count(creation_id),
        )
    else:
        identity["status"] = "unique"
    return identity


def _electronics_document_identity(document, open_ids, kind):
    if document is None:
        return _document_identity(None, open_ids)
    document_type = (adsk.electron.BoardDocument if kind == "board"
                     else adsk.electron.SchematicDocument)
    ownership_check = {"active_document_object_type": document.objectType}
    typed_document = document_type.cast(document)
    if typed_document is None:
        ownership_check["{}_document_cast_matched".format(kind)] = False
        return {
            "status": "mismatch",
            "reason": "Active document is not a {}Document".format(kind.capitalize()),
            "ownership_check": ownership_check,
        }
    if not typed_document.isValid:
        raise RuntimeError("Active {}Document reference is invalid".format(kind.capitalize()))
    ownership_check["{}_document_cast_matched".format(kind)] = True
    ownership_check["{}_document_object_type".format(kind)] = typed_document.objectType
    document_product = getattr(typed_document, kind)
    if document_product is None or not document_product.isValid:
        raise RuntimeError(
            "Active {}Document has no valid {}".format(kind.capitalize(), kind.capitalize())
        )
    ownership_check["document_{}_object_type".format(kind)] = document_product.objectType
    identity = _document_identity(typed_document, open_ids)
    identity["source"] = "active_document_{}".format(kind)
    identity["ownership_check"] = ownership_check
    return identity


class ContextObserver:
    recheck_events = (
        "commandStarting", "commandCreated", "commandTerminated", "documentClosed",
    )

    def __init__(self):
        self.session_id = None
        self.target_document = None

    def start(self):
        self.session_id = uuid.uuid4().hex
        self.invalidate()

    def invalidate(self):
        self.target_document = None

    def initial_target(self, snapshot):
        identity = snapshot["document_identity"]
        if identity["status"] == "unique" and not snapshot["errors"]:
            self.target_document = identity["creation_id"]
        return self.target_document

    def enrich_snapshot(self, app, snapshot):
        snapshot["document_identity"] = {"status": "unknown"}
        snapshot["product_document_identity"] = {"status": "unknown"}
        snapshot["sketch_observation"] = {
            "status": "not_applicable", "switching_available": False,
        }
        try:
            open_ids = _open_creation_ids(app)
            product = app.activeProduct
            document = app.activeDocument
            snapshot["document_identity"] = _document_identity(document, open_ids)
            if product is not None and not product.isValid:
                raise RuntimeError("Active product reference is invalid")
            product_type = {
                "pcb": adsk.electron.Board,
                "schematic": adsk.electron.Schematic,
                "library": adsk.electron.Library,
                "ecad_design": adsk.electron.EcadDesign,
                "mechanical_design": adsk.fusion.Design,
            }.get(snapshot["classification"])
            if product is not None and product_type is not None:
                product = product_type.cast(product)
                if product is None or not product.isValid:
                    raise RuntimeError("Classified active product cast is missing or invalid")
            if product is not None and snapshot["classification"] in ("pcb", "schematic"):
                kind = "board" if snapshot["classification"] == "pcb" else "schematic"
                snapshot["product_document_identity"] = _electronics_document_identity(
                    document, open_ids, kind
                )
            else:
                snapshot["product_document_identity"] = _document_identity(
                    product.parentDocument if product is not None else None, open_ids
                )
        except Exception:
            snapshot["errors"].append({
                "operation": "document_identity",
                "traceback": traceback.format_exc(),
            })
        if snapshot["classification"] != "mechanical_design":
            return
        observation = snapshot["sketch_observation"]
        observation["status"] = "unknown"
        try:
            design = adsk.fusion.Design.cast(app.activeProduct)
            if design is None or not design.isValid:
                raise RuntimeError("No valid Design for sketch observation")
            edit_object = design.activeEditObject
            if edit_object is None:
                observation["reason"] = "Design has no active edit object"
                return
            if not edit_object.isValid:
                raise RuntimeError("Active edit object is invalid")
            observation["active_edit_type"] = edit_object.objectType
            sketch = adsk.fusion.Sketch.cast(edit_object)
            if sketch is not None and not sketch.isValid:
                raise RuntimeError("Sketch cast returned an invalid object")
            observation["sketch_cast_matched"] = sketch is not None
            observation["status"] = "observed"
        except Exception:
            snapshot["errors"].append({
                "operation": "sketch_observation",
                "traceback": traceback.format_exc(),
            })

    def event_details(self, app, event_name, args):
        details = {}
        if event_name in ("documentDeactivating", "documentClosing"):
            self.invalidate()
        if event_name.startswith("document"):
            open_ids = _open_creation_ids(app)
            identity = _document_identity(
                args.document if args is not None else None, open_ids
            )
            details["event_document"] = identity
            if event_name == "documentClosed":
                closed_id = identity.get("creation_id")
                if (
                    not isinstance(closed_id, str) or not closed_id
                    or self.target_document is None
                    or closed_id == self.target_document
                    or open_ids.count(self.target_document) != 1
                ):
                    self.invalidate()
            elif event_name in ("documentActivating", "documentActivated"):
                if identity["status"] != "unique":
                    raise RuntimeError("Activation event document is not unambiguous: {}".format(
                        identity
                    ))
                if event_name == "documentActivating":
                    self.target_document = identity["creation_id"]
                elif self.target_document != identity["creation_id"]:
                    raise RuntimeError(
                        "documentActivated does not match the intended documentActivating target"
                    )
        elif event_name.startswith("command"):
            details["command_id"] = args.commandId
            if event_name == "commandTerminated":
                details["termination_reason"] = str(args.terminationReason)
        details["target_document"] = self.target_document
        return details

    def compatible(self, snapshot, target_document):
        if target_document is None:
            return False
        return all(
            snapshot[key]["status"] == "unique"
            and snapshot[key]["creation_id"] == target_document
            for key in ("document_identity", "product_document_identity")
        )

    def registrations(self, app, ui):
        return (
            (app, "documentClosed", DocumentClosedHandler),
            (ui, "commandStarting", CommandStartingHandler),
            (ui, "commandCreated", CommandCreatedHandler),
            (ui, "commandTerminated", CommandTerminatedHandler),
        )


def _observe(event_name, args, session_id):
    if _engine is not None and _engine._context_observer.session_id == session_id:
        _engine._observe(event_name, args)


class DocumentClosedHandler(adsk.core.DocumentEventHandler):
    def __init__(self):
        super().__init__()
        self.session_id = _engine._context_observer.session_id

    def notify(self, args):
        _observe("documentClosed", args, self.session_id)


class CommandStartingHandler(adsk.core.ApplicationCommandEventHandler):
    def __init__(self):
        super().__init__()
        self.session_id = _engine._context_observer.session_id

    def notify(self, args):
        _observe("commandStarting", args, self.session_id)


class CommandCreatedHandler(adsk.core.ApplicationCommandEventHandler):
    def __init__(self):
        super().__init__()
        self.session_id = _engine._context_observer.session_id

    def notify(self, args):
        _observe("commandCreated", args, self.session_id)


class CommandTerminatedHandler(adsk.core.ApplicationCommandEventHandler):
    def __init__(self):
        super().__init__()
        self.session_id = _engine._context_observer.session_id

    def notify(self, args):
        _observe("commandTerminated", args, self.session_id)


def run(context):
    global _engine
    try:
        if _engine is None:
            path = os.path.join(
                os.path.dirname(__file__), "..", "..", "stage2", "Stage2Events", "Stage2Events.py"
            )
            spec = importlib.util.spec_from_file_location("stage6_event_engine", path)
            if spec is None or spec.loader is None:
                raise ImportError("Could not load the Stage 2 event engine")
            engine = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(engine)
            _engine = engine
        _engine._run(context, context_observer=ContextObserver())
    except Exception:
        message = "Stage 6 startup failed:\n" + traceback.format_exc()
        sys.stderr.write(message)
        try:
            adsk.core.Application.get().userInterface.messageBox(message)
        except Exception:
            sys.stderr.write("Could not display Stage 6 failure:\n" + traceback.format_exc())


def stop(context):
    global _engine
    if _engine is not None:
        _engine.stop(context)
        if not _engine.handlers and _engine._custom_event_id is None:
            _engine = None
