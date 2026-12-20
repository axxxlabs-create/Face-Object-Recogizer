"""Read-only model inventory and bounded local detector timing diagnostics."""
import statistics
import time
from object_models import MODELS, verify, Detector


def inventory(training):
    with training.connect() as c:
        paths = training.path_registry(c)
        active = {r[0] for r in c.execute('SELECT model FROM active')}
        custom = [dict(r) for r in c.execute('SELECT id,name,kind,sha,created,length(payload) AS bytes FROM models ORDER BY id DESC')]
    for row in paths:
        key = row['key']
        if key in MODELS:
            m = MODELS[key]
            row.update(expected_sha=m['sha'], expected_bytes=m['size'], source=m['url'], categories=80, input_size=416 if key=='nanodet' else 640)
            # Avoid repeated full weight hashing on web page loads.
            row['status'] = 'Size matches; checksum not checked' if row['size_matches'] else 'Missing or size mismatch'
        else:
            row['status'] = 'Present; inference not checked' if row['present'] else 'Missing'
    for row in custom:
        row['active'] = row['id'] in active
    return {'builtins': paths, 'custom': custom}


def benchmark(key, runs=3):
    if key not in MODELS or not 1 <= runs <= 10:
        raise ValueError('Select a built-in detector and 1–10 runs')
    from PIL import Image
    start = time.perf_counter()
    detector = Detector(key)  # verifies SHA before loading
    load_ms = (time.perf_counter()-start)*1000
    image = Image.new('RGB', (320,240))
    detector.detect(image, .35)  # warm-up
    times = []
    for _ in range(runs):
        start = time.perf_counter()
        detector.detect(image, .35)
        times.append((time.perf_counter()-start)*1000)
    return {'model': key, 'runs': runs, 'load_ms': round(load_ms,2), 'median_ms': round(statistics.median(times),2), 'min_ms': round(min(times),2), 'max_ms': round(max(times),2), 'fixture':'blank RGB 320x240; timing only, not accuracy'}
