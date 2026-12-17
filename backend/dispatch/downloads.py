"""Device pulls. No control commands, account data, node data or upload routes."""
import hashlib
import json
import re

from django.db import transaction
from django.http import HttpResponse
from django.utils import timezone
from django.utils.http import parse_etags, quote_etag
from django.views.decorators.http import require_GET

from routing.downloads import unauthorized
from routing.mihomo import payload
from routing.models import Binding, Device, Release

from .layouts import assigned, current
from .models import Enrollment


def access(request):
    match = re.fullmatch(r"Bearer ([A-Za-z0-9_-]{43})", request.headers.get("Authorization", ""))
    if match:
        return Enrollment.objects.filter(
            enabled=True, device__active=True, device__token_hash=Device.digest(match[1]),
        ).first()


def downloadable(request, body, mime):
    etag = quote_etag(hashlib.sha256(body).hexdigest())
    status = 304 if etag in parse_etags(request.headers.get("If-None-Match", "")) else 200
    response = HttpResponse(body if status == 200 else b"", content_type=mime, status=status)
    response["ETag"] = etag
    response["Vary"] = "Authorization"
    response["Cache-Control"] = "private, no-cache"
    return response


@require_GET
@transaction.atomic
def manifest(request):
    client = access(request)
    if not client:
        return unauthorized()
    revision = current()
    data = dict(schema=2, revision=revision.pk, groups=assigned(revision, client.device_id))
    client.last_check = timezone.now()
    client.last_revision = revision.pk
    client.save(update_fields=["last_check", "last_revision"])
    return downloadable(request, json.dumps(data, ensure_ascii=False).encode(), "application/json")


@require_GET
@transaction.atomic
def rules(request, key):
    client = access(request)
    if not client or not any(row["key"] == key for row in assigned(current(), client.device_id)):
        return unauthorized()
    release = Release.objects.first()
    body = payload(release.snapshot if release else [], key)
    # For migrated devices record successful fetches, including cache validations.
    # V2 authorization and assignments always come from Enrollment and Revision.
    Binding.objects.filter(device_id=client.device_id, policy__key=key).update(
        last_request=timezone.now(), last_revision=release.pk if release else 0,
    )
    return downloadable(request, body, "application/yaml; charset=utf-8")
