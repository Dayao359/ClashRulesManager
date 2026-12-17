"""Render a portable Verge extension without importing any proxy configuration."""
import json
from pathlib import Path

from .models import VergeImport


def imported_matches():
    return [match for batch in VergeImport.objects.values_list("matches", flat=True)
            for match in batch]


def verge_script(bindings, base_url, token, matches, interval=300):
    mappings = {b.policy.key: b.target or b.policy.target for b in bindings}
    # Targets are device-specific. Only disclose matches for the selected groups.
    legacy = sorted({
        f"{kind},{value},{mappings[key]}" for key, kind, value in matches if key in mappings
    })
    values = {
        "base": base_url, "token": token, "interval": interval,
        "groups": list(mappings.items()), "migrated": legacy,
    }
    template = Path(__file__).with_name("verge.js").read_text(encoding="utf-8")
    return template.replace("__CRM_SETTINGS__", json.dumps(values, ensure_ascii=True))
