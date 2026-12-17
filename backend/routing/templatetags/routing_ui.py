from django import template

register = template.Library()


@register.filter
def filter_choices(spec, changelist):
    """Use Django's own choices so the query, ordering and other filters survive."""
    return list(spec.choices(changelist))
