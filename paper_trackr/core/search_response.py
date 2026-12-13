"""Validate JSON responses at the boundary of a provider search."""
import requests


def result_list(response, container, field, item_type):
    try:
        items = response.json()[container][field]
    except (ValueError, KeyError, TypeError) as exc:
        raise requests.RequestException("Invalid search response", response=response) from exc
    if not isinstance(items, list) or not all(isinstance(item, item_type) for item in items):
        raise requests.RequestException("Invalid search results", response=response)
    return items
