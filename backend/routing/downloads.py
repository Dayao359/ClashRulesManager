import re

from django.db import transaction
from django.http import HttpResponse
from django.utils import timezone
from django.utils.http import parse_etags, quote_etag
from django.views.decorators.http import require_GET

from .mihomo import payload
from .models import Binding, Device, Release


@require_GET
def ruleset(request, key):
    match = re.fullmatch(r"Bearer ([A-Za-z0-9_-]{43})", request.headers.get("Authorization", ""))
    if not match:
        return unauthorized()
    digest = Device.digest(match[1])
    with transaction.atomic():
        binding = Binding.objects.filter(
            device__active=True, device__token_hash=digest, policy__key=key
        ).first()
        if binding is None:
            return unauthorized()
        current = Release.objects.first()
        version = current.pk if current else 0
        etag = quote_etag(f"crm-{key}-v{version}")
        if etag in parse_etags(request.headers.get("If-None-Match", "")):
            response = HttpResponse(status=304)
        else:
            body = payload(current.snapshot if current else [], key)
            response = HttpResponse(body, content_type="application/yaml; charset=utf-8")
        Binding.objects.filter(pk=binding.pk).update(
            last_request=timezone.now(), last_revision=version
        )
    response["Cache-Control"] = "private, no-cache"
    response["Vary"] = "Authorization"
    response["ETag"] = etag
    response["X-Rules-Version"] = str(version)
    return response


def unauthorized():
    return HttpResponse(status=401, headers={
        "WWW-Authenticate": 'Bearer realm="rules"',
        "Cache-Control": "no-store",
    })
