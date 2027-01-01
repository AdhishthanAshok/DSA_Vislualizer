/* Python Array Visualizer — Vanilla JS Frontend */

const EXAMPLES = {
  two_pointers: `# Two Pointers: Reverse Array in-place
nums = [2, 5, 8, 12, 16, 23]
left = 0
right = len(nums) - 1

while left < right:
    nums[left], nums[right] = nums[right], nums[left]
    left += 1
    right -= 1

print("Reversed:", nums)
`,
  sliding_window: `# Sliding Window: Max Sum Subarray of size k
nums = [2, 1, 5, 1, 3, 2, 4]
k = 3
window_sum = sum(nums[:k])
max_sum = window_sum
left = 0

for right in range(k, len(nums)):
    window_sum += nums[right] - nums[left]
    left += 1
    if window_sum > max_sum:
        max_sum = window_sum

print("Max sum:", max_sum)
`,
  binary_search: `# Binary Search: Find target index
nums = [3, 7, 11, 15, 19, 24, 30, 38]
target = 24
low = 0
high = len(nums) - 1
ans = -1

while low <= high:
    mid = (low + high) // 2
    if nums[mid] == target:
        ans = mid
        break
    elif nums[mid] < target:
        low = mid + 1
    else:
        high = mid - 1

print("Found at index:", ans)
`,
  kadane: `# Kadane's Algorithm: Maximum Subarray Sum
nums = [-2, 1, -3, 4, -1, 2, 1, -5, 4]
curr_sum = nums[0]
max_sum = nums[0]

for i in range(1, len(nums)):
    curr_sum = max(nums[i], curr_sum + nums[i])
    if curr_sum > max_sum:
        max_sum = curr_sum

print("Max subarray sum:", max_sum)
`,
};

const POINTER_COLORS = new Map();
let nextColorIdx = 0;

function getPointerColorClass(name) {
  if (!POINTER_COLORS.has(name)) {
    POINTER_COLORS.set(name, `ptr-${nextColorIdx % 5}`);
    nextColorIdx += 1;
  }
  return POINTER_COLORS.get(name);
}

// Application state
const state = {
  trace: null,
  currentStepIdx: 0,
  isPlaying: false,
  timerId: null,
  speed: 1,
  showPointerTrail: false,
  pinnedVars: new Set(),
};

// DOM references
const el = {
  exampleSelect: document.getElementById("example-select"),
  runBtn: document.getElementById("run-btn"),
  statusBanner: document.getElementById("status-banner"),
  codeGutter: document.getElementById("code-gutter"),
  codeHighlightLayer: document.getElementById("code-highlight-layer"),
  codeEditor: document.getElementById("code-editor"),
  arrayBadge: document.getElementById("array-badge"),
  trailToggleBtn: document.getElementById("trail-toggle-btn"),
  oobStrip: document.getElementById("oob-strip"),
  pointerTrailStrip: document.getElementById("pointer-trail-strip"),
  arrayStage: document.getElementById("array-stage"),
  explanationIntent: document.getElementById("explanation-intent"),
  explanationCodeLine: document.getElementById("explanation-code-line"),
  explanationText: document.getElementById("explanation-text"),
  explanationWhyRow: document.getElementById("explanation-why-row"),
  explanationWhy: document.getElementById("explanation-why"),
  comparisonPills: document.getElementById("comparison-pills"),
  explanationInvariantRow: document.getElementById("explanation-invariant-row"),
  explanationInvariant: document.getElementById("explanation-invariant"),
  resetBtn: document.getElementById("reset-btn"),
  prevBtn: document.getElementById("prev-btn"),
  playBtn: document.getElementById("play-btn"),
  playIcon: document.getElementById("play-icon"),
  playLabel: document.getElementById("play-label"),
  nextBtn: document.getElementById("next-btn"),
  stepCounter: document.getElementById("step-counter"),
  timelineBar: document.getElementById("timeline-bar"),
  timelineTooltip: document.getElementById("timeline-tooltip"),
  stepSlider: document.getElementById("step-slider"),
  speedButtons: Array.from(document.querySelectorAll(".speed-btn")),
  trackersList: document.getElementById("trackers-list"),
  stdoutBox: document.getElementById("stdout-box"),
};

function syncCodeScroll() {
  el.codeGutter.scrollTop = el.codeEditor.scrollTop;
  el.codeHighlightLayer.scrollTop = el.codeEditor.scrollTop;
}

function scrollLineIntoView(lineNo) {
  if (!lineNo || lineNo < 1) return;
  const styles = window.getComputedStyle(el.codeEditor);
  const lineHeight = parseFloat(styles.lineHeight) || 22.7;
  const padTop = parseFloat(styles.paddingTop) || 14;
  const lineTop = padTop + (lineNo - 1) * lineHeight;
  const lineBottom = lineTop + lineHeight;
  const viewTop = el.codeEditor.scrollTop;
  const viewBottom = viewTop + el.codeEditor.clientHeight;

  if (lineTop < viewTop + lineHeight) {
    el.codeEditor.scrollTop = Math.max(0, lineTop - lineHeight);
  } else if (lineBottom > viewBottom - lineHeight) {
    el.codeEditor.scrollTop = lineBottom - el.codeEditor.clientHeight + lineHeight;
  }
  syncCodeScroll();
}

function showBanner(message, type = "error") {
  el.statusBanner.hidden = false;
  el.statusBanner.classList.toggle("is-warning", type === "warning");
  el.statusBanner.innerHTML = "";

  const icon = document.createElement("span");
  icon.className = "banner-icon";
  icon.setAttribute("aria-hidden", "true");
  icon.textContent = type === "warning" ? "⚠" : "✕";

  const text = document.createElement("span");
  text.textContent = message;

  el.statusBanner.appendChild(icon);
  el.statusBanner.appendChild(text);
}

function hideBanner() {
  el.statusBanner.hidden = true;
  el.statusBanner.innerHTML = "";
}

function formatVal(val) {
  if (val === null || val === undefined) return "None";
  if (typeof val === "string") return JSON.stringify(val);
  return String(val);
}

function syncSliderProgress() {
  const min = Number(el.stepSlider.min || 0);
  const max = Number(el.stepSlider.max || 0);
  const val = Number(el.stepSlider.value || 0);
  const pct = max > min ? ((val - min) / (max - min)) * 100 : 0;

  el.stepSlider.style.setProperty("--attr-min", String(min));
  el.stepSlider.style.setProperty("--attr-max", String(max));
  el.stepSlider.style.setProperty("--control-value", String(val));
  el.stepSlider.style.setProperty("--slider-progress", `${pct}%`);
}

function stopPlayback() {
  state.isPlaying = false;
  if (state.timerId !== null) {
    window.clearInterval(state.timerId);
    state.timerId = null;
  }
  el.playIcon.innerHTML = "&#9654;";
  el.playLabel.textContent = "Play";
}

function startPlayback() {
  if (!state.trace || state.trace.steps.length === 0) return;
  if (state.currentStepIdx >= state.trace.steps.length - 1) {
    state.currentStepIdx = 0;
  }
  state.isPlaying = true;
  el.playIcon.innerHTML = "&#10074;&#10074;";
  el.playLabel.textContent = "Pause";

  const intervalMs = Math.round(900 / state.speed);
  state.timerId = window.setInterval(() => {
    if (!state.trace || state.currentStepIdx >= state.trace.steps.length - 1) {
      stopPlayback();
      return;
    }
    state.currentStepIdx += 1;
    renderCurrentStep();
  }, intervalMs);
}

function togglePlayback() {
  if (state.isPlaying) {
    stopPlayback();
  } else {
    startPlayback();
  }
}

function renderCodeLines(codeLines, activeLine, errorLine) {
  const lineCount = Math.max(codeLines.length, 1);
  el.codeGutter.innerHTML = "";
  el.codeHighlightLayer.innerHTML = "";

  const gutterFrag = document.createDocumentFragment();
  const hlFrag = document.createDocumentFragment();

  for (let lineNo = 1; lineNo <= lineCount; lineNo += 1) {
    const g = document.createElement("div");
    g.className = "gutter-line";
    if (lineNo === activeLine) g.classList.add("is-active");
    if (lineNo === errorLine) g.classList.add("is-error");
    g.textContent = String(lineNo);
    gutterFrag.appendChild(g);

    const h = document.createElement("div");
    h.className = "highlight-line";
    if (lineNo === activeLine) h.classList.add("is-active");
    if (lineNo === errorLine) h.classList.add("is-error");
    hlFrag.appendChild(h);
  }

  el.codeGutter.appendChild(gutterFrag);
  el.codeHighlightLayer.appendChild(hlFrag);
  syncCodeScroll();
  scrollLineIntoView(errorLine || activeLine);
}

function setSlotVisibility(node, visible) {
  if (!node) return;
  node.classList.toggle("is-invisible", !visible);
  node.setAttribute("aria-hidden", String(!visible));
}

function renderPointerTrailStrip(step) {
  el.pointerTrailStrip.innerHTML = "";
  const history = step?.pointer_history || {};
  const names = Object.keys(history);

  if (!state.showPointerTrail || names.length === 0) {
    setSlotVisibility(el.pointerTrailStrip, false);
    return;
  }

  setSlotVisibility(el.pointerTrailStrip, true);
  const frag = document.createDocumentFragment();
  for (const name of names) {
    const entries = history[name] || [];
    if (entries.length === 0) continue;

    const chip = document.createElement("span");
    chip.className = "trail-chip";

    const label = document.createElement("span");
    label.className = "trail-chip-name";
    label.textContent = `${name}:`;

    const path = document.createElement("span");
    path.className = "trail-chip-path";
    // Show last 8 transitions to keep strip compact
    const tail = entries.slice(-8);
    const prefix = entries.length > 8 ? "… → " : "";
    path.textContent =
      prefix +
      tail
        .map((e) => (e.out_of_bounds ? `${e.index}!` : String(e.index)))
        .join(" → ");

    chip.appendChild(label);
    chip.appendChild(path);
    frag.appendChild(chip);
  }
  el.pointerTrailStrip.appendChild(frag);
}

function renderOobStrip(oobPointers) {
  el.oobStrip.innerHTML = "";
  if (!oobPointers || oobPointers.length === 0) {
    setSlotVisibility(el.oobStrip, false);
    return;
  }

  setSlotVisibility(el.oobStrip, true);
  const lbl = document.createElement("span");
  lbl.className = "oob-label";
  lbl.textContent = "Outside bounds:";
  el.oobStrip.appendChild(lbl);

  for (const ptr of oobPointers) {
    const chip = document.createElement("span");
    chip.className = "oob-chip";
    chip.textContent = `${ptr.name} = ${ptr.index}`;
    el.oobStrip.appendChild(chip);
  }
}

function applyResponsiveCellScale(wrapper, arrayLength) {
  const count = Math.max(arrayLength, 1);
  const stageWidth = Math.max((el.arrayStage.clientWidth || 600) - 44, 240);
  // Gap scales tighter for longer arrays (5..15+)
  const gap = count >= 14 ? 3 : count >= 10 ? 5 : count >= 7 ? 7 : 9;
  const maxByWidth = Math.floor((stageWidth - gap * (count - 1) - 16) / count) - 6;
  const size = Math.max(26, Math.min(62, maxByWidth));
  const fontRem = size >= 52 ? 1.12 : size >= 40 ? 0.94 : size >= 32 ? 0.8 : 0.72;

  wrapper.style.setProperty("--cell-size", `${size}px`);
  wrapper.style.setProperty("--cell-gap", `${gap}px`);
  wrapper.style.setProperty("--cell-font", `${fontRem}rem`);
}

function buildComparisonBadgeLabel(step, idx) {
  const cmps = step.comparisons || [];
  for (const cmp of cmps) {
    if (Array.isArray(cmp.indices) && cmp.indices.includes(idx)) {
      return cmp.operator || "cmp";
    }
  }
  return "cmp";
}

function renderArrayCanvas(step) {
  el.arrayStage.innerHTML = "";
  renderPointerTrailStrip(step);

  if (!step || !step.array_name) {
    setSlotVisibility(el.arrayBadge, false);
    renderOobStrip([]);
    const empty = document.createElement("p");
    empty.className = "empty-state";
    empty.textContent = step
      ? "Waiting for a list/array variable to be created…"
      : "Click Run / Trace to visualize the array step by step.";
    el.arrayStage.appendChild(empty);
    return;
  }

  el.arrayBadge.textContent = `${step.array_name} (len=${step.array.length})`;
  setSlotVisibility(el.arrayBadge, true);

  const arr = step.array;
  const changedSet = new Set(step.changed_indices || []);
  const swappedSet = new Set(step.swapped_indices || []);
  const addedSet = new Set(step.added_indices || []);
  const comparedSet = new Set(step.compared_indices || []);
  const activeRange = step.active_range;

  // Group current pointers by index
  const ptrsByIndex = new Map();
  const oobPointers = [];
  for (const ptr of step.pointers || []) {
    if (ptr.index >= 0 && ptr.index < arr.length) {
      if (!ptrsByIndex.has(ptr.index)) ptrsByIndex.set(ptr.index, []);
      ptrsByIndex.get(ptr.index).push(ptr);
    } else {
      oobPointers.push(ptr);
    }
  }

  // Group past visited indices (ghost markers) when Pointer Trail is enabled
  const ghostByIndex = new Map();
  if (state.showPointerTrail && step.pointer_history) {
    for (const [name, entries] of Object.entries(step.pointer_history)) {
      if (entries.length <= 1) continue;
      const pastEntries = entries.slice(0, -1);
      for (const e of pastEntries) {
        if (e.index >= 0 && e.index < arr.length) {
          if (!ghostByIndex.has(e.index)) ghostByIndex.set(e.index, new Set());
          ghostByIndex.get(e.index).add(name);
        }
      }
    }
  }

  const wrapper = document.createElement("div");
  wrapper.className = "array-track-wrapper";
  applyResponsiveCellScale(wrapper, arr.length);

  // Reserved fixed-height active range row
  const rangeRow = document.createElement("div");
  rangeRow.className = "range-indicator-row";
  if (activeRange) {
    const chip = document.createElement("span");
    chip.className = "range-chip";
    chip.textContent = `Active range: ${activeRange.left_var}=${activeRange.start} … ${activeRange.right_var}=${activeRange.end}`;
    rangeRow.appendChild(chip);
  } else {
    rangeRow.classList.add("is-invisible");
    rangeRow.setAttribute("aria-hidden", "true");
    const placeholder = document.createElement("span");
    placeholder.className = "range-chip";
    placeholder.textContent = "\u00a0";
    rangeRow.appendChild(placeholder);
  }
  wrapper.appendChild(rangeRow);

  const row = document.createElement("div");
  row.className = "array-row";

  if (arr.length === 0) {
    const emptyArr = document.createElement("p");
    emptyArr.className = "empty-state";
    emptyArr.textContent = `${step.array_name} = [] (empty array)`;
    row.appendChild(emptyArr);
  } else {
    arr.forEach((value, idx) => {
      const slot = document.createElement("div");
      slot.className = "array-slot";
      if (activeRange && idx >= activeRange.start && idx <= activeRange.end) {
        slot.classList.add("in-range");
        if (idx === activeRange.start) slot.classList.add("is-range-start");
        if (idx === activeRange.end) slot.classList.add("is-range-end");
      }

      // Reserved fixed-height pointer pills above box
      const ptrStack = document.createElement("div");
      ptrStack.className = "pointer-stack";
      const ptrs = ptrsByIndex.get(idx) || [];
      for (const ptr of ptrs) {
        const pill = document.createElement("span");
        pill.className = `pointer-pill ${getPointerColorClass(ptr.name)}`;
        pill.innerHTML = `${ptr.name} <span class="pointer-arrow" aria-hidden="true">▼</span>`;
        ptrStack.appendChild(pill);
      }

      // Value box
      const box = document.createElement("div");
      box.className = "array-box";
      const valText = formatVal(value);
      const valSpan = document.createElement("span");
      valSpan.className = "array-box-val";
      valSpan.textContent = valText;
      box.title = `[${idx}] = ${valText}`;
      box.appendChild(valSpan);

      if (swappedSet.has(idx)) {
        box.classList.add("is-swapped");
        const tag = document.createElement("span");
        tag.className = "box-tag is-swapped";
        tag.textContent = "↔";
        tag.title = "Swapped";
        box.appendChild(tag);
      } else if (addedSet.has(idx)) {
        box.classList.add("is-added");
        const tag = document.createElement("span");
        tag.className = "box-tag is-swapped";
        tag.textContent = "+";
        tag.title = "Added";
        box.appendChild(tag);
      } else if (changedSet.has(idx)) {
        box.classList.add("is-changed");
        const tag = document.createElement("span");
        tag.className = "box-tag";
        tag.textContent = "•";
        tag.title = "Changed";
        box.appendChild(tag);
      } else if (comparedSet.has(idx)) {
        box.classList.add("is-compared");
        const tag = document.createElement("span");
        tag.className = "box-tag is-compared";
        tag.textContent = buildComparisonBadgeLabel(step, idx);
        tag.title = "Compared";
        box.appendChild(tag);
      }

      // Index underneath
      const indexLabel = document.createElement("span");
      indexLabel.className = "array-index";
      indexLabel.textContent = String(idx);

      // Reserved ghost-dot row underneath index
      const ghostRow = document.createElement("div");
      ghostRow.className = "trail-ghost-row";
      if (state.showPointerTrail) {
        const ghosts = ghostByIndex.get(idx);
        if (ghosts) {
          for (const gName of ghosts) {
            const dot = document.createElement("span");
            dot.className = `trail-dot ${getPointerColorClass(gName)}`;
            dot.title = `${gName} visited index ${idx}`;
            ghostRow.appendChild(dot);
          }
        }
      }

      slot.appendChild(ptrStack);
      slot.appendChild(box);
      slot.appendChild(indexLabel);
      slot.appendChild(ghostRow);

      row.appendChild(slot);
    });
  }

  wrapper.appendChild(row);
  el.arrayStage.appendChild(wrapper);
  renderOobStrip(oobPointers);
}

function renderExplanation(step) {
  if (!step) {
    el.explanationIntent.className = "intent-badge is-invisible";
    el.explanationIntent.setAttribute("aria-hidden", "true");
    el.explanationIntent.textContent = "step";
    el.explanationCodeLine.textContent = "\u00a0";
    setSlotVisibility(el.explanationCodeLine, false);
    el.explanationText.textContent = "No execution steps recorded.";
    el.explanationText.title = "";
    el.explanationWhy.textContent = "\u00a0";
    setSlotVisibility(el.explanationWhyRow, false);
    el.comparisonPills.innerHTML = "";
    setSlotVisibility(el.comparisonPills, false);
    el.explanationInvariant.textContent = "\u00a0";
    setSlotVisibility(el.explanationInvariantRow, false);
    return;
  }

  const intent = step.intent || "step";
  el.explanationIntent.className = `intent-badge intent-${intent}`;
  el.explanationIntent.setAttribute("aria-hidden", "false");
  el.explanationIntent.textContent = intent;

  const trimmedCode = (step.code_line || "").trim();
  if (trimmedCode) {
    const codeText = `L${step.line}: ${trimmedCode}`;
    el.explanationCodeLine.textContent = codeText;
    el.explanationCodeLine.title = codeText;
    setSlotVisibility(el.explanationCodeLine, true);
  } else {
    el.explanationCodeLine.textContent = "\u00a0";
    el.explanationCodeLine.title = "";
    setSlotVisibility(el.explanationCodeLine, false);
  }

  const detail = step.explanation_detail;
  const actionText = detail?.action || step.explanation || "Stepped";
  el.explanationText.textContent = actionText;
  el.explanationText.title = actionText;

  const hasWhy = Boolean(detail?.why);
  const comparisons = step.comparisons || [];
  const hasComparisons = comparisons.length > 0;
  const hasInvariant = Boolean(detail?.invariant);

  if (hasWhy) {
    el.explanationWhy.textContent = detail.why;
    el.explanationWhyRow.title = detail.why;
    setSlotVisibility(el.explanationWhyRow, true);
  } else {
    el.explanationWhy.textContent = "\u00a0";
    el.explanationWhyRow.title = "";
    setSlotVisibility(el.explanationWhyRow, false);
  }

  el.comparisonPills.innerHTML = "";
  if (hasComparisons) {
    for (const cmp of comparisons) {
      const pill = document.createElement("span");
      pill.className = "cmp-pill";
      if (cmp.result === true) pill.classList.add("is-true");
      if (cmp.result === false) pill.classList.add("is-false");
      const resLabel =
        cmp.result === true ? "True" : cmp.result === false ? "False" : "?";
      const valPair =
        cmp.left_value !== null &&
        cmp.left_value !== undefined &&
        cmp.right_value !== null &&
        cmp.right_value !== undefined
          ? ` (${formatVal(cmp.left_value)} ${cmp.operator} ${formatVal(cmp.right_value)})`
          : "";
      const text = `${cmp.expression}${valPair} → ${resLabel}`;
      pill.textContent = text;
      pill.title = text;
      el.comparisonPills.appendChild(pill);
    }
    setSlotVisibility(el.comparisonPills, true);
  } else {
    setSlotVisibility(el.comparisonPills, false);
  }

  if (hasInvariant) {
    el.explanationInvariant.textContent = detail.invariant;
    el.explanationInvariantRow.title = detail.invariant;
    setSlotVisibility(el.explanationInvariantRow, true);
  } else {
    el.explanationInvariant.textContent = "\u00a0";
    el.explanationInvariantRow.title = "";
    setSlotVisibility(el.explanationInvariantRow, false);
  }
}

function renderTrackers(step) {
  el.trackersList.innerHTML = "";
  const vars =
    step?.locals && Object.keys(step.locals).length > 0
      ? step.locals
      : step?.trackers || {};
  const changedVars = step?.changed_vars || {};
  const roles = step?.var_roles || {};
  const keys = Object.keys(vars);

  if (keys.length === 0) {
    const empty = document.createElement("p");
    empty.className = "empty-state-sm";
    empty.textContent = "No variables in this step.";
    el.trackersList.appendChild(empty);
    return;
  }

  // Sort pinned variables to the top, preserve original order otherwise
  keys.sort((a, b) => {
    const aPin = state.pinnedVars.has(a) ? 0 : 1;
    const bPin = state.pinnedVars.has(b) ? 0 : 1;
    if (aPin !== bPin) return aPin - bPin;
    return a.localeCompare(b);
  });

  const frag = document.createDocumentFragment();
  for (const name of keys) {
    const value = vars[name];
    const change = changedVars[name];
    const role = roles[name] || "tracker";
    const isPinned = state.pinnedVars.has(name);

    const row = document.createElement("div");
    row.className = "tracker-row";
    if (isPinned) row.classList.add("is-pinned");
    if (change) row.classList.add("is-updated");

    const left = document.createElement("div");
    left.className = "tracker-left";

    const pinBtn = document.createElement("button");
    pinBtn.type = "button";
    pinBtn.className = `pin-btn${isPinned ? " is-pinned" : ""}`;
    pinBtn.title = isPinned ? `Unpin ${name}` : `Pin ${name} to top`;
    pinBtn.setAttribute("aria-label", isPinned ? `Unpin ${name}` : `Pin ${name}`);
    pinBtn.setAttribute("aria-pressed", String(isPinned));
    pinBtn.textContent = isPinned ? "★" : "☆";
    pinBtn.addEventListener("click", () => {
      if (state.pinnedVars.has(name)) {
        state.pinnedVars.delete(name);
      } else {
        state.pinnedVars.add(name);
      }
      renderTrackers(step);
    });

    const nameEl = document.createElement("span");
    nameEl.className = "tracker-name";
    nameEl.textContent = name;
    nameEl.title = name;

    const roleEl = document.createElement("span");
    roleEl.className = `role-badge role-${role}`;
    roleEl.textContent = role;

    left.appendChild(pinBtn);
    left.appendChild(nameEl);
    left.appendChild(roleEl);

    const valSlot = document.createElement("div");
    valSlot.className = "tracker-val-slot";

    const formattedVal = formatVal(value);
    if (change && change.old !== null && change.old !== undefined) {
      const diffText = `${formatVal(change.old)} → ${formatVal(change.new)}`;
      const diffEl = document.createElement("span");
      diffEl.className = "tracker-diff";
      diffEl.title = diffText;
      const inner = document.createElement("span");
      inner.className = "tracker-diff-text";
      inner.textContent = diffText;
      diffEl.appendChild(inner);
      valSlot.appendChild(diffEl);
    } else if (change) {
      const diffEl = document.createElement("span");
      diffEl.className = "tracker-diff";
      diffEl.title = `${formattedVal} (new)`;
      const inner = document.createElement("span");
      inner.className = "tracker-diff-text";
      inner.textContent = formattedVal;
      const newTag = document.createElement("span");
      newTag.className = "new-tag";
      newTag.textContent = "new";
      diffEl.appendChild(inner);
      diffEl.appendChild(newTag);
      valSlot.appendChild(diffEl);
    } else {
      const valEl = document.createElement("span");
      valEl.className = "tracker-value";
      valEl.textContent = formattedVal;
      valEl.title = formattedVal;
      valSlot.appendChild(valEl);
    }

    row.appendChild(left);
    row.appendChild(valSlot);
    frag.appendChild(row);
  }

  el.trackersList.appendChild(frag);
}

function renderTimeline() {
  el.timelineBar.innerHTML = "";
  const steps = state.trace?.steps || [];
  if (steps.length === 0) {
    el.timelineTooltip.textContent = "\u00a0";
    el.timelineTooltip.classList.add("is-empty");
    return;
  }

  const frag = document.createDocumentFragment();
  steps.forEach((step, idx) => {
    const marker = document.createElement("button");
    marker.type = "button";
    const ev = step.timeline_event || "step";
    marker.className = `timeline-marker ev-${ev}`;
    if (idx === state.currentStepIdx) marker.classList.add("is-current");

    const summary = step.explanation_detail?.action || step.explanation || ev;
    const tip = `Step ${step.step} · L${step.line} — ${summary}`;
    marker.title = tip;
    marker.setAttribute("aria-label", tip);

    marker.addEventListener("mouseenter", () => {
      el.timelineTooltip.textContent = tip;
      el.timelineTooltip.classList.remove("is-empty");
    });
    marker.addEventListener("focus", () => {
      el.timelineTooltip.textContent = tip;
      el.timelineTooltip.classList.remove("is-empty");
    });
    marker.addEventListener("mouseleave", () => {
      el.timelineTooltip.textContent = "\u00a0";
      el.timelineTooltip.classList.add("is-empty");
    });
    marker.addEventListener("blur", () => {
      el.timelineTooltip.textContent = "\u00a0";
      el.timelineTooltip.classList.add("is-empty");
    });
    marker.addEventListener("click", () => {
      stopPlayback();
      state.currentStepIdx = idx;
      renderCurrentStep();
    });

    frag.appendChild(marker);
  });

  el.timelineBar.appendChild(frag);
}

function updateTimelineActive() {
  const markers = el.timelineBar.children;
  for (let i = 0; i < markers.length; i += 1) {
    markers[i].classList.toggle("is-current", i === state.currentStepIdx);
  }
}

function renderStdoutAndReturn(step) {
  if (!state.trace) {
    el.stdoutBox.textContent = "No output yet.";
    return;
  }

  const lines = [];
  let accumulated = "";
  for (let i = 0; i <= state.currentStepIdx; i += 1) {
    const s = state.trace.steps[i];
    if (s && s.stdout) accumulated += s.stdout;
  }

  if (accumulated) {
    lines.push(accumulated.trimEnd());
  }
  if (
    step &&
    step.event === "return" &&
    step.return_value !== null &&
    step.return_value !== undefined
  ) {
    lines.push(`↩ Return value: ${formatVal(step.return_value)}`);
  }

  el.stdoutBox.textContent = lines.length > 0 ? lines.join("\n") : "No output yet.";
}

function updateControls() {
  const total = state.trace?.steps?.length || 0;
  const idx = state.currentStepIdx;
  const step = state.trace?.steps?.[idx] || null;

  el.stepCounter.textContent =
    total > 0 ? `Step ${idx + 1} / ${total}` : "Step 0 / 0";
  el.stepSlider.disabled = total <= 1;
  el.stepSlider.min = "0";
  el.stepSlider.max = String(Math.max(total - 1, 0));
  el.stepSlider.value = String(total > 0 ? idx : 0);
  el.stepSlider.setAttribute(
    "aria-valuetext",
    total > 0
      ? `Step ${idx + 1} of ${total}${step ? `, line ${step.line}` : ""}`
      : "No steps loaded"
  );
  syncSliderProgress();
  updateTimelineActive();

  el.resetBtn.disabled = total === 0 || idx === 0;
  el.prevBtn.disabled = total === 0 || idx === 0;
  el.playBtn.disabled = total === 0;
  el.nextBtn.disabled = total === 0 || idx >= total - 1;
}

function renderCurrentStep() {
  const steps = state.trace?.steps || [];
  const step = steps[state.currentStepIdx] || null;

  renderCodeLines(
    state.trace?.code_lines || el.codeEditor.value.split("\n"),
    step ? step.line : null,
    state.trace?.error_line || null
  );
  renderArrayCanvas(step);
  renderExplanation(step);
  renderTrackers(step);
  renderStdoutAndReturn(step);
  updateControls();
}

async function runTrace() {
  stopPlayback();
  hideBanner();
  POINTER_COLORS.clear();
  nextColorIdx = 0;

  const code = el.codeEditor.value;
  if (!code.trim()) {
    showBanner("Please paste some Python code before running a trace.");
    return;
  }

  el.runBtn.disabled = true;
  try {
    const res = await fetch("/trace", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ code, visualizer: "array", max_steps: 500 }),
    });

    if (!res.ok) {
      throw new Error(`Server responded with HTTP ${res.status}`);
    }

    const data = await res.json();
    state.trace = data;
    state.currentStepIdx = 0;

    if (!data.ok) {
      const lineInfo = data.error_line ? ` (line ${data.error_line})` : "";
      showBanner(`${data.error}${lineInfo}`, "error");
    } else if (data.truncated) {
      showBanner(
        `Execution reached the 500-step limit. Showing the first ${data.total_steps} steps to prevent infinite loops.`,
        "warning"
      );
    }

    renderTimeline();
    renderCurrentStep();
  } catch (err) {
    showBanner(`Could not connect to tracer backend: ${err.message}`, "error");
  } finally {
    el.runBtn.disabled = false;
  }
}

// Event listeners
el.trailToggleBtn.addEventListener("click", () => {
  state.showPointerTrail = !state.showPointerTrail;
  el.trailToggleBtn.setAttribute("aria-pressed", String(state.showPointerTrail));
  el.trailToggleBtn.classList.toggle("is-active", state.showPointerTrail);
  const step = state.trace?.steps?.[state.currentStepIdx] || null;
  renderArrayCanvas(step);
});

el.exampleSelect.addEventListener("change", () => {
  stopPlayback();
  hideBanner();
  const key = el.exampleSelect.value;
  el.codeEditor.value = EXAMPLES[key] || "";
  state.trace = null;
  state.currentStepIdx = 0;
  renderCodeLines(el.codeEditor.value.split("\n"), null, null);
  renderArrayCanvas(null);
  renderExplanation(null);
  renderTrackers(null);
  renderTimeline();
  renderStdoutAndReturn(null);
  el.explanationText.textContent =
    "Example loaded. Click Run / Trace to start visualizing.";
  updateControls();
});

el.runBtn.addEventListener("click", runTrace);
el.codeEditor.addEventListener("scroll", syncCodeScroll);
el.codeEditor.addEventListener("input", () => {
  if (state.isPlaying) stopPlayback();
  renderCodeLines(el.codeEditor.value.split("\n"), null, null);
});

el.resetBtn.addEventListener("click", () => {
  stopPlayback();
  state.currentStepIdx = 0;
  renderCurrentStep();
});

el.prevBtn.addEventListener("click", () => {
  stopPlayback();
  if (state.currentStepIdx > 0) {
    state.currentStepIdx -= 1;
    renderCurrentStep();
  }
});

el.nextBtn.addEventListener("click", () => {
  stopPlayback();
  if (state.trace && state.currentStepIdx < state.trace.steps.length - 1) {
    state.currentStepIdx += 1;
    renderCurrentStep();
  }
});

el.playBtn.addEventListener("click", togglePlayback);

el.stepSlider.addEventListener("input", () => {
  stopPlayback();
  state.currentStepIdx = Number(el.stepSlider.value);
  renderCurrentStep();
});

el.speedButtons.forEach((btn) => {
  btn.addEventListener("click", () => {
    const newSpeed = Number(btn.dataset.speed);
    state.speed = newSpeed;
    el.speedButtons.forEach((b) => b.classList.toggle("is-active", b === btn));
    if (state.isPlaying) {
      stopPlayback();
      startPlayback();
    }
  });
});

// Tab key support + Ctrl/Cmd+Enter inside editor
el.codeEditor.addEventListener("keydown", (event) => {
  if ((event.ctrlKey || event.metaKey) && event.key === "Enter") {
    event.preventDefault();
    runTrace();
    return;
  }
  if (event.key === "Tab") {
    event.preventDefault();
    const start = el.codeEditor.selectionStart;
    const end = el.codeEditor.selectionEnd;
    el.codeEditor.value =
      el.codeEditor.value.slice(0, start) + "    " + el.codeEditor.value.slice(end);
    el.codeEditor.selectionStart = start + 4;
    el.codeEditor.selectionEnd = start + 4;
  }
});

// Keyboard shortcuts when not typing in the editor
document.addEventListener("keydown", (event) => {
  const tag = document.activeElement?.tagName;
  if (tag === "TEXTAREA" || tag === "INPUT" || tag === "SELECT") return;
  if (!state.trace || state.trace.steps.length === 0) return;

  if (event.key === "ArrowLeft") {
    event.preventDefault();
    el.prevBtn.click();
  } else if (event.key === "ArrowRight") {
    event.preventDefault();
    el.nextBtn.click();
  } else if (event.key === " ") {
    event.preventDefault();
    togglePlayback();
  } else if (event.key === "Home") {
    event.preventDefault();
    el.resetBtn.click();
  } else if (event.key === "End") {
    event.preventDefault();
    stopPlayback();
    state.currentStepIdx = state.trace.steps.length - 1;
    renderCurrentStep();
  }
});

window.addEventListener("resize", () => {
  const wrapper = el.arrayStage.querySelector(".array-track-wrapper");
  const step = state.trace?.steps?.[state.currentStepIdx];
  if (wrapper && step && Array.isArray(step.array)) {
    applyResponsiveCellScale(wrapper, step.array.length);
  }
});

// Initialize with first example
el.codeEditor.value = EXAMPLES.two_pointers;
renderCodeLines(el.codeEditor.value.split("\n"), null, null);
renderTimeline();
syncSliderProgress();
updateControls();
