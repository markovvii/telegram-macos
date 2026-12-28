"""Aggregate masked CPU paint bounds, damage, resource churn and idle activity."""
from collections import Counter, defaultdict
from functools import lru_cache
import json
from pathlib import Path
import statistics
import sys

KIND = ["other", "quad", "path", "text", "image", "group", "shadow", "backdrop", "glass", "turned"]


@lru_cache(maxsize=32)
def coverage(view, boxes):
    """Union of the axis-aligned bounds, clipped to the viewport. Overlaps count once."""
    x0, y0, w, h = view
    if view in boxes: return 100.
    edges = defaultdict(list)
    for x, y, width, height in boxes:
        x1, x2 = max(x0, x), min(x0 + w, x + width)
        y1, y2 = max(y0, y), min(y0 + h, y + height)
        if x1 < x2 and y1 < y2:
            edges[x1].append(((y1, y2), 1))
            edges[x2].append(((y1, y2), -1))
    active = Counter()
    area = 0.
    prev = x0
    for x in sorted(edges):
        bottom = y0
        for top, end in sorted(active):
            if end > bottom:
                area += (x - prev) * (end - max(bottom, top))
                bottom = end
        for key, sign in edges[x]:
            active[key] += sign
            if not active[key]: del active[key]
        prev = x
    return round(100 * area / (w*h), 4)


# Previously observed on the 900 x 640 Alice sample. These coordinates are read-only.
# Stage damage includes the 2px margin on all four sides of a 208px sticker.
STICKER = (319, 334, 208, 208)
MARK = (317, 332, 212, 212)


class Phase:
    def __init__(self, record):
        self.row = record
        self.n = self.whole = self.used = 0
        self.per_second = Counter()
        self.cnt = Counter()
        self.totals = defaultdict(list)
        self.hot = Counter()
        self.hot_masked = Counter()
        self.shifted = Counter()
        self.prior = None
        self.art_ids = defaultdict(set)
        self.art_changes = Counter()
        self.art_frames = Counter()
        self.last_art = {}
        self.viewport = None
        self.prev_t = None
        self.gaps = []
        self.sticker_calls = Counter()
        self.sticker_sizes = Counter()
        self.sticker_marks = 0
        self.sticker_touched = 0
        self.sticker_image_records = 0
        self.sticker_partial_cover = []

    def frame(self, t, payload):
        whole, *tokens = payload.split()
        shapes = []
        groups = defaultdict(list)
        for token in tokens:
            k, *bbox = token.split(",")
            k = int(k)
            bounds = tuple(map(float, bbox))
            if len(bounds) != 4: raise ValueError("invalid shape tuple")
            if k < 10:
                self.cnt[KIND[k]] += 1
                shapes.append((k, bounds))
            else:
                groups[k].append(bounds)
        (view,) = groups[10]
        if self.viewport and self.viewport != view: raise ValueError("viewport changed at rest")
        self.viewport = view
        self.n += 1
        self.whole += int(whole)
        self.used += bool(shapes)
        self.per_second[min(round(self.row["seconds"]) - 1, (t - self.row["start_us"]) // 1000000)] += 1
        if self.prev_t is not None: self.gaps.append((t - self.prev_t) / 1000)
        self.prev_t = t
        self.totals["calls"].append(len(shapes))
        masks = frozenset(b for _, b in shapes)
        for name, boxes in (("masked", masks), ("current", groups[11]), ("previous", groups[12]), ("overlay", groups[13])):
            self.totals[name].append(coverage(view, frozenset(boxes)))
        if view != (0, 0, 900, 640): raise ValueError("unexpected client size for sticker detection")
        if not int(whole):
            self.sticker_marks += MARK in groups[11]
            # Ignore the timestamp at bottom right and incidental tiny intersections.
            partial = coverage(STICKER, masks)
            self.sticker_touched += partial >= 90
            self.sticker_partial_cover.append(partial)
            kinds = {(k, bounds) for k, bounds in shapes if coverage(STICKER, frozenset([bounds])) >= 90}
            self.sticker_calls.update(KIND[k] for k, _ in kinds)
            self.sticker_image_records += any(k == 4 for k, _ in kinds)
            self.sticker_sizes.update(kinds)
        self.hot.update(set(groups[11]))
        unique = set(shapes)
        self.hot_masked.update(unique)
        if self.prior is not None: self.shifted.update(unique ^ self.prior)
        self.prior = unique

    def art(self, t, payload):
        if self.prev_t != t: raise ValueError("image/path metadata without a matching paint record")
        grouped = defaultdict(set)
        for token in payload.split():
            k, uid, *bbox = token.split(",")
            grouped[int(k), tuple(map(float, bbox))].add(uid)
        for key, ids in grouped.items():
            self.art_ids[key].update(ids)
            self.art_frames[key] += 1
            if key in self.last_art and ids != self.last_art[key]: self.art_changes[key] += 1
            self.last_art[key] = ids

    def finish(self):
        def top(counter):
            return [dict(kind=KIND[k], rect=rect, count=n) for (k, rect), n in counter.most_common(12)]

        seconds = self.row["seconds"]
        art = [dict(kind=KIND[k], rect=box, id_changes=n, ids=len(self.art_ids[k, box]),
                    appearances=self.art_frames[k, box])
               for (k, box), n in self.art_changes.most_common(12)]
        self.row["paint"] = dict(
            records=self.n, with_paints=self.used, whole=self.whole, per_second=round(self.n / seconds, 2),
            histogram=[self.per_second[i] for i in range(round(seconds))],
            median_gap_ms=round(statistics.median(self.gaps), 3) if self.gaps else None,
            viewport=self.viewport, calls_by_kind=dict(self.cnt),
            sticker=dict(bounds=STICKER, damage_bounds=MARK, partial_records=self.n-self.whole,
                         current_mark_records=self.sticker_marks, covered_90_pct_records=self.sticker_touched,
                         image_90_pct_records=self.sticker_image_records, primitive_records=dict(self.sticker_calls),
                         median_covered_pct=statistics.median(self.sticker_partial_cover) if self.sticker_partial_cover else None,
                         frequent_boxes=top(self.sticker_sizes)[:4]),
            metrics={name:dict(median=round(statistics.median(data), 4), maximum=max(data),
                               mean=round(statistics.fmean(data), 4)) for name,data in self.totals.items()},
            current_damage=[dict(rect=rect, records=n) for rect, n in self.hot.most_common(12)],
            masked_boxes=top(self.hot_masked), changing_boxes=top(self.shifted), changing_art=art)


def summarize_log(path, report):
    phases = [Phase(record) for record in report["intervals"]]
    stages = []
    draws = 0
    invalid = 0
    with path.open(errors="replace") as stream:
        for line in stream:
            if line.startswith("QA-STAGE "):
                stages.append(line.strip())
                continue
            if not line.startswith(("QA-DRAW ", "QA-ART ")): continue
            try:
                kind, timestamp, payload = line.split(" ", 2)
                t = int(timestamp)
                draws += kind == "QA-DRAW"
                for phase in phases:
                    if phase.row["start_us"] <= t < phase.row["end_us"]:
                        (phase.frame if kind == "QA-DRAW" else phase.art)(t, payload)
                        break
            except (ValueError, KeyError, IndexError):
                invalid += 1
    report["qa_stage"] = stages[:12]
    report["draw_records_entire_run"] = draws
    report["malformed_records"] = invalid
    if report["mode"] == "stock":
        if stages or draws: raise RuntimeError("paint probes contaminated stock CPU control")
        return
    for phase in phases: phase.finish()
    if not stages or any(line != "QA-STAGE active_at_rest=true a11y=false" for line in stages):
        raise RuntimeError("QA-STAGE did not confirm a11y=false throughout")
    if not draws or invalid: raise RuntimeError(f"unverified paint stream, total={draws} malformed={invalid}")


def aggregate(root):
    results = []
    for path in sorted(root.glob("*/*/report.json")):
        report = json.loads(path.read_text())
        for row in report["intervals"]:
            probe = row.get("paint", {})
            masks = probe.get("metrics", {}).get("masked", {})
            item = dict(mode=report["mode"], case=report["case"], phase=row["phase"],
                        valid=not (report.get("error") or report.get("probe_error")),
                        cpu_one_core=row["cpu_one_core"], rss_kib=row["after_kib"].get("VmRSS"),
                        pss_kib=row["after_kib"].get("Pss"), hottest=row["hot_threads"][:2],
                        draw_per_s=probe.get("per_second"), masked_mean_pct=masks.get("mean"),
                        whole=probe.get("whole"), sticker=probe.get("sticker"), appearance=row.get("appearance"))
            print(json.dumps(item), flush=True)
            results.append(item)
    (root / "overview.json").write_text(json.dumps(results, indent=2) + "\n")
    if len(results) != 14 or not all(item["valid"] for item in results):
        raise SystemExit("incomplete controls, see individual reports")


if __name__ == "__main__":
    aggregate(Path(sys.argv[1]))
