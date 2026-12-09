"""Entry selections and stable, cumulative download receipts within one paid task."""
import json
from media import Failure


def entry_numbers(row):
    return [e['n'] for e in json.loads(row['choices']).get('entries', []) if e.get('kind') in ('image', 'video')]


def completed(row):
    return {f['entry'] for f in json.loads(row['files']) if 'entry' in f}


def requested(row):
    selected = json.loads(row['download_entries'])
    if selected: return selected
    # Resume jobs queued by the previous API version or the legacy single-entry client.
    return [n for n in entry_numbers(row) if not row['entry'] or n == row['entry']]


def selection(row, data):
    choices = json.loads(row['choices']); available = entry_numbers(row)
    if not available: raise Failure('no_media')
    if 'entries' in data:
        values = data['entries']
        if (not isinstance(values, list) or not 1 <= len(values) <= 48 or
                any(type(n) is not int or n not in available for n in values) or len(set(values)) != len(values)):
            raise Failure('bad_selection')
    else:
        value = data.get('entry', 0)
        if type(value) is not int or value not in available + ([0] if choices.get('album') else []):
            raise Failure('bad_selection')
        values = available if value == 0 and choices.get('album') else [value]
    quality = data.get('quality', '')
    if quality not in ['', *[q['label'] for q in choices.get('qualities', [])]]: raise Failure('bad_selection')
    return [n for n in available if n in values], quality


def failure_fields(row, error):
    errors = json.loads(row['download_errors'])
    errors.update({str(n): error for n in requested(row) if n not in completed(row)})
    state = 'ready' if json.loads(row['files']) else 'select' if entry_numbers(row) else 'failed'
    return {'state': state, 'error': error, 'download_errors': json.dumps(errors)}
