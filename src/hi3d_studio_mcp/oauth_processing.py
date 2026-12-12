"""Subscription OAuth split, multicolor and relief: free quote, explicit at-most-once submission.

These are the paid cloud services. The free local tools (split_model,
multicolor_model, image_to_relief) are separate and unchanged.
"""
from __future__ import annotations

import base64
from dataclasses import dataclass
import hashlib
import json
from pathlib import Path
import tempfile
from urllib.parse import urlsplit

from hi3d_studio_mcp.protocol import ToolError, ToolInputError
from hi3d_studio_mcp.security import download_https_file, validate_https_url
from hi3d_studio_mcp.task_links import quote_model

LICENSES = ("private", "cc-by-4.0")
MODEL_SOURCES = ("mesh", "model_url", "model_task_id", "model_file_token")
MODEL_SUFFIXES = (".glb", ".stl", ".obj")
MAX_MODEL_BYTES = 200 * 1024 * 1024
IMAGE_SUFFIXES = (".png", ".jpg", ".jpeg", ".webp")
MAX_IMAGE_URL_BYTES = 10 * 1024 * 1024
SUBMIT_KEYS = {"action", "quote_id", "confirmed", "poll", "poll_timeout_s", "download", "auto_load", "out", "name"}
SPLIT_TEMPLATES = ("a", "b", "c", "d", "e", "f")
SPLIT_LEVELS = ("low", "medium", "high")


@dataclass(frozen=True)
class _Kind:
    quote_tool: str
    create_tool: str
    folder: str
    input: str  # "model" or "images"
    options: frozenset[str]


KINDS = {
    "split": _Kind("quote_split", "create_split", "oauth-split-quotes", "model",
                   frozenset({"split_type", "template", "level"})),
    "multicolor": _Kind("quote_multicolor", "create_multicolor", "oauth-multicolor-quotes", "model",
                        frozenset()),
    "relief": _Kind("quote_relief", "create_relief", "oauth-relief-quotes", "images",
                    frozenset({"remove_background"})),
}


def upload_model_file(oauth, path: Path) -> str:
    """Upload a local GLB/STL/OBJ and return the server's model token."""
    if path.suffix.lower() not in MODEL_SUFFIXES or not 0 < path.stat().st_size <= MAX_MODEL_BYTES:
        raise ToolInputError("OAuth model upload requires GLB/STL/OBJ, at most 200 MiB")
    uploaded = oauth.call_tool(
        "upload_model",
        {"filename": path.name, "model_base64": base64.b64encode(path.read_bytes()).decode("ascii")},
        timeout_s=180,
    )
    token = (uploaded.get("model_file_token") or uploaded.get("file_token")
             or (uploaded.get("data") or {}).get("file_token"))
    if not token:
        raise ToolError("OAuth upload_model returned no model token")
    return token


class QuoteLedger:
    """Local receipts that let a paid quote be submitted at most once."""

    def __init__(self, ctx, folder: str, label: str):
        self._ctx, self._folder, self._label = ctx, folder, label

    def _receipt(self, quote_id) -> Path:
        if not isinstance(quote_id, str) or not 1 <= len(quote_id) <= 256:
            raise ToolInputError("A valid quote_id is required")
        root = self._ctx.state_dir / self._folder
        root.mkdir(mode=0o700, exist_ok=True)
        return root / (hashlib.sha256(quote_id.encode()).hexdigest() + ".json")

    def record(self, quote: dict) -> str:
        quote_id = quote.get("quote_id")
        if not isinstance(quote_id, str) or not quote_id:
            raise ToolError(f"The server returned no quote_id for this {self._label} quote; nothing was submitted")
        receipt = self._receipt(quote_id)
        with receipt.open("x") as f:
            json.dump({"quote_id": quote_id, "quote": quote}, f)
        receipt.chmod(0o600)
        return quote_id

    def submit_once(self, quote_id, send):
        receipt = self._receipt(quote_id)
        if not receipt.is_file():
            raise ToolInputError(f"Unknown local {self._label} quote; first use action=quote in this workspace")
        # Durable exclusive marker prevents another process or a timeout retry from charging again.
        attempt = receipt.with_suffix(".attempt.json")
        try:
            with attempt.open("x") as f:
                json.dump({"quote_id": quote_id, "state": "submission_started"}, f)
            attempt.chmod(0o600)
        except FileExistsError as exc:
            raise ToolError(
                "This quote has already been submitted or attempted; do not resubmit. "
                "Check its existing task/result."
            ) from exc
        result = send()
        attempt.write_text(json.dumps({"quote_id": quote_id, "state": "response_received", "result": result}))
        return result


class OAuthProcessing:
    """One of the paid cloud services: split, multicolor or relief."""

    def __init__(self, kind: str, oauth, blender, ctx, *, links=None):
        self.kind, self.spec = kind, KINDS[kind]
        self.oauth, self.blender, self.ctx, self.links = oauth, blender, ctx, links
        self.ledger = QuoteLedger(ctx, self.spec.folder, kind)

    def __call__(self, args):
        action = args.get("action", "quote")
        if action not in ("quote", "submit"):
            raise ToolInputError("action must be quote or submit")
        if action == "submit":
            return self._submit(args)
        if args.get("confirmed") or args.get("quote_id"):
            raise ToolInputError("Quote first; use action=submit with its quote_id and confirmed=true separately")
        payload = self._options(args)
        quote = self._quote_model(args, payload) if self.spec.input == "model" else self._quote_images(args, payload)
        self.ledger.record(quote)
        return {**quote, "action": "quote", "submitted": False, "auth_source": "oauth",
                "next_step": "After explicit approval of this quote, call action=submit, quote_id=<this quote>, "
                             "confirmed=true. Nothing was submitted."}

    def _options(self, args) -> dict:
        foreign = ({"split_type", "template", "level", "remove_background"} - self.spec.options) & set(args)
        if foreign:
            raise ToolInputError(f"{', '.join(sorted(foreign))} does not apply to the {self.kind} service")
        if self.spec.input == "model" and any(args.get(k) for k in ("image", "file_tokens", "source_images")):
            raise ToolInputError(f"The {self.kind} service takes a model, not images")
        if self.spec.input == "images" and any(args.get(k) for k in MODEL_SOURCES):
            raise ToolInputError("The relief service takes images, not a model")
        license_ = args.get("license", "private")
        if license_ not in LICENSES:
            raise ToolInputError("license must be private or cc-by-4.0")
        payload: dict = {"license": license_}
        if self.kind == "split":
            split_type = args.get("split_type", "character")
            if split_type not in ("character", "general"):
                raise ToolInputError("split_type must be character or general")
            payload["split_type"] = split_type
            template, level = args.get("template"), args.get("level")
            if template is not None:
                if split_type != "character" or template not in SPLIT_TEMPLATES:
                    raise ToolInputError("template (a to f) applies only to split_type=character")
                payload["template"] = template
            if level is not None:
                if split_type != "general" or level not in SPLIT_LEVELS:
                    raise ToolInputError("level (low, medium, high) applies only to split_type=general")
                payload["level"] = level
        if self.kind == "relief":
            remove_background = args.get("remove_background", True)
            if not isinstance(remove_background, bool):
                raise ToolInputError("remove_background must be true or false")
            payload["remove_background"] = remove_background
        return payload

    def _quote_model(self, args, payload) -> dict:
        sources = [k for k in MODEL_SOURCES if args.get(k)]
        if len(sources) > 1:
            raise ToolInputError("Use only one model source: mesh, model_url, model_task_id, or model_file_token")
        mesh = args.get("mesh")
        if mesh:
            mesh = (validate_https_url(mesh) if mesh.startswith(("http://", "https://"))
                    else self.ctx.resolve_path(mesh, must_exist=True))
            if isinstance(mesh, Path) and mesh.suffix.lower() not in MODEL_SUFFIXES:
                raise ToolInputError("OAuth model upload requires GLB/STL/OBJ, at most 200 MiB")
        if args.get("model_url"):
            validate_https_url(args["model_url"])
        if sources and sources[0] != "mesh":
            payload = {sources[0]: args[sources[0]], **payload}
        elif isinstance(mesh, str):
            payload = {"model_url": mesh, **payload}
        else:
            with tempfile.TemporaryDirectory(prefix=f"hi3d-{self.kind}-", dir=self.ctx.state_dir) as tmp:
                if mesh is None:
                    mesh = Path(tmp) / "scene.glb"
                    self.blender.call("export", {"path": str(mesh), "format": "glb"})
                payload = {"model_file_token": upload_model_file(self.oauth, mesh), **payload}
        return quote_model(self.links, self.oauth, self.spec.quote_tool, payload)

    def _quote_images(self, args, payload) -> dict:
        local = [args["image"]] if args.get("image") else []
        tokens = list(args.get("file_tokens") or [])
        historical = list(args.get("source_images") or [])
        if historical and (local or tokens):
            raise ToolInputError("source_images cannot be mixed with image or file_tokens")
        if not 1 <= len(local) + len(tokens) + len(historical) <= 4:
            raise ToolInputError("Provide 1 to 4 images: image, file_tokens, or source_images")
        # Resolve and validate every input before the first upload.
        refs = [validate_https_url(ref) if ref.startswith(("http://", "https://"))
                else self.ctx.resolve_path(ref, must_exist=True) for ref in local]
        for ref in refs:
            if isinstance(ref, str) and Path(urlsplit(ref).path).suffix.lower() not in IMAGE_SUFFIXES:
                raise ToolInputError("The image URL must point to a PNG/JPEG/WebP file; use source_images for earlier results")
        with tempfile.TemporaryDirectory(prefix="hi3d-relief-", dir=self.ctx.state_dir) as tmp:
            for index, ref in enumerate(refs):
                if isinstance(ref, str):
                    suffix = Path(urlsplit(ref).path).suffix.lower()
                    ref = download_https_file(ref, Path(tmp) / f"image-{index}{suffix}", max_bytes=MAX_IMAGE_URL_BYTES)
                tokens.append(self.oauth.upload_local_image(ref))
            if historical:
                payload = {"source_images": historical, **payload}
            else:
                payload = {"file_tokens": tokens, **payload}
            return self.oauth.call_tool(self.spec.quote_tool, payload, timeout_s=180)

    def _submit(self, args):
        if args.get("confirmed") is not True:
            raise ToolInputError(f"Submitting a paid {self.kind} task requires confirmed=true after approval of the quote")
        if set(args) - SUBMIT_KEYS:
            raise ToolInputError("Submit only the approved quote_id; do not change the quoted parameters")
        quote_id = args.get("quote_id")
        result = self.ledger.submit_once(
            quote_id,
            lambda: self.oauth.call_tool(self.spec.create_tool, {"quote_id": quote_id, "confirmed": True}, timeout_s=180),
        )
        return {**result, "action": "submit", "submitted": True, "auth_source": "oauth"}
