# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Commands

```bash
# Install dependencies
.venv/Scripts/pip install -r requirements.txt

# Run all tests
.venv/Scripts/python -m pytest tests/ -v

# Run a single test file
.venv/Scripts/python -m pytest tests/test_sync_evaluation.py -v

# Run a single test by name
.venv/Scripts/python -m pytest tests/test_sync_evaluation.py::test_synced_pair_detected -v
```



## Architecture

This is a work-in-progress SRT subtitle synchronization tool. The app takes two SRT files as input:

- **Transcription SRT** — a transcription of the movie's dialogue in the original language. Treated as the timing reference; assumed to be in sync with the video by definition.
- **Translation SRT** — a subtitle translation in another language. May have timing offsets relative to the transcription (constant shift, step-wise shifts, or a combination). The app's job is to detect and correct these offsets so the translation plays in sync with the video.

The intended pipeline: validate both SRT files → check whether translation is already in sync → if not, compute the offset(s) and apply them to produce a corrected translation SRT. Only the validation and sync-evaluation stages are currently implemented.

#### Assumptions 
- subtitles could be out of sync either by some constant lag, or there are step-wise offset shifts, meaning that they are off by a fixed lag up to some point where the lag changes again, etc. linear drift (frame-rate mismatch) is not possible and should be treated as a sequence of lagged segments                                                                                                                                                       
- Some cases may contain be a few translation errors or omissions. For example the translation file may miss a sentence or two by accident.
- Correctness >> speed — compute time is not a concern                                                                                                                                                                                                                                                                       

#### Constraints
 - ≥95% of translation entries must match after correction
 - Unmatched entries must be spread across the file (not clustered)
 - Must not break any existing tests




### `modules/validator.py` — SRTValidator
Hard gate that runs three sequential checks: encoding (chardet confidence, null bytes, undecodable chars), format (block structure, sequential indices, timestamps, non-empty content), and timestamp overlaps between consecutive entries. Returns early at the first failing stage so later checks don't run on corrupt data.

### `modules/sync_evaluator.py` — are_srt_files_synced
Compares the transcription and translation SRT files using bidirectional interval coverage: each entry in A must be *compatible* with at least one entry in B, and vice versa. Both directions must hit `min_match_pct` (default 95%). This is robust to chunking/segmentation differences — the transcription and translation may split sentences differently.

**`_srt_compatible` has two cases:**
- **Case 1 — start-time proximity** (`|a_start − b_start| ≤ threshold_ms`): handles minor timing differences and segmentation rounding.
- **Case 2 — containment + end-time match** (`overlap/min_dur ≥ 0.95` AND `|a_end − b_end| ≤ 0.2 s`): handles split entries (second half is nearly fully inside the parent and shares the same end time). The end-time guard is critical — without it, an offset entry that accidentally overlaps a longer entry would be accepted as compatible.


### `learning_examples/`
Six labelled pairs used as ground truth for tests. Each pair has `subs_original.srt` (the translation being tested) and `subs_ground_truth.srt` (the transcription / timing reference):
- Examples 1–4: translation is out of sync
- Example 5: translation is already in sync
- Example 6: translation is in sync despite chunking mismatch (translation splits one entry the transcription merges)


### Permissions
You should not read anything from the folder "ignore_these"


