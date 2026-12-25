"""Validate and persist immutable history-grid artifacts before publication."""
from copy import deepcopy
from datetime import datetime, timezone
import hashlib
import json
import math
import os
from pathlib import Path
import tempfile
from zoneinfo import ZoneInfo

from taoyuan_ml.history.validation import check_digest, check_key, check_name, check_target
from taoyuan_ml.history import jobs as history_jobs

TAIPEI = ZoneInfo('Asia/Taipei')


def _number(value) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def _geometry(value) -> str:
    try:
        return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'), allow_nan=False)
    except (TypeError, ValueError):
        raise ValueError('Grid geometry is not valid JSON.') from None


def _validate_stations(metadata: dict) -> None:
    """Participating stations must be unique, located and consistent with the count."""
    stations = metadata['stations']
    if not isinstance(stations, list) or len(stations) < 3 or metadata.get('station_count') != len(stations):
        raise ValueError('Grid participating stations are missing or inconsistent.')
    seen = set()
    for station in stations:
        if not isinstance(station, dict) or set(station) != {'station_id', 'latitude', 'longitude'}:
            raise ValueError('Grid participating station entry is invalid.')
        station_id, lat, lon = station['station_id'], station['latitude'], station['longitude']
        if (not isinstance(station_id, str) or not station_id or station_id in seen
                or not _number(lat) or not _number(lon) or not (21 <= lat <= 27 and 118 <= lon <= 123)):
            raise ValueError('Grid participating station entry is invalid.')
        seen.add(station_id)


def validate_snapshot(snapshot: dict, expected_cells: list[dict], target: datetime, run_id: str) -> None:
    """Validate against canonical cell geometry and an explicit model and hour."""
    target = check_target(target)
    run_id = check_name(run_id)
    local = target.astimezone(TAIPEI).replace(tzinfo=None)
    if not isinstance(snapshot, dict) or snapshot.get('type') != 'FeatureCollection':
        raise ValueError('Grid must be a GeoJSON FeatureCollection.')
    metadata = snapshot.get('metadata')
    if not isinstance(metadata, dict):
        raise ValueError('Grid metadata is missing.')
    if metadata.get('status') == 'diagnostic_candidate':
        raise ValueError('Diagnostic candidates cannot be published as validated artifacts.')
    if (metadata.get('run_id') != run_id or metadata.get('timezone') != 'Asia/Taipei'
            or metadata.get('unit') != 'µg/m³' or metadata.get('method') != 'xgboost'
            or metadata.get('aggregation') != 'hourly' or metadata.get('cell_size_m') != 3000
            or metadata.get('grid_crs') != 'EPSG:3826' or metadata.get('schema_version') != 1):
        raise ValueError('Grid metadata does not match the requested model or contract.')
    try:
        timestamp = datetime.fromisoformat(metadata.get('timestamp', ''))
    except (TypeError, ValueError):
        raise ValueError('Grid timestamp is invalid.') from None
    if timestamp.tzinfo is not None or timestamp != local:
        raise ValueError('Grid timestamp does not match the requested local hour.')
    if 'stations' in metadata:
        _validate_stations(metadata)

    canonical = {}
    for feature in expected_cells:
        if not isinstance(feature, dict) or not isinstance(feature.get('properties'), dict):
            raise ValueError('Canonical cell set is invalid.')
        cell_id = feature['properties'].get('cell_id')
        if not isinstance(cell_id, str) or not cell_id or cell_id in canonical or feature.get('id') != cell_id:
            raise ValueError('Canonical cell IDs are invalid or duplicated.')
        if not isinstance(feature.get('geometry'), dict) or not feature['geometry'].get('type'):
            raise ValueError('Canonical cell geometry is invalid.')
        canonical[cell_id] = _geometry(feature.get('geometry'))
    features = snapshot.get('features')
    if not canonical or not isinstance(features, list) or len(features) != len(canonical):
        raise ValueError('Grid cell count does not match canonical geometry.')
    seen = set()
    for feature in features:
        if not isinstance(feature, dict) or feature.get('type') != 'Feature' or not isinstance(feature.get('properties'), dict):
            raise ValueError('Grid contains an invalid feature.')
        properties = feature['properties']
        cell_id = properties.get('cell_id')
        if not isinstance(cell_id, str) or cell_id not in canonical or cell_id in seen or feature.get('id') != cell_id:
            raise ValueError('Grid cell IDs are missing, unexpected or duplicated.')
        if _geometry(feature.get('geometry')) != canonical[cell_id]:
            raise ValueError('Grid cell geometry does not match the canonical geometry.')
        pm25 = properties.get('pm25')
        distance = properties.get('nearest_station_km')
        if not _number(pm25) or pm25 < 0 or not _number(distance) or distance < 0:
            raise ValueError('Grid contains invalid concentration or station distance.')
        if properties.get('confidence_level') not in ('high', 'medium', 'low'):
            raise ValueError('Grid confidence level is invalid.')
        seen.add(cell_id)


def store_snapshot(root: Path, snapshot: dict, expected_cells: list[dict], target: datetime,
                   run_id: str, input_version: str, geometry_version: str) -> tuple[str, str]:
    """Write content-addressed bytes without replacing any existing object.

    Hard-link creation is atomic on supported local filesystems. The storage root
    must be trusted and reside on a filesystem supporting same-volume hard links.
    """
    target, run_id = check_target(target), check_name(run_id)
    input_version, geometry_version = check_digest(input_version), check_name(geometry_version)
    value = deepcopy(snapshot)
    validate_snapshot(value, expected_cells, target, run_id)
    value['metadata'].update(input_version=input_version, geometry_version=geometry_version,
                             generated_at=datetime.now(timezone.utc).isoformat())
    data = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'),
                      allow_nan=False).encode('utf-8')
    digest = hashlib.sha256(data).hexdigest()
    key = check_key(f'{run_id}/{target:%Y%m%dT%H%M%SZ}/{digest}.geojson')
    root = Path(root).resolve()
    parent = root / run_id / f'{target:%Y%m%dT%H%M%SZ}'
    # Reject an escaping existing ancestor before mkdir can create directories.
    if not parent.resolve().is_relative_to(root):
        raise ValueError('Artifact directory escapes the storage root.')
    parent.mkdir(parents=True, exist_ok=True)
    if not parent.resolve().is_relative_to(root):
        raise ValueError('Artifact directory escapes the storage root.')
    destination = parent / f'{digest}.geojson'
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(mode='wb', dir=parent, suffix='.tmp', delete=False) as stream:
            temporary = Path(stream.name)
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        try:
            os.link(temporary, destination)
        except FileExistsError:
            if destination.is_symlink() or not destination.is_file() or hashlib.sha256(destination.read_bytes()).hexdigest() != digest:
                raise ValueError('Existing artifact does not match its content hash.') from None
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)
    return key, digest


def verify_stored(root: Path, key: str, digest: str, expected_cells: list[dict],
                  target: datetime, run_id: str, input_version: str, geometry_version: str) -> dict:
    """Re-read the stored artifact and verify its bytes, provenance and geometry."""
    check_key(key)
    check_digest(digest)
    target, run_id = check_target(target), check_name(run_id)
    if key != f'{run_id}/{target:%Y%m%dT%H%M%SZ}/{digest}.geojson':
        raise ValueError('Artifact key does not match its target, model or content hash.')
    root = Path(root).resolve()
    path = root.joinpath(*key.split('/'))
    if path.is_symlink() or not path.resolve().is_relative_to(root) or not path.is_file():
        raise ValueError('Artifact path is invalid.')
    data = path.read_bytes()
    if hashlib.sha256(data).hexdigest() != digest:
        raise ValueError('Artifact content hash mismatch.')
    value = json.loads(data)
    validate_snapshot(value, expected_cells, target, run_id)
    metadata = value['metadata']
    if (metadata.get('input_version') != check_digest(input_version)
            or metadata.get('geometry_version') != check_name(geometry_version)):
        raise ValueError('Artifact provenance does not match the requested job.')
    try:
        generated_at = datetime.fromisoformat(metadata.get('generated_at', ''))
    except (TypeError, ValueError):
        raise ValueError('Artifact generation timestamp is invalid.') from None
    if generated_at.tzinfo is None or generated_at.utcoffset() is None:
        raise ValueError('Artifact generation timestamp must include a timezone.')
    return value


def prepare_and_publish(conn, root: Path, job: dict, owner: str,
                        snapshot: dict, expected_cells: list[dict]):
    """Validate, persist, re-read, then conditionally publish a claimed job.

    A lost lease or superseded generation returns None; its immutable unreferenced
    object can be removed later by a retention-aware garbage collector.
    """
    target = job['target_time']
    model = job['model_version']
    geometry = job['geometry_version']
    input_version = job['input_version']
    key, digest = store_snapshot(root, snapshot, expected_cells, target, model, input_version, geometry)
    verify_stored(root, key, digest, expected_cells, target, model, input_version, geometry)
    snapshot_id = history_jobs.publish_verified(
        conn, str(job['job_id']), owner, job['lease_token'], key, digest,
        target_time=target, model_version=model, geometry_version=geometry, input_version=input_version)
    if snapshot_id is None:
        return None
    return {'snapshot_id': snapshot_id, 'storage_key': key, 'content_sha256': digest}
