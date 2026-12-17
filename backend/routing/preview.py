import ipaddress

from .validation import domain


def preview(query, rules):
    """Evaluate the shared subset, with the same group order as a new snippet."""
    try:
        address = ipaddress.ip_address(query)
    except ValueError:
        address = None
        query = domain(query)

    for rule in rules:
        if rule.kind in ("IP-CIDR", "IP-CIDR6"):
            if address and address in ipaddress.ip_network(rule.value):
                yield rule
        elif address is None and (
            (rule.kind == "DOMAIN" and rule.value == query)
            or (rule.kind == "DOMAIN-SUFFIX" and (rule.value == query or query.endswith("." + rule.value)))
            or (rule.kind == "DOMAIN-KEYWORD" and rule.value in query)
        ):
            yield rule
