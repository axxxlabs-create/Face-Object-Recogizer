"""Bounded private diagnostics: no request payloads, queries, or raw HTTP exception text."""
import logging, logging.handlers, threading, traceback, os, time, re
from urllib.parse import urlsplit
from collections import OrderedDict
from pathlib import Path

class PrivateRotatingHandler(logging.handlers.RotatingFileHandler):
    def _open(self):
        fd=os.open(self.baseFilename,os.O_CREAT|os.O_APPEND|os.O_WRONLY|os.O_NOFOLLOW,0o600)
        try:
            os.fchmod(fd,0o600)
            return os.fdopen(fd,'a',encoding='utf-8')
        except BaseException:
            os.close(fd); raise

class Diagnostics:
    def __init__(self, db):
        self.path=Path(db).with_name(Path(db).name+'.diagnostics.log')
        self.lock=threading.RLock()
        self.handler=None
        self.recent=OrderedDict()
    def event(self, level, component, message, exc=None, coalesce=False):
        with self.lock:
            try:
                if coalesce:
                    key=(level,component,message); now=time.monotonic()
                    previous=self.recent.pop(key,None)
                    if previous and now-previous[0]<10:
                        self.recent[key]=(previous[0],previous[1]+1); return
                    self.recent[key]=(now,0)
                    while len(self.recent)>128: self.recent.popitem(last=False)
                    if previous and previous[1]: message+=f' | {previous[1]} similar events suppressed'
                if self.handler is None:
                    self.path.parent.mkdir(parents=True,exist_ok=True,mode=0o700)
                    fd=os.open(self.path,os.O_CREAT|os.O_APPEND|os.O_WRONLY|os.O_NOFOLLOW,0o600); os.fchmod(fd,0o600); os.close(fd)
                    self.handler=PrivateRotatingHandler(self.path,maxBytes=512*1024,backupCount=3,encoding='utf-8',delay=True)
                    self.handler.setFormatter(logging.Formatter('%(asctime)sZ %(levelname)s %(message)s',datefmt='%Y-%m-%dT%H:%M:%S'))
                    self.handler.formatter.converter=__import__('time').gmtime
                if exc is not None:
                    message+=' | '+type(exc).__name__+' | '+ ' > '.join(f'{Path(f.filename).name}:{f.lineno}:{f.name}' for f in traceback.extract_tb(exc.__traceback__)[-16:])
                record=logging.LogRecord('po',level,'',0,'%s: %s',(component,message),None)
                try: self.handler.handle(record)
                finally:
                    if self.handler.stream is not None:
                        self.handler.stream.close(); self.handler.stream=None
            except OSError:
                # Diagnostics must not interrupt library operations.
                pass
    def read(self):
        with self.lock:
            chunks=[]
            for p in [Path(str(self.path)+'.'+str(i)) for i in (3,2,1)]+[self.path]:
                try:
                    with p.open('rb') as f: chunks.append(f.read(512*1024+4096))
                except FileNotFoundError: pass
            return b''.join(chunks)
    def clear(self):
        with self.lock:
            self.recent.clear()
            if self.handler: self.handler.close(); self.handler=None
            for p in [self.path]+[Path(str(self.path)+'.'+str(i)) for i in (1,2,3)]:
                p.unlink(missing_ok=True)
    def close(self):
        with self.lock:
            if self.handler: self.handler.close(); self.handler=None

SAFE_ROUTES=frozenset(('/', '/about', '/about.html', '/annotations.js', '/api/cleanup', '/api/cleanup/settings', '/api/database/reset', '/api/edit', '/api/files', '/api/group', '/api/grouping', '/api/login', '/api/logout', '/api/logs', '/api/logs/clear', '/api/logs/download', '/api/model-registry', '/api/media-repair', '/api/object-reviews', '/api/objects', '/api/objects/photo', '/api/objects/scan', '/api/objects/status', '/api/objects/stop', '/api/overview', '/api/photo', '/api/photo-reviews', '/api/photos', '/api/providers', '/api/resources', '/api/review', '/api/scan', '/api/scan-failures', '/api/scan-failures/download', '/api/scan-failures/retry', '/api/scan/stop', '/api/source-metadata', '/api/sources', '/api/training', '/api/training/samples', '/api/training/tagged', '/api/training/thumb', '/api/web-sources', '/api/web-sources/clear', '/api/web-sources/search', '/app.js', '/failures.html', '/failures.js', '/login', '/login.js', '/logs.html', '/logs.js', '/models.html', '/models.js', '/providers.html', '/providers.js', '/requirements.html', '/resources.html', '/resources.js', '/search-image', '/style.css', '/thumb/', '/training-guide.css', '/training-guide.html', '/training.js'))
SAFE_REASONS=frozenset(('A search is already in progress. Try again after it finishes.', 'A training job is running.', 'Active library photo not found.', 'Active photo not found', 'Active photo required', 'Add reviewed boxes or use background for a verified negative.', 'Ambiguous cleanup operation; files left untouched', 'Ambiguous interrupted file operation', 'An image source search is running. Try again after it finishes.', 'Automated web search is restricted to non-person images; faces were detected in this photo', 'Box is outside image.', 'Box must contain four finite normalized coordinates x,y,width,height.', 'Choose a destination folder', 'Choose a face from this group', 'Choose a local ONNX file under 64 MiB.', 'Choose a supported COCO object label', 'Choose a valid format and split.', 'Choose a valid photo and provider', 'Choose an active, scanned photo', 'Choose different groups', 'Choose folders or COCO JSON.', 'Choose the extracted dataset folder, or use Load demo dataset first.', 'Classifier must have exactly one output.', 'Cleanup item no longer exists', 'Compressed response not supported', 'Confirm automatic recoverable trash for clearly damaged images', 'Confirm clearing cached candidates', 'Confirm log deletion', 'Confirm model rights and non-person classes.', 'Confirm moving files to Trash', 'Confirm moving original files to Trash', 'Confirm non-person object/scene analysis.', 'Confirm permission and that the selected sample/crop contains no people or identity labels.', 'Confirm permission to share this non-person image and use the provider programmatically', 'Confirm rights before importing.', 'Confirm source page request', 'Confirm source rights and non-person object/scene use.', 'Confirm source rights, no people and annotation completeness for the selected task.', 'Confirm synthetic image upload', 'Database backup failed its integrity check.', 'Dataset not found', 'Demo classifiers cannot be activated on your real library.', 'Demo evaluation must stay in its synthetic dataset.', 'Demo sample conflicts with an existing split; no demo was created.', 'Destination already exists', 'Destination already exists; nothing overwritten', 'Destination belongs to another library record', 'Destination exists; nothing overwritten', 'Detection changed or was removed. Refresh the review list.', 'Detector annotations use the whole preview, not a crop.', 'Detector sample needs complete boxes or a confirmed background negative.', 'Download exceeded per-image or remaining budget', 'Duplicate/source-image split conflict; excluded to avoid leakage.', 'Each class needs at least 3 reviewed training samples and 1 validation sample.', 'Each class needs at least 3 training and 1 validation sample; more diverse examples are recommended.', 'Enter an HTTP or HTTPS source page URL without credentials', 'Evaluation requires 1–500 reviewed samples.', 'Every validation/test class must occur in training.', 'Export cancelled', 'Face engine not configured', 'Face no longer exists', 'Failure no longer exists', 'File content changed since import; operation refused', 'File is not in the expected library or Trash state', 'File is now indexed; use Photos instead', 'Free-space reserve reached', 'Group no longer exists', 'Group not found', 'HTML exceeds 512 KiB limit', 'Image missing or exceeds 12 MiB.', 'Image too large.', 'Incomplete detector annotations.', 'Insufficient space to compact safely.', 'Interrupted cleanup needs review; see Termux terminal', 'Interrupted file operation needs review', 'Interrupted file operation needs review before scanning', 'Interrupted file operation needs review. Resolve it before resetting.', 'Interrupted file operation needs review; check terminal before making more changes', 'Invalid Open Images ID or split.', 'Invalid URL or note length', 'Invalid action', 'Invalid boxes for sample.', 'Invalid cleanup action', 'Invalid credit or caption', 'Invalid dataset source or task.', 'Invalid face feature', 'Invalid face selection', 'Invalid failure ID', 'Invalid failure category', 'Invalid file action', 'Invalid initial grouping threshold', 'Invalid mean or std.', 'Invalid model action', 'Invalid object filter', 'Invalid object review action', 'Invalid object review filter', 'Invalid object scan options', 'Invalid or empty text field', 'Invalid photo ID', 'Invalid plan format.', 'Invalid provider', 'Invalid relative path', 'Invalid research status', 'Invalid review decision', 'Invalid saved grouping threshold', 'Invalid settings', 'Invalid source', 'Invalid source ID', 'Invalid source URL', 'Invalid source title or provider', 'Invalid split.', 'Item not in the expected state', 'Limit active classifiers to 3 on this device.', 'Limit local training to 1500 reviewed samples.', 'Limit: 100 saved source links per photo', 'Local training is for classifier/scene datasets.', 'Maximum 4000 cached samples reached.', 'Mean and std must each have three finite RGB values.', 'Metadata exceeds limit', 'Metadata extraction failed; see Logs', 'Model checksum mismatch', 'Model labels must include all reviewed dataset classes.', 'Model not found', 'Model too large.', 'Name must be at most 100 characters', 'Need 2–50 reviewed classes, including negatives as appropriate.', 'No active verified keeper; duplicate retained', 'No class-folder images found. Use class/images or split/class/images, or Load demo dataset.', 'No matching model classes in evaluation samples.', 'No reviewed samples to export.', 'No reviewed samples to export. Load the demo or import and approve samples first.', 'No selected boxes', 'Not eligible for automatic trash', 'Not enough free space for a database backup and reset. Free storage first; no records were changed.', 'Not enough sample slots for demo.', 'Not enough space for export.', 'ONNX file exceeds 64 MiB.', 'ONNX output does not match ordered labels or has invalid values.', 'On-device training supports classifier/scene datasets only. Export detector data for PC training.', 'Optional PicImageSearch dependency is not installed. Use browser search or install requirements-search.txt.', 'Order must contain every provider once', 'Original is missing or not a regular file', 'Original path is now indexed; nothing overwritten', 'Original split cannot be reassigned.', 'Original unavailable; restore it before retrying', 'Outside library', 'Outside selected folder', 'Path outside dataset root', 'Photo is no longer active; results not saved', 'Photo not found', 'Plan must be a local JSON under 4 MiB.', 'Please allow 15 seconds between external searches', 'Private or non-public address blocked', 'Provide 2–1000 unique class names in output order.', 'Provide the local extracted dataset folder.', 'Provider disabled', 'Recognition model changed. Use a new database.', 'Restore or otherwise resolve both Photos Trash and Cleanup Trash before resetting. No trash records were changed.', 'Review each source image license before downloading.', 'Run password setup interactively in Termux.', 'SQLite WAL unavailable. Keep the database in private Termux home storage.', 'Sample checksum mismatch', 'Sample not found', 'Search already running', 'Search in progress', 'Select 1–1000 cleanup items', 'Select 1–1000 photos', 'Select a local COCO JSON file.', 'Select a non-demo classifier or scene project.', 'Select an Open Images dataset.', 'Select at least one face', 'Set an administrator password before starting the server.', 'Source exceeds 512 KiB limit', 'Source is not HTML', 'Stop active jobs before retrying', 'Stop active photo, object or training job before scanning.', 'Stop or finish scan before cleanup', 'Stop photo/object scans before starting a training job.', 'Stop the active scan or training job before starting object recognition', 'Stop the object scan before reviewing detections', 'Stop the scan and wait for it to finish before resetting.', 'Stop the training job and wait for it to finish before resetting.', 'Symbolic links are not allowed', 'The synthetic demo is separate. Create a local dataset for your own images.', 'This catalog entry is evaluation-only.', 'This database belongs to another folder. Choose a different --db.', 'Training cache/storage limit reached. Free space or export/remove a dataset first.', 'Training crop too small.', 'Training image exceeds 20 megapixels.', 'Training needs at least two reviewed classes (maximum 50). Load the demo or review your own samples.', 'Trash is reserved', 'Type DELETE TRAINING DATASET.', 'Type DELETE to permanently delete', 'Type DELETE to permanently delete files', 'Type RESET DATABASE to confirm the library reset.', 'Unexpected download redirect', 'Unknown action', 'Unknown cleanup filter', 'Unknown provider', 'Unknown source action', 'Unknown training action', 'Use Load demo dataset to generate synthetic examples.', 'Use a public HTTPS URL without credentials', 'Use a relative destination inside the library', 'Use a relative path inside the library', 'Use a separate local dataset for real photo samples.', 'Use an existing filtered COCO JSON under 32 MiB.', 'Use an off-device filtered COCO JSON under 32 MiB.', 'Use non-person object or scene categories, not identity labels.', 'Use the original official split.', 'Validation/test contains a class absent from training.', 'Wait 15 seconds between requests', 'Wait for the training job or stop it first.', 'Wait until the scan finishes before changing files'))

def safe_route(path):
    try: route=urlsplit(path).path
    except ValueError: return "<unknown>"
    if route in SAFE_ROUTES: return route
    if re.fullmatch(r"/thumb/(photo|face)/[0-9]+",route): return "/thumb/:kind/:id"
    return "<unknown>"

def validation_reason(exc):
    if type(exc).__name__=="JSONDecodeError": return "Malformed JSON"
    if type(exc) is ValueError and str(exc) in SAFE_REASONS: return str(exc)
    return "Validation failed ("+type(exc).__name__+")"
