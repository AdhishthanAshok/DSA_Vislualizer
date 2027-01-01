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
  arrayStage: document.getElementById("array-stage"),
  explanationText: document.getElementById("explanation-text"),
  resetBtn: document.getElementById("reset-btn"),
  prevBtn: document.getElementById("prev-btn"),
  playBtn: document.getElementById("play-btn"),
  playIcon: document.getElementById("play-icon"),
  playLabel: document.getElementById("play-label"),
  nextBtn: document.getElementById("next-btn"),
  stepCounter: document.getElementById("step-counter"),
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

function renderArrayCanvas(step) {
  el.arrayStage.innerHTML = "";

  if (!step || !step.array_name) {
    el.arrayBadge.hidden = true;
    const empty = document.createElement("p");
    empty.className = "empty-state";
    empty.textContent = step
      ? "Waiting for a list/array variable to be created…"
      : "Click Run / Trace to visualize the array step by step.";
    el.arrayStage.appendChild(empty);
    return;
  }

  el.arrayBadge.hidden = false;
  el.arrayBadge.textContent = `${step.array_name} (len=${step.array.length})`;

  const arr = step.array;
  const changedSet = new Set(step.changed_indices || []);
  const swappedSet = new Set(step.swapped_indices || []);
  const addedSet = new Set(step.added_indices || []);
  const activeRange = step.active_range;

  // Group pointers by index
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

  const wrapper = document.createElement("div");
  wrapper.className = "array-track-wrapper";

  if (activeRange) {
    const rangeRow = document.createElement("div");
    rangeRow.className = "range-indicator-row";
    const chip = document.createElement("span");
    chip.className = "range-chip";
    chip.textContent = `Active range: ${activeRange.left_var}=${activeRange.start} … ${activeRange.right_var}=${activeRange.end}`;
    rangeRow.appendChild(chip);
    wrapper.appendChild(rangeRow);
  }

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

      // Pointer pills above box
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
      box.textContent = formatVal(value);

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
      }

      // Index underneath
      const indexLabel = document.createElement("span");
      indexLabel.className = "array-index";
      indexLabel.textContent = String(idx);

      slot.appendChild(ptrStack);
      slot.appendChild(box);
      slot.appendChild(indexLabel);
      row.appendChild(slot);
    });
  }

  wrapper.appendChild(row);

  if (oobPointers.length > 0) {
    const oobRow = document.createElement("div");
    oobRow.className = "out-of-bounds-pointers";
    const lbl = document.createElement("span");
    lbl.textContent = "Outside bounds:";
    oobRow.appendChild(lbl);
    for (const ptr of oobPointers) {
      const chip = document.createElement("span");
      chip.className = "oob-chip";
      chip.textContent = `${ptr.name} = ${ptr.index}`;
      oobRow.appendChild(chip);
    }
    wrapper.appendChild(oobRow);
  }

  el.arrayStage.appendChild(wrapper);
}

function renderTrackers(step) {
  el.trackersList.innerHTML = "";
  const trackers = step?.trackers || {};
  const changedVars = step?.changed_vars || {};
  const keys = Object.keys(trackers);

  if (keys.length === 0) {
    const empty = document.createElement("p");
    empty.className = "empty-state-sm";
    empty.textContent = "No state/tracker variables in this step.";
    el.trackersList.appendChild(empty);
    return;
  }

  const frag = document.createDocumentFragment();
  for (const name of keys) {
    const value = trackers[name];
    const change = changedVars[name];
    const row = document.createElement("div");
    row.className = "tracker-row";
    if (change) row.classList.add("is-updated");

    const nameEl = document.createElement("span");
    nameEl.className = "tracker-name";
    nameEl.textContent = name;

    const valEl = document.createElement("span");
    if (change && change.old !== null && change.old !== undefined) {
      valEl.className = "tracker-diff";
      valEl.textContent = `${formatVal(change.old)} → ${formatVal(change.new)}`;
    } else if (change) {
      valEl.className = "tracker-diff";
      valEl.textContent = `${formatVal(value)} (new)`;
    } else {
      valEl.className = "tracker-value";
      valEl.textContent = formatVal(value);
    }

    row.appendChild(nameEl);
    row.appendChild(valEl);
    frag.appendChild(row);
  }

  el.trackersList.appendChild(frag);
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
  if (step && step.event === "return" && step.return_value !== null && step.return_value !== undefined) {
    lines.push(`↩ Return value: ${formatVal(step.return_value)}`);
  }

  el.stdoutBox.textContent = lines.length > 0 ? lines.join("\n") : "No output yet.";
}

function updateControls() {
  const total = state.trace?.steps?.length || 0;
  const idx = state.currentStepIdx;

  el.stepCounter.textContent = total > 0 ? `Step ${idx + 1} / ${total}` : "Step 0 / 0";
  el.stepSlider.disabled = total <= 1;
  el.stepSlider.min = "0";
  el.stepSlider.max = String(Math.max(total - 1, 0));
  el.stepSlider.value = String(total > 0 ? idx : 0);
  el.stepSlider.setAttribute(
    "aria-valuetext",
    total > 0 ? `Step ${idx + 1} of ${total}` : "No steps loaded"
  );
  syncSliderProgress();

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
  renderTrackers(step);
  renderStdoutAndReturn(step);
  el.explanationText.textContent = step ? step.explanation : "No execution steps recorded.";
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

    renderCurrentStep();
  } catch (err) {
    showBanner(`Could not connect to tracer backend: ${err.message}`, "error");
  } finally {
    el.runBtn.disabled = false;
  }
}

// Event listeners
el.exampleSelect.addEventListener("change", () => {
  stopPlayback();
  hideBanner();
  const key = el.exampleSelect.value;
  el.codeEditor.value = EXAMPLES[key] || "";
  state.trace = null;
  state.currentStepIdx = 0;
  renderCodeLines(el.codeEditor.value.split("\n"), null, null);
  renderArrayCanvas(null);
  renderTrackers(null);
  renderStdoutAndReturn(null);
  el.explanationText.textContent = "Example loaded. Click Run / Trace to start visualizing.";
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

// Initialize with first example
el.codeEditor.value = EXAMPLES.two_pointers;
renderCodeLines(el.codeEditor.value.split("\n"), null, null);
syncSliderProgress();
updateControls();
