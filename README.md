# People Organizer — v1.10.11 source

**Latest repository hotfix:** legacy `scan_failures` schema migration for the
`no such column: kind` startup error. See [MIGRATION-NOTE.md](MIGRATION-NOTE.md).

This repository contains application source and tests. Downloadable installer
ZIPs and Debian packages have not been published as GitHub releases. The
application's local database, photos, face embeddings, and private logs are
not included. Keep the server local and do not publish your personal media.

---

# People Organizer 1.9.5

A standalone, local-first, mobile-responsive web application inspired by the People grouping workflow of Google Photos. This is a prototype, not a Google product. Use only your own authorized photo collection with the consent of depicted people for biometric processing. It does not identify people from the internet, look up strangers, connect face groups to public profiles, or publish anything. The optional web provenance feature is only for authorized non-person images; local organization works without it.

## What's new in 1.9.5 — Prerequisites and Debian packages

- Authenticated **Requirements** page at `/requirements.html`, linked from About, Training guide and navigation.
- Read-only prerequisite checker and stable command `people-organizer` for installed packages.
- Separate Debian/Ubuntu and native Termux packages; no automatic model downloads, service start, home-directory changes, pip installs or data deletion during package installation/removal.
- See `PACKAGE-INSTALL.md` for commands and limitations.

## What's new in 1.9.4 — About and developer information

- Open **About** in the main navigation, or `/about.html` after signing in. The page shows the current application version, developer/distributor **Sean Ax**, contact **axxxlabs@gmail.com**, and location **Orange County, California, USA**.
- The contact link opens the device's email application; no mail or telemetry is sent automatically. The page includes a feature summary, local privacy notes, technology acknowledgments, and a link to the Training Center guide. It uses the existing authenticated, local documentation styling and requires no new dependencies or database changes.
- These credits identify the developer/distributor as supplied; they do not change third-party component licenses.

## What's new in 1.9.3 — Training guide and detection overlays

- The Training Center links to an administrator-only, locally hosted, mobile-friendly HTML guide at `/training-guide.html`. It covers setup, forms, import, review, annotation geometry, training, evaluation, model management, dataset catalog, export and troubleshooting. No external styles or scripts are loaded.
- People group galleries and full-screen viewers draw cyan boxes around the selected group's assigned faces (not whole bodies). Object galleries and full-screen viewers draw amber boxes with class and score for the selected detector/category; All analyzed displays all saved detections. Existing object catalog responses include the relevant saved regions in one bounded query. No rescan or database migration is required.
- Boxes on/off is a remembered browser preference. Fit/Fill and gallery size use the stored preview geometry, including crop offsets. Predictions are overlays only: original images and JPEG previews remain unchanged. Image-level custom classifier predictions have no boxes. Review all detection claims manually.
- Upgrade using the commands below. Existing paths, weights, training data and preferences remain intact.

## What's new in 1.9.2 — Pending review count

- The Review navigation tab and Review heading display the number of unresolved group-pair suggestions in the existing review scope. The count includes candidates beyond the 80 cards shown, but only within the existing first 250 visible groups; the page explicitly describes this limitation.
- Counts refresh after library actions, when opening a view, and approximately every 10 seconds while the page is visible. Refresh list reloads the current suggestion cards. Same/Different decisions recalculate the count; Not sure temporarily hides a card without resolving it. No change to recognition models, thresholds, review matching, or data schema.
- Training also shows the total unreviewed sample count across datasets and per-dataset counts in the selector. These are separate from group-pair suggestions.
- Existing `/api/review` responses remain compatible. Authenticated `/api/review?count=1` provides metadata only, and `?summary=1` includes the current cards.
- Upgrade as below using the 1.9.2 ZIP. Existing databases, weights, settings and training work are retained.

## What's new in 1.9.1 — Saved model paths and training examples

- Training shows the actual configured YuNet/SFace paths from the launcher and the NanoDet/YOLOX paths from the existing object-model cache. It records them in the private training database without copying weights. Presence/size checks are not checksum or accuracy tests; use `python object_models.py check all` for a local inference smoke test.
- Validated import paths and successful form settings are remembered separately for each dataset. Successful ONNX classifier imports remember the exact source path, ordered classes and preprocessing; no detector is substituted for a classifier. Rights confirmations are never pre-checked.
- **Training → Load demo dataset** generates 20 synthetic examples (red circles and blue squares) locally, already labeled and split into 12 train, 4 validation and 4 test examples. Select Train classifier, Evaluate, or Export reviewed ZIP. This demonstrates the workflow only; demo models cannot be activated on real photos. Delete the demo dataset separately to regenerate it. No downloaded images or personal photographs are used.
- A private `training-imports` directory is created beside the database for real dataset imports. It is an actual directory but initially empty; use an existing class/images or split/class/images folder, or a filtered COCO JSON plus its image folder. The server rejects missing or empty folders and export/train requests without sufficient reviewed samples before launching jobs. Expected input errors no longer produce a terminal traceback.
- Library reset still preserves the separate training database, stored model paths and saved form settings. Existing model weights, originals and launch paths remain unchanged. No new dependencies.

## What's new in 1.9.0 — Training Center

The dataset research is applied as a new private Training tab. Existing NanoDet and YOLOX-S remain unchanged. No additional pip dependency, full public dataset, or pretrained specialist model is installed automatically. This release adds a working lightweight classifier trainer and an off-device dataset preparation workflow, not a new general-purpose deep detector.

### Upgrade from 1.8.0 or 1.9.0 (Termux)

Stop the server with Ctrl+C and back up the database. Keep your existing launcher's folder and model paths. Download the 1.9.5 ZIP to Downloads, then:

```bash
cd "$HOME"
unzip -o "$HOME/storage/downloads/PeopleOrganizer-1.9.5.zip"
sed -i.bak -E 's/PeopleOrganizer-1\.[0-9]+\.[0-9]+/PeopleOrganizer-1.9.5/g' "$HOME/facial.sh"
bash "$HOME/facial.sh"
```

Open http://127.0.0.1:8771/ and sign in. Existing files, credentials, photo IDs, detector results and settings are retained. Training data is kept in a separate private SQLite file beside the library database (`library.sqlite3.training.sqlite3` by default), not in the photo index. Back up both databases while the server is stopped. Library reset leaves training data and model versions intact; delete datasets separately if you need to erase their cached examples. Exported ZIPs and backups also require separate removal. Cache data is not encrypted by the application.

### Create and train a small project

1. Training → New dataset. Choose Authorized local images, classifier (or scene), and record usage rights. Use non-person objects, for example tools versus containers, including representative negative examples. Do not use names, identities, face crops or datasets of faces.
2. In a photo's Objects panel, choose Save training example. Enter the reviewed category and optional crop (normalized x,y,width,height), or import an already extracted `train/class/image.jpg`, `val/class/image.jpg`, `test/class/image.jpg` folder. Unsplit local folders may use deterministic automatic splits. Imported samples remain pending until manually reviewed. Public data must retain its official split. Crops are generated from the existing photo preview; the original file is not modified.
3. Review imported samples, remove erroneous labels and fill in boxes if using a detector project. Boxes use JSON with normalized coordinates, e.g. `[{"label":"drill","box":[0.1,0.2,0.5,0.5]}]`. Classifier training uses reviewed labels, not unreviewed automatic detections. For detector data, verify all target objects or mark a confirmed background negative.
4. Collect at least 3 training and 1 validation image per class (prefer 30–100 diverse training examples and 10–30 validation examples per class). Add test examples reserved for final evaluation. Inspect split counts; duplicate samples may be skipped or rejected, so balance is not guaranteed. SHA-256 and a 64-bit difference hash screen for duplicates; the split guard also tracks the original image digest so crops of the same input cannot cross splits. The hash is heuristic and can miss near-duplicates. Avoid different photographs of the same capture/session crossing splits where possible.
5. Train classifier. The local ridge classifier fits spatial RGB, histogram and gradient features (no pretrained embeddings or neural-network fine-tuning). Fits only training data, reports validation accuracy and per-class recall, and stores a version with a training manifest hash. Inspect validation metrics before manually activating a model. Use Evaluate on reviewed test-split samples only, including separate evaluation-only datasets. Never repeatedly tune on held-out test results.
6. From the photo's Objects panel, run active classifiers explicitly on authorized non-person content. Saved predictions can be browsed by label from the Training tab. Margins are raw scores, not calibrated probabilities. To roll back, activate an earlier version. Up to three projects can have an active classifier. Predictions do not automatically become reviewed training labels.

### Dataset sources and budget

The catalog records official links and cautions for Open Images V7, LVIS, COCO, Places365, Fashionpedia, Oxford-IIIT Pet, Food-101, DocLayNet, Caltech-101, PASCAL VOC, Objects365 and ImageNet. It does not bundle or automatically retrieve these archives. Open Images supports class-selective download plans. LVIS, Fashionpedia and DocLayNet can use filtered COCO JSON subsets; other classification sources can be reduced to class/split folders off-device. COCO and LVIS overlap and should not be presented as independent evaluation of COCO-trained models. Caltech, COCO, DocLayNet and VOC entries are evaluation-only in this release; Objects365 and ImageNet are also restricted to manual evaluation-only projects, subject to their access and usage terms. No dataset license is a blanket grant of rights to third-party photographs. Verify permitted use before importing or exporting.

- Default 700 MiB training database cap and 500 MiB free-space reserve; guard includes room for transactions. Up to 4000 cached examples, up to 1500 reviewed samples per local training run, 640-pixel JPEG copies, source input limited to 12 MiB and 20 megapixels. Exports are separate files and count toward actual free disk space. Compaction is explicit and may be blocked until enough space is free. SQLite file size can stay high after deletion; compact when safe.
- Large datasets, metadata CSVs and detector fine-tuning belong on a PC/GPU. Start smaller (e.g. 2–5 non-person categories and 30–50 images per class). No automatic download runs at startup. No archive extraction inside the app; import trusted, already extracted and filtered files. Never extract an untrusted archive without reviewing members and checking paths, symlinks and uncompressed size.

### Open Images selective workflow

Download the official class description CSV, bounding box CSV for the desired official split, and corresponding image metadata CSV from https://storage.googleapis.com/openimages/web/download_v7.html (prefer a PC because metadata may be very large). Use matching splits and the exact official category names or IDs. Example:

```bash
python dataset_plan.py --class-file classes.csv --boxes validation-boxes.csv --metadata validation-metadata.csv --classes 'Drill,Sunglasses' --split validation --per-class 20 --out plan.json
```

The planner streams metadata, deterministically selects a bounded number of IDs, stores normalized boxes, source/license/author metadata and estimated original size. These are candidate sizes, not guaranteed mirror sizes. Inspect each source license and mark only verified records `"license_verified": true` in the JSON. Transfer the plan to Termux. In Training, create an Open Images project, choose Download ID plan, provide the local JSON path and choose a small network byte budget. The downloader uses the official public S3 image bucket, sequential downloads, no API key, limits per-image and total download sizes, and imports pending samples for review. No private images are uploaded. A live public-bucket download was not exercised in this environment. Use manual local imports if the provider changes or is unavailable.

### Export, off-device training, and model import

Export reviewed ZIP makes a dataset snapshot with image copies, source rights metadata, source/content hashes, manifest, split lists and checksums. Detector projects include COCO JSON and normalized YOLO labels, explicit contiguous class order and a data YAML. Preserve evaluation splits and check source rights before transferring. Classification projects include split image folders plus manifest labels; reorganize according to the chosen PC training framework. The app does not train detectors, automatically export an ONNX from the local ridge model, run a PC/GPU training pipeline, or download pretrained Places365/pet/food/fashion weights. For off-device classifiers, export an OpenCV-compatible ONNX with one ordered class-vector output, square RGB input, and known 0–1 normalization. Use Import ONNX classifier with the exact labels/preprocessing (maximum 64 MiB). A blank-image forward pass is required before registration. The app cannot infer the semantic class order automatically. Imported detectors, arbitrary model architectures, segmentation masks/attributes, automatic active-learning queue, pretrained embedding training, and batch custom-classifier scans are not implemented. Use pending-review and manual sample selection for iterative improvements. Actual ONNX runtime compatibility and Android rendering must be checked on the device.

## What's new in 1.8.0 — local object recognition

Two optional CPU-based ONNX detectors from OpenCV Zoo are supported. NanoDet-m-plus (416 × 416, 3.8 MB) is recommended for mobile; YOLOX-S (640 × 640, 35.9 MB) is a larger alternative. Both use the same 80 COCO object classes, including animals, vehicles, furniture and everyday items. They predict object categories, not individual identities, scene descriptions or brands. Neither requires a new Python library beyond the existing OpenCV, NumPy and Pillow environment.

### Upgrade and install model weights

Stop the old server, back up the existing database, and run in Termux:

```bash
cd "$HOME"
unzip -o "$HOME/storage/downloads/PeopleOrganizer-1.8.0.zip"
cd PeopleOrganizer-1.8.0
python object_models.py install nanodet
python object_models.py check nanodet
sed -i.bak -E 's/PeopleOrganizer-1\.[0-9]+\.[0-9]+/PeopleOrganizer-1.8.0/g' "$HOME/facial.sh"
bash "$HOME/facial.sh"
```

Optional second detector (stop the server if memory is limited):

```bash
cd "$HOME/PeopleOrganizer-1.8.0"
python object_models.py install yolox
python object_models.py check yolox
python object_models.py status all
```

Weights are not included in the ZIP. The installer downloads only the chosen public ONNX file to `~/.cache/people-organizer/objects`, verifies the published byte length and SHA-256 before replacing an existing file, and checks free storage. No photos are sent to the model host. A model is checksum-verified again before loading. The `check` command runs a blank-image inference locally; it is a runtime smoke test, not an accuracy measurement. If download or inference fails, continue using the existing organizer without object recognition. Do not reinstall OpenCV or compile lxml to use this feature. Upstream sources: [NanoDet model and license](https://huggingface.co/opencv/object_detection_nanodet), [YOLOX model and documentation](https://huggingface.co/opencv/opencv_zoo/tree/main/models/object_detection_yolox), [OpenCV Zoo](https://github.com/opencv/opencv_zoo). Review the corresponding upstream licenses for any redistribution of weights.

### Using object recognition

- Open **Objects**, select the installed detector, set confidence (10–90%, initially 35%), and choose **Scan pending / changed threshold**. This analyzes existing 800-pixel previews, including photos imported by earlier versions. There is no face rescan or database reset. New imports can be processed by running the pending scan again.
- Click an object label to filter the gallery by detected category. The No detections filter displays analyzed photos with no objects reported. This does not prove an object is absent. Each model stores separate results, including the threshold and bounding boxes. Switch models to compare their independent results. Use **Rescan all** to replace the selected model's previous detections. Stop cancels after the current image; run the pending scan to resume. One photo or object scan may run at a time to limit resource contention. Scan errors are reported in the status and terminal.
- Open any active photo and tap **Objects → Analyze this photo** for a single-image analysis. Its panel lists labels and confidence scores. Scores are not calibrated accuracy estimates. Small objects and unusual views may be missed, particularly in thumbnails.
- Object results are private SQLite records associated with the photo ID. Moves and Trash/restore preserve them; permanent deletion and database reset remove them from the active catalog. Reset is blocked while an object scan is active; pre-reset backups retain the old detections. No file modifications occur during object inference. No cloud inference, face matching changes or automatic online identification are introduced.
- Test status: nine new tests cover decoding synthetic tensors, mocked inference, threshold changes, per-photo and bulk indexing, resume, model separation, lifecycle and input validation. Actual downloaded model inference and Android UI rendering have not been tested in the development environment. The provided `check` command is the on-device verification step. Model presence in the UI checks file size; full SHA-256 validation occurs when the model loads.

## What's new in 1.7.1 — database reset

- Sign in as admin, open **Library → Database reset → Reset database…**, type `RESET DATABASE` exactly, and choose **Back up and reset**. This is a catalog reset, not a deletion of photos from storage.
- Clears indexed photos and thumbnails, face features and groups, names and corrections, rejected comparisons, saved source links, research status/results, and duplicate/corruption audit candidates. It keeps the administrator password, configured photo root, model identity and grouping threshold. Automatic corrupt-image Trash is switched off. The backup contains the previous complete database, including private face data and administrator password hash.
- Restore anything you want to keep from **Photos → Trash** and **Delete → Cleanup Trash** before resetting. The operation refuses to run while either has records, or an interrupted file operation, scan, or another HTTP write/search is active. No files in storage are moved or deleted by reset. Existing previously moved files stay in their current folders.
- A consistent SQLite snapshot is created in the same directory as the database, with a filename such as `library.sqlite3.before-reset-YYYYMMDD-HHMMSS-*.sqlite3`, private permissions and a quick integrity check. A conservative free-space check requires room for the backup and reset transaction (twice the database’s allocated page bytes plus 16 MiB). If backup creation fails, the reset does not proceed. The operation is atomic for database records. Reset does not compact the database, securely erase data or remove earlier backups; a backup uses additional disk space.
- All existing sign-ins are revoked after a successful reset. Close other organizer tabs, sign in again and use **Library → Scan / rescan** to rebuild the index from the current photo folder. Old names and corrections will not be recovered by scanning. The new operation requires no new Python dependencies. No need to reinstall PicImageSearch, lxml or OpenCV for this upgrade.

### Recover the pre-reset catalog if needed

Stop the server first and close all other users of the SQLite database. This restores metadata only; it cannot undo file moves or deletions performed after the backup. Preserve the current DB first. From the new release directory, use the Python SQLite backup API to copy a selected snapshot into the existing DB, not a raw copy over a live WAL database. Replace both paths below with the exact paths printed by the app (or the actual custom `--db` path). Never delete the `-wal`, `-shm` or instance lock files to bypass locking.

```bash
cd "$HOME/PeopleOrganizer-1.8.0"
python - "$HOME/.local/share/people-organizer/library.sqlite3" \
  "/exact/path/to/library.sqlite3.before-reset-....sqlite3" <<'PYCODE'
import os, sqlite3, sys, tempfile
from pathlib import Path
from contextlib import closing
from admin_auth import database_lock
os.umask(0o077)
db, snapshot = [Path(x).expanduser().resolve() for x in sys.argv[1:]]
if db == snapshot or not db.is_file() or not snapshot.is_file():
    raise SystemExit('Select two different existing database files.')
with open('/dev/tty', 'r') as tty:
    print('Type RESTORE DATABASE to replace the catalog: ', end='', flush=True)
    if tty.readline().strip() != 'RESTORE DATABASE':
        raise SystemExit('Cancelled')
with database_lock(db):
    with closing(sqlite3.connect(snapshot.as_uri()+'?mode=ro', uri=True)) as src:
        if src.execute('PRAGMA quick_check').fetchone() != ('ok',):
            raise SystemExit('Snapshot is not readable.')
        with closing(sqlite3.connect(db)) as dest:
            fd, saved = tempfile.mkstemp(prefix=db.name+'.before-restore-', suffix='.sqlite3', dir=db.parent)
            os.close(fd)
            with closing(sqlite3.connect(saved)) as old:
                dest.backup(old)
                if old.execute('PRAGMA quick_check').fetchone() != ('ok',):
                    raise SystemExit('Could not back up current catalog.')
            print('Current catalog backed up at:', saved)
            src.backup(dest)
            print('Restored:', db)
PYCODE
```

## What's new in 1.7.0 — optional structured web provenance

This experimental adapter uses [PicImageSearch](https://github.com/kitUIN/PicImageSearch) (MIT-licensed upstream dependency, not bundled). It accepts a selected non-person image, asks one provider for source-page candidates, and displays the results within the existing Search image panel. Local organization, admin login and the old browser/share flow work even without the optional dependency. No API key is requested. Provider web interfaces are unofficial and can break; do not assume that programmatic use of a consumer website is authorized just because it requires no key.

### Install the optional dependency

Stop the old server (Ctrl+C), ensure no other instance is running, and back up your database and original photos. Extract the release and use the same Python environment and library as before:

```bash
cd "$HOME"
unzip -o "$HOME/storage/downloads/PeopleOrganizer-1.8.0.zip"
cd PeopleOrganizer-1.8.0
"${PYTHON:-python}" -m pip install -r requirements-search.txt
sed -i.bak -E 's/PeopleOrganizer-1\.[0-9]+\.[0-9]+/PeopleOrganizer-1.8.0/g' "$HOME/facial.sh"
bash "$HOME/facial.sh"
```

`requirements-search.txt` pins PicImageSearch 3.12.11, whose documented Python interface was used for the adapter. Native Android compatibility of dependencies (including lxml) is not verified. If installation fails, leave the existing OpenCV environment intact and use browser search. The module is optional; the organizer starts without it. The source library and service code were reviewed, but the package could not be installed in the development environment; all provider requests in tests are mocked, not live. Check current provider terms before using the optional feature. Relevant documents: [Google terms](https://policies.google.com/terms), [Google automated search policy](https://developers.google.com/search/docs/essentials/spam-policies), [TinEye terms](https://tineye.com/legal), [Yandex terms](https://yandex.com/legal/termsofuse/en/), [Microsoft services agreement](https://www.microsoft.com/servicesagreement). Use the automated adapter only with the relevant provider's permission; use normal browser search otherwise.

### Usage

1. In Photos, open a scanned, active image of an object, landscape, artwork or other non-person subject. Tap Search image.
2. Under Find source pages in this app, choose Bing, Google Lens, TinEye or Yandex. Confirm you may share the non-person image and use that provider programmatically, then confirm the upload dialog. The server rejects photos with any recorded face detections, including excluded faces. Detection can miss people, so the administrator must also check the entire image. No face crops, identity search, social profile harvesting, bulk or background searches are supported.
3. The request sends only a newly encoded 800-pixel JPEG preview to the selected provider using the optional library. No original filename, photo ID, EXIF, credentials, face embeddings or local server URL is deliberately sent. Providers may retain images. HTTPS and provider-domain restrictions are enforced. Access-denied responses, rate limits and verification redirects stop the request; there is no CAPTCHA handling, proxy rotation, cookie harvesting, or automatic retry. Only one search can run at a time, with a 15-second cooldown after each attempt and a 35-second async timeout. The UI does not load remote thumbnails or visit source pages automatically.
4. Review candidate page titles, publisher/domain, links, provider and match classification. Bing uses pages containing the image, Lens uses its exact-match mode, TinEye uses reported copies, and Yandex results are labeled unverified. These are provider claims, not verified originals. Unavailable/empty responses are not proof that no matches exist. Up to 40 unique candidate pages per provider and photo are kept. Click Use link to populate the existing source form and then Save source to keep a manually reviewed link; confirm research status manually. Previously successful results are kept when a new attempt is empty or fails (the timestamp/status refer to the latest attempt).
5. The result cache persists by stable photo ID across file moves and Trash/restore. Clear cached results removes only the optional search records; manually saved links remain. Permanent photo deletion cascades to both. A new SQLite schema is created automatically; no rescan required. Existing grouping rules and named groups are unchanged.

If an engine fails or is not authorized, use the existing user-initiated browser/share options for legitimate image provenance, or enter a known source URL manually. No guarantee is made that any third-party scraper returns useful live results. No automatic remote thumbnails are loaded; candidate links open in your browser when clicked.

## What's new in 1.6.1 — API-less image provenance

- Open an active photo and tap **Search image**. The compact panel prepares a local JPEG preview (up to 800 pixels per side, without original EXIF). Opening the panel sends nothing to external services.
- **Share / visual search** opens the system share chooser if supported. Choose a visual-search app if offered. The file is prepared locally before the share tap to preserve user activation. No API key, tunnel, or automatic upload.
- Otherwise tap **Download copy**, open Google Lens, TinEye, Bing or the optional Yandex Images link, and choose the JPEG. In Android Chrome, long-press the displayed photo and choose Search image with Google Lens if available. Only share images you have permission to send. Providers may retain/process uploaded images. The purpose is whole-image provenance and context, not identifying unknown people. Stripping EXIF does not anonymize the image. Delete downloaded copies manually when no longer needed.
- Return to save the source page URL, optional page title, provider and notes. Research status is a manual label: Not searched, Searched, Possible source, Confirmed source or No match. Source records and research status use stable photo IDs and survive moves, trash and restoration; permanent deletion cascades to those records. Migration is automatic, no rescan needed.
- Results stay on provider websites/apps. No undocumented upload endpoints, scraping, provider results embedding, automated identity lookup or server-triggered Android intents. Actual Android share targets and rendering must be verified on the device. No new Python dependencies.

Provider documentation: [Chrome Lens](https://support.google.com/chrome/answer/15086890), [TinEye FAQ](https://www.tineye.com/faq), [Bing Visual Search](https://support.microsoft.com/en-us/bing/using-bing-visual-search), [Web Share specification](https://www.w3.org/TR/web-share/). TinEye prohibits automated consumer searches: [terms](https://tineye.com/legal).

## What's new in 1.6.0 — Delete page, duplicate cleanup and group file management

- **Delete → Scan / audit** discovers exact byte-for-byte duplicates and damaged/unreadable images during the normal recursive scan. Previously imported files are not re-grouped. Older libraries automatically receive the cleanup table; run a fresh scan to discover copies skipped by previous releases.
- In Delete, filter All, Duplicates, Corrupt, Unreadable or Cleanup Trash. Exact duplicate copies are grouped by SHA-256 and show the indexed keeper path and preview. The original indexed photo keeps its ID, face assignments, name links and saved source pages. A missing, changed, or trashed keeper blocks duplicate removal; this release does not choose a replacement keeper or find visually similar re-encodes.
- Auto select applies to the displayed page (100 files). Rules: all exact copies, copies beside their keeper, copy-style filenames, clearly corrupt only, duplicates plus clearly corrupt, or everything on the page including unreadable files. Selection does not delete anything. Check or uncheck individual items, then confirm **Move to Trash**. Total selected bytes are shown; space is not freed until permanent deletion. Candidate and keeper hashes are checked before duplicate removal. If files were externally moved or changed, actions may refuse them; rescan to refresh candidate information.
- **Auto-trash clearly corrupt images** is OFF by default. Turn it on in Delete, confirm, then run Scan / audit. The setting persists in SQLite. Only files with known image signatures and explicit decoder damage (e.g. truncated image data or broken checksums) are eligible. Unidentifiable/unsupported images are listed as Unreadable for manual inspection; oversized images, read/permission errors, inference failures and externally modified indexed images are never automatically removed. The size guard remains unchanged. Classification is conservative, not a guarantee that every damaged image will be detected.
- **Delete → Cleanup Trash** lists the unindexed files moved by cleanup or auto-trash. Restore or explicitly type DELETE to permanently delete selected files. Duplicate purges also require a verified active keeper. Regular indexed photos use **Photos → Trash**. Both use the same hidden library trash directory with separate database records. Restoring a corrupt file while auto-trash is on will make it eligible again at the next scan.
- **People → open group → Manage files** switches to unique original photos, separate from face correction. Select photos individually or Select page, then move within the configured storage root or move to the normal Trash. Moves update the existing database path, not the face IDs. Trashing an image hides it from all groups that reference it until restored. Use Face corrections to return to the original group editor.
- Cleanup uses recoverable rename intents and the existing single-writer SQLite architecture. Stop scans before manual file operations. If recovery cannot establish the original or destination unambiguously, it blocks further file actions/scans and logs the issue in Termux. Back up original files and the private database before upgrading; never delete journal records manually. Do not downgrade after using the new cleanup features. No external filesystem changes should occur during app file operations.
- The existing OpenCV models and grouping algorithm are unchanged. No new dependencies are required. Android browser rendering has not been verified.

## What's new in 1.5.1 — SQLite concurrency and scan control

- Stop all older organizer instances and back up the existing database before upgrading. Keep the exact same `--db` path, folder and models. The default DB is `$HOME/.local/share/people-organizer/library.sqlite3`; store it in private Termux home storage, not `/sdcard`.
- SQLite WAL mode is enabled on startup. A single in-process write lock serializes scan inserts, group corrections, settings, source links and file-journal transactions. Reads can proceed during writes. The existing 30-second SQLite busy timeout remains. Writer-lock acquisition has a 45-second limit; if a competing process holds a lock, requests may still report a busy error. Stop other database users and retry. A busy import stops the scan rather than labeling the image corrupt. Never remove `-wal`, `-shm` or `.instance.lock` files to work around locking.
- **Library → Stop scan** finishes the current image before stopping. Use Scan / rescan to continue; already imported identical files are skipped. File moves remain disabled while a scan runs.
- The decompression-bomb guard is retained (Pillow warning threshold 40 million pixels, hard error above 80 million). Oversized images are skipped and originals are not changed. Use a safely resized separate copy if appropriate.
- The recognition algorithm, credentials and grouping rules are unchanged. WAL migration and concurrency tests use synthetic inputs; Android device performance and interactive rendering are not verified.

## What's new in 1.5.0 — API-free image source research

Open any active photo and tap **Sources**. In Android Chrome, long-press the displayed whole photo to use Google Lens if available. Alternatively choose **Save search image** (the existing JPEG preview, up to 800 px, with no original metadata), then manually upload it to TinEye, Lens, or Bing Images using the website's own controls. Only share images you have permission to send. These tools are for finding copies of images and their context, not identifying people. There are no background uploads, provider APIs, scraping, or in-app external search results. The provider may impose its own limits and privacy terms. Paste a discovered source page URL and optional notes into the Sources panel; the app stores them locally by photo ID. A move or recoverable trash operation keeps the links; permanent deletion removes them. Old libraries receive the new table automatically. No rescan needed.

## What's new in 1.4.0 — original file management

- Stop the old server and back up the database **and original photos** before upgrading. Reuse the same folder, model files and database path. Schema additions are automatic. Admin credentials, group names, corrections and sensitivity are retained. Do not downgrade after using Trash.
- Open Photos. Check image boxes, or tap Select page (up to 100 images). Use **Move files**, enter a relative destination such as `Sorted/Album`, or `.` for the root. Subfolders are created as needed. Moves within the configured library update the stored relative path and preserve the photo ID, face IDs and group assignments. Same-name collisions are reported instead of intentionally overwriting files. No cross-filesystem copy/delete is attempted.
- **Move to Trash** moves originals to `.people-organizer-trash/` inside the library, records the former path, excludes the photos from active groups and scans, and retains metadata. In Photos → Trash, select files and Restore to their former paths or Delete permanently. Permanent deletion requires typing `DELETE` and removes original files, thumbnails, and associated face records from the database. Groups with no remaining faces are removed. It does not securely erase backups, SQLite remnants, or duplicate copies elsewhere.
- Operations are authenticated, serialized, and blocked during a scan. Source contents are checked against the stored SHA-256 before modification. Paths outside the selected root and symlinks are refused. A durable operation journal reconciles an interrupted rename on restart when the evidence is unambiguous. If recovery is ambiguous, further file operations and scans are blocked; preserve the database and inspect the terminal rather than deleting the journal. Bulk actions report per-file successes and failures rather than promising all-or-nothing batches.
- Manage files through this UI, not another file manager at the same time. External moves are not automatically reconciled, and older releases did not track duplicate copies; use Delete in 1.6.0 instead. On older Android/FUSE filesystems lacking atomic no-replace rename, a checked rename is used; concurrent external writers can race that check. Cross-root or cross-mount moves are not supported. Keep the configured folder and its trash private and backed up; the hidden trash directory is not encryption.

### Grouping accuracy and review

This release retains the conservative, anonymous grouping algorithm. The slider is a cosine similarity threshold scaled by 100, not a probability. The original value 62 is a reasonable starting point. If different people are incorrectly grouped, try a stricter setting such as 70–75 and review errors; if one consenting person's photos are fragmented into many groups, a modest decrease (for example 55–60) may reduce fragmentation but increases false matches. Evaluate on a small manually reviewed consented sample first. Sharp, well-lit faces and manual correction of uncertain groups help. Groups with a name or hidden status are not automatically assigned faces; merge matching groups manually after confirming them. Changing sensitivity affects new imports, not previously imported files. Real-world accuracy is not established by the synthetic regression tests.

## What's new in 1.3.0 — administrator login

- On the first interactive startup of this release, create and confirm an administrator password (12–256 characters). The username is `admin`; there is no default password. Password input is hidden in Termux.
- Open `http://127.0.0.1:8771/` and sign in. The compact sign-in screen supports light/dark system preferences and password visibility. All library endpoints and image thumbnails require authentication. Old private URL tokens are no longer accepted.
- Passwords are salted and hashed using PBKDF2-HMAC-SHA256 (600,000 iterations) in a new `po_admin_credentials` table. Session cookies are HttpOnly and SameSite=Strict; sessions expire after 12 hours or on restart. Five failed attempts within one minute temporarily throttle sign-in. Sign out under Library → Administrator. The app remains bound to loopback HTTP only; do not expose it publicly.
- Stop the old server before upgrading. Extract the 1.3.0 archive and reuse the exact database path, folder and model files. Existing groups, photos and grouping settings remain unchanged; the new credential table is added automatically. Credentials from a locally modified/unavailable build are not migrated. Configure a new password on first start if needed.
- Both positional and named arguments are supported by `start.sh`. The new process lock prevents simultaneous instances of this version using the same database; it is automatically released on exit. Do not remove lock files to bypass it. Older versions may not honor this lock, so stop those separately.

### Reset a forgotten administrator password

Stop the server with Ctrl+C (or terminate the correct organizer process). Then run:

```bash
cd "$HOME/PeopleOrganizer-1.8.0"
bash start.sh --reset-admin-password
```

If you used a custom database, append `--db /exact/path/library.sqlite3`. This works without loading OpenCV model weights or supplying a photo folder. It resets only the new admin credential. Start normally afterward; sign in with the new password. All previous sessions are invalidated by restarting the server. No rescan or database deletion is needed.

## What's new in 1.2.0 — adjustable grouping

- In People or Library, tap **Grouping 62%** (the button displays the saved value). Set the minimum cosine similarity using the 50–90% slider in 1-point steps. Reset to the original 62% default or choose 75% / 90% presets.
- Lower thresholds permit more automatic matches to existing anonymous groups; higher thresholds are stricter and tend to create more separate groups. The displayed percentage is a similarity score scaled by 100, **not** the probability that two faces belong to one person. Values are uncalibrated and must be checked by a human.
- The setting is saved in SQLite and is shared across browsers and server restarts. It applies starting with the next newly imported photo, even while a scan is running. The existing ambiguity margin, all-sampled-exemplars check, exclusion of named/hidden groups and manual correction workflow are unchanged. Uncertain faces form separate groups; some appear in Review. No existing group is automatically rearranged. Rescanning duplicate images does not regroup them.

### Upgrade from 1.0.0 or 1.1.0

Stop the old server. Extract the new release, then run its `start.sh` with exactly the same folder, model paths, Python environment and database path. The database automatically receives the default setting without modifying existing photos, names, or group assignments. Unlike the prior GUI-only upgrade, this release requires the new **organizer.py and static files together**. Do not run two versions simultaneously against the database.

## Retained 1.1.0 compact gallery features

- Single sticky navigation row; reduced outer margins, headers and controls.
- Edge-to-edge photo grid with large two-column tiles on phones, compact three-column tiles, or one image per row. Use the size control to cycle through these layouts.
- Fit/Fill toggles whether square tiles show the full image or crop it. Names on/off toggles filename overlays. The display settings persist in the local browser.
- Tap any image for a viewport-filling viewer. Use the left/right buttons or keyboard arrow keys to browse the current group or current Photos page. Tap Faces to reveal correction tools, then hide them again for maximum viewing area. Close with × or Escape.
- Bulk correction tools appear only when faces are selected. Larger side-by-side face covers in the review view.
- The original backend, database format and default database path are unchanged. The viewer enlarges the existing stored thumbnail (up to 800 pixels per side); it does not load full-resolution originals.

### Upgrade from 1.0.0

Stop the old server with Ctrl+C. Extract the 1.1.0 archive into your home directory and run its `start.sh` with the same photo folder, model files, Python environment and database path as before. If you previously used a custom `--db`, continue using that exact path. The default database is shared across versions. No data migration or rescan is needed.

Alternatively, after extraction, back up the old `static` directory and copy only the new `static` files into the existing 1.0.0 installation. Restart the server. Do not run both versions against the same database simultaneously.

## Features

- Recursively scan one explicitly selected folder of JPEG, PNG, WebP, BMP or TIFF images. Scanning leaves original files unchanged unless automatic corrupt-image Trash is explicitly enabled; SHA-256 deduplication avoids repeated imports and records exact duplicate copies.
- OpenCV YuNet face detection and SFace features; conservative automatic clustering of **unnamed** groups. A group with a name is never automatically assigned new faces.
- People gallery with circular face covers, private names/nicknames, group search, counts, hidden groups, and a group photo grid.
- Select one or multiple faces, move them to another group, split into a new group, or ungroup them. Set a group cover or merge groups. Ungrouped faces stay unassigned until manually moved.
- Review suggestions: compare two groups and choose Same, Different or Not sure. Different is stored. Similarity scores are not probabilities or verified identities. Names are entered and confirmed by the user.
- Photos gallery with per-photo detected-face correction, scan status, light/dark modes, responsive layout.
- Local SQLite database, local-only server, password authentication, session cookie, request validation, no external API.

## Termux / Android

Download this ZIP into Downloads. Use the existing Python environment that already imports `cv2`, `numpy` and `PIL` (for example your existing local face-service environment). OpenCV Android wheel availability varies. Do not assume that `pip install opencv-python` will work in Termux.

```bash
termux-setup-storage
pkg install unzip
cd "$HOME"
unzip "$HOME/storage/downloads/PeopleOrganizer-1.9.5.zip"
cd PeopleOrganizer-1.9.5
python -c 'import cv2, numpy, PIL; print(cv2.__version__)'
find "$HOME" -type f \( -iname '*yunet*.onnx' -o -iname '*sface*.onnx' \) -print
```

If you use a virtual environment, set `PYTHON` to its working Python executable. Choose the correct existing, locally reviewed YuNet detection and SFace recognition model files. Official OpenCV references:

- https://github.com/opencv/opencv_zoo/tree/master/models/face_detection_yunet
- https://github.com/opencv/opencv_zoo/tree/master/models/face_recognition_sface

Model binaries are **not** bundled; review their licenses, provenance and checksums before use. Replace the two example model paths and select a consented photo collection. Do not scan an entire phone or a third-party scraped media library.

```bash
bash start.sh \
  "$HOME/storage/pictures/AuthorizedPhotos" \
  "$HOME/path/to/yunet.onnx" \
  "$HOME/path/to/sface.onnx" \
  --confirm-consent
```

On first start, choose the admin password at the Termux prompt. Open the local URL printed in Termux and sign in as `admin`. Default port is 8771; `--port 8772` changes it. All sessions are invalidated when the process restarts. Click Scan photos, then People. Stop with Ctrl+C. To use a different folder, set a distinct `--db /private/path/library.sqlite3`. The default database is `~/.local/share/people-organizer/library.sqlite3`.

## Ubuntu / desktop (Python 3.10+)

```bash
python3 -m venv .venv
. .venv/bin/activate
pip install -r requirements.txt
python -m unittest -v test_organizer.Tests test_files.FileTests
bash start.sh /path/to/authorized/photos /path/to/yunet.onnx /path/to/sface.onnx --confirm-consent
```

Keep the server bound to localhost. Do not proxy it publicly. The data is sensitive; the database is not encrypted by the application. Use device encryption and protect backups. To remove all stored face data, stop the server and remove the corresponding database and any backups; deleting a file does not guarantee forensic erasure. Removing the database alone does not remove original image files.

## Verification and limitations

Automated tests exercise administrator login, session expiry, logout, credential persistence, password reset, login throttling, instance locking, and the database and API using synthetic images and non-biometric feature vectors: adjustable grouping and persistence, legacy database initialization, validation, authenticated settings updates, ambiguity protection, duplicate detection, naming, manual corrections, merging, splitting, covers, hidden groups, transaction rollback, access control and invalid file handling. Python and JavaScript syntax are checked. These tests do **not** evaluate real-face recognition accuracy. Actual YuNet/SFace inference, device-specific setup and interactive browser rendering have not been verified here. For this release, see TEST-RESULTS.txt for the current test results. An optional Playwright browser test is included. Run `python test_browser.py` on a desktop with Playwright and Chromium to test the interface. Thresholds are conservative prototype defaults, not calibrated identity confidence. Small faces, poses, lighting, age changes and poor images may yield false matches or missed detections. The app only compares the first 250 visible groups in the review view and uses an incremental grouping algorithm; large libraries require indexing and performance work. Original previews are thumbnails, not full-resolution images. No video support, missed-face manual rectangle tool, edit history or Model Manager integration is included. Permanent deletion through Trash removes the selected photo and its associated face records; this is not secure erasure. No auto-import or background service starts outside the running local application.

## v1.10.0 model registry
Open Models from the navigation or /models.html after login. Inventory displays saved paths and custom classifier versions. Built-in detector file size is not a checksum check; run `models status all` to verify SHA-256 and `models check all` to verify blank-fixture inference. Stop the server before running `bash ~/people-organizer-zip.sh benchmark nanodet --runs 3` or the corresponding yolox command. Benchmark uses a blank synthetic image and reports latency, not recognition accuracy. Use Training for custom model activation/rollback. No new model downloads are required. Remaining roadmap items (new pretrained classifiers, custom detector import, OCR, active learning and other features) are not implemented in this phase.

## v1.10.3 diagnostics
Open Logs in navigation or http://127.0.0.1:8771/logs.html. Live polling every two seconds, latest 500 entries, severity filter, download all retained logs, and confirmed clear. Logs live beside the selected database as `<database filename>.diagnostics.log` with three rotated backups, approximately 2 MiB total. Clearing logs does not clear the catalog. Exception messages, request bodies, URLs and credentials are omitted; stack locations and exception types are retained. Native OpenCV stderr, CLI errors and pre-server startup failures are not captured by this feed; consult terminal output for those. Downloaded logs are private diagnostic material.

## System resources (1.10.3)
Open /resources.html for CPU, RAM, swap, server RSS, uptime and filesystem capacity. Read-only, two-second refresh, administrator login required. Android may restrict /proc/stat.

## Photo review (1.10.3)
Review > Reviewed photos or Unreviewed photos. Open a photo and use Mark reviewed or Reopen review. Existing photos start unreviewed; group decisions are separate.

## 1.10.4
Publication evidence: enter known text to open DuckDuckGo, manually record published credits and captions in Search image. Existing non-person automated search restrictions remain. Browser disconnects are handled. No automatic metadata extraction or identity verification.

## 1.10.6 — Source metadata
Open Search image, enter a public HTTPS publication URL, and choose Get Source Information. Review page titles, tags, image ALT/title, captions and selected JSON-LD credits, then Save source. No photo is uploaded. Read embedded metadata reads selected local EXIF and textual fields. Saving metadata requires a source URL. Results describe the page, not necessarily the selected photo. No identity assignment is automatic. HTTPS only, no redirects, cookies or JavaScript, 512 KiB HTML limit. Existing reverse-search restrictions are unchanged.

### Provider diagnostics (1.10.6)
Open Providers from navigation. Tests send a generated blue image only after confirmation. Settings persist in SQLite. Disable a provider or set a 10–60 second total timeout. Download the last 100 synthetic test records as JSON. Ordinary searches retain existing eligibility checks. Challenge detection recognizes the observed Bing message; other challenge formats may not be detected. Live provider calls and Android rendering were not tested.

## 1.10.7 — Provider priority and research result management

Open Providers. Move providers up or down to set priority; the first enabled provider becomes the default. Yandex is first for new ordering, based on the supplied device test (40 parsed candidates, not verified matches). Existing enable/timeout choices are preserved. Two consecutive HTTP 403 responses on a new test or search disable the provider until manually enabled. No automatic retries or cross-provider fallback. The last 200 attempts (synthetic tests and eligible photo searches) are retained, with results/empty/failed distinguished, candidate counts and mean durations. Legacy test records are migrated without dropping data. Resources shows the same recent provider statistics.

In Search image, choose an enabled provider and confirm a non-person image upload. By default a successful candidate cache younger than 24 hours is reused; select Request a fresh search to bypass it. Cache reads do not contact a provider or count as attempts. A failed or empty refresh preserves older candidates and their original timestamp. The cache stores the latest useful result set per photo/provider, not every historical result set. Filter titles, publishers and URLs; hide duplicate URLs (fragments ignored); export cached candidates and saved source records as JSON or CSV. CSV formula-like cells are escaped. Use Get source info on a candidate to prefill its URL and explicitly confirm a public page request. Page metadata, including published tags, must be reviewed before saving. No automatic page crawling, relevance scoring or identity assignment. Use filename as search text prepares an editable text query; it does not send the image or automatically submit a query.

Existing search restrictions, provider challenge handling, source metadata limits, login, database and training features are unchanged. No additional dependency is required. Live provider behavior and native Android rendering are not tested by this release.

## 1.10.8 — Object detection review

Open **Objects → Review objects** or **Review → Object detections**. Choose NanoDet or YOLOX-S and filter Pending, Reviewed, Accepted, Corrected, Rejected or All. Counts are per detection and per model, not per photo. Each card shows the exact saved region, original label and original model confidence. In any active photo viewer, open Objects to review each detection directly.

Accept confirms a prediction; Reject hides it from object galleries (not from the review history); Correct changes the effective catalog label to one of the 80 supported COCO labels; Reopen clears the decision and restores the original prediction. Accepting a previously corrected label keeps the correction. A reviewed photo is independent of its reviewed detections. No images, face groups, training examples or model weights are changed.

Review decisions and timestamps persist in the existing SQLite database. The schema migrates automatically; existing detections start pending. Moving and trashing/restoring photos retains decisions; purge and library reset remove them. The queue hides trashed photos. A new scan replaces detections and their reviews for the affected photo/model; review actions are blocked while object recognition is running. Stale review requests cannot affect replacement detections. Stop and back up the database before upgrading.

The current version does not add missed objects, edit box geometry, train detectors, or keep a complete audit trail of prior decisions. Use the Training Center for annotation/export and separate model training.

## 1.10.9 — Failed-import review and diagnostics

After stopping the old server, back up the private library and training databases and install the new release. The normal startup migration creates `scan_failures` and imports existing active corrupt/unreadable cleanup entries once. Older generic log lines cannot be mapped back to specific files; scan again to collect missing details. Existing photos, groups, object reviews, source records, models and settings are not reset.

Open **Failed imports** (`/failures.html`) from the navigation or Library scan status. Filter by category, inspect the relative filename and decoder reason, and retry a single original after correcting it. A retry runs synchronously, refuses concurrent scans/training, and never auto-trashes a file. Successful imports or recognized duplicates remove the failure record. Missing originals are not restored automatically; inspect the existing Trash pages. The report exports up to 10,000 entries and indicates truncation. This is a diagnostic list, not a thumbnail gallery: invalid images may not be decodable. Unsupported extensions outside the scanner's existing allowlist are still skipped. Unrecognized image data is classified as unreadable unless a known unsupported format or codec is indicated. Safety limits (80 MB, 80 million pixels) remain in force. Normal scans retain the existing opt-in auto-trash setting; turn it off before investigating failures if desired.

Logs now show allowlisted route names without query strings, recognized static validation reasons, private scan basenames, and process ID/version/port on startup. Other validation failures show the exception class rather than raw request values. Identical HTTP errors within ten seconds are coalesced; the next matching event can report the suppressed count. Expired sessions on the Logs and Failed imports pages redirect to login. The log and failed-import reports contain private filenames and decoder details: redact them before sharing. A normal shutdown logs the PID; abrupt process termination may still leave no shutdown entry. Provider HTTP 403 restrictions are not bypassed.

The new failure records are cleared by the existing backed-up library reset. No additional pip dependencies or model downloads are needed.

## 1.10.11 — Failed-file scan cache and login diagnostics

Normal scans cache stable deterministic decoder failures (unreadable, unsupported, empty, nonimage) and size-limit failures. A metadata fingerprint includes device/inode, byte length, nanosecond modification and change times, Pillow version and pixel limit. Legacy records are rechecked once before they can be cached. The cache survives restarts and is invalidated when metadata changes; it is not a content hash and cannot guarantee detection of a modification that preserves all metadata. Manual Retry import always bypasses the cache, including after installing a codec. Transient read/permission/processing errors are not cached. Clearly corrupt images retain the existing opt-in cleanup behavior and are not cached. No new automatic deletion is introduced.

The Failed imports page shows cache status and new empty/nonimage categories. Recognizable headers help diagnose mislabeled HTML, PDF, ZIP, media containers and unsupported HEIF/AVIF; a header is not proof that the whole file is valid. Unknown data remains unreadable, not automatically corrupt. Original files remain unchanged unless the previously enabled explicit cleanup option applies. Scan status and logs show cached skips separately from new failure attempts. The private report includes paths and reasons; general logs use failure IDs instead of filenames. Login logs distinguish missing/expired sessions from bad credentials; the existing server rate limit is unchanged and the login form displays a countdown. The Providers page shows the existing 15-second cooldown; no automatic retries. Browser favicon requests return an empty 204 response, without exposing any private content. Other unknown routes remain redacted.

No dependency changes, model downloads or database reset. Stop the server and back up private data before upgrading. Native Android rendering, live providers and real-device scan throughput have not been tested. Bulk retry, new quarantine actions and a complete unknown-route audit are not included.

## 1.10.11 Media Repair Center

Open **Media repair** (`/failures.html`) after administrator login. Select up to 100 records per page for retry, quarantine or missing-record cleanup. The quarantine view uses the existing Cleanup Trash; restore never overwrites a destination. Missing-record cleanup removes only failure and active cleanup records, not cataloged photos or original files. The scanner ignores `.pending-*` files. Existing opt-in automatic corrupt-file Trash behavior is unchanged.

Inspect a relative path (including an already indexed image) to see file size, detected signature, MIME, header bytes, dimensions and Pillow decode status. `file` is optional for additional MIME detection. Recognized AVIF/HEIF containers may be decoded by local FFmpeg/ffprobe when Pillow cannot decode them. Decoder availability is not a guarantee of codec support; unsupported files remain in the failure queue. Install optional tools in Termux with `pkg install file ffmpeg`, or on Debian/Ubuntu with `sudo apt install file ffmpeg`. No dependency replacement is required.

Repair extension validates the image before a journaled rename, refuses collisions and changed indexed originals, and synchronizes photo, failure and active cleanup paths. Do not modify the library externally while repair is running. Recovered PNG conversion creates a separate first-frame RGB copy (metadata, transparency and animation may be lost in the copy); the original remains unchanged. Scan to import the new copy. Repairs are limited to 80 MB input and 40 million pixels; FFmpeg uses bounded timeouts. Quarantine is reversible via Cleanup Trash; no permanent deletion is exposed by Media Repair. Unknown bytes are not proof of corruption. Full content verification requires access to the original files. HEIC support depends on the installed decoder build.
