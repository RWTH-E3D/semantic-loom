"""Portable, in-memory Semantic Loom backups. User filenames are metadata only."""

import hashlib
import io
import json
import re
import zipfile
import zlib

FORMAT = "semantic-loom/backup/1"
LIMIT = 100 * 1024 * 1024
MAX_FILES = 4096


class TooLarge(ValueError):
    """The request or its expanded archive exceeds the backup budget."""


def _check_size(size):
    if size > LIMIT:
        raise TooLarge("Backup exceeds 100 MiB")


def _json(value):
    return json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode()


def _validate(body):
    def named(row, key):
        return isinstance(row, dict) and isinstance(row.get(key), str) and row[key].strip()

    if not named(body, "name"):
        raise ValueError("Missing backup name")
    project = body.get("project")
    if (not isinstance(project, dict) or project.get("format") != "semantic-loom/1"
            or not isinstance(project.get("metadata"), dict)):
        raise ValueError("Invalid backup project")
    datasets, rules, active = body.get("datasets"), body.get("rules"), body.get("active")
    if not isinstance(datasets, list) or not isinstance(rules, list):
        raise ValueError("Missing backup datasets or rules")
    if len(datasets) + len(rules) + 2 > MAX_FILES:
        raise TooLarge("Too many backup files")
    valid_indices = range(len(datasets)) if datasets else (-1,)
    if type(active) is not int or active not in valid_indices:
        raise ValueError("Invalid active dataset")
    for ds in datasets:
        if (not named(ds, "name") or not isinstance(ds.get("turtle"), str)
                or not isinstance(ds.get("created"), bool)
                or "defaultPrefix" not in ds or not isinstance(ds["defaultPrefix"], str | None)
                or not isinstance(ds.get("prefixes"), dict)
                or not all(isinstance(v, str) for v in ds["prefixes"].values())):
            raise ValueError("Invalid dataset in backup")
    bound = project.get("bound_rules", [])
    if not isinstance(bound, list):
        raise ValueError("Invalid bound rules")
    texts = {}
    for rule in rules:
        if not named(rule, "id") or not isinstance(rule.get("text"), str) or rule["id"] in texts:
            raise ValueError("Invalid or duplicate rule in backup")
        texts[rule["id"]] = rule["text"]
    for entry in bound:
        if not named(entry, "id") or not named(entry, "name") or entry["id"] not in texts:
            raise ValueError("Missing or duplicate bound rule in backup")
        text = texts.pop(entry["id"])
        if entry.get("sha256") and hashlib.sha256(text.encode()).hexdigest() != entry["sha256"]:
            raise ValueError("Bound rule SHA-256 mismatch")
    if texts:
        raise ValueError("Unexpected rule in backup")


def _members(manifest):
    """Use positional names so equal display names and arbitrary IDs round-trip."""
    for group, field, suffix in (("datasets", "turtle", "ttl"), ("rules", "text", "txt")):
        rows = manifest.get(group)
        if not isinstance(rows, list) or not all(isinstance(row, dict) for row in rows):
            raise ValueError(f"Invalid {group} in backup manifest")
        for i, row in enumerate(rows):
            yield f"{group}/{i}.{suffix}", row, field


def build(body, parse_turtle):
    _validate(body)
    manifest = {"format": FORMAT, "name": body["name"], "active": body["active"],
                "datasets": [dict(ds) for ds in body["datasets"]],
                "rules": [dict(rule) for rule in body["rules"]]}
    files = {"project.json": _json(body["project"])}
    for path, row, field in _members(manifest):
        files[path] = row.pop(field).encode()
        if field == "turtle":
            row.pop("data", None)
            parse_turtle(files[path])
    manifest["sha256"] = {path: hashlib.sha256(data).hexdigest() for path, data in files.items()}
    files["manifest.json"] = _json(manifest)
    _check_size(sum(map(len, files.values())))
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for path, data in files.items():
            archive.writestr(path, data)
    _check_size(buffer.tell())
    return buffer.getvalue()


def _read(raw):
    _check_size(len(raw))
    # Bound central-directory allocation before ZipFile constructs ZipInfo objects.
    if raw.count(b"PK\x01\x02") > MAX_FILES:
        raise TooLarge("Too many backup files")
    try:
        with zipfile.ZipFile(io.BytesIO(raw)) as archive:
            entries = archive.infolist()
            if len({item.filename for item in entries}) != len(entries):
                raise ValueError("Duplicate backup member")
            _check_size(sum(item.file_size for item in entries))
            files = {}
            for item in entries:
                if not re.fullmatch(r"(manifest|project)\.json|datasets/[0-9]+\.ttl|rules/[0-9]+\.txt", item.orig_filename):
                    raise ValueError("Unexpected backup member")
                if (item.flag_bits & 1
                        or item.compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED)
                        or item.external_attr >> 28 == 10):
                    raise ValueError("Unsupported backup member")
                # Never extract paths. ZipExtFile bounds output by the declared size.
                data = archive.read(item)
                if len(data) != item.file_size:
                    raise ValueError("Truncated backup member")
                files[item.filename] = data
            return files
    except (zipfile.BadZipFile, zlib.error, NotImplementedError, EOFError, OSError) as exc:
        raise ValueError("Invalid backup ZIP") from exc


def restore(raw, inspect_turtle):
    files = _read(raw)
    if "manifest.json" not in files:
        raise ValueError("Missing backup manifest")
    manifest = json.loads(files.pop("manifest.json").decode())
    if not isinstance(manifest, dict) or manifest.pop("format", None) != FORMAT:
        raise ValueError("Unsupported backup format")
    hashes = manifest.pop("sha256", None)
    if hashes != {path: hashlib.sha256(data).hexdigest() for path, data in files.items()}:
        raise ValueError("Missing, unexpected or corrupt backup member")
    if "project.json" not in files:
        raise ValueError("Missing backup project")
    manifest["project"] = json.loads(files.pop("project.json").decode())
    for path, row, field in _members(manifest):
        if path not in files:
            raise ValueError(f"Missing backup member {path}")
        row[field] = files.pop(path).decode()
    if files:
        raise ValueError("Unexpected backup members")
    _validate(manifest)
    for ds in manifest["datasets"]:
        ds["data"] = inspect_turtle(ds["turtle"].encode())
    return manifest
